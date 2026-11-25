"""Minimal subtitle parsing for context extraction.

Supports ASS/SSA, SRT, and WebVTT. Only what candidate extraction needs:
cue text, its physical line, and timing placeholders.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from pathlib import Path

ASS_TAG = re.compile(r"\{[^}]*\}")
HTML_TAG = re.compile(r"<[^>]+>")
ASS_NEWLINE = re.compile(r"\\[Nn]")


@dataclass(frozen=True)
class Cue:
    path: Path
    line: int
    index: int
    start: str
    end: str
    text: str


def clean_ass_text(raw: str) -> str:
    text = ASS_TAG.sub("", raw)
    text = ASS_NEWLINE.sub(" ", text)
    text = text.replace("\\h", " ")
    return re.sub(r"\s+", " ", text).strip()


def clean_plain_text(raw: str) -> str:
    text = HTML_TAG.sub("", raw)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def parse_ass(path: Path) -> list[Cue]:
    cues: list[Cue] = []
    in_events = False
    index = 0
    with open(path, encoding="utf-8-sig", errors="replace") as handle:
        for line_no, line in enumerate(handle, start=1):
            stripped = line.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                in_events = stripped.casefold() == "[events]"
                continue
            if not in_events or not stripped.casefold().startswith("dialogue:"):
                continue
            payload = stripped.split(":", 1)[1]
            fields = payload.split(",", 9)
            if len(fields) < 10:
                continue
            index += 1
            cues.append(
                Cue(
                    path=path,
                    line=line_no,
                    index=index,
                    start=fields[1].strip(),
                    end=fields[2].strip(),
                    text=clean_ass_text(fields[9]),
                )
            )
    return cues


TIMING_RE = re.compile(r"(\d{1,2}:\d{2}:\d{2}[.,]\d{1,3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[.,]\d{1,3})")


def parse_srt_or_vtt(path: Path) -> list[Cue]:
    cues: list[Cue] = []
    lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    index = 0
    position = 0
    while position < len(lines):
        match = TIMING_RE.search(lines[position])
        if not match:
            position += 1
            continue
        start, end = match.group(1), match.group(2)
        position += 1
        text_lines: list[str] = []
        text_line = position + 1
        while position < len(lines) and lines[position].strip():
            text_lines.append(lines[position].strip())
            position += 1
        text = clean_plain_text(" ".join(text_lines))
        if text:
            index += 1
            cues.append(Cue(path=path, line=text_line, index=index, start=start, end=end, text=text))
        position += 1
    return cues


def parse_subtitle(path: str | Path) -> list[Cue]:
    target = Path(path)
    suffix = target.suffix.casefold()
    if suffix in (".ass", ".ssa"):
        return parse_ass(target)
    if suffix in (".srt", ".vtt"):
        return parse_srt_or_vtt(target)
    return []
