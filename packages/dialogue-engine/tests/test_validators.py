from __future__ import annotations

from dialogue_engine.validators import (
    ValidationFailed,
    ValidationOk,
    activity_completion,
    attendance_confirmation,
    dose_confirmation,
    integer_range,
    non_empty_text,
    numeric_range,
    one_of,
    yes_no,
)


class TestYesNo:
    def test_accepts_bool_true(self) -> None:
        assert yes_no()(True) == ValidationOk(normalised_value=True)

    def test_accepts_bool_false(self) -> None:
        assert yes_no()(False) == ValidationOk(normalised_value=False)

    def test_accepts_yes_variants_case_insensitively(self) -> None:
        for spelling in ("yes", "Yes", "YES", "y", "Y", " yes "):
            assert yes_no()(spelling) == ValidationOk(normalised_value=True)

    def test_accepts_no_variants_case_insensitively(self) -> None:
        for spelling in ("no", "No", "n", " no "):
            assert yes_no()(spelling) == ValidationOk(normalised_value=False)

    def test_rejects_an_unrelated_string(self) -> None:
        result = yes_no()("maybe")
        assert isinstance(result, ValidationFailed)

    def test_rejects_a_number(self) -> None:
        assert isinstance(yes_no()(1), ValidationFailed)


class TestNumericRange:
    def test_accepts_a_value_inside_the_range(self) -> None:
        assert numeric_range(minimum=90, maximum=140)(120) == ValidationOk(normalised_value=120)

    def test_accepts_the_boundary_values(self) -> None:
        validator = numeric_range(minimum=90, maximum=140)
        assert validator(90) == ValidationOk(normalised_value=90)
        assert validator(140) == ValidationOk(normalised_value=140)

    def test_accepts_a_float(self) -> None:
        assert numeric_range(minimum=36.0, maximum=38.0)(37.2) == ValidationOk(
            normalised_value=37.2
        )

    def test_rejects_below_the_minimum(self) -> None:
        assert isinstance(numeric_range(minimum=90, maximum=140)(80), ValidationFailed)

    def test_rejects_above_the_maximum(self) -> None:
        assert isinstance(numeric_range(minimum=90, maximum=140)(150), ValidationFailed)

    def test_rejects_a_non_numeric_string(self) -> None:
        assert isinstance(numeric_range(minimum=90, maximum=140)("one twenty"), ValidationFailed)

    def test_rejects_a_bool_even_though_bool_is_an_int_subclass(self) -> None:
        # Guards against a yes/no answer silently passing as 0/1.
        assert isinstance(numeric_range(minimum=0, maximum=1)(True), ValidationFailed)


class TestIntegerRange:
    def test_accepts_a_whole_number_inside_the_range(self) -> None:
        assert integer_range(minimum=0, maximum=10)(7) == ValidationOk(normalised_value=7)

    def test_accepts_the_boundary_values(self) -> None:
        validator = integer_range(minimum=0, maximum=10)
        assert validator(0) == ValidationOk(normalised_value=0)
        assert validator(10) == ValidationOk(normalised_value=10)

    def test_rejects_a_float_rather_than_rounding_it(self) -> None:
        assert isinstance(integer_range(minimum=0, maximum=10)(7.5), ValidationFailed)

    def test_rejects_a_bool_even_though_bool_is_an_int_subclass(self) -> None:
        assert isinstance(integer_range(minimum=0, maximum=10)(True), ValidationFailed)

    def test_rejects_a_non_numeric_string(self) -> None:
        assert isinstance(integer_range(minimum=0, maximum=10)("seven"), ValidationFailed)

    def test_rejects_below_the_minimum(self) -> None:
        assert isinstance(integer_range(minimum=0, maximum=10)(-1), ValidationFailed)

    def test_rejects_above_the_maximum(self) -> None:
        assert isinstance(integer_range(minimum=0, maximum=10)(11), ValidationFailed)


class TestNonEmptyText:
    def test_accepts_text_and_trims_it(self) -> None:
        assert non_empty_text()("  fine, thank you  ") == ValidationOk(
            normalised_value="fine, thank you"
        )

    def test_rejects_an_empty_string(self) -> None:
        assert isinstance(non_empty_text()(""), ValidationFailed)

    def test_rejects_a_whitespace_only_string(self) -> None:
        assert isinstance(non_empty_text()("   "), ValidationFailed)

    def test_rejects_a_non_string(self) -> None:
        assert isinstance(non_empty_text()(5), ValidationFailed)


