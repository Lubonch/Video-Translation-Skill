"""Environment and workspace checks for `vts doctor`."""

from __future__ import annotations

import platform
import shutil
import sys
from pathlib import Path

from .util import LoadError, Report, load_yaml
from .validate import repo_languages_dir, validate_workspace


def _config_tool_path(workspace: Path, name: str) -> str | None:
    config_path = workspace / ".vts" / "config.yaml"
    if not config_path.is_file():
        return None
    try:
        config = load_yaml(config_path)
    except LoadError:
        return None
    tools = config.get("tools") if isinstance(config, dict) else None
    value = tools.get(name) if isinstance(tools, dict) else None
    if isinstance(value, str) and value.strip() and value.strip().lower() != "auto":
        return value.strip()
    return None


def _portable_candidates(workspace: Path, name: str) -> list[Path]:
    roots = [workspace]
    repo_root = Path(__file__).resolve().parents[2]
    if repo_root != workspace:
        roots.append(repo_root)
    patterns = (f"ffmpeg-*/bin/{name}.exe", f"ffmpeg-*/bin/{name}")
    found: list[Path] = []
    for root in roots:
        for pattern in patterns:
            found.extend(sorted(root.glob(pattern)))
    return found


def find_tool(workspace: Path, name: str) -> tuple[str | None, str]:
    """Resolve ffmpeg/ffprobe. Returns (path, source)."""

    explicit = _config_tool_path(workspace, name)
    if explicit:
        path = Path(explicit).expanduser()
        if path.is_file():
            return str(path), "config"
        return None, "config path not found"

    on_path = shutil.which(name)
    if on_path:
        return on_path, "PATH"

    for candidate in _portable_candidates(workspace, name):
        if candidate.is_file():
            return str(candidate), "portable"

    return None, "not found"


def run_doctor(workspace: Path, *, check_tools: bool = True) -> Report:
    report = validate_workspace(workspace)
    workspace = workspace.resolve()

    if sys.version_info < (3, 10):
        report.error("python", "version", f"Python 3.10+ required, found {platform.python_version()}")

    if check_tools:
        for name in ("ffmpeg", "ffprobe"):
            path, source = find_tool(workspace, name)
            if path:
                continue
            if source.startswith("config"):
                report.error(workspace / ".vts" / "config.yaml", f"tools.{name}", source)
            else:
                report.warning(workspace, f"tools.{name}", "not found; required from Phase 2 onward")

    skills_dir = Path(__file__).resolve().parents[2] / "skills"
    if not skills_dir.is_dir():
        report.warning(skills_dir, "", "shared skills directory not found")

    languages_dir = repo_languages_dir()
    if languages_dir is None and not (workspace / ".vts" / "languages").is_dir():
        report.warning(workspace, ".vts/languages", "no language pack source found")

    linked = workspace / ".opencode" / "skills"
    if not linked.is_dir():
        report.warning(linked, "", "runtime skills not installed; run 'vts link-skills' (optional)")

    return report
