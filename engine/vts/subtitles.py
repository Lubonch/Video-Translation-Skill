"""Subtitle parsing, round-trip preservation, and format conversion.

The legacy helpers (:class:`Cue`, :func:`parse_subtitle`) feed context extraction.
The document model below preserves the original structure so translation and
retiming can rewrite cues without losing tags, styles, or cue settings.
"""

from __future__ import annotations

import copy
import html
import re
from dataclasses import dataclass, field
from pathlib import Path

ASS_TAG = re.compile(r"\{[^}]*\}")
HTML_TAG = re.compile(r"<[^>]+>")
ASS_NEWLINE = re.compile(r"\\[Nn]")
ASS_TIME_RE = re.compile(r"^\s*(\d+):(\d{1,2}):(\d{1,2})[.,](\d{1,3})\s*$")
TIMING_RE = re.compile(
    r"(\d{1,2}:\d{2}:\d{2}[.,]\d{1,3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[.,]\d{1,3})(.*)$"
)
ASS_OVERRIDE_RE = re.compile(r"\{([^}]*)\}")

SUBTITLE_FORMATS = ("ass", "srt", "vtt")
DEFAULT_EVENT_FORMAT = [
    "Layer",
    "Start",
    "End",
    "Style",
    "Name",
    "MarginL",
    "MarginR",
    "MarginV",
    "Effect",
    "Text",
]
DEFAULT_STYLE_FORMAT = [
    "Name",
    "Fontname",
    "Fontsize",
    "PrimaryColour",
    "SecondaryColour",
    "OutlineColour",
    "BackColour",
    "Bold",
    "Italic",
    "Underline",
    "StrikeOut",
    "ScaleX",
    "ScaleY",
    "Spacing",
    "Angle",
    "BorderStyle",
    "Outline",
    "Shadow",
    "Alignment",
    "MarginL",
    "MarginR",
    "MarginV",
    "Encoding",
]
DEFAULT_STYLE = (
    "Style: Default,Arial,{fontsize},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,"
    "0,0,0,0,100,100,0,0,1,3,1,2,10,10,30,1"
)


class SubtitleError(Exception):
    """Raised when a subtitle cannot be read or written."""


# ------------------------------------------------------------------ legacy API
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


