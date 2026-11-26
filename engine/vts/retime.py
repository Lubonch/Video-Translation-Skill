"""Cue alignment and subtitle retiming against our own copy.

The external subtitle contributes text, never authoritative timings: every
candidate is aligned and retimed against the reference track before use.
"""

from __future__ import annotations

import json
import re
import statistics
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .subtitles import SubtitleCue, SubtitleDocument

WORD_RE = re.compile(r"[^\W\d_]+", re.UNICODE)
RETIME_MODES = ("auto", "global", "snap")


class RetimeError(Exception):
    """Raised when a subtitle cannot be aligned or retimed."""


@dataclass
class CueMatch:
    base_index: int
    ref_index: int | None
    similarity: float
    before_delta_ms: int | None = None
    after_delta_ms: int | None = None


@dataclass
class Alignment:
    matches: list[CueMatch]
    coverage: float
    base_count: int
    reference_count: int


@dataclass
class RetimeResult:
    document: SubtitleDocument
    report: dict[str, Any]
    aligned: Alignment = field(repr=False, default=None)  # type: ignore[assignment]

    @property
    def accepted(self) -> bool:
        return bool(self.report.get("accepted"))

    def write(self, path: str | Path) -> Path:
        from .subtitles import dump_document

        return dump_document(self.document, path)

    def write_report(self, path: str | Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(self.report, indent=2, ensure_ascii=False), encoding="utf-8")
        return target


def _tokens(text: str) -> set[str]:
    return {match.group(0).casefold() for match in WORD_RE.finditer(text or "")}


def similarity(left: str, right: str) -> float:
    left_tokens = _tokens(left)
    right_tokens = _tokens(right)
    if not left_tokens and not right_tokens:
        return 1.0
    if not left_tokens or not right_tokens:
        return 0.0
    return len(left_tokens & right_tokens) / len(left_tokens | right_tokens)


def _median(values: Iterable[float]) -> float:
    values = list(values)
    return float(statistics.median(values)) if values else 0.0


def align_documents(
    base: SubtitleDocument,
    reference: SubtitleDocument,
    *,
    window: int = 20,
    min_similarity: float = 0.25,
) -> Alignment:
    """Monotonic greedy alignment: cue i matches a nearby reference cue by text."""

    matches: list[CueMatch] = []
    previous = -1
    for index, cue in enumerate(base.cues):
        start = max(0, previous + 1 - 5)
        stop = min(len(reference.cues), previous + 1 + window)
        best_index: int | None = None
        best_score = 0.0
        best_distance = 0
        for candidate_index in range(start, stop):
            candidate = reference.cues[candidate_index]
            score = similarity(cue.text, candidate.text)
            distance = abs(cue.start_ms - candidate.start_ms)
            if score > best_score or (score == best_score and best_index is not None and distance < best_distance):
                best_index = candidate_index
                best_score = score
                best_distance = distance
        if best_index is not None and best_score >= min_similarity:
            matches.append(CueMatch(index, best_index, best_score))
            previous = best_index
        else:
            matches.append(CueMatch(index, None, best_score))

    matched = sum(1 for match in matches if match.ref_index is not None)
    coverage = matched / len(base.cues) if base.cues else 0.0
    return Alignment(matches, coverage, len(base.cues), len(reference.cues))


def _matched_pairs(base: SubtitleDocument, reference: SubtitleDocument, alignment: Alignment) -> list[tuple[int, int]]:
    pairs: list[tuple[int, int]] = []
    for match in alignment.matches:
        if match.ref_index is None:
            continue
        pairs.append((base.cues[match.base_index].start_ms, reference.cues[match.ref_index].start_ms))
    return pairs


