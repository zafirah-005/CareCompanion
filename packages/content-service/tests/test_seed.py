from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from care_api.db.enums import ContentApprovalState, LanguageCode
from care_api.db.models import ContentItem, ContentVersion
from content_service.seed.appointments import ITEMS as APPOINTMENT_ITEMS
from content_service.seed.checkin import ITEMS as CHECKIN_ITEMS
from content_service.seed.clinical_placeholders import ITEMS as CLINICAL_ITEMS
from content_service.seed.language import ITEMS as LANGUAGE_ITEMS
from content_service.seed.lifestyle import ITEMS as LIFESTYLE_ITEMS
from content_service.seed.medication import ITEMS as MEDICATION_ITEMS
from content_service.seed.progress_summary import ITEMS as PROGRESS_SUMMARY_ITEMS
from content_service.seed.refusals import ITEMS as REFUSAL_ITEMS
from content_service.seed.run import seed_all
from content_service.seed.vitals import ITEMS as VITALS_ITEMS

_EXPECTED_REFUSAL_KEYS = {
    "refusal.no_source",  # no approved source for the question
    "refusal.clinical_question",  # dosage, diagnosis, prognosis, treatment change
    "refusal.not_understood",  # speech not understood after N re-asks
    "refusal.unauthorised_caller",  # caller not authorised
}

_EXPECTED_CLINICAL_PLACEHOLDER_KEYS = {
    "emergency.chest_pain",
    "clinical.wound_care",
    "clinical.is_this_normal",
    "clinical.missed_dose_guidance",
}

_EXPECTED_LANGUAGE_KEYS = {
    "language_handshake.confirm",  # CV-10
    "language_menu.option",  # CV-10 keypad menu
    "language_switch.acknowledged",  # CV-11
}

_EXPECTED_MEDICATION_KEYS = {
    "medication.confirm_taken",  # MD-12/13/14
    "medication.deferral_granted",  # MD-14
    "medication.deferral_declined",  # MD-14
}

_EXPECTED_VITALS_KEYS = {
    "vitals.capture",  # VT-01
    "vitals.confirm_readback",  # VT-01
}

_EXPECTED_LIFESTYLE_KEYS = {
    "lifestyle.meal.prompt",  # LS-07/LS-08
    "lifestyle.hydration.prompt",  # LS-07
    "lifestyle.activity.prompt",  # LS-07
    "lifestyle.physiotherapy.prompt",  # LS-07
}

_EXPECTED_APPOINTMENTS_KEYS = {
    "appointments.confirm_attendance",  # AP-03
    "appointments.reschedule_acknowledged",  # AP-04
}

_EXPECTED_CHECKIN_KEYS = {
    "checkin.wellbeing.morning",  # dialogue_engine.checkin's morning wellbeing opener
    "checkin.wellbeing.evening",  # dialogue_engine.checkin's evening wellbeing opener
}

_EXPECTED_PROGRESS_SUMMARY_KEYS = {
    "progress.summary.medication",
    "progress.summary.activity",
    "progress.summary.hydration",
}


def test_seed_all_creates_every_item_as_draft(db_session: Session, migrated_db: str) -> None:
    del migrated_db
    seed_all(db_session)

    rows = db_session.execute(select(ContentVersion)).scalars().all()
    assert len(rows) > 0
    assert all(row.approval_state == ContentApprovalState.DRAFT for row in rows)
    assert all(row.approved_by is None and row.approved_at is None for row in rows)


def test_seed_all_creates_marathi_and_hindi_rows_except_clinical_placeholders(
    db_session: Session, migrated_db: str
) -> None:
    """2026-09-09 constraint change: every non-clinical-placeholder key now
    gets machine-translated mr/hi draft rows too. clinical_placeholders.py's
    four keys stay English-only — see
    ``test_clinical_placeholders_are_published_source_drafts_not_clinician_approved``."""
    del migrated_db
    seed_all(db_session)

    non_clinical_keys = {
        item.key
        for module_items in (
            APPOINTMENT_ITEMS,
            CHECKIN_ITEMS,
            LANGUAGE_ITEMS,
            LIFESTYLE_ITEMS,
            MEDICATION_ITEMS,
            PROGRESS_SUMMARY_ITEMS,
            REFUSAL_ITEMS,
            VITALS_ITEMS,
        )
        for item in module_items
    }
    for key in non_clinical_keys:
        item = db_session.execute(select(ContentItem).where(ContentItem.key == key)).scalar_one()
        languages = {
            row.language
            for row in db_session.execute(
                select(ContentVersion).where(ContentVersion.content_id == item.id)
            ).scalars()
        }
        assert languages == {LanguageCode.ENGLISH, LanguageCode.MARATHI, LanguageCode.HINDI}, key

    for key in _EXPECTED_CLINICAL_PLACEHOLDER_KEYS:
        item = db_session.execute(select(ContentItem).where(ContentItem.key == key)).scalar_one()
        languages = {
            row.language
            for row in db_session.execute(
                select(ContentVersion).where(ContentVersion.content_id == item.id)
            ).scalars()
        }
        assert languages == {LanguageCode.ENGLISH}, key


