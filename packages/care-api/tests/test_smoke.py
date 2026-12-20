"""Smoke test: the package imports cleanly and exposes its version."""

import care_api


def test_package_imports() -> None:
    assert care_api.__version__ == "0.1.0"
