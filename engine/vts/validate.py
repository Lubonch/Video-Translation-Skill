"""Schema and cross-reference validation for workspace, series, and packs."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from .util import (
    LoadError,
    Report,
    SLUG_RE,
    check_bool,
    check_enum,
    check_int,
    check_map,
    check_required,
    check_slug,
    check_str,
    check_str_list,
    is_list_of,
    is_non_empty_str,
    load_yaml,
)

SCHEMA_VERSION = 1

DELIVERY_FORMATS = (
    "mkv-softsub",
    "mp4-hardsub",
    "mkv-softsub-clean",
    "mp4-hardsub-opaque",
)

MANIFEST_STATUS = ("active", "completed")

GLOSSARY_ACTIONS = ("keep", "translate", "transliterate")
GLOSSARY_CATEGORIES = ("name", "term", "move", "sign", "song", "other")
GLOSSARY_STATUS = ("proposed", "confirmed", "rejected", "retired")

CHARACTER_GENDERS = ("m", "f", "mf", "?", "n")
CHARACTER_STATUS = ("proposed", "confirmed", "rejected", "retired", "open")

SPELL_BACKENDS = ("hunspell", "aspell", "none")

SCRIPTS = ("latin", "cyrillic", "han", "kana", "hangul", "arabic", "other")
ROLES = ("source", "target")

# Values that do not count as real evidence.
NO_EVIDENCE = {"", "none", "n/a", "unknown", "?"}

KEY_RULE_FIELDS = ("contains", "contains_all", "regex", "literal", "strategy")


def _require_mapping(report: Report, data: Any, path: Path, name: str = "root") -> bool:
    if not isinstance(data, dict):
        report.error(path, name, f"expected a mapping, got {type(data).__name__}")
        return False
    return True


def _check_schema(report: Report, data: dict, path: Path) -> None:
    if "schema" not in data:
        report.error(path, "schema", "required field is missing")
    elif data["schema"] != SCHEMA_VERSION:
        report.error(path, "schema", f"unsupported schema {data['schema']!r}; expected {SCHEMA_VERSION}")


# ------------------------------------------------------------------ config
def validate_config(data: Any, path: Path) -> Report:
    report = Report()
    if not _require_mapping(report, data, path):
        return report
    _check_schema(report, data, path)

    workspace = data.get("workspace")
    if workspace is not None:
        if not isinstance(workspace, dict):
            report.error(path, "workspace", "expected a mapping")
        else:
            check_str(report, workspace, path, "name", prefix="workspace.")

    defaults = data.get("defaults")
    if defaults is not None:
        if not isinstance(defaults, dict):
            report.error(path, "defaults", "expected a mapping")
        else:
            check_slug(report, defaults, path, "target_language", prefix="defaults.")
            check_str_list(report, defaults, path, "source_languages", allow_empty=False, prefix="defaults.")
            for index, code in enumerate(defaults.get("source_languages") or []):
                if isinstance(code, str) and code != "auto" and not SLUG_RE.match(code):
                    report.error(path, f"defaults.source_languages[{index}]", f"invalid language code {code!r}")

    tools = data.get("tools")
    if tools is not None:
        if not isinstance(tools, dict):
            report.error(path, "tools", "expected a mapping")
        else:
            for name in ("ffmpeg", "ffprobe"):
                if name in tools and not isinstance(tools[name], str):
                    report.error(path, f"tools.{name}", "expected a string path or 'auto'")

    runtime = data.get("runtime")
    if runtime is not None:
        if not isinstance(runtime, dict):
            report.error(path, "runtime", "expected a mapping")
        else:
            check_str(report, runtime, path, "skills_dir", prefix="runtime.")

    return report


# ----------------------------------------------------------- language pack
def validate_language_pack(data: Any, path: Path, *, expected_code: str | None = None) -> Report:
    report = Report()
    if not _require_mapping(report, data, path):
        return report
    _check_schema(report, data, path)

    check_required(report, data, path, ("code", "name", "script", "roles"))
    check_slug(report, data, path, "code")
    check_str(report, data, path, "name")
    check_enum(report, data, path, "script", SCRIPTS)
    check_str_list(report, data, path, "roles", allow_empty=False)

    roles = data.get("roles") or []
    for role in roles:
        if isinstance(role, str) and role not in ROLES:
            report.error(path, "roles", f"unknown role {role!r}; expected one of {list(ROLES)}")

    if expected_code and isinstance(data.get("code"), str) and data["code"] != expected_code:
        report.error(path, "code", f"pack code {data['code']!r} does not match file name {expected_code!r}")

    check_bool(report, data, path, "grammatical_gender")

    checks = data.get("checks")
    if not isinstance(checks, dict):
        report.error(path, "checks", "required mapping is missing or invalid")
    else:
        check_enum(report, checks, path, "spelling", SPELL_BACKENDS, prefix="checks.")
        for flag in ("punctuation", "gender_concordance", "residual_source"):
            check_bool(report, checks, path, flag, prefix="checks.")

    detection = data.get("detection")
    if not isinstance(detection, dict):
        report.error(path, "detection", "required mapping is missing or invalid")
    else:
        check_str_list(report, detection, path, "stopwords", prefix="detection.")
        check_int(report, detection, path, "min_tokens", minimum=1, prefix="detection.")
        check_int(report, detection, path, "min_hits", minimum=1, prefix="detection.")

    spellcheck = data.get("spellcheck")
    if not isinstance(spellcheck, dict):
        report.error(path, "spellcheck", "required mapping is missing or invalid")
    else:
        check_enum(report, spellcheck, path, "backend", SPELL_BACKENDS, prefix="spellcheck.")
        check_str(report, spellcheck, path, "dictionary", allow_empty=True, prefix="spellcheck.")
        check_bool(report, spellcheck, path, "require_available", prefix="spellcheck.")
        declared = checks.get("spelling") if isinstance(checks, dict) else None
        backend = spellcheck.get("backend")
        if declared != "none" and backend == "none":
            report.error(
                path,
                "checks.spelling",
                "declares a spelling check but spellcheck.backend is 'none'",
            )

    punctuation = data.get("punctuation")
    if punctuation is not None and not isinstance(punctuation, dict):
        report.error(path, "punctuation", "expected a mapping")

    gender = data.get("gender")
    if gender is not None and not isinstance(gender, dict):
        report.error(path, "gender", "expected a mapping")

    style = data.get("style")
    if style is not None and not isinstance(style, dict):
        report.error(path, "style", "expected a mapping")

    return report


def repo_languages_dir() -> Path | None:
    """Language packs shipped with the source checkout (repo/languages)."""

    candidate = Path(__file__).resolve().parents[2] / "languages"
    return candidate if candidate.is_dir() else None


def language_search_paths(workspace: Path) -> list[Path]:
    paths: list[Path] = []
    env = os.environ.get("VTS_LANGUAGES", "")
    for entry in env.split(os.pathsep):
        if entry.strip():
            paths.append(Path(entry.strip()).expanduser())
    paths.append(workspace / ".vts" / "languages")
    repo_dir = repo_languages_dir()
    if repo_dir:
        paths.append(repo_dir)
    return paths


def discover_language_packs(workspace: Path) -> tuple[dict[str, dict[str, Any]], Report]:
    """Load and validate every pack. Returns code -> parsed payload."""

    packs: dict[str, dict[str, Any]] = {}
    report = Report()
    seen: dict[str, Path] = {}

    for directory in language_search_paths(workspace):
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.yaml")):
            if path.name.startswith("_"):
                continue
            try:
                data = load_yaml(path)
            except LoadError as exc:
                report.error(path, "", str(exc))
                continue
            pack_report = validate_language_pack(data, path, expected_code=path.stem)
            report.extend(pack_report)
            if not isinstance(data, dict):
                continue
            code = data.get("code")
            if not isinstance(code, str) or not SLUG_RE.match(code):
                continue
            if code in packs:
                report.warning(path, "code", f"duplicate pack for {code!r}; first loaded from {seen[code]}")
                continue
            packs[code] = data
            seen[code] = path

    if not packs:
        report.warning(workspace, ".vts/languages", "no language packs found")
    return packs, report


# ---------------------------------------------------------------- manifest
def validate_manifest(
    data: Any,
    path: Path,
    *,
    expected_code: str | None = None,
    packs: dict[str, dict[str, Any]] | None = None,
) -> Report:
    report = Report()
    if not _require_mapping(report, data, path):
        return report
    _check_schema(report, data, path)

    check_required(report, data, path, ("code", "name", "languages", "paths", "delivery", "keys", "registry", "status"))
    check_slug(report, data, path, "code")
    check_str(report, data, path, "name")
    check_enum(report, data, path, "status", MANIFEST_STATUS)

    if expected_code and isinstance(data.get("code"), str) and data["code"] != expected_code:
        report.error(path, "code", f"manifest code {data['code']!r} does not match directory {expected_code!r}")

    languages = data.get("languages")
    if not isinstance(languages, dict):
        report.error(path, "languages", "required mapping is missing or invalid")
    else:
        check_str_list(report, languages, path, "source", allow_empty=False, prefix="languages.")
        check_slug(report, languages, path, "target", prefix="languages.")
        target = languages.get("target")
        sources = languages.get("source") if isinstance(languages.get("source"), list) else []
        if packs is not None:
            if isinstance(target, str) and target not in packs:
                report.error(path, "languages.target", f"no language pack for target {target!r}")
            for index, code in enumerate(sources):
                if isinstance(code, str) and code != "auto" and code not in packs:
                    report.warning(path, f"languages.source[{index}]", f"no language pack for source {code!r}")

    paths = data.get("paths")
    if not isinstance(paths, dict):
        report.error(path, "paths", "required mapping is missing or invalid")
    else:
        check_required(
            report,
            paths,
            path,
            ("original", "sub_source", "sub_target", "deliveries"),
            prefix="paths.",
        )
        for name in ("original", "sub_source", "sub_target", "deliveries", "context"):
            check_str(report, paths, path, name, prefix="paths.")

    delivery = data.get("delivery")
    if not isinstance(delivery, dict):
        report.error(path, "delivery", "required mapping is missing or invalid")
    else:
        check_required(
            report,
            delivery,
            path,
            ("format", "subtitle_name", "video_name"),
            prefix="delivery.",
        )
        check_enum(report, delivery, path, "format", DELIVERY_FORMATS, prefix="delivery.")
        check_str(report, delivery, path, "subtitle_name", prefix="delivery.")
        check_str(report, delivery, path, "video_name", prefix="delivery.")
        for template_field in ("subtitle_name", "video_name"):
            template = delivery.get(template_field)
            if isinstance(template, str) and "{key}" not in template:
                report.warning(path, f"delivery.{template_field}", "template has no {key} placeholder")

    keys = data.get("keys")
    if not isinstance(keys, dict):
        report.error(path, "keys", "required mapping is missing or invalid")
    else:
        rules = keys.get("rules")
        if not isinstance(rules, list) or not rules:
            report.error(path, "keys.rules", "expected a non-empty list of rules")
        else:
            for index, rule in enumerate(rules):
                _validate_key_rule(report, rule, path, f"keys.rules[{index}]")
        check_map(report, keys, path, "map", prefix="keys.")

    check_str(report, data, path, "registry")

    qa = data.get("qa")
    if qa is not None:
        if not isinstance(qa, dict):
            report.error(path, "qa", "expected a mapping")
        else:
            for name in ("guide", "waivers", "baseline"):
                check_str(report, qa, path, name, prefix="qa.")

    return report


def _validate_key_rule(report: Report, rule: Any, path: Path, field: str) -> None:
    if not isinstance(rule, dict):
        report.error(path, field, "expected a mapping")
        return
    present = [name for name in KEY_RULE_FIELDS if name in rule]
    if len(present) != 1:
        report.error(path, field, f"expected exactly one of {list(KEY_RULE_FIELDS)}, got {present or 'none'}")
        return
    name = present[0]
    value = rule[name]
    if name in ("contains", "literal"):
        if not is_non_empty_str(value):
            report.error(path, f"{field}.{name}", "expected a non-empty string")
    elif name == "contains_all":
        if not is_list_of(value, str) or not value:
            report.error(path, f"{field}.{name}", "expected a non-empty list of strings")
    elif name == "regex":
        if not is_non_empty_str(value):
            report.error(path, f"{field}.{name}", "expected a non-empty string")
        else:
            try:
                re.compile(value)
            except re.error as exc:
                report.error(path, f"{field}.{name}", f"invalid regex: {exc}")
    elif name == "strategy" and value != "single":
        report.error(path, f"{field}.strategy", "only 'single' is supported")

    if "pad" in rule and rule["pad"] not in (2, 3, "decimal"):
        report.error(path, f"{field}.pad", "expected 2, 3, or 'decimal'")
    if "key" in rule and not isinstance(rule["key"], str):
        report.error(path, f"{field}.key", "expected a string template")
    for flag in ("upper", "lower"):
        if flag in rule and not isinstance(rule[flag], bool):
            report.error(path, f"{field}.{flag}", "expected a boolean")


# ----------------------------------------------------------------- ledgers
def validate_glossary(data: Any, path: Path, *, expected_series: str | None = None) -> Report:
    report = Report()
    if not _require_mapping(report, data, path):
        return report
    _check_schema(report, data, path)
    check_str(report, data, path, "series")
    if expected_series and isinstance(data.get("series"), str) and data["series"] != expected_series:
        report.error(path, "series", f"does not match series directory {expected_series!r}")

    entries = data.get("entries")
    if not isinstance(entries, list):
        report.error(path, "entries", "expected a list")
        return report

    seen: dict[str, int] = {}
    for index, entry in enumerate(entries):
        field = f"entries[{index}]"
        if not isinstance(entry, dict):
            report.error(path, field, "expected a mapping")
            continue
        prefix = f"{field}."
        check_required(report, entry, path, ("term", "translation", "action", "category", "status"), prefix=prefix)
        check_str(report, entry, path, "term", prefix=prefix)
        check_str(report, entry, path, "translation", allow_empty=True, prefix=prefix)
        if entry.get("status") == "confirmed" and not is_non_empty_str(entry.get("translation")):
            report.error(path, f"{prefix}translation", "confirmed entries require a translation")
        check_enum(report, entry, path, "action", GLOSSARY_ACTIONS, prefix=prefix)
        check_enum(report, entry, path, "category", GLOSSARY_CATEGORIES, prefix=prefix)
        check_enum(report, entry, path, "status", GLOSSARY_STATUS, prefix=prefix)
        check_str_list(report, entry, path, "aliases", prefix=prefix)

        term = entry.get("term")
        if is_non_empty_str(term):
            key = term.strip().casefold()
            if key in seen and "supersedes" not in entry:
                report.error(path, f"{field}.term", f"duplicate term {term!r}; use supersedes to replace an entry")
            else:
                seen[key] = index

        if entry.get("status") == "confirmed" and not _has_evidence(entry.get("evidence")):
            report.error(path, f"{field}.evidence", "confirmed entries require evidence")

        episodes = entry.get("episodes")
        if episodes is not None and not isinstance(episodes, list):
            report.error(path, f"{field}.episodes", "expected a list")

    return report


def validate_characters(data: Any, path: Path, *, expected_series: str | None = None) -> Report:
    report = Report()
    if not _require_mapping(report, data, path):
        return report
    _check_schema(report, data, path)
    check_str(report, data, path, "series")
    if expected_series and isinstance(data.get("series"), str) and data["series"] != expected_series:
        report.error(path, "series", f"does not match series directory {expected_series!r}")

    entries = data.get("entries")
    if not isinstance(entries, list):
        report.error(path, "entries", "expected a list")
        return report

    seen: dict[str, int] = {}
    for index, entry in enumerate(entries):
        field = f"entries[{index}]"
        if not isinstance(entry, dict):
            report.error(path, field, "expected a mapping")
            continue
        prefix = f"{field}."
        check_required(report, entry, path, ("name", "gender", "status"), prefix=prefix)
        check_str(report, entry, path, "name", prefix=prefix)
        check_enum(report, entry, path, "gender", CHARACTER_GENDERS, prefix=prefix)
        check_enum(report, entry, path, "status", CHARACTER_STATUS, prefix=prefix)
        check_str_list(report, entry, path, "aliases", prefix=prefix)

        name = entry.get("name")
        if is_non_empty_str(name):
            key = name.strip().casefold()
            if key in seen and "supersedes" not in entry:
                report.error(path, f"{field}.name", f"duplicate character {name!r}; use supersedes to replace an entry")
            else:
                seen[key] = index

        status = entry.get("status")
        gender = entry.get("gender")
        if status == "confirmed" and gender == "?":
            report.error(path, f"{field}.status", "unknown gender must use status 'open', not 'confirmed'")
        if status == "confirmed" and not _has_evidence(entry.get("gender_evidence")):
            report.error(path, f"{field}.gender_evidence", "confirmed characters require gender evidence")
        if status == "confirmed" and gender in ("m", "f", "mf") and not _has_evidence(entry.get("gender_evidence")):
            report.error(path, f"{field}.gender_evidence", "known gender requires evidence, not 'none'")
        if status == "open" and gender != "?":
            report.error(path, f"{field}.gender", "open characters must use gender '?'")

    return report


def _has_evidence(value: Any) -> bool:
    return isinstance(value, str) and value.strip().casefold() not in NO_EVIDENCE


# ---------------------------------------------------------------- workspace
def validate_workspace(workspace: Path) -> Report:
    workspace = workspace.resolve()
    report = Report()
    config_path = workspace / ".vts" / "config.yaml"

    if not config_path.is_file():
        report.error(config_path, "", "workspace config not found; run 'vts init'")
        return report

    try:
        config = load_yaml(config_path)
    except LoadError as exc:
        report.error(config_path, "", str(exc))
        config = None
    if config is not None:
        report.extend(validate_config(config, config_path))

    packs, pack_report = discover_language_packs(workspace)
    report.extend(pack_report)

    if isinstance(config, dict):
        defaults = config.get("defaults") if isinstance(config.get("defaults"), dict) else {}
        target = defaults.get("target_language")
        if isinstance(target, str) and packs and target not in packs:
            report.error(config_path, "defaults.target_language", f"no language pack for {target!r}")

    series_root = workspace / "series"
    if not series_root.is_dir():
        report.warning(series_root, "", "series directory not found")
        return report

    codes: dict[str, Path] = {}
    for series_dir in sorted(path for path in series_root.iterdir() if path.is_dir()):
        manifest_path = series_dir / "series.yaml"
        if not manifest_path.is_file():
            report.warning(manifest_path, "", "series directory has no series.yaml")
            continue
        try:
            manifest = load_yaml(manifest_path)
        except LoadError as exc:
            report.error(manifest_path, "", str(exc))
            continue
        report.extend(validate_manifest(manifest, manifest_path, expected_code=series_dir.name, packs=packs))
        if not isinstance(manifest, dict):
            continue

        code = manifest.get("code")
        if isinstance(code, str):
            if code in codes:
                report.error(manifest_path, "code", f"duplicate series code {code!r} also used by {codes[code]}")
            codes[code] = series_dir

        series_code = code if isinstance(code, str) else series_dir.name
        for ledger_name, validator in (
            ("glossary.yaml", validate_glossary),
            ("characters.yaml", validate_characters),
        ):
            ledger_path = series_dir / ledger_name
            if not ledger_path.is_file():
                report.warning(ledger_path, "", "ledger not found")
                continue
            try:
                payload = load_yaml(ledger_path)
            except LoadError as exc:
                report.error(ledger_path, "", str(exc))
                continue
            report.extend(validator(payload, ledger_path, expected_series=series_code))

        registry = manifest.get("registry")
        if isinstance(registry, str):
            registry_path = _series_path(series_dir, registry)
            if not registry_path.is_file():
                report.warning(registry_path, "", "registry file not found")

        paths = manifest.get("paths") if isinstance(manifest.get("paths"), dict) else {}
        for name in ("original", "sub_source", "sub_target", "deliveries"):
            relative = paths.get(name)
            if isinstance(relative, str) and not relative.strip():
                continue
            if isinstance(relative, str) and not _series_path(series_dir, relative).is_dir():
                report.warning(_series_path(series_dir, relative), "", f"path '{name}' does not exist")

    if not codes and not any(series_root.iterdir()):
        report.warning(series_root, "", "workspace has no series yet")

    return report


def _series_path(series_dir: Path, relative: str) -> Path:
    candidate = Path(relative).expanduser()
    return candidate if candidate.is_absolute() else series_dir / candidate
