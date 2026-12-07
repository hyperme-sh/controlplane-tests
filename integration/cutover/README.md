# Hypermesh cutover rehearsal

The [harness input manifest](hypermesh.toml) defines the inputs for a minor or
major TEST rehearsal and names the existing owner suites that can supply
component coverage. Package CI checks the scope, required inputs, recovery
sequences and Plane/Gateway version pairings. Infra owns scheduled registration
and the coordinated app cutover. [Control Plane Tests #45](https://github.com/hyperme-sh/controlplane-tests/issues/45) · [Infra #1967](https://github.com/FyberLabs/infra/issues/1967) · [Infra #1968](https://github.com/FyberLabs/infra/issues/1968)

## Prerequisites

| Open prerequisite | What the full rehearsal still needs |
| --- | --- |
| [Edge #76](https://github.com/hyperme-sh/controlplane-edge/issues/76) | Ingress and origin attribution, old and new route contracts, and recovery on the declared Edge. |
| [Portal #200](https://github.com/hyperme-sh/controlplane-portal/issues/200) | Login, org switch and renter browser journeys with old and new backend/frontend combinations, plus interrupted sessions and rollback. |
| [Infra #1966](https://github.com/FyberLabs/infra/issues/1966) | Prior and candidate released clients in declared TEST cohorts, with the supported hardware, distribution and recovery bindings. |
| [AI #41](https://github.com/hyperme-sh/ai-service/issues/41) | Revision-attributed bounded inference, cancellation, prior-client compatibility and rollback. |
| [AIuditor #101](https://github.com/hyperme-sh/aiuditor/issues/101) | Baseline and candidate ingestion, redacted retrieval, archive replay and schema rollback coverage without customer meter changes. |
| [Orchestrator #29](https://github.com/hyperme-sh/orchestrator/issues/29) | Mixed-version dispatch, cancellation, lease expiry and state recovery after interruption. |
| [DB #61](https://github.com/hyperme-sh/controlplane-db/issues/61) | Owner vectors for prior/current schema consumers, ordered expansion, interruption and forward repair. |

[Events #57](https://github.com/hyperme-sh/controlplane-events/issues/57#issuecomment-7022599443)
and [Contract Authority #10](https://github.com/hyperme-sh/contract-authority/issues/10#issuecomment-7021299997)
are completed prerequisites. Their owner tests provide component coverage for
delivery and replay and for contract decisions. Existing
[`schema-auth` and `schema-payment` jobs](https://github.com/FyberLabs/infra/blob/main/docs/testing/nightly/schema-canary.md)
also provide bounded schema-skew and recovery coverage. The full rehearsal
still needs a registered Infra schedule and results for the composed journeys.
Infra's [suite catalog](https://github.com/FyberLabs/infra/blob/6b2541be4e0e528209e57ac0c2c74222654a13bc/config/nightly/suites.json)
lists the referenced owner jobs.

## Scheduled TEST cases

- **Baseline and cutover.** Record the baseline and candidate artifacts,
  supported client and protocol versions, owner schema heads and migration
  order, and fixture bindings. The running TEST services follow their moving
  channels. Use observed revisions to attribute each case. Run identity and
  org startup, Edge and Portal renter flows, dispatch and leases, and bounded
  synthetic accounting against the declared fixtures.
- **Late clients and ticket compatibility.** Exercise prior and candidate
  clients against supported service revisions. Verify all declared Plane signer
  and Gateway verifier pairings with disposable Ed25519 keys. Record the SDK
  and protocol version used by each case.
- **Interrupted rollout and forward repair.** Interrupt at the declared
  transition and verify persisted progress, previously committed events and
  lease state. Resume the owner path, verify forward repair and replay the
  operation to check that it applies once.
- **Code rollback.** Return to the prior code with the expanded schema in place.
  Verify reads and writes from supported peers and check that tenant bindings,
  leases and accounting state are preserved. Keep schema contraction deferred
  through the burn-in window.

The Infra runner records each case, phase, run link, observed revisions and
outcome. A missing client, fixture, binding or safe interruption point is a
blocked case. An unavailable predecessor blocks dependent cases. Where a
production observation is needed, use the owner's authorized workflow and
release process.
