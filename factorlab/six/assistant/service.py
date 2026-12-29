"""Session-private drafts. Only a separate confirmation can enter the existing start ports."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import RLock

from factorlab.jobs import bridge, providers
from factorlab.project import digest

from ..authoring.inputs import MODEL_KEYS, require, sha
from . import planner, recipes, scope

INVALID = "ASSISTANT_INVALID_DRAFT"
UNKNOWN = "ASSISTANT_UNKNOWN"
CANCELLED = {"ok": True, "status": "cancelled", "answer": ""}
FIELDS = {
    "run_id",
    "layer",
    "source",
    "target",
    "binding",
    "message",
    "model",
    "confirm_calls",
    "prior",
}
_ERRORS = providers.CHANNEL_ERRORS | {
    INVALID,
    UNKNOWN,
    scope.SCOPE,
    planner.INVALID_INPUT,
    recipes.UNSUPPORTED,
    "MODEL_CALLS_DISABLED",
    "MODEL_CONFIRMATION_REQUIRED",
    "AGENT_DISABLED",
    "INVALID_PROFILE",
    "MODEL_UNAVAILABLE",
    "ENDPOINT_CHANGED",
    "PROJECT_CONFLICT",
    "ASSISTANT_SKILL_UNAVAILABLE",
    "INVALID_PARAMS",
    "SEARCH_SPACE_EXHAUSTED",
    "BUDGET_LIMIT",
    "INVALID_CONFIG",
    "INVALID_PLAN",
    "INVALID_COMMAND",
    "INVALID_PLUGIN",
}


@dataclass
class Draft:
    actor: str
    checksum: str
    selection: dict
    binding: str
    preview: dict
    can_start: bool = True
    successor: str = ""


def _record(
    db: sqlite3.Connection, key: str, actor: str, checksum: str, action: str, obj: str, result: dict
) -> None:
    db.execute(
        "INSERT INTO journal(at,resource,action,object_id,command_id,request_sha,response,actor) "
        "VALUES(?,'assistant',?,?,?,?,?,?)",
        (datetime.now(UTC).isoformat(), action, obj, key, checksum, json.dumps(result), actor),
    )
    db.execute("INSERT INTO changes VALUES(NULL,'records',?)", (checksum,))


def _stopped(db: sqlite3.Connection, actor: str, target: str) -> bool:
    return (
        db.execute(
            "SELECT 1 FROM journal WHERE resource='assistant' AND action='cancel' AND actor=? AND object_id=?",
            (actor, target),
        ).fetchone()
        is not None
    )


def _validate(data: dict) -> None:
    require(
        set(data) == FIELDS
        and type(data["confirm_calls"]) is bool
        and type(data["message"]) is str
        and data["message"].strip()
        and len(data["message"]) <= 2400
        and "\0" not in data["message"]
        and (data["prior"] == "" or sha(data["prior"]))
        and type(data["target"]) is str
        and data["target"]
        and sha(data["binding"])
    )
    model = data["model"]
    require(
        type(model) is dict
        and set(model) == MODEL_KEYS
        and all(type(x) is str and len(x) <= 192 for x in model.values())
    )


def _resolve(runtime, selection: dict, binding: str) -> dict:
    meta = scope.describe(runtime, **selection)
    require(meta["binding"] == binding, scope.SCOPE)
    return meta


def _selection(data: dict) -> dict:
    return {k: data[k] for k in ("layer", "source", "target")}


def _remember(cache: dict, key: str, value: object) -> None:
    cache[key] = value
    if len(cache) > 32:
        del cache[next(iter(cache))]


class Assistant:
    """Commit a call reservation first, do I/O unlocked, then publish only a current reply."""

    def __init__(self, runtime):
        self.runtime = runtime
        self.db = runtime.registry._db
        self.lock = RLock()
        self.drafts: dict[str, Draft] = {}
        self.answers: dict[str, str] = {}
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS assistant_calls(
                    command_id TEXT PRIMARY KEY, layer TEXT NOT NULL, model TEXT NOT NULL,
                    skill TEXT NOT NULL, prompt_sha TEXT, endpoint_sha TEXT, state TEXT NOT NULL,
                    cost_usd REAL
                );
                UPDATE assistant_calls SET state='interrupted' WHERE state='pending';
            """)

    def listing(self, layer: str = "", source: str = "", target: str = "") -> dict:
        """Return the editor settings through the same runtime boundary as other Studio resources."""
        return scope.describe(self.runtime, layer=layer, source=source, target=target)

    def _draft(self, actor: str, identity: str) -> Draft:
        draft = self.drafts.get(identity)
        require(draft is not None and draft.actor == actor, INVALID)
        preview = draft.preview
        require(
            preview["draft_id"] == identity
            and preview["digest"]
            == digest([actor, draft.checksum, identity, preview["config"], preview["trials"]]),
            INVALID,
        )
        return draft

    def _replay(self, db, row, actor, checksum):
        require(row["actor"] == actor, scope.SCOPE)
        require(row["request_sha"] == checksum, "IDEMPOTENCY_CONFLICT")
        data = json.loads(row["response"])
        if row["action"] == "generate" and _stopped(db, actor, row["command_id"]):
            return CANCELLED
        if "error" in data:
            raise ValueError(data["error"])
        if "draft_id" in data:
            return self._ready(self._draft(actor, data["draft_id"]).preview)
        if data.get("status") == "clarify":
            require(row["command_id"] in self.answers, UNKNOWN)
            return data | {"answer": self.answers[row["command_id"]]}
        if row["action"] == "confirm":
            # An ambiguous start is never dispatched a second time, even after a crash.
            receipt = db.execute(
                "SELECT response FROM journal WHERE resource=? AND command_id=? AND actor=?",
                (data["resource"], data["key"], actor),
            ).fetchone()
            require(receipt, UNKNOWN)
            return json.loads(receipt["response"])
        return data

    @staticmethod
    def _ready(preview):
        return {"ok": True, "status": "ready", "answer": "ASSISTANT_READY", "preview": preview}

    def dispatch(self, action: str, payload: dict, key: str, actor: str) -> dict:
        require(action in ("generate", "cancel", "start"))
        require(payload.get("run_id") == self.runtime.options["run_id"], scope.SCOPE)
        checksum = digest([action, payload])
        with self.lock, self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM journal WHERE resource='assistant' AND command_id=?", (key,)
            ).fetchone()
            if row:
                return self._replay(db, row, actor, checksum)
            if action == "cancel":
                return self._cancel(db, actor, key, checksum, payload)
            if action == "start":
                return self._start(db, actor, key, checksum, payload)

            _validate(payload)
            meta = _resolve(self.runtime, _selection(payload), payload["binding"])
            prior = self._draft(actor, payload["prior"]) if payload["prior"] else None
            if prior:
                require(prior.binding == meta["binding"] and not prior.successor, INVALID)
            if _stopped(db, actor, key):
                _record(db, key, actor, checksum, action, "", CANCELLED)
                return CANCELLED
            _record(db, key, actor, checksum, action, "", {"error": UNKNOWN})
            db.execute(
                "INSERT INTO assistant_calls(command_id,layer,model,skill,state) VALUES(?,?,?,?,'pending')",
                (key, meta["layer"], digest(payload["model"]), meta["skill"]["sha256"]),
            )
            if prior:
                prior.can_start = False
                prior.successor = key

        result = self._generate(actor, key, checksum, payload, meta, prior)
        with self.lock, self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if _stopped(db, actor, key):
                result = CANCELLED
            if "preview" in result:
                draft = Draft(actor, checksum, _selection(meta), meta["binding"], result["preview"])
                _remember(self.drafts, draft.preview["draft_id"], draft)
            elif prior:
                prior.successor = ""
            if result.get("status") == "clarify":
                _remember(self.answers, key, result["answer"])
            self._finish(db, key, checksum, result)
        if "error" in result:
            raise ValueError(result["error"])
        return result

    def _generate(
        self, actor: str, key: str, checksum: str, payload: dict, meta: dict, prior: Draft | None
    ) -> dict:
        def reserve(prompt: str, pin: str) -> None:
            self.runtime.check_binding()
            with self.db() as db:
                db.execute("BEGIN IMMEDIATE")
                require(not _stopped(db, actor, key), INVALID)
                db.execute(
                    "UPDATE assistant_calls SET model=?,prompt_sha=?,endpoint_sha=? WHERE command_id=?",
                    (
                        json.dumps(payload["model"], sort_keys=True),
                        hashlib.sha256(prompt.encode()).hexdigest(),
                        pin,
                        key,
                    ),
                )

        current = prior.preview["config"] if prior else meta["initial"]
        bridge.last_cost.set(None)
        try:
            proposal = planner.propose(self.runtime, meta, current, payload, reserve)
            if "question" in proposal:
                result = {"ok": True, "status": "clarify", "answer": proposal["question"]}
            else:
                config, trials = recipes.apply(self.runtime, meta, current, proposal["patch"])
                identity = secrets.token_hex(32)
                seal = digest([actor, checksum, identity, config, trials])
                result = self._ready(
                    {"draft_id": identity, "digest": seal, "config": config, "trials": trials}
                )
            self.runtime.check_binding()
            _resolve(self.runtime, _selection(meta), meta["binding"])
        except (KeyError, TypeError, ValueError, OSError, OverflowError, RecursionError) as exc:
            code = "INVALID_PROFILE" if str(exc) == "PROFILE_INVALID" else str(exc)
            result = {"error": code if code in _ERRORS else planner.INVALID_INPUT}

        return result

    @staticmethod
    def _finish(db, key: str, checksum: str, result: dict) -> None:
        # A receipt can identify an ephemeral draft but cannot reconstruct private conversation text.
        obj = result.get("preview", {}).get("draft_id", "")
        receipt = {k: v for k, v in result.items() if k not in ("preview", "answer")}
        if obj:
            receipt = {"draft_id": obj}
        db.execute(
            "UPDATE assistant_calls SET state=?,cost_usd=? WHERE command_id=?",
            (result.get("status", "failed"), bridge.last_cost.get(), key),
        )
        db.execute(
            "UPDATE journal SET response=?,object_id=? WHERE resource='assistant' AND command_id=?",
            (json.dumps(receipt), obj, key),
        )
        db.execute("INSERT INTO changes VALUES(NULL,'records',?)", (checksum,))

    def _cancel(self, db, actor, key, checksum, payload):
        require(
            set(payload) == {"run_id", "target"}
            and type(payload["target"]) is str
            and re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", payload["target"])
            and key != payload["target"]
        )
        target = payload["target"]
        row = db.execute(
            "SELECT action,actor,object_id FROM journal WHERE resource='assistant' AND command_id=?",
            (target,),
        ).fetchone()
        if row:
            require(row["actor"] == actor and row["action"] == "generate", scope.SCOPE)
            self.drafts.pop(row["object_id"], None)
        _record(db, key, actor, checksum, "cancel", target, CANCELLED)
        return CANCELLED

    def _start(self, db, actor, key, checksum, payload):
        require(
            set(payload) == {"run_id", "draft_id", "digest", "name", "confirm"}
            and payload["confirm"] is True
            and sha(payload["draft_id"])
            and sha(payload["digest"])
        )
        name = recipes.valid_name(payload["name"])
        draft = self._draft(actor, payload["draft_id"])
        require(draft.can_start and draft.preview["digest"] == payload["digest"], INVALID)
        meta = _resolve(self.runtime, draft.selection, draft.binding)
        config, _ = recipes.apply(self.runtime, meta, draft.preview["config"], {"name": name})
        port = "books" if meta["layer"] == "L5" else "jobs"
        reference = {"resource": port, "key": "chat-" + digest([actor, key, checksum])}
        _record(db, key, actor, checksum, "confirm", reference["key"], reference)
        db.commit()
        draft.can_start = False
        draft.successor = key
        try:
            return self.runtime.registry.dispatch(
                self.runtime, port, "start", config, reference["key"], actor
            )
        except (OSError, sqlite3.Error):
            raise ValueError(UNKNOWN) from None
        except ValueError as exc:
            # The registry removes a rejected intent. An unresolved intent or an existing
            # receipt must instead be reconciled by the original port, never resubmitted.
            args = (port, reference["key"])
            if db.execute(
                "SELECT 1 FROM intents WHERE resource=? AND command_id=? "
                "UNION ALL SELECT 1 FROM journal WHERE resource=? AND command_id=?",
                args + args,
            ).fetchone():
                raise ValueError(UNKNOWN) from None
            code = str(exc)
            if code not in _ERRORS | {"STATE_LOCKED", "INVALID_PAYLOAD", "VERSION_CONFLICT"}:
                code = "COMMAND_REJECTED"
            db.execute(
                "UPDATE journal SET response=? WHERE resource='assistant' AND command_id=?",
                (json.dumps({"error": code}), key),
            )
            db.commit()
            draft.can_start = True
            draft.successor = ""
            raise ValueError(code) from None
