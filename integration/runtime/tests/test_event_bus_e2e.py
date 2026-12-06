"""Multi-service Postgres events: user.created → ACL policy; payment.succeeded → tenant upgrade."""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from asgi_lifespan import LifespanManager
from sqlalchemy import create_engine, text

import api.core.config as api_config
from auth_service.deps import get_current_tenant, get_current_user
from auth_service.schemas import AuthMeResponse


@pytest.mark.integration
@pytest.mark.asyncio
async def test_user_created_acl_policy_and_payment_upgrades_tenant(
    migrated_postgres: str,
    db_async_url: str,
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
    from payment_service.app import create_app as create_payment_app
    from user_service.app import create_app as create_user_app

    user_app = create_user_app(service_name="user-service")
    acl_app = create_acl_app(service_name="acl-service")
    pay_app = create_payment_app(service_name="payment-service")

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
    obj = SimpleNamespace(
        id="in_e2e_invoice",
        metadata={"tenant_id": str(ta)},
        amount_paid=1999,
        amount_due=1999,
        currency="usd",
        customer="cus_e2e_1",
        subscription="sub_e2e_1",
        payment_intent="pi_e2e_1",
        billing_reason="subscription_create",
        hosted_invoice_url="https://invoice.example/e2e",
        lines=SimpleNamespace(
            data=[SimpleNamespace(price=SimpleNamespace(id="price_e2e_1", product="prod_e2e_1"))]
        ),
    )
    ev = SimpleNamespace(
        type="invoice.paid",
        data=SimpleNamespace(object=obj),
    )

    headers = {"Authorization": "Bearer test", "X-Tenant-ID": str(ta)}

    async with LifespanManager(user_app):
        async with LifespanManager(acl_app):
            async with LifespanManager(pay_app):
                transport_u = httpx.ASGITransport(app=user_app)
                transport_a = httpx.ASGITransport(app=acl_app)
                transport_p = httpx.ASGITransport(app=pay_app)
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

                await asyncio.sleep(2)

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
                        transport=transport_p, base_url="http://pay"
                    ) as pcli:
                        wr = await pcli.post(
                            "/api/v1/payments/stripe/webhook",
                            content=b"{}",
                            headers={"stripe-signature": "test_sig"},
                        )
                        assert wr.status_code == 200, wr.text

                await asyncio.sleep(2)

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
