"""Plain-words alert reasons. The implementation lives in ``rules_engine.explain``
(pure formatting, no database), so the rules-engine benchmark can use it; this
module keeps care-api's import path."""

from __future__ import annotations

from rules_engine.explain import DRAFT_KEY_PREFIX, DRAFT_NOTICE, explain_alert, is_draft_rule

__all__ = ["DRAFT_KEY_PREFIX", "DRAFT_NOTICE", "explain_alert", "is_draft_rule"]
