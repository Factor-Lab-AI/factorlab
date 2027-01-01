"""Command-line entry point for local projects."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from . import __version__
from .scaffold import ProjectError, create

PIN = re.compile(r"[a-f0-9]{64}")


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.exit(2, '{"error": "INVALID_ARGUMENT"}\n')


def _source_id(value: str) -> str:
    if not PIN.fullmatch(value):
        raise argparse.ArgumentTypeError("invalid source id")
    return value


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="factorlab", description="Local research and paper simulation")
    parser.add_argument("--version", action="version", version="FactorLab " + __version__)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser(
        "init", help="create a Git project in an empty directory",
        description="Create the project skeleton, start.sh and update-framework.sh. Install the project .venv "
                    "and run the first study before starting Studio, or use factorlab-init to do both.",
    )
    init.add_argument("target", type=Path)
    init.add_argument("--name")
    from .diagnostics.cli import configure

    configure(commands.add_parser("logs", help="analyze local project logs and trace failures"))
    for cmd, help_text in (
        ("check", "validate the project and its trusted local plugins"),
        ("run", "publish data, factors, models, strategy and a paper replay"),
        ("verify", "verify the current or named immutable run"),
        ("studio", "serve the current project on loopback"),
    ):
        sub = commands.add_parser(cmd, help=help_text)
        sub.add_argument("--project", type=Path, default=Path.cwd())
        if cmd == "verify":
            sub.add_argument("--run", dest="run_id")
        if cmd == "studio":
            sub.description = ("Serve the Web UI and API on localhost. Ordinary projects allow model calls "
                               "by default. Set FACTORLAB_ENABLE_MODEL_CALLS=0 to disable them.")
            sub.add_argument("--port", type=int, default=8131, help="local port for both services (default 8131)")
            sub.add_argument("--seconds", type=float, default=2.0)
    collect = commands.add_parser(
        "collect", help="run a reviewed collector source locally",
        description=(
            "Run a collector source that you have already reviewed. Only run a script after you have "
            "read it and understand what it does: once started it may access the network and other "
            "local resources with your own user permissions, exactly like any other local script you "
            "run yourself. There is no sandbox. Dependencies are not installed automatically: install "
            "them yourself into the project's own interpreter before running. A successful collection "
            "stores controlled rows for later inspection; collecting data does not publish research "
            "results and does not switch or approve any study input by itself. The JSON success receipt "
            "includes last_attempt with the recorded status, time and error code.\n\n"
            "Examples:\n"
            "  .venv/bin/python -I -m factorlab collect <source_id>\n"
            "  .venv/bin/python -I -m factorlab collect <source_id> --project DIR"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    collect.add_argument("source_id", type=_source_id)
    collect.add_argument("--project", type=Path, default=Path.cwd())
    return parser


def _dispatch(args: argparse.Namespace) -> dict:
    if args.command == "init":
        return create(args.target, args.name)
    if not (args.project / "factorlab.toml").is_file():
        raise ProjectError("PROJECT_NOT_FOUND")
    if args.command == "logs":
        from .diagnostics.cli import execute as analyze_logs

        return analyze_logs(args)
    from .project import load_project

    if args.command == "check":
        return load_project(args.project).summary()
    from .runs import execute, verify

    if args.command == "run":
        return execute(load_project(args.project)).summary
    if args.command == "verify":
        return verify(args.project, args.run_id).summary
    if args.command == "collect":
        from .production.collectors import collect_source

        detail = collect_source(args.project, args.source_id, run_id=None)
        return {k: detail[k] for k in ("pin", "status", "collected", "latest", "last_attempt")}
    from .six.studio import serve

    serve(args.project, args.port, args.seconds)
    return {}


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        result = _dispatch(args)
    except Exception as exc:
        code = "PROJECT_FAILED"
        if isinstance(exc, ProjectError):
            code = str(exc)
        elif isinstance(exc, ValueError) and args.command == "studio":
            from .public_errors import public_code

            code = public_code(str(exc), "PROJECT_FAILED")
        elif args.command == "collect":
            from .production.collectors import CollectorError

            if isinstance(exc, CollectorError):
                code = str(exc)
        elif isinstance(exc, OSError):
            code = "PROJECT_IO_ERROR"
        elif isinstance(exc, ImportError):
            code = "DEPENDENCY_MISSING"
        print(json.dumps({"error": code}), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
