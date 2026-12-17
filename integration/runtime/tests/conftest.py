from __future__ import annotations

import os
from secrets import token_hex

import pytest
import pytest_asyncio
from psycopg import sql
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from testcontainers.community.postgres import PostgresContainer

from db_bootstrap import install_payment_schema, install_service_schema, upgrade_database

def normalize_sync_sqlalchemy_url(url):
    return url.replace("+asyncpg", "+psycopg").replace("+psycopg2", "+psycopg")

def async_db_url(url):
    return url.replace("+psycopg", "+asyncpg")

@pytest.fixture(scope="session")
def require_docker() -> None:
    if os.environ.get("SKIP_TESTCONTAINERS", "").lower() in ("1", "true", "yes"):
        pytest.fail("SKIP_TESTCONTAINERS is set")
    try:
        import docker

        docker.from_env().ping()
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"Docker not available for testcontainers: {exc}")


@pytest.fixture(scope="session")
def postgres_container(require_docker: None):
    with PostgresContainer(
        "postgres:17.12-alpine@sha256:af0fdbc877fc571fd90e131fc083cd84b6ab35e2123a34192592c016cffb8428",
        driver="psycopg",
    ) as pg:
        yield pg


@pytest.fixture(scope="session")
def postgres_sync_url(postgres_container: PostgresContainer) -> str:
    return normalize_sync_sqlalchemy_url(postgres_container.get_connection_url())


@pytest.fixture(scope="session")
def migrated_postgres(postgres_sync_url: str) -> str:
    upgrade_database(postgres_sync_url)
    install_service_schema(postgres_sync_url)
    return postgres_sync_url


@pytest.fixture(scope="session")
def payment_db_async_url(postgres_sync_url: str) -> str:
    role = sql.Identifier("owner_stack_payment")
    password = token_hex(24)
    supervisor = create_engine(postgres_sync_url)
    try:
        with supervisor.begin() as connection:
            connection.exec_driver_sql(
                sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOBYPASSRLS PASSWORD {}")
                .format(role, sql.Literal(password))
                .as_string()
            )
            connection.exec_driver_sql(
                sql.SQL("CREATE SCHEMA {} AUTHORIZATION {}").format(role, role).as_string()
            )
            connection.exec_driver_sql(
                sql.SQL("ALTER ROLE {} SET search_path TO {}").format(role, role).as_string()
            )
    finally:
        supervisor.dispose()

    owner_url = make_url(postgres_sync_url).set(username="owner_stack_payment", password=password)
    install_payment_schema(owner_url.render_as_string(hide_password=False))
    return owner_url.set(drivername="postgresql+asyncpg").render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def db_async_url(migrated_postgres: str) -> str:
    return async_db_url(migrated_postgres)


@pytest_asyncio.fixture
async def async_engine(db_async_url: str):
    engine = create_async_engine(db_async_url, echo=False)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def async_session(async_engine) -> AsyncSession:
    factory = async_sessionmaker(async_engine, expire_on_commit=False)
    async with factory() as session:
        yield session


def pytest_configure(config):
    config.addinivalue_line("markers", "integration: needs Docker (testcontainers)")


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def validate_published_wire_contracts(monkeypatch):
    """Validate real Postgres publisher/outbox envelopes before insertion in e2e tests."""
    from controlplane_events import store
    from controlplane_events.contracts import validate_event_envelope
    original = store.envelope_params
    def checked(envelope):
        validate_event_envelope(envelope)
        return original(envelope)
    monkeypatch.setattr(store, 'envelope_params', checked)


@pytest_asyncio.fixture
async def rls_session(async_engine):
    import uuid
    from sqlalchemy import text
    factory = async_sessionmaker(async_engine, expire_on_commit=False)
    async with factory() as session:
        await session.execute(
            text("SELECT set_config('app.current_tenant_id', :tid, true)"),
            {"tid": str(uuid.uuid4())},
        )
        yield session
