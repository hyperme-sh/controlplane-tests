import base64
import json
import os
from pathlib import Path
import secrets
import stat
import subprocess

import pytest


COMPOSE = Path(__file__).resolve().parent / "fixtures" / "ticket-keys" / "compose.yaml"
SIGNING_FILE = "HYPERMESH_TICKET_ED25519_PRIVATE_KEY_FILE"
PUBLIC_KEY = "HYPERMESH_TICKET_ED25519_PUBLIC_KEY"
HOST_SIGNING_FILE = "PLANE_TICKET_SIGNING_KEY_FILE"
# RFC 8410 DER headers for a 32-byte Ed25519 seed and raw public key.
PRIVATE_KEY_HEADER = bytes.fromhex("302e020100300506032b657004220420")
PUBLIC_KEY_HEADER = bytes.fromhex("302a300506032b6570032100")


def public_key_from_seed(seed: bytes) -> bytes:
    assert len(seed) == 32
    result = subprocess.run(
        ["openssl", "pkey", "-inform", "DER", "-pubout", "-outform", "DER"],
        input=PRIVATE_KEY_HEADER + seed,
        capture_output=True,
        check=True,
        timeout=10,
    ).stdout
    assert result.startswith(PUBLIC_KEY_HEADER)
    public_key = result[len(PUBLIC_KEY_HEADER):]
    assert len(public_key) == 32
    return public_key


@pytest.fixture
def ticket_inputs(tmp_path):
    seed = secrets.token_bytes(32)
    signing_file = tmp_path / "ticket-signing-key"
    signing_file.touch(mode=0o600, exist_ok=False)
    signing_file.write_bytes(base64.b64encode(seed))
    return {
        HOST_SIGNING_FILE: str(signing_file),
        PUBLIC_KEY: base64.b64encode(public_key_from_seed(seed)).decode("ascii"),
    }


def render_overlay(directory, inputs):
    return subprocess.run(
        ["docker", "compose", "--project-directory", str(directory),
         "--env-file", os.devnull, "-f", str(COMPOSE), "config", "--format", "json"],
        env={"PATH": os.environ.get("PATH", os.defpath), **inputs},
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_plane_alone_gets_private_key_file(tmp_path, ticket_inputs):
    rendered = render_overlay(tmp_path, ticket_inputs)
    rendered.check_returncode()
    overlay = json.loads(rendered.stdout)
    plane = overlay["services"]["plane"]

    signing_mount, = plane["secrets"]
    assert signing_mount["source"] == "ticket-signing-key"
    assert plane["environment"] == {SIGNING_FILE: signing_mount["target"]}
    assert signing_mount["target"] == "/run/secrets/ticket-signing-key"
    signing_file = Path(overlay["secrets"][signing_mount["source"]]["file"])
    assert signing_file == Path(ticket_inputs[HOST_SIGNING_FILE])
    assert stat.S_IMODE(signing_file.stat().st_mode) == 0o600
    encoded_seed = signing_file.read_bytes()
    plane_public_key = public_key_from_seed(base64.b64decode(encoded_seed, validate=True))

    assert set(overlay["services"]) == {"plane", "gateway-a", "gateway-b"}
    for name in ("gateway-a", "gateway-b"):
        gateway = overlay["services"][name]
        assert not gateway.get("secrets")
        assert not gateway.get("volumes")
        assert not gateway.get("configs")
        assert set(gateway["environment"]) == {PUBLIC_KEY}
        assert base64.b64decode(gateway["environment"][PUBLIC_KEY], validate=True) == plane_public_key
    if encoded_seed.decode("ascii") in rendered.stdout:
        pytest.fail("The rendered overlay contains inline ticket signing material")


@pytest.mark.parametrize("required", [HOST_SIGNING_FILE, PUBLIC_KEY])
def test_ticket_overlay_requires_both_key_bindings(tmp_path, ticket_inputs, required):
    del ticket_inputs[required]
    rendered = render_overlay(tmp_path, ticket_inputs)
    assert rendered.returncode != 0
    assert required in rendered.stderr
