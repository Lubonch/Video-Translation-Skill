"""Command line entry point for the vts toolkit."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, burned
from .burned import BurnedError
from .context import (
    ContextError,
    confirm_character,
    confirm_term,
    extract_context,
    reject_entry,
)
from .doctor import find_tool, run_doctor
from .init import InitError, init_workspace
from .ledger import LedgerError
from .link import LinkError, link_skills
from .media import MediaError
from .qa import format_summary as format_qa_summary, run_qa
from .registry import (
    RegistryError,
    aggregate_counts,
    load_registry,
    registry_for_series,
    write_root_aggregate,
)
from .render import RenderError, render_episode
from .retime import RetimeError, format_summary, retime_document
from .series import SeriesError, add_series, runtime_skills_dir
from .skill import render_skill
from .sourcing import SourcingError, resolve_source
from .subtitles import SubtitleError, load_document
from .translate import TranslationError, build_brief, check_translation, write_brief
from .util import Report, find_workspace
from .validate import DELIVERY_FORMATS, validate_workspace
from .views import render_views


def _print_report(report: Report, *, json_output: bool) -> None:
    if json_output:
        print(report.to_json())
        return
    for problem in report.problems:
        print(problem.format(), file=sys.stderr if problem.level == "error" else sys.stdout)
    status = "OK" if report.ok else "FAILED"
    print(f"{status}: {len(report.errors)} error(s), {len(report.warnings)} warning(s)")


def _resolve_workspace(path: str | None) -> Path | None:
    if path:
        candidate = Path(path).expanduser().resolve()
        if (candidate / ".vts" / "config.yaml").is_file():
            return candidate
        return None
    return find_workspace()


def _require_workspace(path: str | None) -> Path:
    workspace = _resolve_workspace(path)
    if workspace is None:
        target = Path(path).expanduser().resolve() if path else Path.cwd()
        raise SeriesError(f"no workspace found at or above {target}; run 'vts init'")
    return workspace


def cmd_init(args: argparse.Namespace) -> int:
    workspace = init_workspace(
        args.path or ".",
        name=args.name,
        target=args.target,
        sources=args.source,
        force=args.force,
    )
    print(f"Initialized workspace at {workspace}")
    print(f"  config: {workspace / '.vts' / 'config.yaml'}")
    print(f"  series: {workspace / 'series'}")
    print("Next steps:")
    print("  1. vts doctor")
    print("  2. vts series add <code> --name \"<Series Name>\"")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    workspace = _require_workspace(args.path)
    report = run_doctor(workspace)
    if args.strict:
        for problem in report.warnings:
            problem.level = "error"

    if not args.json:
        for name in ("ffmpeg", "ffprobe"):
            path, source = find_tool(workspace, name)
            if path:
                print(f"tool    {name}: {path} ({source})")
        print(f"workspace: {workspace}")

    _print_report(report, json_output=args.json)
    return 0 if report.ok else 1


def cmd_validate(args: argparse.Namespace) -> int:
    workspace = _require_workspace(args.path)
    report = validate_workspace(workspace)
    _print_report(report, json_output=args.json)
    return 0 if report.ok else 1


def cmd_series_add(args: argparse.Namespace) -> int:
    workspace = _require_workspace(args.path)
    directory = add_series(
        workspace,
        args.code,
        name=args.name,
        target=args.target,
        sources=args.source,
        delivery_format=args.delivery,
    )
    print(f"Created series {args.code!r} at {directory}")
    print(f"  manifest: {directory / 'series.yaml'}")
    print(f"  skill:    {runtime_skills_dir(workspace) / f'{args.code}-translation' / 'SKILL.md'}")
    print("Next steps:")
    print(f"  1. Add source videos to {directory / 'Original'}")
    print(f"  2. vts context extract --series {args.code}")
    print(f"  3. vts context view --series {args.code}")
    return 0


def cmd_context_extract(args: argparse.Namespace) -> int:
    workspace = _require_workspace(args.path)
    stats = extract_context(workspace, args.series, min_hits=args.min_hits, limit=args.limit)
    print(f"Scanned {stats.files} subtitle file(s), {stats.cues} cue(s)")
    print(
        f"Proposed {stats.terms_added} term(s) and {stats.characters_added} character(s); "
        f"skipped {stats.skipped_existing} already known"
    )
    if stats.added:
        print("Candidates:")
        for label in stats.added:
            print(f"  - {label}")
    else:
        print("No new candidates. Lower --min-hits or add source subtitles.")
    print(f"Next: vts context confirm --series {args.series} ...")
    return 0


def cmd_context_confirm(args: argparse.Namespace) -> int:
    workspace = _require_workspace(args.path)
    if args.kind == "term":
        if not args.term or not args.translation:
            raise ContextError("--term and --translation are required for kind 'term'")
        entry, created = confirm_term(
            workspace,
            args.series,
            term=args.term,
            translation=args.translation,
            evidence=args.evidence,
            action=args.action,
            category=args.category,
            aliases=args.alias,
        )
        label = entry.get("term")
    elif args.kind == "character":
        if not args.name or not args.gender:
            raise ContextError("--name and --gender are required for kind 'character'")
        entry, created = confirm_character(
            workspace,
            args.series,
            name=args.name,
            gender=args.gender,
            evidence=args.evidence,
            register=args.register,
            aliases=args.alias,
        )
        label = entry.get("name")
    else:
        raise ContextError("--kind must be 'term' or 'character'")

    verb = "Added" if created else "Updated"
    print(f"{verb} {args.kind} {label!r} ({entry.get('status')})")
    return 0


def cmd_context_reject(args: argparse.Namespace) -> int:
    workspace = _require_workspace(args.path)
    ledger_kind = "glossary" if args.kind == "term" else "characters"
    entry = reject_entry(
        workspace,
        args.series,
        kind=ledger_kind,
        value=args.value,
        reason=args.reason,
    )
    label = entry.get("term") or entry.get("name")
    print(f"Rejected {args.kind} {label!r}")
    return 0


def cmd_context_view(args: argparse.Namespace) -> int:
    workspace = _require_workspace(args.path)
    paths = render_views(workspace, args.series)
    for path in paths:
        print(path)
    return 0


def cmd_skill_render(args: argparse.Namespace) -> int:
    workspace = _require_workspace(args.path)
    path = render_skill(workspace, args.series, force=args.force)
    print(path)
    return 0


def cmd_source(args: argparse.Namespace) -> int:
    workspace = _require_workspace(args.path)
    result = resolve_source(
        workspace,
        args.series,
        args.key,
        external=args.external,
        reference=args.reference,
        release=args.release or "",
        url=args.url or "",
        language=args.language,
        mode=args.mode,
        import_external=not args.no_import,
    )
    if args.json:
        print(json.dumps(result.as_dict(), indent=2, ensure_ascii=False))
    else:
        print(f"source: {result.kind} ({result.language or 'unknown language'})")
        if result.path:
            print(f"  subtitle: {result.path}")
        for record in result.records:
            if record.discarded:
                print(f"  discarded {record.path or record.kind}: {record.reason}")
        for warning in result.report.get("warnings") or []:
            print(f"  warning: {warning}")
        print(f"  evidence: {result.evidence_path}")
    return 0 if result.path else 1


def _load_reference(workspace: Path, path: Path):
    from . import media
    from .sourcing import series_paths  # noqa: F401 - imports kept local to avoid cycles

    if path.suffix.casefold() not in media.VIDEO_EXTS:
        return load_document(path)
    info = media.probe(workspace, path)
    streams = [stream for stream in media.subtitle_streams(info) if stream["text"]]
    if not streams:
        raise RetimeError(f"video {path} has no text subtitle track to use as reference")
    temp_dir = media.temporary_dir(workspace)
    destination = temp_dir / "reference.ass"
    media.extract_subtitle_stream(workspace, path, int(streams[0]["index"]), destination)
    return load_document(destination)


def cmd_retime(args: argparse.Namespace) -> int:
    workspace = _require_workspace(args.path)
    base_path = Path(args.base).expanduser().resolve()
    reference_path = Path(args.reference).expanduser().resolve()
    if not base_path.is_file():
        raise RetimeError(f"base subtitle not found: {base_path}")
    if not reference_path.is_file():
        raise RetimeError(f"reference not found: {reference_path}")
    base = load_document(base_path)
    reference = _load_reference(workspace, reference_path)
    result = retime_document(base, reference, mode=args.mode)
    output = (
        Path(args.output).expanduser().resolve()
        if args.output
        else base_path.with_name(f"{base_path.stem}.retimed{base_path.suffix}")
    )
    result.write(output)
    report_path = (
        Path(args.report).expanduser().resolve()
        if args.report
        else workspace / ".vts" / "evidence" / f"retime-{args.series}-{output.stem}.json"
    )
    result.write_report(report_path)
    if args.json:
        print(json.dumps(result.report, indent=2, ensure_ascii=False))
    else:
        print(format_summary(result.report))
        print(f"  output: {output}")
        print(f"  report: {report_path}")
        for warning in result.report.get("warnings") or []:
            print(f"  warning: {warning}")
    return 0 if result.accepted else 1


def cmd_render(args: argparse.Namespace) -> int:
    workspace = _require_workspace(args.path)
    result = render_episode(
        workspace,
        args.series,
        args.key,
        subtitle=args.subtitle,
        fmt=args.format,
        force=args.force,
        register=not args.no_register,
        dry_run=args.dry_run,
    )
    if args.json:
        print(json.dumps(result.as_dict(), indent=2, ensure_ascii=False))
        return 0
    status = "dry run" if result.dry_run else ("registered" if result.registered else "not registered")
    print(f"rendered {result.output} ({result.format}, {status})")
    for warning in result.warnings:
        print(f"  warning: {warning}")
    if result.dry_run:
        print("  command: " + " ".join(result.command))
    if result.aggregate:
        print(f"  aggregate: {result.aggregate}")
    return 0


def cmd_registry_aggregate(args: argparse.Namespace) -> int:
    workspace = _require_workspace(args.path)
    path = write_root_aggregate(workspace)
    root_count, series_count = aggregate_counts(workspace)
    print(f"wrote {path}")
    print(f"  entries: {root_count} (series total: {series_count})")
    return 0 if root_count == series_count else 1


def cmd_registry_show(args: argparse.Namespace) -> int:
    workspace = _require_workspace(args.path)
    if args.series:
        path, registry = registry_for_series(workspace, args.series)
        payload = {
            "series": args.series,
            "path": str(path),
            "deliverables": [entry.name for entry in registry.deliverables()],
            "sections": registry.sections,
        }
        if args.json:
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            print(path)
            for entry in registry.deliverables():
                suffix = f" (sub={entry.fingerprint})" if entry.fingerprint else ""
                print(f"  {entry.name}{suffix}")
        return 0

    root = load_registry(workspace / "generated.md")
    payload = {
        "path": str(root.path),
        "deliverables": [entry.name for entry in root.deliverables()],
    }
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(root.path)
        for entry in root.deliverables():
            suffix = f" (sub={entry.fingerprint})" if entry.fingerprint else ""
            print(f"  {entry.name}{suffix}")
    return 0


def cmd_translate_brief(args: argparse.Namespace) -> int:
    workspace = _require_workspace(args.path)
    brief = build_brief(workspace, args.series, args.key, base=args.base)
    if args.out:
        path = write_brief(brief, args.out)
        print(
            f"wrote {path}: {len(brief['cues'])} cue(s), "
            f"{len(brief['glossary'])} confirmed term(s), {len(brief['characters'])} character(s)"
        )
        return 0
    print(json.dumps(brief, indent=2, ensure_ascii=False))
    return 0


def cmd_translate_check(args: argparse.Namespace) -> int:
    workspace = _require_workspace(args.path)
    del workspace
    base_path = Path(args.base).expanduser().resolve()
    target_path = Path(args.target).expanduser().resolve()
    if not base_path.is_file() or not target_path.is_file():
        raise TranslationError("both --base and --target must exist")
    check = check_translation(load_document(base_path), load_document(target_path))
    if args.json:
        print(json.dumps(check.as_dict(), indent=2, ensure_ascii=False))
    else:
        print("translation structure OK" if check.ok else f"{len(check.issues)} issue(s)")
        for issue in check.issues:
            print(f"  - {issue}")
    return 0 if check.ok else 1


def cmd_qa(args: argparse.Namespace) -> int:
    workspace = _require_workspace(args.path)
    result = run_qa(
        workspace,
        args.series,
        gate=args.gate,
        baseline=args.baseline,
        freeze_baseline=args.freeze_baseline,
    )
    if args.json:
        print(json.dumps(result.payload, indent=2, ensure_ascii=False))
    else:
        print(format_qa_summary(result))
    return result.exit_code


def cmd_burned(args: argparse.Namespace) -> int:
    workspace = _require_workspace(args.path)
    action = args.burned_command
    if action == "hydrate":
        payload = burned.hydrate(
            workspace, args.series, args.key, video=args.video, subtitle=args.subtitle
        )
    elif action == "calibrate":
        params, payload = burned.calibrate(
            workspace,
            args.series,
            args.key,
            video=args.video,
            subtitle=args.subtitle,
            samples=args.samples,
            threshold=args.threshold,
            crf=args.crf,
            preset=args.preset,
        )
        payload["params"] = params.as_dict()
    elif action == "inventory":
        payload = burned.inventory(
            workspace,
            args.series,
            args.key,
            subtitle=args.subtitle,
            section_minutes=args.section_minutes,
        )
    elif action == "recover":
        path = burned.recover(workspace, args.series, args.key)
        payload = {"series": args.series, "key": args.key, "mask": str(path)}
    elif action == "render":
        if args.section:
            payload = burned.section_gate(
                workspace,
                args.series,
                args.key,
                subtitle=args.subtitle,
                section_minutes=args.section_minutes,
            )
        else:
            fmt = "mp4-hardsub-opaque" if args.opaque else "mkv-softsub-clean"
            rendered = render_episode(
                workspace,
                args.series,
                args.key,
                fmt=fmt,
                force=args.force,
                register=not args.no_register,
                dry_run=args.dry_run,
            )
            payload = rendered.as_dict()
    elif action == "verify":
        from .sourcing import find_video, series_paths
        from .series import load_series

        series_dir, manifest = load_series(workspace, args.series)
        paths = series_paths(series_dir, manifest)
        rendered = (
            Path(args.rendered).expanduser().resolve()
            if args.rendered
            else find_video(paths["deliveries"], manifest, args.key)
        )
        if rendered is None or not rendered.is_file():
            raise BurnedError("no rendered file to verify; pass --rendered")
        payload = burned.verify(
            workspace,
            args.series,
            args.key,
            rendered=rendered,
            subtitle=args.subtitle,
            samples=args.samples,
        )
    else:  # pragma: no cover - argparse enforces the choices
        raise BurnedError(f"unknown burned action {action!r}")

    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0
    if action == "calibrate":
        print(f"calibrated {args.key}: box={payload['params']['box']} params={payload['params_sha256']}")
    elif action == "render" and args.section:
        print(f"section gate approved: {payload['section']['start_ms']} ms, {payload['section']['duration_ms']} ms")
        print(f"  analysis: {payload['analysis']}")
    elif action == "render":
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    elif action == "recover":
        print(payload["mask"])
    elif action == "verify":
        print(f"verdict: {payload['analysis']['verdict']}")
        print(f"  removed: {payload['removed']}  masked_only: {payload['masked_only']}")
    else:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0


def cmd_link_skills(args: argparse.Namespace) -> int:
    workspace = _require_workspace(args.path)
    actions = link_skills(
        workspace,
        source=args.source,
        mode=args.mode,
        force=args.force,
    )
    for action in actions:
        print(f"{action.action:9} {action.name} -> {action.destination}")
    copied = [action for action in actions if action.action in ("copied", "linked", "replaced")]
    print(f"{len(copied)} skill(s) installed, {len(actions) - len(copied)} skipped")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vts",
        description="Generic subtitle translation and video delivery toolkit",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init = subparsers.add_parser("init", help="scaffold a workspace")
    init.add_argument("path", nargs="?", default=".", help="workspace directory (default: current)")
    init.add_argument("--name", help="workspace display name (default: directory name)")
    init.add_argument("--target", default="es", help="target language code (default: es)")
    init.add_argument(
        "--source",
        action="append",
        default=None,
        help="accepted source language; repeatable (default: auto)",
    )
    init.add_argument("--force", action="store_true", help="overwrite an existing config")
    init.set_defaults(func=cmd_init)

    doctor = subparsers.add_parser("doctor", help="check tools, packs, and workspace health")
    doctor.add_argument("path", nargs="?", help="workspace directory (default: discover)")
    doctor.add_argument("--json", action="store_true", help="machine-readable output")
    doctor.add_argument("--strict", action="store_true", help="treat warnings as errors")
    doctor.set_defaults(func=cmd_doctor)

    validate = subparsers.add_parser("validate", help="validate workspace schemas and cross-references")
    validate.add_argument("path", nargs="?", help="workspace directory (default: discover)")
    validate.add_argument("--json", action="store_true", help="machine-readable output")
    validate.set_defaults(func=cmd_validate)

    series = subparsers.add_parser("series", help="manage series")
    series_sub = series.add_subparsers(dest="series_command", required=True)
    series_add = series_sub.add_parser("add", help="create a series directory and thin skill")
    series_add.add_argument("code", help="series slug (lowercase, no spaces)")
    series_add.add_argument("--name", help="display name (default: code)")
    series_add.add_argument("--target", help="target language code (default: workspace default)")
    series_add.add_argument(
        "--source",
        action="append",
        default=None,
        help="accepted source language; repeatable (default: workspace default)",
    )
    series_add.add_argument(
        "--delivery",
        choices=("mkv-softsub", "mp4-hardsub", "mkv-softsub-clean", "mp4-hardsub-opaque"),
        default="mkv-softsub",
        help="delivery format (default: mkv-softsub)",
    )
    series_add.add_argument("path", nargs="?", help="workspace directory (default: discover)")
    series_add.set_defaults(func=cmd_series_add)

    context = subparsers.add_parser("context", help="build and confirm the series context ledger")
    context_sub = context.add_subparsers(dest="context_command", required=True)

    extract = context_sub.add_parser("extract", help="propose terms and characters from source subtitles")
    extract.add_argument("--series", required=True, help="series code")
    extract.add_argument("--min-hits", type=int, default=2, help="minimum occurrences (default: 2)")
    extract.add_argument("--limit", type=int, default=200, help="maximum proposals per run (default: 200)")
    extract.add_argument("path", nargs="?", help="workspace directory (default: discover)")
    extract.set_defaults(func=cmd_context_extract)

    confirm = context_sub.add_parser("confirm", help="promote or add a confirmed entry")
    confirm.add_argument("--series", required=True, help="series code")
    confirm.add_argument("--kind", required=True, choices=("term", "character"))
    confirm.add_argument("--term")
    confirm.add_argument("--translation")
    confirm.add_argument("--action", default="translate", choices=("keep", "translate", "transliterate"))
    confirm.add_argument(
        "--category",
        default="term",
        choices=("name", "term", "move", "sign", "song", "other"),
    )
    confirm.add_argument("--name")
    confirm.add_argument("--gender", choices=("m", "f", "mf", "?", "n"))
    confirm.add_argument("--register", default="neutral")
    confirm.add_argument("--alias", action="append", default=None, help="alias; repeatable")
    confirm.add_argument(
        "--evidence",
        default="user-confirmation",
        help="evidence for confirmation (default: user-confirmation)",
    )
    confirm.add_argument("path", nargs="?", help="workspace directory (default: discover)")
    confirm.set_defaults(func=cmd_context_confirm)

    reject = context_sub.add_parser("reject", help="reject a proposed entry")
    reject.add_argument("--series", required=True, help="series code")
    reject.add_argument("--kind", required=True, choices=("term", "character"))
    reject.add_argument("--value", required=True, help="term or character name")
    reject.add_argument("--reason", required=True)
    reject.add_argument("path", nargs="?", help="workspace directory (default: discover)")
    reject.set_defaults(func=cmd_context_reject)

    view = context_sub.add_parser("view", help="render Markdown views from the ledgers")
    view.add_argument("--series", required=True, help="series code")
    view.add_argument("path", nargs="?", help="workspace directory (default: discover)")
    view.set_defaults(func=cmd_context_view)

    skill = subparsers.add_parser("skill", help="manage generated series skills")
    skill_sub = skill.add_subparsers(dest="skill_command", required=True)
    skill_render = skill_sub.add_parser("render", help="regenerate a series skill")
    skill_render.add_argument("--series", required=True, help="series code")
    skill_render.add_argument("--force", action="store_true", help="overwrite an existing skill")
    skill_render.add_argument("path", nargs="?", help="workspace directory (default: discover)")
    skill_render.set_defaults(func=cmd_skill_render)

    source = subparsers.add_parser("source", help="resolve a subtitle: local, embedded, or external")
    source.add_argument("--series", required=True, help="series code")
    source.add_argument("--key", required=True, help="episode key")
    source.add_argument("--external", help="external subtitle to import (retimed before use)")
    source.add_argument("--reference", help="reference subtitle (default: embedded text track)")
    source.add_argument("--release", help="release name for provenance")
    source.add_argument("--url", help="source URL for provenance")
    source.add_argument("--language", help="declared language code")
    source.add_argument("--mode", default="auto", choices=("auto", "global", "snap"))
    source.add_argument("--no-import", action="store_true", help="align and report without importing")
    source.add_argument("--json", action="store_true", help="machine-readable output")
    source.add_argument("path", nargs="?", help="workspace directory (default: discover)")
    source.set_defaults(func=cmd_source)

    retime = subparsers.add_parser("retime", help="retime an external subtitle against our copy")
    retime.add_argument("--series", required=True, help="series code")
    retime.add_argument("--base", required=True, help="external subtitle to retime")
    retime.add_argument("--reference", required=True, help="reference subtitle or video")
    retime.add_argument("--output", help="output path (default: <base>.retimed)")
    retime.add_argument("--report", help="retime report path")
    retime.add_argument("--mode", default="auto", choices=("auto", "global", "snap"))
    retime.add_argument("--json", action="store_true", help="machine-readable output")
    retime.add_argument("path", nargs="?", help="workspace directory (default: discover)")
    retime.set_defaults(func=cmd_retime)

    render = subparsers.add_parser("render", help="render a verified delivery")
    render.add_argument("--series", required=True, help="series code")
    render.add_argument("--key", required=True, help="episode key")
    render.add_argument("--subtitle", help="target subtitle (default: delivery.subtitle_name)")
    render.add_argument("--format", choices=DELIVERY_FORMATS, help="override delivery format")
    render.add_argument("--force", action="store_true", help="overwrite an existing delivery")
    render.add_argument("--no-register", action="store_true", help="render without writing the registry")
    render.add_argument("--dry-run", action="store_true", help="print the command without rendering")
    render.add_argument("--json", action="store_true", help="machine-readable output")
    render.add_argument("path", nargs="?", help="workspace directory (default: discover)")
    render.set_defaults(func=cmd_render)

    registry = subparsers.add_parser("registry", help="inspect and aggregate delivery registries")
    registry_sub = registry.add_subparsers(dest="registry_command", required=True)
    registry_aggregate = registry_sub.add_parser("aggregate", help="rebuild the root generated.md")
    registry_aggregate.add_argument("path", nargs="?", help="workspace directory (default: discover)")
    registry_aggregate.set_defaults(func=cmd_registry_aggregate)
    registry_show = registry_sub.add_parser("show", help="list registered deliverables")
    registry_show.add_argument("--series", help="series code (default: root aggregate)")
    registry_show.add_argument("--json", action="store_true", help="machine-readable output")
    registry_show.add_argument("path", nargs="?", help="workspace directory (default: discover)")
    registry_show.set_defaults(func=cmd_registry_show)

    translate = subparsers.add_parser("translate", help="prepare and check the translation contract")
    translate_sub = translate.add_subparsers(dest="translate_command", required=True)
    translate_brief = translate_sub.add_parser("brief", help="build a translation work order")
    translate_brief.add_argument("--series", required=True, help="series code")
    translate_brief.add_argument("--key", required=True, help="episode key")
    translate_brief.add_argument("--base", help="base subtitle (default: sourced subtitle)")
    translate_brief.add_argument("--out", help="write the brief as JSON")
    translate_brief.add_argument("path", nargs="?", help="workspace directory (default: discover)")
    translate_brief.set_defaults(func=cmd_translate_brief)
    translate_check = translate_sub.add_parser("check", help="verify structure, timings, and tags")
    translate_check.add_argument("--base", required=True, help="base subtitle")
    translate_check.add_argument("--target", required=True, help="translated subtitle")
    translate_check.add_argument("--json", action="store_true", help="machine-readable output")
    translate_check.add_argument("path", nargs="?", help="workspace directory (default: discover)")
    translate_check.set_defaults(func=cmd_translate_check)

    qa = subparsers.add_parser("qa", help="audit a series and emit gate evidence")
    qa.add_argument("--series", required=True, help="series code")
    qa.add_argument("--gate", action="store_true", help="write JSON evidence and treat defects as failure")
    qa.add_argument("--baseline", help="baseline JSON path (default: workspace evidence)")
    qa.add_argument("--freeze-baseline", action="store_true", help="write the current defects as the baseline")
    qa.add_argument("--json", action="store_true", help="machine-readable output")
    qa.add_argument("path", nargs="?", help="workspace directory (default: discover)")
    qa.set_defaults(func=cmd_qa)

    burned_parser = subparsers.add_parser("burned", help="remove burned-in subtitles safely")
    burned_sub = burned_parser.add_subparsers(dest="burned_command", required=True)

    def add_burned_common(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--series", required=True, help="series code")
        parser.add_argument("--key", required=True, help="episode key")
        parser.add_argument("--video", help="source video override")
        parser.add_argument("--subtitle", help="source subtitle override")
        parser.add_argument("--json", action="store_true", help="machine-readable output")
        parser.add_argument("path", nargs="?", help="workspace directory (default: discover)")

    burned_hydrate = burned_sub.add_parser("hydrate", help="inspect source streams and duration")
    add_burned_common(burned_hydrate)
    burned_hydrate.set_defaults(func=cmd_burned)

    burned_calibrate = burned_sub.add_parser("calibrate", help="derive removal parameters from samples")
    add_burned_common(burned_calibrate)
    burned_calibrate.add_argument("--samples", type=int, default=12)
    burned_calibrate.add_argument("--threshold", type=int, default=40)
    burned_calibrate.add_argument("--crf", type=int, default=17)
    burned_calibrate.add_argument("--preset", default="medium")
    burned_calibrate.set_defaults(func=cmd_burned)

    burned_inventory = burned_sub.add_parser("inventory", help="select and measure the section gate")
    add_burned_common(burned_inventory)
    burned_inventory.add_argument("--section-minutes", type=int, default=burned.DEFAULT_SECTION_MINUTES)
    burned_inventory.set_defaults(func=cmd_burned)

    burned_recover = burned_sub.add_parser("recover", help="write the recovery mask and plan")
    add_burned_common(burned_recover)
    burned_recover.set_defaults(func=cmd_burned)

    burned_render = burned_sub.add_parser("render", help="render the 10-minute gate or the full delivery")
    add_burned_common(burned_render)
    burned_render.add_argument("--section", action="store_true", help="render and verify the gate section")
    burned_render.add_argument("--opaque", action="store_true", help="explicit opaque-box exception")
    burned_render.add_argument("--section-minutes", type=int, default=burned.DEFAULT_SECTION_MINUTES)
    burned_render.add_argument("--force", action="store_true")
    burned_render.add_argument("--no-register", action="store_true")
    burned_render.add_argument("--dry-run", action="store_true")
    burned_render.set_defaults(func=cmd_burned)

    burned_verify = burned_sub.add_parser("verify", help="compare source and rendered frames")
    add_burned_common(burned_verify)
    burned_verify.add_argument("--rendered", help="rendered file (default: delivery for the key)")
    burned_verify.add_argument("--samples", type=int, default=24)
    burned_verify.set_defaults(func=cmd_burned)

    link = subparsers.add_parser("link-skills", help="install shared skills into the runtime")
    link.add_argument("--source", help="skills directory (default: repository skills/)")
    link.add_argument("--mode", choices=("copy", "link"), default="copy")
    link.add_argument("--force", action="store_true", help="replace existing skill directories")
    link.add_argument("path", nargs="?", help="workspace directory (default: discover)")
    link.set_defaults(func=cmd_link_skills)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args, extras = parser.parse_known_args(argv)
    if extras:
        # Python 3.11 argparse does not bind an optional trailing positional after a
        # subcommand option (e.g. `series add demo --name Demo <workspace>`), so a
        # single leftover path is accepted as the workspace directory.
        if (
            getattr(args, "path", None) is None
            and len(extras) == 1
            and not extras[0].startswith("-")
        ):
            args.path = extras[0]
        else:
            parser.error("unrecognized arguments: " + " ".join(extras))
    try:
        return int(args.func(args))
    except (
        SeriesError,
        ContextError,
        LedgerError,
        InitError,
        MediaError,
        RegistryError,
        RenderError,
        RetimeError,
        SourcingError,
        SubtitleError,
        TranslationError,
        BurnedError,
        LinkError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
