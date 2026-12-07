"""Initialize disposable schemas using the owners' version-tagged migrations."""

from contextlib import contextmanager
from importlib import resources
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from urllib.parse import urlsplit


REPOSITORY = "https://github.com/hyperme-sh/controlplane-db.git"
PAYMENT_REPOSITORY = "https://github.com/hyperme-sh/payment-service.git"
LOCKFILE = Path(__file__).resolve().parents[1] / "uv.lock"


@contextmanager
def _owner_checkout(package_name: str, repository: str, lockfile: Path):
    packages = tomllib.loads(lockfile.read_text(encoding="utf-8"))["package"]
    package, = (item for item in packages if item["name"] == package_name)
    source = urlsplit(package["source"]["git"])
    tag = source.query.removeprefix("rev=")
    if (
        source._replace(query="", fragment="").geturl() != repository
        or source.query != f"rev={tag}"
        or not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag)
        or not re.fullmatch(r"[0-9a-f]{40}", source.fragment)
    ):
        raise ValueError(f"Expected a version-tagged {package_name} source in uv.lock")

    git_env = {
        "PATH": os.environ.get("PATH", os.defpath),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }
    if (
        repository == PAYMENT_REPOSITORY
        and os.environ.get("GIT_CONFIG_COUNT") == "1"
        and os.environ.get("GIT_CONFIG_KEY_0") == "http.https://github.com/hyperme-sh/.extraheader"
        and (header := os.environ.get("GIT_CONFIG_VALUE_0"))
    ):
        # Scope Infra's existing read-only Git header to the Payment repository.
        git_env.update(
            GIT_CONFIG_COUNT="1",
            GIT_CONFIG_KEY_0=f"http.{repository}.extraheader",
            GIT_CONFIG_VALUE_0=header,
        )
    with tempfile.TemporaryDirectory(prefix=f"owner-stack-{package_name}-") as directory:
        subprocess.run(
            ["git", "-c", "credential.helper=", "clone", "--quiet", "--depth", "1",
             "--single-branch", "--branch", tag, repository, "."],
            cwd=directory, env=git_env, check=True, timeout=120,
        )
        revision = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=directory, env=git_env, text=True, timeout=10,
        ).strip()
        if revision != source.fragment:
            raise ValueError(f"{package_name} tag does not match the resolved commit in uv.lock")
        yield Path(directory)


def upgrade_database(database_url: str, lockfile: Path = LOCKFILE) -> None:
    with _owner_checkout("controlplane-db", REPOSITORY, lockfile) as directory:
        subprocess.run(
            [sys.executable, "-P", "-m", "controlplane_db.migrations", "upgrade"],
            cwd=str(directory), check=True, timeout=180,
            env={
                "PATH": os.environ.get("PATH", os.defpath),
                "PYTHONPATH": str(directory / "src"),
                "PYTHONDONTWRITEBYTECODE": "1",
                "DATABASE_URL": database_url,
            },
        )


def install_payment_schema(database_url: str, lockfile: Path = LOCKFILE) -> None:
    """Stage Payment's image-local migration bundle alongside its installed wheel."""
    with _owner_checkout("payment-service", PAYMENT_REPOSITORY, lockfile) as directory:
        # Stage the same two resources as Payment's selfhost/prepare-runtime.py.
        source = directory / "src" / "payment_service"
        staging = directory / "bundle"
        package = staging / "payment_service"
        shutil.copytree(resources.files("payment_service"), package)
        shutil.copy2(source / "migrate.py", package / "migrate.py")
        (package / "migrations").mkdir(exist_ok=True)
        shutil.copy2(source / "migrations" / "0001.sql", package / "migrations" / "0001.sql")

        url_file = directory / "payment-database-url"
        url_file.touch(mode=0o600, exist_ok=False)
        url_file.write_text(database_url, encoding="utf-8")
        subprocess.run(
            [sys.executable, "-P", "-m", "payment_service.migrate",
             "--database-url-file", str(url_file)],
            cwd=staging,
            check=True,
            timeout=180,
            env={
                "PATH": os.environ.get("PATH", os.defpath),
                "PYTHONPATH": str(staging),
                "PYTHONDONTWRITEBYTECODE": "1",
            },
        )


def install_service_schema(database_url: str) -> None:
    """Apply packaged service migrations to the shared disposable schema."""
    from acl_service.migrate import install as install_acl
    from sqlalchemy import create_engine

    engine = create_engine(database_url)
    try:
        # The shared-schema installer supplies the inbox and outbox used by
        # the owner stack.
        install_acl(engine, runtime_roles=())
        with engine.begin() as connection:
            for package in ("marketplace_service", "ai_service"):
                migration = resources.files(package).joinpath("migrations", "0001_accounting.sql")
                connection.exec_driver_sql(migration.read_text(encoding="utf-8"))
    finally:
        engine.dispose()
