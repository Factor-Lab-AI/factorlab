"""Coordinate private proposals, interruptible drafts and one atomic L1 selection."""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
import tempfile
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from threading import RLock

from factorlab.jobs import bridge, providers
from factorlab.production.collectors import CollectorError, preview_collector
from factorlab.project import digest, safe

from . import ledger, legacy, sources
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
    "CHANNEL_PROMPT_INVALID",
    "INVALID_PROFILE",
    "INVALID_COMMAND",
    "STALE_REVISION",
    "SOURCE_INTEGRITY",
    "SOURCE_CONFLICT",
    "SOURCE_NOT_FOUND",
    "INVALID_SPEC",
    "INVALID_SCRIPT",
    "COLLECTION_BUSY",
    "COLLECTION_FAILED",
    "INVALID_OUTPUT",
    "INCOMPLETE_OUTPUT",
    "ARTIFACT_INTEGRITY",
}

_COLLECTOR_COMMAND = ".venv/bin/python -I -m factorlab collect {}"


def _collector_summary(item: dict) -> dict:
    """Public collector summary: everything except the reviewed script source."""
    return {
        "pin": item["pin"],
        "spec": item["spec"],
        "script_sha256": item["script_sha256"],
        "script_path": item["script_path"],
        "collected": item["collected"],
        "status": item["status"],
        "last_attempt": item["last_attempt"],
        "latest": item["latest"],
        "command": _COLLECTOR_COMMAND.format(item["pin"]),
    }


def _sqlite_failure(exc: sqlite3.Error) -> str:
    if isinstance(exc, sqlite3.OperationalError) and getattr(exc, "sqlite_errorcode", 0) & 0xff in (
        sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED,
    ):
        return "COLLECTION_BUSY"
    return "PRODUCTION_UNAVAILABLE"


