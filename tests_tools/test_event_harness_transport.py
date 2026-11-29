from pathlib import Path
import re


INTEGRATION = Path(__file__).resolve().parents[1] / "integration"
RETIRED_TRANSPORT = re.compile(r"ServiceBus|azure_service_bus|servicebus\.windows\.net")


def test_harness_has_no_service_bus_subscription_tests_or_configuration():
    assert not list(INTEGRATION.rglob("test_service_bus_subscriptions.py"))
    readme = (INTEGRATION / "runtime" / "README.md").read_text(encoding="utf-8")
    assert "service bus" not in readme.lower()

    for path in INTEGRATION.rglob("*.py"):
        assert not RETIRED_TRANSPORT.search(path.read_text(encoding="utf-8")), path


def test_retained_event_harnesses_validate_outbox_wire_contracts():
    for root in (INTEGRATION / "runtime/tests", INTEGRATION / "core/e2e-tests/tests"):
        conftest = (root / "conftest.py").read_text(encoding="utf-8")
        assert "validate_event_envelope(envelope)" in conftest
        assert "store.envelope_params" in conftest

    core_conftest = INTEGRATION / "core/e2e-tests/tests/conftest.py"
    assert "@pytest.fixture(autouse=True)\ndef validate_published_wire_contracts(" in core_conftest.read_text(encoding="utf-8")

    for name in ("test_event_bus_e2e.py", "test_marketplace_ai_e2e.py"):
        source = (INTEGRATION / "runtime/tests" / name).read_text(encoding="utf-8")
        assert 'pytest.mark.usefixtures("validate_published_wire_contracts")' in source
