"""Coordinate the queue's durable start receipt and the plugin catalog.

The registry lock serializes command acceptance. Jobs.admission blocks worker
claims until publication. No evaluator or model runs under these two locks.
"""

from __future__ import annotations

import copy
import hashlib
import json
import sqlite3
from contextlib import contextmanager

from factorlab.project import digest
from factorlab.public_errors import public_code
from ..assistant import scope
from ..authoring.inputs import require
from . import spec, store

UNKNOWN = "HYPOTHESIS_UNKNOWN"
STALE = "HYPOTHESIS_INVALID_DRAFT"
INVALID = "HYPOTHESIS_INPUT_INVALID"


def stamp(text):
    return hashlib.sha256(text.encode()).hexdigest()


def record(db, command, response, object_id=""):
    db.execute(
        "INSERT INTO journal(at,resource,action,object_id,command_id,request_sha,response,actor) "
        "VALUES(?,'hypotheses',?,?,?,?,?,?)",
        (
            store.now_iso(),
            command.action,
            object_id,
            command.key,
            command.sha,
            json.dumps(response),
            command.actor,
        ),
    )


def finish(db, key, response, object_id=""):
    db.execute(
        "UPDATE journal SET response=?,object_id=? WHERE resource='hypotheses' AND command_id=?",
        (json.dumps(response), object_id, key),
    )
    db.execute(
        "INSERT INTO changes(seq,resource,digest) VALUES(NULL,'records',?)",
        (digest([key, response]),),
    )


def authorized_row(runtime, row):
    layer = row["layer"]
    if layer not in spec.LAYERS:
        return None
    info = store.parse_row(
        row,
        available_features=runtime.project.research["features"],
        project_id=runtime.options["project_id"],
    )
    if (
        info is None
        or info["input_sha256"] != spec.inputs(runtime.project, runtime.options, layer)[1]
    ):
        return None
    if info["skill_sha256"] != scope.SKILLS[layer][1]:
        return None
    return info


