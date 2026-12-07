from pathlib import Path
import re
import tomllib

import pytest


MANIFEST = Path(__file__).resolve().parents[1] / "integration" / "cutover" / "hypermesh.toml"
ISSUE = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[1-9][0-9]*")


@pytest.fixture(scope="module")
def manifest():
    return tomllib.loads(MANIFEST.read_text(encoding="utf-8"))


def test_cutover_requires_test_scope_and_versioned_inputs(manifest):
    assert manifest["schema_version"] == 1
    assert manifest["application"] == "hypermesh"
    assert manifest["environment"] == "test"
    assert set(manifest["release_classes"]) == {"minor", "major"}
    assert manifest["registration_issue"] == "FyberLabs/infra#1968"

    inputs = manifest["required_inputs"]
    assert {
        "owner", "baseline_version", "baseline_revision", "baseline_artifact_digest",
        "candidate_version", "candidate_revision", "candidate_artifact_digest",
    } <= set(inputs["service_artifacts"])
    assert {
        "owner", "platform", "baseline_version", "candidate_version", "sdk_version", "protocol_version",
    } <= set(inputs["client_artifacts"])
    assert {
        "owner", "source_revision", "lock_digest", "baseline_schema_head", "expanded_schema_head", "migration_order",
    } <= set(inputs["owner_migrations"])
    assert {"owner", "suite_id", "fixture_id", "fixture_schema_version"} <= set(inputs["fixture_bindings"])
    assert {"case", "phase", "status", "run_url", "observed_revisions"} <= set(inputs["case_results"])


def test_recovery_scenarios_start_from_the_baseline(manifest):
    assert manifest["scenarios"] == {
        "cutover": ["baseline", "cutover"],
        "interrupted_rollout": ["baseline", "interrupted_rollout"],
        "rollback": ["baseline", "cutover", "code_rollback"],
        "forward_repair": ["baseline", "interrupted_rollout", "forward_repair"],
    }


def test_journeys_reference_owner_suites_and_linked_prerequisites(manifest):
    journeys = {journey["id"]: journey for journey in manifest["journeys"]}
    assert len(journeys) == len(manifest["journeys"])
    assert set(journeys) == {
        "identity_and_org_startup", "edge_route_compatibility", "portal_renter",
        "late_client_and_protocol_compatibility", "plane_gateway_ticket_compatibility",
        "dispatch_and_lease_recovery", "safe_accounting_and_inference",
        "metering_and_archive_replay", "event_delivery_and_replay",
        "authority_decision_compatibility", "owner_schema_version_skew",
    }
    prerequisites = set()
    for journey in journeys.values():
        suites = journey["owner_suites"]
        assert suites and len(suites) == len(set(suites))
        for issue in journey.get("prerequisites", []):
            assert ISSUE.fullmatch(issue)
            prerequisites.add(issue)
    assert prerequisites == {
        "hyperme-sh/controlplane-edge#76", "hyperme-sh/controlplane-portal#200",
        "FyberLabs/infra#1966", "hyperme-sh/orchestrator#29",
        "hyperme-sh/ai-service#41", "hyperme-sh/aiuditor#101",
        "hyperme-sh/controlplane-events#57", "hyperme-sh/contract-authority#10",
        "hyperme-sh/controlplane-db#61",
    }

    pairings = journeys["plane_gateway_ticket_compatibility"]["required_pairings"]
    assert len(pairings) == 4
    assert {tuple(pair) for pair in pairings} == {
        ("baseline_plane", "baseline_gateway"),
        ("baseline_plane", "candidate_gateway"),
        ("candidate_plane", "baseline_gateway"),
        ("candidate_plane", "candidate_gateway"),
    }