class TestOneOf:
    def test_accepts_an_exact_option(self) -> None:
        validator = one_of(["confirmed", "declined", "uncertain"])
        assert validator("confirmed") == ValidationOk(normalised_value="confirmed")

    def test_accepts_case_insensitively_and_trims(self) -> None:
        validator = one_of(["Confirmed", "Declined"])
        assert validator("  DECLINED  ") == ValidationOk(normalised_value="declined")

    def test_rejects_an_option_not_in_the_list(self) -> None:
        validator = one_of(["confirmed", "declined"])
        assert isinstance(validator("uncertain"), ValidationFailed)


class TestDoseConfirmation:
    def test_true_means_taken(self) -> None:
        assert dose_confirmation()(True) == ValidationOk(normalised_value={"taken": True})

    def test_a_defer_request_is_recognised(self) -> None:
        assert dose_confirmation()({"defer": True}) == ValidationOk(
            normalised_value={"taken": False, "defer": True}
        )

    def test_a_stated_reason_is_kept_verbatim_and_stripped(self) -> None:
        assert dose_confirmation()({"reason": "  I forgot  "}) == ValidationOk(
            normalised_value={"taken": False, "defer": False, "reason": "I forgot"}
        )

    def test_a_blank_reason_is_rejected(self) -> None:
        assert isinstance(dose_confirmation()({"reason": "   "}), ValidationFailed)

    def test_false_alone_is_rejected(self) -> None:
        # Unlike reported_symptom(), a bare "no" carries no information about
        # why or whether to defer — it must be re-asked, never guessed.
        assert isinstance(dose_confirmation()(False), ValidationFailed)

    def test_defer_false_is_rejected_without_a_reason(self) -> None:
        assert isinstance(dose_confirmation()({"defer": False}), ValidationFailed)

    def test_an_unrelated_mapping_is_rejected(self) -> None:
        assert isinstance(dose_confirmation()({"symptom": "pain"}), ValidationFailed)

    def test_a_bare_string_is_rejected(self) -> None:
        assert isinstance(dose_confirmation()("yes"), ValidationFailed)


class TestActivityCompletion:
    def test_true_means_completed_with_no_detail(self) -> None:
        assert activity_completion()(True) == ValidationOk(normalised_value={"completed": True})

    def test_completed_true_alone_is_accepted(self) -> None:
        assert activity_completion()({"completed": True}) == ValidationOk(
            normalised_value={"completed": True}
        )

    def test_completed_true_with_detail_keeps_the_detail(self) -> None:
        assert activity_completion()({"completed": True, "detail": {"pain": 3}}) == ValidationOk(
            normalised_value={"completed": True, "detail": {"pain": 3}}
        )

    def test_completed_false_alone_is_accepted(self) -> None:
        assert activity_completion()({"completed": False}) == ValidationOk(
            normalised_value={"completed": False}
        )

    def test_completed_false_with_a_stated_reason_is_kept_verbatim_and_stripped(self) -> None:
        assert activity_completion()(
            {"completed": False, "reason": "  too tired  "}
        ) == ValidationOk(normalised_value={"completed": False, "reason": "too tired"})

    def test_completed_false_with_a_blank_reason_drops_the_reason_rather_than_failing(
        self,
    ) -> None:
        assert activity_completion()({"completed": False, "reason": "   "}) == ValidationOk(
            normalised_value={"completed": False}
        )

    def test_bare_false_is_rejected(self) -> None:
        # Unlike {"completed": False}, a bare False carries no confirmation this
        # was actually a completion answer — re-asked, never guessed.
        assert isinstance(activity_completion()(False), ValidationFailed)

    def test_an_unrelated_mapping_is_rejected(self) -> None:
        assert isinstance(activity_completion()({"symptom": "pain"}), ValidationFailed)

    def test_a_bare_string_is_rejected(self) -> None:
        assert isinstance(activity_completion()("yes"), ValidationFailed)


class TestAttendanceConfirmation:
    def test_true_means_attending(self) -> None:
        assert attendance_confirmation()(True) == ValidationOk(normalised_value={"attending": True})

    def test_false_means_declined_not_rescheduling(self) -> None:
        assert attendance_confirmation()(False) == ValidationOk(
            normalised_value={"attending": False, "reschedule": False}
        )

    def test_a_reschedule_request_is_recognised(self) -> None:
        assert attendance_confirmation()({"reschedule": True}) == ValidationOk(
            normalised_value={"attending": False, "reschedule": True}
        )

    def test_reschedule_false_is_rejected(self) -> None:
        assert isinstance(attendance_confirmation()({"reschedule": False}), ValidationFailed)

    def test_an_unrelated_mapping_is_rejected(self) -> None:
        assert isinstance(attendance_confirmation()({"symptom": "pain"}), ValidationFailed)

    def test_a_bare_string_is_rejected(self) -> None:
        assert isinstance(attendance_confirmation()("yes"), ValidationFailed)
