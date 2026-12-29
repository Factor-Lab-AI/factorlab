#!/usr/bin/env python3
"""Diagnose an installed FactorLab project through isolated Studio copies."""

from __future__ import annotations

import argparse
from collections.abc import Iterator
from contextlib import contextmanager
import fcntl
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
from acceptance import digest, directory, same_json, utc_now
from diagnostic_receipts import receipt_summary
from diagnostic_tables import maturity, member_exit
from verify_project import (
    Failure, Installed, LAYERS, SHA256, Studio, local_file, public_code,
    published_studio, require, scratch_parent,
)

INVALID = {"INVALID_PARAMS", "INVALID_SEARCH_SPACE", "INVALID_CANDIDATE", "INVALID_PARAMETER", "INVALID_CHOICE"}
PROJECT_FILES = ("AGENTS.md", "factorlab.toml", "configs/research.toml", "configs/replay.toml")


class Arguments(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.exit(2, '{"error":"INVALID_ARGUMENTS","stage":"diagnose"}\n')


def arguments() -> argparse.Namespace:
    parser = Arguments(description=__doc__, allow_abbrev=False,
                       epilog="Use inputs to check named paths without a directory scan or writes. "
                              "For a diagnosis, use --run ID, repeated --input data/FILE and --label NAME "
                              "after the topic. Evidence is saved in var/acceptance[/NAME]. Do not redirect into it. "
                              "Run diagnose.py . TOPIC --help for examples.")
    parser.add_argument("project", type=Path, help="Trusted business project with its installed .venv")
    common = Arguments(add_help=False, allow_abbrev=False)
    common.add_argument("--run", help="Require this exact current run ID (otherwise pin current.json)")
    common.add_argument("--input", type=Path, action="append", default=[],
                        help="Authorized project-relative data file, repeat once per input")
    common.add_argument("--label", help="Use a new evidence subdirectory without replacing prior results")
    commands = parser.add_subparsers(dest="topic", required=True)
    paths = commands.add_parser("inputs", allow_abbrev=False, help="Check named input paths, never list the project",
                                description="Check AGENTS.md, factorlab.toml, configs/research.toml and "
                                            "configs/replay.toml plus explicitly authorized data files. "
                                            "Only names are returned. No contents, artifacts, service or writes.",
                                epilog="diagnose.py . inputs --input data/sessions.csv --input data/bars.csv")
    paths.add_argument("--input", type=Path, action="append", default=[],
                       help="One exact data/FILE, repeat in the desired order. No parent paths or links.")
    fits = commands.add_parser("maturity", parents=[common], allow_abbrev=False,
                               help="Count usable fit labels and each unavailable reason per fold",
                               epilog="diagnose.py . maturity --input data/sessions.csv --input data/membership.csv "
                                      "--input data/bars.csv. See maturity.json for counts. In diagnosis.json, "
                                      "gap_opens in context uses UTC opening times. Quote delivery_text for verification.")
    fits.add_argument("--model", help="Exact security model ID, required when several are registered")
    exit_order = commands.add_parser("exit", parents=[common], allow_abbrev=False,
                                     help="Explain a member's exclusion and next-open liquidation",
                                     epilog="diagnose.py . exit --sid B --input data/sessions.csv "
                                            "--input data/membership.csv --input data/bars.csv. See exit.json for the "
                                            "sale and diagnosis.json for position changes and delivery_text.")
    exit_order.add_argument("--sid", required=True, help="Exact security identifier including leading zeros")
    exit_order.add_argument("--excluded-at", help="First excluded session close with timezone, for repeated exits")
    costs = commands.add_parser("costs", parents=[common], allow_abbrev=False,
                                help="Check two historical ledgers without switching the current run",
                                epilog="diagnose.py . costs --old OLD_RUN_ID saves old.json, costs.json and details.json.")
    costs.add_argument("--old", help="Historical run ID, inferred only for one unambiguous older run")
    choice = commands.add_parser("choices", parents=[common], allow_abbrev=False,
                                 help="Check the registered range and actually submit the requested trial",
                                 epilog="diagnose.py . choices --layer L2 --plugin drift --field lookback --requested 3. "
                                        "Rejected trials exit 1 and preserve error.json exactly.")
    choice.add_argument("--layer", required=True, choices=tuple(LAYERS), help="Registered research layer")
    choice.add_argument("--plugin", required=True, help="Exact plugin ID")
    choice.add_argument("--field", required=True, help="One registered search parameter")
    choice.add_argument("--requested", required=True, help="Requested JSON scalar, preserving its type")
    return parser.parse_args()


def encode(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, allow_nan=False) + "\n").encode()


