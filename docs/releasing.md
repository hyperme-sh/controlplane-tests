# Releasing controlplane-tests

This repository has no package or wheel distribution and no standalone container image. The qualified GHCR consumer image is `ghcr.io/hyperme-sh/controlplane-tests/runtime`, tagged on main as `latest` and `sha-<40-character-git-sha>`.

Pull-request version policy still checks the declared version line. The owner version policy also runs on tag pushes. The former package release-channel workflow has been removed.

Public container publication and the remaining Apache repositories are tracked in [FyberLabs/infra#993](https://github.com/FyberLabs/infra/issues/993).