def _fit_linear(pairs: list[tuple[int, int]]) -> tuple[float, float]:
    if not pairs:
        return 1.0, 0.0
    if len(pairs) == 1:
        x, y = pairs[0]
        return 1.0, float(y - x)

    active = list(pairs)
    scale, offset = 1.0, _median(y - x for x, y in active)
    for _ in range(2):
        mean_x = statistics.fmean(x for x, _ in active)
        mean_y = statistics.fmean(y for _, y in active)
        denominator = sum((x - mean_x) ** 2 for x, _ in active)
        if denominator == 0:
            scale = 1.0
            offset = _median(y - x for x, y in active)
            break
        scale = sum((x - mean_x) * (y - mean_y) for x, y in active) / denominator
        scale = max(0.5, min(2.0, scale))
        offset = mean_y - scale * mean_x
        residuals = [abs(scale * x + offset - y) for x, y in active]
        center = _median(residuals)
        mad = _median(abs(value - center) for value in residuals)
        limit = max(250.0, 3.0 * mad)
        trimmed = [pair for pair, residual in zip(active, residuals) if residual <= limit]
        if len(trimmed) < 2 or len(trimmed) == len(active):
            break
        active = trimmed
    return scale, offset


def _stats(values: list[int]) -> dict[str, float | int | None]:
    if not values:
        return {"count": 0, "median_ms": None, "mean_ms": None, "max_ms": None}
    return {
        "count": len(values),
        "median_ms": round(_median(values), 1),
        "mean_ms": round(statistics.fmean(values), 1),
        "max_ms": max(values),
    }


def _evaluate(
    base: SubtitleDocument,
    reference: SubtitleDocument,
    alignment: Alignment,
    scale: float,
    offset: float,
    *,
    snap: bool,
    snap_tolerance: int,
    snap_similarity: float,
) -> tuple[list[int], list[int], list[int], int]:
    after_deltas: list[int] = []
    durations: list[int] = []
    starts: list[int] = []
    snapped = 0
    for match in alignment.matches:
        cue = base.cues[match.base_index]
        start = round(scale * cue.start_ms + offset)
        end = start + cue.duration_ms
        if snap and match.ref_index is not None and match.similarity >= snap_similarity:
            candidate = reference.cues[match.ref_index]
            if abs(candidate.start_ms - start) <= snap_tolerance:
                start = candidate.start_ms
                end = candidate.end_ms
                snapped += 1
        starts.append(max(0, start))
        durations.append(max(0, end - start))
        if match.ref_index is not None:
            after_deltas.append(abs(start - reference.cues[match.ref_index].start_ms))
    return starts, durations, after_deltas, snapped


