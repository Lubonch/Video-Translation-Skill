"""Install shared skills into a runtime skills directory."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .series import repo_root, runtime_skills_dir


class LinkError(Exception):
    """Raised when skills cannot be copied or linked."""


@dataclass
class LinkAction:
    name: str
    source: Path
    destination: Path
    action: str  # copied | linked | skipped | replaced
    detail: str = ""

    def as_dict(self) -> dict[str, str]:
        return {
            "name": self.name,
            "source": str(self.source),
            "destination": str(self.destination),
            "action": self.action,
            "detail": self.detail,
        }


def _skill_directories(source: Path) -> list[Path]:
    if not source.is_dir():
        raise LinkError(f"skills directory not found: {source}")
    return sorted(
        path
        for path in source.iterdir()
        if path.is_dir() and (path / "SKILL.md").is_file()
    )


def _link_directory(source: Path, destination: Path) -> None:
    try:
        os.symlink(source, destination, target_is_directory=True)
        return
    except OSError as exc:
        if sys.platform != "win32":
            raise LinkError(f"cannot link {destination}: {exc}") from exc
    result = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(destination), str(source)],
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise LinkError(
            "cannot create a directory link on Windows; rerun with --mode copy "
            f"({result.stderr.decode('utf-8', errors='replace').strip()})"
        )


def link_skills(
    workspace: Path,
    *,
    source: str | Path | None = None,
    mode: str = "copy",
    force: bool = False,
) -> list[LinkAction]:
    if mode not in ("copy", "link"):
        raise LinkError(f"unknown mode {mode!r}; expected 'copy' or 'link'")
    source_dir = Path(source).expanduser().resolve() if source else repo_root() / "skills"
    destination_dir = runtime_skills_dir(workspace)
    destination_dir.mkdir(parents=True, exist_ok=True)
    actions: list[LinkAction] = []

    for skill in _skill_directories(source_dir):
        destination = destination_dir / skill.name
        if destination.exists() or destination.is_symlink():
            if not force:
                actions.append(
                    LinkAction(skill.name, skill, destination, "skipped", "use --force to replace")
                )
                continue
            if destination.is_symlink():
                destination.unlink()
            else:
                shutil.rmtree(destination)
            action = "replaced"
        else:
            action = "linked" if mode == "link" else "copied"

        if mode == "link":
            _link_directory(skill, destination)
        else:
            shutil.copytree(skill, destination, dirs_exist_ok=True)
        actions.append(LinkAction(skill.name, skill, destination, action))
    return actions


__all__ = ["LinkAction", "LinkError", "link_skills"]
