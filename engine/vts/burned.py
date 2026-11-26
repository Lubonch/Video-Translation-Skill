"""Burned-in subtitle removal: calibration, temporal recovery, section gate, render, verify."""

from __future__ import annotations

import hashlib
import json
import math
import statistics
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from . import media
from .series import load_series
from .sourcing import find_video, series_paths, sha256_file, subtitle_files
from .subtitles import SubtitleCue, SubtitleDocument, load_document

DEFAULT_SECTION_MINUTES = 10
MIN_SECTION_MS = 10 * 60 * 1000


class BurnedError(Exception):
    """Raised when the burned-in removal workflow is unsafe to continue."""


@dataclass
class BurnedParams:
    source_sha256: str
    width: int
    height: int
    box: tuple[int, int, int, int]
    crf: int = 17
    preset: str = "medium"
    threshold: float = 0.25
    opaque_color: str = "black@1.0"
    section_minutes: int = DEFAULT_SECTION_MINUTES
    samples: int = 12
    generated_at: str = ""

    def as_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["box"] = list(self.box)
        return payload

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "BurnedParams":
        try:
            box = tuple(int(item) for item in payload["box"])
        except (KeyError, TypeError, ValueError) as exc:
            raise BurnedError(f"invalid burned calibration box: {exc}") from exc
        if len(box) != 4:
            raise BurnedError("calibration box must be x, y, w, h")
        return cls(
            source_sha256=str(payload.get("source_sha256") or ""),
            width=int(payload.get("width") or 0),
            height=int(payload.get("height") or 0),
            box=(box[0], box[1], box[2], box[3]),
            crf=int(payload.get("crf") or 17),
            preset=str(payload.get("preset") or "medium"),
            threshold=float(payload.get("threshold") or 0.25),
            opaque_color=str(payload.get("opaque_color") or "black@1.0"),
            section_minutes=int(payload.get("section_minutes") or DEFAULT_SECTION_MINUTES),
            samples=int(payload.get("samples") or 12),
            generated_at=str(payload.get("generated_at") or ""),
        )

    @property
    def digest(self) -> str:
        payload = self.as_dict()
        payload.pop("generated_at", None)
        canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def validate(self) -> None:
        x, y, width, height = self.box
        if self.width <= 0 or self.height <= 0:
            raise BurnedError("calibration is missing the source dimensions")
        if width < 4 or height < 4:
            raise BurnedError("calibration box is too small to remove text safely")
        if x < 0 or y < 0 or x + width > self.width or y + height > self.height:
            raise BurnedError("calibration box falls outside the frame")


# ------------------------------------------------------------------- evidence
def _evidence(workspace: Path, name: str) -> Path:
    return workspace / ".vts" / "evidence" / name


def params_path(workspace: Path, series: str, key: str) -> Path:
    return _evidence(workspace, f"burned-{series}-{key}-params.json")


def section_path(workspace: Path, series: str, key: str) -> Path:
    return _evidence(workspace, f"burned-{series}-{key}-section.json")


def hydrate_path(workspace: Path, series: str, key: str) -> Path:
    return _evidence(workspace, f"burned-{series}-{key}-hydrate.json")


def inventory_path(workspace: Path, series: str, key: str) -> Path:
    return _evidence(workspace, f"burned-{series}-{key}-inventory.json")


def verification_path(workspace: Path, series: str, key: str) -> Path:
    return _evidence(workspace, f"burned-{series}-{key}-verify.json")


def _write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
    return path


def save_params(workspace: Path, series: str, key: str, params: BurnedParams) -> Path:
    params.validate()
    return _write_json(
        params_path(workspace, series, key),
        {
            "schema": 1,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "params": params.as_dict(),
            "params_sha256": params.digest,
        },
    )


def load_params(workspace: Path, series: str, key: str) -> BurnedParams:
    path = params_path(workspace, series, key)
    if not path.is_file():
        raise BurnedError(f"no calibration at {path}; run 'vts burned calibrate' first")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BurnedError(f"cannot read calibration {path}: {exc}") from exc
    params = BurnedParams.from_dict(payload.get("params") or {})
    params.validate()
    return params


