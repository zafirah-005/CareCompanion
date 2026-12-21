"""The set of fact paths the rule builder can offer a clinician to pick from.

Static entries (adherence/contact/progress) always exist; symptom/vital entries
are discovered from whatever ``SymptomsConfig``/``VitalsConfig`` rows exist
across all care programmes, since those keys are clinician-configured, not
fixed in code.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.models import SymptomsConfig, VitalsConfig
from care_api.schemas.rules import FactCatalog, FactCatalogEntry

_STATIC_ENTRIES: tuple[FactCatalogEntry, ...] = (
    FactCatalogEntry(
        path="adherence.taken_streak_days",
        label="Consecutive days doses taken",
        value_kind="number",
        group="adherence",
    ),
    FactCatalogEntry(
        path="adherence.missed_count_7d",
        label="Doses missed (last 7 days)",
        value_kind="number",
        group="adherence",
    ),
    FactCatalogEntry(
        path="adherence.missed_count_30d",
        label="Doses missed (last 30 days)",
        value_kind="number",
        group="adherence",
    ),
    FactCatalogEntry(
        path="contact.consecutive_failures",
        label="Consecutive failed call attempts",
        value_kind="number",
        group="contact",
    ),
    FactCatalogEntry(
        path="progress.latest_score",
        label="Care Progress score (latest)",
        value_kind="number",
        group="progress",
        available=False,
    ),
    FactCatalogEntry(
        path="progress.trend_7d",
        label="Care Progress score, 7-day trend",
        value_kind="number",
        group="progress",
        available=False,
    ),
    FactCatalogEntry(
        path="progress.trend_30d",
        label="Care Progress score, 30-day trend",
        value_kind="number",
        group="progress",
        available=False,
    ),
)


def build_fact_catalog(session: Session) -> FactCatalog:
    symptom_keys = sorted(
        set(session.execute(select(SymptomsConfig.symptom).distinct()).scalars().all())
    )
    vital_keys = sorted(set(session.execute(select(VitalsConfig.vital).distinct()).scalars().all()))

    entries: list[FactCatalogEntry] = list(_STATIC_ENTRIES)
    for key in symptom_keys:
        entries.extend(
            [
                FactCatalogEntry(
                    path=f"symptoms.{key}.capture",
                    label=f"{key}: reported?",
                    value_kind="capture_state",
                    group="symptoms",
                ),
                FactCatalogEntry(
                    path=f"symptoms.{key}.severity",
                    label=f"{key}: severity (0-10)",
                    value_kind="number",
                    group="symptoms",
                ),
                FactCatalogEntry(
                    path=f"symptoms.{key}.trend",
                    label=f"{key}: trend",
                    value_kind="trend",
                    group="symptoms",
                ),
                FactCatalogEntry(
                    path=f"symptoms.{key}.worsening_day_count",
                    label=f"{key}: consecutive days worsening",
                    value_kind="number",
                    group="symptoms",
                ),
            ]
        )
    for key in vital_keys:
        entries.extend(
            [
                FactCatalogEntry(
                    path=f"vitals.{key}.capture",
                    label=f"{key}: reported?",
                    value_kind="capture_state",
                    group="vitals",
                ),
                FactCatalogEntry(
                    path=f"vitals.{key}.latest_value",
                    label=f"{key}: latest value",
                    value_kind="number",
                    group="vitals",
                ),
                FactCatalogEntry(
                    path=f"vitals.{key}.window_min",
                    label=f"{key}: 7-day min",
                    value_kind="number",
                    group="vitals",
                ),
                FactCatalogEntry(
                    path=f"vitals.{key}.window_max",
                    label=f"{key}: 7-day max",
                    value_kind="number",
                    group="vitals",
                ),
                FactCatalogEntry(
                    path=f"vitals.{key}.window_avg",
                    label=f"{key}: 7-day average",
                    value_kind="number",
                    group="vitals",
                ),
                FactCatalogEntry(
                    path=f"vitals.{key}.window_count",
                    label=f"{key}: readings in last 7 days",
                    value_kind="number",
                    group="vitals",
                ),
            ]
        )
    return FactCatalog(entries=entries)
