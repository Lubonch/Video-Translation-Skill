"""Delivery registry: the only truth about what was generated."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from .series import load_series

SECTION_NAMES = ("Entregables", "Diferidos", "Duplicados", "No entregable")
ENTRY_RE = re.compile(r"^\s*-\s+(?P<name>.+?)\s*$")
FINGERPRINT_RE = re.compile(r"<!--\s*sub=(?P<fingerprint>[0-9a-fA-F]{8})\s*-->")
COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
HEADING_RE = re.compile(r"^\s*##\s+(?P<title>.+?)\s*$")


class RegistryError(Exception):
    """Raised when the registry cannot be read or written safely."""


@dataclass
class RegistryEntry:
    name: str
    fingerprint: str | None = None
    line: str = ""
    section: str = "Entregables"

    @property
    def has_fingerprint(self) -> bool:
        return bool(self.fingerprint)


@dataclass
class Registry:
    path: Path
    title: str = "Delivery registry"
    entries: list[RegistryEntry] = field(default_factory=list)
    sections: dict[str, list[str]] = field(default_factory=dict)
    prelude: list[str] = field(default_factory=list)

    def deliverables(self) -> list[RegistryEntry]:
        return [entry for entry in self.entries if entry.section == "Entregables"]

    def find(self, name: str) -> RegistryEntry | None:
        wanted = name.strip().casefold()
        for entry in self.entries:
            if entry.name.strip().casefold() == wanted:
                return entry
        return None

    def section_names(self, section: str) -> list[str]:
        return [_entry_name(line) for line in self.sections.get(section, []) if _entry_name(line)]


def parse_entry(line: str) -> RegistryEntry | None:
    match = ENTRY_RE.match(line)
    if not match:
        return None
    raw_name = match.group("name")
    fingerprint_match = FINGERPRINT_RE.search(raw_name)
    fingerprint = fingerprint_match.group("fingerprint").lower() if fingerprint_match else None
    name = COMMENT_RE.sub("", raw_name)
    name = re.sub(r"\s*—.*$", "", name).strip()
    if not name:
        return None
    return RegistryEntry(name=name, fingerprint=fingerprint, line=line)


def load_registry(path: str | Path, *, missing_ok: bool = True) -> Registry:
    target = Path(path)
    if not target.is_file():
        if not missing_ok:
            raise RegistryError(f"registry not found: {target}")
        return Registry(path=target, sections={name: [] for name in SECTION_NAMES})
    try:
        text = target.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        raise RegistryError(f"cannot read registry {target}: {exc}") from exc

    registry = Registry(path=target, sections={name: [] for name in SECTION_NAMES})
    section: str | None = None
    for line in text.splitlines():
        heading = HEADING_RE.match(line)
        if heading:
            title = heading.group("title").strip()
            section = title if title in SECTION_NAMES or title == "Notas" else title
            registry.sections.setdefault(section, [])
            if line.startswith("# ") and not registry.title:
                registry.title = title
            continue
        if line.startswith("# ") and section is None:
            registry.title = line[2:].strip()
            continue
        if section is None:
            registry.prelude.append(line)
            continue
        if section == "Notas":
            continue
        entry = parse_entry(line)
        if entry is not None:
            entry.section = section
            registry.entries.append(entry)
            if section != "Entregables":
                registry.sections.setdefault(section, []).append(line)
        elif line.strip() and not line.strip().startswith("<!--"):
            registry.sections.setdefault(section, []).append(line)
    return registry


def _entry_name(line: str) -> str | None:
    entry = parse_entry(line)
    return entry.name if entry else None


def fingerprint(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()[:8]


def render_registry(registry: Registry) -> str:
    lines = [f"# {registry.title}", ""]
    for section in SECTION_NAMES:
        lines.extend([f"## {section}", ""])
        if section == "Entregables":
            for entry in registry.deliverables():
                suffix = f" <!-- sub={entry.fingerprint} -->" if entry.fingerprint else ""
                lines.append(f"- {entry.name}{suffix}")
        else:
            for raw in registry.sections.get(section, []):
                lines.append(raw)
        lines.append("")
    lines.extend(["## Notas", "", "- `sub=` fingerprints the target subtitle with sha256[:8]."])
    lines.append("")
    return "\n".join(lines)


def save_registry(registry: Registry) -> Path:
    registry.path.parent.mkdir(parents=True, exist_ok=True)
    registry.path.write_text(render_registry(registry), encoding="utf-8", newline="\n")
    return registry.path


def add_delivery(
    registry: Registry,
    *,
    name: str,
    subtitle_path: str | Path | None = None,
    fingerprint_value: str | None = None,
    verified_file: str | Path | None = None,
) -> RegistryEntry:
    if not name.strip():
        raise RegistryError("delivery name must not be empty")
    if verified_file is not None and not Path(verified_file).is_file():
        raise RegistryError(f"refusing to register a missing file: {verified_file}")
    value = fingerprint_value
    if value is None:
        if subtitle_path is None:
            raise RegistryError("a subtitle path is required to compute the delivery fingerprint")
        value = fingerprint(subtitle_path)
    if not re.fullmatch(r"[0-9a-fA-F]{8}", value):
        raise RegistryError(f"invalid fingerprint {value!r}; expected 8 hex characters")

    existing = registry.find(name)
    if existing is not None:
        existing.fingerprint = value.lower()
        existing.section = "Entregables"
        return existing
    entry = RegistryEntry(name=name.strip(), fingerprint=value.lower(), section="Entregables")
    registry.entries.append(entry)
    return entry


def remove_delivery(registry: Registry, name: str) -> bool:
    entry = registry.find(name)
    if entry is None:
        return False
    registry.entries.remove(entry)
    return True


def register_delivery(
    registry_path: str | Path,
    *,
    name: str,
    subtitle_path: str | Path,
    verified_file: str | Path,
) -> RegistryEntry:
    registry = load_registry(registry_path)
    entry = add_delivery(
        registry,
        name=name,
        subtitle_path=subtitle_path,
        verified_file=verified_file,
    )
    save_registry(registry)
    return entry


def series_registries(workspace: Path) -> list[tuple[str, str, Registry]]:
    from .util import LoadError, load_yaml

    series_root = workspace / "series"
    if not series_root.is_dir():
        return []
    result: list[tuple[str, str, Registry]] = []
    for directory in sorted(path for path in series_root.iterdir() if path.is_dir()):
        manifest_path = directory / "series.yaml"
        if not manifest_path.is_file():
            continue
        try:
            manifest = load_yaml(manifest_path)
        except LoadError:
            continue
        if not isinstance(manifest, dict):
            continue
        code = str(manifest.get("code") or directory.name)
        registry_name = manifest.get("registry") or "generated.md"
        registry_path = Path(str(registry_name))
        if not registry_path.is_absolute():
            registry_path = directory / registry_path
        result.append((code, str(manifest.get("name") or code), load_registry(registry_path)))
    return result


def root_aggregate_path(workspace: Path) -> Path:
    return workspace / "generated.md"


def build_root_aggregate(workspace: Path) -> str:
    entries: list[RegistryEntry] = []
    counts: list[str] = []
    sections: dict[str, list[str]] = {name: [] for name in SECTION_NAMES if name != "Entregables"}
    for code, label, registry in series_registries(workspace):
        deliverables = registry.deliverables()
        counts.append(f"- {code}: {len(deliverables)} deliverable(s) — {label}")
        for entry in deliverables:
            clone = RegistryEntry(
                name=f"[{code}] {entry.name}",
                fingerprint=entry.fingerprint,
                section="Entregables",
            )
            entries.append(clone)
        for section, raw_lines in registry.sections.items():
            if section == "Entregables":
                continue
            for raw in raw_lines:
                name = _entry_name(raw)
                if name:
                    body = raw.strip()
                    if body.startswith("- "):
                        body = body[2:]
                    sections.setdefault(section, []).append(f"- [{code}] {body}")
    lines = [
        "# Delivery registry",
        "",
        "<!-- Generated by `vts registry aggregate` from the series registries. Do not edit. -->",
        "",
        "## Series",
        "",
        *counts,
        "",
    ]
    for section in SECTION_NAMES:
        lines.extend([f"## {section}", ""])
        if section == "Entregables":
            for entry in entries:
                suffix = f" <!-- sub={entry.fingerprint} -->" if entry.fingerprint else ""
                lines.append(f"- {entry.name}{suffix}")
        else:
            lines.extend(sections.get(section, []))
        lines.append("")
    return "\n".join(lines)


def write_root_aggregate(workspace: Path) -> Path:
    path = root_aggregate_path(workspace)
    path.write_text(build_root_aggregate(workspace), encoding="utf-8", newline="\n")
    return path


def aggregate_counts(workspace: Path) -> tuple[int, int]:
    """Return (root entries, sum of series entries) parsed from the files on disk."""

    root = load_registry(root_aggregate_path(workspace))
    total = 0
    for _code, _label, registry in series_registries(workspace):
        total += len(registry.deliverables())
    return len(root.deliverables()), total


def registry_for_series(workspace: Path, code: str) -> tuple[Path, Registry]:
    directory, manifest = load_series(workspace, code)
    name = manifest.get("registry") or "generated.md"
    path = Path(str(name))
    if not path.is_absolute():
        path = directory / path
    return path, load_registry(path)


__all__ = [
    "Registry",
    "RegistryEntry",
    "RegistryError",
    "SECTION_NAMES",
    "add_delivery",
    "aggregate_counts",
    "build_root_aggregate",
    "fingerprint",
    "load_registry",
    "parse_entry",
    "register_delivery",
    "registry_for_series",
    "remove_delivery",
    "render_registry",
    "root_aggregate_path",
    "save_registry",
    "series_registries",
    "write_root_aggregate",
]
