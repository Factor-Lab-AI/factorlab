"""CLI helpers for `factorlab logs` (standard library only)."""

from __future__ import annotations

import argparse
import re
import tomllib
from pathlib import Path

from factorlab.scaffold import ProjectError

from .reader import query

_SAFE_CODES = {"LOG_FILTER_INVALID", "LOG_UNAVAILABLE", "LOG_PATH_UNSAFE"}
_PROTOCOL = "factorlab.project/1"
_CONFIG_KEYS = {"protocol", "project_id", "name", "source", "factors", "models", "strategies"}


def configure(parser: argparse.ArgumentParser) -> None:
    parser.description = ("Read-only analysis of this project's rolling application logs. "
                          "Filters are combined with AND; no model, network or plugin is used.")
    parser.add_argument("--project", type=Path, default=Path.cwd(),
                        help="project root containing factorlab.toml (default: current directory)")
    parser.add_argument("--trace-id", dest="trace_id", default="", metavar="HEX32",
                        help="filter by 32-character lowercase hex trace ID")
    parser.add_argument("--code", default="", metavar="CODE",
                        help="filter by controlled error code (for example MODEL_FAILED)")
    parser.add_argument("--level", default="", metavar="LEVEL",
                        help="filter by level: INFO, WARN or ERROR")
    parser.add_argument("--component", default="", metavar="NAME",
                        help="filter by component: cli, server, api, worker, model or browser")
    parser.add_argument("--run-id", dest="run_id", default="", metavar="HEX64",
                        help="filter by 64-character lowercase hex run ID (default: all runs)")
    parser.add_argument("--since", default="", metavar="WINDOW",
                        help="UTC ISO timestamp or relative window: 1h, 24h or 7d")
    parser.add_argument("--limit", default="50", metavar="N",
                        help="page size 1..200 (default: 50)")
    parser.add_argument("--offset", default="0", metavar="N",
                        help="page offset 0..10000 (default: 0)")
    parser.add_argument("--layer", default="", metavar="LAYER",
                        help="filter by layer: L1..L6")
    parser.add_argument("--status", default="", metavar="STATUS",
                        help="filter by lowercase status identifier (for example failed)")


def _identity(root: Path) -> None:
    """Read-only project identity check without loading plugins or optional dependencies."""
    if root.is_symlink():
        raise ProjectError("UNSAFE_PROJECT_PATH")
    config_path = root / "factorlab.toml"
    if config_path.is_symlink():
        raise ProjectError("UNSAFE_PROJECT_PATH")
    try:
        raw = config_path.read_bytes()
    except OSError:
        raise ProjectError("INVALID_CONFIG") from None
    try:
        config = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ProjectError("INVALID_CONFIG") from None
    if config.get("protocol") != _PROTOCOL:
        raise ProjectError("UNSUPPORTED_PROTOCOL")
    if (set(config) != _CONFIG_KEYS
            or not isinstance(config["project_id"], str)
            or not re.fullmatch(r"[a-f0-9]{32}", config["project_id"])
            or not isinstance(config["name"], str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", config["name"])):
        raise ProjectError("INVALID_CONFIG")


def execute(args: argparse.Namespace) -> dict:
    try:
        root = Path(getattr(args, "project", Path.cwd()))
    except (TypeError, ValueError):
        raise ProjectError("PROJECT_NOT_FOUND") from None
    if not (root / "factorlab.toml").is_file():
        raise ProjectError("PROJECT_NOT_FOUND")
    try:
        _identity(root)
    except ProjectError:
        raise
    except Exception:
        raise ProjectError("INVALID_CONFIG") from None
    try:
        return query(
            root,
            level=getattr(args, "level", ""),
            component=getattr(args, "component", ""),
            code=getattr(args, "code", ""),
            trace_id=getattr(args, "trace_id", ""),
            run_id=getattr(args, "run_id", ""),
            since=getattr(args, "since", ""),
            limit=getattr(args, "limit", 50),
            offset=getattr(args, "offset", 0),
            layer=getattr(args, "layer", ""),
            status=getattr(args, "status", ""),
        )
    except ValueError as exc:
        code = str(exc)
        if code in _SAFE_CODES:
            raise ProjectError(code) from None
        raise ProjectError("LOG_UNAVAILABLE") from None
    except Exception:
        raise ProjectError("LOG_UNAVAILABLE") from None
