"""Workspace scaffolding for `vts init`."""

from __future__ import annotations

from pathlib import Path

from .util import dump_yaml

WORKSPACE_GITIGNORE = """\
# Media files
*.mkv
*.mp4
*.avi
*.mov
*.webm

# Scratch and caches
series/*/temp/
.vts/cache/
*.log

# Python
__pycache__/
*.py[cod]
.venv/
"""


class InitError(Exception):
    """Raised when a workspace cannot be initialized."""


def default_config(workspace: Path, *, name: str, target: str, sources: list[str]) -> dict:
    return {
        "schema": 1,
        "workspace": {"name": name},
        "defaults": {
            "target_language": target,
            "source_languages": sources,
        },
        "tools": {
            "ffmpeg": "auto",
            "ffprobe": "auto",
        },
        "runtime": {
            "skills_dir": ".opencode/skills",
        },
    }


def init_workspace(
    directory: str | Path,
    *,
    name: str | None = None,
    target: str = "es",
    sources: list[str] | None = None,
    force: bool = False,
) -> Path:
    workspace = Path(directory).expanduser().resolve()
    config_path = workspace / ".vts" / "config.yaml"

    if config_path.exists() and not force:
        raise InitError(f"workspace already initialized at {workspace} (use --force to overwrite config)")

    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / ".vts" / "evidence").mkdir(parents=True, exist_ok=True)
    (workspace / "series").mkdir(parents=True, exist_ok=True)

    payload = default_config(
        workspace,
        name=name or workspace.name,
        target=target,
        sources=sources or ["auto"],
    )
    dump_yaml(payload, config_path)

    gitignore = workspace / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text(WORKSPACE_GITIGNORE, encoding="utf-8", newline="\n")

    return workspace
