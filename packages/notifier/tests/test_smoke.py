"""Smoke test: the package imports cleanly and exposes its version."""

import notifier


def test_package_imports() -> None:
    assert notifier.__version__ == "0.1.0"
