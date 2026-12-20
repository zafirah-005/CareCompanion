"""``uv run bakeoff run`` — see README.md."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from providers.asr.base import ASRProvider
from providers.asr.bhashini import BhashiniASRProvider
from providers.asr.sarvam import SarvamASRProvider

from bakeoff.audio import DEGRADATION_LEVELS, ffmpeg_available
from bakeoff.config import (
    DEFAULT_OUTPUT_DIR,
    DEFAULT_REPORT_PATH,
    DEFAULT_SAMPLES_DIR,
    load_credentials,
)
from bakeoff.report import render_markdown
from bakeoff.runner import BakeoffError, run_bakeoff

_PROVIDER_NAMES = ("sarvam", "bhashini")


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bakeoff", description=__doc__)
    parser.add_argument("--samples-dir", type=Path, default=DEFAULT_SAMPLES_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT_PATH)
    parser.add_argument(
        "--providers",
        default=",".join(_PROVIDER_NAMES),
        help=f"comma-separated subset of {_PROVIDER_NAMES}",
    )
    parser.add_argument(
        "--degradation-levels",
        default=",".join(DEGRADATION_LEVELS),
        help=f"comma-separated subset of {DEGRADATION_LEVELS}",
    )
    parser.add_argument(
        "--languages",
        default=None,
        help="comma-separated subset of mr/hi/en to score (default: everything found)",
    )
    return parser


def _build_providers(names: Sequence[str]) -> list[ASRProvider]:
    credentials = load_credentials()
    providers: list[ASRProvider] = []
    for name in names:
        if name == "sarvam":
            if not credentials.sarvam_api_key:
                raise SystemExit("SARVAM_API_KEY is not set (check .env at the repo root)")
            providers.append(SarvamASRProvider(credentials.sarvam_api_key))
        elif name == "bhashini":
            providers.append(
                BhashiniASRProvider(credentials.bhashini_user_id, credentials.bhashini_api_key)
            )
        else:
            raise SystemExit(f"unknown provider {name!r}; expected one of {_PROVIDER_NAMES}")
    return providers


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(argv)

    if not ffmpeg_available():
        print("ffmpeg not found on PATH — install it first (see README.md).", file=sys.stderr)
        return 1

    providers = _build_providers(args.providers.split(","))
    try:
        results, warnings = run_bakeoff(
            samples_dir=args.samples_dir,
            output_dir=args.output_dir,
            providers=providers,
            degradation_levels=tuple(args.degradation_levels.split(",")),
            languages=tuple(args.languages.split(",")) if args.languages else None,
        )
    except BakeoffError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    for warning in warnings:
        print(f"skipped {warning.audio_path}: {warning.reason}", file=sys.stderr)

    markdown = render_markdown(results, generated_at=datetime.now(UTC))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(markdown, encoding="utf-8")
    print(f"wrote {args.report}")
    print(f"per-request latency log: {args.output_dir / 'latency.jsonl'}")
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised via the `bakeoff` console script
    raise SystemExit(main())
