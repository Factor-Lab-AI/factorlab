"""Design, validate, preview and admit a study against the current immutable inputs."""

from __future__ import annotations

import copy
import json
import re
import secrets
import sqlite3
from contextlib import nullcontext
from dataclasses import dataclass
from threading import RLock

from factorlab import model_events
from factorlab.jobs import bridge, channels, providers
from factorlab.project import digest
from factorlab.public_errors import public_code
from ..assistant import scope
from ..assistant.planner import _http
from ..authoring.inputs import require, sha
from . import spec, store
from .publication import INVALID, STALE, UNKNOWN, Publication, authorized_row, finish, record, stamp

_CANCEL = {"ok": True, "status": "cancelled", "answer": ""}
_KEYS = {
    "generate": {"run_id", "layer", "hypothesis", "model", "confirm_calls", "max_calls", "prior"},
    "cancel": {"run_id", "target"},
    "start": {"run_id", "draft_id", "digest", "confirm", "config"},
}


@dataclass(frozen=True)
class Command:
    actor: str
    key: str
    action: str
    data: dict
    sha: str


@dataclass
class Draft:
    actor: str
    request: str
    preview: dict
    identity: str
    hypothesis_sha: str
    available: bool = True
    used: bool = False


def _checked(action, data, run, key, actor):
    require(type(data) is dict and action in _KEYS and set(data) == _KEYS[action], INVALID)
    require(data["run_id"] == run, "HYPOTHESIS_SCOPE")
    if action == "cancel":
        target = data["target"]
        require(
            type(target) is str
            and re.fullmatch("[A-Za-z0-9_.:-]{1,128}", target)
            and key != target,
            INVALID,
        )
    if action == "start":
        require(
            data["confirm"] is True
            and sha(data["digest"])
            and sha(data["draft_id"])
            and type(data["config"]) is dict,
            INVALID,
        )
    if action == "generate":
        require(data["layer"] in spec.LAYERS and type(data["confirm_calls"]) is bool, INVALID)
        require(data["prior"] == "" or sha(data["prior"]), INVALID)
        spec.safe_hypothesis(data["hypothesis"])
        model = data["model"]
        require(
            type(model) is dict
            and set(model) == {"mode", "model", "provider", "effort", "revision"}
            and all(type(v) is str and len(v) <= 192 for v in model.values()),
            INVALID,
        )
    try:
        return Command(actor, key, action, data, digest([action, data]))
    except (TypeError, ValueError, RecursionError):
        raise ValueError(INVALID) from None


def _stopped(db, actor, key):
    return bool(
        db.execute(
            "SELECT 1 FROM hypothesis_stops WHERE actor=? AND target=?", (actor, key)
        ).fetchone()
    )


def _cache(values, key, value):
    values[key] = value
    if len(values) > 32:
        del values[next(iter(values))]


