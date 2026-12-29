"""Local composition root. No credentials, broker or live execution port."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from factorlab.io.artifacts import describe


def _summary(path: Path) -> dict:
    meta = describe(path)
    return dict(
        path=str(path.relative_to(path.parents[3])),
        **{k: meta[k] for k in ("name", "version", "kind", "release_sha256")},
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="FactorLab • local research and simulation")
    commands = parser.add_subparsers(dest="operation", required=True)
    demo = commands.add_parser("demo", help="build the offline synthetic example")
    produce = commands.add_parser("produce", help="publish one dataset from a TOML recipe")
    produce.add_argument("--recipe", required=True, type=Path)
    produce.add_argument("--source", required=True, action="append", metavar="NAME=CSV")
    verify = commands.add_parser("verify", help="verify a release against its original SHA-256")
    verify.add_argument("path", type=Path)
    serve = commands.add_parser("serve", help="open the local paper console on a pinned replay")
    for cmd in (serve, demo, produce):
        cmd.add_argument("--root", type=Path, required=True)
    for cmd in (verify, serve):
        cmd.add_argument("--sha", required=True)
    demo.add_argument(
        "--serve", action="store_true", help="start the local console after publication"
    )
    for cmd in (demo, serve):
        cmd.add_argument("--port", type=int, default=8130)
        cmd.add_argument(
            "--seconds", type=float, default=5.0, help="seconds per simulated market event"
        )
    args = parser.parse_args(argv)
    try:
        if args.operation == "demo":
            from .demo import run

            output = {"synthetic": True, "releases": [_summary(p) for p in run(args.root)]}
        elif args.operation == "verify":
            output = describe(args.path, expected_sha=args.sha)
        elif args.operation == "produce":
            from factorlab.production import produce as publish_dataset

            sources = {}
            for value in args.source:
                key, _, file = value.partition("=")
                if not file or not key or key in sources:
                    parser.error("expected distinct NAME=CSV bindings")
                sources[key] = Path(file)
            output = _summary(publish_dataset(args.root / "published", args.recipe, sources))
        else:
            from .local import serve as launch

            launch(args.root, args.sha, args.port, args.seconds)
            return
    except (OSError, ValueError) as exc:
        code = getattr(exc, "code", None) or str(exc).split(":")[0]
        if not code.isidentifier():
            code = "INVALID_RELEASE_OR_REQUEST"
        print(json.dumps({"error": code}), file=sys.stderr)
        raise SystemExit(1) from None
    print(json.dumps(output, ensure_ascii=False, allow_nan=False, indent=2), flush=True)
    if args.operation == "demo" and args.serve:
        from .local import serve as launch

        launch(args.root, output["releases"][-1]["release_sha256"], args.port, args.seconds)


if __name__ == "__main__":
    main()
