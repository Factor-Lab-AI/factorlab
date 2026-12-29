#!/usr/bin/env python3
"""Read a complete factor release through an isolated Studio. Emit one JSON document on success."""
from __future__ import annotations

import argparse
import http.client
import json
from pathlib import Path
import subprocess
import sys

STUDIO = Path(__file__).resolve().parents[2] / "factorlab-studio" / "scripts"
sys.path.insert(0, str(STUDIO))
from verify_project import Failure, MAX_PAGES, PAGE_SIZE, SHA256, published_studio, require


class Arguments(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.exit(2, '{"error":"INVALID_ARGUMENTS","stage":"query"}\n')


def arguments() -> argparse.Namespace:
    parser = Arguments(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--run", required=True, help="Exact current run ID")
    parser.add_argument("--factor", help="Return only this factor after checking the entire table")
    parser.add_argument("--with-prices", action="store_true", help="Include published research bars and membership")
    parser.add_argument("--input", action="append", default=[], type=Path, help="Explicit project-relative data input")
    parser.add_argument("--max-pages", type=int, default=MAX_PAGES, help="Maximum pages per table, 100 rows per page")
    return parser.parse_args()


def release(options: dict, prefix: str) -> str:
    found = [value for key, value in options["releases"].items() if key.startswith(prefix)]
    require(len(found) == 1 and SHA256.fullmatch(found[0]) is not None, "WRONG_RELEASE", "catalog")
    return found[0]


def read_factors(args: argparse.Namespace) -> dict:
    root = args.project.expanduser()
    require(SHA256.fullmatch(args.run) is not None, "RUN_MISMATCH", "verify")
    require(1 <= args.max_pages <= 10_000_000, "PAGE_LIMIT", "query")
    with published_studio(root, run_id=args.run, inputs=args.input) as api:
        options = api.options
        pin = release(options, "factor/")
        definitions = api.table(pin, "factor_def", max_pages=args.max_pages)
        names = {row["name"] for row in definitions}
        require(args.factor is None or args.factor in names, "UNKNOWN_FACTOR", "factor_def")
        values = api.table(pin, "factor_value", max_pages=args.max_pages)
        require(all(row["name"] in names for row in values), "UNKNOWN_FACTOR", "factor_value")
        selected = names if args.factor is None else {args.factor}
        rows = [row for row in values if row["name"] in selected]
        result = dict(
            project_id=options["project_id"], run_id=options["run_id"],
            source_sha256=options["source_sha256"], release_sha256=pin,
            total_rows=len(values), matched_rows=len(rows), page_size=PAGE_SIZE,
            pages=max(1, (len(values) + PAGE_SIZE - 1) // PAGE_SIZE),
            factor_def=[d for d in definitions if d["name"] in selected],
            factor_value=rows, catalog=[c for c in options["catalog"]["L2"] if c["id"] in selected],
        )
        if args.with_prices:
            source, = options["plugins"]["source"]
            price = release(options, f"dataset/{source}/")
            result["price_release_sha256"] = price
            for table in ("bars", "membership"):
                result[table] = api.table(price, table, max_pages=args.max_pages)
    return result


def main() -> int:
    try:
        payload = json.dumps(read_factors(arguments()), ensure_ascii=False, allow_nan=False)
    except Failure as failure:
        error = failure.detail
    except (subprocess.TimeoutExpired, TimeoutError):
        error = {"stage": "query", "error": "TIMEOUT"}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, http.client.HTTPException):
        error = {"stage": "query", "error": "INVALID_PROJECT_OR_RESPONSE"}
    else:
        print(payload)
        return 0
    print(json.dumps(error), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
