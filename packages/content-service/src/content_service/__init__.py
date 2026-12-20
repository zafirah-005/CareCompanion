"""content-service — versioned approved content library and pre-rendered TTS
audio cache. The Layer 2 (Expression) boundary CLAUDE.md exists to protect:
patient-facing text always comes from here, never a raw string literal
elsewhere, and never a model's own words.

- ``items.py`` / ``versions.py`` — create content, add wording (always
  draft), publish (approve — immutable from then on, per the DB trigger in
  migration 0002).
- ``resolution.py`` — ``resolve_for_speech``, the one sanctioned read path;
  refuses draft content outside development (``config.py``'s
  ``ALLOW_DRAFT_CONTENT`` gate).
- ``audio_store.py`` — where pre-rendered TTS audio is written.
- ``seed/`` — draft seed content: greetings, symptom questions, reminders,
  closings, the four architecture.md refusal paths, and the emergency/wound-
  care/missed-dose items in ``seed/clinical_placeholders.py`` —
  published-source drafts, still pending actual clinical review
  (see that module's docstring).

See docs/phases.md 2.2 for the build order and CLAUDE.md for the constraints
that govern this package.
"""

__version__ = "0.1.0"
