# Release compatibility

This component's declared release line is **0.2**. Owner CI checks
the tracked version policy on pull requests, main updates and tag pushes.
Patch versions advance independently and preserve the accepted package contract.

Use a version tag to identify a release and the whole-artifact digest to verify
its bytes. Package CI checks the current source, wheel and wheel rebuilt from
the source distribution. Preserve immutable published artifacts. See [Releasing](releasing.md) for the current
publication channels.

Spanopticon consumes published component artifacts in its own [release and
qualification flow](https://github.com/hyperme-sh/spanopticon/blob/main/docs/releases.md).

The archived release record preserves the original source revision and published asset digests. [Historical provenance](https://github.com/hyperme-sh/controlplane-tests/blob/10e69bcb1d07a19d34e030d32a7f5e41dc00390f/releases/accepted/provenance.json)
