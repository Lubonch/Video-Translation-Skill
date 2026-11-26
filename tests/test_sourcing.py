from __future__ import annotations

import json
from pathlib import Path

import pytest

from vts.init import init_workspace
from vts.series import add_series
from vts.sourcing import resolve_source

ENGLISH = """1
00:00:08,000 --> 00:00:10,000
The KAIJU is coming and we have to run now.

2
00:00:10,500 --> 00:00:12,000
You are not going to stop it alone.

3
00:00:13,000 --> 00:00:14,500
This is the only way out of here.
"""

REFERENCE = """1
00:00:10,000 --> 00:00:12,000
The KAIJU is coming and we have to run now.

2
00:00:12,500 --> 00:00:14,000
You are not going to stop it alone.

3
00:00:15,000 --> 00:00:16,500
This is the only way out of here.
"""

UNRELATED = """1
00:00:01,000 --> 00:00:02,000
Completely different words with no shared vocabulary at all.
"""


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    ws = init_workspace(tmp_path / "ws", name="Sourcing WS", target="es", sources=["auto"])
    add_series(ws, "demo", name="Demo Series", target="es", sources=["auto"])
    return ws


def test_local_subtitle_is_used_as_is(workspace: Path) -> None:
    source = workspace / "series" / "demo" / "Subtitulos" / "Originales" / "01.srt"
    source.write_text(ENGLISH, encoding="utf-8")

    result = resolve_source(workspace, "demo", "01")

    assert result.kind == "local"
    assert result.path == source
    assert result.language == "en"
    assert not result.discarded
    payload = json.loads(result.evidence_path.read_text(encoding="utf-8"))
    record = payload["records"][0]
    assert record["kind"] == "local"
    assert record["sha256"]
    assert payload["schema"] == 1


def test_external_subtitle_is_retimed_and_imported(workspace: Path, tmp_path: Path) -> None:
    external = tmp_path / "external.srt"
    external.write_text(ENGLISH, encoding="utf-8")
    reference = tmp_path / "reference.srt"
    reference.write_text(REFERENCE, encoding="utf-8")

    result = resolve_source(
        workspace,
        "demo",
        "01",
        external=external,
        reference=reference,
        release="Demo.Release.1080p",
        url="https://example.invalid/subtitle",
    )

    assert result.kind == "external"
    assert result.language == "en"
    assert result.path is not None and result.path.is_file()
    assert result.path.name == "01.en.srt"
    assert result.report["retime_report"]

    evidence = json.loads(result.evidence_path.read_text(encoding="utf-8"))
    record = evidence["records"][0]
    assert record["release"] == "Demo.Release.1080p"
    assert record["url"] == "https://example.invalid/subtitle"
    assert record["retime"]["accepted"] is True
    assert record["placement"].endswith("01.en.srt")


def test_external_subtitle_without_alignment_is_discarded(workspace: Path, tmp_path: Path) -> None:
    external = tmp_path / "external.srt"
    external.write_text(UNRELATED, encoding="utf-8")
    reference = tmp_path / "reference.srt"
    reference.write_text(REFERENCE, encoding="utf-8")

    result = resolve_source(workspace, "demo", "01", external=external, reference=reference)

    assert result.kind == "none"
    assert result.discarded
    assert result.path is None
    assert "glossary" in result.records[0].reason
    assert not (workspace / "series" / "demo" / "Subtitulos" / "Originales" / "01.en.srt").exists()


def test_external_without_reference_is_discarded(workspace: Path, tmp_path: Path) -> None:
    external = tmp_path / "external.srt"
    external.write_text(ENGLISH, encoding="utf-8")

    result = resolve_source(workspace, "demo", "01", external=external)

    assert result.kind == "none"
    assert result.discarded
    assert "no reference track" in result.records[0].reason


def test_missing_material_is_reported(workspace: Path) -> None:
    result = resolve_source(workspace, "demo", "99")
    assert result.kind == "none"
    assert result.path is None
    assert any("no subtitle found" in warning for warning in result.report["warnings"])
