"""Postgres events: free agent listing purchase → entitlement → metered inference.

The HTTP purchase writes the business row. This test then calls the same consumer
handler directly so CI stays deterministic.
"""

from __future__ import annotations

import json
import uuid
from functools import partial
from types import SimpleNamespace

import httpx
import pytest
from asgi_lifespan import LifespanManager
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

import api.core.config as api_config
from api.common.event_types import PURCHASE_COMPLETED_V1
from auth_service.deps import get_current_tenant, get_current_user
from auth_service.schemas import AuthMeResponse
from controlplane_accounting import Mutation, Quantity, Scope
from controlplane_accounting.backends import InternalBackend
from controlplane_accounting.repository import PostgresRepository
from controlplane_events.envelope import ControlPlaneEventEnvelope
from controlplane_events.payloads.purchase_completed import PurchaseCompletedEvent

from ai_service.accounting import InferenceAccounting


@pytest.mark.integration
@pytest.mark.phase2_step2
@pytest.mark.asyncio
async def test_free_agent_listing_purchase_entitles_inference(
    migrated_postgres: str,
    db_async_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api_config.settings, "database_url", db_async_url)
    monkeypatch.setattr(api_config.settings, "ai_upstream_base_url", "http://test-llm.invalid/v1")
    monkeypatch.setattr(api_config.settings, "acl_service_base_url", "http://acl.test")
    monkeypatch.setattr(api_config.settings, "ai_rate_limit_per_minute", 500)

    from acl_service.app import create_app as create_acl_app
    from ai_service.infrastructure import acl_client as ai_acl, metered_llm
    from marketplace_service.infrastructure import acl_client as marketplace_acl

    model = "test-model"
    input_limit = 8
    max_tokens = 8
    monkeypatch.setenv("AI_ACCOUNTING_MODEL_INPUT_LIMITS_JSON", json.dumps({model: input_limit}))

    ta = uuid.uuid4()
    actor_id = uuid.UUID("11111111-1111-1111-1111-111111111111")
    accounting_dsn = make_url(migrated_postgres).set(drivername="postgresql").render_as_string(
        hide_password=False,
    )
    monkeypatch.setenv("ACCOUNTING_BACKEND", "internal")
    monkeypatch.setenv("ACCOUNTING_DATABASE_URL", accounting_dsn)
    buyer_scope = Scope(str(ta), str(actor_id))
    eng = create_engine(migrated_postgres)
    with eng.begin() as cx:
        cx.execute(
            text("INSERT INTO tenants (id, name, is_active) VALUES (:id, :n, true)"),
            {"id": ta, "n": f"e2e-mkt-{ta.hex[:8]}"},
        )
        cx.execute(
            text(
                "INSERT INTO users (id, tenant_id, first_name, last_name, email, gender, is_active) "
                "VALUES (:id, :tid, 'E', 'Two', 'e2e-mkt@test.com', 'unspecified', true)"
            ),
            {"id": actor_id, "tid": ta},
        )

    grant_backend = InternalBackend(
        PostgresRepository(accounting_dsn),
        authorize=lambda scope, operation: scope == buyer_scope and operation == "grant",
        units=("access", "tokens"),
    )
    await grant_backend.grant(Mutation(buyer_scope, "owner-stack-access"), Quantity(1, "access"))

    await grant_backend.grant(
        Mutation(buyer_scope, "owner-stack-tokens"), Quantity(input_limit + max_tokens, "tokens"),
    )

    from ai_service.app import create_app as create_ai_app
    from marketplace_service.app import create_app as create_mkt_app

    acl_app = create_acl_app(service_name="acl-service")
    ai_app = create_ai_app(service_name="ai-service")
    mkt_app = create_mkt_app(service_name="marketplace-service")

    async def _user() -> AuthMeResponse:
        return AuthMeResponse(
            sub=str(actor_id),
            email="e2e-mkt@test.com",
            tenant_id=ta,
            roles=[],
            scopes=[],
        )

    async def _tenant() -> uuid.UUID:
        return ta

    for app in (acl_app, mkt_app, ai_app):
        app.dependency_overrides[get_current_user] = _user
        app.dependency_overrides[get_current_tenant] = _tenant

    headers = {"Authorization": "Bearer test-token", "X-Tenant-ID": str(ta)}

    acl_transport = httpx.ASGITransport(app=acl_app)
    acl_httpx = SimpleNamespace(AsyncClient=partial(httpx.AsyncClient, transport=acl_transport))
    monkeypatch.setattr(ai_acl, "httpx", acl_httpx)
    monkeypatch.setattr(marketplace_acl, "httpx", acl_httpx)

    def model_response(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://test-llm.invalid/v1/chat/completions"
        assert json.loads(request.content)["model"] == model
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            text=(
                'data: {"choices":[{"delta":{"content":"ok-from-e2e"}}]}\n\n'
                'data: {"choices":[],"usage":{"prompt_tokens":3,"completion_tokens":4}}\n\n'
                'data: [DONE]\n\n'
            ),
        )

    llm_transport = httpx.MockTransport(model_response)
    monkeypatch.setattr(
        metered_llm, "httpx",
        SimpleNamespace(AsyncClient=partial(httpx.AsyncClient, transport=llm_transport)),
    )

    subject = f"user:{actor_id}"
    async with LifespanManager(acl_app):
        policies = acl_app.state.policy_store
        policies.add_rule(ta, "p", [subject, "/marketplace/listings", "create"])
        policies.add_rule(ta, "p", [subject, "/marketplace/listings", "purchase"])
        policies.add_rule(ta, "p", [subject, "/ai/inference", "invoke"])

        async with LifespanManager(mkt_app):
            transport_m = httpx.ASGITransport(app=mkt_app)
            async with httpx.AsyncClient(transport=transport_m, base_url="http://mkt") as mcli:
                lr = await mcli.post(
                    "/api/v1/marketplace/listings",
                    headers=headers,
                    json={
                        "title": "Test agent",
                        "description": "",
                        "listing_type": "agent",
                        "price_type": "free",
                        "metadata": {},
                        "is_public": False,
                    },
                )
                assert lr.status_code == 201, lr.text
                lid = lr.json()["id"]
                pr = await mcli.post(
                    f"/api/v1/marketplace/listings/{lid}/purchase",
                    headers=headers,
                    json={},
                )
                assert pr.status_code == 201, pr.text
                pur = pr.json()

        async with LifespanManager(ai_app):
            env = ControlPlaneEventEnvelope(
                event_type=PURCHASE_COMPLETED_V1,
                service="marketplace-service",
                tenant_id=ta,
                payload=PurchaseCompletedEvent(
                    purchase_id=uuid.UUID(str(pur["id"])),
                    listing_id=uuid.UUID(str(lid)),
                    buyer_id=actor_id,
                    tenant_id=ta,
                    license_key=pur["license_key"],
                ).to_envelope_payload(),
            )
            await ai_app.state.event_consumer.handle_message(
                key=None,
                value=env.model_dump_json().encode("utf-8"),
                headers={},
            )

            inference = {
                "prompt": "hello",
                "model": model,
                "max_tokens": max_tokens,
                "request_id": str(uuid.uuid4()),
                "billing_mode": "none",
                "purchase_id": pur["id"],
                "license_key": pur["license_key"],
            }
            transport_a = httpx.ASGITransport(app=ai_app)
            async with httpx.AsyncClient(transport=transport_a, base_url="http://ai") as acli:
                denied = await acli.post("/api/v1/ai/inference", headers=headers, json=inference)
                assert denied.status_code == 403, denied.text
                assert denied.json()["detail"] == "Model access denied"

                policies.add_rule(ta, "p", [subject, InferenceAccounting.model_resource(model), "invoke"])
                ir = await acli.post("/api/v1/ai/inference", headers=headers, json=inference)
                assert ir.status_code == 200, ir.text
                assert ir.json()["text"] == "ok-from-e2e"
                assert ir.json()["quantity"] == {"amount": 7, "unit": "tokens"}

    for app in (acl_app, mkt_app, ai_app):
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_tenant, None)

# Business flows must publish envelopes matching the registered wire contracts.
pytestmark = pytest.mark.usefixtures("validate_published_wire_contracts")
