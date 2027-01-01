"""Compose the local Studio with one verified project and one paper replay."""

from __future__ import annotations

import fcntl
import json
import hashlib
import math
import socket
import threading
import time
from contextlib import ExitStack, asynccontextmanager, contextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Callable, Iterator

from factorlab import diagnostics
from factorlab.diagnostics.studio import StudioDiagnostics
from factorlab.jobs.registry import Registry, check_parameters, digest
from factorlab.jobs.studio import Jobs
from factorlab.locks import project_lock
from factorlab.project import Project, load_project, safe
from factorlab.public_errors import public_code
from factorlab.runs import Run, verify
from factorlab.scaffold import ProjectError

from .books import Books
from .authoring import Production
from .assistant.service import Assistant
from .control import Controller
from .hypotheses import Hypotheses
from . import model_runs, planning
from .trials import evaluate

_CLEANUP_INTERVAL = 3600.0


def _state(root: Path, run: Run) -> Path:
    path = safe(root, "artifacts", "state", run.summary["run_id"])
    if path.exists() and any(p.is_symlink() for p in path.rglob("*")):
        raise ProjectError("UNSAFE_PROJECT_PATH")
    return path


def _bind(state: Path, run: Run, *, initialize: bool = False) -> None:
    if initialize:
        state.mkdir(parents=True, exist_ok=True)
    marker = state / "binding.json"
    binding = {k: run.summary[k] for k in ("project_id", "run_id", "releases")}
    if initialize and not marker.exists() and not any(state.iterdir()):
        with marker.open("x", encoding="utf-8") as stream:
            json.dump(binding, stream, sort_keys=True)
    if not marker.is_file() or json.loads(marker.read_bytes()) != binding:
        raise ProjectError("STATE_MISMATCH")


def _plan(key: str, sha: str, request: dict) -> dict:
    events = request["events"]
    end = date.fromisoformat(events[-1]["at"][:10]) + timedelta(days=1)
    return dict(strategy=key, strategy_sha=sha, benchmark=request["benchmark"],
                start=events[0]["at"][:10], end_excl=end.isoformat(),
                initial_cash=request["initial_cash"], timezone=request["timezone"],
                fee_bps=request["fee_bps"], slippage_bps=request["slippage_bps"],
                symbols=sorted({sid for e in events for sid in e["prices"]}))


@contextmanager
def _owner(root: Path, run: Run, busy: str = "STUDIO_BUSY") -> Iterator[None]:
    """Hold a run's single writer lease before touching its mutable state."""
    path = safe(root, "artifacts", f".studio-{run.summary['run_id']}.lock")
    with path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ProjectError(busy) from None
        run.check_current(root)
        yield


