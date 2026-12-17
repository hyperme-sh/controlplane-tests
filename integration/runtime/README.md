# Disposable cross-service qualification

From the repository root:

```bash
bash scripts/check-owner-integration.sh
```

Python 3.13, Docker, and read access to the immutable Git dependencies in
`pyproject.toml` are required. The script fails when Docker is missing. It
uses no deployed database, Keycloak, Azure, or payment-provider credential.

The collected cases cover:

- user creation producing an ACL policy, and a paid invoice upgrading its tenant
  while Payment's restricted database role isolates the invoice from other
  tenant scopes
- a free listing purchase producing entitlement and metered inference
- shared event wire contracts on the PostgreSQL outbox path
- one marketplace setting read by the pinned consumers
- shared Listing compatibility with and without the optional SKU field
- migrated PostgreSQL connectivity, the tenant GUC, a raw event-store round
  trip, and mocked HTTP

Provider interactions use deterministic doubles. PostgreSQL and the packaged
service code are real. The harness starts PostgreSQL in a disposable container
using `postgres:17.12-alpine@sha256:af0fdbc877fc571fd90e131fc083cd84b6ab35e2123a34192592c016cffb8428`. The script requires every collected case to pass,
with no skips.

Control-plane services publish through their PostgreSQL outboxes for delivery
by the HTTP relay. The retained business flows validate the shared event
envelopes at the PostgreSQL publisher boundary.

`pyproject.toml` pins the revisions this bundle installs, including the
user-service closure. Auth and Payment use revisions with PostgreSQL-backed challenges.
Substituting `main` for the pinned revisions breaks imports.
The lockfile is the tested graph. The run qualifies that bundle and leaves
each service's production dependency graph unchanged.

Provenance of the retained cases is controlplane-tests revision
`943df6f85ac9650dc2944ab5ec9e6ab793f3003a`. The database fixture fetches
the `controlplane-db` version tag from `uv.lock` and checks the checkout
against the resolved revision. It runs the checkout's migration command
in a separate Python process against disposable PostgreSQL, using the
default owner chains. The fixture then uses ACL's shared-schema installer
for the event inbox and outbox and applies the packaged Marketplace and AI
accounting migrations. Service tests continue to import installed packages.

The Payment test provisions its own schema with a nonprivileged login. The
fixture checks out the Payment tag recorded in `uv.lock` and verifies its
resolved commit. It stages the same owner migration CLI and baseline that
Payment includes in its runtime image alongside a temporary copy of the
installed Payment package. It runs the CLI with the fixture login in a separate
process. CI uses its existing read-only Git access for the Payment checkout.
