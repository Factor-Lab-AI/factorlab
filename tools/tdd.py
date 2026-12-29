"""Local TDD recorder for synthetic FactorLab tests. Run from the project root."""

import argparse
import ast
import fcntl
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from xml.etree import ElementTree as ET

BASE = Path("var/qa/tdd")
PHASES = ("begin", "red", "green", "refactor")
PY = r"tests/(?:factorlab/(?:unit|contract|integration)|delivery)/(?:[\w-]+/)*test_[\w-]+\.py"
TS = r"frontend/src/(?:[\w-]+/)*[\w.-]+\.(?:spec|test)\.ts"
TREES = ("factorlab", "tools", "scripts", "skills", "tests", "frontend/src")
CONFIG = (
    "pyproject.toml",
    "uv.lock",
    "frontend/package.json",
    "frontend/pnpm-lock.yaml",
    "frontend/tsconfig.json",
    "frontend/vite.config.ts",
    "frontend/index.html",
)
SUFFIXES = {
    ".py",
    ".js",
    ".ts",
    ".vue",
    ".css",
    ".html",
    ".toml",
    ".json",
    ".svg",
    ".sql",
    ".in",
    ".md",
    ".yaml",
    ".yml",
}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def now():
    return datetime.now(UTC).isoformat()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(record):
    return json.dumps(record, ensure_ascii=False, sort_keys=True, indent=2).encode()


def local(path):
    check(not any(p.is_symlink() for p in (path, *path.parents)), f"symlink: {path}")
    return path


def inputs(extra):
    for name in extra:
        check(
            re.fullmatch(
                r"(?:configs|examples/factorlab|tests/(?:factorlab|delivery)|frontend/src)/(?:[\w-]+/)*[\w-][\w.-]*\.(?:csv|json|toml|ya?ml|txt|sql)",
                name,
            ),
            "invalid additional input",
        )
        path = local(Path(name))
        check(path.is_file(), "missing input: " + name)
        yield path
    for name in CONFIG:
        path = local(Path(name))
        if path.is_file():
            yield path
    for tree in TREES:
        for path in local(Path(tree)).rglob("*"):
            if "__pycache__" in path.parts:
                continue
            local(path)
            if path.is_file() and path.suffix in SUFFIXES:
                yield path


def snapshot(extra, objects=None):
    files = {}
    for path in inputs(extra):
        raw = path.read_bytes()
        key = digest(raw)
        files[str(path)] = key
        if objects:
            obj = local(objects / key)
            if not obj.exists():
                with tempfile.NamedTemporaryFile(dir=objects, delete=False) as stream:
                    stream.write(raw)
                Path(stream.name).rename(obj)
    return files


def delta(before, after):
    return sorted(
        p for p in before.keys() | after.keys() if before.get(p) != after.get(p)
    )


def assertion_failure(failure: ET.Element) -> bool:
    """Use Vitest's type or pytest's terminal traceback location. Ignore exception messages."""
    if "type" in failure.attrib:
        return failure.get("type") == "AssertionError"
    lines = (failure.text or "").rstrip().splitlines()
    return bool(lines and re.fullmatch(r".+:\d+: AssertionError", lines[-1]))


def target_line(source: bytes, case: str, requested: int | None) -> int:
    """Bind the Python failure to an assertion in the test, excluding nested helpers."""
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    matches = [
        node
        for node in ast.walk(ast.parse(source))
        if isinstance(node, functions) and node.name == case.partition("[")[0]
    ]
    check(len(matches) == 1, "missing or ambiguous target assertion case")

    def assertions(node):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Assert):
                yield child.lineno
            elif not isinstance(child, (*functions, ast.ClassDef)):
                yield from assertions(child)

    lines = [n for n in assertions(matches[0]) if requested is None or n == requested]
    check(len(lines) == 1, "select one target assertion with --assert-line")
    return lines[0]


def cases(xml, code, expected, *, init=None, source=None):
    report = ET.parse(xml)
    # Archives created before Python assertion binding retain their original checks.
    bind_line = init and "assert_line" in init and init["test"].endswith(".py")
    check(
        not report.findall(".//error") and not report.findall(".//skipped"),
        "test error or skip",
    )
    passed = []
    failed = []
    line = None
    for case in report.iter("testcase"):
        name = case.get("name")
        passed.append((case.get("classname", ""), name))
        for err in case.findall("failure"):
            check(assertion_failure(err), "expected an assertion failure")
            failed.append(name)
            if name == expected and bind_line:
                line = target_line(source, expected, init["assert_line"])
                terminal = (err.text or "").rstrip().splitlines()[-1:]
                locations = {init["test"], str(Path(init["root"]) / init["test"])}
                check(
                    terminal and terminal[0] in {f"{p}:{line}: AssertionError" for p in locations},
                    f"did not reach target assertion {init['test']}:{line}",
                )
    check(passed and len(set(passed)) == len(passed), "no tests or ambiguous cases")
    check(
        (code == 1 and expected in failed) or (code == 0 and not failed),
        "unexpected test outcome",
    )
    return sorted(passed), line


