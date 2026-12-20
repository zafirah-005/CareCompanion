"""The runnable benchmark: every case goes through the pure engine only."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rules_engine import benchmark
from rules_engine.benchmark import Case, load_cases, main, run_benchmark


def test_the_shipped_cases_all_pass_and_there_are_about_thirty() -> None:
    cases = load_cases()
    results = run_benchmark(cases)

    assert 28 <= len(cases) <= 40
    assert [r.case.id for r in results if not r.passed] == []


def test_cases_cover_borderline_values_and_missed_medication() -> None:
    ids = {case.id for case in load_cases()}

    assert {"pain-4", "pain-5", "pain-7", "pain-8", "fever-37.9", "fever-38.0"} <= ids
    assert {"missed-1", "missed-2", "missed-3", "missed-4"} <= ids
    assert {"pain-refused", "breath-not-captured"} <= ids  # nothing is guessed


def test_main_prints_a_table_and_a_summary_and_exits_zero(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = main([])

    out = capsys.readouterr().out
    assert code == 0
    assert "CASE" in out and "EXPECTED" in out and "ACTUAL" in out and "RESULT" in out
    assert "pain-8" in out and "PASS" in out
    assert f"{len(load_cases())}/{len(load_cases())} passed" in out
    assert "FAIL" not in out
    assert "Draft rule" not in out  # reasons only with --reasons


def test_reasons_flag_says_why_each_alert_fired(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--reasons"]) == 0

    out = capsys.readouterr().out
    assert "draft-pain-8-or-more: Draft rule, needs clinician sign-off." in out
    assert "Pain severity (out of 10) is 8 or more (reported: 9)" in out


def _write_cases(tmp_path: Path, *cases: dict[str, object]) -> Path:
    path = tmp_path / "cases.json"
    path.write_text(json.dumps({"cases": list(cases)}), encoding="utf-8")
    return path


def test_a_wrong_expectation_is_reported_as_fail_and_exits_with_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write_cases(
        tmp_path,
        {"id": "ok", "what": "x", "answers": {"symptoms": {"pain": 8}}, "expected": "high"},
        {"id": "wrong", "what": "x", "answers": {"symptoms": {"pain": 8}}, "expected": "critical"},
    )

    code = main(["--cases", str(path)])

    out = capsys.readouterr().out
    assert code == 1
    assert "FAIL" in out
    assert "1/2 passed" in out


def test_an_unknown_expected_severity_is_rejected(tmp_path: Path) -> None:
    path = _write_cases(tmp_path, {"id": "bad", "what": "x", "answers": {}, "expected": "urgent"})

    with pytest.raises(ValueError, match="expected must be one of"):
        load_cases(path)


def test_the_benchmark_reads_no_clock_database_or_network() -> None:
    """Pure by construction: the module imports nothing from care-api or any I/O
    client, and the time it evaluates at is a fixed constant."""
    source = Path(benchmark.__file__).read_text(encoding="utf-8")

    for forbidden in ("care_api", "sqlalchemy", "httpx", "requests", "datetime.now", "random"):
        assert forbidden not in source, forbidden


def test_each_case_is_independent_of_the_others() -> None:
    cases = [
        Case("a", "x", {"symptoms": {"pain": 9}}, "high"),
        Case("b", "x", {"symptoms": {"pain": 0}}, "none"),
    ]

    forward = [r.actual for r in run_benchmark(cases)]
    backward = [r.actual for r in run_benchmark(list(reversed(cases)))]

    assert forward == ["high", "none"]
    assert backward == ["none", "high"]
