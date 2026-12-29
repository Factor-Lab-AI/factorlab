"""Synthetic releases and controller stand-ins for the L6 web tests."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from factorlab.io.artifacts import Table, describe, publish, reference


def _bars_rows(multiplier: float = 1.0) -> list[dict[str, Any]]:
    rows = []
    days = ["2026-01-05T21:00:00.000000Z", "2026-01-06T21:00:00.000000Z", "2026-01-07T21:00:00.000000Z"]
    for offset, sid in enumerate(("AAA", "BBB", "CCC", "DDD")):
        for day_index, day in enumerate(days):
            rows.append({
                "sid": sid,
                "bar_end": day,
                "available_at": day.replace("21:00:00", "21:05:00"),
                "close": round((100.0 + offset * 5 + day_index) * multiplier, 4),
            })
    return rows


def _publish_release(root: Path, **kwargs: Any) -> Path:
    return publish(root, **kwargs)


def build_release_set(root: Path) -> dict[str, Any]:
    """Publish a synthetic D -> F -> M -> S -> B chain plus a second D version."""
    root.mkdir(parents=True, exist_ok=True)
    d1_path = _publish_release(
        root,
        kind="dataset",
        name="demo_daily",
        version="2026.1",
        tables={
            "bars": Table(
                columns={"sid": "text", "bar_end": "instant", "available_at": "instant", "close": "float64"},
                key=("sid", "bar_end", "available_at"),
                rows=_bars_rows(),
                role="market_bar",
            )
        },
        producer={"id": "synthetic_feed", "version": "1.0"},
        quality={"status": "pass", "limits": ["synthetic"]},
        capabilities=["daily_close"],
    )
    d2_path = _publish_release(
        root,
        kind="dataset",
        name="demo_daily",
        version="2026.2",
        tables={
            "bars": Table(
                columns={"sid": "text", "bar_end": "instant", "available_at": "instant", "close": "float64"},
                key=("sid", "bar_end", "available_at"),
                rows=_bars_rows(1.1),
                role="market_bar",
            )
        },
        producer={"id": "synthetic_feed", "version": "1.1"},
        quality={"status": "pass", "limits": ["synthetic"]},
        capabilities=["daily_close"],
    )
    d1_ref = reference(d1_path, "market", tables=["bars"])
    f1_path = _publish_release(
        root,
        kind="factor",
        name="mom20",
        version="v1",
        tables={
            "factor_value": Table(
                columns={
                    "sid": "text",
                    "signal_at": "instant",
                    "available_at": "instant",
                    "name": "text",
                    "value": "float64",
                },
                key=("sid", "signal_at", "name"),
                rows=[
                    {
                        "sid": "AAA",
                        "signal_at": "2026-01-07T21:00:00.000000Z",
                        "available_at": "2026-01-07T21:05:00.000000Z",
                        "name": "MOM_20",
                        "value": 0.05,
                    },
                    {
                        "sid": "BBB",
                        "signal_at": "2026-01-07T21:00:00.000000Z",
                        "available_at": "2026-01-07T21:05:00.000000Z",
                        "name": "MOM_20",
                        "value": -0.02,
                    },
                ],
            )
        },
        inputs=[d1_ref],
    )
    f1_ref = reference(f1_path, "factor", tables=["factor_value"])
    m1_path = _publish_release(
        root,
        kind="model",
        name="rank_linear",
        version="v1",
        tables={
            "prediction": Table(
                columns={
                    "sid": "text",
                    "signal_at": "instant",
                    "available_at": "instant",
                    "score": "float64",
                    "fold": "int64",
                    "fit_through": "instant",
                    "selection_through": "instant",
                    "is_oos": "int64",
                },
                key=("sid", "signal_at"),
                rows=[
                    {
                        "sid": "AAA",
                        "signal_at": "2026-01-07T21:00:00.000000Z",
                        "available_at": "2026-01-07T21:10:00.000000Z",
                        "score": 0.9,
                        "fold": 1,
                        "fit_through": "2026-01-01T00:00:00.000000Z",
                        "selection_through": "2026-01-01T00:00:00.000000Z",
                        "is_oos": 1,
                    }
                ],
            )
        },
        inputs=[reference(d1_path, "market", tables=["bars"]), f1_ref],
    )
    m1_ref = reference(m1_path, "prediction", tables=["prediction"])
    s1_path = _publish_release(
        root,
        kind="strategy",
        name="top2",
        version="v1",
        tables={
            "decision": Table(
                columns={"decision_at": "instant", "sid": "text", "weight": "float64"},
                key=("decision_at", "sid"),
                rows=[
                    {"decision_at": "2026-01-07T21:15:00.000000Z", "sid": "AAA", "weight": 0.5},
                    {"decision_at": "2026-01-07T21:15:00.000000Z", "sid": "BBB", "weight": 0.5},
                ],
            )
        },
        inputs=[
            reference(d1_path, "market", tables=["bars"]),
            f1_ref,
            m1_ref,
        ],
    )
    s1_ref = reference(s1_path, "strategy", tables=["decision"])
    b1_path = _publish_release(
        root,
        kind="simulation",
        name="replay",
        version="v1",
        tables={
            "fill": Table(
                columns={
                    "fill_id": "text",
                    "at": "instant",
                    "sid": "text",
                    "side": "text",
                    "quantity": "int64",
                    "price": "float64",
                    "fee": "float64",
                    "decision_ref": "text",
                },
                key=("fill_id",),
                rows=[
                    {
                        "fill_id": "f-001",
                        "at": "2026-01-08T14:30:00.000000Z",
                        "sid": "AAA",
                        "side": "buy",
                        "quantity": 10,
                        "price": 100.0,
                        "fee": 1.0,
                        "decision_ref": describe(s1_path)["release_sha256"],
                    }
                ],
            )
        },
        inputs=[s1_ref, d1_ref],
    )
    result = {
        "root": root,
        "paths": {
            "dataset": d1_path,
            "dataset_v2": d2_path,
            "factor": f1_path,
            "model": m1_path,
            "strategy": s1_path,
            "simulation": b1_path,
        },
        "shas": {},
        "refs": {},
    }
    for key, path in result["paths"].items():
        doc = describe(path)
        result["shas"][key] = doc["release_sha256"]
    result["refs"] = {
        "dataset": d1_ref,
        "factor": f1_ref,
        "model": m1_ref,
        "strategy": s1_ref,
        "simulation": s1_ref,
    }
    return result


@pytest.fixture
def release_set(tmp_path: Path) -> dict[str, Any]:
    return build_release_set(tmp_path / "releases")


class StandInController:
    """Minimal injected controller matching the frozen public port."""

    def __init__(self) -> None:
        self.status_calls = 0
        self.command_calls: list[tuple[str, dict, str]] = []
        self.status_payload: dict[str, Any] = {
            "account_id": "acc-demo",
            "state": "running",
            "revision": 3,
            "seq": 12,
            "last_event_at": "2026-01-08T21:00:00.000000Z",
            "initial_cash": 100000.0,
            "cash": 44998.0,
            "nav": 101234.5,
            "total_return": 0.012345,
            "positions": {"AAA": {"quantity": 100, "last_price": 101.0, "market_value": 10100.0}},
            "fills": [
                {
                    "fill_id": "f-001",
                    "at": "2026-01-08T14:30:00.000000Z",
                    "sid": "AAA",
                    "side": "buy",
                    "quantity": 10,
                    "price": 100.0,
                    "fee": 1.0,
                }
            ],
            "orders": [{"order_id": "o-001", "sid": "AAA", "side": "buy", "status": "filled"}],
            "nav_history": [
                {"at": "2026-01-05T21:00:00.000000Z", "nav": 100000.0, "benchmark": 100.0},
                {"at": "2026-01-06T21:00:00.000000Z", "nav": 100800.0, "benchmark": 100.4},
                {"at": "2026-01-07T21:00:00.000000Z", "nav": 100500.0, "benchmark": 100.2},
                {"at": "2026-01-08T21:00:00.000000Z", "nav": 101234.5, "benchmark": 100.9},
            ],
            "config": {"strategy": "strategy/top2/v1", "benchmark": "DEMO", "frequency": "1d"},
        }
        self.status_error: Exception | None = None
        self.command_error: Exception | None = None
        self.command_results: list[dict[str, Any]] = []
        self.command_delay: float = 0.0

    def status(self) -> dict[str, Any]:
        self.status_calls += 1
        if self.status_error is not None:
            raise self.status_error
        return copy.deepcopy(self.status_payload)

    def command(self, action: str, payload: dict, command_id: str) -> dict[str, Any]:
        import time

        self.command_calls.append((action, copy.deepcopy(payload), command_id))
        if self.command_delay:
            time.sleep(self.command_delay)
        if self.command_error is not None:
            raise self.command_error
        if self.command_results:
            result = self.command_results.pop(0)
            return copy.deepcopy(result)
        return {
            "ok": True,
            "command_id": command_id,
            "action": action,
            "state": "paused" if action == "pause" else "running",
            "revision": 4,
            "status": "accepted",
        }


@pytest.fixture
def controller() -> StandInController:
    return StandInController()


@pytest.fixture
def app_client(release_set: dict[str, Any], controller: StandInController):
    from starlette.testclient import TestClient

    from factorlab.web.six import create_app

    app = create_app(release_set["root"], controller)
    with TestClient(app) as client:
        yield client


def start_session(client) -> dict[str, str]:
    response = client.get("/api/session")
    assert response.status_code == 200, response.text
    return {
        "csrf": response.json()["csrf_token"],
        "header": response.json().get("csrf_header", "X-CSRF-Token"),
    }


def valid_start_payload() -> dict[str, Any]:
    return {
        "strategy": "strategy/top2/v1",
        "initial_cash": 100000,
        "symbols": ["AAA", "BBB"],
        "start": "2026-01-05",
        "end_excl": "2026-01-10",
        "frequency": "1d",
        "benchmark": "DEMO",
    }


def json_body(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)
