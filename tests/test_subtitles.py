from __future__ import annotations

from pathlib import Path

from vts.subtitles import (
    ass_to_html,
    convert_document,
    dump_document,
    format_ass_time,
    format_srt_time,
    html_to_ass,
    load_document,
    parse_time,
    plan_style_scale,
    scale_ass_styles,
)

ASS = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,64,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,3,1,2,10,10,30,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.00,0:00:03.50,Default,Minami,0,0,0,,{\\i1}Hello,{\\i0} world\\NSecond line
Dialogue: 0,0:00:04.00,0:00:05.00,Default,,0,0,0,,{\\pos(960,450)}Plain line
"""

SRT = """1
00:00:01,000 --> 00:00:02,000
<i>Hello</i>, world
Second line

2
00:00:02,500 --> 00:00:03,500
Plain line
"""

VTT = """WEBVTT
Kind: captions

cue-1
00:00:01.000 --> 00:00:02.000 align:start position:10%
Hello, world

00:00:02.500 --> 00:00:03.500
Second line
"""


def test_time_round_trip() -> None:
    assert parse_time("0:00:01.20") == 1200
    assert parse_time("00:00:01,200") == 1200
    assert format_ass_time(1200) == "0:00:01.20"
    assert format_srt_time(1200) == "00:00:01,200"


def test_ass_round_trip_preserves_styles_and_tags(tmp_path: Path) -> None:
    path = tmp_path / "base.ass"
    path.write_text(ASS, encoding="utf-8")
    document = load_document(path)
    assert len(document.cues) == 2
    assert document.cues[0].actor == "Minami"
    assert document.cues[0].text.startswith("{\\i1}Hello")
    assert document.ass_styles["Default"]["Fontsize"] == "64"

    output = tmp_path / "roundtrip.ass"
    dump_document(document, output)
    text = output.read_text(encoding="utf-8")
    assert "[Script Info]" in text
    assert "[V4+ Styles]" in text
    assert "[Events]" in text
    assert "Style: Default,Arial,64" in text
    assert "{\\i1}Hello,{\\i0} world\\NSecond line" in text
    assert "{\\pos(960,450)}Plain line" in text


def test_ass_to_srt_maps_emphasis_and_reports_positioning(tmp_path: Path) -> None:
    path = tmp_path / "base.ass"
    path.write_text(ASS, encoding="utf-8")
    document = load_document(path)
    converted = convert_document(document, "srt")
    assert "<i>Hello,</i> world" in converted.cues[0].text
    assert "\nSecond line" in converted.cues[0].text
    assert any("pos" in warning for warning in converted.warnings)

    output = tmp_path / "converted.srt"
    dump_document(document, output, format="srt")
    text = output.read_text(encoding="utf-8")
    assert "00:00:01,000 --> 00:00:03,500" in text
    assert "<i>Hello,</i> world" in text


def test_srt_to_ass_preserves_emphasis_and_cue_count(tmp_path: Path) -> None:
    path = tmp_path / "base.srt"
    path.write_text(SRT, encoding="utf-8")
    document = load_document(path)
    assert len(document.cues) == 2
    converted = convert_document(document, "ass")
    assert "{\\i1}Hello{\\i0}, world\\NSecond line" in converted.cues[0].text
    output = tmp_path / "converted.ass"
    dump_document(document, output, format="ass")
    text = output.read_text(encoding="utf-8")
    assert "[V4+ Styles]" in text
    assert "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\\i1}Hello{\\i0}, world\\NSecond line" in text


def test_vtt_round_trip_keeps_cue_settings(tmp_path: Path) -> None:
    path = tmp_path / "base.vtt"
    path.write_text(VTT, encoding="utf-8")
    document = load_document(path)
    assert document.format == "vtt"
    assert document.cues[0].identifier == "cue-1"
    assert "align:start" in document.cues[0].settings
    output = tmp_path / "out.vtt"
    dump_document(document, output)
    text = output.read_text(encoding="utf-8")
    assert "cue-1" in text
    assert "align:start position:10%" in text


def test_style_scaling_adapts_small_sources(tmp_path: Path) -> None:
    path = tmp_path / "base.ass"
    path.write_text(ASS, encoding="utf-8")
    document = load_document(path)
    factor = plan_style_scale(480, document.style_font_sizes())
    assert factor < 1
    scaled = scale_ass_styles(document, factor)
    assert scaled.style_font_sizes()["Default"] < 64
    assert document.style_font_sizes()["Default"] == 64


def test_html_and_ass_tag_helpers() -> None:
    converted, _warnings = ass_to_html("{\\b1}bold{\\b0} and {\\pos(1,2)}text")
    assert converted == "<b>bold</b> and text"
    assert html_to_ass("<b>bold</b>\nline") == "{\\b1}bold{\\b0}\\Nline"