class Publication:
    def __init__(self, runtime):
        self.rt = runtime
        self.jobs = runtime.jobs
        self.db = runtime.registry._db
        self.dirty = True
        with self.db() as db:
            store.initialize(db)
        self.repair()
        self.jobs.before_claim = self.repair

    def _catalog(self, layer, entry):
        catalog = self.rt.options["catalog"]
        by_id = {x["id"]: x for x in catalog[layer]}
        old = by_id.get(entry["id"])
        if old is not None:
            require(old == entry, "INVALID_PLUGIN")
            return catalog
        return {**catalog, layer: [*catalog[layer], copy.deepcopy(entry)]}

    def _receipt(self, job_key, layer, name):
        row = self.jobs.receipt(job_key)
        if not row or not row.get("ok") or not row.get("run_id"):
            return None
        try:
            config = self.jobs.detail(row["run_id"])["config"]
            if config["layer"] == layer and config["params"]["plugin"] == name:
                return {"ok": True, "run_id": row["run_id"]}
        except (KeyError, ValueError):
            return None
        return None

    def repair(self):
        """Pre-claim repair is needed only after an interrupted publication."""
        if not self.dirty:
            return
        publish = []
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("SELECT * FROM hypothesis_plugins ORDER BY rowid").fetchall()
            for row in rows:
                name = row["id"]
                info = authorized_row(self.rt, row)
                if row["state"] == "pending":
                    receipt = self._receipt(row["command_id"], row["layer"], name)
                    if not receipt or not info:
                        db.execute("DELETE FROM hypothesis_plugins WHERE id=?", (name,))
                        continue
                    db.execute(
                        "UPDATE hypothesis_plugins SET state='registered' WHERE id=?", (name,)
                    )
                if info:
                    publish.append((row["layer"], info["plugin"]))
        for layer, entry in publish:
            self.rt.options["catalog"] = self._catalog(layer, entry)
        self.dirty = False

    @contextmanager
    def gate(self):
        with self.rt.registry._commands, self.jobs.admission():
            self.repair()
            yield

    def replay(self, command, ref):
        expected = "hyp-" + digest([command.actor, command.key, command.sha])
        require(ref == dict(resource="jobs", key=expected), UNKNOWN)
        config = command.data["config"]
        receipt = self._receipt(expected, config["layer"], config["params"]["plugin"])
        require(receipt, UNKNOWN)
        return receipt

    def start(self, db, command, draft):
        data = command.data
        view = draft.preview
        layer = view["layer"]
        entry = view["plugin"]
        config = data["config"]
        require(view["digest"] == data["digest"] and draft.available and not draft.used, STALE)
        self.rt.check_binding()
        require(
            view["input_sha256"] == spec.inputs(self.rt.project, self.rt.options, layer)[1], STALE
        )
        require(view["skill_sha256"] == scope.skill(layer)["sha256"], "ASSISTANT_SKILL_UNAVAILABLE")
        require(config.get("layer") == layer, "INVALID_CONFIG")
        require(
            type(config.get("params")) is dict and config["params"].get("plugin") == entry["id"],
            "INVALID_PLUGIN",
        )
        probe = copy.copy(self.rt)
        probe.options = {**self.rt.options, "catalog": self._catalog(layer, entry)}
        clean = config.copy()
        require(type(clean.pop("confirm_calls", False)) is bool, "INVALID_CONFIRMATION")
        verified = self.rt.registry.validate(clean, probe.options)
        if "design" in verified:
            require(stamp(verified["design"]["hypothesis"]) == draft.hypothesis_sha, STALE)

        # Only the private view can resolve a pending design during admission.
        ref = "hyp-" + digest([command.actor, command.key, command.sha])
        row = store.plugin_record(
            plugin_id=entry["id"],
            layer=layer,
            version=entry["version"],
            spec=view["spec"],
            summary=view["summary"],
            metric=view["metric"],
            input_sha256=view["input_sha256"],
            skill_sha256=view["skill_sha256"],
            hypothesis_sha256=draft.hypothesis_sha,
            design_sha256=draft.identity,
            command_id=ref,
            created_at=store.now_iso(),
            state="pending",
        )
        existing = db.execute(
            "SELECT * FROM hypothesis_plugins WHERE id=?", (entry["id"],)
        ).fetchone()
        if existing:
            require(
                existing["state"] == "registered"
                and authorized_row(self.rt, existing)
                and store.content_matches(existing, row),
                STALE,
            )
        else:
            store.insert_pending(db, row)
        record(db, command, {"resource": "jobs", "key": ref}, ref)
        db.commit()
        draft.used = True
        self.dirty = True

        # A write failure may happen *after* Jobs committed. Read its receipt
        # rather than dispatching a second command, including on exception paths.
        reason = UNKNOWN
        try:
            self.rt.registry.dispatch(probe, "jobs", "start", config, ref, command.actor)
        except ValueError as exc:
            reason = public_code(str(exc), "COMMAND_REJECTED")
        except (OSError, sqlite3.Error):
            pass
        result = self._receipt(ref, layer, entry["id"])
        db.execute("BEGIN IMMEDIATE")
        if result:
            db.execute(
                "UPDATE hypothesis_plugins SET state='registered' WHERE id=?", (entry["id"],)
            )
            finish(db, command.key, result, result["run_id"])
            db.commit()
            self.rt.options["catalog"] = probe.options["catalog"]
            self.dirty = False
            return result

        if db.execute(
            "SELECT 1 FROM intents WHERE resource='jobs' AND command_id=? "
            "UNION ALL SELECT 1 FROM journal WHERE resource='jobs' AND command_id=?",
            (ref, ref),
        ).fetchone():
            reason = UNKNOWN
        db.execute("DELETE FROM hypothesis_plugins WHERE command_id=? AND state='pending'", (ref,))
        finish(db, command.key, {"error": reason})
        db.commit()
        draft.used = reason == UNKNOWN
        self.dirty = False
        raise ValueError(reason)
