#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../integration/runtime"
unset PYTHONPATH UV_NO_SYNC SKIP_TESTCONTAINERS
docker info >/dev/null
# Build only this checkout and dependencies from locked owner Git commits.
wheel_args=$(python3 - <<'PYTHON'
import re
import tomllib
from pathlib import Path

owner_git = re.compile(r"https://github\.com/hyperme-sh/[a-z0-9-]+\.git\?[^#]+#[0-9a-f]{40}")
lock = tomllib.loads(Path("uv.lock").read_text())
for package in lock["package"]:
    source = package["source"]
    if source in ({"editable": "."}, {"virtual": "."}) or owner_git.fullmatch(source.get("git", "")):
        continue
    print(f"--no-build-package={package['name']}")
PYTHON
)
mapfile -t wheel_only < <(printf '%s' "$wheel_args")
uv sync --frozen --python 3.13 "${wheel_only[@]}"
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
# All runtime dependencies are immutable installed distributions, not a sibling checkout.
status=0
uv run --no-sync pytest -q --junitxml="$scratch/owner-integration.xml" || status=$?
if [[ -n "${TEST_EVIDENCE_DIR:-}" && -s "$scratch/owner-integration.xml" ]]; then
  mkdir -p "$TEST_EVIDENCE_DIR"
  cp "$scratch/owner-integration.xml" "$TEST_EVIDENCE_DIR/"
fi
if (( status != 0 )); then
  exit "$status"
fi
python3 - "$scratch/owner-integration.xml" <<'PY'
from xml.etree import ElementTree
import sys
root = ElementTree.parse(sys.argv[1]).getroot()
cases = list(root.iter('testcase'))
assert cases, 'No integration tests executed'
assert not any(list(root.iter(tag)) for tag in ('skipped', 'error', 'failure')), 'Integration did not fully execute'
print(f'{len(cases)} owner integration cases passed without skips')
PY
