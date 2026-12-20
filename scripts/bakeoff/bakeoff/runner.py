"""Orchestrates the whole bake-off: discover -> degrade -> transcribe -> score."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path

from providers.asr.base import ASRProvider, ASRProviderError, ASRProviderNotImplemented

from bakeoff.audio import DEGRADATION_LEVELS, AudioDegradationError, degrade
from bakeoff.corpus import DiscoveryWarning, Utterance, discover
from bakeoff.latency import LatencyRecord, percentile, write_jsonl
from bakeoff.report import GroupResult
from bakeoff.wer import corpus_wer


class BakeoffError(Exception):
    """No usable corpus, or every provider failed to produce anything."""


def run_bakeoff(
    *,
    samples_dir: Path,
    output_dir: Path,
    providers: Sequence[ASRProvider],
    degradation_levels: Sequence[str] = DEGRADATION_LEVELS,
    languages: Sequence[str] | None = None,
) -> tuple[list[GroupResult], list[DiscoveryWarning]]:
    utterances, warnings = discover(samples_dir)
    if languages is not None:
        wanted = set(languages)
        utterances = [u for u in utterances if u.language in wanted]
    if not utterances:
        scope = f" for language(s) {sorted(languages)}" if languages else ""
        raise BakeoffError(
            f"no utterances found under {samples_dir}{scope} "
            "(need samples/<mr|hi|en>/<name>.wav + <name>.txt pairs — see README.md)"
        )

    degraded_dir = output_dir / "degraded"
    latency_records: list[LatencyRecord] = []
    # (provider, language, level) -> [(reference, hypothesis), ...]
    pairs: dict[tuple[str, str, str], list[tuple[str, str]]] = defaultdict(list)
    stub_notes: dict[str, str] = {}

    for utterance in utterances:
        for level in degradation_levels:
            degraded_path = _degrade_or_record_failure(
                utterance, level, degraded_dir, latency_records, providers
            )
            if degraded_path is None:
                continue
            for provider in providers:
                if provider.name in stub_notes:
                    continue
                _transcribe_one(
                    provider, utterance, level, degraded_path, pairs, latency_records, stub_notes
                )

    write_jsonl(latency_records, output_dir / "latency.jsonl")

    languages = sorted({u.language for u in utterances})
    results = _build_group_results(
        providers, languages, degradation_levels, pairs, latency_records, stub_notes
    )
    return results, warnings


def _degrade_or_record_failure(
    utterance: Utterance,
    level: str,
    degraded_dir: Path,
    latency_records: list[LatencyRecord],
    providers: Sequence[ASRProvider],
) -> Path | None:
    try:
        return degrade(utterance.audio_path, level, degraded_dir / utterance.language / level)
    except AudioDegradationError as exc:
        for provider in providers:
            latency_records.append(
                LatencyRecord(
                    provider=provider.name,
                    language=utterance.language,
                    degradation_level=level,
                    audio_file=utterance.audio_path.name,
                    latency_ms=None,
                    ok=False,
                    error=f"degradation failed: {exc}",
                )
            )
        return None


def _transcribe_one(
    provider: ASRProvider,
    utterance: Utterance,
    level: str,
    degraded_path: Path,
    pairs: dict[tuple[str, str, str], list[tuple[str, str]]],
    latency_records: list[LatencyRecord],
    stub_notes: dict[str, str],
) -> None:
    try:
        result = provider.transcribe(degraded_path, language=utterance.language)
    except ASRProviderNotImplemented as exc:
        stub_notes[provider.name] = str(exc)
        return
    except ASRProviderError as exc:
        latency_records.append(
            LatencyRecord(
                provider=provider.name,
                language=utterance.language,
                degradation_level=level,
                audio_file=utterance.audio_path.name,
                latency_ms=None,
                ok=False,
                error=str(exc),
            )
        )
        return

    latency_records.append(
        LatencyRecord(
            provider=provider.name,
            language=utterance.language,
            degradation_level=level,
            audio_file=utterance.audio_path.name,
            latency_ms=result.latency_ms,
            ok=True,
        )
    )
    pairs[(provider.name, utterance.language, level)].append(
        (utterance.reference_text, result.transcript)
    )


def _build_group_results(
    providers: Sequence[ASRProvider],
    languages: list[str],
    degradation_levels: Sequence[str],
    pairs: dict[tuple[str, str, str], list[tuple[str, str]]],
    latency_records: list[LatencyRecord],
    stub_notes: dict[str, str],
) -> list[GroupResult]:
    results: list[GroupResult] = []
    for provider in providers:
        if provider.name in stub_notes:
            results.append(
                GroupResult(
                    provider=provider.name,
                    language="-",
                    degradation_level="-",
                    utterance_count=0,
                    note=stub_notes[provider.name],
                )
            )
            continue
        for language in languages:
            for level in degradation_levels:
                key = (provider.name, language, level)
                group_pairs = pairs.get(key, [])
                references = [ref for ref, _ in group_pairs]
                hypotheses = [hyp for _, hyp in group_pairs]
                wer_result = corpus_wer(references, hypotheses) if group_pairs else None

                latencies = [
                    r.latency_ms
                    for r in latency_records
                    if r.ok
                    and r.latency_ms is not None
                    and (r.provider, r.language, r.degradation_level) == key
                ]
                failures = sum(
                    1
                    for r in latency_records
                    if not r.ok and (r.provider, r.language, r.degradation_level) == key
                )
                note = f"{failures} request(s) failed" if failures else None

                results.append(
                    GroupResult(
                        provider=provider.name,
                        language=language,
                        degradation_level=level,
                        utterance_count=len(group_pairs),
                        wer=wer_result.wer if wer_result else None,
                        mean_latency_ms=(sum(latencies) / len(latencies)) if latencies else None,
                        p95_latency_ms=percentile(latencies, 95) if latencies else None,
                        note=note,
                    )
                )
    return results
