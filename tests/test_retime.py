from __future__ import annotations

from pathlib import Path

from vts.retime import align_documents, retime_document
from vts.subtitles import SubtitleCue, SubtitleDocument, format_srt_time


def make_document(lines: list[tuple[int, int, str]]) -> SubtitleDocument:
    return SubtitleDocument(
        format="srt",
        cues=[
            SubtitleCue(start_ms=start, end_ms=end, text=text, index=index + 1)
            for index, (start, end, text) in enumerate(lines)
        ],
    )


REFERENCE = make_document(
    [
        (10_000, 12_000, "Minami: the KAIJU is coming!"),
        (12_500, 14_000, "We have to run now."),
        (15_000, 16_500, "Kamen Rider Zeztz will help us."),
        (17_000, 18_000, "Look at the sky."),
        (19_000, 20_000, "It is already too late."),
        (21_000, 22_000, "Minami, stay behind me."),
    ]
)

OFFSET_BASE = make_document(
    [
        (8_000, 10_000, "Minami: the KAIJU is coming!"),
        (10_500, 12_000, "We have to run now."),
        (13_000, 14_500, "Kamen Rider Zeztz will help us."),
        (15_000, 16_000, "Look at the sky."),
        (17_000, 18_000, "It is already too late."),
        (19_000, 20_000, "Minami, stay behind me."),
    ]
)


def test_global_retime_removes_constant_offset() -> None:
    result = retime_document(OFFSET_BASE, REFERENCE, mode="global")
    assert result.accepted
    assert result.report["selected"] == "global"
    assert result.report["offset_ms"] == 2000
    assert result.report["after"]["median_ms"] == 0
    assert [cue.start_ms for cue in result.document.cues] == [cue.start_ms for cue in REFERENCE.cues]


def test_auto_retime_reports_per_cue_residual_and_coverage() -> None:
    result = retime_document(OFFSET_BASE, REFERENCE, mode="auto")
    assert result.accepted
    assert result.report["coverage"] == 1.0
    assert result.report["matched_cues"] == 6
    assert len(result.report["per_cue"]) == 6
    assert result.report["before"]["median_ms"] == 2000
    assert result.report["after"]["median_ms"] == 0
    assert all(cue["after_delta_ms"] == 0 for cue in result.report["per_cue"])


def test_snap_mode_snaps_each_cue_to_reference() -> None:
    jittered = make_document(
        [
            (10_400, 12_200, "Minami: the KAIJU is coming!"),
            (12_900, 14_300, "We have to run now."),
            (15_350, 16_700, "Kamen Rider Zeztz will help us."),
            (16_600, 17_900, "Look at the sky."),
            (19_500, 20_400, "It is already too late."),
            (21_100, 22_200, "Minami, stay behind me."),
        ]
    )
    result = retime_document(jittered, REFERENCE, mode="snap")
    assert result.report["snapped_cues"] >= 4
    assert result.report["after"]["max_ms"] <= 100
    assert result.report["accepted"]


def test_alignment_reports_coverage_for_unrelated_text() -> None:
    unrelated = make_document([(1000, 2000, "completely different words here")])
    alignment = align_documents(unrelated, REFERENCE)
    assert alignment.coverage == 0.0
    result = retime_document(unrelated, REFERENCE, mode="auto")
    assert not result.accepted
    assert any("coverage" in warning for warning in result.report["warnings"])


def test_retime_result_writes_srt(tmp_path: Path) -> None:
    result = retime_document(OFFSET_BASE, REFERENCE, mode="global")
    output = tmp_path / "retimed.srt"
    result.write(output)
    text = output.read_text(encoding="utf-8")
    assert format_srt_time(10_000) in text
    assert "KAIJU" in text
