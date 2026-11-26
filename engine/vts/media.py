"""ffmpeg/ffprobe helpers: probing, subtitle extraction, rendering, verification."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from .doctor import find_tool

VIDEO_EXTS = (".mkv", ".mp4", ".avi", ".mov", ".webm", ".m4v", ".ts")
TEXT_SUB_CODECS = ("subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text")
BITMAP_SUB_CODECS = ("hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub")
ISO639_2 = {
    "es": "spa",
    "en": "eng",
    "fr": "fra",
    "de": "deu",
    "pt": "por",
    "it": "ita",
    "ja": "jpn",
    "ko": "kor",
    "zh": "zho",
    "ru": "rus",
    "ar": "ara",
}


class MediaError(Exception):
    """Raised when an external multimedia tool fails or is unavailable."""


@dataclass
class ToolResult:
    command: list[str]
    stdout: str = ""
    stderr: str = ""


def require_tool(workspace: Path, name: str) -> str:
    path, source = find_tool(workspace, name)
    if not path:
        raise MediaError(f"{name} not found ({source}); configure tools.{name} or add it to PATH")
    return path


def run(command: list[str], *, cwd: str | Path | None = None) -> ToolResult:
    try:
        completed = subprocess.run(
            command,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            check=False,
        )
    except OSError as exc:
        raise MediaError(f"cannot execute {command[0]}: {exc}") from exc
    stdout = completed.stdout.decode("utf-8", errors="replace")
    stderr = completed.stderr.decode("utf-8", errors="replace")
    if completed.returncode != 0:
        tail = stderr.strip().splitlines()[-6:]
        raise MediaError(
            f"{Path(command[0]).name} failed with exit {completed.returncode}: " + " | ".join(tail)
        )
    return ToolResult(command, stdout, stderr)


def probe(workspace: Path, path: str | Path) -> dict[str, Any]:
    ffprobe = require_tool(workspace, "ffprobe")
    target = str(Path(path).expanduser().resolve())
    result = run(
        [
            ffprobe,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            target,
        ]
    )
    try:
        payload = json.loads(result.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise MediaError(f"ffprobe returned invalid JSON for {target}: {exc}") from exc
    if not isinstance(payload, dict):
        raise MediaError(f"ffprobe returned no data for {target}")
    return payload


def duration_ms(info: dict[str, Any]) -> int | None:
    fmt = info.get("format") if isinstance(info.get("format"), dict) else {}
    try:
        return int(round(float(fmt.get("duration")) * 1000))
    except (TypeError, ValueError):
        for stream in info.get("streams") or []:
            try:
                return int(round(float(stream.get("duration")) * 1000))
            except (TypeError, ValueError):
                continue
    return None


def video_stream(info: dict[str, Any]) -> dict[str, Any] | None:
    for stream in info.get("streams") or []:
        if stream.get("codec_type") == "video" and not stream.get("disposition", {}).get("attached_pic"):
            return stream
    return None


def video_size(info: dict[str, Any]) -> tuple[int | None, int | None]:
    stream = video_stream(info)
    if not stream:
        return None, None
    return stream.get("width"), stream.get("height")


def audio_streams(info: dict[str, Any]) -> list[dict[str, Any]]:
    return [stream for stream in info.get("streams") or [] if stream.get("codec_type") == "audio"]


def subtitle_streams(info: dict[str, Any]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for stream in info.get("streams") or []:
        if stream.get("codec_type") != "subtitle":
            continue
        codec = str(stream.get("codec_name") or "")
        tags = stream.get("tags") if isinstance(stream.get("tags"), dict) else {}
        result.append(
            {
                "index": stream.get("index"),
                "codec": codec,
                "text": codec in TEXT_SUB_CODECS,
                "bitmap": codec in BITMAP_SUB_CODECS,
                "language": str(tags.get("language") or "").casefold(),
                "title": str(tags.get("title") or ""),
            }
        )
    return result


def accepted_languages(code: str) -> set[str]:
    code = code.casefold()
    return {code, ISO639_2.get(code, code), code[:3]}


def stream_language_matches(stream_language: str, target_code: str) -> bool:
    return stream_language.casefold() in accepted_languages(target_code)


def extract_subtitle_stream(
    workspace: Path,
    video: str | Path,
    stream_index: int,
    destination: str | Path,
    *,
    prefer_text: bool = True,
) -> Path:
    ffmpeg = require_tool(workspace, "ffmpeg")
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    suffix = target.suffix.casefold()
    if suffix not in (".ass", ".ssa", ".srt", ".vtt"):
        target = target.with_suffix(".ass")
        suffix = ".ass"
    codec = "ass" if suffix in (".ass", ".ssa") else "srt"
    if suffix == ".vtt":
        codec = "webvtt"
    del prefer_text
    run(
        [
            ffmpeg,
            "-y",
            "-v",
            "error",
            "-i",
            str(Path(video).expanduser().resolve()),
            "-map",
            f"0:{stream_index}",
            "-c:s",
            codec,
            str(target.resolve()),
        ]
    )
    if not target.is_file() or target.stat().st_size == 0:
        raise MediaError(f"ffmpeg produced no subtitle text for stream {stream_index}")
    return target


def sanitized_copy(source: str | Path, temp_dir: Path, *, tag: str | None = None) -> Path:
    """Copy a subtitle to a clean name so ASS filter paths have no brackets/quotes."""

    source_path = Path(source).expanduser().resolve()
    temp_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()[:8]
    label = f"vts-{tag + '-' if tag else ''}{digest}{source_path.suffix.casefold()}"
    if label.endswith(".ssa"):
        label = label[:-4] + ".ass"
    destination = temp_dir / label
    shutil.copyfile(source_path, destination)
    return destination


def filter_path(workspace: Path, path: str | Path) -> str:
    """Path usable inside an ffmpeg filter, relative to the workspace when possible."""

    target = Path(path).expanduser().resolve()
    try:
        relative = target.relative_to(workspace.resolve())
    except ValueError:
        relative = target
    text = relative.as_posix()
    return text.replace(":", "\\:").replace("'", "\\'")


def softsub_command(
    workspace: Path,
    video: Path,
    subtitle: Path,
    output: Path,
    *,
    language: str,
    title: str,
    copy_subtitle: bool = True,
) -> list[str]:
    ffmpeg = require_tool(workspace, "ffmpeg")
    command = [
        ffmpeg,
        "-y",
        "-v",
        "error",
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
    ]
    command += ["-c", "copy"] if copy_subtitle else ["-c:v", "copy", "-c:a", "copy", "-c:s", "ass"]
    command += [
        "-metadata:s:s:0",
        f"language={language}",
        "-metadata:s:s:0",
        f"title={title}",
        str(output.resolve()),
    ]
    return command


def hardsub_command(
    workspace: Path,
    video: Path,
    subtitle: Path,
    output: Path,
    *,
    crf: int,
    preset: str,
    extra_filters: Iterable[str] = (),
) -> list[str]:
    ffmpeg = require_tool(workspace, "ffmpeg")
    filters = list(extra_filters)
    suffix = subtitle.suffix.casefold()
    reference = filter_path(workspace, subtitle)
    if suffix in (".ass", ".ssa"):
        filters.append(f"ass={reference}")
    else:
        filters.append(f"subtitles={reference}")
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


def verify_softsub(
    workspace: Path,
    path: Path,
    target_language: str,
) -> tuple[bool, list[str]]:
    problems: list[str] = []
    try:
        info = probe(workspace, path)
    except MediaError as exc:
        return False, [str(exc)]
    if video_stream(info) is None:
        problems.append("no video stream")
    if not audio_streams(info):
        problems.append("no audio stream")
    subtitles = subtitle_streams(info)
    if not any(stream_language_matches(stream["language"], target_language) for stream in subtitles):
        found = ", ".join(stream["language"] or "und" for stream in subtitles) or "none"
        problems.append(f"no subtitle track in target language {target_language!r} (found: {found})")
    if duration_ms(info) in (None, 0):
        problems.append("duration is missing or zero")
    return not problems, problems


def verify_hardsub(
    workspace: Path,
    path: Path,
    *,
    source_duration_ms: int | None = None,
) -> tuple[bool, list[str]]:
    problems: list[str] = []
    try:
        info = probe(workspace, path)
    except MediaError as exc:
        return False, [str(exc)]
    if video_stream(info) is None:
        problems.append("no video stream")
    if not audio_streams(info):
        problems.append("no audio stream")
    if subtitle_streams(info):
        problems.append("hardsub output still contains a separate subtitle track")
    rendered = duration_ms(info)
    if rendered in (None, 0):
        problems.append("duration is missing or zero")
    elif source_duration_ms:
        tolerance = max(1_500, int(source_duration_ms * 0.01))
        if abs(rendered - source_duration_ms) > tolerance:
            problems.append(
                f"duration mismatch: source {source_duration_ms} ms vs output {rendered} ms"
            )
    return not problems, problems


def sample_gray_frames(
    workspace: Path,
    video: str | Path,
    timestamps_ms: Iterable[int],
    *,
    width: int = 160,
    height: int = 90,
) -> list[bytes | None]:
    """Extract one grayscale frame per timestamp. Returns None for failed samples."""

    ffmpeg = require_tool(workspace, "ffmpeg")
    frame_size = width * height
    source = str(Path(video).expanduser().resolve())
    frames: list[bytes | None] = []
    for timestamp in timestamps_ms:
        seconds = max(0.0, float(timestamp) / 1000.0)
        command = [
            ffmpeg,
            "-v",
            "error",
            "-ss",
            f"{seconds:.3f}",
            "-i",
            source,
            "-frames:v",
            "1",
            "-vf",
            f"scale={width}:{height}",
            "-pix_fmt",
            "gray",
            "-f",
            "rawvideo",
            "-",
        ]
        try:
            completed = subprocess.run(command, capture_output=True, check=False)
        except OSError:
            frames.append(None)
            continue
        if completed.returncode != 0 or len(completed.stdout) < frame_size:
            frames.append(None)
            continue
        frames.append(completed.stdout[:frame_size])
    return frames


def write_pgm_mask(path: Path, width: int, height: int, box: tuple[int, int, int, int]) -> Path:
    x, y, w, h = box
    pixels = bytearray(b"\x00" * (width * height))
    for row in range(max(0, y), min(height, y + h)):
        start = row * width + max(0, x)
        end = row * width + min(width, x + w)
        for column in range(start, end):
            pixels[column] = 255
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target, "wb") as handle:
        handle.write(f"P5\n{width} {height}\n255\n".encode("ascii"))
        handle.write(pixels)
    return target


def temporary_dir(workspace: Path) -> Path:
    path = workspace / ".vts" / "cache"
    path.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="vts-", dir=path))


def process_environment() -> dict[str, str]:
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


__all__ = [
    "BITMAP_SUB_CODECS",
    "ISO639_2",
    "MediaError",
    "TEXT_SUB_CODECS",
    "VIDEO_EXTS",
    "ToolResult",
    "accepted_languages",
    "audio_streams",
    "duration_ms",
    "extract_subtitle_stream",
    "filter_path",
    "hardsub_command",
    "probe",
    "require_tool",
    "run",
    "sample_gray_frames",
    "sanitized_copy",
    "softsub_command",
    "stream_language_matches",
    "subtitle_streams",
    "temporary_dir",
    "verify_hardsub",
    "verify_softsub",
    "video_size",
    "video_stream",
    "write_pgm_mask",
]
