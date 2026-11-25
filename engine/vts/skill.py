"""Deterministic per-series skill rendering from the shared template."""

from __future__ import annotations

from pathlib import Path

from .series import SeriesError, load_series, repo_templates_dir, runtime_skills_dir


def _source_label(manifest: dict) -> str:
    languages = manifest.get("languages") if isinstance(manifest.get("languages"), dict) else {}
    sources = languages.get("source") if isinstance(languages.get("source"), list) else ["auto"]
    return ", ".join(str(item) for item in sources) or "auto"


def render_skill(workspace: Path, code: str, *, force: bool = False, exceptions: str | None = None) -> Path:
    directory, manifest = load_series(workspace, code)
    template_path = repo_templates_dir() / "series-skill" / "SKILL.md"
    if not template_path.is_file():
        raise SeriesError(f"skill template not found at {template_path}")

    delivery = manifest.get("delivery") if isinstance(manifest.get("delivery"), dict) else {}
    languages = manifest.get("languages") if isinstance(manifest.get("languages"), dict) else {}

    replacements = {
        "{{code}}": code,
        "{{name}}": str(manifest.get("name") or code),
        "{{source}}": _source_label(manifest),
        "{{target}}": str(languages.get("target") or ""),
        "{{delivery}}": str(delivery.get("format") or "mkv-softsub"),
        "{{subtitle_name}}": str(delivery.get("subtitle_name") or ""),
        "{{video_name}}": str(delivery.get("video_name") or ""),
        "{{exceptions}}": (exceptions or "- None.").strip(),
    }

    content = template_path.read_text(encoding="utf-8")
    for token, value in replacements.items():
        content = content.replace(token, value)

    destination = runtime_skills_dir(workspace) / f"{code}-translation" / "SKILL.md"
    if destination.exists() and not force:
        raise SeriesError(f"skill already exists at {destination}; use --force to regenerate")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8", newline="\n")
    return destination
