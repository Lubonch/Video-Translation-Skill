from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from vts.context import (
    ContextError,
    confirm_character,
    confirm_term,
    context_guard,
    extract_context,
    reject_entry,
)
from vts.ledger import load_ledger
from vts.series import add_series, load_series
from vts.skill import render_skill
from vts.validate import validate_workspace
from vts.views import render_views

SAMPLE_SRT = """1
00:00:01,000 --> 00:00:02,000
Kamen Rider Zeztz is here.

2
00:00:02,000 --> 00:00:03,000
Minami: Kamen Rider Zeztz, look out!

3
00:00:03,000 --> 00:00:04,000
KAIJU attack! Kamen Rider Zeztz, run!

4
00:00:04,000 --> 00:00:05,000
Minami, the KAIJU is gone.
"""


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    from vts.init import init_workspace

    ws = init_workspace(tmp_path / "ws", name="Test WS", target="es", sources=["auto"])
    add_series(ws, "demo", name="Demo Series", target="es", sources=["auto"])
    series = ws / "series" / "demo"
    (series / "Subtitulos" / "Originales" / "01.srt").write_text(SAMPLE_SRT, encoding="utf-8")
    return ws


def test_add_series_creates_valid_state(workspace: Path) -> None:
    series = workspace / "series" / "demo"
    assert (series / "series.yaml").is_file()
    assert (series / "glossary.yaml").is_file()
    assert (series / "characters.yaml").is_file()
    assert (series / "generated.md").is_file()
    assert (workspace / ".opencode" / "skills" / "demo-translation" / "SKILL.md").is_file()

    report = validate_workspace(workspace)
    assert report.ok, [p.format() for p in report.errors]


def test_skill_is_thin_and_points_to_shared_skills(workspace: Path) -> None:
    skill = workspace / ".opencode" / "skills" / "demo-translation" / "SKILL.md"
    content = skill.read_text(encoding="utf-8")
    assert "name: demo-translation" in content
    assert "series/demo/glossary.yaml" in content
    assert "subtitle-qa" in content
    assert "Ciclo obligatorio" not in content


def test_extract_proposes_without_promoting(workspace: Path) -> None:
    stats = extract_context(workspace, "demo")
    assert stats.terms_added >= 1
    assert stats.characters_added >= 1

    series = workspace / "series" / "demo"
    glossary = load_ledger(series, "glossary")
    characters = load_ledger(series, "characters")
    assert all(entry["status"] == "proposed" for entry in glossary["entries"])
    assert all(entry["translation"] == "" for entry in glossary["entries"])
    assert all(entry["status"] == "proposed" for entry in characters["entries"])
    assert all(entry["evidence"] for entry in glossary["entries"])


def test_extract_is_idempotent(workspace: Path) -> None:
    extract_context(workspace, "demo")
    series = workspace / "series" / "demo"
    before = len(load_ledger(series, "glossary")["entries"])
    stats = extract_context(workspace, "demo")
    assert stats.terms_added == 0
    assert stats.characters_added == 0
    assert len(load_ledger(series, "glossary")["entries"]) == before


def test_confirm_term_and_character(workspace: Path) -> None:
    extract_context(workspace, "demo")
    confirm_term(
        workspace,
        "demo",
        term="KAIJU",
        translation="KAIJU",
        action="keep",
        category="term",
        evidence="01.srt:9",
    )
    confirm_character(
        workspace,
        "demo",
        name="Minami",
        gender="f",
        evidence="01.srt:12 — «Señorita Minami»",
        register="informal",
    )

    series = workspace / "series" / "demo"
    glossary = load_ledger(series, "glossary")
    characters = load_ledger(series, "characters")
    kaiju = next(entry for entry in glossary["entries"] if entry["term"] == "KAIJU")
    minami = next(entry for entry in characters["entries"] if entry["name"] == "Minami")
    assert kaiju["status"] == "confirmed"
    assert minami["status"] == "confirmed"
    assert minami["gender"] == "f"

    report = validate_workspace(workspace)
    assert report.ok, [p.format() for p in report.errors]


