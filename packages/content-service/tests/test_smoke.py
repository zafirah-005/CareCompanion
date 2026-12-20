"""Smoke test: the package imports cleanly and exposes its version."""

import content_service


def test_package_imports() -> None:
    assert content_service.__version__ == "0.1.0"
