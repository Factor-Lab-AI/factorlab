

import json
from datetime import datetime
from test_project_collector_core_runtime import (
    root, RUN, SPEC, CODE, ROWS, outcome, folder, collect_source, save_collector,
    get_collector, list_collectors, preview_collector, store, collection_rows,
)


def test_success(root):
    pin = save_collector(root, SPEC, CODE)
    result = collect_source(root, pin, run_id=RUN)
    attempt = result.get("last_attempt") or {}
    assert (result.get("collected"), result.get("status"), attempt.get("status"),
            attempt.get("error_code", "absent"), bool(attempt.get("at"))) == (
        True, "collected", "collected", None, True
    )


def test_registration(root):
    pin = save_collector(root, SPEC, CODE)
    result = collect_source(root, pin)
    receipt = json.loads((folder(root, pin) / "receipt.json").read_bytes())["receipt"]
    assert len(receipt["releases"]) == 1 and receipt["last_attempt"] == result["last_attempt"]


def test_latest(root):
    pin = save_collector(root, SPEC, CODE)
    result = collect_source(root, pin)
    info = result.get("latest") or {}
    assert (info.get("table"), info.get("columns"), info.get("row_count"),
            len(info.get("release_sha256", "")), info.get("collected_at")) == (
        "quotes", SPEC["columns"], 2, 64, result["last_attempt"]["at"]
    )


def test_range(root):
    pin = save_collector(root, SPEC, CODE)
    result = collect_source(root, pin)
    item = get_collector(root, RUN, pin)
    assert item == result and list_collectors(root, RUN) == [
        {k: v for k, v in result.items() if k != "script"}
    ]
    info = item["latest"]
    assert (info.get("start"), info.get("end")) == ("2026-01-02", "2026-01-05")