# ------------------------------------------------------------------- timings
def parse_time(value: str) -> int:
    """Parse an ASS (H:MM:SS.cc) or SRT/VTT (HH:MM:SS,mmm) timestamp to ms."""

    match = ASS_TIME_RE.match(value or "")
    if not match:
        raise SubtitleError(f"invalid timestamp {value!r}")
    hours, minutes, seconds, fraction = match.groups()
    if len(fraction) == 3:
        millis = int(fraction)
    elif len(fraction) == 2:
        millis = int(fraction) * 10
    else:
        millis = int(fraction) * 100
    return ((int(hours) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + millis


def format_ass_time(milliseconds: int) -> str:
    milliseconds = max(0, int(milliseconds))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, millis = divmod(remainder, 1000)
    return f"{hours:d}:{minutes:02d}:{seconds:02d}.{millis // 10:02d}"


def format_srt_time(milliseconds: int, *, separator: str = ",") -> str:
    milliseconds = max(0, int(milliseconds))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}{separator}{millis:03d}"


# ------------------------------------------------------------- document model
@dataclass
class SubtitleCue:
    start_ms: int
    end_ms: int
    text: str
    style: str = "Default"
    actor: str = ""
    layer: str = "0"
    margin_l: str = "0"
    margin_r: str = "0"
    margin_v: str = "0"
    effect: str = ""
    identifier: str = ""
    settings: str = ""
    index: int = 0
    source_line: int = 0
    raw_fields: dict[str, str] = field(default_factory=dict)

    @property
    def duration_ms(self) -> int:
        return max(0, self.end_ms - self.start_ms)

    def copy(self) -> "SubtitleCue":
        return copy.deepcopy(self)


@dataclass
class SubtitleDocument:
    format: str
    cues: list[SubtitleCue] = field(default_factory=list)
    path: Path | None = None
    ass_prefix: list[str] = field(default_factory=list)
    ass_event_format: list[str] = field(default_factory=lambda: list(DEFAULT_EVENT_FORMAT))
    ass_style_format: list[str] = field(default_factory=lambda: list(DEFAULT_STYLE_FORMAT))
    ass_style_raw: list[str] = field(default_factory=list)
    ass_styles: dict[str, dict[str, str]] = field(default_factory=dict)
    vtt_header: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def copy(self) -> "SubtitleDocument":
        return copy.deepcopy(self)

    def with_cues(self, cues: list[SubtitleCue]) -> "SubtitleDocument":
        clone = self.copy()
        clone.cues = cues
        return clone

    def style_font_sizes(self) -> dict[str, float]:
        sizes: dict[str, float] = {}
        for name, style in self.ass_styles.items():
            try:
                sizes[name] = float(style.get("Fontsize", "0") or 0)
            except ValueError:
                continue
        return sizes


def _split_ass_fields(payload: str, format_fields: list[str]) -> dict[str, str]:
    values = payload.split(",", len(format_fields) - 1)
    return {
        name: (values[index] if index < len(values) else "")
        for index, name in enumerate(format_fields)
    }


def _field_index(format_fields: list[str], name: str, default: int) -> int:
    try:
        return format_fields.index(name)
    except ValueError:
        return default


def load_document(path: str | Path) -> SubtitleDocument:
    target = Path(path)
    suffix = target.suffix.casefold()
    if suffix in (".ass", ".ssa"):
        return parse_ass_document(target)
    if suffix in (".srt", ".vtt"):
        return parse_text_document(target)
    raise SubtitleError(f"unsupported subtitle format: {target.suffix or target.name}")


def parse_ass_document(path: Path) -> SubtitleDocument:
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError as exc:
        raise SubtitleError(f"cannot read {path}: {exc}") from exc

    document = SubtitleDocument(format="ass", path=path)
    section = ""
    saw_dialogue = False
    for line_no, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped.casefold()
            if not saw_dialogue:
                document.ass_prefix.append(line)
            continue
        if section == "[v4+ styles]" or section == "[v4 styles]":
            lowered = stripped.casefold()
            if lowered.startswith("format:"):
                document.ass_style_format = [
                    part.strip() for part in stripped.split(":", 1)[1].split(",")
                ]
                document.ass_prefix.append(line)
                continue
            if lowered.startswith("style:"):
                document.ass_style_raw.append(line)
                document.ass_prefix.append(line)
                values = _split_ass_fields(stripped.split(":", 1)[1], document.ass_style_format)
                name = values.get("Name", "").strip()
                if name:
                    document.ass_styles[name] = values
                continue
        elif section == "[events]":
            lowered = stripped.casefold()
            if lowered.startswith("format:"):
                document.ass_event_format = [
                    part.strip() for part in stripped.split(":", 1)[1].split(",")
                ]
                document.ass_prefix.append(line)
                continue
            if lowered.startswith("dialogue:"):
                if not saw_dialogue:
                    saw_dialogue = True
                payload = stripped.split(":", 1)[1].lstrip()
                values = _split_ass_fields(payload, document.ass_event_format)
                text = values.get("Text", "")
                document.cues.append(
                    SubtitleCue(
                        start_ms=parse_time(values.get("Start", "")),
                        end_ms=parse_time(values.get("End", "")),
                        text=text,
                        style=values.get("Style", "Default") or "Default",
                        actor=values.get("Name", "") or "",
                        layer=values.get("Layer", "0") or "0",
                        margin_l=values.get("MarginL", "0") or "0",
                        margin_r=values.get("MarginR", "0") or "0",
                        margin_v=values.get("MarginV", "0") or "0",
                        effect=values.get("Effect", "") or "",
                        index=len(document.cues) + 1,
                        source_line=line_no,
                        raw_fields=values,
                    )
                )
                continue
        if not saw_dialogue:
            document.ass_prefix.append(line)
    return document


def parse_text_document(path: Path) -> SubtitleDocument:
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError as exc:
        raise SubtitleError(f"cannot read {path}: {exc}") from exc

    is_vtt = path.suffix.casefold() == ".vtt"
    document = SubtitleDocument(format="vtt" if is_vtt else "srt", path=path)
    position = 0
    if is_vtt:
        while position < len(lines):
            stripped = lines[position].strip()
            document.vtt_header.append(lines[position])
            position += 1
            if not stripped:
                break

    blocks: list[list[str]] = []
    current: list[str] = []
    for line in lines[position:]:
        if line.strip():
            current.append(line)
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)

    for block in blocks:
        first = block[0].strip()
        if is_vtt and (
            first.upper().startswith("NOTE")
            or first.upper().startswith("STYLE")
            or first.upper().startswith("REGION")
        ):
            continue
        timing_index = next(
            (index for index, line in enumerate(block) if "-->" in line),
            None,
        )
        if timing_index is None:
            document.warnings.append(f"skipped malformed block: {first[:60]!r}")
            continue
        match = TIMING_RE.search(block[timing_index].strip())
        if not match:
            document.warnings.append(f"skipped malformed timing: {block[timing_index][:60]!r}")
            continue
        identifier = " ".join(line.strip() for line in block[:timing_index])
        text = "\n".join(line.rstrip() for line in block[timing_index + 1 :])
        index_value = 0
        if not is_vtt and identifier.isdigit():
            index_value = int(identifier)
        document.cues.append(
            SubtitleCue(
                start_ms=parse_time(match.group(1)),
                end_ms=parse_time(match.group(2)),
                text=text,
                identifier=identifier if is_vtt else "",
                settings=(match.group(3) or "").strip(),
                index=index_value or len(document.cues) + 1,
                source_line=timing_index + 1,
            )
        )
    return document


