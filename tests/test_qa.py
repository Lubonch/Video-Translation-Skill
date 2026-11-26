from __future__ import annotations

import json
from pathlib import Path

import pytest

from vts.init import init_workspace
from vts.qa import run_qa
from vts.registry import load_registry, register_delivery, write_root_aggregate
from vts.series import add_series
from vts.spell import SpellResult, check_spelling
from vts.subtitles import SubtitleCue, SubtitleDocument, default_ass_prefix, dump_document

SOURCE_TEXT = [
    "The KAIJU is coming and we have to run now.",
    "You are not going to stop it alone.",
]
TARGET_TEXT = [
    "La KAIJU es la que viene y tenemos que correr ahora, pero no es la única forma de salir de aquí.",
    "No vas a detenerlo tú solo; es la única salida que hay de esto.",
]
ENGLISH_TEXT = [
    "The KAIJU is coming and we have to run now.",
    "You are not going to stop it alone.",
]


def write_ass(path: Path, texts: list[str], *, start: int = 1000, step: int = 2500) -> None:
    cues = [
        SubtitleCue(start + index * step, start + index * step + 2000, text, index=index + 1)
        for index, text in enumerate(texts)
    ]
    document = SubtitleDocument(
        format="ass",
        cues=cues,
        ass_prefix=default_ass_prefix(fontsize=48),
    )
    dump_document(document, path)


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    ws = init_workspace(tmp_path / "ws", name="QA WS", target="es", sources=["auto"])
    add_series(ws, "demo", name="Demo Series", target="es", sources=["auto"])
    series = ws / "series" / "demo"
    write_ass(series / "Subtitulos" / "Originales" / "01.ass", SOURCE_TEXT)
    target = series / "Subtitulos" / "Generados" / "01_es.ass"
    write_ass(target, TARGET_TEXT)
    delivery = series / "Generados" / "01.mkv"
    delivery.write_bytes(b"video")
    register_delivery(series / "generated.md", name="01.mkv", subtitle_path=target, verified_file=delivery)
    write_root_aggregate(ws)
    return ws


def qa(workspace: Path, *, gate: bool = False, **kwargs):
    return run_qa(workspace, "demo", gate=gate, **kwargs)


def test_clean_deliverable_passes_and_writes_evidence(workspace: Path) -> None:
    result = qa(workspace, gate=True)
    assert result.exit_code == 0, [finding.message for finding in result.defects]
    assert result.evidence_path is not None and result.evidence_path.is_file()
    payload = json.loads(result.evidence_path.read_text(encoding="utf-8"))
    assert payload["ok"] is True
    assert payload["exit_code"] == 0
    assert payload["gate"] is True
    statuses = {check["id"]: check["status"] for check in payload["checks"]}
    assert statuses["inventory"] == "pass"
    assert statuses["language"] == "pass"
    assert statuses["integrity"] == "pass"
    assert statuses["registry"] == "pass"


def test_untranslated_cue_fails_gate(workspace: Path) -> None:
    target = workspace / "series" / "demo" / "Subtitulos" / "Generados" / "01_es.ass"
    write_ass(target, [SOURCE_TEXT[0], TARGET_TEXT[1]])
    result = qa(workspace, gate=True)
    assert result.exit_code == 1
    assert any(finding.check == "untranslated_cue" for finding in result.defects)
    payload = json.loads(result.evidence_path.read_text(encoding="utf-8"))
    assert payload["ok"] is False
    assert payload["exit_code"] == 1


def test_empty_cue_and_misalignment_fail_gate(workspace: Path) -> None:
    target = workspace / "series" / "demo" / "Subtitulos" / "Generados" / "01_es.ass"
    write_ass(target, ["", TARGET_TEXT[1]], start=3000)
    result = qa(workspace)
    assert result.exit_code == 1
    checks = {finding.check for finding in result.defects}
    assert "empty_cue" in checks
    assert "misaligned_timing" in checks


def test_language_mismatch_is_detected_by_content(workspace: Path) -> None:
    target = workspace / "series" / "demo" / "Subtitulos" / "Generados" / "01_es.ass"
    write_ass(target, ENGLISH_TEXT)
    result = qa(workspace)
    assert result.exit_code == 1
    assert any(finding.check == "language_mismatch" for finding in result.defects)


def test_missing_delivery_is_a_defect(workspace: Path) -> None:
    (workspace / "series" / "demo" / "Generados" / "01.mkv").unlink()
    result = qa(workspace)
    assert result.exit_code == 1
    assert any(finding.check == "missing_deliverable" for finding in result.defects)


def test_corrected_subtitle_marks_regenerate_without_failing(workspace: Path) -> None:
    target = workspace / "series" / "demo" / "Subtitulos" / "Generados" / "01_es.ass"
    write_ass(target, [text + " Ajuste." for text in TARGET_TEXT])
    result = qa(workspace)
    assert result.exit_code == 0
    regenerate = [finding for finding in result.findings if finding.check == "regenerate"]
    assert regenerate and regenerate[0].severity == "pending"