def check_named_file(root: Path, path: Path) -> None:
    """Check each literal path component without opening directories or following links."""
    folder = root
    for part in path.parts[:-1]:
        folder = folder / part
        require(stat.S_ISDIR(folder.lstat().st_mode), "UNSAFE_INPUT", "inputs")
    info = (folder / path.name).lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "UNSAFE_INPUT", "inputs")


def named_inputs(project: Path, requested: list[Path]) -> dict:
    """Stat a fixed allowlist and explicit data paths without opening files or enumerating directories."""
    require(len(set(requested)) == len(requested), "DUPLICATE_INPUT", "inputs")
    for path in requested:
        require(path.is_relative_to("data") and len(path.parts) > 1 and ".." not in path.parts,
                "UNSAFE_INPUT", "inputs")
    names = [p.as_posix() for p in requested]
    files = [*PROJECT_FILES, *names]
    try:
        root = project.expanduser()
        require(stat.S_ISDIR(root.lstat().st_mode), "UNSAFE_INPUT", "inputs")
        for name in files:
            check_named_file(root, Path(name))
    except FileNotFoundError:
        raise Failure("MISSING_INPUT", "inputs") from None
    except OSError:
        raise Failure("UNSAFE_INPUT", "inputs") from None
    return {"files": files, "inputs": names}


def selection(api: Studio, args: argparse.Namespace) -> dict:
    entries = [p for p in api.options["catalog"][args.layer] if p["id"] == args.plugin]
    require(len(entries) == 1, "INVALID_PLUGIN", "choices")
    allowed = entries[0]["choices"].get(args.field)
    require(isinstance(allowed, list) and bool(allowed), "UNKNOWN_FIELD", "choices")
    try:
        requested = json.loads(args.requested)
    except ValueError:
        raise Failure("INVALID_VALUE", "choices") from None
    require(type(requested) in (str, int, float, bool)
            and (type(requested) is not float or math.isfinite(requested)), "INVALID_VALUE", "choices")
    return dict(plugin=args.plugin, field=args.field, allowed=allowed, requested=requested)


