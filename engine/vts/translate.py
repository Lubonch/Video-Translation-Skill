"""Translation contract helpers. The engine never translates: it prepares and checks."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .ledger import CHARACTERS, GLOSSARY, load_ledger
from .series import load_series
from .sourcing import series_paths, subtitle_files
from .subtitles import ASS_TAG, HTML_TAG, SubtitleDocument, load_document
from .validate import discover_language_packs


class TranslationError(Exception):
    """Raised when the translation contract cannot be prepared or checked."""


def effective_entries(entries: list[dict], field_name: str) -> list[dict]:
    """Latest winning entry per value, ignoring rejected and retired history."""

    latest: dict[str, dict] = {}
    for entry in entries:
        value = entry.get(field_name)
        if not isinstance(value, str) or not value.strip():
            continue
        latest[value.strip().casefold()] = entry
    result: list[dict] = []
    for entry in latest.values():
        if entry.get("status") not in ("rejected", "retired"):
            result.append(entry)
    return sorted(result, key=lambda item: str(item.get(field_name)).casefold())


def _pack_guidance(packs: dict[str, dict], target: str | None) -> list[str]:
    pack = packs.get(target) if target else None
    gender = pack.get("gender") if isinstance(pack, dict) and isinstance(pack.get("gender"), dict) else {}
    guidance = [str(item) for item in gender.get("guidance") or [] if isinstance(item, str)]
    for template in gender.get("neutralization_templates") or []:
        if isinstance(template, dict) and template.get("from") and template.get("to"):
            guidance.append(f"`{template['from']}` -> `{template['to']}`")
    return guidance


def find_base_subtitle(series_directory: Path, manifest: dict, key: str) -> Path:
    paths = series_paths(series_directory, manifest)
    candidates = subtitle_files(paths["sub_source"], manifest, key)
    if not candidates:
        raise TranslationError(
            f"no base subtitle for {key!r} in {paths['sub_source']}; source it before translating"
        )
    preferred = [path for path in candidates if path.suffix.casefold() in (".ass", ".ssa")]
    return (preferred or candidates)[0]


def build_brief(
    workspace: Path,
    code: str,
    key: str,
    *,
    base: str | Path | None = None,
) -> dict[str, Any]:
    series_directory, manifest = load_series(workspace, code)
    base_path = Path(base).expanduser().resolve() if base else find_base_subtitle(series_directory, manifest, key)
    if not base_path.is_file():
        raise TranslationError(f"base subtitle not found: {base_path}")
    document = load_document(base_path)
    glossary = load_ledger(series_directory, GLOSSARY)
    characters = load_ledger(series_directory, CHARACTERS)
    packs, _ = discover_language_packs(workspace)
    languages = manifest.get("languages") if isinstance(manifest.get("languages"), dict) else {}
    target = languages.get("target")
    target_pack = packs.get(target) if isinstance(target, str) else {}

    terms = [
        {
            "term": entry.get("term"),
            "translation": entry.get("translation"),
            "action": entry.get("action"),
            "category": entry.get("category"),
            "aliases": entry.get("aliases") or [],
        }
        for entry in effective_entries(glossary["entries"], "term")
        if entry.get("status") == "confirmed"
    ]
    cast = [
        {
            "name": entry.get("name"),
            "aliases": entry.get("aliases") or [],
            "gender": entry.get("gender"),
            "status": entry.get("status"),
            "register": entry.get("register"),
        }
        for entry in effective_entries(characters["entries"], "name")
    ]
    unknown = [entry for entry in cast if entry.get("status") == "open" or entry.get("gender") == "?"]
    proposed_terms = sorted(
        {
            str(entry.get("term"))
            for entry in effective_entries(glossary["entries"], "term")
            if entry.get("status") == "proposed"
        }
    )

    return {
        "schema": 1,
        "series": code,
        "key": key,
        "base": str(base_path),
        "base_format": document.format,
        "source_languages": languages.get("source") or ["auto"],
        "target_language": target,
        "glossary": terms,
        "characters": cast,
        "unknown_gender": unknown,
        "neutralization_guidance": _pack_guidance(packs, target if isinstance(target, str) else None),
        "translation_rules": [
            "Translate line by line with the model; never use machine translation or bulk replacements.",
            "Use only confirmed glossary and cast entries as authoritative vocabulary.",
            "Preserve cue count, timings, order, styles, and override tags.",
            "Translate only visible text; leave override blocks untouched.",
            "Unknown gender stays neutral; never default to masculine.",
            "Report new terms and gender evidence as proposed entries; do not promote them.",
        ],
        "proposed_terms": proposed_terms,
        "cues": [
            {
                "cue": cue.index,
                "start_ms": cue.start_ms,
                "end_ms": cue.end_ms,
                "style": cue.style,
                "actor": cue.actor,
                "text": cue.text,
            }
            for cue in document.cues
        ],
        "target_pack": {
            "code": target,
            "checks": (target_pack or {}).get("checks") or {},
            "grammatical_gender": (target_pack or {}).get("grammatical_gender"),
        },
        "warnings": [
            "A previous target-language translation is terminology memory, never gender evidence."
        ],
    }


@dataclass
class TranslationCheck:
    ok: bool
    issues: list[str] = field(default_factory=list)
    cue_count: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "cue_count": self.cue_count, "issues": self.issues}


def _tags(text: str, fmt: str) -> list[str]:
    if fmt == "ass":
        return sorted(ASS_TAG.findall(text))
    return sorted(match.group(0).casefold() for match in HTML_TAG.finditer(text))


EMPHASIS_PAIRS = {
    "ass": {"\\i1": "italic", "\\b1": "bold", "\\u1": "underline", "\\s1": "strike"},
    "html": {"<i>": "italic", "<b>": "bold", "<u>": "underline", "<s>": "strike"},
}


def _emphasis(text: str, fmt: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    if fmt == "ass":
        payload = " ".join(ASS_TAG.findall(text)).casefold()
        for token, label in EMPHASIS_PAIRS["ass"].items():
            counts[label] = payload.count(token)
    else:
        payload = " ".join(match.group(0).casefold() for match in HTML_TAG.finditer(text))
        for token, label in EMPHASIS_PAIRS["html"].items():
            counts[label] = payload.count(token)
    return {label: count for label, count in counts.items() if count}


def _tags_preserved(source: str, target: str, base_format: str, target_format: str) -> bool:
    if base_format == target_format:
        return _tags(source, base_format) == _tags(target, target_format)
    return _emphasis(source, base_format) == _emphasis(target, target_format)


def _visible(text: str, fmt: str) -> str:
    if fmt == "ass":
        return ASS_TAG.sub("", text)
    return HTML_TAG.sub("", text)


def check_translation(
    base: SubtitleDocument,
    target: SubtitleDocument,
    *,
    timing_tolerance_ms: int = 40,
) -> TranslationCheck:
    issues: list[str] = []
    if len(base.cues) != len(target.cues):
        issues.append(
            f"cue count changed: base {len(base.cues)}, target {len(target.cues)}; do not add or remove cues"
        )
    for index, (source, translated) in enumerate(zip(base.cues, target.cues), start=1):
        if abs(source.start_ms - translated.start_ms) > timing_tolerance_ms:
            issues.append(
                f"cue {index}: start timing moved {source.start_ms} -> {translated.start_ms} ms"
            )
        if abs(source.end_ms - translated.end_ms) > timing_tolerance_ms:
            issues.append(f"cue {index}: end timing moved {source.end_ms} -> {translated.end_ms} ms")
        if not _visible(translated.text, target.format).strip():
            issues.append(f"cue {index}: translated text is empty")
        if not _tags_preserved(source.text, translated.text, base.format, target.format):
            issues.append(f"cue {index}: formatting tags changed")
        source_visible = _visible(source.text, base.format).strip().casefold()
        target_visible = _visible(translated.text, target.format).strip().casefold()
        if source_visible and source_visible == target_visible:
            issues.append(f"cue {index}: target text is identical to source (untranslated)")
    return TranslationCheck(ok=not issues, issues=issues, cue_count=len(base.cues))


def write_brief(brief: dict[str, Any], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(brief, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
    return target


__all__ = [
    "TranslationCheck",
    "TranslationError",
    "build_brief",
    "check_translation",
    "effective_entries",
    "find_base_subtitle",
    "write_brief",
]
