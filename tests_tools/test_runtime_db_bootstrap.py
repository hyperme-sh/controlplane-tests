from pathlib import Path
import runpy
import subprocess
import sys
import tomllib
from unittest.mock import patch

import pytest


RUNTIME = Path(__file__).resolve().parents[1] / "integration/runtime"
upgrade_database = runpy.run_path(str(RUNTIME / "tests/db_bootstrap.py"))["upgrade_database"]
REPOSITORY = "https://github.com/hyperme-sh/controlplane-db.git"
REVISION = "a" * 40
DATABASE_URL = "postgresql+psycopg://fixture@127.0.0.1:5432/test"


def write_lock(directory, source):
    lock = directory / "uv.lock"
    lock.write_text(f'[[package]]\nname = "controlplane-db"\nsource = {{ git = "{source}" }}\n')
    return lock


def test_bootstrap_runs_owner_cli_in_separate_process(monkeypatch):
    lock = RUNTIME / "uv.lock"
    packages = tomllib.loads(lock.read_text())["package"]
    package, = (item for item in packages if item["name"] == "controlplane-db")
    _, tag, revision = package["source"]["git"].replace("?rev=", "#").split("#")
    monkeypatch.setenv("GH_TOKEN", "must-not-inherit")
    monkeypatch.setenv("PYTHONPATH", "/other-checkout")
    with patch.object(subprocess, "run") as run, patch.object(
        subprocess, "check_output", return_value=revision + "\n"
    ) as rev_parse:
        upgrade_database(DATABASE_URL, lock)

    clone, migrate = run.call_args_list
    assert clone.args[0][-4:] == ["--branch", tag, REPOSITORY, "."]
    assert rev_parse.call_args.args[0] == ["git", "rev-parse", "HEAD"]
    assert rev_parse.call_args.kwargs["env"] == clone.kwargs["env"]
    assert "GH_TOKEN" not in clone.kwargs["env"]
    assert "DATABASE_URL" not in clone.kwargs["env"]
    assert migrate.args[0] == [sys.executable, "-P", "-m", "controlplane_db.migrations", "upgrade"]
    assert migrate.kwargs["env"]["PYTHONPATH"] == str(Path(clone.kwargs["cwd"]) / "src")
    assert migrate.kwargs["env"]["DATABASE_URL"] == DATABASE_URL
    assert "GH_TOKEN" not in migrate.kwargs["env"]
    assert not Path(clone.kwargs["cwd"]).exists()


@pytest.mark.parametrize("source", [
    f"{REPOSITORY}?rev={REVISION}#{REVISION}",
    f"https://example.invalid/controlplane-db.git?rev=v0.1.0#{REVISION}",
])
def test_bootstrap_rejects_non_owner_or_untagged_source(tmp_path, source):
    lock = write_lock(tmp_path, source)
    with patch.object(subprocess, "run") as run, pytest.raises(ValueError, match="version-tagged"):
        upgrade_database(DATABASE_URL, lock)
    run.assert_not_called()


def test_bootstrap_refuses_changed_tag(tmp_path):
    lock = write_lock(tmp_path, f"{REPOSITORY}?rev=v0.1.0#{REVISION}")
    with patch.object(subprocess, "run") as run, patch.object(
        subprocess, "check_output", return_value="b" * 40
    ):
        with pytest.raises(ValueError, match="does not match"):
            upgrade_database(DATABASE_URL, lock)
    assert run.call_count == 1
    assert "clone" in run.call_args.args[0]
