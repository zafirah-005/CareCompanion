"""reporting — Care Progress scoring, 7-day and 30-day rollups (PR-01).

Pure by design, same discipline as ``rules_engine``: no I/O, no clock, no
randomness, no model. ``scoring.score_day`` turns one day's component facts
into a 0-100 score; ``trends.compute_trend`` compares scores across a
trailing window. Gathering the facts from the database and persisting the
result is care-api's job (``care_api.services.progress``), not this
package's — see CLAUDE.md.
"""

__version__ = "0.1.0"