# -------------------------------------------------------------- ASS <-> HTML
ASS_EMPHASIS = {"i": "Italic", "b": "Bold", "u": "Underline", "s": "StrikeOut"}


def ass_to_html(text: str) -> tuple[str, list[str]]:
    """Map ASS override emphasis tags to HTML, dropping unsupported overrides."""

    warnings: list[str] = []
    output: list[str] = []
    active: list[str] = []
    position = 0
    for match in ASS_OVERRIDE_RE.finditer(text):
        output.append(_ass_plain(text[position : match.start()], warnings))
        block = match.group(1)
        for token in block.split("\\"):
            token = token.strip()
            if not token:
                continue
            kind = token[0].lower()
            if kind in ASS_EMPHASIS and len(token) >= 2 and token[1] in "01":
                enabled = token[1] == "1"
                tag = ASS_EMPHASIS[kind]
                if enabled and tag not in active:
                    active.append(tag)
                    output.append(f"<{kind}>")
                elif not enabled and tag in active:
                    active.remove(tag)
                    output.append(f"</{kind}>")
            elif token.lower().startswith(("pos", "fad", "move", "an", "a")):
                warnings.append(f"dropped override tag {{\\{token}}}")
        position = match.end()
    output.append(_ass_plain(text[position:], warnings))
    for tag in reversed(active):
        output.append(f"</{tag.lower()}>")
    return "".join(output), sorted(set(warnings))


def _ass_plain(value: str, warnings: list[str]) -> str:
    value = ASS_NEWLINE.sub("\n", value)
    value = value.replace("\\h", " ")
    if "{" in value or "}" in value:
        value = ASS_TAG.sub("", value)
    return html.escape(value, quote=False)


def html_to_ass(text: str) -> str:
    mapping = {
        "<i>": "{\\i1}",
        "</i>": "{\\i0}",
        "<b>": "{\\b1}",
        "</b>": "{\\b0}",
        "<u>": "{\\u1}",
        "</u>": "{\\u0}",
        "<s>": "{\\s1}",
        "</s>": "{\\s0}",
    }
    result = text
    for token, replacement in mapping.items():
        result = re.sub(re.escape(token), replacement.replace("\\", "\\\\"), result, flags=re.IGNORECASE)
    result = re.sub(r"<br\s*/?>", "\n", result, flags=re.IGNORECASE)
    result = HTML_TAG.sub("", result)
    result = html.unescape(result)
    return result.replace("\r\n", "\n").replace("\n", "\\N")


