"""Subtitle sourcing: local, embedded, and external tracks with provenance."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import media
from .keys import resolve_key
from .language import Detection, classify_document, declared_suffix_language
from .retime import RetimeResult, retime_document
from .series import load_series
from .subtitles import SubtitleDocument, load_document
from .validate import discover_language_packs

SOURCE_KINDS = ("local", "embedded", "embedded-reference", "external", "none")


class SourcingError(Exception):
    """Raised when sourcing cannot proceed safely."""


@dataclass
class SourceRecord:
    kind: str
    path: str | None = None
    language: str | None = None
    release: str = ""
    url: str = ""
    sha256: str = ""
    placement: str = ""
    detection: dict[str, Any] = field(default_factory=dict)
    stream: dict[str, Any] | None = None
    discarded: bool = False
    reason: str = ""
    declared_language: str | None = None
    language_mismatch: bool = False
    retime: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "path": self.path,
            "language": self.language,
            "release": self.release,
            "url": self.url,
            "sha256": self.sha256,
            "placement": self.placement,
            "detection": self.detection,
            "stream": self.stream,
            "discarded": self.discarded,
            "reason": self.reason,
            "declared_language": self.declared_language,
            "language_mismatch": self.language_mismatch,
            "retime": self.retime,
        }


@dataclass
class SourceResult:
    series: str
    key: str
    kind: str
    path: Path | None
    language: str | None
    evidence_path: Path
    records: list[SourceRecord] = field(default_factory=list)
    discarded: bool = False
    report: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "series": self.series,
            "key": self.key,
            "kind": self.kind,
            "path": str(self.path) if self.path else None,
            "language": self.language,
            "evidence": str(self.evidence_path),
            "discarded": self.discarded,
            "records": [record.as_dict() for record in self.records],
            "report": self.report,
        }


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def series_paths(series_dir: Path, manifest: dict) -> dict[str, Path]:
    paths = manifest.get("paths") if isinstance(manifest.get("paths"), dict) else {}
    resolved: dict[str, Path] = {}
    for name, value in paths.items():
        if not isinstance(value, str) or not value.strip():
            continue
        candidate = Path(value).expanduser()
        resolved[str(name)] = candidate if candidate.is_absolute() else series_dir / candidate
    defaults = {
        "original": "Original",
        "sub_source": "Subtitulos/Originales",
        "sub_target": "Subtitulos/Generados",
        "deliveries": "Generados",
    }
    for name, value in defaults.items():
        resolved.setdefault(name, series_dir / value)
    return resolved


def find_videos(directory: Path, manifest: dict, key: str) -> list[Path]:
    if not directory.is_dir():
        return []
    found: list[Path] = []
    for path in sorted(directory.rglob("*")):
        if not path.is_file() or path.suffix.casefold() not in media.VIDEO_EXTS:
            continue
        if resolve_key(path.name, manifest) == key:
            found.append(path)
    return found


def find_video(directory: Path, manifest: dict, key: str) -> Path | None:
    found = find_videos(directory, manifest, key)
    return found[0] if found else None


def subtitle_files(directory: Path, manifest: dict, key: str) -> list[Path]:
    if not directory.is_dir():
        return []
    found: list[Path] = []
    for path in sorted(directory.rglob("*")):
        if not path.is_file() or path.suffix.casefold() not in (".ass", ".ssa", ".srt", ".vtt"):
            continue
        if resolve_key(path.name, manifest) == key:
            found.append(path)
    return found


def source_languages(manifest: dict) -> list[str]:
    languages = manifest.get("languages") if isinstance(manifest.get("languages"), dict) else {}
    sources = languages.get("source") if isinstance(languages.get("source"), list) else ["auto"]
    return [str(item) for item in sources if str(item).strip()] or ["auto"]


def _candidate_languages(manifest: dict) -> list[str] | None:
    sources = source_languages(manifest)
    return None if "auto" in sources else sources


def _detection_for_path(
    workspace: Path,
    path: Path,
    manifest: dict,
) -> tuple[Detection, str | None, bool]:
    packs, _ = discover_language_packs(workspace)
    try:
        document = load_document(path)
    except Exception as exc:  # noqa: BLE001 - recorded as a record, not raised
        return Detection(None, "indeterminate", reason=str(exc)), declared_suffix_language(path), False
    detection = classify_document(document, packs, candidates=_candidate_languages(manifest))
    declared = declared_suffix_language(path)
    mismatch = bool(declared and detection.status == "ok" and detection.code != declared)
    return detection, declared, mismatch


def _evidence_path(workspace: Path, series: str, key: str) -> Path:
    return workspace / ".vts" / "evidence" / f"sourcing-{series}-{key}.json"


def _write_evidence(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
    return path


def _extract_embedded(
    workspace: Path,
    video: Path,
    temp_dir: Path,
) -> tuple[list[tuple[dict[str, Any], Path, SubtitleDocument]], list[dict[str, Any]], list[str]]:
    info = media.probe(workspace, video)
    streams = media.subtitle_streams(info)
    extracted: list[tuple[dict[str, Any], Path, SubtitleDocument]] = []
    bitmap_only: list[dict[str, Any]] = []
    warnings: list[str] = []
    for position, stream in enumerate(streams):
        if not stream["text"]:
            if stream["bitmap"]:
                bitmap_only.append(stream)
            continue
        destination = temp_dir / f"embedded-{position}.ass"
        try:
            media.extract_subtitle_stream(workspace, video, int(stream["index"]), destination)
            extracted.append((stream, destination, load_document(destination)))
        except Exception as exc:  # noqa: BLE001 - keep other streams usable
            warnings.append(f"stream {stream['index']} could not be extracted: {exc}")
    return extracted, bitmap_only, warnings


def _choose_embedded(
    extracted: list[tuple[dict[str, Any], Path, SubtitleDocument]],
    packs: dict[str, dict],
    manifest: dict,
) -> tuple[tuple[dict[str, Any], Path, SubtitleDocument] | None, Detection | None]:
    preferred = _candidate_languages(manifest)
    best: tuple[dict[str, Any], Path, SubtitleDocument] | None = None
    best_detection: Detection | None = None
    best_score = -1.0
    for stream, path, document in extracted:
        detection = classify_document(document, packs, candidates=preferred)
        score = 0.0
        if detection.status == "ok":
            score = 3.0 + detection.hits / max(1, detection.tokens)
            if preferred and detection.code in preferred:
                score += 1.0
        if stream["language"]:
            score += 0.25
        if preferred and stream["language"] in preferred:
            score += 1.0
        if score > best_score:
            best = (stream, path, document)
            best_detection = detection
            best_score = score
    return best, best_detection


def _retime_external(
    external: Path,
    reference: Path,
    mode: str,
) -> RetimeResult:
    return retime_document(load_document(external), load_document(reference), mode=mode)


def resolve_source(
    workspace: Path,
    code: str,
    key: str,
    *,
    external: str | Path | None = None,
    reference: str | Path | None = None,
    release: str = "",
    url: str = "",
    language: str | None = None,
    mode: str = "auto",
    import_external: bool = True,
) -> SourceResult:
    if external and not Path(external).expanduser().is_file():
        raise SourcingError(f"external subtitle not found: {external}")
    if reference and not Path(reference).expanduser().is_file():
        raise SourcingError(f"reference subtitle not found: {reference}")

    series_directory, manifest = load_series(workspace, code)
    paths = series_paths(series_directory, manifest)
    evidence_path = _evidence_path(workspace, code, key)
    records: list[SourceRecord] = []
    report: dict[str, Any] = {}

    local_files = subtitle_files(paths["sub_source"], manifest, key)
    if local_files and not external:
        chosen = local_files[0]
        detection, declared, mismatch = _detection_for_path(workspace, chosen, manifest)
        record = SourceRecord(
            kind="local",
            path=str(chosen),
            language=detection.code,
            sha256=sha256_file(chosen),
            detection=detection.as_dict(),
            declared_language=declared,
            language_mismatch=mismatch,
            reason="local subtitle used as-is; timings already belong to our copy",
        )
        records.append(record)
        report = {
            "selected": record.as_dict(),
            "local_candidates": [str(item) for item in local_files],
            "language_mismatch": mismatch,
            "warnings": ["declared suffix contradicts content language"] if mismatch else [],
        }
        payload = _payload(workspace, code, key, "local", records, report)
        _write_evidence(evidence_path, payload)
        return SourceResult(code, key, "local", chosen, detection.code, evidence_path, records, False, report)

    video = find_video(paths["original"], manifest, key)
    embedded: list[tuple[dict[str, Any], Path, SubtitleDocument]] = []
    bitmap_only: list[dict[str, Any]] = []
    warnings: list[str] = []
    packs, _ = discover_language_packs(workspace)
    if video is not None and (external or not local_files):
        temp_dir = media.temporary_dir(workspace)
        embedded, bitmap_only, warnings = _extract_embedded(workspace, video, temp_dir)

    if external:
        external_path = Path(external).expanduser().resolve()
        detection, declared, mismatch = _detection_for_path(workspace, external_path, manifest)
        chosen_reference: Path | None = Path(reference).expanduser().resolve() if reference else None
        reference_stream: dict[str, Any] | None = None
        if chosen_reference is None and embedded:
            best, best_detection = _choose_embedded(embedded, packs, manifest)
            if best is not None:
                reference_stream = best[0]
                chosen_reference = best[1]
                if detection.status != "ok" and best_detection is not None:
                    detection = best_detection

        record = SourceRecord(
            kind="external",
            path=str(external_path),
            language=language or detection.code,
            release=release,
            url=url,
            sha256=sha256_file(external_path),
            detection=detection.as_dict(),
            declared_language=declared,
            language_mismatch=mismatch,
            stream=reference_stream,
        )
        if chosen_reference is None:
            record.discarded = True
            record.reason = (
                "no reference track from our copy; external timings cannot be trusted"
                if bitmap_only
                else "no reference track and no embedded text stream; external subtitle discarded"
            )
            records.append(record)
            report = {"selected": None, "warnings": warnings, "discarded": True}
            payload = _payload(workspace, code, key, "none", records, report)
            _write_evidence(evidence_path, payload)
            return SourceResult(code, key, "none", None, record.language, evidence_path, records, True, report)

        retimed = _retime_external(external_path, chosen_reference, mode)
        record.retime = retimed.report
        retime_path = workspace / ".vts" / "evidence" / f"retime-{code}-{key}.json"
        _write_evidence(retime_path, retimed.report)
        if not retimed.accepted or not import_external:
            record.discarded = True
            record.reason = (
                "retiming did not reduce residual; keep the external file only as glossary material"
                if not retimed.accepted
                else "import disabled"
            )
            records.append(record)
            report = {
                "selected": None,
                "retime_report": str(retime_path),
                "warnings": warnings,
                "discarded": True,
            }
            payload = _payload(workspace, code, key, "none", records, report)
            _write_evidence(evidence_path, payload)
            return SourceResult(code, key, "none", None, record.language, evidence_path, records, True, report)

        suffix = external_path.suffix.casefold()
        if suffix not in (".ass", ".ssa", ".srt", ".vtt"):
            suffix = ".ass"
        language_label = record.language or "und"
        placement = paths["sub_source"] / f"{key}.{language_label}{suffix}"
        retimed.write(placement)
        record.placement = str(placement)
        records.append(record)
        report = {
            "selected": record.as_dict(),
            "retime_report": str(retime_path),
            "warnings": warnings,
            "discarded": False,
        }
        payload = _payload(workspace, code, key, "external", records, report)
        _write_evidence(evidence_path, payload)
        return SourceResult(
            code,
            key,
            "external",
            placement,
            record.language,
            evidence_path,
            records,
            False,
            report,
        )

    if embedded:
        best, best_detection = _choose_embedded(embedded, packs, manifest)
        if best is not None:
            stream, path, _document = best
            detection = best_detection or Detection(None, "indeterminate")
            language_code = detection.code or stream["language"] or None
            record = SourceRecord(
                kind="embedded",
                path=str(path),
                language=language_code,
                sha256=sha256_file(path),
                detection=detection.as_dict(),
                stream=stream,
                reason="embedded text track extracted from our copy; timings already valid",
            )
            records.append(record)
            report = {"selected": record.as_dict(), "warnings": warnings}
            payload = _payload(workspace, code, key, "embedded", records, report)
            _write_evidence(evidence_path, payload)
            return SourceResult(
                code,
                key,
                "embedded",
                path,
                language_code,
                evidence_path,
                records,
                False,
                report,
            )

    if bitmap_only:
        record = SourceRecord(
            kind="embedded-reference",
            stream=bitmap_only[0],
            reason="only bitmap subtitle tracks exist; their timings can be a reference but not text",
        )
        records.append(record)
        report = {"selected": None, "warnings": warnings, "bitmap_reference": True}
        payload = _payload(workspace, code, key, "embedded-reference", records, report)
        _write_evidence(evidence_path, payload)
        return SourceResult(
            code,
            key,
            "embedded-reference",
            None,
            None,
            evidence_path,
            records,
            False,
            report,
        )

    record = SourceRecord(
        kind="none",
        reason="no local, embedded, or external subtitle was provided",
    )
    records.append(record)
    report = {
        "selected": None,
        "warnings": warnings
        + ["no subtitle found: resolve the batch from audio or another source and record the decision"],
    }
    payload = _payload(workspace, code, key, "none", records, report)
    _write_evidence(evidence_path, payload)
    return SourceResult(code, key, "none", None, None, evidence_path, records, False, report)


def _payload(
    workspace: Path,
    series: str,
    key: str,
    kind: str,
    records: list[SourceRecord],
    report: dict[str, Any],
) -> dict[str, Any]:
    return {
        "schema": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "workspace": str(workspace),
        "series": series,
        "key": key,
        "kind": kind,
        "records": [record.as_dict() for record in records],
        "report": report,
    }


__all__ = [
    "SOURCE_KINDS",
    "SourceRecord",
    "SourceResult",
    "SourcingError",
    "find_video",
    "find_videos",
    "resolve_source",
    "series_paths",
    "sha256_file",
    "source_languages",
    "subtitle_files",
]