# ---------------------------------------------------------------- calibration
def frame_diff_bbox(
    cue_frames: Iterable[bytes | None],
    clean_frames: Iterable[bytes | None],
    width: int,
    height: int,
    *,
    threshold: int = 40,
    min_ratio: float = 0.5,
) -> tuple[tuple[int, int, int, int] | None, dict[str, Any]]:
    """Bounding box of pixels that differ consistently between cue and clean frames."""

    pairs = [
        (cue, clean)
        for cue, clean in zip(cue_frames, clean_frames)
        if cue is not None
        and clean is not None
        and len(cue) >= width * height
        and len(clean) >= width * height
    ]
    if not pairs:
        return None, {"samples": 0, "active_pixels": 0, "reason": "no usable frames"}

    counts = [0] * (width * height)
    for cue, clean in pairs:
        for index in range(width * height):
            if abs(cue[index] - clean[index]) >= threshold:
                counts[index] += 1
    required = max(1, math.ceil(min_ratio * len(pairs)))
    active = [index for index, count in enumerate(counts) if count >= required]
    metrics = {
        "samples": len(pairs),
        "active_pixels": len(active),
        "required_hits": required,
    }
    if len(active) < 16:
        metrics["reason"] = "no consistent burned text detected"
        return None, metrics

    xs = [index % width for index in active]
    ys = [index // width for index in active]
    left, right = min(xs), max(xs) + 1
    top, bottom = min(ys), max(ys) + 1
    metrics.update({"bbox": [left, top, right - left, bottom - top]})
    return (left, top, right - left, bottom - top), metrics


def _scale_box(
    box: tuple[int, int, int, int],
    width: int,
    height: int,
    full_width: int,
    full_height: int,
    *,
    padding: int = 4,
) -> tuple[int, int, int, int]:
    x, y, w, h = box
    scale_x = full_width / max(1, width)
    scale_y = full_height / max(1, height)
    left = max(0, int(math.floor(x * scale_x)) - padding)
    top = max(0, int(math.floor(y * scale_y)) - padding)
    right = min(full_width, int(math.ceil((x + w) * scale_x)) + padding)
    bottom = min(full_height, int(math.ceil((y + h) * scale_y)) + padding)
    box_width = max(4, right - left)
    box_height = max(4, bottom - top)
    if box_width % 2:
        box_width -= 1
    if box_height % 2:
        box_height -= 1
    return left, top, box_width, box_height


def select_section(
    cues: list[SubtitleCue],
    duration_ms: int,
    *,
    window_ms: int = MIN_SECTION_MS,
    background_classes: list[tuple[int, str]] | None = None,
) -> dict[str, Any]:
    """Pick the densest continuous window, tie-broken by background class variety."""

    if duration_ms <= 0:
        raise BurnedError("source duration is unknown; cannot select a section")
    window = min(window_ms, duration_ms)
    if not cues:
        return {
            "start_ms": 0,
            "end_ms": window,
            "duration_ms": window,
            "cue_count": 0,
            "density_per_minute": 0.0,
            "background_classes": [],
            "reason": "no cues; using the start of the file",
        }
    candidates = {0, max(0, duration_ms - window)}
    for cue in cues:
        candidates.add(max(0, min(cue.start_ms, duration_ms - window)))
    background_classes = background_classes or []

    best: dict[str, Any] | None = None
    for start in sorted(candidates):
        end = start + window
        inside = [cue for cue in cues if start <= cue.start_ms < end]
        classes = sorted(
            {
                label
                for timestamp, label in background_classes
                if start <= timestamp < end
            }
        )
        density = len(inside) / (window / 60_000) if window else 0.0
        score = len(inside) + 0.5 * len(classes)
        candidate = {
            "start_ms": start,
            "end_ms": end,
            "duration_ms": window,
            "cue_count": len(inside),
            "density_per_minute": round(density, 2),
            "background_classes": classes,
            "score": round(score, 2),
            "reason": "highest cue density and background variety",
        }
        if best is None or (candidate["score"], candidate["density_per_minute"]) > (
            best["score"],
            best["density_per_minute"],
        ):
            best = candidate
    assert best is not None
    return best


def section_inventory(cues: list[SubtitleCue], start_ms: int, end_ms: int) -> dict[str, Any]:
    inside = [cue for cue in cues if start_ms <= cue.start_ms < end_ms]
    gaps: list[int] = []
    ordered = sorted(inside, key=lambda cue: cue.start_ms)
    for previous, current in zip(ordered, ordered[1:]):
        gaps.append(max(0, current.start_ms - previous.end_ms))
    duration = max(1, end_ms - start_ms)
    return {
        "start_ms": start_ms,
        "end_ms": end_ms,
        "duration_ms": duration,
        "cues": len(inside),
        "density_per_minute": round(len(inside) / (duration / 60_000), 2),
        "longest_gap_ms": max(gaps) if gaps else 0,
        "first_cue": ordered[0].index if ordered else None,
        "last_cue": ordered[-1].index if ordered else None,
    }


def classify_background(frame: bytes | None, width: int, height: int) -> str:
    if frame is None or len(frame) < width * height:
        return "unknown"
    values = frame[: width * height]
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / len(values)
    brightness = "dark" if mean < 70 else ("bright" if mean > 175 else "mid")
    texture = "textured" if variance > 900 else "flat"
    return f"{brightness}-{texture}"


def _sample_background(
    workspace: Path,
    video: Path,
    duration_ms: int,
    *,
    width: int = 160,
    height: int = 90,
) -> list[tuple[int, str]]:
    step = max(30_000, duration_ms // 20)
    timestamps = list(range(0, max(1, duration_ms), step))
    frames = media.sample_gray_frames(workspace, video, timestamps, width=width, height=height)
    return [
        (timestamp, classify_background(frame, width, height))
        for timestamp, frame in zip(timestamps, frames)
    ]


# --------------------------------------------------------------- verification
def _region_stats(
    frame: bytes,
    width: int,
    height: int,
    box: tuple[int, int, int, int],
) -> dict[str, float]:
    x, y, w, h = box
    x = max(0, min(width - 1, x))
    y = max(0, min(height - 1, y))
    w = max(1, min(width - x, w))
    h = max(1, min(height - y, h))
    values: list[int] = []
    gradient = 0.0
    for row in range(y, y + h):
        base = row * width
        previous: int | None = None
        for column in range(x, x + w):
            value = frame[base + column]
            values.append(value)
            if previous is not None:
                gradient += abs(value - previous)
            previous = value
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / len(values)
    return {
        "mean": round(mean, 2),
        "variance": round(variance, 2),
        "edge_energy": round(gradient / max(1, len(values)), 3),
    }


def _border_mean(
    frame: bytes,
    width: int,
    height: int,
    box: tuple[int, int, int, int],
    *,
    margin: int = 8,
) -> float:
    x, y, w, h = box
    left = max(0, x - margin)
    top = max(0, y - margin)
    right = min(width, x + w + margin)
    bottom = min(height, y + h + margin)
    values: list[int] = []
    for row in range(top, bottom):
        base = row * width
        for column in range(left, right):
            if x <= column < x + w and y <= row < y + h:
                continue
            values.append(frame[base + column])
    if not values:
        return 0.0
    return sum(values) / len(values)


def classify_removal(
    before: bytes | None,
    after: bytes | None,
    width: int,
    height: int,
    box: tuple[int, int, int, int],
    *,
    threshold: float = 0.25,
) -> dict[str, Any]:
    if before is None or after is None or len(before) < width * height or len(after) < width * height:
        raise BurnedError("cannot classify removal without before/after frames")
    before_stats = _region_stats(before, width, height, box)
    after_stats = _region_stats(after, width, height, box)
    border = _border_mean(after, width, height, box)
    mean_gap = abs(after_stats["mean"] - border)
    ratio = after_stats["edge_energy"] / max(1e-6, before_stats["edge_energy"])
    if after_stats["variance"] <= 1.0 and mean_gap > 20:
        verdict = "masked"
    elif ratio <= threshold:
        verdict = "removed"
    else:
        verdict = "partial"
    return {
        "verdict": verdict,
        "residual_ratio": round(ratio, 3),
        "border_mean": round(border, 2),
        "mean_gap": round(mean_gap, 2),
        "before": before_stats,
        "after": after_stats,
    }


def analyze_removal(
    before_frames: list[bytes | None],
    after_frames: list[bytes | None],
    width: int,
    height: int,
    box: tuple[int, int, int, int],
    *,
    threshold: float = 0.25,
) -> dict[str, Any]:
    pairs = [
        (before, after)
        for before, after in zip(before_frames, after_frames)
        if before is not None and after is not None
    ]
    if not pairs:
        raise BurnedError("no frame pairs available for verification")
    results = [
        classify_removal(before, after, width, height, box, threshold=threshold)
        for before, after in pairs
    ]
    removed = sum(1 for result in results if result["verdict"] == "removed")
    masked = sum(1 for result in results if result["verdict"] == "masked")
    partial = len(results) - removed - masked
    if removed >= max(1, math.ceil(len(results) * 0.6)):
        verdict = "removed"
    elif masked >= max(1, math.ceil(len(results) * 0.6)):
        verdict = "masked"
    else:
        verdict = "partial"
    return {
        "verdict": verdict,
        "frames": len(results),
        "removed_frames": removed,
        "masked_frames": masked,
        "partial_frames": partial,
        "median_residual_ratio": round(statistics.median(result["residual_ratio"] for result in results), 3),
        "per_frame": results,
    }


# -------------------------------------------------------------------- filters
def removal_filter(params: BurnedParams, *, opaque: bool = False) -> str:
    params.validate()
    x, y, w, h = params.box
    if opaque:
        return f"drawbox=x={x}:y={y}:w={w}:h={h}:color={params.opaque_color}:t=fill"
    return f"delogo=x={x}:y={y}:w={w}:h={h}:show=0"


# --------------------------------------------------------------------- render
@dataclass
class BurnedRenderResult:
    output: Path
    command: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    verification: list[str] = field(default_factory=list)
    dry_run: bool = False
    evidence: Path | None = None

    @property
    def verified(self) -> bool:
        return not self.verification


def clean_command(
    workspace: Path,
    video: Path,
    subtitle: Path,
    output: Path,
    params: BurnedParams,
    *,
    language: str,
    title: str,
    section: tuple[int, int] | None = None,
) -> list[str]:
    ffmpeg = media.require_tool(workspace, "ffmpeg")
    command = [ffmpeg, "-y", "-v", "error"]
    if section:
        start_ms, duration_ms = section
        command += ["-ss", f"{start_ms / 1000:.3f}", "-t", f"{duration_ms / 1000:.3f}"]
    command += [
        "-i",
        str(video.resolve()),
        "-i",
        str(subtitle.resolve()),
        "-map",
        "0:v:0",
        "-map",
        "0:a?",
        "-map",
        "1:0",
        "-vf",
        removal_filter(params),
        "-c:v",
        "libx264",
        "-crf",
        str(params.crf),
        "-preset",
        params.preset,
        "-c:a",
        "copy",
        "-c:s",
        "copy",
        "-metadata:s:s:0",
        f"language={language}",
        "-metadata:s:s:0",
        f"title={title}",
        str(output.resolve()),
    ]
    return command


def opaque_command(
    workspace: Path,
    video: Path,
    subtitle: Path,
    output: Path,
    params: BurnedParams,
    *,
    crf: int,
    preset: str,
) -> list[str]:
    ffmpeg = media.require_tool(workspace, "ffmpeg")
    filters = [removal_filter(params, opaque=True)]
    reference = media.filter_path(workspace, subtitle)
    suffix = subtitle.suffix.casefold()
    filters.append(f"ass={reference}" if suffix in (".ass", ".ssa") else f"subtitles={reference}")
    return [
        ffmpeg,
        "-y",
        "-v",
        "error",
        "-i",
        str(video.resolve()),
        "-vf",
        ",".join(filters),
        "-c:v",
        "libx264",
        "-crf",
        str(crf),
        "-preset",
        preset,
        "-c:a",
        "copy",
        "-sn",
        str(output.resolve()),
    ]


def require_section_gate(
    workspace: Path,
    series: str,
    key: str,
    params: BurnedParams,
    *,
    full_duration_ms: int | None = None,
) -> dict[str, Any]:
    path = section_path(workspace, series, key)
    if not path.is_file():
        raise BurnedError(
            f"section gate not found at {path}; render and validate a continuous 10-minute section first"
        )
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BurnedError(f"cannot read section gate {path}: {exc}") from exc
    if not payload.get("approved"):
        raise BurnedError("section gate was not approved; adjust calibration and retry the section")
    if payload.get("params_sha256") != params.digest:
        raise BurnedError("section gate was produced with different calibration parameters")
    if payload.get("source_sha256") != params.source_sha256:
        raise BurnedError("section gate belongs to a different source file")
    required = min(MIN_SECTION_MS, full_duration_ms or MIN_SECTION_MS)
    covered = int(
        payload.get("duration_ms")
        or (payload.get("section") or {}).get("duration_ms")
        or 0
    )
    if covered < required:
        raise BurnedError(
            f"section gate covered {covered} ms; a continuous {required} ms section is required"
        )
    return payload


# ------------------------------------------------------------------ workflows
def find_source_subtitle(workspace: Path, code: str, key: str, override: str | Path | None = None) -> Path:
    if override is not None:
        path = Path(override).expanduser().resolve()
        if not path.is_file():
            raise BurnedError(f"subtitle not found: {path}")
        return path
    series_directory, manifest = load_series(workspace, code)
    paths = series_paths(series_directory, manifest)
    candidates = subtitle_files(paths["sub_source"], manifest, key)
    if not candidates:
        raise BurnedError(f"no source subtitle for {key!r}; pass --subtitle")
    return candidates[0]


def hydrate(
    workspace: Path,
    code: str,
    key: str,
    *,
    video: str | Path | None = None,
    subtitle: str | Path | None = None,
) -> dict[str, Any]:
    series_directory, manifest = load_series(workspace, code)
    paths = series_paths(series_directory, manifest)
    source_video = Path(video).expanduser().resolve() if video else find_video(paths["original"], manifest, key)
    if source_video is None or not source_video.is_file():
        raise BurnedError(f"source video for {key!r} not found")
    subtitle_path = find_source_subtitle(workspace, code, key, subtitle)
    info = media.probe(workspace, source_video)
    duration = media.duration_ms(info)
    width, height = media.video_size(info)
    payload = {
        "schema": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "series": code,
        "key": key,
        "video": str(source_video),
        "video_sha256": sha256_file(source_video),
        "duration_ms": duration,
        "width": width,
        "height": height,
        "video_streams": len([s for s in info.get("streams") or [] if s.get("codec_type") == "video"]),
        "audio_streams": len(media.audio_streams(info)),
        "subtitle_streams": media.subtitle_streams(info),
        "subtitle": str(subtitle_path),
        "ok": bool(duration and width and height),
    }
    _write_json(hydrate_path(workspace, code, key), payload)
    return payload


def calibrate(
    workspace: Path,
    code: str,
    key: str,
    *,
    video: str | Path | None = None,
    subtitle: str | Path | None = None,
    samples: int = 12,
    threshold: int = 40,
    crf: int = 17,
    preset: str = "medium",
) -> tuple[BurnedParams, dict[str, Any]]:
    if samples < 4:
        raise BurnedError("use at least 4 calibration samples")
    series_directory, manifest = load_series(workspace, code)
    paths = series_paths(series_directory, manifest)
    source_video = Path(video).expanduser().resolve() if video else find_video(paths["original"], manifest, key)
    if source_video is None or not source_video.is_file():
        raise BurnedError(f"source video for {key!r} not found")
    subtitle_path = find_source_subtitle(workspace, code, key, subtitle)
    info = media.probe(workspace, source_video)
    duration = media.duration_ms(info) or 0
    full_width, full_height = media.video_size(info)
    if not duration or not full_width or not full_height:
        raise BurnedError("cannot read duration or resolution from the source video")
    document = load_document(subtitle_path)
    cues = [cue for cue in document.cues if cue.duration_ms > 0]
    if not cues:
        raise BurnedError("source subtitle has no usable cues for calibration")
    step = max(1, len(cues) // samples)
    chosen = cues[::step][:samples]

    width, height = 320, 180
    cue_times = [(cue.start_ms + cue.end_ms) // 2 for cue in chosen]
    clean_times: list[int] = []
    for cue in chosen:
        before = cue.start_ms - 500
        after = cue.end_ms + 500
        candidate = before if before >= 0 else after
        if candidate > duration:
            candidate = max(0, cue.start_ms - 500)
        clean_times.append(candidate)
    cue_frames = media.sample_gray_frames(workspace, source_video, cue_times, width=width, height=height)
    clean_frames = media.sample_gray_frames(workspace, source_video, clean_times, width=width, height=height)
    box, metrics = frame_diff_bbox(cue_frames, clean_frames, width, height, threshold=threshold)
    if box is None:
        raise BurnedError(
            "calibration found no consistent burned text; verify the subtitle timings or increase --samples"
        )
    scaled = _scale_box(box, width, height, full_width, full_height)
    params = BurnedParams(
        source_sha256=sha256_file(source_video),
        width=full_width,
        height=full_height,
        box=scaled,
        crf=crf,
        preset=preset,
        threshold=float(threshold),
        samples=samples,
        generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    params.validate()
    save_params(workspace, code, key, params)
    calibration = {
        "schema": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "series": code,
        "key": key,
        "video": str(source_video),
        "subtitle": str(subtitle_path),
        "low_res_bbox": list(box),
        "low_res_size": [width, height],
        "scaled_bbox": list(scaled),
        "params_sha256": params.digest,
        "metrics": metrics,
        "samples_requested": samples,
        "samples_used": metrics["samples"],
    }
    _write_json(_evidence(workspace, f"burned-{code}-{key}-calibration.json"), calibration)
    return params, calibration


def inventory(
    workspace: Path,
    code: str,
    key: str,
    *,
    subtitle: str | Path | None = None,
    section_minutes: int = DEFAULT_SECTION_MINUTES,
) -> dict[str, Any]:
    series_directory, manifest = load_series(workspace, code)
    paths = series_paths(series_directory, manifest)
    source_video = find_video(paths["original"], manifest, key)
    if source_video is None:
        raise BurnedError(f"source video for {key!r} not found")
    info = media.probe(workspace, source_video)
    duration = media.duration_ms(info) or 0
    subtitle_path = find_source_subtitle(workspace, code, key, subtitle)
    document = load_document(subtitle_path)
    backgrounds = _sample_background(workspace, source_video, duration)
    section = select_section(
        document.cues,
        duration,
        window_ms=max(MIN_SECTION_MS, section_minutes * 60_000),
        background_classes=backgrounds,
    )
    payload = {
        "schema": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "series": code,
        "key": key,
        "video": str(source_video),
        "duration_ms": duration,
        "subtitle": str(subtitle_path),
        "section": section,
        "section_inventory": section_inventory(document.cues, section["start_ms"], section["end_ms"]),
        "background_classes": [
            {"timestamp_ms": timestamp, "class": label} for timestamp, label in backgrounds
        ],
    }
    _write_json(inventory_path(workspace, code, key), payload)
    return payload


def recover(
    workspace: Path,
    code: str,
    key: str,
) -> Path:
    params = load_params(workspace, code, key)
    mask = _evidence(workspace, f"burned-{code}-{key}-mask.pgm")
    media.write_pgm_mask(mask, params.width, params.height, params.box)
    _write_json(
        _evidence(workspace, f"burned-{code}-{key}-recover.json"),
        {
            "schema": 1,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "series": code,
            "key": key,
            "method": "temporal delogo reconstruction",
            "mask": str(mask),
            "box": list(params.box),
            "params_sha256": params.digest,
        },
    )
    return mask


def _prepare_subtitle(workspace: Path, absolute: Path, height: int) -> Path:
    from .render import prepare_filter_subtitle

    temp_dir = media.temporary_dir(workspace)
    prepared, _warnings = prepare_filter_subtitle(
        workspace, absolute, video_height=height, temp_dir=temp_dir
    )
    return prepared


def section_gate(
    workspace: Path,
    code: str,
    key: str,
    *,
    subtitle: str | Path | None = None,
    section_minutes: int = DEFAULT_SECTION_MINUTES,
) -> dict[str, Any]:
    series_directory, manifest = load_series(workspace, code)
    paths = series_paths(series_directory, manifest)
    source_video = find_video(paths["original"], manifest, key)
    if source_video is None:
        raise BurnedError(f"source video for {key!r} not found")
    params = load_params(workspace, code, key)
    if sha256_file(source_video) != params.source_sha256:
        raise BurnedError("calibration belongs to another source; recalibrate before gating")
    subtitle_path = find_source_subtitle(workspace, code, key, subtitle)
    info = media.probe(workspace, source_video)
    duration = media.duration_ms(info) or 0
    backgrounds = _sample_background(workspace, source_video, duration)
    document = load_document(subtitle_path)
    section = select_section(
        document.cues,
        duration,
        window_ms=max(MIN_SECTION_MS, section_minutes * 60_000),
        background_classes=backgrounds,
    )
    height = media.video_size(info)[1] or params.height
    temp_dir = media.temporary_dir(workspace)
    section_doc = SubtitleDocument(format="ass", cues=[])
    for cue in document.cues:
        if cue.end_ms <= section["start_ms"] or cue.start_ms >= section["end_ms"]:
            continue
        clone = cue.copy()
        clone.start_ms = max(0, cue.start_ms - section["start_ms"])
        clone.end_ms = min(section["duration_ms"], cue.end_ms - section["start_ms"])
        if clone.end_ms > clone.start_ms:
            section_doc.cues.append(clone)
    section_subtitle = temp_dir / "section-subtitles.ass"
    from .subtitles import dump_document

    dump_document(section_doc, section_subtitle, format="ass")
    prepared = _prepare_subtitle(workspace, section_subtitle, height)
    rendered = temp_dir / f"section-{key}.mkv"
    language = str((manifest.get("languages") or {}).get("target") or "und")
    command = clean_command(
        workspace,
        source_video,
        prepared,
        rendered,
        params,
        language=language,
        title=f"{manifest.get('name') or code} — {key} section",
        section=(section["start_ms"], section["duration_ms"]),
    )

    media.run(command, cwd=workspace)
    if not rendered.is_file():
        raise BurnedError("section render produced no output")

    cues = [
        cue
        for cue in document.cues
        if section["start_ms"] <= cue.start_ms < section["end_ms"]
    ][:24]
    before_timestamps = [(cue.start_ms + cue.end_ms) // 2 for cue in cues]
    after_timestamps = [timestamp - section["start_ms"] for timestamp in before_timestamps]
    if not before_timestamps:
        before_timestamps = [section["start_ms"] + section["duration_ms"] // 2]
        after_timestamps = [section["duration_ms"] // 2]
    sample_width, sample_height = 160, 90
    box = _scale_box(
        params.box,
        params.width,
        params.height,
        sample_width,
        sample_height,
        padding=0,
    )
    before_frames = media.sample_gray_frames(
        workspace, source_video, before_timestamps, width=sample_width, height=sample_height
    )
    after_frames = media.sample_gray_frames(
        workspace, rendered, after_timestamps, width=sample_width, height=sample_height
    )
    analysis = analyze_removal(
        before_frames, after_frames, sample_width, sample_height, box, threshold=params.threshold
    )
    approved = analysis["verdict"] == "removed"
    payload = {
        "schema": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "series": code,
        "key": key,
        "source": str(source_video),
        "source_sha256": params.source_sha256,
        "params_sha256": params.digest,
        "section": section,
        "duration_ms": section["duration_ms"],
        "section_inventory": section_inventory(
            document.cues, section["start_ms"], section["end_ms"]
        ),
        "render": str(rendered),
        "analysis": {name: value for name, value in analysis.items() if name != "per_frame"},
        "approved": approved,
        "reason": (
            "section passed removal verification"
            if approved
            else "section did not show real removal; adjust calibration before the full file"
        ),
    }
    _write_json(section_path(workspace, code, key), payload)
    if not approved:
        raise BurnedError(payload["reason"])
    return payload


def render_clean_delivery(
    workspace: Path,
    code: str,
    key: str,
    *,
    video: Path,
    subtitle: Path,
    output: Path,
    force: bool = False,
    dry_run: bool = False,
) -> BurnedRenderResult:
    if output.exists() and not force:
        raise BurnedError(f"delivery already exists at {output}; use --force")
    params = load_params(workspace, code, key)
    if sha256_file(video) != params.source_sha256:
        raise BurnedError("calibration belongs to another source; recalibrate before rendering")
    info = media.probe(workspace, video)
    duration = media.duration_ms(info)
    require_section_gate(workspace, code, key, params, full_duration_ms=duration)
    height = media.video_size(info)[1] or params.height
    prepared = _prepare_subtitle(workspace, subtitle, height)
    _series_directory, manifest = load_series(workspace, code)
    language = str((manifest.get("languages") or {}).get("target") or "und")
    command = clean_command(
        workspace,
        video,
        prepared,
        output,
        params,
        language=language,
        title=f"{manifest.get('name') or code} — {key}",
    )
    result = BurnedRenderResult(output=output, command=command, dry_run=dry_run)
    if dry_run:
        return result
    output.parent.mkdir(parents=True, exist_ok=True)
    media.run(command, cwd=workspace)
    ok, problems = media.verify_softsub(workspace, output, language)
    result.verification = [] if ok else problems
    result.evidence = _write_json(
        _evidence(workspace, f"burned-{code}-{key}-render.json"),
        {
            "schema": 1,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "series": code,
            "key": key,
            "format": "mkv-softsub-clean",
            "source": str(video),
            "output": str(output),
            "params": params.as_dict(),
            "params_sha256": params.digest,
            "command": command,
            "verification": result.verification,
        },
    )
    return result


def render_opaque_delivery(
    workspace: Path,
    code: str,
    key: str,
    *,
    video: Path,
    subtitle: Path,
    output: Path,
    settings: dict[str, Any],
    force: bool = False,
    dry_run: bool = False,
) -> BurnedRenderResult:
    if output.exists() and not force:
        raise BurnedError(f"delivery already exists at {output}; use --force")
    params = load_params(workspace, code, key)
    color = settings.get("color")
    if isinstance(color, str) and color.strip():
        params.opaque_color = color.strip()
    prepared = _prepare_subtitle(workspace, subtitle, params.height)
    command = opaque_command(
        workspace,
        video,
        prepared,
        output,
        params,
        crf=int(settings.get("crf") or 18),
        preset=str(settings.get("preset") or "veryfast"),
    )
    result = BurnedRenderResult(output=output, command=command, dry_run=dry_run)
    result.warnings.append("opaque box requested: this masks text, it does not remove it")
    if dry_run:
        return result
    output.parent.mkdir(parents=True, exist_ok=True)
    media.run(command, cwd=workspace)
    info = media.probe(workspace, video)
    ok, problems = media.verify_hardsub(
        workspace, output, source_duration_ms=media.duration_ms(info)
    )
    result.verification = [] if ok else problems
    result.evidence = _write_json(
        _evidence(workspace, f"burned-{code}-{key}-opaque.json"),
        {
            "schema": 1,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "series": code,
            "key": key,
            "format": "mp4-hardsub-opaque",
            "output": str(output),
            "params": params.as_dict(),
            "command": command,
            "verification": result.verification,
        },
    )
    return result


def verify(
    workspace: Path,
    code: str,
    key: str,
    *,
    rendered: str | Path,
    subtitle: str | Path | None = None,
    samples: int = 24,
) -> dict[str, Any]:
    series_directory, manifest = load_series(workspace, code)
    paths = series_paths(series_directory, manifest)
    source_video = find_video(paths["original"], manifest, key)
    if source_video is None:
        raise BurnedError(f"source video for {key!r} not found")
    params = load_params(workspace, code, key)
    subtitle_path = find_source_subtitle(workspace, code, key, subtitle)
    document = load_document(subtitle_path)
    cues = [cue for cue in document.cues if cue.duration_ms > 0]
    if not cues:
        raise BurnedError("source subtitle has no usable cues")
    step = max(1, len(cues) // samples)
    timestamps = [((cue.start_ms + cue.end_ms) // 2) for cue in cues[::step][:samples]]
    width, height = 160, 90
    box = _scale_box(params.box, params.width, params.height, width, height, padding=0)
    before = media.sample_gray_frames(workspace, source_video, timestamps, width=width, height=height)
    after = media.sample_gray_frames(workspace, rendered, timestamps, width=width, height=height)
    analysis = analyze_removal(before, after, width, height, box, threshold=params.threshold)
    payload = {
        "schema": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "series": code,
        "key": key,
        "source": str(source_video),
        "rendered": str(rendered),
        "params_sha256": params.digest,
        "analysis": {name: value for name, value in analysis.items() if name != "per_frame"},
        "removed": analysis["verdict"] == "removed",
        "masked_only": analysis["verdict"] == "masked",
    }
    _write_json(verification_path(workspace, code, key), payload)
    return payload


__all__ = [
    "BurnedError",
    "BurnedParams",
    "BurnedRenderResult",
    "DEFAULT_SECTION_MINUTES",
    "MIN_SECTION_MS",
    "analyze_removal",
    "calibrate",
    "classify_background",
    "classify_removal",
    "clean_command",
    "find_source_subtitle",
    "frame_diff_bbox",
    "hydrate",
    "inventory",
    "load_params",
    "opaque_command",
    "params_path",
    "recover",
    "removal_filter",
    "render_clean_delivery",
    "render_opaque_delivery",
    "require_section_gate",
    "save_params",
    "section_gate",
    "section_inventory",
    "select_section",
    "verify",
]
