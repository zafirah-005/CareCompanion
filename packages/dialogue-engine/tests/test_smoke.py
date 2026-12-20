"""Smoke test: the package imports cleanly and exposes its version."""

import dialogue_engine


def test_package_imports() -> None:
    assert dialogue_engine.__version__ == "0.1.0"
