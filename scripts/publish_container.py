"""Publish a previously qualified image; authentication is supplied only by CI."""
import argparse
import json
import re
import subprocess

REGISTRY_IMAGE = 'ghcr.io/hyperme-sh/controlplane-tests/runtime'
_MANIFEST_ABSENT = re.compile(
    r'manifest unknown|no such manifest|not found',
    re.IGNORECASE,
)


def publication_plan(revision, image_id):
    if not re.fullmatch(r'[0-9a-f]{40}', revision):
        raise ValueError('Expected full qualified source revision')
    if not re.fullmatch(r'sha256:[0-9a-f]{64}', image_id):
        raise ValueError('Expected qualified local image ID')
    tags = [f'sha-{revision}', 'latest']
    return {'image_id': image_id, 'revision': revision,
            'targets': [REGISTRY_IMAGE + ':' + tag for tag in tags]}


def _inspect_image(ref, run):
    result = run(['docker', 'image', 'inspect', ref],
                 check=True, capture_output=True, text=True)
    inspected, = json.loads(result.stdout)
    return inspected


def _registry_tag_exists(target, run):
    result = run(['docker', 'manifest', 'inspect', target],
                 capture_output=True, text=True)
    if result.returncode == 0:
        return True
    detail = '\n'.join(part for part in (result.stderr, result.stdout) if part).strip()
    if _MANIFEST_ABSENT.search(detail):
        return False
    message = detail or f'docker manifest inspect exited {result.returncode}'
    raise RuntimeError(f'Registry lookup failed for {target}: {message}')


def publish(plan, run=subprocess.run):
    inspected = _inspect_image(plan['image_id'], run)
    if (inspected['Id'] != plan['image_id'] or
            inspected['Config'].get('Labels', {}).get('org.opencontainers.image.revision') != plan['revision']):
        raise ValueError('Qualified image identity or revision changed')
    for target in plan['targets']:
        try:
            tag = target.rsplit(':', 1)[1]
            if tag.startswith('sha-') and _registry_tag_exists(target, run):
                run(['docker', 'pull', target], check=True)
                published = _inspect_image(target, run)
                if published['Id'] != plan['image_id']:
                    raise ValueError('Published sha tag differs from qualified image')
                print(json.dumps({'reused': target, 'image_id': published['Id'],
                                  'registry_digests': published.get('RepoDigests', []),
                                  'revision': plan['revision']}))
                continue
            run(['docker', 'tag', plan['image_id'], target], check=True)
            run(['docker', 'push', target], check=True)
            run(['docker', 'pull', target], check=True)
            published = _inspect_image(target, run)
            if published['Id'] != plan['image_id']:
                raise ValueError('Published tag differs from qualified image')
            print(json.dumps({'published': target, 'image_id': published['Id'],
                              'registry_digests': published.get('RepoDigests', []),
                              'revision': plan['revision']}))
        finally:
            run(['docker', 'image', 'rm', target], check=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--revision', required=True)
    parser.add_argument('--image-id', required=True)
    parser.add_argument('--publish', action='store_true')
    args = parser.parse_args()
    plan = publication_plan(args.revision, args.image_id)
    print(json.dumps(plan, indent=2))
    if args.publish:
        publish(plan)