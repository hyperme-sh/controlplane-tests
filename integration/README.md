# Cross-service suites

`integration/core/tests` and `integration/core/e2e-tests` retain tests from
the former control-plane workspace. The [owner CI inventory](owner-ci.md)
records their destinations, the cases transferred into active suites, and the
remaining coverage gaps. Root pytest discovery collects `tests/`. Package CI
also runs `tests_tools/` explicitly.

`integration/runtime` runs the retained cross-service suites against an
explicit locked bundle of installed service packages. See
[runtime/README.md](runtime/README.md) for the pin set and the cases that
execute.

The [Hypermesh cutover rehearsal plan](cutover/README.md) defines the minor and
major release harness inputs and links the owner CI cases available to compose.

## Ticket key contract

Package CI renders the [ticket key Compose fixture](../tests_tools/fixtures/ticket-keys/compose.yaml)
with a fresh Ed25519 keypair. Plane receives the base64-encoded 32-byte seed
through a private file mounted at `/run/secrets/ticket-signing-key` and
identified by `HYPERMESH_TICKET_ED25519_PRIVATE_KEY_FILE`. Each gateway receives
the matching raw public key as base64 in `HYPERMESH_TICKET_ED25519_PUBLIC_KEY`.
The contract rejects missing bindings and private key mounts or inline signing
material on gateways. CI checks the rendered fixture without starting
containers or using deployment credentials.

The fixture follows the owner configuration and Decision 16.
[Plane self-host configuration](https://github.com/hyperme-sh/plane/blob/main/selfhost/compose.yaml)
· [Infra gateway configuration](https://github.com/FyberLabs/infra/blob/main/terraform/panopticon-test/files/docker-compose.canonical-gateway.yaml)
· [Decision 16](https://github.com/hyperme-sh/hypermesh-docs/blob/main/decisions/2026-11-27-v0-design-locks.md#16-release-and-compatibility).