def test_seed_all_is_idempotent(db_session: Session, migrated_db: str) -> None:
    del migrated_db
    seed_all(db_session)
    first_count = len(db_session.execute(select(ContentVersion)).scalars().all())

    seed_all(db_session)
    second_count = len(db_session.execute(select(ContentVersion)).scalars().all())

    assert second_count == first_count


def test_refusal_paths_match_architecture_mds_four_rows(
    db_session: Session, migrated_db: str
) -> None:
    del migrated_db
    seed_all(db_session)

    keys = {item.key for item in REFUSAL_ITEMS}
    assert keys == _EXPECTED_REFUSAL_KEYS
    seeded_keys = {
        row.key
        for row in db_session.execute(
            select(ContentItem).where(ContentItem.key.in_(_EXPECTED_REFUSAL_KEYS))
        ).scalars()
    }
    assert seeded_keys == _EXPECTED_REFUSAL_KEYS


def test_clinical_placeholders_are_published_source_drafts_not_clinician_approved(
    db_session: Session, migrated_db: str
) -> None:
    """2026-09-09: the fixed ``[PLACEHOLDER]`` marker was replaced with real
    published-source wording, not clinician-approved —
    see clinical_placeholders.py's module docstring. The content is real now,
    but the safety property that matters must still hold: draft, English-only
    (no mr/hi machine translation of emergency/first-aid wording without a
    separate authorisation), and never containing a specific drug dosage
    number, which would cross into the medication-dosage guidance CLAUDE.md
    never allows this layer to give."""
    del migrated_db
    seed_all(db_session)

    keys = {item.key for item in CLINICAL_ITEMS}
    assert keys == _EXPECTED_CLINICAL_PLACEHOLDER_KEYS

    for key in _EXPECTED_CLINICAL_PLACEHOLDER_KEYS:
        item = db_session.execute(select(ContentItem).where(ContentItem.key == key)).scalar_one()
        versions = (
            db_session.execute(select(ContentVersion).where(ContentVersion.content_id == item.id))
            .scalars()
            .all()
        )
        # English only — mr/hi machine translation of this content is a
        # separate, not-yet-given authorisation (see the module docstring).
        assert {v.language for v in versions} == {LanguageCode.ENGLISH}

        version = versions[0]
        assert version.approval_state == ContentApprovalState.DRAFT
        assert version.approved_by is None and version.approved_at is None
        assert "PLACEHOLDER" not in version.body
        assert "licensed clinician" not in version.body
        # No specific dosage/quantity language (e.g. "2 tablets", "5 mg") —
        # only the general "don't double dose, check the leaflet" rule.
        assert "mg" not in version.body.lower()
        assert "tablet" not in version.body.lower()


def test_language_handshake_and_switch_keys_are_seeded(
    db_session: Session, migrated_db: str
) -> None:
    del migrated_db
    seed_all(db_session)

    keys = {item.key for item in LANGUAGE_ITEMS}
    assert keys == _EXPECTED_LANGUAGE_KEYS
    seeded_keys = {
        row.key
        for row in db_session.execute(
            select(ContentItem).where(ContentItem.key.in_(_EXPECTED_LANGUAGE_KEYS))
        ).scalars()
    }
    assert seeded_keys == _EXPECTED_LANGUAGE_KEYS


