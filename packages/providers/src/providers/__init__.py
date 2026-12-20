"""Shared external-provider interfaces.

CLAUDE.md: "Every external provider sits behind a Protocol/interface." This
package is that shared home — used by ``scripts/bakeoff`` (a batch harness,
via a local path dependency; it deliberately stays outside the uv workspace)
and by ``voice-runner`` (the live pipeline, a workspace member) so the two
never carry their own copies of the same interface.
"""