@contextmanager
def _read_db(factory):
    try:
        with factory() as db:
            yield db
    except sqlite3.Error as exc:
        raise ValueError(_sqlite_failure(exc)) from None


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
        self.collector_drafts: dict[str, SourceDraft] = {}
        self.answers: dict[str, dict] = {}
        self.run_id = runtime.run.summary["run_id"]
        self.folder = safe(runtime.state, "production")
        with self.db() as db:
            db.executescript(ledger.SCHEMA)

    def listing(self) -> dict:
        resource = skill()
        base = original(self.runtime.run).pin
        with _read_db(self.db) as db:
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
        with _read_db(self.db) as db:
            meta = ledger.resolve(db, pin)
        return saved(self._target(pin), meta)

    def detail(self, pin: str) -> dict:
        version = self.snapshot(pin)
        return version.preview(draft_id=pin)

    @staticmethod
    def _verified_legacy(db, pin: str) -> dict:
        entry = ledger.source(db, pin)
        plan = sources.definition(entry["spec"])
        require(
            entry["source_id"] == plan["source_id"] == pin
            and entry["script_sha256"] == plan["script_sha256"],
            INVALID_DRAFT,
        )
        return plan

    def source(self, pin: str) -> dict:
        require(sha(pin), SCOPE)
        with _read_db(self.db) as db:
            plan = self._verified_legacy(db, pin)
            mapped = ledger.transfer_of(db, pin)
        if mapped is None:
            return dict(plan, collector=None)
        expected = legacy.preview_for(plan["spec"])
        require(mapped == expected["pin"], "SOURCE_INTEGRITY")
        collector = self._collector_summary(mapped)
        require(collector["script_sha256"] == expected["script_sha256"], "SOURCE_INTEGRITY")
        return dict(plan, collector=collector)

    def _collector_summary(self, pin: str) -> dict:
        from factorlab.production.collectors import get_collector

        return _collector_summary(get_collector(self.runtime.project.root, self.run_id, pin))

    def collectors(self) -> dict:
        from factorlab.production.collectors import list_collectors

        items = list_collectors(self.runtime.project.root, self.run_id)
        return {"collectors": [_collector_summary(item) for item in items]}

    def collector(self, pin: str) -> dict:
        from factorlab.production.collectors import get_collector

        require(sha(pin), SCOPE)
        item = get_collector(self.runtime.project.root, self.run_id, pin)
        return dict(item, command=_COLLECTOR_COMMAND.format(pin))

    def collector_rows(self, pin: str, *, page: int, page_size: int, release_sha256: str) -> dict:
        from factorlab.production.collectors import collection_rows

        require(sha(pin), SCOPE)
        result = collection_rows(
            self.runtime.project.root, self.run_id, pin,
            page=page, page_size=page_size, release_sha256=release_sha256 or None,
        )
        integer_columns = {column["name"] for column in result["columns"] if column["type"] == "INTEGER"}
        for row in result["rows"]:
            for name in integer_columns:
                value = row[name]
                if type(value) is int and abs(value) >= 2**53:
                    row[name] = str(value)
        return result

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
        if "release" in receipt or "source_id" in receipt or "pin" in receipt or "collector" in receipt:
            return receipt
        if receipt["status"] == "cancelled":
            return _CANCELLED.copy()
        if receipt["status"] == "source_ready":
            plan = self.source_drafts.get(receipt["draft_id"])
            require(plan and plan.owner == actor, INVALID_DRAFT)
            return dict(ok=True, status="source_ready", answer="SOURCE_READY", preview=plan.preview)
        if receipt["status"] == "collector_ready":
            plan = self.collector_drafts.get(receipt["draft_id"])
            require(plan and plan.owner == actor, INVALID_DRAFT)
            return dict(ok=True, status="collector_ready", answer="COLLECTOR_READY", preview=plan.preview)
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
        staged: list[tuple[str, str]] = []
        completed = False
        try:
            result = self._dispatch(action, payload, command_id, actor, staged)
            completed = True
            return result
        except sqlite3.Error as exc:
            raise ValueError(_sqlite_failure(exc)) from None
        except OSError:
            raise ValueError("PRODUCTION_UNAVAILABLE") from None
        finally:
            if staged and not completed:
                from factorlab.production.collectors import discard_staged_collector

                # Registry._db has exited and rolled back. Compensation is ownership-scoped;
                # a committed stage or an interrupted cleanup stays safe to retry.
                for pin, stage_id in staged:
                    with suppress(CollectorError, OSError, sqlite3.Error):
                        discard_staged_collector(
                            self.runtime.project.root, pin, run_id=self.run_id, stage_id=stage_id
                        )

    def _dispatch(self, action: str, payload: dict, command_id: str, actor: str,
                  staged: list[tuple[str, str]]) -> dict:
        require(action in (
            "generate", "cancel", "save", "save_source", "save_collector",
            "preview_transfer_source", "transfer_source",
        ))
        require(payload.get("run_id") == self.run_id, SCOPE)
        checksum = digest([action, payload])
        key = command_id
        if action in ("save_collector", "transfer_source"):
            from factorlab.production.collectors import collector_database

            transaction = collector_database(self.runtime.project.root, self.run_id, self.db)
        else:
            transaction = self.db()
        # Never hold the transaction or the service lock during model or data generation.
        with self.lock, transaction as db:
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
            if action == "save_collector":
                return self._save_collector(db, actor, key, checksum, payload, staged)
            if action == "preview_transfer_source":
                return self._preview_transfer_source(db, actor, key, checksum, payload)
            if action == "transfer_source":
                return self._transfer_source(db, actor, key, checksum, payload, staged)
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

        emitted = False

        def reserve(prompt_pin: str) -> None:
            nonlocal emitted
            emitted = True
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
            proposal = plan(self.runtime, payload, content, files, context, reserve, base,
                            prior=prior.snapshot if prior else None)
            if "question" in proposal:
                answer = dict(ok=True, status="clarify", answer=proposal["question"])
            elif "source" in proposal:
                identity = secrets.token_hex(32)
                preview = sources.definition(proposal["source"])
                preview["draft_id"] = identity
                preview["digest"] = digest([actor, checksum, content["sha256"], preview["source_id"], identity])
                answer = dict(ok=True, status="source_ready", answer="SOURCE_READY", preview=preview)
            elif "collector" in proposal:
                try:
                    preview = preview_collector(
                        proposal["collector"]["spec"], proposal["collector"]["code"]
                    )
                except CollectorError:
                    raise ValueError(INVALID_REPLY) from None
                identity = secrets.token_hex(32)
                preview = {
                    "kind": "collector",
                    "draft_id": identity,
                    "revision": payload["revision"],
                    "pin": preview["pin"],
                    "spec": preview["spec"],
                    "script": preview["script"],
                    "script_sha256": preview["script_sha256"],
                    "script_path": preview["script_path"],
                    "command": _COLLECTOR_COMMAND.format(preview["pin"]),
                }
                answer = dict(ok=True, status="collector_ready", answer="COLLECTOR_READY", preview=preview)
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
            if prior is not None and ("error" not in answer or emitted):
                prior.valid = False
            if answer.get("status") == "ready":
                draft = Draft(
                    actor, key, inputs, payload["revision"], base.pin, recipe, preview, snap, holder
                )
                self._remember(self.drafts, identity, draft)
            elif holder is not None:
                holder.cleanup()
            if answer.get("status") == "source_ready":
                self._remember(self.source_drafts, identity, SourceDraft(actor, key, payload["revision"], preview))
            if answer.get("status") == "collector_ready":
                self._remember(self.collector_drafts, identity, SourceDraft(actor, key, payload["revision"], preview))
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

    def _stage_collector(self, db, preview, staged: list[tuple[str, str]]) -> dict:
        from factorlab.production.collectors import stage_collector

        summary = stage_collector(
            self.runtime.project.root, preview["spec"], preview["script"], run_id=self.run_id, tx=db
        )
        if summary["stage_id"] is not None:
            staged.append((summary["pin"], summary["stage_id"]))
        require(
            summary["pin"] == preview["pin"] and summary["script_sha256"] == preview["script_sha256"],
            "SOURCE_INTEGRITY",
        )
        return _collector_summary(summary)

    def _publish_collector(self, db, actor, key, checksum, preview, staged, *, legacy_pin=None) -> dict:
        from factorlab.production.collectors.transactions import marker

        pin = preview["pin"]
        current_revision = ledger.revision(db)
        revision_key = ("save", pin) if legacy_pin is None else ("transfer", legacy_pin)
        existing_revision = ledger.collector_revision(db, *revision_key)
        expected_revision = existing_revision or (current_revision + 1, *revision_key)
        summary = self._stage_collector(db, preview, staged)
        expected_marker = marker(db, pin)

        result = {
            "ok": True,
            "status": "collector_saved",
            "answer": "COLLECTOR_SAVED",
            "collector": summary,
        }
        if legacy_pin is None:
            action = "save_collector"
            ledger.advance_collector_revision(db, *revision_key)
        else:
            action = "transfer_source"
            result["legacy_pin"] = legacy_pin
            ledger.register_transfer(db, legacy_pin, pin)
        ledger.record(db, actor, key, checksum, action, pin, result)
        ledger.verify_collector_write(
            db, revision_row=expected_revision,
            latest_revision=max(current_revision, expected_revision[0]),
            transfer=None if legacy_pin is None else (legacy_pin, pin),
            actor=actor, key=key, checksum=checksum, action=action, pin=pin, result=result,
        )
        if marker(db, pin) != expected_marker:
            raise sqlite3.DatabaseError("PRODUCTION_UNAVAILABLE")
        return result

    def _save_collector(self, db, actor, key, checksum, payload, staged) -> dict:

        require(
            set(payload) == {"run_id", "revision", "draft_id", "pin"}
            and sha(payload["draft_id"]) and sha(payload["pin"]),
            INVALID_DRAFT,
        )
        draft = self.collector_drafts.get(payload["draft_id"])
        require(
            draft
            and draft.owner == actor
            and draft.revision == payload["revision"]
            and payload["pin"] == draft.preview["pin"],
            INVALID_DRAFT,
        )
        require(not ledger.stopped(db, actor, draft.request), INVALID_DRAFT)
        binding = db.execute(
            "SELECT skill FROM production_calls WHERE command_id=? AND state='collector_ready'",
            (draft.request,),
        ).fetchone()
        require(binding and binding["skill"] == skill()["sha256"], "PRODUCTION_SKILL_UNAVAILABLE")
        self.runtime.check_binding()
        require("legacy_pin" not in draft.preview, INVALID_DRAFT)
        try:
            checked = preview_collector(draft.preview["spec"], draft.preview["script"])
        except (CollectorError, KeyError):
            raise ValueError(INVALID_DRAFT) from None
        require(
            checked["pin"] == payload["pin"]
            and all(draft.preview.get(field) == value for field, value in checked.items()),
            INVALID_DRAFT,
        )
        return self._publish_collector(db, actor, key, checksum, checked, staged)

    def _preview_transfer_source(self, db, actor, key, checksum, payload) -> dict:
        require(
            set(payload) == {"run_id", "revision", "pin"} and sha(payload["pin"]),
            INVALID_DRAFT,
        )
        legacy_pin = payload["pin"]
        entry = self._verified_legacy(db, legacy_pin)
        try:
            converted = legacy.preview_for(entry["spec"])
        except CollectorError as exc:
            raise ValueError(str(exc)) from None
        identity = secrets.token_hex(32)
        preview = {
            "kind": "collector",
            "draft_id": identity,
            "revision": payload["revision"],
            "legacy_pin": legacy_pin,
            "pin": converted["pin"],
            "spec": converted["spec"],
            "script": converted["script"],
            "script_sha256": converted["script_sha256"],
            "script_path": converted["script_path"],
            "command": _COLLECTOR_COMMAND.format(converted["pin"]),
        }
        result = dict(ok=True, status="collector_ready", answer="COLLECTOR_READY", preview=preview)
        self.runtime.check_binding()
        self._remember(
            self.collector_drafts, identity, SourceDraft(actor, key, payload["revision"], preview)
        )
        ledger.record(
            db, actor, key, checksum, "preview_transfer_source", identity,
            {"ok": True, "status": "collector_ready", "draft_id": identity},
        )
        return result

    def _transfer_source(self, db, actor, key, checksum, payload, staged) -> dict:

        require(
            set(payload) == {"run_id", "revision", "draft_id", "pin", "legacy_pin"}
            and sha(payload["draft_id"]) and sha(payload["pin"]) and sha(payload["legacy_pin"]),
            INVALID_DRAFT,
        )
        draft = self.collector_drafts.get(payload["draft_id"])
        require(
            draft
            and draft.owner == actor
            and draft.revision == payload["revision"]
            and draft.preview.get("legacy_pin") == payload["legacy_pin"]
            and draft.preview["pin"] == payload["pin"],
            INVALID_DRAFT,
        )
        require(not ledger.stopped(db, actor, draft.request), INVALID_DRAFT)
        # Materialize only from the draft's original conversion of the still-registered legacy source.
        entry = self._verified_legacy(db, payload["legacy_pin"])
        original_preview = legacy.preview_for(entry["spec"])
        require(
            original_preview["pin"] == draft.preview["pin"]
            and original_preview["script_sha256"] == draft.preview["script_sha256"]
            and original_preview["script"] == draft.preview["script"]
            and original_preview["spec"] == draft.preview["spec"],
            INVALID_DRAFT,
        )
        existing = ledger.transfer_of(db, entry["source_id"])
        require(existing is None or existing == original_preview["pin"], "SOURCE_CONFLICT")
        self.runtime.check_binding()
        return self._publish_collector(
            db, actor, key, checksum, original_preview, staged, legacy_pin=entry["source_id"]
        )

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
