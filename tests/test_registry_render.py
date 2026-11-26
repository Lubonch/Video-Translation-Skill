from __future__ import annotations

from pathlib import Path

import pytest

from vts import media, render as render_module
from vts.init import init_workspace
from vts.registry import (
    aggregate_counts,
    build_root_aggregate,
    fingerprint,
    load_registry,
    register_delivery,
    save_registry,
    write_root_aggregate,
)
from vts.render import render_episode
from vts.series import add_series


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    ws = init_workspace(tmp_path / "ws", name="Render WS", target="es", sources=["auto"])
    add_series(ws, "demo", name="Demo Series", target="es", sources=["auto"])
    return ws


def test_registry_entry_has_fingerprint_and_no_duplicates(workspace: Path) -> None:
    series = workspace / "series" / "demo"
    output = series / "Generados" / "01.mkv"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(b"video")
    subtitle = series / "Subtitulos" / "Generados" / "01_es.ass"
    subtitle.write_text("subtitle body", encoding="utf-8")
    registry_path = series / "generated.md"

    first = register_delivery(registry_path, name="01.mkv", subtitle_path=subtitle, verified_file=output)
    assert first.fingerprint == fingerprint(subtitle)
    assert len(first.fingerprint) == 8

    subtitle.write_text("subtitle body changed", encoding="utf-8")
    second = register_delivery(registry_path, name="01.mkv", subtitle_path=subtitle, verified_file=output)
    registry = load_registry(registry_path)
    assert len(registry.deliverables()) == 1
    assert second.fingerprint != first.fingerprint


def test_registry_rejects_missing_output(workspace: Path) -> None:
    series = workspace / "series" / "demo"
    subtitle = series / "Subtitulos" / "Generados" / "01_es.ass"
    subtitle.write_text("body", encoding="utf-8")
    with pytest.raises(Exception):
        register_delivery(
            series / "generated.md",
            name="01.mkv",
            subtitle_path=subtitle,
            verified_file=series / "Generados" / "missing.mkv",
        )


def test_root_aggregate_sums_series_entries(workspace: Path) -> None:
    series = workspace / "series" / "demo"
    output = series / "Generados" / "01.mkv"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(b"video")
    subtitle = series / "Subtitulos" / "Generados" / "01_es.ass"
    subtitle.write_text("body", encoding="utf-8")
    register_delivery(
        series / "generated.md",
        name="01.mkv",
        subtitle_path=subtitle,
        verified_file=output,
    )

    write_root_aggregate(workspace)
    root_entries, series_entries = aggregate_counts(workspace)
    assert root_entries == 1
    assert series_entries == 1
    text = (workspace / "generated.md").read_text(encoding="utf-8")
    assert "[demo] 01.mkv" in text


def test_aggregate_preserves_typed_sections(workspace: Path) -> None:
    series = workspace / "series" / "demo"
    registry = load_registry(series / "generated.md")
    registry.sections["Diferidos"].append("- 99 — deferred for licensing")
    registry.sections["No entregable"].append("- 98 — source video missing")
    save_registry(registry)

    text = build_root_aggregate(workspace)
    assert "## Diferidos" in text
    assert "[demo] 99 — deferred for licensing" in text
    assert "[demo] 98 — source video missing" in text


def test_render_softsub_registers_and_aggregates(workspace: Path, monkeypatch) -> None:
    series = workspace / "series" / "demo"
    video = series / "Original" / "01.mkv"
    video.write_bytes(b"video")
    subtitle = series / "Subtitulos" / "Generados" / "01_es.ass"
    subtitle.write_text("[Script Info]\n", encoding="utf-8")

    commands: list[list[str]] = []

    def fake_command(*_args, **_kwargs):
        return ["ffmpeg", "-y", str(series / "Generados" / "01.mkv")]

    def fake_run(command, cwd=None):
        commands.append(command)
        output = Path(command[-1])
        output.write_bytes(b"rendered")

    monkeypatch.setattr(media, "softsub_command", fake_command)
    monkeypatch.setattr(media, "run", fake_run)
    monkeypatch.setattr(media, "verify_softsub", lambda *a, **k: (True, []))

    result = render_episode(workspace, "demo", "01")

    assert result.output.is_file()
    assert result.verified
    assert result.registered
    assert commands
    registry = load_registry(series / "generated.md")
    assert [entry.name for entry in registry.deliverables()] == ["01.mkv"]
    assert registry.deliverables()[0].fingerprint
    assert (workspace / "generated.md").is_file()


def test_render_refuses_unverified_delivery(workspace: Path, monkeypatch) -> None:
    series = workspace / "series" / "demo"
    (series / "Original" / "01.mkv").write_bytes(b"video")
    (series / "Subtitulos" / "Generados" / "01_es.ass").write_text("[Script Info]\n", encoding="utf-8")

    monkeypatch.setattr(media, "softsub_command", lambda *a, **k: ["ffmpeg"])
    monkeypatch.setattr(media, "run", lambda *a, **k: None)
    monkeypatch.setattr(media, "verify_softsub", lambda *a, **k: (False, ["no subtitle track"]))

    with pytest.raises(render_module.RenderError):
        render_episode(workspace, "demo", "01")
    assert not load_registry(series / "generated.md").deliverables()


def test_render_requires_target_subtitle(workspace: Path) -> None:
    series = workspace / "series" / "demo"
    (series / "Original" / "01.mkv").write_bytes(b"video")
    with pytest.raises(render_module.RenderError):
        render_episode(workspace, "demo", "01")
