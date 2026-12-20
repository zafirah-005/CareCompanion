"""4.3 hardening: no patient speech or PII may ever reach a log line
(CLAUDE.md: "Never log raw patient speech or PII to stdout. Structured logs
carry IDs, not content.").

No structured logging exists anywhere in this repo yet (confirmed by the
absence of any ``logging``/``structlog`` usage) — the only current output is
a handful of ``print()`` calls, none of which carry raw speech today. This is
a durable static guard against that regressing: an AST scan (not a grep,
which a multi-line call or an aliased import would slip past) across every
package's ``src/`` for a ``print(...)`` or ``logging.*(...)`` call whose
arguments reference a name that looks like raw patient speech.
"""

from __future__ import annotations

import ast
from pathlib import Path

# tests/ -> care-api/ -> packages/ -> repo root
_REPO_ROOT = Path(__file__).resolve().parents[3]
_PACKAGES_DIR = _REPO_ROOT / "packages"

#: Case-insensitive substrings that flag a name as "raw patient speech."
#: Deliberately broad — a false positive here just means renaming a log
#: argument or adding an explicit exemption, which is the point of the check.
_BANNED_NAME_SUBSTRINGS = ("raw_asr", "raw_utterance", "utterance", "transcript")

_LOGGING_METHODS = {"debug", "info", "warning", "warn", "error", "exception", "critical", "log"}


def _iter_source_files() -> list[Path]:
    files: list[Path] = []
    for package_dir in sorted(_PACKAGES_DIR.iterdir()):
        src_dir = package_dir / "src"
        if not src_dir.is_dir():
            continue
        files.extend(sorted(src_dir.rglob("*.py")))
    return files


def _looks_like_raw_speech(name: str) -> bool:
    lowered = name.lower()
    return any(banned in lowered for banned in _BANNED_NAME_SUBSTRINGS)


def _names_referenced(node: ast.AST) -> list[str]:
    """Every ``Name``/``Attribute`` identifier reachable from ``node`` —
    covers plain args, f-strings (``JoinedStr``/``FormattedValue``), and
    ``%``/``.format()`` style calls alike."""
    names: list[str] = []
    for child in ast.walk(node):
        if isinstance(child, ast.Name):
            names.append(child.id)
        elif isinstance(child, ast.Attribute):
            names.append(child.attr)
    return names


def _is_logging_call(call: ast.Call) -> bool:
    func = call.func
    if isinstance(func, ast.Name) and func.id == "print":
        return True
    return isinstance(func, ast.Attribute) and func.attr in _LOGGING_METHODS


def _violations_in_file(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    violations = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and _is_logging_call(node)):
            continue
        for arg in (*node.args, *(kw.value for kw in node.keywords)):
            flagged = [name for name in _names_referenced(arg) if _looks_like_raw_speech(name)]
            if flagged:
                violations.append(
                    f"{path.relative_to(_REPO_ROOT)}:{node.lineno}: "
                    f"logs {flagged[0]!r} — patient speech must never reach a log line"
                )
    return violations


def test_no_source_file_logs_raw_patient_speech() -> None:
    violations = [v for path in _iter_source_files() for v in _violations_in_file(path)]
    assert violations == []


def test_the_scan_actually_catches_a_planted_violation() -> None:
    """Proves the scanner isn't vacuously passing — a real regression (e.g.
    a stray ``print(raw_utterance)`` added to a debugging session) would be
    caught, not silently missed by an AST shape this scanner doesn't handle."""
    tree = ast.parse("import sys\nprint(f'got: {raw_utterance}', file=sys.stderr)\n")
    violations = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _is_logging_call(node):
            for arg in (*node.args, *(kw.value for kw in node.keywords)):
                violations.extend(
                    name for name in _names_referenced(arg) if _looks_like_raw_speech(name)
                )
    assert violations == ["raw_utterance"]
