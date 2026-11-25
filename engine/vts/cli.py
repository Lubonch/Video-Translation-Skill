"""Command line entry point for the vts toolkit."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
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
from .series import SeriesError, add_series, runtime_skills_dir
from .skill import render_skill
from .util import Report, find_workspace
from .validate import validate_workspace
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

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (SeriesError, ContextError, LedgerError, InitError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
