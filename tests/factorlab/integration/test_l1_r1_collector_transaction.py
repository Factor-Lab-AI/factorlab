"""Exercise registration rollback through the Studio command and core readers."""

import json
import os
import sqlite3
import subprocess
import sys
from contextlib import contextmanager

from test_l1_collector_cli import CODE, SPEC
from test_l1_inference import channel as channel, original as original, workspace as workspace
from test_l1_legacy_yfinance_transfer import _direct, _legacy
from test_project_studio import client as session, open_app

from factorlab.production.collectors import collect_source, get_collector, list_collectors, save_collector
from factorlab.six.authoring import ledger


def _scope(client):
    info = client.get("/api/studio/production").json()
    return {key: info[key] for key in ("run_id", "revision")}


def _collector_draft(client, output, body, key, code):
    output.write_text(json.dumps({"kind": "collector", "spec": SPEC, "code": code}))
    scope = _scope(client)
    response = _direct(client, "generate", body | scope | {
        "source": "auto", "release": "", "message": "用 Fixture 写采集脚本",
    }, key)
    draft = response.json()["preview"]
    return scope | {key: draft[key] for key in ("draft_id", "pin")}


def _cli_result(root, pin):
    result = subprocess.run(
        [sys.executable, "-B", "-m", "factorlab", "collect", pin, "--project", str(root)],
        text=True, capture_output=True, timeout=15,
    )
    return result.returncode, result.stdout, json.loads(result.stderr)


def test_failed_collector_writes_are_invisible_and_retries_preserve_existing_data(channel, monkeypatch):
    app, client, body, output, _ = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    root = app.state.studio.project.root
    run_id = body["run_id"]
    old_pin = save_collector(root, SPEC, CODE, run_id=run_id)
    baseline = collect_source(root, old_pin, run_id=run_id)
    production = app.state.studio.production
    _, _, saved = _legacy(client, monkeypatch)
    scope = _scope(client)
    legacy_pin = saved["source_id"]
    transfer_draft = _direct(client, "preview_transfer_source", scope | {"pin": legacy_pin},
                             "transfer-draft").json()["preview"]
    transfer = scope | {key: transfer_draft[key] for key in ("draft_id", "pin", "legacy_pin")}
    new = _collector_draft(client, output, body, "new-collector", CODE.replace("1.5", "1.25"))
    old = _collector_draft(client, output, body, "same-collector", CODE)
    record = ledger.record
    db_factory = production.db

    during = []

    def fail_record(*args):
        record(*args)
        during.append([item["pin"] for item in list_collectors(root, run_id)])
        raise sqlite3.OperationalError("PRIVATE_SENTINEL")

    @contextmanager
    def fail_commit():
        with db_factory() as db:
            yield db

            def deny_commit(action, operation, *_):
                if action == sqlite3.SQLITE_TRANSACTION and operation == "COMMIT":
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            db.set_authorizer(deny_commit)

    observed = []
    cli_failures = []
    for action, payload, commit_failure in (
        ("save_collector", new, False),
        ("transfer_source", transfer, True),
        ("save_collector", old, False),
    ):
        with monkeypatch.context() as fault:
            if commit_failure:
                fault.setattr(production, "db", fail_commit)
            else:
                fault.setattr(ledger, "record", fail_record)
            failed = _direct(client, action, payload, "fault-" + payload["pin"])
        with db_factory() as db:
            mapping = ledger.transfer_of(db, legacy_pin)
        visible = [item["pin"] for item in list_collectors(root, run_id)]
        http_visible = [item["pin"] for item in client.get("/api/studio/collectors").json()["collectors"]]
        on_disk = (root / "production" / "collectors" / payload["pin"] / "collect.py").exists()
        observed.append((failed.json().get("code"), visible, http_visible, mapping, on_disk))
        if payload["pin"] != old_pin:
            cli_failures.append(_cli_result(root, payload["pin"]))
    stale = _scope(client)
    retry = _direct(client, "save_collector", new, "fault-" + new["pin"])
    replay = _direct(client, "save_collector", new, "fault-" + new["pin"])
    stale_transfer = _direct(client, "transfer_source", transfer | stale, "stale-transfer")
    assert (during, cli_failures, observed, retry.status_code, replay.json() == retry.json(),
            stale_transfer.json().get("code"), get_collector(root, run_id, old_pin)) == (
                [[old_pin], [old_pin]], [(1, "", {"error": "SOURCE_NOT_FOUND"})] * 2,
                [("PRODUCTION_UNAVAILABLE", [old_pin], [old_pin], None, exists)
                 for exists in (False, False, True)], 200, True, "STALE_REVISION", baseline
            )


CRASH = """
import os
from factorlab.six.authoring import ledger

record = ledger.record

def stop_after_record(db, *args):
    record(db, *args)
    if args[3] == "save_collector":
        os._exit(73)

ledger.record = stop_after_record
"""


def test_interrupted_studio_save_recovers_after_restart(channel, workspace, monkeypatch):
    app, client, body, output, _ = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    runtime = app.state.studio
    production = runtime.production
    root = runtime.project.root
    first = _collector_draft(client, output, body, "prepare-crash", CODE)
    production_code = """
from pathlib import Path
import json
import sys
from factorlab.six.authoring.service import SourceDraft
from factorlab.six.studio import project_app

args = json.load(sys.stdin)
app = project_app(Path(args["root"]), dist=Path(args["dist"]))
production = app.state.studio.production
payload = args["payload"]
production.collector_drafts[payload["draft_id"]] = SourceDraft(
    args["owner"], args["request"], payload["revision"], args["preview"]
)
production.dispatch("save_collector", payload, "crashed-command", args["owner"])
"""
    draft = production.collector_drafts[first["draft_id"]]
    args = dict(root=str(root), dist=str(workspace[1]), payload=first, owner=draft.owner,
                request=draft.request, preview=draft.preview)
    child = subprocess.run([sys.executable, "-B", "-c", CRASH + production_code],
                           input=json.dumps(args), text=True, capture_output=True,
                           env=os.environ.copy(), timeout=20)
    assert child.returncode == 73, child.stderr
    before = list_collectors(root, body["run_id"])
    with production.db() as db:
        journal = db.execute("SELECT 1 FROM journal WHERE command_id='crashed-command'").fetchone()
        revision = ledger.revision(db)
    with session(open_app(workspace)) as fresh:
        second = _collector_draft(fresh, output, body, "fresh-review", CODE)
        saved = _direct(fresh, "save_collector", second, "crashed-command")
        listed = fresh.get("/api/studio/collectors").json()["collectors"]
    assert (before, journal, revision, saved.status_code, [item["pin"] for item in listed]) == (
        [], None, first["revision"], 200, [first["pin"]]
    )
