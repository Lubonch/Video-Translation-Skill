"""Render verified deliverables: MKV softsub by default, hardsub only on request."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import media
from .registry import register_delivery, root_aggregate_path, write_root_aggregate
from .series import load_series
from .sourcing import find_video, series_paths, subtitle_files
from .subtitles import (
    dump_document,
    load_document,
    plan_style_scale,
    scale_ass_styles,
)
from .validate import DELIVERY_FORMATS


class RenderError(Exception):
    """Raised when a delivery cannot be rendered or verified."""


@dataclass
class RenderResult:
    output: Path
    format: str
    video: Path
    subtitle: Path
    command: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    verification: list[str] = field(default_factory=list)
    registered: bool = False
    registry: Path | None = None
    aggregate: Path | None = None
    dry_run: bool = False

    @property
    def verified(self) -> bool:
        return not self.verification

    def as_dict(self) -> dict[str, Any]:
        return {
            "output": str(self.output),
            "format": self.format,
            "video": str(self.video),
            "subtitle": str(self.subtitle),
            "command": self.command,
            "warnings": self.warnings,
            "verification_problems": self.verification,
            "verified": self.verified,
            "registered": self.registered,
            "registry": str(self.registry) if self.registry else None,
            "aggregate": str(self.aggregate) if self.aggregate else None,
            "dry_run": self.dry_run,
        }


def render_target_subtitle(series_directory: Path, manifest: dict, key: str) -> Path:
    paths = series_paths(series_directory, manifest)
    delivery = manifest.get("delivery") if isinstance(manifest.get("delivery"), dict) else {}
    template = str(delivery.get("subtitle_name") or "{key}.ass")
    try:
        name = template.format(key=key)
    except (KeyError, IndexError, ValueError) as exc:
        raise RenderError(f"invalid delivery.subtitle_name template {template!r}: {exc}") from exc
    candidate = paths["sub_target"] / name
    if candidate.is_file():
        return candidate
    fallback = [
        path
        for path in subtitle_files(paths["sub_target"], manifest, key)
        if path.suffix.casefold() in (".ass", ".ssa")
    ] or subtitle_files(paths["sub_target"], manifest, key)
    if fallback:
        return fallback[0]
    raise RenderError(
        f"target subtitle for {key!r} not found at {candidate}; translate it before rendering"
    )


def _delivery_name(manifest: dict, key: str, fmt: str) -> str:
    delivery = manifest.get("delivery") if isinstance(manifest.get("delivery"), dict) else {}
    template = str(delivery.get("video_name") or "{key}.mkv")
    try:
        name = template.format(key=key)
    except (KeyError, IndexError, ValueError) as exc:
        raise RenderError(f"invalid delivery.video_name template {template!r}: {exc}") from exc
    wanted = ".mkv" if fmt in ("mkv-softsub", "mkv-softsub-clean") else ".mp4"
    if Path(name).suffix.casefold() != wanted:
        name = str(Path(name).with_suffix(wanted))
    return name


def _delivery_settings(manifest: dict, fmt: str) -> dict[str, Any]:
    delivery = manifest.get("delivery") if isinstance(manifest.get("delivery"), dict) else {}
    key = {
        "mp4-hardsub": "hardsub",
        "mkv-softsub-clean": "clean",
        "mp4-hardsub-opaque": "opaque",
    }.get(fmt)
    settings = delivery.get(key) if key and isinstance(delivery.get(key), dict) else {}
    return {
        "crf": int(settings.get("crf") or 18),
        "preset": str(settings.get("preset") or "veryfast"),
        "box": settings.get("box"),
    }


def prepare_filter_subtitle(
    workspace: Path,
    subtitle: Path,
    *,
    video_height: int | None,
    temp_dir: Path,
) -> tuple[Path, list[str]]:
    warnings: list[str] = []
    copy = media.sanitized_copy(subtitle, temp_dir)
    if copy.suffix.casefold() not in (".ass", ".ssa"):
        return copy, warnings
    try:
        document = load_document(copy)
    except Exception as exc:  # noqa: BLE001 - fall back to the original copy
        warnings.append(f"could not inspect ASS styles: {exc}")
        return copy, warnings
    factor = plan_style_scale(video_height, document.style_font_sizes())
    if abs(factor - 1.0) < 0.001:
        return copy, warnings
    warnings.append(
        f"scaled ASS styles by {factor:.2f} for a {video_height}px source instead of applying 1080p sizes"
    )
    scaled = scale_ass_styles(document, factor)
    destination = copy.with_name(f"{copy.stem}-scaled{copy.suffix}")
    dump_document(scaled, destination)
    return destination, warnings


def render_episode(
    workspace: Path,
    code: str,
    key: str,
    *,
    subtitle: str | Path | None = None,
    fmt: str | None = None,
    force: bool = False,
    register: bool = True,
    dry_run: bool = False,
) -> RenderResult:
    series_directory, manifest = load_series(workspace, code)
    paths = series_paths(series_directory, manifest)
    delivery = manifest.get("delivery") if isinstance(manifest.get("delivery"), dict) else {}
    selected_format = fmt or str(delivery.get("format") or "mkv-softsub")
    if selected_format not in DELIVERY_FORMATS:
        raise RenderError(f"unknown delivery format {selected_format!r}")

    video = find_video(paths["original"], manifest, key)
    if video is None:
        raise RenderError(f"source video for {key!r} not found in {paths['original']}")
    target_subtitle = (
        Path(subtitle).expanduser().resolve()
        if subtitle is not None
        else render_target_subtitle(series_directory, manifest, key)
    )
    if not target_subtitle.is_file():
        raise RenderError(f"target subtitle not found: {target_subtitle}")

    output = paths["deliveries"] / _delivery_name(manifest, key, selected_format)
    if output.exists() and not force:
        raise RenderError(f"delivery already exists at {output}; use --force to re-render")
    output.parent.mkdir(parents=True, exist_ok=True)
    settings = _delivery_settings(manifest, selected_format)
    warnings: list[str] = []

    if selected_format in ("mkv-softsub-clean", "mp4-hardsub-opaque"):
        from . import burned

        if selected_format == "mkv-softsub-clean":
            burned_result = burned.render_clean_delivery(
                workspace,
                code,
                key,
                video=video,
                subtitle=target_subtitle,
                output=output,
                force=force,
                dry_run=dry_run,
            )
            command = burned_result.command
            warnings.extend(burned_result.warnings)
            verification = burned_result.verification
        else:
            burned_result = burned.render_opaque_delivery(
                workspace,
                code,
                key,
                video=video,
                subtitle=target_subtitle,
                output=output,
                settings=settings,
                force=force,
                dry_run=dry_run,
            )
            command = burned_result.command
            warnings.extend(burned_result.warnings)
            verification = burned_result.verification
        return _finish(
            workspace,
            series_directory,
            manifest,
            output,
            selected_format,
            video,
            target_subtitle,
            command,
            warnings,
            verification,
            register,
            dry_run,
        )

    if selected_format == "mkv-softsub":
        command = media.softsub_command(
            workspace,
            video,
            target_subtitle,
            output,
            language=str((manifest.get("languages") or {}).get("target") or "und"),
            title=f"{manifest.get('name') or code} — {key}",
        )
        if not dry_run:
            media.run(command, cwd=workspace)
            ok, problems = media.verify_softsub(
                workspace,
                output,
                str((manifest.get("languages") or {}).get("target") or "und"),
            )
        else:
            ok, problems = True, []
    else:
        try:
            info = media.probe(workspace, video)
            height = media.video_size(info)[1]
            source_duration = media.duration_ms(info)
        except media.MediaError as exc:
            if not dry_run:
                raise RenderError(str(exc)) from exc
            height, source_duration = None, None
        temp_dir = media.temporary_dir(workspace)
        filter_subtitle, scale_warnings = prepare_filter_subtitle(
            workspace,
            target_subtitle,
            video_height=height,
            temp_dir=temp_dir,
        )
        warnings.extend(scale_warnings)
        command = media.hardsub_command(
            workspace,
            video,
            filter_subtitle,
            output,
            crf=settings["crf"],
            preset=settings["preset"],
        )
        if not dry_run:
            media.run(command, cwd=workspace)
            ok, problems = media.verify_hardsub(
                workspace,
                output,
                source_duration_ms=source_duration,
            )
        else:
            _ok, problems = True, []

    return _finish(
        workspace,
        series_directory,
        manifest,
        output,
        selected_format,
        video,
        target_subtitle,
        command,
        warnings,
        problems,
        register,
        dry_run,
    )


def _finish(
    workspace: Path,
    series_directory: Path,
    manifest: dict,
    output: Path,
    selected_format: str,
    video: Path,
    subtitle: Path,
    command: list[str],
    warnings: list[str],
    verification: list[str],
    register: bool,
    dry_run: bool,
) -> RenderResult:
    if verification:
        raise RenderError(
            f"delivery verification failed for {output.name}: " + "; ".join(verification)
        )
    result = RenderResult(
        output=output,
        format=selected_format,
        video=video,
        subtitle=subtitle,
        command=command,
        warnings=warnings,
        verification=verification,
        dry_run=dry_run,
    )
    if dry_run:
        return result
    if not register:
        return result
    manifest_registry = manifest.get("registry") or "generated.md"
    registry_path = Path(str(manifest_registry))
    if not registry_path.is_absolute():
        registry_path = series_directory / registry_path
    register_delivery(
        registry_path,
        name=output.name,
        subtitle_path=subtitle,
        verified_file=output,
    )
    result.registered = True
    result.registry = registry_path
    try:
        result.aggregate = write_root_aggregate(workspace)
    except OSError:
        result.aggregate = None
    if result.aggregate is None and root_aggregate_path(workspace).parent.exists():
        warnings.append("root aggregate could not be written")
    return result


__all__ = [
    "RenderError",
    "RenderResult",
    "prepare_filter_subtitle",
    "render_episode",
    "render_target_subtitle",
]
