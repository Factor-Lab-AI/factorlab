"""Coordinate private proposals, interruptible drafts and one atomic L1 selection."""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
import tempfile
from dataclasses import dataclass
from pathlib import Path
from threading import RLock

from factorlab.jobs import bridge, providers
from factorlab.project import digest, safe

from . import ledger, sources
from .inputs import INVALID_INPUT, local_channel, require, sha, skill, validate_request
from .planner import INVALID_REPLY, PARSE_FAILED, plan
from .versions import (
    INVALID_DRAFT,
    SCOPE,
    Snapshot,
    candidate_name,
    original,
    saved,
    stage,
)

_CANCELLED = {"ok": True, "status": "cancelled", "answer": ""}
_ERRORS = providers.CHANNEL_ERRORS | {
    PARSE_FAILED,
    INVALID_REPLY,
    SCOPE,
    INVALID_INPUT,
    INVALID_DRAFT,
    "PRODUCTION_UNSUPPORTED",
    "PRODUCTION_FILES_REQUIRED",
    "PRODUCTION_WINDOW",
    "PRODUCTION_SKILL_UNAVAILABLE",
    "PRODUCTION_UNKNOWN",
    "PROJECT_CONFLICT",
    "MODEL_CONFIRMATION_REQUIRED",
    "MODEL_CALLS_DISABLED",
    "MODEL_UNAVAILABLE",
    "AGENT_DISABLED",
    "ENDPOINT_CHANGED",
    "INVALID_PROFILE",
    "INVALID_COMMAND",
    "STALE_REVISION",
}


def failure(exc: Exception) -> str:
    code = str(exc).partition(":")[0]
    if isinstance(exc, ValueError) and code in _ERRORS:
        return code
    return "PRODUCTION_UNAVAILABLE" if isinstance(exc, OSError) else INVALID_INPUT


@dataclass
class Draft:
    owner: str
    request: str
    inputs: str
    revision: int
    base: str
    recipe: dict
    preview: dict
    snapshot: Snapshot
    temporary: tempfile.TemporaryDirectory
    valid: bool = True

    def root(self) -> Path:
        return Path(self.temporary.name) / "candidate"


@dataclass(frozen=True)
class SourceDraft:
    owner: str
    request: str
    revision: int
    preview: dict


