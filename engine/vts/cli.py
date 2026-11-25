"""Command line entry point for the vts toolkit."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .doctor import find_tool, run_doctor
from .init import InitError, init_workspace
from .util import Report, find_workspace
from .validate import validate_workspace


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


def cmd_init(args: argparse.Namespace) -> int:
    try:
        workspace = init_workspace(
            args.path or ".",
            name=args.name,
            target=args.target,
            sources=args.source,
            force=args.force,
        )
    except InitError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(f"Initialized workspace at {workspace}")
    print(f"  config: {workspace / '.vts' / 'config.yaml'}")
    print(f"  series: {workspace / 'series'}")
    print("Next steps:")
    print("  1. vts doctor")
    print("  2. Add a series manifest under series/<code>/series.yaml")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    workspace = _resolve_workspace(args.path)
    if workspace is None:
        target = Path(args.path).expanduser().resolve() if args.path else Path.cwd()
        print(f"error: no workspace found at or above {target}; run 'vts init'", file=sys.stderr)
        return 1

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
    workspace = _resolve_workspace(args.path)
    if workspace is None:
        target = Path(args.path).expanduser().resolve() if args.path else Path.cwd()
        print(f"error: no workspace found at or above {target}; run 'vts init'", file=sys.stderr)
        return 1

    report = validate_workspace(workspace)
    _print_report(report, json_output=args.json)
    return 0 if report.ok else 1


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

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
