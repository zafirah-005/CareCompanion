"""Smoke test: the package imports cleanly and exposes its version."""

import voice_runner


def test_package_imports() -> None:
    assert voice_runner.__version__ == "0.1.0"