class Runtime:
    prepare_job = model_runs.prepare_job
    model_detail = model_runs.model_detail
    queue_retry = model_runs.queue
    bridge = model_runs.advance

    def public_options(self) -> dict:
        from factorlab.jobs import providers

        return {**self.options, "hypothesis_generation": providers.calls_enabled()}

    def channels(self) -> list[dict]:
        from factorlab.jobs.agents import catalog

        return catalog(self.registry)

    def team(self) -> dict:
        from factorlab.jobs import team

        return team.load(self.state)

    def extra(
        self, resource: str, action: str, payload: dict, command_id: str
    ) -> tuple[str, dict]:
        from factorlab.jobs import providers, team

        if resource == "team" and action == "save" and set(payload) == {"roles"}:
            roles = payload["roles"]
            for pid in roles.values() if isinstance(roles, dict) else ():
                if isinstance(pid, str) and pid not in ("", "manual"):
                    self.registry.profile(pid)
            return "team", team.save(self.state, roles, command_id)
        if (
            resource == "team"
            and action in ("check", "probe")
            and set(payload) == {"profile_id"}
            and isinstance(payload["profile_id"], str)
        ):
            key = payload["profile_id"]
            profile = self.registry.profile(key)
            if action == "probe" and not providers.calls_enabled():
                return key, providers.disabled_result()
            if not self.registry.agent_enabled(profile):
                return key, dict(ok=True, ready=False, reason="AGENT_DISABLED")
            result = providers.check(profile, probe=action == "probe")
            return key, {"ok": True, **result}
        raise ValueError("INVALID_COMMAND")

    def __init__(self, project: Project, run: Run, state: Path):
        self.project, self.run, self.state = project, run, state
        self.diagnostics = StudioDiagnostics(project.root, run.summary["run_id"])
        self.stopping = lambda: False
        _bind(state, run, initialize=True)
        self.registry = Registry(state, project_root=project.root, project_id=run.summary["project_id"])
        self.production = Production(self)
        self.assistant = Assistant(self)
        self.jobs = Jobs(state, self.evaluate)
        self.jobs.handoff_binding = self.handoff_binding
        self.jobs.plan_candidate = self.plan_candidate
        plans = run.plans()
        self.books = Books(run.root, state / "books", plans)
        self.plans = [_plan(key, *data) for key, data in plans.items()]
        self.options = {**run.summary, "catalog": project.catalog(), "dataset": "project"}
        self.hypotheses = Hypotheses(self)
        self.registry.recover(self)
        model_runs.recover(self)
        jobs = self.jobs.list()
        if any(j["completed"] or j["state"] != "queued" for j in jobs):
            self.registry.notify("jobs", jobs)

    def check_scope(self) -> None:
        """Refuse stale services and replaced mutable stores before accessing them."""
        try:
            root = self.project.root
            if root.is_symlink() or _state(root, self.run) != self.state:
                raise ValueError("STATE_MISMATCH")
            _bind(self.state, self.run)
            self.run.check_current(root)
            self.project.check_files()
        except (OSError, ValueError):
            raise ValueError("PROJECT_CONFLICT") from None

    def check_binding(self) -> None:
        """Additionally verify the entire immutable run before writes and jobs."""
        self.check_scope()
        try:
            if verify(self.project.root).summary != self.run.summary:
                raise ValueError("RUN_MISMATCH")
        except (OSError, ValueError):
            raise ValueError("PROJECT_CONFLICT") from None

    def plan_candidate(self, config: dict, context: dict, prior: list[dict]) -> dict:
        return planning.candidate(self.options, config, context, prior)

    def validate_stage(self, run: dict, proposal: dict) -> None:
        planning.check_reply(run["config"], run["handoff"]["context"], proposal, self.options)

    def handoff_binding(self, config: dict, context: dict, key: str) -> dict:
        layer = config["layer"]
        item = next(p for p in self.options["catalog"][layer] if p["id"] == config["params"]["plugin"])
        allowed = {name: {"enum": values} for name, values in item["choices"].items()}
        binding = dict(version=1, run_id=context["run_id"], index=context["index"], handoff_id=key,
                    generation=context["generation"], iteration=context["iteration"],
                    candidate=context["candidate"], layer=layer, purpose="search",
                    dataset="project", config_sha256=digest(config), inputs=self.options["releases"],
                    project_id=self.options["project_id"], plugin=item["id"], allowed=allowed)

        if "design" in config:
            binding.update(project_run_id=self.options["run_id"], plugin_version=item["version"])
            return planning.stage_binding(config, context, binding, self.options)
        return binding

    def verify_handoff(self, run: dict, key: str) -> None:
        handoff = run.get("handoff")
        if not handoff or handoff["handoff_id"] != key:
            raise ValueError("HANDOFF_MISMATCH")
        context = handoff["context"]
        if (context.get("binding") != self.handoff_binding(run["config"], context, key)
                or context["run_id"] != run["run_id"] or context["index"] != run["completed"]):
            raise ValueError("HANDOFF_MISMATCH")

    def evaluate(self, config: dict, context: dict) -> dict:
        self.check_binding()
        config = self.registry.validate(config, self.options)
        if context["proposal"]:
            check_parameters(config, context["proposal"], self.options, proposal=True)
        try:
            return evaluate(self.state, self.project, self.run, self.options, config, context)
        except (Exception, SystemExit):
            raise ValueError("EVALUATION_FAILED") from None

    def advance(self) -> None:
        self.check_scope()
        result = self.jobs.step()
        if result.get("action") not in ("idle", "waiting", "busy"):
            self.registry.notify("jobs", self.jobs.list())
            failed = result.get("state") == "failed" or result.get("ok") is False
            job = result.get("run_id")
            reference = hashlib.sha256(job.encode()).hexdigest() if isinstance(job, str) and job else ""
            diagnostics.emit(
                "worker.tick", worker="advance", resource="jobs",
                object_ref=reference,
                status=result.get("state"), action=result.get("action"),
                level="ERROR" if failed else "INFO",
                code=public_code(result.get("error"), "EVALUATION_FAILED") if failed else "",
            )

    def tick(self) -> None:
        self.check_scope()
        before = self.books.list()
        if not before:
            return
        self.check_binding()
        self.books.tick()
        after = self.books.list()
        self.registry.notify("books", after)
        if after != before:
            diagnostics.emit("worker.tick", worker="tick", resource="books",
                             status="advanced", item_count=len(after))

    @contextmanager
    def workers(self, seconds: float) -> Iterator[None]:
        """The process that owns the state lock owns the paper and research clocks."""
        if not math.isfinite(seconds) or seconds < 0.1:
            raise ValueError("INVALID_INTERVAL")
        with _owner(self.project.root, self.run, "ALREADY_RUNNING"), self._clocks(seconds):
            yield

    @contextmanager
    def _clocks(self, seconds: float) -> Iterator[None]:
        stop = threading.Event()
        root = self.project.root
        run_id = self.run.summary["run_id"]
        began = time.monotonic()

        def maintain() -> None:
            self.check_scope()
            result = diagnostics.sweep(root)
            if not result["ok"]:
                errors = result.get("errors") or ["LOG_CLEANUP_FAILED"]
                raise ValueError(public_code(errors[0], "LOG_CLEANUP_FAILED"))

        def observe(name: str, port: Callable, previous: str) -> str:
            try:
                port()
            except Exception as exc:
                code = public_code(str(exc), "WORKER_FAILED") if isinstance(exc, ValueError) else "WORKER_FAILED"
                if previous != code:
                    diagnostics.emit("worker.error", level="ERROR", worker=name, status="failed", code=code)
                return code
            if previous:
                diagnostics.emit("worker.recover", worker=name, status="recovered")
            return ""

        self.check_scope()
        with diagnostics.bind(root, run_id=run_id) as service_trace:
            startup_error = observe("maintenance", maintain, "")
            diagnostics.emit("server.start", status="started")

        def loop(name: str, port: Callable, interval: float) -> None:
            last_failure = startup_error if name == "maintenance" else ""
            while not stop.wait(interval):
                with diagnostics.bind(root, run_id=run_id):
                    last_failure = observe(name, port, last_failure)

        tasks = (("tick", self.tick, seconds), ("advance", self.advance, 0.35),
                 ("bridge", self.bridge, 0.5), ("maintenance", maintain, _CLEANUP_INTERVAL))
        threads = [threading.Thread(target=loop, args=task, name="studio-" + task[0]) for task in tasks]
        try:
            for thread in threads:
                thread.start()
            yield
        finally:
            stop.set()
            for thread in threads:
                if thread.ident is not None:
                    thread.join()
            with diagnostics.bind(root, run_id=run_id, trace_id=service_trace):
                diagnostics.emit("server.stop", status="stopped",
                                 duration_ms=int((time.monotonic()-began)*1000))


