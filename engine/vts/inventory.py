"""Manifest-driven inventory: keys, coverage, typed decisions, and delivery state."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import media
from .keys import resolve_key
from .registry import RegistryEntry, fingerprint as subtitle_fingerprint, registry_for_series
from .series import load_series
from .sourcing import series_paths

SEVERITIES = ("defect", "pending", "review")
SUBTITLE_EXTS = (".ass", ".ssa", ".srt", ".vtt")


@dataclass
class Finding:
    check: str
    severity: str
    message: str
    file: str | None = None
    cue: int | None = None
    exempt: bool = False
    detail: dict[str, Any] = field(default_factory=dict)

    @property
    def identifier(self) -> str:
        return "|".join(
            [
                self.check,
                self.file or "",
                str(self.cue if self.cue is not None else ""),
                self.message,
            ]
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "check": self.check,
            "severity": self.severity,
            "message": self.message,
            "file": self.file,
            "cue": self.cue,
            "exempt": self.exempt,
            "detail": self.detail,
        }


@dataclass
class KeyItem:
    key: str
    sources: list[Path] = field(default_factory=list)
    targets: list[Path] = field(default_factory=list)
    entries: list[RegistryEntry] = field(default_factory=list)
    delivery_files: list[Path] = field(default_factory=list)
    deferred: str | None = None
    duplicate_of: str | None = None
    duplicate_note: str = ""
    non_deliverable: str | None = None
    reasons: list[str] = field(default_factory=list)

    @property
    def is_excluded(self) -> bool:
        return bool(self.deferred or self.duplicate_of or self.non_deliverable)

    @property
    def delivery(self) -> Path | None:
        return self.delivery_files[0] if self.delivery_files else None

    @property
    def target(self) -> Path | None:
        return self.targets[0] if self.targets else None

    @property
    def source(self) -> Path | None:
        return self.sources[0] if self.sources else None


@dataclass
class Inventory:
    workspace: Path
    series: str
    series_dir: Path
    manifest: dict[str, Any]
    items: dict[str, KeyItem] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    typed: dict[str, list[dict[str, str]]] = field(default_factory=dict)

    def item(self, key: str) -> KeyItem:
        return self.items.setdefault(key, KeyItem(key))

    @property
    def defects(self) -> list[Finding]:
        return [finding for finding in self.findings if finding.severity == "defect"]

    @property
    def pending(self) -> list[Finding]:
        return [finding for finding in self.findings if finding.severity == "pending"]

    @property
    def reviews(self) -> list[Finding]:
        return [finding for finding in self.findings if finding.severity == "review"]

    def as_dict(self) -> dict[str, Any]:
        return {
            "series": self.series,
            "items": {
                key: {
                    "sources": [str(path) for path in item.sources],
                    "targets": [str(path) for path in item.targets],
                    "entries": [entry.name for entry in item.entries],
                    "delivery_files": [str(path) for path in item.delivery_files],
                    "deferred": item.deferred,
                    "duplicate_of": item.duplicate_of,
                    "non_deliverable": item.non_deliverable,
                    "reasons": item.reasons,
                }
                for key, item in sorted(self.items.items())
            },
            "findings": [finding.as_dict() for finding in self.findings],
            "typed": self.typed,
        }


def _relative(series_dir: Path, path: Path | None) -> str | None:
    if path is None:
        return None
    try:
        return path.relative_to(series_dir).as_posix()
    except ValueError:
        return str(path)


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _template_key(name: str, template: str) -> str | None:
    if "{key}" not in template:
        return None
    prefix, suffix = template.split("{key}", 1)
    if not name.startswith(prefix) or not name.endswith(suffix):
        return None
    key = name[len(prefix) : len(name) - len(suffix)]
    return key or None


def name_to_key(name: str, manifest: dict) -> str | None:
    delivery = manifest.get("delivery") if isinstance(manifest.get("delivery"), dict) else {}
    for field_name in ("video_name", "subtitle_name"):
        template = delivery.get(field_name)
        if isinstance(template, str):
            key = _template_key(name, template)
            if key:
                return key
    return resolve_key(name, manifest)


def _decision_key(name: str, manifest: dict, items: dict[str, KeyItem]) -> str | None:
    clean = name.strip()
    for candidate in (clean, Path(clean).name, Path(clean).stem):
        if not candidate:
            continue
        key = name_to_key(candidate, manifest)
        if key:
            return key
        if candidate in items:
            return candidate
    return None


def _decision_parts(line: str) -> tuple[str, str]:
    body = line.strip()
    if body.startswith("- "):
        body = body[2:]
    for separator in ("—", " – ", " - "):
        if separator in body:
            name, reason = body.split(separator, 1)
            return name.strip(), reason.strip()
    return body.strip(), ""


def _subtitle_files(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted(
        path
        for path in directory.rglob("*")
        if path.is_file() and path.suffix.casefold() in SUBTITLE_EXTS
    )


def _delivery_files(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted(
        path
        for path in directory.rglob("*")
        if path.is_file() and path.suffix.casefold() in media.VIDEO_EXTS
    )


def _inventory_sources(
    inventory: Inventory,
    directory: Path,
    manifest: dict,
) -> None:
    for path in _subtitle_files(directory):
        key = resolve_key(path.name, manifest)
        if not key:
            inventory.findings.append(
                Finding(
                    "unresolved_key",
                    "defect",
                    "subtitle file has no resolvable episode key",
                    _relative(inventory.series_dir, path),
                )
            )
            continue
        inventory.item(key).sources.append(path)


def _inventory_targets(
    inventory: Inventory,
    directory: Path,
    manifest: dict,
) -> None:
    for path in _subtitle_files(directory):
        key = resolve_key(path.name, manifest)
        if not key:
            inventory.findings.append(
                Finding(
                    "unresolved_key",
                    "defect",
                    "target subtitle has no resolvable episode key",
                    _relative(inventory.series_dir, path),
                )
            )
            continue
        inventory.item(key).targets.append(path)


def _inventory_deliveries(
    inventory: Inventory,
    directory: Path,
    manifest: dict,
) -> None:
    for path in _delivery_files(directory):
        key = resolve_key(path.name, manifest)
        if not key:
            inventory.findings.append(
                Finding(
                    "orphan_output",
                    "pending",
                    "delivery file has no resolvable key; decide its registry status",
                    _relative(inventory.series_dir, path),
                )
            )
            continue
        inventory.item(key).delivery_files.append(path)


def _inventory_registry(inventory: Inventory, manifest: dict) -> None:
    path, registry = registry_for_series(inventory.workspace, inventory.series)
    inventory.typed["registry"] = [{"path": str(path)}]
    for entry in registry.deliverables():
        key = name_to_key(entry.name, manifest)
        if not key:
            inventory.findings.append(
                Finding(
                    "orphan_entry",
                    "defect",
                    f"registry entry {entry.name!r} does not map to an episode key",
                    _relative(inventory.series_dir, path),
                )
            )
            continue
        inventory.item(key).entries.append(entry)


def _inventory_typed_sections(inventory: Inventory, manifest: dict) -> None:
    _path, registry = registry_for_series(inventory.workspace, inventory.series)
    for raw in registry.sections.get("Diferidos", []):
        name, reason = _decision_parts(raw)
        key = _decision_key(name, manifest, inventory.items)
        record = {"name": name, "reason": reason, "key": key or ""}
        inventory.typed.setdefault("Diferidos", []).append(record)
        if key is None:
            inventory.findings.append(
                Finding("unbound_decision", "review", f"deferred decision {name!r} has no matching key")
            )
            continue
        inventory.item(key).deferred = reason or "deferred"

    for raw in registry.sections.get("No entregable", []):
        name, reason = _decision_parts(raw)
        key = _decision_key(name, manifest, inventory.items)
        record = {"name": name, "reason": reason, "key": key or ""}
        inventory.typed.setdefault("No entregable", []).append(record)
        if key is None:
            inventory.findings.append(
                Finding("unbound_decision", "review", f"non-deliverable decision {name!r} has no matching key")
            )
            continue
        inventory.item(key).non_deliverable = reason or "non-deliverable"

    for raw in registry.sections.get("Duplicados", []):
        name, note = _decision_parts(raw)
        left, _, right = name.partition("->")
        if not right:
            inventory.findings.append(
                Finding("invalid_duplicate", "defect", f"duplicate decision has no base key: {raw.strip()!r}")
            )
            continue
        derived_key = _decision_key(left.strip(), manifest, inventory.items)
        base_key = _decision_key(right.strip(), manifest, inventory.items)
        record = {"derived": left.strip(), "base": right.strip(), "note": note, "derived_key": derived_key or "", "base_key": base_key or ""}
        inventory.typed.setdefault("Duplicados", []).append(record)
        if not derived_key or not base_key:
            inventory.findings.append(
                Finding("invalid_duplicate", "defect", f"duplicate decision does not map to keys: {raw.strip()!r}")
            )
            continue
        inventory.item(base_key)
        derived = inventory.item(derived_key)
        derived.duplicate_note = note
        inventory.findings.extend(_verify_duplicate(inventory, derived, inventory.items[base_key]))


def _primary_file(item: KeyItem) -> Path | None:
    return item.source or item.target or item.delivery


def _verify_duplicate(inventory: Inventory, derived: KeyItem, base: KeyItem) -> list[Finding]:
    derived_file = _primary_file(derived)
    base_file = _primary_file(base)
    if derived_file is None or base_file is None:
        return [
            Finding(
                "duplicate_unverifiable",
                "defect",
                f"duplicate {derived.key} -> {base.key} cannot be verified: a file is missing",
            )
        ]
    derived_size, base_size = derived_file.stat().st_size, base_file.stat().st_size
    if derived_size != base_size or _file_hash(derived_file) != _file_hash(base_file):
        return [
            Finding(
                "duplicate_mismatch",
                "defect",
                f"declared duplicate {derived.key} -> {base.key} no longer matches in size or hash",
                _relative(inventory.series_dir, derived_file),
            )
        ]
    derived.duplicate_of = base.key
    return []


def _evaluate_items(inventory: Inventory) -> None:
    series_dir = inventory.series_dir
    for key, item in sorted(inventory.items.items()):
        if len(item.sources) > 1:
            inventory.findings.append(
                Finding(
                    "duplicate_source",
                    "defect",
                    f"key {key} has {len(item.sources)} source subtitles; keep one",
                    _relative(series_dir, item.sources[0]),
                )
            )
        if item.is_excluded:
            item.reasons.append(
                "deferred" if item.deferred else ("duplicate" if item.duplicate_of else "non-deliverable")
            )
            continue

        for entry in item.entries:
            delivery_dir = series_paths(series_dir, inventory.manifest)["deliveries"]
            entry_path = delivery_dir / entry.name
            if not entry_path.is_file():
                inventory.findings.append(
                    Finding(
                        "missing_deliverable",
                        "defect",
                        f"registry declares {entry.name!r} but the file is not available to verify",
                        entry.name,
                    )
                )
                continue
            if entry.fingerprint is None:
                inventory.findings.append(
                    Finding(
                        "missing_fingerprint",
                        "pending",
                        f"{entry.name} has no sub= fingerprint; complete it on the next render",
                        entry.name,
                    )
                )
                continue
            if item.target is None:
                inventory.findings.append(
                    Finding(
                        "delivery_without_subtitle",
                        "review",
                        f"{entry.name} is registered but its target subtitle is missing; cannot audit content",
                        entry.name,
                    )
                )
                continue
            computed = subtitle_fingerprint(item.target)
            if computed != entry.fingerprint:
                inventory.findings.append(
                    Finding(
                        "regenerate",
                        "pending",
                        f"{entry.name} was built from subtitle {entry.fingerprint}, now {computed}; re-render",
                        entry.name,
                        detail={"registered": entry.fingerprint, "current": computed},
                    )
                )

        if not item.entries:
            if item.target is not None:
                inventory.findings.append(
                    Finding(
                        "render",
                        "pending",
                        f"key {key} has a translated subtitle but no registry entry",
                        _relative(series_dir, item.target),
                    )
                )
            elif item.source is not None:
                inventory.findings.append(
                    Finding(
                        "translate",
                        "pending",
                        f"key {key} has a source subtitle but no translation",
                        _relative(series_dir, item.source),
                    )
                )
            elif item.delivery_files:
                inventory.findings.append(
                    Finding(
                        "orphan_output",
                        "pending",
                        f"key {key} has output files but no registry entry; decide whether to register",
                        _relative(series_dir, item.delivery_files[0]),
                    )
                )
        elif item.target is None and item.source is not None:
            inventory.findings.append(
                Finding(
                    "translate",
                    "pending",
                    f"key {key} is registered but has no target subtitle to audit",
                    _relative(series_dir, item.source),
                )
            )


def build_inventory(workspace: Path, code: str) -> Inventory:
    series_dir, manifest = load_series(workspace, code)
    paths = series_paths(series_dir, manifest)
    inventory = Inventory(workspace=workspace, series=code, series_dir=series_dir, manifest=manifest)
    _inventory_sources(inventory, paths["sub_source"], manifest)
    _inventory_targets(inventory, paths["sub_target"], manifest)
    _inventory_deliveries(inventory, paths["deliveries"], manifest)
    _inventory_registry(inventory, manifest)
    _inventory_typed_sections(inventory, manifest)
    _evaluate_items(inventory)
    return inventory


__all__ = [
    "Finding",
    "Inventory",
    "KeyItem",
    "SEVERITIES",
    "build_inventory",
    "name_to_key",
]