def run(folder, target):
    xml = str((folder / "junit.xml").absolute())
    if target.endswith(".py"):
        cwd = "."
        cmd = [
            sys.executable,
            "-B",
            "-m",
            "pytest",
            "-q",
            "-o",
            "addopts=",
            "-p",
            "no:cacheprovider",
            "--junitxml=" + xml,
            target,
        ]
    else:
        cwd = "frontend"
        cmd = [
            "node_modules/.bin/vitest",
            "run",
            target.removeprefix("frontend/"),
            "--reporter=default",
            "--reporter=junit",
            "--outputFile.junit=" + xml,
        ]
    info = {"started": now(), "cwd": cwd, "argv": cmd}
    (folder / "command.json").write_bytes(encode(info))
    with (folder / "run.log").open("xb") as log:
        code = subprocess.run(
            cmd, cwd=cwd, stdout=log, stderr=subprocess.STDOUT, check=False
        ).returncode
    info.update(exit=code, ended=now())
    (folder / "command.json").write_bytes(encode(info))
    return info


def read_chain(root, count):
    previous = None
    chain = []
    for phase in PHASES[:count]:
        directory = root / phase
        raw = local(directory / "stage.json").read_bytes()
        data = json.loads(raw)
        check(
            data["parent"] == previous
            and data["phase"] == phase
            and data["cycle"] == root.name,
            "broken chain",
        )
        check(
            data["started"] <= data["ended"]
            and (not chain or chain[-1]["ended"] <= data["started"]),
            "invalid stage order",
        )
        if phase == "refactor":
            check(
                local(directory / "stage.sha256").read_text().strip() == digest(raw),
                "final record changed",
            )
            if "refactor_delta" in data:
                diff = delta(chain[-1]["files"], data["files"])
                check(
                    diff == data["refactor_delta"]
                    and bool(diff) == data["refactored"]
                    and (not diff or data["refactor_note"].strip()),
                    "refactor record inconsistent",
                )
        for key in set(data["files"].values()):
            check(
                re.fullmatch("[a-f0-9]{64}", key)
                and digest(local(root / "objects" / key).read_bytes()) == key,
                "snapshot changed",
            )
        if phase != "begin":
            for name in ("run.log", "junit.xml", "command.json"):
                check(
                    digest(local(directory / name).read_bytes())
                    == data["outputs"][name],
                    "evidence changed",
                )
            command = json.loads((directory / "command.json").read_text())
            check(
                all(
                    data[k] == command[k]
                    for k in ("started", "ended", "argv", "cwd", "exit")
                ),
                "command changed",
            )
            init = chain[0]
            found, line = cases(
                directory / "junit.xml", data["exit"], init["case"], init=init,
                source=(root / "objects" / data["files"][init["test"]]).read_bytes(),
            )
            if phase == "red":
                check(line == data.get("assert_line"), "assertion location changed")
            check(
                data["exit"] == int(phase == "red")
                and found == [tuple(c) for c in data["cases"]],
                "outcome changed",
            )
        chain.append(data)
        previous = digest(raw)
    return chain, previous


