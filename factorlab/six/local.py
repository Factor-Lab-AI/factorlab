"""Read a pinned replay plan and advance its paper account outside HTTP requests."""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

from factorlab.io.artifacts import describe, read_rows

from .binding import evaluation_ref, verify_replay
from .control import Controller


def plans(root: Path, book: Path, release_sha: str) -> dict:
    manifest = describe(book, expected_sha=release_sha)
    if manifest["kind"] != "simulation":
        raise ValueError("NOT_A_SIMULATION")
    (strategy,) = [ref for ref in manifest["inputs"] if ref["kind"] == "strategy"]
    key = f"strategy/{strategy['name']}/{strategy['version']}"
    if not (root / key).resolve().is_relative_to(root.resolve()):
        raise ValueError("INVALID_PLAN")
    pin = strategy["release_sha256"]
    source = describe(root / key, expected_sha=pin)
    (entry,) = read_rows(book, "replay", columns=["request", "report"], expected_sha=release_sha)
    request = json.loads(entry["request"])
    report = json.loads(entry["report"])
    verify_replay(root / key, pin, evaluation_ref(root / key, pin), request, report)
    request["refs"] = {r["name"]: r["release_sha256"] for r in source["inputs"] + source["roots"]}
    request["refs"]["replay"] = release_sha
    return {key: (pin, request)}


class LocalClock:
    """Replay previously sealed events on a local interval, stopping on a worker error."""

    def __init__(self, controller: Controller, seconds: float) -> None:
        if not 0 < seconds < 86400:
            raise ValueError("INVALID_INTERVAL")
        self.closed = threading.Event()
        self.seconds = seconds
        self.controller = controller
        self.thread = threading.Thread(target=self._run, name="paper-clock", daemon=True)

    def _run(self):
        while not self.closed.wait(self.seconds):
            try:
                self.controller.tick()
            except Exception:
                logging.exception("Paper clock halted, snapshot retained")
                self.closed.set()

    def __enter__(self) -> LocalClock:
        self.thread.start()
        return self

    def __exit__(self, *args) -> None:
        self.closed.set()
        self.thread.join()


def application(base: Path, pin: str):
    """Construct the local application without starting an event loop."""
    from factorlab.simulation import SimulationAccount
    from factorlab.web.six import create_app

    root = base / "published"

    def account(path):
        return SimulationAccount.open(path) if path.exists() else SimulationAccount.create(path)

    catalog = plans(root, root / "simulation/demo_ledger/v1", pin)
    controller = Controller(root, base / "private", account, catalog)
    return create_app(root, controller)


def serve(base: Path, pin: str, port: int, seconds: float) -> None:
    import uvicorn

    app = application(base, pin)
    with LocalClock(app.state.controller, seconds):
        uvicorn.run(app, host="127.0.0.1", port=port)
