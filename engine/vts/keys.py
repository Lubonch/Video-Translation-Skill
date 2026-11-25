"""Episode key resolution from a series manifest."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any


def normalize(value: str) -> str:
    return value.casefold().replace(".", " ").replace("_", " ")


def _format_groups(template: str, groups: tuple[str, ...]) -> str:
    prepared: list[Any] = []
    for group in groups:
        prepared.append(int(group) if group.isdigit() else group)
    try:
        return template.format(*prepared)
    except (IndexError, KeyError, ValueError):
        return template


def _first_rule_match(rule: dict, stem: str, norm: str) -> str | None:
    if "strategy" in rule:
        return "single" if rule["strategy"] == "single" else None
    if "literal" in rule:
        return str(rule["literal"])
    if "contains" in rule:
        needle = normalize(str(rule["contains"]))
        if needle in norm:
            return str(rule.get("key") or rule["contains"])
        return None
    if "contains_all" in rule:
        needles = [normalize(str(item)) for item in rule["contains_all"]]
        if all(needle in norm for needle in needles):
            return str(rule.get("key") or "_".join(needles))
        return None
    if "regex" in rule:
        match = re.search(str(rule["regex"]), stem)
        if not match:
            return None
        groups = tuple(group if group is not None else "" for group in match.groups())
        if rule.get("key"):
            return _format_groups(str(rule["key"]), groups or (match.group(0),))
        return groups[0] if groups else match.group(0)
    return None


def _apply_pad(key: str, pad: Any) -> str:
    if pad in (2, 3):
        return key.zfill(int(pad)) if key.isdigit() else key
    if pad == "decimal" and "." not in key:
        return key.zfill(2) if key.isdigit() else key
    return key


def resolve_key(filename: str | Path, manifest: dict) -> str | None:
    stem = Path(str(filename)).stem
    norm = normalize(stem)
    keys = manifest.get("keys") if isinstance(manifest.get("keys"), dict) else {}
    rules = keys.get("rules") if isinstance(keys.get("rules"), list) else []

    for rule in rules:
        if not isinstance(rule, dict):
            continue
        result = _first_rule_match(rule, stem, norm)
        if result is None:
            continue
        key = _apply_pad(result, rule.get("pad"))
        mapping = keys.get("map") if isinstance(keys.get("map"), dict) else {}
        if str(key) in mapping:
            key = str(mapping[str(key)])
        if rule.get("upper"):
            key = key.upper()
        if rule.get("lower"):
            key = key.lower()
        return key
    return None
