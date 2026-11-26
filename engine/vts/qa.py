"""Quality gate: inventory, integrity, language, spelling, gender, waivers, baseline."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import __version__, gender, spell
from .inventory import Finding, Inventory, build_inventory
from .language import Detection, classify_document
from .ledger import CHARACTERS, GLOSSARY, load_ledger
from .registry import load_registry, series_registries
from .series import load_series
from .subtitles import ASS_TAG, HTML_TAG, SubtitleDocument, load_document
from .validate import discover_language_packs

TOKEN_RE = re.compile(r"[^\W\d_]+", re.UNICODE)
WAIVER_RE = re.compile(r"^(?P<file>.+?)\s+(?P<cue>\d+|\*)\s+(?P<reason>.+)$")


@dataclass
class CheckResult:
    id: str
    status: str  # pass | fail | not-supported | indeterminate
    findings: list[Finding] = field(default_factory=list)
    detail: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "status": self.status,
            "findings": [finding.as_dict() for finding in self.findings],
            "detail": self.detail,
        }


@dataclass
class QaResult:
    workspace: Path
    series: str
    exit_code: int
    findings: list[Finding]
    checks: list[CheckResult]
    evidence_path: Path | None = None
    inventory: Inventory | None = None
    payload: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.exit_code == 0

    @property
    def defects(self) -> list[Finding]:
        return [finding for finding in self.findings if finding.severity == "defect" and not finding.exempt]

    @property
    def pending(self) -> list[Finding]:
        return [finding for finding in self.findings if finding.severity == "pending"]

    @property
    def reviews(self) -> list[Finding]:
        return [finding for finding in self.findings if finding.severity == "review"]

    @property
    def exempt(self) -> list[Finding]:
        return [finding for finding in self.findings if finding.exempt]


def _relative(series_dir: Path, path: Path) -> str:
    try:
        return path.relative_to(series_dir).as_posix()
    except ValueError:
        return str(path)


def _visible(text: str, fmt: str) -> str:
    value = ASS_TAG.sub("", text or "") if fmt == "ass" else HTML_TAG.sub("", text or "")
    return re.sub(r"\s+", " ", value).strip()


def _tokens(text: str) -> set[str]:
    return {match.group(0).casefold() for match in TOKEN_RE.finditer(text or "")}


def _overlap(left: str, right: str) -> float:
    left_tokens = _tokens(left)
    right_tokens = _tokens(right)
    if not left_tokens or not right_tokens:
        return 0.0
    return len(left_tokens & right_tokens) / len(left_tokens | right_tokens)


def _status(findings: list[Finding], *, unsupported: bool = False) -> str:
    if unsupported:
        return "not-supported"
    if any(finding.severity == "defect" and not finding.exempt for finding in findings):
        return "fail"
    return "pass"


def _load_pack(packs: dict[str, dict], target: str | None) -> dict:
    return packs.get(target) if isinstance(target, str) else {}


def _check_language(
    workspace: Path,
    series_dir: Path,
    manifest: dict,
    inventory: Inventory,
    packs: dict[str, dict],
) -> CheckResult:
    languages = manifest.get("languages") if isinstance(manifest.get("languages"), dict) else {}
    target = languages.get("target")
    pack = _load_pack(packs, target if isinstance(target, str) else None)
    detection_settings = pack.get("detection") if isinstance(pack.get("detection"), dict) else {}
    findings: list[Finding] = []
    if not isinstance(target, str) or not pack:
        findings.append(Finding("missing_pack", "defect", f"no language pack for target {target!r}"))
        return CheckResult("language", "fail", findings)
    if not detection_settings.get("stopwords"):
        return CheckResult(
            "language",
            "not-supported",
            detail={"reason": f"pack {target!r} declares no stopwords"},
        )

    for key, item in sorted(inventory.items.items()):
        for path in item.targets:
            try:
                document = load_document(path)
            except Exception as exc:  # noqa: BLE001 - reported as defect
                findings.append(
                    Finding(
                        "unreadable_subtitle",
                        "defect",
                        f"cannot read target subtitle: {exc}",
                        _relative(series_dir, path),
                    )
                )
                continue
            detection: Detection = classify_document(document, packs)
            if detection.status == "ok" and detection.code != target:
                findings.append(
                    Finding(
                        "language_mismatch",
                        "defect",
                        f"content is classified as {detection.code!r}, not target {target!r}",
                        _relative(series_dir, path),
                        detail=detection.as_dict(),
                    )
                )
            elif detection.status == "indeterminate":
                findings.append(
                    Finding(
                        "language_indeterminate",
                        "review",
                        f"language could not be classified: {detection.reason}",
                        _relative(series_dir, path),
                        detail=detection.as_dict(),
                    )
                )
    return CheckResult("language", _status(findings), findings)


def _check_integrity(
    series_dir: Path,
    inventory: Inventory,
) -> CheckResult:
    findings: list[Finding] = []
    for key, item in sorted(inventory.items.items()):
        if item.source is None or item.target is None or item.is_excluded:
            continue
        try:
            base = load_document(item.source)
            target = load_document(item.target)
        except Exception as exc:  # noqa: BLE001 - reported as defect
            findings.append(
                Finding(
                    "unreadable_subtitle",
                    "defect",
                    f"cannot read subtitles for {key}: {exc}",
                    _relative(series_dir, item.target),
                )
            )
            continue
        file_label = _relative(series_dir, item.target)
        if len(base.cues) != len(target.cues):
            findings.append(
                Finding(
                    "misaligned_structure",
                    "defect",
                    f"cue count differs: source {len(base.cues)}, target {len(target.cues)}",
                    file_label,
                )
            )
        for source_cue, target_cue in zip(base.cues, target.cues):
            if abs(source_cue.start_ms - target_cue.start_ms) > 40 or abs(
                source_cue.end_ms - target_cue.end_ms
            ) > 40:
                findings.append(
                    Finding(
                        "misaligned_timing",
                        "defect",
                        f"cue {target_cue.index} timing differs from source",
                        file_label,
                        target_cue.index,
                    )
                )
            visible = _visible(target_cue.text, target.format)
            if not visible:
                findings.append(
                    Finding(
                        "empty_cue",
                        "defect",
                        f"cue {target_cue.index} is empty",
                        file_label,
                        target_cue.index,
                    )
                )
                continue
            source_visible = _visible(source_cue.text, base.format)
            if source_visible and visible.casefold() == source_visible.casefold():
                findings.append(
                    Finding(
                        "untranslated_cue",
                        "defect",
                        f"cue {target_cue.index} is identical to the source",
                        file_label,
                        target_cue.index,
                    )
                )
            elif _overlap(source_visible, visible) >= 0.8 and len(_tokens(source_visible)) >= 3:
                findings.append(
                    Finding(
                        "untranslated_overlap",
                        "defect",
                        f"cue {target_cue.index} overlaps at least 80% with the source text",
                        file_label,
                        target_cue.index,
                    )
                )
    return CheckResult("integrity", _status(findings), findings)


def _allowlist(series_dir: Path, packs: dict[str, dict], target: str | None) -> set[str]:
    allowed: set[str] = set()
    for kind, field_name in ((GLOSSARY, "term"), (CHARACTERS, "name")):
        try:
            ledger = load_ledger(series_dir, kind)
        except Exception:  # noqa: BLE001 - absent ledgers are handled by validate
            continue
        for entry in ledger["entries"]:
            if entry.get("status") not in ("confirmed", "open"):
                continue
            for name in (entry.get(field_name), entry.get("translation")):
                if isinstance(name, str):
                    allowed.add(name)
            for alias in entry.get("aliases") or []:
                if isinstance(alias, str):
                    allowed.add(alias)
    pack = _load_pack(packs, target)
    style = pack.get("style") if isinstance(pack.get("style"), dict) else {}
    for item in style.get("honorifics") or []:
        if isinstance(item, str):
            allowed.add(item)
    return allowed


def _check_spelling(
    series_dir: Path,
    manifest: dict,
    inventory: Inventory,
    packs: dict[str, dict],
) -> CheckResult:
    languages = manifest.get("languages") if isinstance(manifest.get("languages"), dict) else {}
    target = languages.get("target")
    pack = _load_pack(packs, target if isinstance(target, str) else None)
    if not pack:
        return CheckResult("spelling", "not-supported", detail={"reason": "no target pack"})
    texts: list[tuple[str, int, str]] = []
    for key, item in sorted(inventory.items.items()):
        if item.is_excluded:
            continue
        for path in item.targets:
            try:
                document = load_document(path)
            except Exception:  # noqa: BLE001 - integrity reports unreadable files
                continue
            label = _relative(series_dir, path)
            for cue in document.cues:
                texts.append((_visible(cue.text, document.format), cue.index, label))
    result = spell.check_spelling(
        (text for text, _cue, _label in texts),
        pack,
        allowlist=_allowlist(series_dir, packs, target if isinstance(target, str) else None),
    )
    findings: list[Finding] = []
    if result.status == "not-supported":
        if result.required:
            findings.append(
                Finding(
                    "spell_unavailable",
                    "defect",
                    f"spelling backend {result.backend!r} is required by the pack but unavailable: {result.detail}",
                )
            )
        return CheckResult(
            "spelling",
            "fail" if findings else "not-supported",
            findings,
            {"backend": result.backend, "dictionary": result.dictionary, "detail": result.detail},
        )

    first_seen: dict[str, tuple[int, str]] = {}
    flagged = {word.casefold() for word in result.candidates}
    for text, cue, label in texts:
        for word in spell.collect_words(text):
            folded = word.casefold()
            if folded in flagged and folded not in first_seen:
                first_seen[folded] = (cue, label)
    for word in result.candidates:
        cue, label = first_seen.get(word.casefold(), (None, ""))
        findings.append(
            Finding(
                "spelling_candidate",
                "review",
                f"spelling candidate {word!r}; the model must review it in context",
                label or None,
                cue,
                detail={"word": word, "backend": result.backend},
            )
        )
    return CheckResult(
        "spelling",
        "pass",
        findings,
        {
            "backend": result.backend,
            "dictionary": result.dictionary,
            "candidates": len(result.candidates),
        },
    )


def _check_gender(
    series_dir: Path,
    manifest: dict,
    inventory: Inventory,
    packs: dict[str, dict],
) -> CheckResult:
    languages = manifest.get("languages") if isinstance(manifest.get("languages"), dict) else {}
    target = languages.get("target")
    pack = _load_pack(packs, target if isinstance(target, str) else None)
    checks = pack.get("checks") if isinstance(pack.get("checks"), dict) else {}
    if not pack.get("grammatical_gender") or not checks.get("gender_concordance"):
        return CheckResult(
            "gender_concordance",
            "not-supported",
            detail={"reason": "pack does not declare grammatical gender concordance"},
        )
    try:
        characters = load_ledger(series_dir, CHARACTERS)["entries"]
    except Exception:  # noqa: BLE001 - absent ledger degrades to unsupported
        return CheckResult(
            "gender_concordance",
            "not-supported",
            detail={"reason": "characters ledger is not available"},
        )
    findings: list[Finding] = []
    for key, item in sorted(inventory.items.items()):
        if item.is_excluded:
            continue
        for path in item.targets:
            try:
                document = load_document(path)
            except Exception:  # noqa: BLE001 - integrity reports unreadable files
                continue
            label = _relative(series_dir, path)
            for finding in gender.check_concordance(document, characters, pack):
                findings.append(
                    Finding(
                        "gender_concordance",
                        "review",
                        finding.message,
                        label,
                        finding.cue,
                        detail=finding.as_dict(),
                    )
                )
    return CheckResult("gender_concordance", "pass", findings)


def _waiver_path(series_dir: Path, manifest: dict) -> Path:
    qa = manifest.get("qa") if isinstance(manifest.get("qa"), dict) else {}
    relative = str(qa.get("waivers") or "Subtitulos/audit-waivers.txt")
    candidate = Path(relative).expanduser()
    return candidate if candidate.is_absolute() else series_dir / candidate


def _resolve_waiver_file(field: str, series_dir: Path, target_files: list[Path]) -> Path | None:
    candidate = Path(field)
    if candidate.is_absolute() and candidate.is_file():
        return candidate
    direct = series_dir / candidate
    if direct.is_file():
        return direct
    by_name = [path for path in target_files if path.name == candidate.name]
    return by_name[0] if by_name else None


def _check_waivers(
    series_dir: Path,
    manifest: dict,
    inventory: Inventory,
    findings: list[Finding],
) -> CheckResult:
    path = _waiver_path(series_dir, manifest)
    if not path.is_file():
        return CheckResult("waivers", "pass", detail={"path": str(path), "count": 0})
    target_files = [
        target for item in inventory.items.values() if not item.is_excluded for target in item.targets
    ]
    documents: dict[Path, SubtitleDocument | None] = {}
    issues: list[Finding] = []
    valid: list[dict[str, Any]] = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8-sig", errors="replace").splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "|" in stripped:
            parts = [part.strip() for part in stripped.split("|")]
            if len(parts) >= 3:
                file_field, cue_field, reason = parts[0], parts[1], "|".join(parts[2:]).strip()
            else:
                issues.append(Finding("invalid_waiver", "defect", f"line {line_no}: malformed waiver", str(path)))
                continue
        else:
            match = WAIVER_RE.match(stripped)
            if not match:
                issues.append(Finding("invalid_waiver", "defect", f"line {line_no}: malformed waiver", str(path)))
                continue
            file_field = match.group("file").strip()
            cue_field = match.group("cue").strip()
            reason = match.group("reason").strip()
        if not reason or reason.casefold() in ("none", "n/a"):
            issues.append(Finding("invalid_waiver", "defect", f"line {line_no}: waiver reason is required", str(path)))
            continue
        resolved = _resolve_waiver_file(file_field, series_dir, target_files)
        if resolved is None:
            issues.append(
                Finding(
                    "invalid_waiver",
                    "defect",
                    f"line {line_no}: waiver points to a nonexistent file {file_field!r}",
                    str(path),
                )
            )
            continue
        if cue_field != "*":
            try:
                cue_number = int(cue_field)
            except ValueError:
                issues.append(Finding("invalid_waiver", "defect", f"line {line_no}: invalid cue {cue_field!r}", str(path)))
                continue
            if resolved not in documents:
                try:
                    documents[resolved] = load_document(resolved)
                except Exception:  # noqa: BLE001 - invalid waiver
                    documents[resolved] = None
            document = documents[resolved]
            if document is None or not (1 <= cue_number <= len(document.cues)):
                issues.append(
                    Finding(
                        "invalid_waiver",
                        "defect",
                        f"line {line_no}: cue {cue_number} does not exist in {resolved.name}",
                        str(path),
                    )
                )
                continue
        valid.append({"file": resolved, "name": resolved.name, "cue": cue_field, "reason": reason})

    for finding in findings:
        if finding.severity != "defect" or finding.file is None:
            continue
        for waiver in valid:
            candidate = Path(finding.file)
            matches_file = (
                finding.file == str(waiver["file"])
                or candidate.name == waiver["name"]
                or finding.file.replace("\\", "/").endswith(waiver["name"])
            )
            matches_cue = waiver["cue"] == "*" or finding.cue == int(waiver["cue"])
            if matches_file and matches_cue:
                finding.exempt = True
                finding.detail.setdefault("waiver", waiver["reason"])
                break
    findings.extend(issues)
    return CheckResult(
        "waivers",
        _status(issues),
        issues,
        {"path": str(path), "count": len(valid)},
    )


def _check_registry(workspace: Path) -> CheckResult:
    findings: list[Finding] = []
    expected: set[tuple[str, str, str | None]] = set()
    for code, _label, registry in series_registries(workspace):
        for entry in registry.deliverables():
            expected.add((code, entry.name, entry.fingerprint))
    root_path = workspace / "generated.md"
    if not root_path.is_file():
        if expected:
            findings.append(
                Finding(
                    "registry_drift",
                    "defect",
                    "root generated.md is missing while series registries have entries",
                    "generated.md",
                )
            )
        return CheckResult("registry", _status(findings), findings, {"expected": len(expected)})
    root = load_registry(root_path)
    actual: set[tuple[str, str, str | None]] = set()
    for entry in root.deliverables():
        name = entry.name
        if not name.startswith("[") or "]" not in name:
            findings.append(
                Finding(
                    "registry_drift",
                    "defect",
                    f"root entry {name!r} is not prefixed with its series code",
                    "generated.md",
                )
            )
            continue
        code, rest = name[1:].split("]", 1)
        actual.add((code, rest.strip(), entry.fingerprint))
    for code, name, fingerprint in sorted(expected - actual):
        findings.append(
            Finding(
                "registry_drift",
                "defect",
                f"root aggregate is missing {code}/{name}",
                "generated.md",
            )
        )
    for code, name, fingerprint in sorted(actual - expected):
        findings.append(
            Finding(
                "registry_drift",
                "defect",
                f"root aggregate has an entry that no series registry supports: {code}/{name}",
                "generated.md",
            )
        )
    return CheckResult(
        "registry",
        _status(findings),
        findings,
        {"expected": len(expected), "actual": len(actual)},
    )


def baseline_path(workspace: Path, series_dir: Path, manifest: dict) -> Path:
    qa = manifest.get("qa") if isinstance(manifest.get("qa"), dict) else {}
    declared = qa.get("baseline")
    if isinstance(declared, str) and declared.strip():
        candidate = Path(declared).expanduser()
        if candidate.is_absolute():
            return candidate
        if candidate.parts and candidate.parts[0] == ".vts":
            return workspace / candidate
        return series_dir / candidate
    return workspace / ".vts" / "evidence" / f"baseline-{series_dir.name}.json"


def _apply_baseline(
    workspace: Path,
    series_dir: Path,
    series: str,
    manifest: dict,
    findings: list[Finding],
    *,
    freeze: bool,
    override: str | Path | None = None,
) -> tuple[CheckResult, list[Finding]]:
    path = Path(override).expanduser().resolve() if override else baseline_path(workspace, series_dir, manifest)
    defects = [finding for finding in findings if finding.severity == "defect" and not finding.exempt]
    current = sorted({finding.identifier for finding in defects})
    if freeze:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema": 1,
            "series": series,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "defects": current,
        }
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
        return CheckResult("baseline", "pass", detail={"path": str(path), "frozen": len(current)}), findings

    if not path.is_file():
        return CheckResult("baseline", "pass", detail={"path": str(path), "status": "not frozen"}), findings
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        findings.append(
            Finding("invalid_baseline", "defect", f"cannot read baseline {path}: {exc}", str(path))
        )
        return CheckResult("baseline", "fail", findings[-1:]), findings
    previous = set(payload.get("defects") or [])
    regressions = [identifier for identifier in current if identifier not in previous]
    added: list[Finding] = []
    for identifier in regressions:
        matching = next((finding for finding in defects if finding.identifier == identifier), None)
        added.append(
            Finding(
                "regression",
                "defect",
                f"new defect not present in baseline: {matching.message if matching else identifier}",
                matching.file if matching else None,
                matching.cue if matching else None,
                detail={"identifier": identifier},
            )
        )
    findings.extend(added)
    return (
        CheckResult(
            "baseline",
            _status(added),
            added,
            {"path": str(path), "regressions": len(regressions), "baseline_defects": len(previous)},
        ),
        findings,
    )


def run_qa(
    workspace: Path,
    code: str,
    *,
    gate: bool = False,
    baseline: str | Path | None = None,
    freeze_baseline: bool = False,
) -> QaResult:
    series_dir, manifest = load_series(workspace, code)
    inventory = build_inventory(workspace, code)
    packs, _ = discover_language_packs(workspace)

    findings: list[Finding] = list(inventory.findings)
    checks: list[CheckResult] = [
        CheckResult(
            "inventory",
            _status(inventory.findings),
            list(inventory.findings),
            {
                "pending": len(inventory.pending),
                "defects": len(inventory.defects),
                "items": len(inventory.items),
            },
        ),
        _check_registry(workspace),
        _check_language(workspace, series_dir, manifest, inventory, packs),
        _check_integrity(series_dir, inventory),
        _check_spelling(series_dir, manifest, inventory, packs),
        _check_gender(series_dir, manifest, inventory, packs),
    ]
    findings.extend(
        finding
        for check in checks[1:]
        for finding in check.findings
    )
    waiver_check = _check_waivers(series_dir, manifest, inventory, findings)
    checks.append(waiver_check)
    findings.extend(waiver_check.findings)

    baseline_check, findings = _apply_baseline(
        workspace,
        series_dir,
        code,
        manifest,
        findings,
        freeze=freeze_baseline,
        override=baseline,
    )
    checks.append(baseline_check)

    # A finding may appear in its check and in the global list; exempt flags are shared objects.
    for check in checks:
        check.findings = [finding for finding in check.findings if finding in findings]

    defects = [finding for finding in findings if finding.severity == "defect" and not finding.exempt]
    exit_code = 1 if defects else 0
    payload = {
        "schema": 1,
        "tool": "vts",
        "version": __version__,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "workspace": str(workspace),
        "series": code,
        "manifest": str(series_dir / "series.yaml"),
        "manifest_sha256": hashlib.sha256((series_dir / "series.yaml").read_bytes()).hexdigest(),
        "gate": gate,
        "ok": exit_code == 0,
        "exit_code": exit_code,
        "summary": {
            "pending": len([finding for finding in findings if finding.severity == "pending"]),
            "defects": len(defects),
            "reviews": len([finding for finding in findings if finding.severity == "review"]),
            "exempt": len([finding for finding in findings if finding.exempt]),
            "checks": len(checks),
        },
        "checks": [check.as_dict() for check in checks],
        "findings": [finding.as_dict() for finding in findings],
    }

    evidence_path: Path | None = None
    if gate:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        evidence_path = workspace / ".vts" / "evidence" / f"qa-{code}-{stamp}.json"
        evidence_path.parent.mkdir(parents=True, exist_ok=True)
        payload["evidence"] = str(evidence_path)
        evidence_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n"
        )

    return QaResult(
        workspace=workspace,
        series=code,
        exit_code=exit_code,
        findings=findings,
        checks=checks,
        evidence_path=evidence_path,
        inventory=inventory,
        payload=payload,
    )


def format_summary(result: QaResult) -> str:
    summary = result.payload["summary"]
    lines = [
        f"qa {result.series}: {'PASS' if result.ok else 'FAIL'} (exit {result.exit_code})",
        f"  pending: {summary['pending']}  defects: {summary['defects']}  reviews: {summary['reviews']}  exempt: {summary['exempt']}",
    ]
    for finding in result.findings:
        if finding.severity == "defect" and not finding.exempt:
            location = finding.file or ""
            if finding.cue is not None:
                location += f":{finding.cue}"
            lines.append(f"  DEFECT {finding.check} {location} {finding.message}")
    for finding in result.findings:
        if finding.severity == "pending":
            lines.append(f"  pending {finding.check}: {finding.message}")
    if result.evidence_path:
        lines.append(f"  evidence: {result.evidence_path}")
    return "\n".join(lines)


__all__ = [
    "CheckResult",
    "QaResult",
    "baseline_path",
    "format_summary",
    "run_qa",
]
