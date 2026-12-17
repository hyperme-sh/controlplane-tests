from __future__ import annotations

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from spanopticon_tests.fixtures.postgres import async_db_url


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


@pytest.fixture(autouse=True)
def validate_published_wire_contracts(monkeypatch):
    """Validate real Postgres publisher/outbox envelopes before insertion in e2e tests."""
    from controlplane_events import store
    from controlplane_events.contracts import validate_event_envelope
    original = store.envelope_params
    def checked(envelope):
        validate_event_envelope(envelope)
        return original(envelope)
    monkeypatch.setattr(store, 'envelope_params', checked)