class Production:
    """Registry journal is the durable receipt. Unsaved drafts live only in this service."""

    def __init__(self, runtime):
        self.runtime = runtime
        self.db = runtime.registry._db
        self.lock = RLock()
        self.drafts: dict[str, Draft] = {}
        self.source_drafts: dict[str, SourceDraft] = {}
        self.answers: dict[str, dict] = {}
        self.run_id = runtime.run.summary["run_id"]
        self.folder = safe(runtime.state, "production")
        with self.db() as db:
            db.executescript(ledger.SCHEMA)

    def listing(self) -> dict:
        resource = skill()
        base = original(self.runtime.run).pin
        with self.db() as db:
            db.execute("BEGIN")
            releases = ledger.releases(db)
            definitions = ledger.sources(db)
            revision = ledger.revision(db)
        current = next((r["release_sha256"] for r in reversed(releases) if not r.get("independent")), base)
        return dict(
            run_id=self.run_id,
            base=base,
            current=current,
            revision=revision,
            calls_enabled=providers.calls_enabled(),
            releases=releases,
            sources=definitions,
            local=local_channel(resource["sha256"]),
            skill={"name": resource["name"], "sha256": resource["sha256"]},
        )

    def _target(self, pin: str) -> Path:
        require(sha(pin), SCOPE)
        return safe(self.runtime.state, "production", "versions", pin)

    def snapshot(self, pin: str) -> Snapshot:
        require(sha(pin), SCOPE)
        base = original(self.runtime.run)
        if pin == base.pin:
            return base
        with self.db() as db:
            meta = ledger.resolve(db, pin)
        return saved(self._target(pin), meta)

    def detail(self, pin: str) -> dict:
        version = self.snapshot(pin)
        return version.preview(draft_id=pin)

    def source(self, pin: str) -> dict:
        require(sha(pin), SCOPE)
        with self.db() as db:
            entry = ledger.source(db, pin)
        plan = sources.definition(entry["spec"])
        require(plan["source_id"] == pin, INVALID_DRAFT)
        return plan

    def _draft(self, actor: str, key: str) -> Draft:
        draft = self.drafts.get(key)
        require(draft is not None and draft.owner == actor, INVALID_DRAFT)
        return draft

    def _prior(self, db, actor, payload, inputs) -> Draft | None:
        if not payload["prior"]:
            return None
        draft = self._draft(actor, payload["prior"])
        require(
            draft.inputs == inputs
            and draft.revision == payload["revision"]
            and not ledger.stopped(db, actor, draft.request),
            INVALID_DRAFT,
        )
        saved(draft.root(), draft.snapshot.meta)
        return draft

    def _replay(self, actor: str, key: str, receipt: dict) -> dict:
        if "release" in receipt or "source_id" in receipt:
            return receipt
        if receipt["status"] == "cancelled":
            return _CANCELLED.copy()
        if receipt["status"] == "source_ready":
            plan = self.source_drafts.get(receipt["draft_id"])
            require(plan and plan.owner == actor, INVALID_DRAFT)
            return dict(ok=True, status="source_ready", answer="SOURCE_READY", preview=plan.preview)
        if "draft_id" in receipt:
            draft = self._draft(actor, receipt["draft_id"])
            return self._ready(draft.preview)
        require(key in self.answers, "PRODUCTION_UNKNOWN")
        return self.answers[key]

    @staticmethod
    def _ready(preview: dict) -> dict:
        return dict(ok=True, status="ready", answer="PRODUCTION_READY", preview=preview)

    def _remember(self, results: dict, key: str, value) -> None:
        results[key] = value
        if len(results) > 16:
            old = results.pop(next(iter(results)))
            if isinstance(old, Draft):
                old.temporary.cleanup()

    def dispatch(self, action: str, payload: dict, command_id: str, actor: str) -> dict:
        try:
            return self._dispatch(action, payload, command_id, actor)
        except (OSError, sqlite3.Error):
            raise ValueError("PRODUCTION_UNAVAILABLE") from None

    def _dispatch(self, action: str, payload: dict, command_id: str, actor: str) -> dict:
        require(action in ("generate", "cancel", "save", "save_source"))
        require(payload.get("run_id") == self.run_id, SCOPE)
        checksum = digest([action, payload])
        key = command_id
        # Never hold the transaction or the service lock during model or data generation.
        with self.lock, self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = ledger.lookup(db, actor, key, checksum)
            if previous is not None:
                if action == "generate" and ledger.stopped(db, actor, key):
                    return _CANCELLED.copy()
                return self._replay(actor, key, previous)
            if action == "cancel":
                return self._cancel(db, actor, key, checksum, payload)
            ledger.expect_revision(db, payload.get("revision"))
            if action == "save":
                return self._save(db, actor, key, checksum, payload)
            if action == "save_source":
                return self._save_source(db, actor, key, checksum, payload)
            files = validate_request(payload)
            content = skill()
            inputs = digest([payload[k] for k in ("release", "mode", "source", "files")])
            prior = self._prior(db, actor, payload, inputs)
            if ledger.stopped(db, actor, key):
                ledger.record(db, actor, key, checksum, action, "", _CANCELLED)
                return _CANCELLED.copy()
            # Resolve the exact selected release before requesting an inference.
            base = self.snapshot(payload["release"]) if payload["release"] else original(self.runtime.run)
            catalog = [original(self.runtime.run).release, *ledger.releases(db)]
            name, version = candidate_name(payload, base, catalog)
            ledger.claim(db, actor, key, checksum, payload["model"], content["sha256"])
            if prior:
                prior.valid = False

        def reserve(prompt_pin: str) -> None:
            self.runtime.check_binding()
            with self.db() as db:
                db.execute("BEGIN IMMEDIATE")
                ledger.expect_revision(db, payload["revision"])
                require(not ledger.stopped(db, actor, key), INVALID_DRAFT)
                db.execute(
                    "UPDATE production_calls SET prompt_sha=?,model=? WHERE command_id=?",
                    (prompt_pin, json.dumps(payload["model"], sort_keys=True), key),
                )

        bridge.last_cost.set(None)
        holder = None
        proposal = {}
        try:
            context = (
                {}
                if prior is None
                else {
                    "recipe": prior.recipe,
                    "days": prior.preview["days"],
                    "rows": prior.preview["rows"],
                    "symbols": prior.preview["symbols"],
                }
            )
            proposal = plan(self.runtime, payload, content, files, context, reserve, base)
            if "question" in proposal:
                answer = dict(ok=True, status="clarify", answer=proposal["question"])
            elif "source" in proposal:
                identity = secrets.token_hex(32)
                preview = sources.definition(proposal["source"])
                preview["draft_id"] = identity
                preview["digest"] = digest([actor, checksum, content["sha256"], preview["source_id"], identity])
                answer = dict(ok=True, status="source_ready", answer="SOURCE_READY", preview=preview)
            else:
                with self.db() as db:
                    require(not ledger.stopped(db, actor, key), INVALID_DRAFT)
                self.folder.mkdir(mode=0o700, exist_ok=True)
                holder = tempfile.TemporaryDirectory(prefix=".draft-", dir=self.folder)
                recipe = proposal["recipe"]
                if (
                    prior
                    and payload["source"] in ("sample", "example", "auto")
                    and ({"days", "start", "symbols"} & recipe.keys())
                ):
                    recipe = {
                        k: v
                        for k, v in prior.recipe.items()
                        if k in ("days", "start", "symbols", "delay_minutes")
                    } | recipe
                snap, preview = stage(
                    Path(holder.name) / "candidate",
                    self.runtime.project,
                    base,
                    prior.snapshot if prior else None,
                    payload,
                    files,
                    recipe,
                    name,
                    version,
                )
                if payload["source"] in ("sample", "example", "auto"):
                    recipe = {
                        k: v
                        for k, v in ((prior.recipe if prior else {}) | recipe).items()
                        if k in ("start", "symbols", "delay_minutes")
                    }
                    recipe["days"] = preview["days"]
                identity = secrets.token_hex(32)
                preview["draft_id"] = identity
                preview["digest"] = digest([actor, checksum, content["sha256"], snap.meta, identity])
                answer = self._ready(preview)
            self.runtime.check_binding()
        except (ValueError, TypeError, KeyError, OSError, OverflowError, RuntimeError) as exc:
            answer = {"error": failure(exc)}

        with self.lock, self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if ledger.stopped(db, actor, key):
                answer = _CANCELLED.copy()
            elif "error" not in answer:
                try:
                    ledger.expect_revision(db, payload["revision"])
                except ValueError:
                    answer = {"error": "STALE_REVISION"}
            if answer.get("status") == "ready":
                draft = Draft(
                    actor, key, inputs, payload["revision"], base.pin, recipe, preview, snap, holder
                )
                self._remember(self.drafts, identity, draft)
            elif holder is not None:
                holder.cleanup()
            if answer.get("status") == "source_ready":
                self._remember(self.source_drafts, identity, SourceDraft(actor, key, payload["revision"], preview))
            if answer.get("status") == "clarify":
                self._remember(self.answers, key, answer)
            ledger.finish(db, key, answer, bridge.last_cost.get())
        if "error" in answer:
            raise ValueError(answer["error"])
        return answer

    def _cancel(self, db, actor, key, checksum, payload) -> dict:
        require(
            set(payload) == {"run_id", "target"}
            and type(payload["target"]) is str
            and re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", payload["target"])
            and key != payload["target"]
        )
        target = payload["target"]
        ledger.cancel(db, actor, target)
        for draft in self.drafts.values():
            if draft.request == target and draft.owner == actor:
                draft.valid = False
        ledger.record(db, actor, key, checksum, "cancel", target, _CANCELLED)
        return _CANCELLED.copy()

    def _save_source(self, db, actor, key, checksum, payload) -> dict:
        require(
            set(payload) == {"run_id", "revision", "draft_id", "digest", "confirm"}
            and payload["confirm"] is True and sha(payload["draft_id"]) and sha(payload["digest"])
        )
        draft = self.source_drafts.get(payload["draft_id"])
        require(draft and draft.owner == actor and draft.revision == payload["revision"]
                and payload["digest"] == draft.preview["digest"], INVALID_DRAFT)
        require(not ledger.stopped(db, actor, draft.request), INVALID_DRAFT)
        binding = db.execute(
            "SELECT skill FROM production_calls WHERE command_id=? AND state='source_ready'", (draft.request,)
        ).fetchone()
        require(binding and binding["skill"] == skill()["sha256"], "PRODUCTION_SKILL_UNAVAILABLE")
        verified = sources.definition(draft.preview["spec"])
        require(verified["source_id"] == draft.preview["source_id"], INVALID_DRAFT)
        self.runtime.check_binding()
        revision = ledger.register_source(db, verified)
        result = dict(ok=True, source_id=verified["source_id"], revision=revision)
        ledger.record(db, actor, key, checksum, "save_source", verified["source_id"], result)
        return result

    def _save(self, db, actor, key, checksum, payload) -> dict:
        require(
            set(payload) == {"run_id", "revision", "draft_id", "digest", "confirm"}
            and payload["confirm"] is True
            and sha(payload["draft_id"])
            and sha(payload["digest"])
        )
        draft = self._draft(actor, payload["draft_id"])
        binding = db.execute(
            "SELECT skill FROM production_calls WHERE command_id=? AND state='ready'",
            (draft.request,),
        ).fetchone()
        require(binding and binding["skill"] == skill()["sha256"], "PRODUCTION_SKILL_UNAVAILABLE")
        require(
            draft.valid
            and draft.revision == payload["revision"]
            and payload["digest"] == draft.preview["digest"],
            INVALID_DRAFT,
        )
        require(not ledger.stopped(db, actor, draft.request), INVALID_DRAFT)
        self.snapshot(draft.base)
        snapshot = draft.snapshot
        location = self._target(snapshot.pin)
        location.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # A previous crash after rename but before commit leaves an invisible copy.
        # Reuse it only when the whole directory matches the already confirmed draft.
        if not location.exists():
            saved(draft.root(), snapshot.meta)
            draft.root().rename(location)
        saved(location, snapshot.meta)
        self.runtime.check_binding()
        revision = draft.revision + 1
        ledger.register(db, revision, snapshot.meta)
        answer = dict(ok=True, revision=revision, release=snapshot.release)
        ledger.record(db, actor, key, checksum, "save", snapshot.pin, answer)
        return answer