def test_confirmed_entries_survive_re_extraction(workspace: Path) -> None:
    extract_context(workspace, "demo")
    confirm_term(workspace, "demo", term="KAIJU", translation="KAIJU", evidence="user-confirmation")
    extract_context(workspace, "demo")
    series = workspace / "series" / "demo"
    kaiju = [
        entry
        for entry in load_ledger(series, "glossary")["entries"]
        if entry["term"].casefold() == "kaiju"
    ]
    assert len(kaiju) == 1
    assert kaiju[0]["status"] == "confirmed"
    assert kaiju[0]["translation"] == "KAIJU"


def test_changing_confirmed_translation_appends_supersedes(workspace: Path) -> None:
    extract_context(workspace, "demo")
    confirm_term(workspace, "demo", term="KAIJU", translation="KAIJU", evidence="user-confirmation")
    confirm_term(workspace, "demo", term="KAIJU", translation="monstruo", evidence="user-confirmation")
    series = workspace / "series" / "demo"
    entries = [
        entry
        for entry in load_ledger(series, "glossary")["entries"]
        if entry["term"].casefold() == "kaiju"
    ]
    assert len(entries) == 2
    assert entries[-1]["supersedes"] == "KAIJU"
    assert entries[-1]["translation"] == "monstruo"


def test_unknown_gender_is_stored_as_open(workspace: Path) -> None:
    entry, _ = confirm_character(
        workspace,
        "demo",
        name="Seven",
        gender="?",
        evidence="none",
    )
    assert entry["status"] == "open"


def test_reject_prevents_re_proposal(workspace: Path) -> None:
    extract_context(workspace, "demo")
    series = workspace / "series" / "demo"
    rejected = next(
        entry for entry in load_ledger(series, "glossary")["entries"] if entry["status"] == "proposed"
    )
    reject_entry(workspace, "demo", kind="glossary", value=rejected["term"], reason="not a term")
    extract_context(workspace, "demo")
    entries = [
        entry
        for entry in load_ledger(series, "glossary")["entries"]
        if entry["term"].casefold() == rejected["term"].casefold()
    ]
    assert len(entries) == 1
    assert entries[0]["status"] == "rejected"


def test_views_are_generated(workspace: Path) -> None:
    extract_context(workspace, "demo")
    confirm_character(workspace, "demo", name="Minami", gender="f", evidence="cast")
    paths = render_views(workspace, "demo")
    assert all(path.is_file() for path in paths)
    characters_view = (workspace / "series" / "demo" / "views" / "characters.md").read_text(
        encoding="utf-8"
    )
    assert "Minami" in characters_view
    assert "Unknown gender" in characters_view


def test_context_directory_is_read_only(workspace: Path) -> None:
    series_dir, manifest = load_series(workspace, "demo")
    guard = context_guard(series_dir, manifest)
    guard(series_dir / "glossary.yaml")
    with pytest.raises(ContextError):
        guard(series_dir / "contexto" / "notes.yaml")


def test_skill_render_requires_force(workspace: Path) -> None:
    from vts.series import SeriesError

    with pytest.raises(SeriesError):
        render_skill(workspace, "demo")

    path = render_skill(workspace, "demo", force=True)
    first = path.read_text(encoding="utf-8")
    path.write_text(first + "\nuser edit\n", encoding="utf-8")
    render_skill(workspace, "demo", force=True)
    assert "user edit" not in path.read_text(encoding="utf-8")


def test_manifest_is_generated_with_declared_languages(workspace: Path) -> None:
    manifest = yaml.safe_load((workspace / "series" / "demo" / "series.yaml").read_text(encoding="utf-8"))
    assert manifest["languages"] == {"source": ["auto"], "target": "es"}
    assert manifest["delivery"]["subtitle_name"] == "{key}_es.ass"
