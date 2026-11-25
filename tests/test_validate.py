from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from vts.init import init_workspace
from vts.validate import (
    validate_characters,
    validate_glossary,
    validate_language_pack,
    validate_manifest,
    validate_workspace,
)


def write_yaml(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(payload, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return path


def manifest(**overrides) -> dict:
    payload = {
        "schema": 1,
        "code": "demo",
        "name": "Demo Series",
        "languages": {"source": ["auto"], "target": "es"},
        "paths": {
            "original": "Original",
            "sub_source": "Subtitulos/Originales",
            "sub_target": "Subtitulos/Generados",
            "deliveries": "Generados",
            "context": "contexto",
        },
        "delivery": {
            "format": "mkv-softsub",
            "subtitle_name": "{key}_esp.ass",
            "video_name": "{key}.mkv",
        },
        "keys": {"rules": [{"regex": r"^(\d+)", "pad": 2}], "map": {}},
        "qa": {"guide": "characters", "waivers": "Subtitulos/audit-waivers.txt"},
        "registry": "generated.md",
        "status": "active",
    }
    payload.update(overrides)
    return payload


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    ws = init_workspace(tmp_path / "ws", name="Test WS", target="es", sources=["auto"])
    series = ws / "series" / "demo"
    for relative in (
        "Original",
        "Subtitulos/Originales",
        "Subtitulos/Generados",
        "Generados",
        "contexto",
    ):
        (series / relative).mkdir(parents=True, exist_ok=True)
    write_yaml(series / "series.yaml", manifest())
    write_yaml(series / "glossary.yaml", {"schema": 1, "series": "demo", "entries": []})
    write_yaml(series / "characters.yaml", {"schema": 1, "series": "demo", "entries": []})
    (series / "generated.md").write_text("# Demo Series\n\n## Entregables\n", encoding="utf-8")
    return ws


def test_init_creates_valid_workspace(workspace: Path) -> None:
    report = validate_workspace(workspace)
    assert report.ok, [p.format() for p in report.errors]


def test_manifest_rejects_missing_target_pack(workspace: Path) -> None:
    path = workspace / "series" / "demo" / "series.yaml"
    write_yaml(path, manifest(languages={"source": ["auto"], "target": "zz"}))
    report = validate_workspace(workspace)
    assert any(p.field == "languages.target" and p.level == "error" for p in report.problems)


def test_manifest_code_must_match_directory(workspace: Path) -> None:
    path = workspace / "series" / "demo" / "series.yaml"
    write_yaml(path, manifest(code="other"))
    report = validate_workspace(workspace)
    assert any(p.field == "code" and "does not match directory" in p.message for p in report.errors)


def test_manifest_rejects_unknown_delivery_format() -> None:
    report = validate_manifest(manifest(delivery={"format": "mkv", "subtitle_name": "{key}.ass", "video_name": "{key}.mkv"}), Path("series.yaml"))
    assert any(p.field == "delivery.format" for p in report.errors)


def test_manifest_requires_key_placeholder() -> None:
    report = validate_manifest(
        manifest(delivery={"format": "mkv-softsub", "subtitle_name": "fixed.ass", "video_name": "{key}.mkv"}),
        Path("series.yaml"),
    )
    assert any(p.level == "warning" and "placeholder" in p.message for p in report.problems)


def test_key_rule_requires_exactly_one_selector() -> None:
    report = validate_manifest(manifest(keys={"rules": [{"contains": "a", "regex": "b"}]}), Path("series.yaml"))
    assert any(p.field == "keys.rules[0]" for p in report.errors)


def test_invalid_regex_is_reported() -> None:
    report = validate_manifest(manifest(keys={"rules": [{"regex": "("}]}), Path("series.yaml"))
    assert any("invalid regex" in p.message for p in report.errors)


def test_glossary_confirmed_requires_evidence() -> None:
    payload = {
        "schema": 1,
        "series": "demo",
        "entries": [
            {"term": "Foo", "translation": "Foo", "action": "keep", "category": "term", "status": "confirmed"}
        ],
    }
    report = validate_glossary(payload, Path("glossary.yaml"), expected_series="demo")
    assert any(p.field == "entries[0].evidence" for p in report.errors)


def test_glossary_duplicate_term_requires_supersedes() -> None:
    entry = {
        "term": "Foo",
        "translation": "Foo",
        "action": "keep",
        "category": "term",
        "status": "proposed",
        "evidence": "ep01.srt:1",
    }
    payload = {"schema": 1, "series": "demo", "entries": [entry, dict(entry)]}
    report = validate_glossary(payload, Path("glossary.yaml"))
    assert any("duplicate term" in p.message for p in report.errors)


def test_glossary_supersedes_is_allowed() -> None:
    entry = {
        "term": "Foo",
        "translation": "Foo",
        "action": "keep",
        "category": "term",
        "status": "proposed",
        "evidence": "ep01.srt:1",
    }
    replacement = dict(entry, translation="Bar", supersedes="Foo")
    payload = {"schema": 1, "series": "demo", "entries": [entry, replacement]}
    report = validate_glossary(payload, Path("glossary.yaml"))
    assert report.ok, [p.format() for p in report.errors]


def test_character_known_gender_needs_real_evidence() -> None:
    payload = {
        "schema": 1,
        "series": "demo",
        "entries": [
            {
                "name": "A",
                "gender": "f",
                "gender_evidence": "none",
                "status": "confirmed",
            }
        ],
    }
    report = validate_characters(payload, Path("characters.yaml"))
    assert any(p.field == "entries[0].gender_evidence" for p in report.errors)


def test_open_character_must_be_unknown_gender() -> None:
    payload = {
        "schema": 1,
        "series": "demo",
        "entries": [{"name": "A", "gender": "f", "gender_evidence": "cast", "status": "open"}],
    }
    report = validate_characters(payload, Path("characters.yaml"))
    assert any("open characters" in p.message for p in report.errors)


def test_language_pack_name_must_match_code(tmp_path: Path) -> None:
    payload = {
        "schema": 1,
        "code": "es",
        "name": "Spanish",
        "script": "latin",
        "roles": ["target"],
        "grammatical_gender": True,
        "checks": {
            "spelling": "hunspell",
            "punctuation": True,
            "gender_concordance": True,
            "residual_source": True,
        },
        "detection": {"stopwords": ["de"], "min_tokens": 3, "min_hits": 2},
        "spellcheck": {"backend": "hunspell", "dictionary": "es_ES", "require_available": False},
        "punctuation": {},
        "gender": {},
        "style": {},
    }
    report = validate_language_pack(payload, tmp_path / "fr.yaml", expected_code="fr")
    assert any(p.field == "code" and "does not match" in p.message for p in report.errors)


def test_language_pack_spelling_contract_is_consistent(tmp_path: Path) -> None:
    payload = {
        "schema": 1,
        "code": "en",
        "name": "English",
        "script": "latin",
        "roles": ["source"],
        "grammatical_gender": False,
        "checks": {
            "spelling": "hunspell",
            "punctuation": False,
            "gender_concordance": False,
            "residual_source": True,
        },
        "detection": {"stopwords": ["the"], "min_tokens": 3, "min_hits": 2},
        "spellcheck": {"backend": "none", "dictionary": "", "require_available": False},
        "punctuation": {},
        "gender": {},
        "style": {},
    }
    report = validate_language_pack(payload, tmp_path / "en.yaml")
    assert any(p.field == "checks.spelling" for p in report.errors)
