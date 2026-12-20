"""scheduler — Temporal workflows: one per patient programme, a child workflow per call attempt.

See docs/phases.md for the build order (3.3) and CLAUDE.md for the
constraints that govern this package. ``workflows.py`` sequences activities
around timers and signals; the actual gate/retry decisions live in the pure
``gating``/``retry``/``call_config`` modules, not here.
"""

__version__ = "0.1.0"