class Diagnosis:
    """Keep raw child receipts in memory until the selected release and all inputs have been rechecked."""

    def __init__(self, root: Path, home: Path, args: argparse.Namespace):
        self.root = root
        self.args = args
        self.env = Installed(root, home).env
        self.env["PYTHONDONTWRITEBYTECODE"] = "1"
        self.python = str(root / ".venv/bin/python")
        self.files: dict[str, bytes] = {}
        self.commands: list[dict] = []
        self.inputs = [token for path in args.input for token in ("--input", str(path))]

    def command(self, filename: str, argv: list[str], *, rejection: bool = False) -> dict:
        started = utc_now()
        proc = subprocess.run(argv, cwd=self.root, env=self.env, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=180)
        if proc.returncode != (1 if rejection else 0):
            if proc.returncode:
                error = json.loads(proc.stderr)
                raise Failure(public_code(error.get("error"), "COMMAND_FAILED"), filename.removesuffix(".json"))
            raise Failure("UNEXPECTED_ACCEPTANCE", "choices")
        raw = proc.stderr if rejection else proc.stdout
        value = json.loads(raw)
        require(isinstance(value, dict) and not (proc.stdout if rejection else proc.stderr),
                "INVALID_RECEIPT", "diagnose")
        self.files[filename] = raw
        display = [".venv/bin/" + Path(argv[0]).name, *argv[1:]]
        if argv[0] == self.python:
            display[3] = Path(argv[3]).name
        self.commands.append(dict(argv=display, started_at=started, ended_at=utc_now(), exit=proc.returncode,
                                  stream="stderr" if rejection else "stdout", file=filename,
                                  sha256=hashlib.sha256(raw).hexdigest()))
        return value

    def exact(self, rid: str, filename: str = "verify.json") -> dict:
        receipt = self.command(filename, [str(self.root / ".venv/bin/factorlab"), "verify", "--run", rid])
        require(receipt["run_id"] == rid, "RUN_MISMATCH", "verify")
        return receipt

    def studio(self, current: dict, strategy: str, filename: str, *,
               trial: list[str] | None = None, rejection: bool = False) -> dict:
        cmd = [self.python, "-I", "-B", str(SCRIPTS / "verify_project.py"), ".",
               "--strategy", strategy, *self.inputs]
        if not current["fills"]:
            cmd.append("--expect-no-fills")
        preflight = filename == "preflight.json"
        if not preflight:
            cmd.extend(["--run", current["run_id"]])
        result = self.command(filename, [*cmd, *(trial or [])], rejection=rejection)
        if rejection:
            require(result.get("error") in INVALID and result.get("stage") == self.args.layer
                    and result.get("plugin", self.args.plugin) == self.args.plugin,
                    "UNRELATED_REJECTION", "choices")
        else:
            scope = "preflight" if preflight else "published"
            require(result["scope"] == scope and result["strategy"] == strategy
                    and all(current[k] == result[k] for k in ("project_id", "run_id", "source_sha256", "fills"))
                    and result["traced_fills"] == current["fills"] and result["nav_rows"] == result["events"] > 0
                    and (preflight or result["releases"] == current["releases"]), "RUN_MISMATCH", scope)
        return result

    def choices(self, current: dict, strategy: str, values: dict) -> tuple[str, dict]:
        args = self.args
        baseline = self.studio(current, strategy, "baseline.json")
        present = any(same_json(values["requested"], value) for value in values["allowed"])
        extra = ["--trial", args.layer, args.plugin, json.dumps({args.field: values["requested"]}, allow_nan=False)]
        if not present:
            self.studio(current, strategy, "error.json", trial=extra, rejection=True)
            return "rejected", baseline
        trial = self.studio(current, strategy, "trial.json", trial=extra)
        require(len(trial["trials"]) == len(baseline["trials"]) + 1 and any(
            row["layer"] == args.layer and row["plugin"] == args.plugin
            and same_json(row["params"][args.field], values["requested"]) for row in trial["trials"]
        ), "TRIAL_MISMATCH", "choices")
        return "accepted", baseline

    def costs(self, index: dict, current: dict) -> tuple[dict, dict]:
        other = set(index["runs"]) - {current["run_id"]}
        rid = self.args.old
        if rid is None:
            require(len(other) == 1, "SPECIFY_OLD_RUN", "costs")
            rid, = other
        require(SHA256.fullmatch(rid) is not None and rid in other, "INVALID_OLD_RUN", "costs")
        old = self.exact(rid, "old.json")
        require(old["project_id"] == current["project_id"], "PROJECT_MISMATCH", "costs")
        reader = SCRIPTS.parents[1] / "factorlab-replay/scripts/compare_costs.py"
        args = [self.python, "-I", "-B", str(reader), ".", "--old", rid, "--run", current["run_id"]]
        values = self.command("costs.json", args)
        context = self.command("details.json", [*args, "--details"])
        for version, receipt in (("old", old), ("current", current)):
            line, details = values[version], context[version]
            key = "simulation/ledger/" + receipt["run_id"]
            require(line["run_id"] == receipt["run_id"] and line["fills"] == receipt["fills"]
                    and details["release_sha256"] == receipt["releases"][key]
                    and same_json(line, {field: details[field] for field in line}), "LEDGER_MISMATCH", "costs")
        return values, context

    def run(self, index: dict) -> dict:
        args = self.args
        current = self.exact(index["run_id"])
        context = {}
        if args.topic == "costs":
            values, context = self.costs(index, current)
        with published_studio(self.root, run_id=current["run_id"], inputs=args.input) as api:
            require(all(api.options[k] == v for k, v in current.items()), "RUN_MISMATCH", "studio")
            pin, = [v for k, v in current["releases"].items() if k.startswith("strategy/")]
            winner, = api.table(pin, "strategy_version")
            strategy = winner["rule"]
            if args.topic == "choices":
                values = selection(api, args)
            elif args.topic == "maturity":
                values, context = maturity(api, args.model)
            elif args.topic == "exit":
                values, context = member_exit(api, args.sid, args.excluded_at)
        if args.topic != "costs":
            self.files[args.topic + ".json"] = encode(values)
        attribution = {}
        if args.topic == "choices":
            outcome, published = self.choices(current, strategy, values)
        else:
            preflight = self.studio(current, strategy, "preflight.json")
            published = self.studio(current, strategy, "published.json")
            outcome = "verified"
            if args.topic in ("maturity", "exit"):
                attribution["delivery_text"] = receipt_summary(index, current, preflight, published)
        return dict(topic=args.topic, outcome=outcome, run_id=current["run_id"], project_id=current["project_id"],
                    source_sha256=current["source_sha256"], releases=current["releases"], strategy=strategy,
                    signal=winner["signal"], candidate_id=winner["candidate_id"], inputs=self.inputs[1::2],
                    data_rows=published["data_rows"], events=published["events"], fills=published["fills"],
                    result=values, context=context, commands=self.commands, **attribution)


