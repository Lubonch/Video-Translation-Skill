"""Small shared helpers: YAML loading, problem reporting, type checks."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Literal

import yaml

Level = Literal["error", "warning"]

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")


class LoadError(Exception):
    """Raised when a YAML file cannot be read or parsed."""


@dataclass
class Problem:
    level: Level
    path: str
    field: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {
            "level": self.level,
            "path": self.path,
            "field": self.field,
            "message": self.message,
        }

    def format(self) -> str:
        location = f"{self.path}:{self.field}" if self.field else self.path
        return f"{self.level.upper():7} {location}: {self.message}"


@dataclass
class Report:
    problems: list[Problem] = field(default_factory=list)

    def add(self, level: Level, path: str | Path, field: str, message: str) -> None:
        self.problems.append(Problem(level, str(path), field, message))

    def error(self, path: str | Path, field: str, message: str) -> None:
        self.add("error", path, field, message)

    def warning(self, path: str | Path, field: str, message: str) -> None:
        self.add("warning", path, field, message)

    def extend(self, other: "Report") -> None:
        self.problems.extend(other.problems)

    @property
    def errors(self) -> list[Problem]:
        return [p for p in self.problems if p.level == "error"]

    @property
    def warnings(self) -> list[Problem]:
        return [p for p in self.problems if p.level == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "errors": len(self.errors),
            "warnings": len(self.warnings),
            "problems": [p.as_dict() for p in self.problems],
        }

    def to_json(self) -> str:
        return json.dumps(self.as_dict(), indent=2, ensure_ascii=False)


def load_yaml(path: str | Path) -> Any:
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return yaml.safe_load(handle)
    except FileNotFoundError as exc:
        raise LoadError(f"file not found: {path}") from exc
    except yaml.YAMLError as exc:
        raise LoadError(f"invalid YAML in {path}: {exc}") from exc
    except OSError as exc:
        raise LoadError(f"cannot read {path}: {exc}") from exc


def dump_yaml(data: Any, path: str | Path) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    target.write_text(text, encoding="utf-8", newline="\n")


def is_mapping(value: Any) -> bool:
    return isinstance(value, dict)


def is_list_of(value: Any, kind: type) -> bool:
    return isinstance(value, list) and all(isinstance(item, kind) for item in value)


def is_non_empty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _field(prefix: str, name: str) -> str:
    return f"{prefix}{name}" if prefix else name


def check_required(
    report: Report,
    data: dict,
    path: Path,
    fields: Iterable[str],
    *,
    prefix: str = "",
) -> None:
    for name in fields:
        if name not in data:
            report.error(path, _field(prefix, name), "required field is missing")


def check_str(
    report: Report,
    data: dict,
    path: Path,
    name: str,
    *,
    allow_empty: bool = False,
    prefix: str = "",
) -> None:
    if name not in data:
        return
    value = data[name]
    field = _field(prefix, name)
    if not isinstance(value, str):
        report.error(path, field, f"expected a string, got {type(value).__name__}")
    elif not allow_empty and not value.strip():
        report.error(path, field, "must not be empty")


def check_enum(
    report: Report,
    data: dict,
    path: Path,
    name: str,
    allowed: Iterable[str],
    *,
    prefix: str = "",
) -> None:
    if name not in data:
        return
    value = data[name]
    allowed_list = list(allowed)
    if value not in allowed_list:
        report.error(path, _field(prefix, name), f"expected one of {allowed_list}, got {value!r}")


def check_bool(report: Report, data: dict, path: Path, name: str, *, prefix: str = "") -> None:
    if name in data and not isinstance(data[name], bool):
        report.error(path, _field(prefix, name), f"expected a boolean, got {type(data[name]).__name__}")


def check_int(
    report: Report,
    data: dict,
    path: Path,
    name: str,
    *,
    minimum: int | None = None,
    prefix: str = "",
) -> None:
    if name not in data:
        return
    value = data[name]
    field = _field(prefix, name)
    if isinstance(value, bool) or not isinstance(value, int):
        report.error(path, field, f"expected an integer, got {type(value).__name__}")
    elif minimum is not None and value < minimum:
        report.error(path, field, f"must be >= {minimum}")


def check_map(report: Report, data: dict, path: Path, name: str, *, prefix: str = "") -> None:
    if name in data and not isinstance(data[name], dict):
        report.error(path, _field(prefix, name), f"expected a mapping, got {type(data[name]).__name__}")


def check_str_list(
    report: Report,
    data: dict,
    path: Path,
    name: str,
    *,
    allow_empty: bool = True,
    prefix: str = "",
) -> None:
    if name not in data:
        return
    value = data[name]
    field = _field(prefix, name)
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        report.error(path, field, "expected a list of strings")
    elif not allow_empty and not value:
        report.error(path, field, "must not be empty")


def check_slug(report: Report, data: dict, path: Path, name: str, *, prefix: str = "") -> None:
    value = data.get(name)
    if isinstance(value, str) and not SLUG_RE.match(value):
        report.error(path, _field(prefix, name), f"{value!r} must match {SLUG_RE.pattern}")


def find_workspace(start: str | Path | None = None) -> Path | None:
    """Walk up from start (or cwd) until a directory containing .vts/config.yaml."""

    current = Path(start or os.getcwd()).expanduser().resolve()
    if current.is_file():
        current = current.parent
    for candidate in (current, *current.parents):
        if (candidate / ".vts" / "config.yaml").is_file():
            return candidate
    return None
