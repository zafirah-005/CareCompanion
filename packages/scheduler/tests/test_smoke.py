"""Smoke test: the package imports cleanly and exposes its version."""

import scheduler


def test_package_imports() -> None:
    assert scheduler.__version__ == "0.1.0"
