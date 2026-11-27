from __future__ import annotations

import subprocess
from pathlib import Path

from vts.init import init_workspace
from vts.link import link_skills
from vts.qa import run_qa
from vts.series import repo_root
from vts.validate import validate_workspace

REPO = Path(__file__).resolve().parents[1]
EXAMPLE = REPO / "examples" / "demo-workspace"


def test_example_workspace_validates() -> None:
    report = validate_workspace(EXAMPLE)
    assert report.ok, [problem.format() for problem in report.errors]


def test_example_workspace_passes_the_gate_with_pending_render() -> None:
    result = run_qa(EXAMPLE, "demo")
    assert result.exit_code == 0, [finding.message for finding in result.defects]
    assert any(finding.check == "render" and finding.severity == "pending" for finding in result.findings)


def test_example_ships_no_media() -> None:
    media_suffixes = {".mkv", ".mp4", ".avi", ".mov", ".webm", ".wav", ".flac"}
    found = [
        path
        for path in EXAMPLE.rglob("*")
        if path.is_file() and path.suffix.casefold() in media_suffixes
    ]
    assert found == []


def test_link_skills_copies_and_is_idempotent(tmp_path: Path) -> None:
    workspace = init_workspace(tmp_path / "ws", name="Link WS")
    actions = link_skills(workspace, mode="copy")
    names = {action.name for action in actions}
    assert {"subtitle-qa", "subtitle-sourcing", "subtitle-translation"} <= names
    assert all(action.action == "copied" for action in actions)
    assert (workspace / ".opencode" / "skills" / "subtitle-qa" / "SKILL.md").is_file()

    second = link_skills(workspace, mode="copy")
    assert all(action.action == "skipped" for action in second)

    forced = link_skills(workspace, mode="copy", force=True)
    assert all(action.action == "replaced" for action in forced)


def test_all_shared_skills_have_front_matter() -> None:
    skills = sorted(path for path in (REPO / "skills").iterdir() if path.is_dir())
    assert skills
    for skill in skills:
        text = (skill / "SKILL.md").read_text(encoding="utf-8")
        assert text.startswith("---\n"), skill.name
        assert f"name: {skill.name}" in text
        assert "description:" in text


def test_distribution_docs_exist() -> None:
    assert (REPO / "README.md").read_text(encoding="utf-8").strip()
    for name in ("installation.md", "language-packs.md", "versioning.md"):
        assert (REPO / "docs" / name).is_file(), name


def test_aspec_is_not_published() -> None:
    completed = subprocess.run(
        ["git", "check-ignore", "--no-index", "aspec/"],
        cwd=repo_root(),
        capture_output=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr.decode("utf-8", errors="replace")
