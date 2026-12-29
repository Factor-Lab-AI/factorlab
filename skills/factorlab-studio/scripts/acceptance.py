#!/usr/bin/env python3
"""Capture a business regression, publish a tested candidate, or rerun tests in an isolated copy."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

# This script is distributed alongside the independent Studio verifier and runs with -I.
SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
from verify_project import Failure, Installed, local_file, public_code, require, stage
from draft import Draft, begin as begin_draft


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("red", "publish", "retest"))
    parser.add_argument("project", type=Path)
    parser.add_argument("--input", action="append", default=[], type=Path,
                        help="Authorized project-relative data file. Repeat for each input.")
    parser.add_argument("--strategy", help="Expected rule ID for the full replay")
    parser.add_argument("--trial", nargs=3, action="append", default=[], metavar=("LAYER", "ID", "JSON"))
    parser.add_argument("--expect-no-fills", action="store_true")
    parser.add_argument("--first-buy", action="store_true", help="Save a checked first.json for replay reconciliation")
    parser.add_argument("--label", help="Separate evidence directory for a subsequent change")
    parser.add_argument("--draft", action="store_true", help="On red, prepare a separate draft for new plugins and configuration")
    args = parser.parse_args()
    if args.draft and args.action != "red":
        parser.error("--draft is set only on red. The other actions detect a pending draft.")
    if args.action == "publish" and not args.strategy:
        parser.error("publish requires --strategy")
    return args


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def same_json(left: object, right: object) -> bool:
    """Keep array order and JSON types significant, ignoring object key order."""
    def canonical(value: object) -> str:
        return json.dumps(value, sort_keys=True, allow_nan=False)

    return canonical(left) == canonical(right)


def delivery_text(check: dict, run: dict, exact: dict, pre: dict, post: dict, *, extra_trials: int = 0) -> str:
    """Quote each receipt only for the fields the corresponding command actually returns."""
    def matches(record: dict, *keys: str) -> bool:
        return all(key in record and key in run and same_json(record[key], run[key]) for key in keys)

    require(matches(check, "project", "project_id", "framework", "project_sha256", "plugins"),
            "PROJECT_CHANGED", "check")
    require(same_json(run, exact), "RUN_MISMATCH", "verify")
    require(type(run.get("fills")) is int and run["fills"] >= 0, "INVALID_FILL_COUNT", "verify")
    common = ("project_id", "run_id", "source_sha256", "fills")
    require(post.get("scope") == "published" and matches(post, *common, "releases")
            and isinstance(run.get("releases"), dict) and bool(run["releases"]),
            "RUN_MISMATCH", "published")
    require(pre.get("scope") == "preflight" and matches(pre, *common)
            and isinstance(pre.get("releases"), dict) and pre["releases"].keys() == run["releases"].keys(),
            "INPUT_CHANGED", "preflight")
    comparison = "相同" if same_json(pre["releases"], run["releases"]) else "不同"
    total = len(post.get("trials", ()))
    require(0 <= extra_trials <= total, "TRIAL_MISMATCH", "published")
    return "\n".join((
        f"check.json 已核对项目和插件注册，project_sha256={check['project_sha256']}。",
        f"run.json 与按运行编号验证的 verify.json 一致，run_id={run['run_id']}，source_sha256={run['source_sha256']}。",
        f"Studio 的 published.json 与正式运行的 {len(run['releases'])} 项 releases 逐项相符，成交 {run['fills']} 笔。"
        f"试验共 {total} 组，默认 {total - extra_trials} 组，额外 {extra_trials} 组。",
        f"隔离预检 preflight.json 的运行编号与正式运行相同，两套发布摘要{comparison}。",
    ))


def write_json(path: Path, obj: object) -> None:
    with path.open("x", encoding="utf-8") as stream:
        json.dump(obj, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write("\n")


def directory(parent: Path, name: str) -> Path:
    require(bool(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", name)), "UNSAFE_EVIDENCE", "record")
    path = parent / name
    require(not path.is_symlink(), "UNSAFE_EVIDENCE", "record")
    path.mkdir(exist_ok=True)
    return path


@contextmanager
def evidence_folder(root: Path, label: str | None):
    parent = directory(directory(root, "var"), "acceptance")
    lock = parent / ".lock"
    with os.fdopen(os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "r+b") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Failure("ACCEPTANCE_BUSY", "record") from None
        yield directory(parent, label) if label is not None else parent


def test_files(folder: Path) -> dict:
    require(folder.is_dir() and not folder.is_symlink(), "UNSAFE_TESTS", "tests")
    files = {}
    for source in sorted(folder.rglob("*")):
        require(not source.is_symlink(), "UNSAFE_TESTS", "tests")
        if "__pycache__" not in source.parts and source.is_file():
            files[str(source.relative_to(folder))] = digest(source)
    return files


def current(root: Path) -> str | None:
    path = root / "artifacts/current.json"
    if not path.exists():
        return None
    return digest(local_file(root, Path("artifacts/current.json")))


def stage_tests(root: Path, tmp: Path, folder: Path, inputs: list[Path], active: dict | None) -> None:
    stage(root, tmp, inputs, active)
    # Include auxiliary source adapters and business tests, never the live Studio state.
    for group, pattern in (("production", "*.py"), ("factors", "*.py"), ("models", "*.py"),
                           ("strategies", "*.py"), ("configs", "*.json")):
        for path in (root / group).glob(pattern):
            source = local_file(root, path.relative_to(root))
            shutil.copyfile(source, tmp / group / source.name)
    shutil.copytree(folder / "tests", tmp / "tests")


class Attempt:
    def __init__(self, root: Path, evidence: Path, action: str, tmp: Path):
        self.root, self.evidence = root, evidence
        self.temp = tmp / "project"
        self.install = Installed(root, tmp)
        self.folder = Path(tempfile.mkdtemp(prefix=utc_now().replace(":", "") + "-" + action + "-",
                                            dir=directory(evidence, "attempts")))
        self.commands = []
        tests = test_files(root / "tests")
        shutil.copytree(root / "tests", self.folder / "tests", symlinks=True,
                        ignore=shutil.ignore_patterns("__pycache__"))
        require(tests == test_files(self.folder / "tests"), "TESTS_CHANGED", "tests")
        write_json(self.folder / "test-files.json", tests)

    def invoke(self, step: str, command: list, cwd: Path) -> subprocess.CompletedProcess:
        out = self.folder / f"{step}.stdout"
        err = self.folder / f"{step}.stderr"
        started = utc_now()
        result = subprocess.run(command, cwd=cwd, env=self.install.env,
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=600)
        ended = utc_now()
        out.write_bytes(result.stdout)
        err.write_bytes(result.stderr)
        self.commands.append(dict(step=step, argv=list(map(str, command)), cwd=str(cwd),
                                  started_at=started, ended_at=ended, exit_code=result.returncode,
                                  stdout=out.name, stderr=err.name, stdout_sha256=digest(out),
                                  stderr_sha256=digest(err)))
        # Append-only attempts and atomic progress within this attempt preserve earlier failures.
        journal = self.folder / "next.json"
        write_json(journal, self.commands)
        journal.replace(self.folder / "commands.json")
        return result

    def checked(self, step: str, command: list, cwd: Path) -> dict:
        result = self.invoke(step, command, cwd)
        if result.returncode:
            try:
                code = json.loads(result.stderr).get("error")
            except (ValueError, AttributeError):
                code = None
            raise Failure(public_code(code, "COMMAND_FAILED"), step)
        return json.loads(result.stdout)

    def verify_command(self, args: argparse.Namespace, project: Path | None = None) -> list:
        command = [self.install.command[0], "-I", "-B", SCRIPTS / "verify_project.py",
                   project or self.root, "--strategy", args.strategy]
        for path in args.input:
            command.extend(["--input", path])
        for trial in args.trial:
            command.extend(["--trial", *trial])
        if args.expect_no_fills:
            command.append("--expect-no-fills")
        if args.first_buy:
            command.append("--first-buy")
        return command

    def tests(self, step: str) -> None:
        command = [self.install.command[0], "-I", "-B", "-m", "unittest", "discover", "-s", "tests"]
        result = self.invoke(step, command, self.temp)
        output = result.stdout + result.stderr
        (self.folder / (step + ".log")).write_bytes(output)
        count = re.search(rb"Ran ([1-9][0-9]*) tests? in ", result.stderr)
        if step == "red":
            require(result.returncode == 1 and count and b"AssertionError" in result.stderr
                    and re.search(rb"FAILED \(failures=[1-9]", result.stderr), "RED_NOT_OBSERVED", step)
        else:
            require(result.returncode == 0 and count and result.stderr.rstrip().endswith(b"\nOK"),
                    "TESTS_FAILED", step)
        require(test_files(self.temp / "tests") == test_files(self.folder / "tests"),
                "TESTS_CHANGED", step)

    def preserve(self, name: str, dest: str) -> None:
        with (self.folder / name).open("rb") as source, (self.evidence / dest).open("xb") as target:
            shutil.copyfileobj(source, target)

    def red(self, args: argparse.Namespace) -> dict:
        binding = current(self.root)
        active = self.install.cli(self.root, "verify") if binding else None
        stage_tests(self.root, self.temp, self.folder, args.input, active)
        self.tests("red")
        require(current(self.root) == binding, "CURRENT_CHANGED", "red")
        draft = begin_draft(self.root, self.evidence) if args.draft else None
        self.preserve("red.log", "red.log")
        shutil.copytree(self.folder / "tests", self.evidence / "tests-before")
        info = dict(stage="red", test_exit=1, attempt=self.folder.name, previous=binding,
                    log_sha256=digest(self.folder / "red.log"), tests=test_files(self.folder / "tests"),
                    draft_sources=draft)
        write_json(self.evidence / "red.json", info)
        result = {"stage": "red", "test_exit": 1, "attempt": self.folder.name,
                  "next": ("首次 Red 已保存，不重跑 red，不要清空或删除 var/acceptance。修正测试或完成实现后用 publish，"
                           "仅补测用 retest。原仓不要运行 unittest，不要改写指针或删除 artifacts。")}
        if draft is not None:
            result["draft"] = (self.evidence / "draft").relative_to(self.root).as_posix()
            result["edit"] = "新增插件和配置只写入 draft，保留所有原模块。业务测试仍写原仓 tests。"
        return result

    def proposal(self, record: dict) -> Draft | None:
        saved = record.get("draft_sources")
        pending = self.evidence / "draft"
        if saved is None:
            return None
        require(pending.is_dir() and not pending.is_symlink(), "EVIDENCE_CHANGED", "draft")
        return Draft.load(self.root, self.evidence, saved)

    def retest(self, args: argparse.Namespace) -> dict:
        """Repeat the full suite without changing the project's active release or original evidence."""
        binding = current(self.root)
        stage_tests(self.root, self.temp, self.folder, args.input, None)
        record = self.evidence / "red.json"
        if record.is_file() and not (self.evidence / "summary.json").exists():
            require(not record.is_symlink(), "UNSAFE_EVIDENCE", "retest")
            candidate = self.proposal(json.loads(record.read_bytes()))
            if candidate:
                candidate.stage(self.temp)
        self.checked("sandbox_run", [*self.install.command, "run"], self.temp)
        self.tests("retest")
        require(current(self.root) == binding, "CURRENT_CHANGED", "retest")
        return dict(stage="retest", scope="isolated", test_exit=0, attempt=self.folder.name,
                    log_sha256=digest(self.folder / "retest.log"))

    def publish(self, args: argparse.Namespace, baseline: dict) -> dict:
        verify = self.verify_command(args)
        candidate = self.proposal(baseline)
        stage_tests(self.root, self.temp, self.folder, args.input, None)
        if candidate:
            candidate.stage(self.temp)
            # The interpreter link exists only in a disposable directory outside the user's project.
            (self.temp / ".venv").symlink_to(self.root / ".venv", target_is_directory=True)
            pre = self.checked("preflight", self.verify_command(args, self.temp), self.root)
            (self.temp / ".venv").unlink()
        else:
            pre = self.checked("preflight", verify, self.root)
        require(pre["scope"] == "preflight", "SCOPE_MISMATCH", "preflight")
        cli = self.install.command
        staged = self.checked("sandbox_run", [*cli, "run"], self.temp)
        require(staged["run_id"] == pre["run_id"], "INPUT_CHANGED", "sandbox_run")
        self.tests("green")
        require(test_files(self.root / "tests") == test_files(self.folder / "tests"), "TESTS_CHANGED", "check")
        for path in args.input:
            require(digest(local_file(self.root, path)) == digest(local_file(self.temp, path)),
                    "INPUT_CHANGED", "check")
        require(current(self.root) == baseline["previous"], "CURRENT_CHANGED", "run")
        if candidate:
            changed = candidate.install(self.temp)
            write_json(self.folder / "applied.json", {"files": changed, "applied_at": utc_now()})
        check = self.checked("check", [*cli, "check"], self.root)
        require(check["project_sha256"] == staged["project_sha256"], "PROJECT_CHANGED", "check")
        require(current(self.root) == baseline["previous"], "CURRENT_CHANGED", "run")
        run = self.checked("run", [*cli, "run"], self.root)
        run_id = run["run_id"]
        require(run_id == pre["run_id"], "INPUT_CHANGED", "run")
        exact = self.checked("verify", [*cli, "verify", "--run", run_id], self.root)
        require(same_json(run, exact), "RUN_MISMATCH", "verify")
        post = self.checked("published", [*verify, "--run", run_id], self.root)
        defaults = sum(len(check["plugins"][group]) for group in ("factors", "models", "strategies"))
        extra = len(args.trial)
        require(len(pre["trials"]) == len(post["trials"]) == defaults + extra, "TRIAL_MISMATCH", "published")
        report = delivery_text(check, run, exact, pre, post, extra_trials=extra)
        for name in ("preflight", "check", "run", "verify", "published"):
            self.preserve(name + ".stdout", name + ".json")
        self.preserve("green.log", "green.log")
        shutil.copytree(self.folder / "tests", self.evidence / "tests-after")
        if args.first_buy:
            write_json(self.evidence / "first.json", post["first_buy"])
        summary = dict(stage="published", run_id=run_id, attempt=self.folder.name,
                       source_sha256=post["source_sha256"], strategy=post["strategy"],
                       matches_verified_releases=True,
                       preflight_same_releases=same_json(pre["releases"], run["releases"]),
                       delivery_text=report,
                       test_result=("已在隔离副本用业务仓解释器运行 -I -B -m unittest discover -s tests，通过。"
                                    "原始记录见 green.log。发布后补测只用 retest。"),
                       trials=len(post["trials"]), default_trials=defaults, extra_trials=extra,
                       events=post["events"], fills=post["fills"],
                       traced_fills=post["traced_fills"], nav_rows=post["nav_rows"])
        write_json(self.evidence / "summary.json", summary)
        return summary


