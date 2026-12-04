"""Initialize the disposable database using the DB owner's tagged CLI."""

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tomllib
from urllib.parse import urlsplit


REPOSITORY = "https://github.com/hyperme-sh/controlplane-db.git"
LOCKFILE = Path(__file__).resolve().parents[1] / "uv.lock"


def upgrade_database(database_url: str, lockfile: Path = LOCKFILE) -> None:
    packages = tomllib.loads(lockfile.read_text(encoding="utf-8"))["package"]
    package, = (item for item in packages if item["name"] == "controlplane-db")
    source = urlsplit(package["source"]["git"])
    tag = source.query.removeprefix("rev=")
    if (
        source._replace(query="", fragment="").geturl() != REPOSITORY
        or source.query != f"rev={tag}"
        or not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag)
        or not re.fullmatch(r"[0-9a-f]{40}", source.fragment)
    ):
        raise ValueError("Expected a version-tagged controlplane-db source in uv.lock")

    path = os.environ.get("PATH", os.defpath)
    git_env = {
        "PATH": path,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }
    with tempfile.TemporaryDirectory(prefix="owner-stack-db-") as directory:
        subprocess.run(
            ["git", "-c", "credential.helper=", "clone", "--quiet", "--depth", "1",
             "--single-branch", "--branch", tag, REPOSITORY, "."],
            cwd=directory, env=git_env, check=True, timeout=120,
        )

        revision = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=directory, env=git_env, text=True, timeout=10,
        ).strip()
        if revision != source.fragment:
            raise ValueError("controlplane-db tag does not match the resolved commit in uv.lock")

        subprocess.run(
            [sys.executable, "-P", "-m", "controlplane_db.migrations", "upgrade"],
            cwd=directory, check=True, timeout=180,
            env={
                "PATH": path,
                "PYTHONPATH": str(Path(directory) / "src"),
                "PYTHONDONTWRITEBYTECODE": "1",
                "DATABASE_URL": database_url,
            },
        )


def install_service_schema(database_url: str) -> None:
    """Apply packaged service migrations to the shared disposable schema."""
    from importlib.resources import files

    from acl_service.migrate import install as install_acl
    from sqlalchemy import create_engine

    engine = create_engine(database_url)
    try:
        # The shared-schema installer supplies the inbox and outbox used by
        # the owner stack.
        install_acl(engine, runtime_roles=())
        with engine.begin() as connection:
            for package in ("marketplace_service", "ai_service"):
                migration = files(package).joinpath("migrations", "0001_accounting.sql")
                connection.exec_driver_sql(migration.read_text(encoding="utf-8"))
    finally:
        engine.dispose()