def _dist() -> Path:
    packaged = Path(__file__).resolve().parents[1] / "web" / "studio_dist"
    if (packaged / "index.html").is_file():
        return packaged
    dev = Path(__file__).resolve().parents[2]
    if (dev / "frontend" / "dist" / "index.html").is_file() and (dev / "pyproject.toml").is_file():
        return dev / "frontend" / "dist"
    raise ProjectError("STUDIO_ASSETS_MISSING")


def project_app(root: Path, *, dist: Path | None = None):
    """Construct an embedded test or startup probe without starting background clocks."""
    with _owned_app(root, dist) as app:
        return app


@contextmanager
def _owned_app(root: Path, dist: Path | None = None):
    with project_lock(root, busy="STUDIO_BUSY"):
        run = verify(root)
        with _owner(root.resolve(), run):
            yield _compose(root, run, dist)


def _compose(root: Path, run: Run, dist: Path | None):
    from factorlab.simulation import SimulationAccount
    from factorlab.web.six import create_app
    from factorlab.web.six.studio import mount

    state = _state(root.resolve(), run)
    project = load_project(root)
    if project.project_sha256 != run.summary["project_sha256"]:
        raise ProjectError("PROJECT_CHANGED")
    dist = dist or _dist()
    runtime = Runtime(project, run, state)
    controller = Controller(run.root, state / "console", SimulationAccount.open, run.plans())
    app = create_app(run.root, controller, releases=run.summary["releases"],
                     project_id=run.summary["project_id"])
    mount(app, runtime, dist)
    return app


def serve(root: Path, port: int, seconds: float) -> None:
    if not 0 < port < 65536:
        raise ProjectError("INVALID_PORT")
    if not math.isfinite(seconds) or not 0.1 <= seconds < 86400:
        raise ProjectError("INVALID_INTERVAL")
    import uvicorn

    with socket.socket() as listener:
        try:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", port))
            listener.listen()
        except OSError:
            raise ProjectError("PORT_UNAVAILABLE") from None
        with _owned_app(root) as app, ExitStack() as clocks:
            clocks.enter_context(app.state.studio._clocks(seconds))
            original_lifespan = app.router.lifespan_context

            @asynccontextmanager
            async def lifespan(application):
                try:
                    async with original_lifespan(application) as state:
                        yield state
                finally:
                    # Uvicorn can re-raise SIGTERM before server.run returns.
                    # Stop workers here, retaining the outer stack for startup failures.
                    clocks.close()

            app.router.lifespan_context = lifespan
            server = uvicorn.Server(uvicorn.Config(app, port=port, access_log=False, proxy_headers=False))
            # Event streams must finish before Uvicorn can complete graceful shutdown.
            app.state.studio.stopping = lambda: server.should_exit
            print(f"FactorLab Studio   http://127.0.0.1:{port}/studio/", flush=True)
            server.run(sockets=[listener])