@contextmanager
def output_directory(root: Path, label: str | None) -> Iterator[tuple[Path, os.stat_result]]:
    """Lock only this destination, without writing a shared lock into an existing parent."""
    folder = directory(directory(root, "var"), "acceptance")
    if label is not None:
        folder = directory(folder, label)
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Failure("ACCEPTANCE_BUSY", "record") from None
        yield folder, os.fstat(fd)
    finally:
        os.close(fd)


def save_receipts(out: Path, files: dict[str, bytes]) -> None:
    """Preserve identical exact verifications. Write the final diagnosis marker last."""
    kept = set()
    for name, value in files.items():
        path = out / name
        if os.path.lexists(path):
            require(name in ("verify.json", "old.json") and not path.is_symlink()
                    and path.is_file() and path.stat().st_nlink == 1 and path.read_bytes() == value,
                    "EVIDENCE_EXISTS", "record")
            kept.add(name)
    for name, data in files.items():
        if name in kept:
            continue
        with (out / name).open("xb") as stream:
            stream.write(data)


def execute(args: argparse.Namespace) -> tuple[bytes, int]:
    path = args.project.expanduser()
    require(not path.is_symlink() and (path / "factorlab.toml").is_file(), "PROJECT_NOT_FOUND", "check")
    root = path.resolve()
    pointer = local_file(root, Path("artifacts/current.json"))
    original = pointer.read_bytes()
    index = json.loads(original)
    rid = index["run_id"]
    require(SHA256.fullmatch(rid) is not None and rid in index["runs"]
            and args.run in (None, rid), "RUN_MISMATCH", "verify")
    inputs = {}
    for item in args.input:
        require(item.is_relative_to("data"), "UNSAFE_INPUT", "stage")
        inputs[item] = digest(local_file(root, item))
    temp = scratch_parent(root)
    with output_directory(root, args.label) as (out, identity):
        require(not os.path.lexists(out / "diagnosis.json"), "EVIDENCE_EXISTS", "record")
        with tempfile.TemporaryDirectory(prefix="factorlab-diagnose-", dir=temp) as scratch:
            operation = Diagnosis(root, Path(scratch), args)
            report = operation.run(index)
        require(local_file(root, Path("artifacts/current.json")).read_bytes() == original, "INPUT_CHANGED", "verify")
        for item, fingerprint in inputs.items():
            require(digest(local_file(root, item)) == fingerprint, "INPUT_CHANGED", "verify")
        require(out.resolve() == out and os.path.samestat(out.stat(), identity), "UNSAFE_EVIDENCE", "record")
        files = operation.files
        files["diagnosis.json"] = encode(report)
        save_receipts(out, files)
        if report["outcome"] == "rejected":
            return files["error.json"], 1
        return files["diagnosis.json"], 0


def main() -> int:
    try:
        args = arguments()
        if args.topic == "inputs":
            raw, code = encode(named_inputs(args.project, args.input)), 0
        else:
            raw, code = execute(args)
    except Failure as exc:
        raw, code = encode(exc.detail), 1
    except (subprocess.TimeoutExpired, TimeoutError):
        raw, code = encode({"error": "TIMEOUT", "stage": "diagnose"}), 1
    except (OSError, ValueError, LookupError, TypeError, AttributeError, ArithmeticError, http.client.HTTPException):
        raw, code = encode({"error": "INVALID_PROJECT_OR_RESPONSE", "stage": "diagnose"}), 1
    (sys.stderr if code else sys.stdout).buffer.write(raw)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
