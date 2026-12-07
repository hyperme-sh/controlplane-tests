import ast
from pathlib import Path
import re
import tomllib


INTEGRATION_ROOT = Path(__file__).resolve().parents[1] / "integration"
REDIS_IMAGE = re.compile(r"(?:^|/)redis(?=[:@]|$)", re.IGNORECASE)
REDIS_REQUIREMENT = re.compile(r"^redis\b", re.IGNORECASE)


def test_harness_does_not_import_or_start_redis():
    for path in INTEGRATION_ROOT.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
            if isinstance(node, ast.Import):
                assert all("redis" not in item.name.split(".") for item in node.names), path
            if isinstance(node, ast.ImportFrom):
                assert "redis" not in (node.module or "").split("."), path
                assert all(item.name != "RedisContainer" for item in node.names), path
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert not REDIS_IMAGE.search(node.value), path


def test_harness_declares_no_redis_dependency():
    for path in INTEGRATION_ROOT.rglob("pyproject.toml"):
        project = tomllib.loads(path.read_text(encoding="utf-8"))["project"]
        assert not any(REDIS_REQUIREMENT.match(dep) for dep in project.get("dependencies", [])), path


def test_harness_resolved_lock_has_no_redis_dependency():
    for path in INTEGRATION_ROOT.rglob("uv.lock"):
        packages = tomllib.loads(path.read_text(encoding="utf-8"))["package"]
        assert all(package["name"] != "redis" for package in packages), path


def test_owner_stack_uses_no_dependency_overrides():
    runtime = INTEGRATION_ROOT / "runtime"
    project = tomllib.loads((runtime / "pyproject.toml").read_text(encoding="utf-8"))
    lock = tomllib.loads((runtime / "uv.lock").read_text(encoding="utf-8"))
    assert not project["tool"]["uv"].get("override-dependencies")
    assert not lock.get("manifest", {}).get("overrides")
