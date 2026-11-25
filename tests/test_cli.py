from __future__ import annotations

import json
from pathlib import Path

import yaml

from vts.cli import main


def test_init_then_doctor(monkeypatch, tmp_path: Path, capsys) -> None:
    workspace = tmp_path / "ws"

    assert main(["init", str(workspace), "--name", "Demo", "--target", "es"]) == 0
    assert (workspace / ".vts" / "config.yaml").is_file()
    assert (workspace / "series").is_dir()
    assert (workspace / ".gitignore").is_file()

    assert main(["doctor", str(workspace)]) == 0
    output = capsys.readouterr()
    assert "workspace:" in output.out


def test_init_twice_fails_without_force(tmp_path: Path, capsys) -> None:
    workspace = tmp_path / "ws"
    assert main(["init", str(workspace)]) == 0
    assert main(["init", str(workspace)]) == 1
    assert "already initialized" in capsys.readouterr().err


def test_doctor_reports_missing_explicit_tool(tmp_path: Path, capsys) -> None:
    workspace = tmp_path / "ws"
    assert main(["init", str(workspace)]) == 0

    config_path = workspace / ".vts" / "config.yaml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    config["tools"]["ffmpeg"] = str(tmp_path / "does-not-exist" / "ffmpeg.exe")
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")

    assert main(["doctor", str(workspace)]) == 1
    assert "tools.ffmpeg" in capsys.readouterr().err


def test_doctor_json_is_machine_readable(tmp_path: Path, capsys) -> None:
    workspace = tmp_path / "ws"
    assert main(["init", str(workspace)]) == 0
    capsys.readouterr()

    assert main(["doctor", str(workspace), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert "problems" in payload


def test_validate_outside_workspace_fails(tmp_path: Path, capsys) -> None:
    assert main(["validate", str(tmp_path)]) == 1
    assert "no workspace found" in capsys.readouterr().err
