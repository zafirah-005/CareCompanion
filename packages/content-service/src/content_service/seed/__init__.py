"""Draft seed content — see docs/status.md and each module's docstring for
what's real (safe, generic, cited-source phrasing) versus a clinical-content
gap marker. Every item here is created as ``approval_state=draft``.

Machine-translated ``mr``/``hi`` is now allowed (constraint changed
2026-09-09; previously a missing translation was treated as safer than an
unverifiable one). Every non-clinical-placeholder module supplies ``body_mr``
and ``body_hi`` alongside the English ``body``, and ``run.seed_all`` seeds all
three languages, still as draft — machine translation is not clinician/
native-speaker review, so approval still has to happen separately.
``clinical_placeholders.py`` is unchanged: those four items stay English-only
placeholder markers pending clinician authorship, not translation.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class SeedItem:
    key: str
    kind: str
    body: str
    body_mr: str | None = None
    body_hi: str | None = None
    variables: tuple[str, ...] = field(default_factory=tuple)