class Hypotheses:
    def __init__(self, runtime):
        self.runtime = runtime
        self.db = runtime.registry._db
        self.publication = Publication(runtime)
        self.drafts: dict[str, Draft] = {}
        self.questions: dict[str, str] = {}
        self.lock = RLock()

    def listing(self, layer: str) -> dict:
        require(layer in spec.LAYERS, "HYPOTHESIS_SCOPE")
        skill = scope.skill(layer)
        with self.db() as db:
            rows = db.execute(
                "SELECT * FROM hypothesis_plugins WHERE state='registered' AND layer=? ORDER BY rowid",
                (layer,),
            )
            plugins = [
                store.listing_entry(v) for row in rows if (v := authorized_row(self.runtime, row))
            ]
        return dict(
            run_id=self.runtime.options["run_id"],
            layer=layer,
            calls_enabled=providers.calls_enabled(),
            skill={"name": skill["name"], "sha256": skill["sha256"]},
            plugins=plugins,
        )

    def _draft(self, actor, key):
        found = self.drafts.get(key)
        require(found and found.actor == actor, STALE)
        return found

    def _replay(self, db, cmd, row):
        require(cmd.actor == row["actor"], "HYPOTHESIS_SCOPE")
        require(cmd.sha == row["request_sha"], "IDEMPOTENCY_CONFLICT")
        if cmd.action == "generate" and _stopped(db, cmd.actor, cmd.key):
            return _CANCEL.copy()
        saved = json.loads(row["response"])
        if "error" in saved:
            raise ValueError(public_code(saved["error"], UNKNOWN))
        if "resource" in saved:
            return self.publication.replay(cmd, saved)
        if saved.get("status") == "ready":
            draft = self._draft(cmd.actor, saved["draft_id"])
            return {"ok": True, "status": "ready", "preview": copy.deepcopy(draft.preview)}
        if saved.get("status") == "clarify":
            require(cmd.key in self.questions, UNKNOWN)
            return dict(saved, answer=self.questions[cmd.key])
        return saved

    def _cancel(self, db, cmd):
        target = cmd.data["target"]
        row = db.execute(
            "SELECT actor,action FROM journal WHERE resource='hypotheses' AND command_id=?",
            (target,),
        ).fetchone()
        require(not row or tuple(row) == (cmd.actor, "generate"), "HYPOTHESIS_SCOPE")
        db.execute("INSERT OR IGNORE INTO hypothesis_stops VALUES(?,?)", (cmd.actor, target))
        for draft in self.drafts.values():
            if draft.request == target and draft.actor == cmd.actor:
                draft.available = False
        record(db, cmd, _CANCEL, target)
        return _CANCEL.copy()

    def dispatch(self, action: str, payload: dict, command_id: str, actor: str) -> dict:
        cmd = _checked(action, payload, self.runtime.options["run_id"], command_id, actor)
        try:
            return self._execute(cmd)
        except (OSError, sqlite3.Error):
            raise ValueError("HYPOTHESIS_UNAVAILABLE") from None

    def _execute(self, cmd):
        data = cmd.data
        gate = self.publication.gate() if cmd.action == "start" else nullcontext()
        with self.lock, gate, self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM journal WHERE resource='hypotheses' AND command_id=?", (cmd.key,)
            ).fetchone()
            if row:
                return self._replay(db, cmd, row)
            if cmd.action == "cancel":
                return self._cancel(db, cmd)
            if cmd.action == "start":
                return self.publication.start(db, cmd, self._draft(cmd.actor, data["draft_id"]))
            if _stopped(db, cmd.actor, cmd.key):
                record(db, cmd, _CANCEL)
                return _CANCEL.copy()

            require(data["confirm_calls"], "MODEL_CONFIRMATION_REQUIRED")
            require(
                type(data["max_calls"]) is int and data["max_calls"] == 1,
                "HYPOTHESIS_BUDGET_INVALID",
            )
            model = data["model"]
            require(model["mode"] in ("compatible", "cli", "command"), "INVALID_PROFILE")
            require(providers.calls_enabled(), "MODEL_CALLS_DISABLED")
            layer = data["layer"]
            skill = scope.skill(layer)
            meta, inputs = spec.inputs(self.runtime.project, self.runtime.options, layer)
            prior = self._draft(cmd.actor, data["prior"]) if data["prior"] else None
            if prior:
                require(
                    prior.available
                    and prior.preview["layer"] == layer
                    and prior.preview["input_sha256"] == inputs
                    and prior.preview["skill_sha256"] == skill["sha256"],
                    STALE,
                )
            record(db, cmd, {"error": UNKNOWN})
            db.execute(
                "INSERT INTO hypothesis_calls(command_id,layer,model,skill,input_sha,state) VALUES(?,?,?,?,?,'pending')",
                (cmd.key, layer, digest(model), skill["sha256"], inputs),
            )
            db.commit()
            if prior:
                prior.available = False

        # Storage and queue locks must be released during all provider work.
        bridge.last_cost.set(None)
        try:
            proposal = self._call(cmd, skill, meta, prior)
            self.runtime.check_binding()
            if "question" in proposal:
                result = dict(ok=True, status="clarify", answer=proposal["question"])
            else:
                result = self._preview(cmd, skill, inputs, proposal["spec"])
        except (OSError, sqlite3.Error):
            result = {"error": "HYPOTHESIS_UNAVAILABLE"}
        except Exception as exc:
            result = {"error": public_code(str(exc), "MODEL_UNAVAILABLE")}

        with self.lock, self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if _stopped(db, cmd.actor, cmd.key):
                result = _CANCEL.copy()
            state = result.get("status", "failed")
            if prior and state != "ready" and not _stopped(db, prior.actor, prior.request):
                prior.available = True
            receipt = {k: v for k, v in result.items() if k not in ("preview", "answer", "draft")}
            ref = None
            if state == "ready":
                draft = result.pop("draft")
                ref = draft.preview["draft_id"]
                receipt["draft_id"] = ref
                _cache(self.drafts, ref, draft)
                result["preview"] = copy.deepcopy(draft.preview)
            elif state == "clarify":
                _cache(self.questions, cmd.key, result["answer"])
            elif state == "cancelled":
                receipt = _CANCEL
            db.execute(
                "UPDATE hypothesis_calls SET state=?,draft_id=?,cost_usd=? WHERE command_id=?",
                (state, ref, bridge.last_cost.get(), cmd.key),
            )
            finish(db, cmd.key, receipt, ref or "")
        if "error" in result:
            raise ValueError(result["error"])
        return result

    def _call(self, cmd, skill, meta, prior):
        layer = cmd.data["layer"]
        model = cmd.data["model"]
        profile = dict(model, id=digest(model), name="Studio plugin design")
        providers.validate(profile)
        self.runtime.registry.require_enabled(profile)
        providers.require_ready(profile)
        text = spec.prompt(
            layer=layer,
            skill=skill,
            meta=meta,
            hypothesis=cmd.data["hypothesis"],
            previous=prior.preview["spec"] if prior else None,
        )
        pin = providers.endpoint_pin(profile)
        self.runtime.check_binding()
        providers.verify_pin(profile, pin)
        self.runtime.registry.require_enabled(profile)
        require(providers.calls_enabled(), "MODEL_CALLS_DISABLED")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            require(not _stopped(db, cmd.actor, cmd.key), STALE)
            db.execute(
                "UPDATE hypothesis_calls SET model=?,prompt_sha=?,endpoint_sha=? WHERE command_id=?",
                (json.dumps(model, sort_keys=True), stamp(text), pin, cmd.key),
            )

        def send():
            if profile["mode"] == "compatible":
                return _http(profile, text, pin, spec.instructions(layer))
            return channels.invoke(profile, text)

        return model_events.exchange(
            profile,
            layer=layer,
            operation="hypothesis",
            skill=skill["name"],
            invoke=send,
            parse=lambda raw: spec.parse_reply(
                raw, layer=layer, available_features=meta.get("features")
            ),
        )

    def _preview(self, cmd, skill, inputs, definition):
        layer = cmd.data["layer"]
        text = cmd.data["hypothesis"]
        name, version, identity = spec.plugin_identity(
            project_id=self.runtime.options["project_id"],
            layer=layer,
            hypothesis=text,
            spec=definition,
            input_sha256=inputs,
            skill_sha256=skill["sha256"],
        )
        require(
            name
            not in getattr(
                self.runtime.project, {"L2": "factors", "L3": "models", "L4": "rules"}[layer]
            ),
            "INVALID_PLUGIN",
        )
        # Bind successfully to an actual trusted callable before showing the draft.
        spec.build_plugin(layer, name, version, definition)
        view = dict(
            draft_id=secrets.token_hex(32),
            layer=layer,
            spec=definition,
            metric=definition["metric"],
            plugin=store.catalog_entry(name, version, definition),
            summary=spec.summary(layer, definition),
            input_sha256=inputs,
            skill_sha256=skill["sha256"],
        )
        view["digest"] = digest([cmd.actor, cmd.sha, view])
        draft = Draft(cmd.actor, cmd.key, view, identity, stamp(text))
        return dict(ok=True, status="ready", draft=draft)
