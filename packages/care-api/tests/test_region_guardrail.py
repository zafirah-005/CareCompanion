"""4.3 hardening: "confirm no resource exists outside ap-south-1"
(CLAUDE.md: "Create any cloud resource outside ap-south-1 (Mumbai)" is a
never; ``.env.example`` already promises "CI fails the plan otherwise").

No Terraform exists anywhere in this repo yet, and no AWS SDK client is
instantiated anywhere in application code — this check's honest, current
answer is a vacuous pass. What matters is that it's a durable *guardrail*,
not a one-time confirmation that goes stale the moment someone adds a `.tf`
file or a ``boto3.client(...)`` call: it runs every time ``pytest`` does,
same as every other test here.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

# tests/ -> care-api/ -> packages/ -> repo root
_REPO_ROOT = Path(__file__).resolve().parents[3]
_ALLOWED_REGION = "ap-south-1"

_EXCLUDED_DIR_NAMES = {".venv", "node_modules", ".git", "__pycache__"}

_TF_REGION_PATTERN = re.compile(r'region\s*=\s*"([^"]+)"')


def _iter_repo_files(*, suffix: str) -> list[Path]:
    files: list[Path] = []
    for path in _REPO_ROOT.rglob(f"*{suffix}"):
        if any(part in _EXCLUDED_DIR_NAMES for part in path.parts):
            continue
        files.append(path)
    return files


def test_no_terraform_resource_targets_a_region_other_than_ap_south_1() -> None:
    violations = []
    for path in _iter_repo_files(suffix=".tf"):
        for match in _TF_REGION_PATTERN.finditer(path.read_text(encoding="utf-8")):
            if match.group(1) != _ALLOWED_REGION:
                violations.append(f"{path.relative_to(_REPO_ROOT)}: region={match.group(1)!r}")
    assert violations == []


def _is_unpinned_boto3_entrypoint(node: ast.Call) -> bool:
    """True for a ``boto3.client(...)``/``.resource(...)``/``.Session(...)``
    call that doesn't pin ``region_name="ap-south-1"`` — the one thing that
    matters, independent of which file it came from."""
    func = node.func
    if not isinstance(func, ast.Attribute) or func.attr not in ("client", "resource", "Session"):
        return False
    is_boto3 = (isinstance(func.value, ast.Name) and func.value.id == "boto3") or (
        isinstance(func.value, ast.Attribute) and func.value.attr == "boto3"
    )
    if not is_boto3:
        return False
    region_kwarg = next((kw for kw in node.keywords if kw.arg == "region_name"), None)
    pins_ap_south_1 = (
        region_kwarg is not None
        and isinstance(region_kwarg.value, ast.Constant)
        and region_kwarg.value.value == _ALLOWED_REGION
    )
    return not pins_ap_south_1


def _unpinned_boto3_calls(tree: ast.AST) -> list[ast.Call]:
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and _is_unpinned_boto3_entrypoint(node)
    ]


def test_no_boto3_client_is_created_without_pinning_ap_south_1() -> None:
    packages_dir = _REPO_ROOT / "packages"
    violations = []
    for package_dir in sorted(packages_dir.iterdir()):
        src_dir = package_dir / "src"
        if not src_dir.is_dir():
            continue
        for path in sorted(src_dir.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            violations.extend(
                f"{path.relative_to(_REPO_ROOT)}:{call.lineno}"
                for call in _unpinned_boto3_calls(tree)
            )
    assert violations == []


def test_the_terraform_scan_actually_catches_a_planted_violation(tmp_path: Path) -> None:
    """Proves the regex isn't vacuously passing on the empty-repo case alone."""
    tf_file = tmp_path / "main.tf"
    tf_file.write_text('provider "aws" {\n  region = "us-east-1"\n}\n')

    matches = [
        match.group(1)
        for match in _TF_REGION_PATTERN.finditer(tf_file.read_text())
        if match.group(1) != _ALLOWED_REGION
    ]
    assert matches == ["us-east-1"]


def test_the_boto3_scan_actually_catches_a_planted_violation() -> None:
    """A call with no region pin at all is caught..."""
    tree = ast.parse("import boto3\nclient = boto3.client('s3')\n")
    assert len(_unpinned_boto3_calls(tree)) == 1


def test_the_boto3_scan_allows_a_correctly_pinned_call() -> None:
    """...and a correctly pinned one is not a false positive."""
    tree = ast.parse("import boto3\nclient = boto3.client('s3', region_name='ap-south-1')\n")
    assert _unpinned_boto3_calls(tree) == []