def execute(args: argparse.Namespace) -> dict:
    root = args.project.expanduser()
    require(not root.is_symlink() and (root / "factorlab.toml").is_file(), "PROJECT_NOT_FOUND", "check")
    root = root.resolve()
    with evidence_folder(root, args.label) as ev:
        before = ev / "red.json"
        if args.action == "red":
            require(not before.exists(), "RED_ALREADY_RECORDED", "red")
            outputs = ["red.log", "tests-before", "red.json"]
            if args.draft:
                outputs.extend(["draft", "originals"])
        elif args.action == "retest":
            outputs = []
        else:
            require(before.is_file() and not before.is_symlink(), "RED_REQUIRED", "publish")
            record = json.loads(before.read_bytes())
            require(digest(local_file(ev, Path("red.log"))) == record["log_sha256"]
                    and test_files(ev / "tests-before") == record["tests"], "EVIDENCE_CHANGED", "publish")
            require(not (ev / "summary.json").exists(), "ALREADY_PUBLISHED", "publish")
            require(current(root) == record["previous"], "CURRENT_CHANGED", "publish")
            outputs = ["check.json", "run.json", "verify.json", "preflight.json", "published.json",
                       "green.log", "tests-after", "summary.json"]
            if args.first_buy:
                outputs.append("first.json")
        require(not any((ev / key).exists() or (ev / key).is_symlink() for key in outputs),
                "EVIDENCE_EXISTS", "record")
        with tempfile.TemporaryDirectory(prefix="factorlab-acceptance-") as temp:
            # macOS may expose the system temp area through /tmp or /var aliases.
            attempt = Attempt(root, ev, args.action, Path(temp).resolve(strict=True))
            if args.action == "red":
                return attempt.red(args)
            if args.action == "retest":
                return attempt.retest(args)
            return attempt.publish(args, record)


def main() -> int:
    try:
        result = execute(arguments())
    except Failure as exc:
        error = exc.detail
    except subprocess.TimeoutExpired:
        error = {"stage": "execute", "error": "TIMEOUT"}
    except (OSError, ValueError, KeyError, TypeError):
        error = {"stage": "record", "error": "ACCEPTANCE_FAILED"}
    else:
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 0
    print(json.dumps(error), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
