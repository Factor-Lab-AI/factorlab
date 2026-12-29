#!/usr/bin/env python3
"""Test a trusted FactorLab project in a temporary, locked-environment Studio."""

from __future__ import annotations

import argparse
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
import filecmp
import http.client
import json
import math
import os
from pathlib import Path
import re
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import tomllib
from urllib.parse import urlencode

LAYERS = {"L2": "factors", "L3": "models", "L4": "strategies"}
SHA256 = re.compile("[0-9a-f]{64}")
PAGE_SIZE = 100
MAX_PAGES = 1000


def arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, help="Trusted business project with a .venv installation")
    parser.add_argument("--run", help="Require the exact current run instead of a new isolated preflight")
    parser.add_argument("--input", action="append", default=[], type=Path,
                        help="Project-relative data file to stage, e.g. data/bars.csv (repeatable)")
    parser.add_argument("--strategy", required=True, help="Expected winning Rule ID in the replay")
    parser.add_argument("--trial", action="append", nargs=3, default=[], metavar=("LAYER", "ID", "JSON"),
                        help="Additional candidate with JSON parameters, e.g. L2 drift '{\"lookback\": 3}'")
    parser.add_argument("--expect-no-fills", action="store_true", help="Require a completed flat replay")
    parser.add_argument("--first-buy", action="store_true", help="Verify first buy against its opening quote")
    return parser.parse_args()


class Failure(Exception):
    """Only report a public code and the affected operation."""

    def __init__(self, code: str, stage: str, plugin: str = ""):
        self.detail = {"error": code, "stage": stage}
        if plugin and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", plugin):
            self.detail["plugin"] = plugin
        super().__init__(code)


def require(ok: bool, code: str, stage: str) -> None:
    if not ok:
        raise Failure(code, stage)


def public_code(value: object, fallback: str) -> str:
    return value if isinstance(value, str) and re.fullmatch("[A-Z][A-Z0-9_]{1,80}", value) else fallback


def scratch_parent(project: Path) -> Path:
    """Reject a protected TMPDIR before tempfile probes it with a write."""
    configured = tempfile.tempdir or os.getenv("TMPDIR") or os.getenv("TEMP") or os.getenv("TMP")
    parent = Path(configured or tempfile.gettempdir()).resolve()
    root = project.resolve()
    require(not parent.is_relative_to(root) or parent.is_relative_to(root / "var/acceptance"),
            "UNSAFE_TEMP", "stage")
    return parent


