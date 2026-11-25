"""Read, write, and query the append-only context ledgers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from .util import LoadError, load_yaml

LEDGER_HEADER = (
    "# Managed by vts. Append-only ledger: keep history, use `supersedes` to replace entries.\n"
    "# Confirm only with evidence; the engine never promotes entries on its own.\n\n"
)

GLOSSARY = "glossary"
CHARACTERS = "characters"

STATUS_ORDER = {"confirmed": 0, "open": 1, "proposed": 2, "rejected": 3, "retired": 4}


class LedgerError(Exception):
    """Raised when a ledger cannot be read or mutated."""


def ledger_path(series_dir: Path, kind: str) -> Path:
    return series_dir / f"{kind}.yaml"


def load_ledger(series_dir: Path, kind: str, *, create: bool = False) -> dict[str, Any]:
    path = ledger_path(series_dir, kind)
    if not path.is_file():
        if not create:
            raise LedgerError(f"{kind} ledger not found at {path}")
        return {"schema": 1, "series": series_dir.name, "entries": []}
    try:
        data = load_yaml(path)
    except LoadError as exc:
        raise LedgerError(str(exc)) from exc
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        raise LedgerError(f"{path} is not a valid ledger (expected schema/entries)")
    return data


def save_ledger(series_dir: Path, kind: str, data: dict[str, Any], *, guard=None) -> Path:
    path = ledger_path(series_dir, kind)
    if guard is not None:
        guard(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = LEDGER_HEADER + _yaml_body(data)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _yaml_body(data: dict[str, Any]) -> str:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)


def find_entry(entries: list[dict], field: str, value: str) -> dict | None:
    wanted = value.strip().casefold()
    for entry in entries:
        if isinstance(entry.get(field), str) and entry[field].strip().casefold() == wanted:
            return entry
    return None


def entry_names(entries: list[dict], field: str = "term") -> set[str]:
    return {
        entry[field].strip().casefold()
        for entry in entries
        if isinstance(entry.get(field), str) and entry[field].strip()
    }


def sort_entries(entries: list[dict], status_field: str = "status") -> list[dict]:
    return sorted(
        entries,
        key=lambda entry: (
            STATUS_ORDER.get(str(entry.get(status_field) or ""), 9),
            str(entry.get("term") or entry.get("name") or "").casefold(),
        ),
    )