def test_valid_duplicate_is_accepted_and_mismatch_is_a_defect(workspace: Path) -> None:
    series = workspace / "series" / "demo"
    source = series / "Subtitulos" / "Originales" / "02.ass"
    write_ass(source, SOURCE_TEXT)
    registry = load_registry(series / "generated.md")
    registry.sections["Duplicados"].append("- 02 -> 01 — same source identity")
    from vts.registry import save_registry

    save_registry(registry)
    result = qa(workspace)
    assert not any(finding.check == "duplicate_mismatch" for finding in result.defects)

    write_ass(source, ["A different source subtitle for the same key."])
    result = qa(workspace)
    assert result.exit_code == 1
    assert any(finding.check == "duplicate_mismatch" for finding in result.defects)


def test_waiver_exempts_a_finding_but_keeps_it_reported(workspace: Path) -> None:
    series = workspace / "series" / "demo"
    target = series / "Subtitulos" / "Generados" / "01_es.ass"
    write_ass(target, [SOURCE_TEXT[0], TARGET_TEXT[1]])
    waiver = series / "Subtitulos" / "audit-waivers.txt"
    waiver.write_text(
        "01_es.ass 1 deliberate source-language reference\n",
        encoding="utf-8",
    )
    result = qa(workspace)
    assert result.exit_code == 0
    exempt = [finding for finding in result.findings if finding.exempt]
    assert any(finding.check == "untranslated_cue" for finding in exempt)


def test_waiver_without_reason_is_invalid(workspace: Path) -> None:
    series = workspace / "series" / "demo"
    (series / "Subtitulos" / "audit-waivers.txt").write_text(
        "01_es.ass 1\n",
        encoding="utf-8",
    )
    result = qa(workspace)
    assert result.exit_code == 1
    assert any(finding.check == "invalid_waiver" for finding in result.defects)


def test_spelling_none_is_not_supported() -> None:
    result = check_spelling(["palabra"], {"checks": {"spelling": "none"}, "spellcheck": {"backend": "none"}})
    assert result.status == "not-supported"


def test_qa_spelling_degrades_without_failing(workspace: Path, monkeypatch) -> None:
    import vts.qa as qa_module

    monkeypatch.setattr(
        qa_module.spell,
        "check_spelling",
        lambda *a, **k: SpellResult("not-supported", "hunspell", detail="binary missing"),
    )
    result = qa(workspace)
    assert result.exit_code == 0
    spelling = next(check for check in result.checks if check.id == "spelling")
    assert spelling.status == "not-supported"


def test_baseline_detects_regressions(workspace: Path) -> None:
    clean = qa(workspace, freeze_baseline=True)
    assert clean.exit_code == 0
    baseline = clean.workspace / ".vts" / "evidence" / "baseline-demo.json"
    assert baseline.is_file()

    target = workspace / "series" / "demo" / "Subtitulos" / "Generados" / "01_es.ass"
    write_ass(target, [SOURCE_TEXT[0], TARGET_TEXT[1]])
    result = qa(workspace)
    assert result.exit_code == 1
    assert any(finding.check == "regression" for finding in result.defects)


def test_registry_drift_is_detected(workspace: Path) -> None:
    root = workspace / "generated.md"
    text = root.read_text(encoding="utf-8")
    root.write_text(text.replace("- [demo] 01.mkv", "- [demo] 99.mkv"), encoding="utf-8")
    result = qa(workspace)
    assert result.exit_code == 1
    assert any(finding.check == "registry_drift" for finding in result.defects)


def test_gender_concordance_is_a_review_queue() -> None:
    from vts.gender import check_concordance

    pack = {
        "grammatical_gender": True,
        "gender": {
            "neutralization_templates": [
                {"from": "estoy agotado|estoy agotada", "to": "se me nota el cansancio"}
            ]
        },
    }
    unknown = [{"name": "Mystery", "gender": "?", "status": "open", "aliases": []}]
    document = SubtitleDocument(
        format="srt",
        cues=[SubtitleCue(1000, 2000, "Mystery: estoy agotado", index=1)],
    )
    findings = check_concordance(document, unknown, pack)
    assert len(findings) == 1
    assert findings[0].variant_gender == "m"
    assert "unknown gender" in findings[0].message
    assert findings[0].suggestion == "se me nota el cansancio"

    female = [{"name": "Mystery", "gender": "f", "status": "confirmed", "aliases": []}]
    findings = check_concordance(document, female, pack)
    assert findings and "is feminine" in findings[0].message


def test_spelling_candidate_is_review_not_defect(workspace: Path, monkeypatch) -> None:
    import vts.qa as qa_module

    monkeypatch.setattr(
        qa_module.spell,
        "check_spelling",
        lambda *a, **k: SpellResult("ok", "hunspell", candidates=["correr"]),
    )
    result = qa(workspace)
    assert result.exit_code == 0
    spelling = next(check for check in result.checks if check.id == "spelling")
    assert spelling.status == "pass"
    assert any(finding.check == "spelling_candidate" for finding in result.reviews)
