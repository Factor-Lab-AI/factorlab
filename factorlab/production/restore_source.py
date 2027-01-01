"""Explicit local recovery of a single verified legacy source definition."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import shlex
import sqlite3
import stat
import sys
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path

from factorlab import project, runs
from factorlab.locks import project_lock
from factorlab.production.authoring import yfinance_source
from factorlab.six.authoring import ledger, sources

LEGACY_FRAMEWORK = "1d1c2c03f33b6293059d58b940c406ad5a1887f860c474635d0dede4095f8ccf"
LEGACY_PIN = "17f099db7e923b4430ffa92b3d3e946bf4e81e829f7e2c4ac42d9342c87af4ea"
TEMPLATE = "73641e866832df674368d9ada0c71c2f2afdd4b9c24c871a26a659c7f6302720"


class InitializationRequired(Exception):
    """The verified target has never been opened in Studio."""


def require(ok):
    if not ok:
        raise ValueError("RESTORE_REJECTED")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def regular(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    return info


def identity(path):
    info = path.stat()
    return [str(path), info.st_dev, info.st_ino]


def _installed(root, run):
    require(Path(sys.prefix) == root / ".venv")
    require(Path(project.__file__).is_relative_to(sys.prefix))
    files = {}
    project.identity(root, files)
    require(project._distribution(root, files) == run.receipt["environment"])
    require("framework-wheel.sha256" in files)
    require(all(run.receipt["code"][key] == value for key, value in files.items()))


def _legacy_release(run):
    require(run.summary["framework"] == "0.1.0")
    require(run.receipt["environment"]["framework_sha256"] == LEGACY_FRAMEWORK)
    require(run.receipt["code"]["framework-wheel.sha256"] == LEGACY_PIN)


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def database(root, run, *, writing=False):
    folder = project.safe(root, "artifacts", "state", run.summary["run_id"])
    marker = folder / "binding.json"
    regular(marker)
    require(
        json.loads(marker.read_bytes(), object_pairs_hook=unique)
        == {k: run.summary[k] for k in ("project_id", "run_id", "releases")}
    )
    path = folder / "studio.sqlite"
    regular(path)
    if not writing:
        require(not any(folder.glob("studio.sqlite-*")))
    return path


@contextmanager
def locked(root, old=None):
    with project_lock(root, busy="RESTORE_REJECTED"):
        base = project.safe(root, "artifacts")
        with ExitStack() as stack:
            held = {}

            def lock(name):
                path = base / name
                regular(path)
                handle = stack.enter_context(path.open("rb"))
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)

                held[path] = handle

            def check_locks():
                for path, handle in held.items():
                    require(os.path.samestat(os.fstat(handle.fileno()), regular(path)))

            lock("run.lock")
            regular(base / "current.json")
            current = runs.verify(root)
            _installed(root, current)
            key = current.summary["run_id"]
            if old and not project.safe(base, "state", key, "studio.sqlite").exists():
                raise InitializationRequired
            for run_key in sorted({key, old} - {None}):
                lock(f".studio-{run_key}.lock")
            current.check_current(root)
            check_locks()
            yield current, check_locks


def checked(row):
    spec = json.loads(row["spec"], object_pairs_hook=unique)
    plan = sources.definition(spec)
    require(row["source_id"] == plan["source_id"] and row["script_sha256"] == plan["script_sha256"])
    require(type(row["revision"]) is int and row["revision"] > 0)
    return plan


def legacy(root, run):
    _legacy_release(run)
    require(sha(yfinance_source._TEMPLATE.encode()) == TEMPLATE)
    path = database(root, run)
    before = regular(path)
    require(before.st_size <= 64 * 1024 * 1024)
    with path.open("rb") as stream:
        # SQLite rollback-mode writers reserve this byte before changing pages.
        fcntl.lockf(stream, fcntl.LOCK_SH | fcntl.LOCK_NB, 1, 0x40000001)
        raw = stream.read(before.st_size + 1)
        require(len(raw) == before.st_size and raw[18:20] == b"\x01\x01")
        after = regular(path)
        require(os.path.samestat(before, after) and before.st_ctime_ns == after.st_ctime_ns)
        require(database(root, run) == path)
    receipt = project.safe(root, "artifacts", "runs", run.summary["run_id"], "receipt.json")
    regular(receipt)
    anchor = [
        "legacy-v1",
        identity(root),
        run.summary["project_id"],
        run.summary["run_id"],
        sha(receipt.read_bytes()),
        LEGACY_FRAMEWORK,
        LEGACY_PIN,
        TEMPLATE,
        identity(path),
        before.st_ctime_ns,
        sha(raw),
    ]
    with closing(sqlite3.connect(":memory:")) as db:
        db.deserialize(raw)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        require([row[0] for row in db.execute("PRAGMA integrity_check")] == ["ok"])
        sql = db.execute(
            "SELECT sql FROM sqlite_schema WHERE type='table' AND name='production_sources'"
        ).fetchone()[0]
        require(
            " ".join(sql.split())
            == (
                "CREATE TABLE production_sources( revision INTEGER PRIMARY KEY, source_id TEXT UNIQUE NOT NULL, "
                "spec TEXT NOT NULL, script_sha256 TEXT NOT NULL )"
            )
        )
        rows = db.execute(
            "SELECT revision,source_id,spec,script_sha256 FROM production_sources ORDER BY revision"
        )
        result = {}
        for row in rows:
            plan = checked(row)
            pin = plan["source_id"]
            require(pin not in result)
            result[pin] = (plan, project.digest([anchor, dict(row)]))
        return result


def prepare(root):
    with locked(root) as (run, check_locks):
        old = run.summary["run_id"]
        entries = []
        for pin, (plan, proof) in legacy(root, run).items():
            cmd = shlex.join(
                [
                    str(root / ".venv/bin/python"),
                    "-I",
                    "-m",
                    "factorlab.production.restore_source",
                    "--project",
                    str(root),
                    "--from-run",
                    old,
                    "--source-id",
                    pin,
                    "--proof",
                    proof,
                ]
            )
            entries.append(
                {
                    "spec": plan["spec"],
                    "source_id": pin,
                    "script_sha256": plan["script_sha256"],
                    "from_run": old,
                    "proof": proof,
                    "preview": cmd,
                }
            )
        check_locks()
        return entries


def historical(root, key, pin, proof):
    owner = project.identity(root)["project_id"]
    base = project.safe(root, "artifacts")
    index = runs._index(base, owner)
    require(key != index["run_id"] and key in index["runs"])
    folder = project.safe(base, "runs", key)
    path = folder / "receipt.json"
    regular(path)
    raw = path.read_bytes()
    require(sha(raw) == index["runs"][key])
    receipt = json.loads(raw, object_pairs_hook=unique)
    run = runs.Run(folder, receipt)
    summary = run.summary
    require(summary["project_id"] == owner == receipt["config"]["project_id"])
    require(
        summary["run_id"]
        == key
        == project.digest({"project": summary["project_sha256"], "source": summary["source_sha256"]})
    )
    require(
        summary["project_sha256"]
        == project.digest(
            {
                "framework": summary["framework"],
                "files": receipt["code"],
                "environment": receipt["environment"],
            }
        )
    )
    # Only hash archived bytes. Never open historical research tables or run plugins.
    for item in folder.rglob("*"):
        if item.is_symlink() or not item.is_dir():
            regular(item)
    require(runs._inventory(folder) == receipt["files"])
    plan, actual = legacy(root, run)[pin]
    require(proof == actual)
    return plan


def target_key(run, proof, path, revision, raw):
    return project.digest([proof, run.summary, identity(path), revision, sha(raw)])


def confirm(root, args, run, path, plan, check_locks):
    # Keep the descriptor open through COMMIT: closing another fd for the same
    # inode can drop SQLite's process-wide POSIX locks.
    mode = path.as_uri() + "?mode=rw"
    with path.open("rb") as stream, closing(sqlite3.connect(mode, uri=True, timeout=0)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN IMMEDIATE")
        check_locks()
        require(not db.execute("SELECT 1 FROM sqlite_schema WHERE type='trigger'").fetchone())
        require(os.path.samestat(os.fstat(stream.fileno()), regular(path)))
        pin = args.source_id
        actor = "local-restore"
        key = "restore-" + args.target
        checksum = project.digest([run.summary, identity(path), args.proof, pin, key])
        saved = ledger.lookup(db, actor, key, checksum)
        if saved is not None:
            require(ledger.source(db, pin)["spec"] == plan["spec"])
            expected = {
                "run_id": run.summary["run_id"],
                "source_id": pin,
                "revision": saved["revision"],
                "collected": False,
            }
            require(saved == expected and type(saved["revision"]) is int)
            return expected
        revision = ledger.revision(db)
        target = target_key(run, args.proof, path, revision, stream.read())
        require(args.target == target)
        if db.execute("SELECT 1 FROM production_sources WHERE source_id=?", (pin,)).fetchone():
            require(ledger.source(db, pin)["spec"] == plan["spec"])
        revision = ledger.register_source(db, plan)
        require(ledger.source(db, pin)["script_sha256"] == plan["script_sha256"])
        result = {
            "run_id": run.summary["run_id"],
            "source_id": pin,
            "revision": revision,
            "collected": False,
        }
        ledger.record(db, actor, key, checksum, "restore_source", pin, result)
        require(historical(root, args.from_run, pin, args.proof) == plan)
        run.check_current(root)
        require(database(root, run, writing=True) == path)
        require(os.path.samestat(os.fstat(stream.fileno()), regular(path)))
        check_locks()
        return result


def restore(root, args):
    old, pin, proof = args.from_run, args.source_id, args.proof
    require(all(re.fullmatch("[0-9a-f]{64}", s or "") for s in (old, pin, proof)))
    with locked(root, old) as (run, check_locks):
        plan = historical(root, old, pin, proof)
        path = database(root, run)
        require(args.confirm == (args.target is not None))
        if args.confirm:
            return confirm(root, args, run, path, plan, check_locks)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            revision = ledger.revision(db)
        check_locks()
        target = target_key(run, proof, path, revision, path.read_bytes())
        command = shlex.join(
            [
                str(root / ".venv/bin/python"),
                "-I",
                "-m",
                "factorlab.production.restore_source",
                "--project",
                str(root),
                "--from-run",
                old,
                "--source-id",
                pin,
                "--proof",
                proof,
                "--confirm",
                "--target",
                target,
            ]
        )
        return {
            "run_id": run.summary["run_id"],
            "revision": revision,
            "spec": plan["spec"],
            "confirm_command": command,
            "source_id": pin,
            "script_sha256": plan["script_sha256"],
            "from_run": old,
        }


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "INVALID_ARGUMENT\n")


def main(argv=None):
    parser = Parser(allow_abbrev=False, description="停服后恢复同根旧版 yfinance 定义")
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--prepare", action="store_true", help="旧环境生成见证，请在项目外独立保存")
    parser.add_argument("--from-run", help="升级前 --prepare 输出的旧运行 from_run")
    parser.add_argument("--source-id", metavar="ID", help="升级前 --prepare 输出的来源 source_id")
    parser.add_argument("--confirm", action="store_true", help="按预览命令确认，仅登记定义")
    parser.add_argument("--target", help="当前预览输出的 confirm_command 中的 --target 值")
    parser.add_argument("--proof", help="升级前 --prepare 输出并独立保存的见证 proof")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code
    try:
        root = args.project.absolute()
        require(root == root.resolve(strict=True))
        if args.prepare:
            require(not args.confirm and args.target is None)
            require(args.from_run is args.source_id is args.proof is None)
            result = prepare(root)
        else:
            result = restore(root, args)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except InitializationRequired:
        print("RESTORE_INIT_REQUIRED 请先启动当前 Studio 一次并关闭，再重新预览。", file=sys.stderr)
        return 1
    except Exception:  # noqa: BLE001 - never disclose database or path details at the CLI
        print("RESTORE_REJECTED", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
