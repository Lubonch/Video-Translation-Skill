from __future__ import annotations

import json
from pathlib import Path

import pytest

from vts import burned, media
from vts.burned import (
    BurnedError,
    BurnedParams,
    analyze_removal,
    classify_removal,
    clean_command,
    frame_diff_bbox,
    opaque_command,
    removal_filter,
    require_section_gate,
    section_inventory,
    select_section,
)
from vts.subtitles import SubtitleCue


def frame(width: int, height: int, fill: int = 0) -> bytes:
    return bytes([fill] * (width * height))


def text_frame(width: int, height: int) -> bytes:
    values = bytearray(width * height)
    for row in range(height):
        for column in range(width):
            values[row * width + column] = 255 if (column + row) % 2 == 0 else 0
    return bytes(values)


def test_frame_diff_bbox_finds_consistent_text_region() -> None:
    width, height = 20, 10
    clean = frame(width, height, 0)
    cue = bytearray(clean)
    for row in range(2, 6):
        for column in range(5, 10):
            cue[row * width + column] = 255
    # A one-frame noise pixel must not enter the box.
    noisy = bytearray(cue)
    noisy[9 * width + 0] = 255
    cue_frames = [bytes(cue), bytes(cue), bytes(cue), bytes(noisy)]
    clean_frames = [clean, clean, clean, clean]

    box, metrics = frame_diff_bbox(cue_frames, clean_frames, width, height, min_ratio=0.5)
    assert box == (5, 2, 5, 4)
    assert metrics["active_pixels"] == 20
    assert metrics["samples"] == 4


def test_frame_diff_bbox_returns_none_without_consistent_text() -> None:
    width, height = 10, 10
    clean = frame(width, height, 10)
    box, metrics = frame_diff_bbox([clean, clean], [clean, clean], width, height)
    assert box is None
    assert metrics["active_pixels"] == 0


def test_select_section_prefers_cue_density() -> None:
    duration = 40 * 60 * 1000
    cues = [
        SubtitleCue(start, start + 2000, f"cue {index}", index=index + 1)
        for index, start in enumerate(range(0, duration, 60_000))
    ]
    dense_start = 21 * 60 * 1000
    cues.extend(
        SubtitleCue(dense_start + offset, dense_start + offset + 1500, f"dense {offset}", index=1000 + offset)
        for offset in range(0, 5 * 60 * 1000, 10_000)
    )
    section = select_section(
        cues,
        duration,
        background_classes=[
            (0, "dark-flat"),
            (dense_start, "bright-textured"),
            (dense_start + 60_000, "mid-flat"),
        ],
    )
    assert section["duration_ms"] == 10 * 60 * 1000
    assert section["start_ms"] <= dense_start < section["end_ms"]
    assert section["cue_count"] >= 40
    assert section["density_per_minute"] >= 4
    assert "bright-textured" in section["background_classes"]


def test_select_section_uses_whole_file_when_short() -> None:
    cues = [SubtitleCue(1000, 2000, "one", index=1)]
    section = select_section(cues, 60_000)
    assert section["start_ms"] == 0
    assert section["duration_ms"] == 60_000


def test_section_inventory_measures_gaps_and_density() -> None:
    cues = [
        SubtitleCue(0, 1000, "a", index=1),
        SubtitleCue(2000, 3000, "b", index=2),
        SubtitleCue(10_000, 11_000, "c", index=3),
    ]
    payload = section_inventory(cues, 0, 60_000)
    assert payload["cues"] == 3
    assert payload["density_per_minute"] == 3.0
    assert payload["longest_gap_ms"] == 7000


def test_classify_removal_distinguishes_removed_masked_and_partial() -> None:
    width, height = 40, 20
    box = (10, 4, 20, 12)

    def with_box(fill: int, inside) -> bytes:
        values = bytearray([fill] * (width * height))
        x, y, w, h = box
        for row in range(y, y + h):
            for column in range(x, x + w):
                values[row * width + column] = inside(column - x, row - y)
        return bytes(values)

    before = with_box(30, lambda column, row: 255 if (column + row) % 2 == 0 else 0)
    gradient = with_box(30, lambda column, row: column * 10)
    masked_frame = with_box(30, lambda column, row: 128)

    removed = classify_removal(before, gradient, width, height, box)
    assert removed["verdict"] == "removed"
    assert removed["residual_ratio"] < 0.25

    masked = classify_removal(before, masked_frame, width, height, box)
    assert masked["verdict"] == "masked"
    assert masked["mean_gap"] > 20

    partial = classify_removal(before, before, width, height, box)
    assert partial["verdict"] == "partial"