def test_medication_keys_are_seeded(db_session: Session, migrated_db: str) -> None:
    del migrated_db
    seed_all(db_session)

    keys = {item.key for item in MEDICATION_ITEMS}
    assert keys == _EXPECTED_MEDICATION_KEYS
    seeded_keys = {
        row.key
        for row in db_session.execute(
            select(ContentItem).where(ContentItem.key.in_(_EXPECTED_MEDICATION_KEYS))
        ).scalars()
    }
    assert seeded_keys == _EXPECTED_MEDICATION_KEYS


def test_vitals_keys_are_seeded(db_session: Session, migrated_db: str) -> None:
    del migrated_db
    seed_all(db_session)

    keys = {item.key for item in VITALS_ITEMS}
    assert keys == _EXPECTED_VITALS_KEYS
    seeded_keys = {
        row.key
        for row in db_session.execute(
            select(ContentItem).where(ContentItem.key.in_(_EXPECTED_VITALS_KEYS))
        ).scalars()
    }
    assert seeded_keys == _EXPECTED_VITALS_KEYS


def test_lifestyle_keys_are_seeded(db_session: Session, migrated_db: str) -> None:
    del migrated_db
    seed_all(db_session)

    keys = {item.key for item in LIFESTYLE_ITEMS}
    assert keys == _EXPECTED_LIFESTYLE_KEYS
    seeded_keys = {
        row.key
        for row in db_session.execute(
            select(ContentItem).where(ContentItem.key.in_(_EXPECTED_LIFESTYLE_KEYS))
        ).scalars()
    }
    assert seeded_keys == _EXPECTED_LIFESTYLE_KEYS


def test_appointments_keys_are_seeded(db_session: Session, migrated_db: str) -> None:
    del migrated_db
    seed_all(db_session)

    keys = {item.key for item in APPOINTMENT_ITEMS}
    assert keys == _EXPECTED_APPOINTMENTS_KEYS
    seeded_keys = {
        row.key
        for row in db_session.execute(
            select(ContentItem).where(ContentItem.key.in_(_EXPECTED_APPOINTMENTS_KEYS))
        ).scalars()
    }
    assert seeded_keys == _EXPECTED_APPOINTMENTS_KEYS


def test_checkin_wellbeing_keys_are_seeded(db_session: Session, migrated_db: str) -> None:
    del migrated_db
    seed_all(db_session)

    keys = {item.key for item in CHECKIN_ITEMS}
    assert keys == _EXPECTED_CHECKIN_KEYS
    seeded_keys = {
        row.key
        for row in db_session.execute(
            select(ContentItem).where(ContentItem.key.in_(_EXPECTED_CHECKIN_KEYS))
        ).scalars()
    }
    assert seeded_keys == _EXPECTED_CHECKIN_KEYS


def test_progress_summary_keys_are_seeded_with_their_declared_variables(
    db_session: Session, migrated_db: str
) -> None:
    del migrated_db
    seed_all(db_session)

    keys = {item.key for item in PROGRESS_SUMMARY_ITEMS}
    assert keys == _EXPECTED_PROGRESS_SUMMARY_KEYS
    seeded_keys = {
        row.key
        for row in db_session.execute(
            select(ContentItem).where(ContentItem.key.in_(_EXPECTED_PROGRESS_SUMMARY_KEYS))
        ).scalars()
    }
    assert seeded_keys == _EXPECTED_PROGRESS_SUMMARY_KEYS

    for item in PROGRESS_SUMMARY_ITEMS:
        content_item = db_session.execute(
            select(ContentItem).where(ContentItem.key == item.key)
        ).scalar_one()
        versions = (
            db_session.execute(
                select(ContentVersion).where(ContentVersion.content_id == content_item.id)
            )
            .scalars()
            .all()
        )
        assert all(tuple(v.variables) == item.variables for v in versions)


def test_cv10_language_menu_option_templates_only_the_digit_in_every_language() -> None:
    """The digit a patient hears must come from dialogue-engine's LANGUAGE_MENU,
    so every language's body must template it — never hard-code a number."""
    import string

    (item,) = [i for i in LANGUAGE_ITEMS if i.key == "language_menu.option"]
    assert item.variables == ("digit",)
    for body in (item.body, item.body_mr, item.body_hi):
        assert body is not None
        fields = {name for _, name, _, _ in string.Formatter().parse(body) if name}
        assert fields == {"digit"}
        assert not any(ch.isdigit() for ch in body.replace("{digit}", ""))