def _has_ass_tags(text: str) -> bool:
    return bool(ASS_TAG.search(text))


def _has_html_tags(text: str) -> bool:
    return bool(HTML_TAG.search(text))


# ------------------------------------------------------------------ conversion
def default_ass_prefix(fontsize: int = 64, *, play_res_x: int = 1920, play_res_y: int = 1080) -> list[str]:
    return [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {play_res_x}",
        f"PlayResY: {play_res_y}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: " + ", ".join(DEFAULT_STYLE_FORMAT),
        DEFAULT_STYLE.format(fontsize=fontsize),
        "",
        "[Events]",
        "Format: " + ", ".join(DEFAULT_EVENT_FORMAT),
    ]


def convert_document(
    document: SubtitleDocument,
    target_format: str,
    *,
    fontsize: int = 64,
) -> SubtitleDocument:
    target_format = target_format.casefold().lstrip(".")
    if target_format not in SUBTITLE_FORMATS:
        raise SubtitleError(f"unsupported target format {target_format!r}")
    if document.format == target_format:
        return document.copy()

    result = SubtitleDocument(format=target_format, path=None)
    result.warnings = list(document.warnings)
    for cue in document.cues:
        clone = cue.copy()
        if target_format == "ass":
            if document.format in ("srt", "vtt"):
                clone.text = html_to_ass(cue.text)
        else:
            if document.format == "ass":
                clone.text, warnings = ass_to_html(cue.text)
                result.warnings.extend(warnings)
            if target_format == "srt":
                clone.identifier = ""
                clone.settings = ""
        result.cues.append(clone)

    if target_format == "ass":
        result.ass_prefix = default_ass_prefix(fontsize)
        result.ass_event_format = list(DEFAULT_EVENT_FORMAT)
        result.ass_style_format = list(DEFAULT_STYLE_FORMAT)
        result.ass_style_raw = [DEFAULT_STYLE.format(fontsize=fontsize)]
        result.ass_styles = {
            "Default": _split_ass_fields(
                DEFAULT_STYLE.format(fontsize=fontsize).split(":", 1)[1],
                DEFAULT_STYLE_FORMAT,
            )
        }
    elif target_format == "vtt":
        result.vtt_header = ["WEBVTT", ""]
    return result


# ------------------------------------------------------------------- writing
def dump_document(document: SubtitleDocument, path: str | Path, *, format: str | None = None) -> Path:
    target = Path(path)
    target_format = (format or target.suffix.lstrip(".") or document.format).casefold()
    payload = convert_document(document, target_format) if target_format != document.format else document
    if target_format == "ass":
        text = _dump_ass(payload)
    elif target_format == "srt":
        text = _dump_srt(payload)
    else:
        text = _dump_vtt(payload)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")
    return target


def _dump_ass(document: SubtitleDocument) -> str:
    prefix = list(document.ass_prefix)
    if not prefix:
        prefix = default_ass_prefix()
    output = list(prefix)
    for cue in document.cues:
        fields: dict[str, str] = dict(cue.raw_fields)
        fields.update(
            {
                "Layer": cue.layer,
                "Start": format_ass_time(cue.start_ms),
                "End": format_ass_time(cue.end_ms),
                "Style": cue.style or "Default",
                "Name": cue.actor,
                "MarginL": cue.margin_l,
                "MarginR": cue.margin_r,
                "MarginV": cue.margin_v,
                "Effect": cue.effect,
                "Text": cue.text.replace("\r\n", "\n").replace("\n", "\\N"),
            }
        )
        values = [fields.get(name, "") for name in document.ass_event_format]
        output.append("Dialogue: " + ",".join(values))
    return "\n".join(output).rstrip("\n") + "\n"


def _dump_srt(document: SubtitleDocument) -> str:
    blocks: list[str] = []
    counter = 0
    for cue in document.cues:
        counter += 1
        number = cue.index if cue.index > 0 else counter
        text = cue.text.replace("\r\n", "\n")
        blocks.append(
            f"{number}\n"
            f"{format_srt_time(cue.start_ms)} --> {format_srt_time(cue.end_ms)}\n"
            f"{text}"
        )
    return "\n\n".join(blocks).rstrip("\n") + "\n"


