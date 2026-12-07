"""Multi-service Postgres events: user.created → ACL policy; payment.succeeded → tenant upgrade."""

from __future__ import annotations

import uuid
from copy import copy
from functools import partial
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
import stripe
from asgi_lifespan import LifespanManager
from sqlalchemy import Engine, create_engine, text

import api.core.config as api_config
from auth_service.deps import get_current_tenant, get_current_user
from auth_service.schemas import AuthMeResponse
from controlplane_api.event_types import PAYMENT_SUCCEEDED_V3, USER_CREATED_V1
from controlplane_events.envelope import ControlPlaneEventEnvelope
from controlplane_tenancy.db_session import get_session_maker


def published_event(
    engine: Engine, tenant_id: uuid.UUID, event_type: str,
) -> tuple[uuid.UUID, ControlPlaneEventEnvelope]:
    """Read the committed event to deliver to the owner consumer in this test."""
    with engine.begin() as connection:
        connection.execute(
            text("SELECT set_config('app.current_tenant_id', :tenant, true)"),
            {"tenant": str(tenant_id)},
        )
        event_id, envelope = connection.execute(
            text(
                "SELECT id, envelope FROM service_outbox "
                "WHERE tenant_id = :tenant AND envelope->>'event_type' = :event_type"
            ),
            {"tenant": tenant_id, "event_type": event_type},
        ).one()
    return event_id, ControlPlaneEventEnvelope.model_validate(envelope)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_user_created_acl_policy_and_payment_upgrades_tenant(
    migrated_postgres: str,
    db_async_url: str,
    payment_db_async_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api_config.settings, "database_url", db_async_url)
    monkeypatch.setenv("HYPERMESH_TAKE_BPS_P1", "1200")
    monkeypatch.setenv("HYPERMESH_TAKE_BPS_P2", "1800")

    ta = uuid.uuid4()
    ra = uuid.uuid4()
    admin_role = uuid.uuid4()
    actor_id = uuid.uuid4()
    actor_subject = f"e2e-actor-{uuid.uuid4()}"
    eng = create_engine(migrated_postgres)
    with eng.begin() as cx:
        cx.execute(
            text("INSERT INTO tenants (id, name, is_active) VALUES (:id, :n, true)"),
            {"id": ta, "n": f"e2e-{ta.hex[:8]}"},
        )
        cx.execute(
            text(
                "INSERT INTO roles (id, tenant_id, name, permissions) "
                "VALUES (:id, :tid, 'member', '[]'::jsonb)"
            ),
            {"id": ra, "tid": ta},
        )
        cx.execute(
            text(
                "INSERT INTO roles (id, tenant_id, name, permissions) "
                "VALUES (:id, :tid, 'admin', '[]'::jsonb)"
            ),
            {"id": admin_role, "tid": ta},
        )
        cx.execute(
            text(
                "INSERT INTO users (id, tenant_id, keycloak_sub, email, "
                "first_name, last_name, gender, is_active, role_id) "
                "VALUES (:id, :tid, :sub, :email, 'Event', 'Actor', "
                "'unspecified', true, :role)"
            ),
            {"id": actor_id, "tid": ta, "sub": actor_subject,
             "email": f"{actor_id}@example.com", "role": ra},
        )

    from acl_service.app import create_app as create_acl_app
    from payment_service import app as payment_app
    from payment_service import middleware as payment_middleware
    from user_service.app import create_app as create_user_app
    from user_service.infrastructure import payment_owner

    payment_settings = copy(api_config.settings)
    payment_settings.database_url = payment_db_async_url
    monkeypatch.setattr(payment_app, "settings", payment_settings)

    user_app = create_user_app(service_name="user-service")
    acl_app = create_acl_app(service_name="acl-service")
    pay_app = payment_app.create_app(service_name="payment-service")
    payment_transport = httpx.ASGITransport(app=pay_app)
    monkeypatch.setenv("PAYMENT_SERVICE_URL", "http://payment.test")
    monkeypatch.setenv("PAYMENT_USER_EVENT_TOKEN", uuid.uuid4().hex)
    monkeypatch.setattr(
        payment_owner, "httpx",
        SimpleNamespace(AsyncClient=partial(httpx.AsyncClient, transport=payment_transport)),
    )

    async def _user() -> AuthMeResponse:
        return AuthMeResponse(
            sub=actor_subject,
            email=f"{actor_id}@example.com",
            tenant_id=ta,
            roles=["admin"],
            scopes=[],
        )

    async def _tenant() -> uuid.UUID:
        return ta

    for app in (user_app, acl_app, pay_app):
        app.dependency_overrides[get_current_user] = _user
        app.dependency_overrides[get_current_tenant] = _tenant

    # A paid subscription invoice is the payment that grants the plan.
    ev = stripe.Event.construct_from(
        {
            "id": "evt_" + uuid.uuid4().hex,
            "type": "invoice.paid",
            "data": {
                "object": {
                    "id": "in_e2e_invoice",
                    "metadata": {"tenant_id": str(ta)},
                    "amount_paid": 1999,
                    "amount_due": 1999,
                    "currency": "usd",
                    "customer": "cus_e2e_1",
                    "subscription": "sub_e2e_1",
                    "payment_intent": "pi_e2e_1",
                    "billing_reason": "subscription_create",
                    "hosted_invoice_url": "https://invoice.example/e2e",
                    "lines": {"data": [{"price": {"id": "price_e2e_1", "product": "prod_e2e_1"}}]},
                },
            },
        },
        None,
    )

    headers = {"Authorization": "Bearer test", "X-Tenant-ID": str(ta)}

    async with LifespanManager(pay_app):
        # The owners share a process only in this fixture. Keep Payment requests
        # using its own session factory when ACL and User start in that process.
        payment_sessions = get_session_maker()
        monkeypatch.setattr(payment_middleware, "get_session_maker", lambda: payment_sessions)
        async with LifespanManager(acl_app), LifespanManager(user_app):
            transport_u = httpx.ASGITransport(app=user_app)
            transport_a = httpx.ASGITransport(app=acl_app)
            async with httpx.AsyncClient(
                transport=transport_u, base_url="http://user"
            ) as ucli:
                # A signed admin claim cannot replace current database authority.
                target = {
                    "email": f"e2e-{uuid.uuid4().hex[:8]}@example.com",
                    "first_name": "E",
                    "last_name": "Two",
                    "gender": "unspecified",
                    "is_active": True,
                }
                denied = await ucli.post(
                    "/api/v1/users", headers=headers, json=target,
                )
                assert denied.status_code == 403, denied.text
                with eng.begin() as cx:
                    assert cx.execute(
                        text("SELECT count(*) FROM users WHERE tenant_id=:tid"),
                        {"tid": ta},
                    ).scalar_one() == 1
                    cx.execute(
                        text("UPDATE users SET role_id=:role WHERE id=:id AND tenant_id=:tid"),
                        {"role": admin_role, "id": actor_id, "tid": ta},
                    )

                ur = await ucli.post(
                    "/api/v1/users",
                    headers=headers,
                    json=target,
                )
                assert ur.status_code == 201, ur.text
                uid = ur.json()["id"]

            await acl_app.state.event_consumer.receive(*published_event(eng, ta, USER_CREATED_V1))

            async with httpx.AsyncClient(
                transport=transport_a, base_url="http://acl"
            ) as acli:
                pr = await acli.get("/api/v1/acl/policies", headers=headers)
                assert pr.status_code == 200, pr.text
                policies = pr.json()
                assert any(
                    p.get("ptype") == "p"
                    and p.get("v0") == uid
                    and p.get("v1") == "user_profile"
                    and p.get("v2") == "read"
                    for p in policies
                ), policies

            with patch(
                "payment_service.interfaces.api.routes._parse_webhook_event",
                return_value=(ev, ta),
            ):
                async with httpx.AsyncClient(
                    transport=payment_transport, base_url="http://payment.test"
                ) as pcli:
                    wr = await pcli.post(
                        "/api/v1/payments/stripe/webhook",
                        content=b"{}",
                        headers={"stripe-signature": "test_sig"},
                    )
                    assert wr.status_code == 200, wr.text
                    invoice_id = uuid.UUID(wr.json()["billing_record_id"])

            # Query as Payment's restricted login with no tenant predicate so
            # the database policy itself must hide the same invoice.
            with pay_app.state.sync_engine.begin() as connection:
                set_tenant = text("SELECT set_config('app.current_tenant_id', :tenant, true)")
                invoice = text("SELECT id FROM billing_records WHERE id = :id")
                connection.execute(set_tenant, {"tenant": str(ta)})
                assert connection.scalar(invoice, {"id": invoice_id}) == invoice_id
                connection.execute(set_tenant, {"tenant": str(uuid.uuid4())})
                assert connection.scalar(invoice, {"id": invoice_id}) is None
                connection.execute(set_tenant, {"tenant": ""})
                assert connection.scalar(invoice, {"id": invoice_id}) is None

            await user_app.state.event_consumer.receive(
                *published_event(pay_app.state.sync_engine, ta, PAYMENT_SUCCEEDED_V3)
            )

    with eng.begin() as cx:
        cx.execute(
            text("SELECT set_config('app.current_tenant_id', :tid, true)"),
            {"tid": str(ta)},
        )
        sub_id = cx.execute(
            text("SELECT subscription_id FROM tenants WHERE id = CAST(:id AS uuid)"),
            {"id": str(ta)},
        ).scalar_one_or_none()
    assert sub_id is not None

    for app in (user_app, acl_app, pay_app):
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_tenant, None)

# Business flows must publish envelopes matching the registered wire contracts.
pytestmark = pytest.mark.usefixtures("validate_published_wire_contracts")
