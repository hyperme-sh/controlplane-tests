import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

spec = importlib.util.spec_from_file_location('publication', Path(__file__).resolve().parents[1] / 'scripts/publish_container.py')
publication = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publication)
REVISION = 'a' * 40
IMAGE = 'sha256:' + 'b' * 64
BASE = 'ghcr.io/hyperme-sh/controlplane-tests/runtime'


def test_main_publication_targets_sha_before_latest():
    plan = publication.publication_plan(REVISION, IMAGE)
    assert plan['targets'] == [f'{BASE}:sha-{REVISION}', f'{BASE}:latest']


@pytest.mark.parametrize('revision,image_id', [
    ('short', IMAGE),
    (REVISION, 'sha256:short'),
    ('', IMAGE),
])
def test_invalid_revision_or_image_id_fails(revision, image_id):
    with pytest.raises(ValueError):
        publication.publication_plan(revision, image_id)


@pytest.mark.parametrize('change', [None, 'id', 'revision', 'push', 'remote', 'sha-reuse'])
def test_publish_checks_identity_and_cleans_local_tag(change):
    calls = []
    def run(args, **kwargs):
        calls.append(args)
        check = kwargs.get('check', False)
        if args[1:3] == ['image', 'inspect']:
            return SimpleNamespace(stdout=json.dumps([{'Id': IMAGE if change != 'id' and not (change == 'remote' and args[-1] != IMAGE) else 'wrong',
                'Config': {'Labels': {'org.opencontainers.image.revision': REVISION if change != 'revision' else 'wrong'}}}]))
        if args[1:3] == ['manifest', 'inspect'] and change == 'sha-reuse':
            return SimpleNamespace(returncode=0, stdout='{}', stderr='')
        if args[1:3] == ['manifest', 'inspect']:
            return SimpleNamespace(returncode=1, stdout='', stderr='manifest unknown')
        if args[1] == 'push' and change == 'push':
            raise RuntimeError('push refused')
        if check is True and change == 'remote' and args[1] == 'pull':
            return SimpleNamespace(stdout='', returncode=0)
        return SimpleNamespace(returncode=0, stdout='{}')
    plan = publication.publication_plan(REVISION, IMAGE)
    if change in ('id', 'revision', 'push', 'remote'):
        with pytest.raises((ValueError, RuntimeError)):
            publication.publish(plan, run)
        return
    publication.publish(plan, run)
    if change == 'sha-reuse':
        sha_target = f'{BASE}:sha-{REVISION}'
        assert ['docker', 'manifest', 'inspect', sha_target] in calls
        assert not any(c[1] == 'push' and sha_target in c for c in calls)
    else:
        assert ['docker', 'tag', IMAGE, plan['targets'][0]] in calls


def test_active_publication_is_main_only_with_latest_and_sha():
    root = Path(__file__).resolve().parents[1]
    workflow = (root / '.github/workflows/ghcr-test.yml').read_text()
    triggers = workflow.split('\non:\n', 1)[1].split('\npermissions:', 1)[0]
    assert triggers == '  push:\n    branches: [main]'
    assert "github.ref == 'refs/heads/main'" in workflow
    assert '--publish' in workflow
    assert '--channel' not in workflow
    assert '--channel release' not in workflow
    assert "|| 'ubuntu-24.04'" in workflow
    assert 'cancel-in-progress: false' in workflow
    assert workflow.index('bash scripts/check-container.sh') < workflow.index('docker login')
    assert 'upload-artifact' not in workflow


def test_stale_main_lookup_uses_scoped_authentication():
    root = Path(__file__).resolve().parents[1]
    workflow = (root / '.github/workflows/ghcr-test.yml').read_text()
    assert 'git ls-remote' not in workflow
    assert 'https://api.github.com/repos/hyperme-sh/controlplane-tests/git/ref/heads/main' in workflow
    assert "'Authorization': 'Bearer ' + os.environ['GHCR_TOKEN']" in workflow
    assert 'build_opener(NoRedirects())' in workflow
    assert 'fetch_rc' in workflow
    assert '"$main_sha" != "$GITHUB_SHA"' in workflow


def test_registry_lookup_transient_error_aborts_without_push():
    sha_target = f'{BASE}:sha-{REVISION}'
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        if args[1:3] == ['image', 'inspect']:
            return SimpleNamespace(stdout=json.dumps([{'Id': IMAGE,
                'Config': {'Labels': {'org.opencontainers.image.revision': REVISION}}}]))
        if args[1:3] == ['manifest', 'inspect']:
            return SimpleNamespace(returncode=1, stdout='', stderr='context deadline exceeded')
        return SimpleNamespace(returncode=0, stdout='{}', stderr='')

    with pytest.raises(RuntimeError, match='Registry lookup failed'):
        publication.publish(publication.publication_plan(REVISION, IMAGE), run)
    assert not any(c[1] == 'push' for c in calls)


def test_sha_conflict_aborts_before_touching_latest():
    sha_target = f'{BASE}:sha-{REVISION}'
    latest_target = f'{BASE}:latest'
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        if args[1:3] == ['image', 'inspect']:
            ref = args[-1]
            image_id = 'sha256:' + 'c' * 64 if ref == sha_target else IMAGE
            return SimpleNamespace(stdout=json.dumps([{'Id': image_id,
                'Config': {'Labels': {'org.opencontainers.image.revision': REVISION}}}]))
        if args[1:3] == ['manifest', 'inspect']:
            return SimpleNamespace(returncode=0, stdout='{}', stderr='')
        return SimpleNamespace(returncode=0, stdout='{}', stderr='')

    with pytest.raises(ValueError, match='Published sha tag differs'):
        publication.publish(publication.publication_plan(REVISION, IMAGE), run)
    assert not any(c == ['docker', 'tag', IMAGE, latest_target] for c in calls)
    assert not any(c[1] == 'push' and latest_target in c for c in calls)