def test_analyze_removal_requires_a_majority() -> None:
    width, height = 40, 20
    box = (10, 4, 20, 12)

    def with_box(fill: int, inside) -> bytes:
        values = bytearray([fill] * (width * height))
        x, y, w, h = box
        for row in range(y, y + h):
            for column in range(x, x + w):
                values[row * width + column] = inside(column - x, row - y)
        return bytes(values)

    before = [
        with_box(30, lambda column, row: 255 if (column + row) % 2 == 0 else 0)
        for _ in range(4)
    ]
    gradient = with_box(30, lambda column, row: column * 10)
    masked_frame = with_box(30, lambda column, row: 128)
    after = [gradient, gradient, gradient, masked_frame]
    result = analyze_removal(before, after, width, height, box)
    assert result["verdict"] == "removed"
    assert result["frames"] == 4


def test_params_round_trip_and_filters() -> None:
    params = BurnedParams(
        source_sha256="a" * 64,
        width=1920,
        height=1080,
        box=(120, 900, 1680, 140),
    )
    clone = BurnedParams.from_dict(json.loads(json.dumps(params.as_dict())))
    assert clone.digest == params.digest
    assert "delogo=x=120:y=900:w=1680:h=140" in removal_filter(params)
    assert "drawbox=x=120:y=900" in removal_filter(params, opaque=True)

    bad = BurnedParams("a" * 64, 1920, 1080, (1900, 1000, 100, 100))
    with pytest.raises(BurnedError):
        bad.validate()


def test_section_gate_is_enforced(workspace: Path) -> None:
    params = BurnedParams("b" * 64, 1920, 1080, (100, 900, 1700, 120))
    path = burned.section_path(workspace, "demo", "01")
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "approved": True,
        "params_sha256": params.digest,
        "source_sha256": params.source_sha256,
        "duration_ms": 10 * 60 * 1000,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    gate = require_section_gate(workspace, "demo", "01", params, full_duration_ms=40 * 60 * 1000)
    assert gate["approved"] is True

    payload["approved"] = False
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(BurnedError):
        require_section_gate(workspace, "demo", "01", params)

    payload["approved"] = True
    payload["duration_ms"] = 5 * 60 * 1000
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(BurnedError):
        require_section_gate(workspace, "demo", "01", params, full_duration_ms=40 * 60 * 1000)


def test_clean_command_encodes_documented_settings(workspace: Path, monkeypatch) -> None:
    monkeypatch.setattr(media, "require_tool", lambda *a, **k: "ffmpeg")
    params = BurnedParams("c" * 64, 1920, 1080, (100, 900, 1700, 120), crf=17, preset="medium")
    command = clean_command(
        workspace,
        workspace / "source.mkv",
        workspace / "target.ass",
        workspace / "out.mkv",
        params,
        language="es",
        title="Demo",
    )
    text = " ".join(command)
    assert "-vf" in command and "delogo=" in text
    assert "-crf 17" in text
    assert "-preset medium" in text
    assert "-c:a copy" in text
    assert "language=es" in text


def test_opaque_command_burns_subtitles_and_masks(workspace: Path, monkeypatch) -> None:
    monkeypatch.setattr(media, "require_tool", lambda *a, **k: "ffmpeg")
    params = BurnedParams("d" * 64, 1920, 1080, (100, 900, 1700, 120))
    command = opaque_command(
        workspace,
        workspace / "source.mkv",
        workspace / "target.ass",
        workspace / "out.mp4",
        params,
        crf=18,
        preset="veryfast",
    )
    text = " ".join(command)
    assert "drawbox=" in text
    assert "ass=" in text
    assert "-sn" in command


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    from vts.init import init_workspace

    ws = init_workspace(tmp_path / "ws", name="Burned WS", target="es", sources=["auto"])
    return ws
