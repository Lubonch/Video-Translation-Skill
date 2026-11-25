"""Series scaffolding and lookup."""

from __future__ import annotations

import copy
from pathlib import Path

from .util import SLUG_RE, LoadError, dump_yaml, load_yaml
from .validate import DELIVERY_FORMATS, discover_language_packs

DEFAULT_MANIFEST = {
    "schema": 1,
    "code": "",
    "name": "",
    "languages": {"source": ["auto"], "target": "es"},
    "paths": {
        "original": "Original",
        "sub_source": "Subtitulos/Originales",
        "sub_target": "Subtitulos/Generados",
        "deliveries": "Generados",
        "context": "contexto",
    },
    "delivery": {
        "format": "mkv-softsub",
        "subtitle_name": "{key}_target.ass",
        "video_name": "{key}.mkv",
    },
    "keys": {"rules": [{"regex": "^([0-9]+)", "pad": 2}], "map": {}},
    "qa": {"guide": "characters", "waivers": "Subtitulos/audit-waivers.txt"},
    "registry": "generated.md",
    "status": "active",
}

REGISTRY_MINIMAL = "# {name}\n\n## Entregables\n\n## Diferidos\n\n## Duplicados\n\n## No entregable\n"


class SeriesError(Exception):
    """Raised for series-level failures."""


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def repo_templates_dir() -> Path:
    return repo_root() / "templates"


def load_workspace_config(workspace: Path) -> dict:
    path = workspace / ".vts" / "config.yaml"
    if not path.is_file():
        raise SeriesError(f"workspace config not found at {path}; run 'vts init'")
    try:
        config = load_yaml(path)
    except LoadError as exc:
        raise SeriesError(str(exc)) from exc
    if not isinstance(config, dict):
        raise SeriesError(f"{path} is not a valid workspace config")
    return config


def runtime_skills_dir(workspace: Path) -> Path:
    config = load_workspace_config(workspace)
    runtime = config.get("runtime") if isinstance(config.get("runtime"), dict) else {}
    relative = runtime.get("skills_dir") or ".opencode/skills"
    candidate = Path(str(relative)).expanduser()
    return candidate if candidate.is_absolute() else workspace / candidate


def series_dir(workspace: Path, code: str) -> Path:
    return workspace / "series" / code


def load_series(workspace: Path, code: str) -> tuple[Path, dict]:
    if not SLUG_RE.match(code):
        raise SeriesError(f"invalid series code {code!r}")
    directory = series_dir(workspace, code)
    manifest_path = directory / "series.yaml"
    if not manifest_path.is_file():
        raise SeriesError(f"series {code!r} not found at {manifest_path}")
    try:
        manifest = load_yaml(manifest_path)
    except LoadError as exc:
        raise SeriesError(str(exc)) from exc
    if not isinstance(manifest, dict):
        raise SeriesError(f"{manifest_path} is not a valid manifest")
    return directory, manifest


def _load_template() -> dict:
    path = repo_templates_dir() / "series.yaml"
    if path.is_file():
        try:
            payload = load_yaml(path)
        except LoadError:
            payload = None
        if isinstance(payload, dict):
            return payload
    return copy.deepcopy(DEFAULT_MANIFEST)


def add_series(
    workspace: Path,
    code: str,
    *,
    name: str | None = None,
    target: str | None = None,
    sources: list[str] | None = None,
    delivery_format: str | None = None,
) -> Path:
    if not SLUG_RE.match(code):
        raise SeriesError(f"invalid series code {code!r}; expected {SLUG_RE.pattern}")

    directory = series_dir(workspace, code)
    if directory.exists():
        raise SeriesError(f"series {code!r} already exists at {directory}")

    config = load_workspace_config(workspace)
    defaults = config.get("defaults") if isinstance(config.get("defaults"), dict) else {}
    resolved_target = target or str(defaults.get("target_language") or "es")
    resolved_sources = sources or list(defaults.get("source_languages") or ["auto"])
    resolved_delivery = delivery_format or "mkv-softsub"
    if resolved_delivery not in DELIVERY_FORMATS:
        raise SeriesError(f"unknown delivery format {resolved_delivery!r}")

    packs, _ = discover_language_packs(workspace)
    if packs and resolved_target not in packs:
        raise SeriesError(f"no language pack for target {resolved_target!r}")
    for source in resolved_sources:
        if source != "auto" and packs and source not in packs:
            raise SeriesError(f"no language pack for source {source!r}")

    manifest = _load_template()
    manifest["code"] = code
    manifest["name"] = name or code
    manifest["languages"] = {"source": resolved_sources, "target": resolved_target}
    manifest.setdefault("delivery", {})
    manifest["delivery"]["format"] = resolved_delivery
    manifest["delivery"]["subtitle_name"] = f"{{key}}_{resolved_target}.ass"
    manifest["delivery"]["video_name"] = "{key}.mkv"
    manifest["registry"] = "generated.md"
    manifest["status"] = "active"

    directory.mkdir(parents=True, exist_ok=False)
    paths = manifest.get("paths") if isinstance(manifest.get("paths"), dict) else DEFAULT_MANIFEST["paths"]
    for relative in paths.values():
        if isinstance(relative, str) and relative.strip():
            (directory / relative).mkdir(parents=True, exist_ok=True)

    dump_yaml(manifest, directory / "series.yaml")

    from .ledger import save_ledger

    for kind in ("glossary", "characters"):
        save_ledger(directory, kind, {"schema": 1, "series": code, "entries": []})

    registry_template = repo_templates_dir() / "generated.md"
    if registry_template.is_file():
        text = registry_template.read_text(encoding="utf-8")
        text = text.replace("# <Series Name>", f"# {manifest['name']}")
    else:
        text = REGISTRY_MINIMAL.replace("{name}", str(manifest["name"]))
    (directory / "generated.md").write_text(text, encoding="utf-8", newline="\n")

    from .skill import render_skill

    render_skill(workspace, code, force=True)
    return directory
