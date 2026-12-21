# controlplane-tests agent notes

Standing operating rules live in [FyberLabs/infra/AGENTS.md](https://github.com/FyberLabs/infra/blob/main/AGENTS.md), including **R6** (no manual integration/e2e on shared resources) and **R57** (Contract-then-spec cross-repo PR ordering). Architecture, roadmap, and temporary v0 limits are in [hyperme-sh/docs](https://github.com/hyperme-sh/docs) (especially the [v0+ design paper](https://github.com/hyperme-sh/docs/blob/main/design/v0-plus-design-paper.md)). Do not restate global rules here (**R1**).

## What this repository is

Apache-2.0 fixture library (`spanopticon-tests`, release line **0.2** in `pyproject.toml`) plus a qualified GHCR consumer image at `ghcr.io/hyperme-sh/controlplane-tests/runtime`. There is no standalone service endpoint; consumers supply commands. The retained trees under [`integration/`](integration/README.md) are cross-service suites exercised by [hyperme-sh/spanopticon](https://github.com/hyperme-sh/spanopticon) workflows ([`test-vm-nightly.yml`](https://github.com/hyperme-sh/spanopticon/blob/main/.github/workflows/test-vm-nightly.yml), [`startup-nightly.yml`](https://github.com/hyperme-sh/spanopticon/blob/main/.github/workflows/startup-nightly.yml), [`spanopticon-integration.yml`](https://github.com/hyperme-sh/spanopticon/blob/main/.github/workflows/spanopticon-integration.yml)), dispatched from Infra’s VPN cron scheduler ([#5190](https://github.com/FyberLabs/infra/issues/5190)); see [`integration/owner-ci.md`](integration/owner-ci.md).

## Local verification

- Unit and contract tests only on PRs: `bash scripts/check-package.sh` with `TEST_DATABASE_URL` set to disposable PostgreSQL (see [README.md](README.md)).
- Default pytest collection is `tests/` and `tests_tools/`; do not run `integration/` integration or e2e suites by hand on shared hosts or VMs (**R6**).
- Container qualification on main merges: `.github/workflows/ghcr-test.yml` (after `scripts/check-package.sh` and `scripts/check-container.sh`).

## Container publication (this repo)

On push to `main`, when the commit is the current `main` tip, CI publishes the qualified image as **`latest`** and immutable **`sha-<40-char-git-sha>`** only. No environment-channel aliases (`:test`, `:prod`, `:staging`, `:dev`). Version git tags and GitHub releases are not created from this repository’s workflows.

## Component layout

Consumers install the wheel or pull the runtime image; components do not import workflows from parent repositories. Publication tracking for the wider effort: [FyberLabs/infra#993](https://github.com/FyberLabs/infra/issues/993).