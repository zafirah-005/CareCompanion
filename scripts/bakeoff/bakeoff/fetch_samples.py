"""Pull short Marathi test utterances from a public dataset into samples/mr/,
as ``<name>.wav`` + ``<name>.txt`` — the layout ``bakeoff.corpus`` expects.

STREAMING only: ``load_dataset(..., streaming=True)`` returns an
``IterableDataset`` that fetches shards lazily. We iterate it and stop once
we've written enough clips — the whole dataset is never downloaded.

Two datasets, chosen by ``--dataset``:

* ``fleurs`` (default) — google/fleurs, config ``mr_in``. No auth needed.
* ``indicvoices`` — ai4bharat/IndicVoices. **Gated**: accept its terms on
  HuggingFace, then ``huggingface-cli login`` (or set ``HF_TOKEN``) before
  using this. Its field names below are best-effort from the dataset card —
  IndicVoices' terms couldn't be accepted from here to verify them against a
  live pull. If they're wrong, fix ``DATASETS["indicvoices"]`` below; nothing
  else in this script depends on which dataset is selected.
"""

from __future__ import annotations

import argparse
import io
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
from datasets import Audio, load_dataset

from bakeoff.config import DEFAULT_SAMPLES_DIR

DEFAULT_COUNT = 30
DEFAULT_MAX_DURATION_S = 10.0
#: Give up after scanning this many candidates even if `count` isn't reached —
#: a streaming scan is still bounded work, not "keep pulling forever".
MAX_SCAN = 20 * DEFAULT_COUNT


def _fleurs_duration_s(example: dict[str, Any]) -> float | None:
    num_samples = example.get("num_samples")
    # FLEURS audio is fixed at 16kHz (confirmed via the datasets-server /info
    # endpoint for the mr_in config).
    return None if num_samples is None else num_samples / 16_000


def _indicvoices_duration_s(example: dict[str, Any]) -> float | None:
    duration = example.get("duration")
    return None if duration is None else float(duration)


@dataclass(frozen=True)
class DatasetSpec:
    key: str
    dataset_id: str
    config: str
    split: str
    audio_field: str
    text_field: str
    duration_seconds: Callable[[dict[str, Any]], float | None]
    needs_auth: bool


DATASETS: dict[str, DatasetSpec] = {
    "fleurs": DatasetSpec(
        key="fleurs",
        dataset_id="google/fleurs",
        config="mr_in",
        split="test",
        audio_field="audio",
        text_field="raw_transcription",
        duration_seconds=_fleurs_duration_s,
        needs_auth=False,
    ),
    "indicvoices": DatasetSpec(
        key="indicvoices",
        dataset_id="ai4bharat/IndicVoices",
        config="marathi",
        split="train",
        audio_field="audio_filepath",
        text_field="text",
        duration_seconds=_indicvoices_duration_s,
        needs_auth=True,
    ),
}


class FetchError(Exception):
    """The dataset couldn't be streamed (auth, network, bad config, ...)."""


@dataclass(frozen=True)
class FetchSummary:
    written: int
    scanned: int
    skipped_too_long: int
    skipped_empty_text: int


def _stream_examples(spec: DatasetSpec) -> Iterable[dict[str, Any]]:
    try:
        dataset = load_dataset(spec.dataset_id, spec.config, split=spec.split, streaming=True)
        # decode=False: keep the column as raw {"bytes", "path"} instead of a
        # decoded array. datasets' default Audio decode path now requires
        # torchcodec (pulls in torch) — decoding the bytes ourselves with
        # soundfile (already a dependency, far lighter) avoids that entirely.
        dataset = dataset.cast_column(spec.audio_field, Audio(decode=False))
    except Exception as exc:
        hint = (
            " (gated dataset — accept its terms on huggingface.co, then "
            "`huggingface-cli login` or set HF_TOKEN)"
            if spec.needs_auth
            else ""
        )
        raise FetchError(f"could not stream {spec.dataset_id}: {exc}{hint}") from exc
    yield from dataset


def _read_audio(value: dict[str, Any]) -> tuple[np.ndarray, int]:
    raw_bytes = value.get("bytes")
    if raw_bytes is not None:
        array, sampling_rate = sf.read(io.BytesIO(raw_bytes))
        return array, sampling_rate
    path = value.get("path")
    if path:
        array, sampling_rate = sf.read(path)
        return array, sampling_rate
    raise FetchError("audio field has neither embedded bytes nor a readable path")


def fetch_samples(
    spec: DatasetSpec,
    *,
    count: int,
    max_duration_s: float,
    out_dir: Path,
    max_scan: int = MAX_SCAN,
) -> FetchSummary:
    out_dir.mkdir(parents=True, exist_ok=True)

    written = 0
    scanned = 0
    skipped_too_long = 0
    skipped_empty_text = 0

    for example in _stream_examples(spec):
        if written >= count or scanned >= max_scan:
            break
        scanned += 1

        duration = spec.duration_seconds(example)
        if duration is not None and duration > max_duration_s:
            skipped_too_long += 1
            continue

        text = str(example.get(spec.text_field) or "").strip()
        if not text:
            skipped_empty_text += 1
            continue

        array, sampling_rate = _read_audio(example[spec.audio_field])
        name = f"{spec.key}_{written:03d}"
        sf.write(out_dir / f"{name}.wav", array, sampling_rate)
        (out_dir / f"{name}.txt").write_text(text, encoding="utf-8")
        written += 1

    return FetchSummary(
        written=written,
        scanned=scanned,
        skipped_too_long=skipped_too_long,
        skipped_empty_text=skipped_empty_text,
    )


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bakeoff-fetch-samples", description=__doc__)
    parser.add_argument("--dataset", choices=sorted(DATASETS), default="fleurs")
    parser.add_argument("--count", type=int, default=DEFAULT_COUNT)
    parser.add_argument("--max-duration-seconds", type=float, default=DEFAULT_MAX_DURATION_S)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_SAMPLES_DIR / "mr")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_arg_parser().parse_args(argv)
    spec = DATASETS[args.dataset]

    print(f"streaming {spec.dataset_id} ({spec.config}/{spec.split}) — no full download")
    try:
        summary = fetch_samples(
            spec, count=args.count, max_duration_s=args.max_duration_seconds, out_dir=args.out_dir
        )
    except FetchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(
        f"wrote {summary.written} clip(s) to {args.out_dir} "
        f"(scanned {summary.scanned}, skipped {summary.skipped_too_long} too long, "
        f"{summary.skipped_empty_text} with no transcript)"
    )
    if summary.written < args.count:
        print(
            f"warning: only found {summary.written}/{args.count} clips under "
            f"{args.max_duration_seconds}s within the first {MAX_SCAN} examples",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised via the console script
    raise SystemExit(main())