def retime_document(
    base: SubtitleDocument,
    reference: SubtitleDocument,
    *,
    mode: str = "auto",
    window: int = 20,
    min_similarity: float = 0.25,
    snap_tolerance: int = 1000,
    snap_similarity: float = 0.55,
) -> RetimeResult:
    if mode not in RETIME_MODES:
        raise RetimeError(f"unknown retime mode {mode!r}; expected one of {list(RETIME_MODES)}")

    alignment = align_documents(base, reference, window=window, min_similarity=min_similarity)
    pairs = _matched_pairs(base, reference, alignment)

    before_deltas = [
        abs(base.cues[match.base_index].start_ms - reference.cues[match.ref_index].start_ms)
        for match in alignment.matches
        if match.ref_index is not None
    ]

    if pairs:
        global_scale, global_offset = 1.0, _median(y - x for x, y in pairs)
        linear_scale, linear_offset = _fit_linear(pairs)
    else:
        count = min(len(base.cues), len(reference.cues))
        fallback_pairs = [
            (base.cues[index].start_ms, reference.cues[index].start_ms) for index in range(count)
        ]
        global_scale, global_offset = 1.0, _median(y - x for x, y in fallback_pairs) if fallback_pairs else 0.0
        linear_scale, linear_offset = _fit_linear(fallback_pairs)
        before_deltas = [abs(x - y) for x, y in fallback_pairs]

    candidates: list[dict[str, Any]] = []
    option_specs = [("global", global_scale, global_offset, False)]
    if mode in ("auto", "snap"):
        option_specs.append(("snap", global_scale, global_offset, True))
    if mode == "auto":
        option_specs.append(("linear", linear_scale, linear_offset, False))
    if mode == "snap":
        option_specs = [("snap", global_scale, global_offset, True)]
    if mode == "global":
        option_specs = [("global", global_scale, global_offset, False)]

    for name, scale, offset, snap in option_specs:
        starts, durations, deltas, snapped = _evaluate(
            base,
            reference,
            alignment,
            scale,
            offset,
            snap=snap,
            snap_tolerance=snap_tolerance,
            snap_similarity=snap_similarity,
        )
        invalid = sum(1 for duration in durations if duration <= 0)
        candidates.append(
            {
                "name": name,
                "scale": scale,
                "offset_ms": offset,
                "starts": starts,
                "durations": durations,
                "after_deltas": deltas,
                "snapped": snapped,
                "invalid": invalid,
                "score": (float(_median(deltas)) if deltas else float("inf")) + invalid * 5_000,
            }
        )

    chosen = min(candidates, key=lambda item: (item["score"], item["name"]))
    after_deltas = chosen["after_deltas"]
    before_stats = _stats(before_deltas)
    after_stats = _stats(after_deltas)
    accepted = (
        bool(pairs)
        and alignment.coverage >= 0.1
        and before_stats["median_ms"] is not None
        and after_stats["median_ms"] is not None
        and float(after_stats["median_ms"]) < float(before_stats["median_ms"])
    )

    cues: list[SubtitleCue] = []
    per_cue: list[dict[str, Any]] = []
    for position, match in enumerate(alignment.matches):
        original = base.cues[match.base_index]
        clone = original.copy()
        clone.start_ms = chosen["starts"][position]
        clone.end_ms = clone.start_ms + chosen["durations"][position]
        cues.append(clone)
        reference_start = (
            reference.cues[match.ref_index].start_ms if match.ref_index is not None else None
        )
        per_cue.append(
            {
                "cue": original.index,
                "ref_cue": (reference.cues[match.ref_index].index if match.ref_index is not None else None),
                "similarity": round(match.similarity, 3),
                "before_delta_ms": (
                    abs(original.start_ms - reference_start) if reference_start is not None else None
                ),
                "after_delta_ms": (
                    abs(clone.start_ms - reference_start) if reference_start is not None else None
                ),
            }
        )

    report = {
        "schema": 1,
        "mode": mode,
        "selected": chosen["name"],
        "coverage": round(alignment.coverage, 3),
        "base_cues": alignment.base_count,
        "reference_cues": alignment.reference_count,
        "matched_cues": len(pairs),
        "snapped_cues": chosen["snapped"],
        "scale": round(chosen["scale"], 6),
        "offset_ms": round(float(chosen["offset_ms"]), 1),
        "before": before_stats,
        "after": after_stats,
        "accepted": accepted,
        "warnings": [],
        "per_cue": per_cue,
    }
    if not acceptance_supported(accepted, alignment.coverage):
        report["warnings"].append("low coverage: retiming cannot be trusted, treat the file as glossary only")
    return RetimeResult(document=base.with_cues(cues), report=report, aligned=alignment)


def acceptance_supported(accepted: bool, coverage: float) -> bool:
    return accepted and coverage >= 0.1


def format_summary(report: dict[str, Any]) -> str:
    before = report.get("before") or {}
    after = report.get("after") or {}
    status = "accepted" if report.get("accepted") else "not accepted"
    return (
        f"{status}: {report.get('selected')} retime, coverage {report.get('coverage')}, "
        f"median residual {before.get('median_ms')} -> {after.get('median_ms')} ms, "
        f"max {before.get('max_ms')} -> {after.get('max_ms')} ms"
    )


__all__ = [
    "Alignment",
    "CueMatch",
    "RETIME_MODES",
    "RetimeError",
    "RetimeResult",
    "acceptance_supported",
    "align_documents",
    "format_summary",
    "retime_document",
    "similarity",
]