def record(args, root):
    phase = args.phase
    count = PHASES.index(phase) if phase != "verify" else len(PHASES)
    chain, parent = read_chain(root, count)
    extra = args.input if phase == "begin" else chain[0].get("inputs", [])
    if phase == "verify":
        if not args.archived:
            check(snapshot(extra) == chain[-1]["files"], "workspace drift")
        print(
            json.dumps(
                {
                    "cycle": root.name,
                    "sha256": parent,
                    "archived": args.archived,
                    "delta": chain[-1]["delta"],
                    "assert_line": chain[1].get("assert_line"),
                    "refactor_delta": delta(chain[-2]["files"], chain[-1]["files"]),
                    "refactor_note": chain[-1].get("refactor_note"),
                }
            )
        )
        return
    check(not local(root / phase).exists(), "phase already recorded")
    files = snapshot(extra, local(root / "objects"))
    folder = Path(tempfile.mkdtemp(prefix="attempt-", dir=root))
    data = {
        "cycle": root.name,
        "phase": phase,
        "parent": parent,
        "files": files,
        "started": now(),
    }
    if phase == "begin":
        data.update(
            inputs=extra,
            test=args.test,
            case=args.case,
            assert_line=args.assert_line,
            root=str(Path.cwd()),
            python=sys.version,
            branch=subprocess.run(
                ["git", "branch", "--show-current"],
                capture_output=True,
                text=True,
                check=False,
            ).stdout.strip(),
            head=subprocess.run(
                ["git", "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                check=False,
            ).stdout.strip(),
        )
    else:
        init = chain[0]
        test = init["test"]
        check(
            test in files and (re.fullmatch(PY, test) or re.fullmatch(TS, test)),
            "missing or invalid test",
        )
        check(
            init["root"] == str(Path.cwd()) and init["python"] == sys.version,
            "execution environment changed",
        )
        changed = delta(init["files"], files)
        if phase == "red":
            check(changed == [test], "Red requires only the selected test to change")
        else:
            check(files[test] == chain[1]["files"][test], "test changed")
            implementation = set(changed) - {test}
            check(implementation, "implementation unchanged")
            check(
                all(
                    not p.startswith("tests/")
                    and p not in CONFIG
                    and p not in extra
                    and not re.fullmatch(TS, p)
                    for p in implementation
                ),
                "test inputs or configuration changed",
            )
        if phase == "refactor":
            diff = delta(chain[-1]["files"], files)
            note = args.refactor_note.strip()
            check(
                not diff or note,
                f"changes since Green {diff}: use --refactor-note for a refactor "
                "or start a new Red for changed behavior",
            )
            data.update(refactored=bool(diff), refactor_delta=diff, refactor_note=note)
        data.update(run(folder, test))
        check(snapshot(extra) == files, "inputs changed during run")
        check(
            data["exit"] == int(phase == "red"),
            f"unexpected exit, see {folder}/run.log",
        )
        observed, line = cases(
            local(folder / "junit.xml"), data["exit"], init["case"], init=init,
            source=Path(test).read_bytes(),
        )
        if phase == "red":
            data["assert_line"] = line
        if phase != "red":
            check(
                observed == [tuple(c) for c in chain[1]["cases"]], "test list changed"
            )
        data.update(
            cases=observed,
            delta=changed,
            outputs={
                p: digest(local(folder / p).read_bytes())
                for p in ("run.log", "junit.xml", "command.json")
            },
        )
    data.setdefault("ended", now())
    payload = encode(data)
    (folder / "stage.json").write_bytes(payload)
    if phase == "refactor":
        (folder / "stage.sha256").write_text(digest(payload) + "\n")
    folder.rename(root / phase)
    print(root / phase)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(required=True, dest="phase")
    cmds.add_parser("history")
    for name in (*PHASES, "verify"):
        sub = cmds.add_parser(name)
        sub.add_argument("cycle")
        if name == "begin":
            sub.add_argument("--test", required=True)
            sub.add_argument("--case", required=True)
            sub.add_argument("--assert-line", type=int, help="line of the target Python assert")
            sub.add_argument(
                "--input",
                action="append",
                default=[],
                help="extra frozen config or synthetic test input",
            )
        if name == "refactor":
            sub.add_argument("--refactor-note", default="", help="why the changes preserve behavior")
        if name == "verify":
            sub.add_argument("--archived", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.phase == "history":
            print(local(Path("docs/qa/tdd-history.json")).read_text())
            return 0
        check(re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", args.cycle), "invalid cycle")
        root = local(BASE / args.cycle)
        if args.phase == "begin":
            check(
                re.fullmatch(PY, args.test) or re.fullmatch(TS, args.test),
                "invalid test",
            )
            check(args.case.strip(), "name a failing case")
            check(
                args.assert_line is None or (args.test.endswith(".py") and args.assert_line > 0),
                "invalid assertion line",
            )
            local(Path(args.test))
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if args.phase == "verify":
            # Each completed stage is published by rename, never edited in place.
            record(args, root)
            return 0
        with local(root / ".lock").open("a" if args.phase == "begin" else "r") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if args.phase == "begin":
                check(
                    not any(local(root / name).exists() for name in PHASES),
                    "cycle already started",
                )
                local(root / "objects").mkdir(exist_ok=True)
            record(args, root)
        return 0
    except (OSError, ValueError, ET.ParseError, KeyError, TypeError, SyntaxError) as error:
        print(f"TDD: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
