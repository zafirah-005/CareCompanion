"""Smoke test: the package imports cleanly and exposes its version."""

import reporting


def test_package_imports() -> None:
    assert reporting.__version__ == "0.1.0"