def _dump_vtt(document: SubtitleDocument) -> str:
    header = document.vtt_header or ["WEBVTT", ""]
    blocks: list[str] = []
    for cue in document.cues:
        lines: list[str] = []
        if cue.identifier:
            lines.append(cue.identifier)
        settings = f" {cue.settings}" if cue.settings else ""
        lines.append(
            f"{format_srt_time(cue.start_ms, separator='.')} --> "
            f"{format_srt_time(cue.end_ms, separator='.')}{settings}"
        )
        lines.append(cue.text.replace("\r\n", "\n"))
        blocks.append("\n".join(lines))
    header_text = "\n".join(header).rstrip("\n")
    body = "\n\n".join(blocks)
    return header_text + "\n\n" + body.rstrip("\n") + "\n"


# ----------------------------------------------------------- style adaptation
def scale_ass_styles(document: SubtitleDocument, factor: float) -> SubtitleDocument:
    """Return a copy with every ASS style font size multiplied by ``factor``."""

    if factor <= 0 or abs(factor - 1.0) < 0.001:
        return document
    clone = document.copy()
    font_index = _field_index(clone.ass_style_format, "Fontsize", 2)
    outline_index = _field_index(clone.ass_style_format, "Outline", 16)
    shadow_index = _field_index(clone.ass_style_format, "Shadow", 17)
    rewritten: list[str] = []
    for line in clone.ass_style_raw:
        payload = line.split(":", 1)[1] if ":" in line else line
        values = payload.split(",")
        if len(values) > font_index:
            try:
                values[font_index] = _number(float(values[font_index].strip()) * factor)
            except ValueError:
                pass
        for index in (outline_index, shadow_index):
            if len(values) > index:
                try:
                    values[index] = _number(float(values[index].strip()) * factor, digits=1)
                except ValueError:
                    pass
        rewritten.append("Style:" + ",".join(values))
    clone.ass_style_raw = rewritten
    for name, style in clone.ass_styles.items():
        if "Fontsize" in style:
            try:
                style["Fontsize"] = _number(float(style["Fontsize"]) * factor)
            except ValueError:
                continue
    if clone.ass_prefix:
        prefix: list[str] = []
        for line in clone.ass_prefix:
            if line.strip().casefold().startswith("style:"):
                match = next((item for item in rewritten if item.split(":", 1)[1].split(",")[0] == line.split(":", 1)[1].split(",")[0]), None)
                prefix.append(match or line)
            else:
                prefix.append(line)
        clone.ass_prefix = prefix
    return clone


def _number(value: float, *, digits: int = 0) -> str:
    if digits:
        return f"{value:.{digits}f}".rstrip("0").rstrip(".")
    return str(int(round(value)))


def plan_style_scale(height: int | None, styles: dict[str, float]) -> float:
    """Suggest a font scale so 1080p styles are not applied blindly to small sources."""

    if not height or height <= 0 or not styles:
        return 1.0
    largest = max(styles.values())
    expected = height * 0.06
    if height >= 1000:
        return 1.0
    if largest > expected * 1.15:
        return max(0.4, expected / largest)
    return 1.0


__all__ = [
    "Cue",
    "DEFAULT_EVENT_FORMAT",
    "DEFAULT_STYLE_FORMAT",
    "SUBTITLE_FORMATS",
    "SubtitleCue",
    "SubtitleDocument",
    "SubtitleError",
    "ass_to_html",
    "clean_ass_text",
    "clean_plain_text",
    "convert_document",
    "default_ass_prefix",
    "dump_document",
    "format_ass_time",
    "format_srt_time",
    "html_to_ass",
    "load_document",
    "parse_ass",
    "parse_ass_document",
    "parse_srt_or_vtt",
    "parse_subtitle",
    "parse_text_document",
    "parse_time",
    "plan_style_scale",
    "scale_ass_styles",
]
