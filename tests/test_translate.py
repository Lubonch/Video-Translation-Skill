from __future__ import annotations

from pathlib import Path

import pytest

from vts.context import confirm_character, confirm_term
from vts.init import init_workspace
from vts.series import add_series
from vts.subtitles import SubtitleCue, SubtitleDocument
from vts.translate import build_brief, check_translation

BASE_SRT = """1
00:00:01,000 --> 00:00:02,000
Minami, the KAIJU is here.

2
00:00:02,000 --> 00:00:03,000
Kamen Rider Zeztz will help us.
"""


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    ws = init_workspace(tmp_path / "ws", name="Translate WS", target="es", sources=["auto"])
    add_series(ws, "demo", name="Demo Series", target="es", sources=["auto"])
    base = ws / "series" / "demo" / "Subtitulos" / "Originales" / "01.srt"
    base.write_text(BASE_SRT, encoding="utf-8")
    confirm_character(ws, "demo", name="Minami", gender="f", evidence="01.srt:1")
    confirm_character(ws, "demo", name="Mystery", gender="?", evidence="none")
    confirm_term(
        ws,
        "demo",
        term="KAIJU",
        translation="KAJJU",
        evidence="01.srt:1",
        action="keep",
        category="term",
    )
    return ws


def test_brief_uses_only_confirmed_context(workspace: Path) -> None:
    brief = build_brief(workspace, "demo", "01")
    assert brief["target_language"] == "es"
    assert [entry["term"] for entry in brief["glossary"]] == ["KAIJU"]
    names = {entry["name"] for entry in brief["characters"]}
    assert names == {"Minami", "Mystery"}
    assert brief["unknown_gender"][0]["name"] == "Mystery"
    assert brief["neutralization_guidance"]
    assert len(brief["cues"]) == 2
    assert brief["cues"][0]["text"].startswith("Minami")


def test_brief_excludes_proposed_terms(workspace: Path) -> None:
    from vts.ledger import load_ledger, save_ledger

    series = workspace / "series" / "demo"
    glossary = load_ledger(series, "glossary")
    glossary["entries"].append(
        {
            "term": "Zeztz",
            "translation": "",
            "action": "translate",
            "category": "name",
            "status": "proposed",
            "evidence": "01.srt:2",
            "aliases": [],
        }
    )
    save_ledger(series, "glossary", glossary)

    brief = build_brief(workspace, "demo", "01")
    assert "Zeztz" not in [entry["term"] for entry in brief["glossary"]]
    assert "Zeztz" in brief["proposed_terms"]


def test_structure_check_accepts_preserved_translation() -> None:
    base = SubtitleDocument(
        format="srt",
        cues=[
            SubtitleCue(1000, 2000, "Hello", index=1),
            SubtitleCue(2000, 3000, "Bye", index=2),
        ],
    )
    target = SubtitleDocument(
        format="srt",
        cues=[
            SubtitleCue(1000, 2000, "Hola", index=1),
            SubtitleCue(2000, 3000, "Adios", index=2),
        ],
    )
    check = check_translation(base, target)
    assert check.ok, check.issues


def test_structure_check_reports_untranslated_and_timing_drift() -> None:
    base = SubtitleDocument(
        format="srt",
        cues=[SubtitleCue(1000, 2000, "Hello", index=1)],
    )
    target = SubtitleDocument(
        format="srt",
        cues=[SubtitleCue(1500, 2000, "Hello", index=1)],
    )
    check = check_translation(base, target)
    assert not check.ok
    assert any("start timing moved" in issue for issue in check.issues)
    assert any("identical to source" in issue for issue in check.issues)


def test_structure_check_accepts_cross_format_emphasis() -> None:
    base = SubtitleDocument(
        format="ass",
        cues=[SubtitleCue(1000, 2000, "{\\i1}Hello{\\i0} friend", index=1)],
    )
    target = SubtitleDocument(
        format="srt",
        cues=[SubtitleCue(1000, 2000, "<i>Hola</i> amigo", index=1)],
    )
    check = check_translation(base, target)
    assert check.ok, check.issues


def test_structure_check_reports_cue_count_and_tags() -> None:
    base = SubtitleDocument(
        format="ass",
        cues=[SubtitleCue(1000, 2000, "{\\i1}Hello{\\i0}", index=1)],
    )
    target = SubtitleDocument(
        format="ass",
        cues=[
            SubtitleCue(1000, 2000, "Hola", index=1),
            SubtitleCue(2000, 3000, "Extra", index=2),
        ],
    )
    check = check_translation(base, target)
    assert any("cue count changed" in issue for issue in check.issues)
    assert any("formatting tags changed" in issue for issue in check.issues)
