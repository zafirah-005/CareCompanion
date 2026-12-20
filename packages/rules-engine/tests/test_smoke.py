"""Smoke test: the package imports cleanly and exposes its version."""

import rules_engine


def test_package_imports() -> None:
    assert rules_engine.__version__ == "0.1.0"
