"""Contract tests for literal image selection rules."""

from pathlib import Path
import runpy
import unittest


CHECKER = runpy.run_path(str(Path(__file__).with_name("check-image-tags.py")))
DIGEST = "sha256:" + "a" * 64


def matching_lines(selector, text):
    return [number for number, value in CHECKER[selector](text.splitlines())
            if CHECKER["rejected_selector"](value)]


class ImageSelectorTests(unittest.TestCase):
    def test_postgres_security_pins(self):
        for image in ("postgres:17.12", "postgres:17.12-alpine"):
            with self.subTest(image=image):
                self.assertEqual(matching_lines("yaml_selectors", f"image: '{image}@{DIGEST}'"), [])

    def test_digest_exception_requires_complete_postgres_17_12_pin(self):
        for selector in (
            f"postgres:17.11@{DIGEST}",
            f"postgres:17.120@{DIGEST}",
            f"postgres:17@{DIGEST}",
            f"postgres@{DIGEST}",
            f"registry.example/postgres:17.12@{DIGEST}",
            f"redis:17.12@{DIGEST}",
            f"postgres:17.12@{DIGEST[:-1]}",
            f"postgres:17.12@{DIGEST}0",
        ):
            with self.subTest(selector=selector):
                self.assertEqual(matching_lines("yaml_selectors", f"image: {selector}"), [1])

    def test_dockerfile_selectors(self):
        lines = [
            "FROM python:3.13-slim-bookworm AS build",
            f"# FROM python@{DIGEST}",
            f"LABEL org.opencontainers.image.base.digest={DIGEST}",
            f"ARG BASE=python:3.13@{DIGEST}",
            "FROM --platform=$TARGETPLATFORM \\",
            f"    python@{DIGEST}",
            f"COPY --from=registry.example/uv@{DIGEST} /uv /bin/uv",
            "COPY --from=build /app /app",
        ]
        self.assertEqual(matching_lines("docker_selectors", "\n".join(lines)), [4, 5, 7])

    def test_yaml_selectors(self):
        lines = [
            "services:",
            "  postgres:",
            "    image: postgres:17",
            f"    recorded_digest: {DIGEST}",
            f"    image: ${{POSTGRES_IMAGE:-postgres:17@{DIGEST}}}",
            f"    # image: postgres@{DIGEST}",
            "  job:",
            "    container: >-",
            f"      'python:3.13@{DIGEST}'",
            f"    container: {{ image: 'python:3.13@{DIGEST}', options: --init }}",
            f"    - uses: docker://alpine@{DIGEST}",
            "    - uses: actions/checkout@0123456789abcdef0123456789abcdef01234567",
            f"    image: {DIGEST}",
            f"    container: {{ image: python:3.13, env: {{ RECORD: '{DIGEST}' }} }}",
        ]
        self.assertEqual(matching_lines("yaml_selectors", "\n".join(lines)), [5, 8, 10, 11, 13])


if __name__ == "__main__":
    unittest.main()
