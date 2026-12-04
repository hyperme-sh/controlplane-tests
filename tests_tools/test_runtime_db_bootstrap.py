from pathlib import Path
import runpy
import subprocess
import sys
import tomllib
from types import ModuleType
from unittest.mock import MagicMock, call, patch

import pytest


RUNTIME = Path(__file__).resolve().parents[1] / "integration/runtime"
bootstrap = runpy.run_path(str(RUNTIME / "tests/db_bootstrap.py"))
upgrade_database = bootstrap["upgrade_database"]
install_service_schema = bootstrap["install_service_schema"]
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


def test_service_schema_uses_packaged_owner_migrations(tmp_path, monkeypatch):
    migrate = ModuleType("acl_service.migrate")
    calls = MagicMock()
    migrate.install = calls.install_acl
    monkeypatch.setitem(sys.modules, "acl_service.migrate", migrate)
    engine = calls.create_engine.return_value
    for package in ("marketplace_service", "ai_service"):
        directory = tmp_path / package / "migrations"
        directory.mkdir(parents=True)
        (directory / "0001_accounting.sql").write_text(f"-- {package}\n")
    with patch("sqlalchemy.create_engine", calls.create_engine), patch(
        "importlib.resources.files", side_effect=lambda package: tmp_path / package
    ) as resources:
        install_service_schema(DATABASE_URL)

    assert resources.call_args_list == [call("marketplace_service"), call("ai_service")]
    assert calls.mock_calls == [
        call.create_engine(DATABASE_URL),
        call.install_acl(engine, runtime_roles=()),
        call.create_engine().begin(),
        call.create_engine().begin().__enter__(),
        call.create_engine().begin().__enter__().exec_driver_sql("-- marketplace_service\n"),
        call.create_engine().begin().__enter__().exec_driver_sql("-- ai_service\n"),
        call.create_engine().begin().__exit__(None, None, None),
        call.create_engine().dispose(),
    ]