class Installed:
    """Always use the business project's interpreter, including in the isolated copy."""

    def __init__(self, project: Path, home: Path):
        self.project = project.resolve()
        self.home = home.resolve()
        python = self.project / ".venv/bin/python"
        require(python.is_file(), "ENVIRONMENT_MISSING", "check")
        self.command = [str(python), "-I", "-B", "-m", "factorlab"]
        self.env = {"HOME": str(home), "CODEX_HOME": str(home / "codex"), "TMPDIR": str(home), "PATH": "/usr/bin:/bin",
                    "LANG": "en_US.UTF-8", "FACTORLAB_ENABLE_MODEL_CALLS": "0"}

    def cli(self, project: Path, command: str, *args: str) -> dict:
        result = subprocess.run([*self.command, command, *args], cwd=project, env=self.env,
                                capture_output=True, timeout=120)
        if result.returncode:
            code = json.loads(result.stderr).get("error")
            raise Failure(public_code(code, "CLI_FAILED"), command)
        return json.loads(result.stdout)

    @contextmanager
    def studio(self, project: Path, *, run_id: str | None = None,
               inputs: Sequence[Path] = ()) -> Iterator[Studio]:
        """Open a disposable view, even for callers that pass the business root directly."""
        require(not project.is_symlink() and project.resolve() == self.project, "WRONG_PROJECT", "studio")
        with published_studio(self.project, run_id=run_id, inputs=inputs) as view:
            yield view

    @contextmanager
    def _serve(self, project: Path) -> Iterator[Studio]:
        """Only launch on a previously prepared project inside this private workspace."""
        require(project.resolve() == self.home / "project" and project.resolve() != self.project,
                "UNSAFE_STUDIO_ROOT", "studio")
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        command = [*self.command, "studio", "--port", str(port), "--seconds", "0.1"]
        with subprocess.Popen(command, cwd=project, env=self.env, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as server:
            try:
                # Only contact the port after this child has acquired the socket and the run lock.
                ready, _, _ = select.select([server.stdout], [], [], 30)
                url = f"http://127.0.0.1:{port}/studio/"
                require(bool(ready) and url.encode() in server.stdout.readline()
                        and server.poll() is None, "STUDIO_START_FAILED", "studio")
                yield Studio(port)
            finally:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


def local_file(root: Path, relative: Path) -> Path:
    source = root / relative
    require(not relative.is_absolute() and ".." not in relative.parts
            and source.resolve() == source and source.is_file(), "UNSAFE_INPUT", "stage")
    return source


def stage(root: Path, target: Path, files: list[Path], run: dict | None) -> dict:
    """Copy only registered code, explicit inputs and optionally one verified run."""
    config = tomllib.loads((root / "factorlab.toml").read_text(encoding="utf-8"))
    names = ["factorlab.toml", "pyproject.toml", "requirements.lock",
             "configs/research.toml", "configs/replay.toml", f"production/{config['source']['module']}.py"]
    for group in LAYERS.values():
        names.extend(f"{group}/{item['module']}.py" for item in config[group])
    if (root / "framework-wheel.sha256").exists():
        _, wheel = (root / "framework-wheel.sha256").read_text(encoding="ascii").split()
        names.extend(["framework-wheel.sha256", ".factorlab/" + wheel])
    for path in files:
        require(path.is_relative_to("data"), "UNSAFE_INPUT", "stage")
    for relative in [*map(Path, names), *files]:
        origin = local_file(root, relative)
        dest = target / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(origin, dest)
    if run:
        key = Path("artifacts/runs") / run["run_id"]
        shutil.copytree(root / key, target / key, symlinks=True)
        shutil.copyfile(root / "artifacts/current.json", target / "artifacts/current.json")
    return config


@contextmanager
def published_studio(project: Path, *, run_id: str | None = None,
                     inputs: Sequence[Path] = ()) -> Iterator[Studio]:
    """Serve a verified copy of the selected release, never the original state directory."""
    require(not project.is_symlink() and (project / "factorlab.toml").is_file(), "PROJECT_NOT_FOUND", "check")
    project = project.resolve()
    with tempfile.TemporaryDirectory(prefix="factorlab-view-", dir=scratch_parent(project)) as folder:
        home = Path(folder).resolve()
        client = Installed(project, home)
        current = client.cli(project, "verify")
        require(run_id is None or run_id == current["run_id"], "RUN_MISMATCH", "verify")
        target = home / "project"
        stage(project, target, list(inputs), current)
        require(client.cli(target, "verify", "--run", current["run_id"]) == current,
                "RUN_MISMATCH", "verify")
        with client._serve(target) as view:
            options = view.request("/api/studio/options")
            require(all(options.get(k) == v for k, v in current.items()), "RUN_MISMATCH", "studio")
            view.options = options
            yield view
        require(client.cli(project, "verify") == current, "RUN_MISMATCH", "verify")


class Studio:
    """Loopback only. Session credentials stay in memory."""

    def __init__(self, port: int):
        self.port = port
        self.options: dict = {}
        self.headers = {"Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json"}
        self.request("/studio/")
        session = self.request("/api/session")
        self.headers[session["csrf_header"]] = session["csrf_token"]

    def request(self, path: str, payload: dict | None = None):
        client = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        try:
            body = json.dumps(payload, allow_nan=False) if payload is not None else None
            client.request("POST" if body else "GET", path, body, self.headers)
            response = client.getresponse()
            raw = response.read()
            if response.status != 200:
                raise Failure(public_code(json.loads(raw).get("code"), "HTTP_FAILED"), "studio")
            if path == "/studio/":
                require(b"/studio/assets/" in raw, "STUDIO_ASSETS_MISSING", "studio")
                return
            if path == "/api/session":
                self.headers["Cookie"] = response.getheader("Set-Cookie").split(";", 1)[0]
            return json.loads(raw)
        finally:
            client.close()

    def page(self, sha: str, name: str, number: int = 1, size: int = 100) -> dict:
        query = urlencode(dict(release_sha256=sha, table=name, page=number, page_size=size))
        data = self.request("/api/artifacts/table?" + query)
        require(isinstance(data, dict) and data.get("release_sha256") == sha and data.get("table") == name,
                "WRONG_RELEASE", name)
        return data

    def table(self, sha: str, name: str, *, max_pages: int = MAX_PAGES) -> list[dict]:
        """Pin the first page's count and metadata. Never request an empty sentinel page."""
        require(type(max_pages) is int and 1 <= max_pages <= 10_000_000, "PAGE_LIMIT", name)
        deadline = time.monotonic() + 120

        def fetch(number: int) -> tuple[list[dict], tuple]:
            require(time.monotonic() < deadline, "TIMEOUT", name)
            data = self.page(sha, name, number, PAGE_SIZE)
            require(time.monotonic() < deadline, "TIMEOUT", name)
            total = data.get("total")
            require(type(total) is int and total >= 0 and type(data.get("page")) is int and data["page"] == number
                    and type(data.get("page_size")) is int and data["page_size"] == PAGE_SIZE,
                    "INVALID_PAGE", name)
            require(total <= max_pages * PAGE_SIZE, "PAGE_LIMIT", name)
            identity = tuple(data.get(k) for k in ("kind", "name", "version"))
            columns, keys = data.get("columns"), data.get("key")
            require(data.get("release_sha256") == sha and data.get("table") == name
                    and all(isinstance(x, str) and x for x in identity) and isinstance(columns, list)
                    and isinstance(keys, list) and bool(keys) and all(isinstance(k, str) for k in columns + keys)
                    and len(set(columns)) == len(columns) and set(keys) <= set(columns),
                    "INVALID_TABLE", name)
            if name == "factor_value":
                require(keys == ["name", "sid", "signal_at"] and {"value", "available_at", "reason"} <= set(columns),
                        "INVALID_TABLE", name)
            batch = data.get("items")
            remaining = total - (number - 1) * PAGE_SIZE
            require(isinstance(batch, list) and len(batch) == min(PAGE_SIZE, remaining),
                    "INCOMPLETE_TABLE", name)
            return batch, (total, identity, tuple(columns), tuple(keys))

        batch, frozen = fetch(1)
        total, _, columns, keys = frozen
        fields = set(columns)
        items = []
        previous = None
        pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        for number in range(1, pages + 1):
            if number > 1:
                batch, metadata = fetch(number)
                require(metadata == frozen, "TABLE_CHANGED", name)
                require(batch != items[-PAGE_SIZE:], "REPEATED_PAGE", name)
            for row in batch:
                require(isinstance(row, dict) and row.keys() == fields, "INVALID_ROW", name)
                if name == "factor_value":
                    key = tuple(row[k] for k in keys)
                    require(all(isinstance(x, str) and x for x in key) and (previous is None or key > previous),
                            "INVALID_ROW_ORDER", name)
                    previous = key
            items.extend(batch)
        require(len(items) == total, "INCOMPLETE_TABLE", name)
        return items

    def start(self, resource: str, payload: dict, key: str) -> dict:
        path = "/api/studio/" + resource
        receipt = self.request(path, {"action": "start", "command_id": key, "payload": payload})
        is_job = resource == "jobs"
        identity = receipt["run_id" if is_job else "account_id"]
        until = time.monotonic() + 120
        while time.monotonic() < until:
            detail = self.request(path + "/" + identity)
            if detail["state"] not in ("queued", "running"):
                return detail
            time.sleep(0.2)
        raise Failure("TIMEOUT", resource)


def selections(catalog: dict, config: dict, extra: list[list[str]]) -> list[tuple[str, str, dict]]:
    """Exercise every plugin's defaults, plus explicitly requested parameter sets."""
    selected = {}
    for layer, group in LAYERS.items():
        expected = [(spec["id"], spec["version"], spec.get("search", {})) for spec in config[group]]
        actual = [(item["id"], item["version"], item["choices"]) for item in catalog[layer]]
        require(actual == expected, "CATALOG_MISMATCH", layer)
        for item in catalog[layer]:
            selected[layer, item["id"]] = [item["params"]]
    for layer, plugin, raw in extra:
        if (layer, plugin) not in selected:
            raise Failure("INVALID_PLUGIN", "catalog")
        try:
            params = json.loads(raw)
        except ValueError:
            raise Failure("INVALID_PARAMS", layer, plugin) from None
        variants = selected[layer, plugin]
        if not isinstance(params, dict) or not params.keys() <= variants[0].keys():
            raise Failure("INVALID_PARAMS", layer, plugin)
        variants.append({**variants[0], **params})
    return [(layer, name, params) for (layer, name), variants in selected.items() for params in variants]


def run_trial(studio: Studio, run: dict, layer: str, plugin: str, params: dict, index: int, seed: int) -> dict:
    payload = dict(name=f"Check {layer} {plugin}", layer=layer, dataset="project", generations=1,
                   iterations=1, candidates=1, patience=0, min_delta=0.0, budget=1, seed=seed,
                   profile_id="", params={"plugin": plugin, **params})
    try:
        job = studio.start("jobs", payload, f"trial-{index}")
    except Failure as exc:
        raise Failure(exc.detail["error"], layer, plugin) from None
    if job["state"] != "completed" or len(job["trials"]) != 1:
        raise Failure("TRIAL_FAILED", layer, plugin)
    trial, = job["trials"]
    score = trial["score"]
    if trial.get("error") or type(score) not in (int, float) or not math.isfinite(score):
        raise Failure(public_code(trial.get("error"), "NO_SCORE"), layer, plugin)
    metrics = trial["metrics"]
    if (metrics["plugin"] != plugin or job["config"]["layer"] != layer or metrics["params"] != params
            or job["config"]["seed"] != seed or job["config"]["params"] != payload["params"]
            or metrics["inputs"] != run["releases"] or metrics["scope"] != "search"
            or not SHA256.fullmatch(metrics["release_sha256"])):
        raise Failure("TRIAL_MISMATCH", layer, plugin)
    return dict(layer=layer, plugin=plugin, params=params, score=score, seed=job["config"]["seed"],
                release_sha256=metrics["release_sha256"])


def first_buy(book: dict, plan: dict) -> dict:
    """Independently price the first buy using the confirmed L1 execution print."""
    fill = next((row for row in book["fills"] if row["side"] == "buy"), None)
    require(fill is not None, "FIRST_BUY_MISSING", "L5")
    execution = fill["row_trace"]["execution"]
    require(execution["sid"] == fill["sid"] and execution["open_at"] == fill["at"],
            "QUOTE_MISMATCH", "L5")
    price = execution["execution_open"]
    fill_price = price * (1.0 + plan["slippage_bps"] / 10000.0)
    fee = fill["quantity"] * fill_price * (plan["fee_bps"] / 10000.0)
    require(price == fill["price"] and abs(fill_price - fill["fill_price"]) <= 1e-12
            and abs(fee - fill["fee"]) <= 1e-12, "BUY_COST_MISMATCH", "L5")
    return {key: fill[key] for key in ("fill_id", "sid", "quantity", "price", "fill_price", "fee")}


def check_replay(studio: Studio, plan: dict, run: dict, simulation: str, rule: str,
                 *, include_buy: bool = False) -> dict:
    book = studio.start("books", dict(plan, name="Skill verification", mode="replay", frequency="1d"),
                        "replay")
    require(book["state"] == "stopped" and book["seq"] == book["event_count"] > 0
            and book["strategy_sha"] == plan["strategy_sha"], "INCOMPLETE_REPLAY", "L5")
    fills = studio.table(simulation, "fill")
    nav = studio.table(simulation, "nav")
    require(len(book["fills"]) == len(fills) == run["fills"]
            and len(book["nav_history"]) == len(nav) == book["seq"], "REPLAY_COUNT_MISMATCH", "L5")
    # Ledger order within each event is by fill ID; the archive stores execution order.
    by_id = {fill["fill_id"]: fill for fill in book["fills"]}
    for archived in fills:
        expected = json.loads(archived["detail"])
        actual = by_id.pop(expected["fill_id"], {})
        require(all(actual.get(k) == v for k, v in expected.items()), "FILL_MISMATCH", "L5")
        trace = actual["row_trace"]
        require(trace["complete"] and trace["strategy"]["rule"] == rule
                and trace["decision"]["decision_id"] == archived["decision_id"]
                and trace["project"]["run_id"] == run["run_id"], "INCOMPLETE_TRACE", "L5")
    for event, expected in zip(book["nav_history"], nav, strict=True):
        require(all(event[k] == v for k, v in expected.items()), "NAV_MISMATCH", "L5")
    report = dict(events=book["seq"], fills=len(fills), traced_fills=len(fills), nav_rows=len(nav))
    if include_buy:
        report["first_buy"] = first_buy(book, plan)
    return report


def verify_data(studio: Studio, releases: dict, pins: dict, source: dict) -> dict:
    price_pin = releases[f"dataset/{source['id']}/{source['version']}"]
    counts = {name: studio.page(price_pin, name, size=1)["total"]
              for name in ("sessions", "membership", "bars", "execution")}
    reports = releases.get(f"dataset/{source['id']}_reports/{source['version']}")
    if reports:
        counts["reports"] = studio.page(reports, "reports", size=1)["total"]
    trace = studio.request("/api/trace?release_sha256=" + pins["simulation"])
    linked = {node["release_sha256"] for node in trace["nodes"] if node["available"]}
    # An optional reports release may be present without being consumed by this chain.
    require(not trace["missing"] and trace["root"] == pins["simulation"]
            and {price_pin, *pins.values()} <= linked <= set(releases.values()), "LINEAGE_MISMATCH", "L1")
    return counts


def verify_features(studio: Studio, model_pin: str, models: list[dict], features: list[str]) -> None:
    bindings = studio.table(model_pin, "feature_binding")
    expected = {(model["id"], model["version"], fold) for model in models
                for fold in ("search", "decision")}
    require({(row["plugin"], row["plugin_version"], row["fold"]) for row in bindings} == expected
            and all(json.loads(row["feature_names"]) == features for row in bindings),
            "FEATURE_MISMATCH", "L3")


def inspect_studio(studio: Studio, run: dict, config: dict, workspace: Path, args: argparse.Namespace) -> dict:
    options = studio.request("/api/studio/options")
    require(all(options[k] == v for k, v in run.items()), "RUN_MISMATCH", "studio")
    releases = run["releases"]
    pins = {key.split("/")[0]: sha for key, sha in releases.items() if not key.startswith("dataset/")}
    counts = verify_data(studio, releases, pins, config["source"])
    research = tomllib.loads((workspace / "configs/research.toml").read_text())
    replay = tomllib.loads((workspace / "configs/replay.toml").read_text())
    verify_features(studio, pins["model"], config["models"], research["features"])
    version, = studio.table(pins["strategy"], "strategy_version")
    require(version["rule"] == args.strategy, "WRONG_STRATEGY", "L4")
    require(version["signal"] == research["signal"], "WRONG_SIGNAL", "L4")
    plan, = studio.request("/api/studio/plans")
    require(plan["strategy_sha"] == pins["strategy"] and all(plan[k] == v for k, v in replay.items()),
            "PLAN_MISMATCH", "L5")
    require((run["fills"] == 0) == args.expect_no_fills, "UNEXPECTED_FILLS", "L5")
    variants = selections(options["catalog"], config, args.trial)
    trials = [run_trial(studio, run, layer, name, params, index, research["seed"])
              for index, (layer, name, params) in enumerate(variants)]
    result = check_replay(studio, plan, run, pins["simulation"], args.strategy,
                          include_buy=getattr(args, "first_buy", False))
    return dict(project_id=run["project_id"], run_id=run["run_id"], releases=releases,
                source_sha256=run["source_sha256"], data_rows=counts,
                source=config["source"]["id"], strategy=args.strategy, signal=version["signal"],
                features=research["features"], trials=trials, **result)


def verify(args: argparse.Namespace) -> dict:
    root = args.project.expanduser()
    require(not root.is_symlink() and (root / "factorlab.toml").is_file(), "PROJECT_NOT_FOUND", "check")
    root = root.resolve()
    with tempfile.TemporaryDirectory(prefix="factorlab-verify-", dir=scratch_parent(root)) as tmp:
        target = Path(tmp) / "project"
        installed = Installed(root, Path(tmp))
        checked = installed.cli(root, "check")
        active = None
        if args.run is not None:
            active = installed.cli(root, "verify")
            require(active["run_id"] == args.run, "RUN_MISMATCH", "verify")
            require(active["project_sha256"] == checked["project_sha256"], "PROJECT_CHANGED", "check")
        config = stage(root, target, args.input, active)
        # Even a valid historical receipt cannot prove today's input data still works.
        run = installed.cli(target, "run")
        require(run["project_sha256"] == checked["project_sha256"], "PROJECT_CHANGED", "run")
        require(not active or active == run, "INPUT_CHANGED", "run")
        require(installed.cli(target, "verify", "--run", run["run_id"]) == run, "RUN_MISMATCH", "verify")
        with installed._serve(target) as studio:
            result = inspect_studio(studio, run, config, target, args)
        require(installed.cli(root, "check") == checked, "PROJECT_CHANGED", "check")
        require(not active or installed.cli(root, "verify") == active, "RUN_MISMATCH", "verify")
        for path in args.input:
            require(filecmp.cmp(local_file(root, path), target / path, shallow=False), "INPUT_CHANGED", "run")
        return {"scope": "published" if active else "preflight", **result}


def main() -> int:
    try:
        report = verify(arguments())
    except Failure as exc:
        error = exc.detail
    except (subprocess.TimeoutExpired, TimeoutError):
        error = {"stage": "verify", "error": "TIMEOUT"}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, http.client.HTTPException):
        error = {"stage": "verify", "error": "INVALID_PROJECT_OR_RESPONSE"}
    else:
        print(json.dumps(report, allow_nan=False))
        return 0
    print(json.dumps(error), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
