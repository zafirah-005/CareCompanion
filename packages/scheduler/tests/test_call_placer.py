from __future__ import annotations

from care_api.db.enums import CallDisposition, LanguageCode
from scheduler.call_placer import StubCallPlacer


def test_stub_reports_unreachable_not_a_fabricated_success() -> None:
    outcome = StubCallPlacer().place_call(
        to_number="+919812345678", purpose="daily_checkin", language=LanguageCode.MARATHI
    )
    assert outcome.disposition is CallDisposition.UNREACHABLE
    assert outcome.carrier_call_id is None
    assert outcome.answered_by_patient is None
    assert outcome.language_used is LanguageCode.MARATHI
