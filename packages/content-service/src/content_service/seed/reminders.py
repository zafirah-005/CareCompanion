"""Medication and appointment reminders. These declare variables, so they are
never pre-rendered to audio at publish time (see versions.py's
``publish_content_version`` — only variable-free content is cached); a real
caller synthesizes these live after substitution.

Structure (what's happening, when, plus how to get more detail) follows two
real public sources: the CDC's Client (Patient) Reminder Planning Guide
(cdc.gov/cancer/php/ebi-planning-guides/client-reminder-planning-guide.html),
and the concrete what/when/where shape used in public NHS SMS appointment
reminders ("Reminder: NHS appointment [date] [time] with [doctor] at
[location]"). Draft — not clinician-reviewed. ``body_mr``/
``body_hi`` are machine-translated draft, per the 2026-09-09 constraint
change in ``content_service.seed``'s module docstring.
"""

from __future__ import annotations

from content_service.seed import SeedItem

ITEMS: tuple[SeedItem, ...] = (
    SeedItem(
        key="medication.reminder",
        kind="reminder",
        body="This is a reminder to take your {quantity} of {medication_name} at {time}.",
        body_mr="{time} वाजता तुमचं {medication_name} चं {quantity} घेण्याची ही आठवण आहे.",
        body_hi="यह {time} बजे आपकी {medication_name} की {quantity} लेने की याद दिलाने के लिए है।",
        variables=("quantity", "medication_name", "time"),  # MD-11: names the quantity
    ),
    SeedItem(
        key="appointment.reminder",
        kind="reminder",
        body=(
            "This is a reminder about your {appointment_kind} appointment on "
            "{scheduled_for} at {location}. {preparation}"
        ),
        body_mr=(
            "ही आठवण तुमच्या {scheduled_for} रोजी {location} येथील {appointment_kind} "
            "अपॉइंटमेंटबद्दल आहे. {preparation}"
        ),
        body_hi=(
            "यह आपकी {scheduled_for} को {location} पर होने वाली {appointment_kind} "
            "अपॉइंटमेंट की याद दिलाने के लिए है। {preparation}"
        ),
        # AP-02: preparation (fasting, bring reports, etc.) names what the
        # patient needs to do beforehand, from Appointment.preparation (AP-01).
        variables=("appointment_kind", "scheduled_for", "location", "preparation"),
    ),
)
