"""Versioned local configuration, command audit and reconnectable change events."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from .studio_rules import validate_config


def digest(obj: object) -> str:
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    ).hexdigest()


def check_parameters(
    config: dict, params: dict, options: dict, *, proposal: bool = False
) -> None:
    """Whitelist layer-specific parameters before starting a job or accepting a handoff."""
    if not isinstance(params, dict):
        raise ValueError("INVALID_PARAMS")
    fields = params.copy()
    if proposal:
        note = fields.pop("note", "")
        if not isinstance(note, str) or len(note) > 500:
            raise ValueError("INVALID_NOTE")
    if config["dataset"] != "project":
        raise ValueError("INVALID_DATASET")
    identity = config["params"].get("plugin")
    catalog = {p["id"]: p for p in options["catalog"][config["layer"]]}
    if (not isinstance(identity, str) or identity not in catalog
            or fields.pop("plugin", identity) != identity):
        raise ValueError("INVALID_PLUGIN")
    choices = catalog[identity]["choices"]
    for key, value in fields.items():
        if key not in choices or not any(
            value == candidate and (type(value) is type(candidate)
                                    or (type(value) is int and type(candidate) is float))
            for candidate in choices[key]
        ):
            raise ValueError("INVALID_PARAMS")
    if not proposal and not config.get("profile_id"):
        size = 1
        for key, values in choices.items():
            if key not in fields:
                size *= len(values)
        runs = config["generations"] * config["iterations"] * config["candidates"]
        if min(config["budget"], runs) > size:
            raise ValueError("SEARCH_SPACE_EXHAUSTED")


class Registry:
    """Private state. Events are refresh notices, never a substitute for the actual ledger."""

    def __init__(
        self,
        state: Path,
        *,
        project_root: Path | None = None,
        project_id: str | None = None,
    ):
        if (project_root is None) != (project_id is None):
            raise ValueError("PREFERENCE_CONFLICT")
        self.project_root = None
        self.project_id = None
        self._store_path = None
        state = Path(state)
        if project_root is not None:
            from . import preferences as pref

            try:
                root, store_path = pref.open_project(project_root, project_id)
            except sqlite3.Error as exc:
                raise ValueError(pref.map_sqlite_error(exc)) from None
            self.project_root = root
            self.project_id = project_id
            self._store_path = store_path
        try:
            if state.is_symlink():
                raise ValueError("PREFERENCE_CONFLICT")
            state.mkdir(parents=True, exist_ok=True)
        except OSError:
            raise ValueError("PREFERENCE_UNAVAILABLE") from None
        self._commands = threading.RLock()
        self.path = state / "studio.sqlite"
        with self._db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS settings(id TEXT PRIMARY KEY,resource TEXT,value TEXT);
            CREATE TABLE IF NOT EXISTS journal(seq INTEGER PRIMARY KEY, at TEXT, resource TEXT, action TEXT,
              object_id TEXT, command_id TEXT, request_sha TEXT, response TEXT, UNIQUE(resource, command_id));
            CREATE TABLE IF NOT EXISTS changes(seq INTEGER PRIMARY KEY,resource TEXT,digest TEXT);
            CREATE TABLE IF NOT EXISTS intents(resource TEXT,command_id TEXT,at TEXT,action TEXT,
                request_sha TEXT,PRIMARY KEY(resource,command_id));
            CREATE TABLE IF NOT EXISTS model_retries(handoff TEXT PRIMARY KEY,profile_id TEXT,previous_id TEXT,command_id TEXT,actor TEXT,pin TEXT);
            CREATE TABLE IF NOT EXISTS model_grants(run_id TEXT PRIMARY KEY,config_sha TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS pending_model_grants(
              command_id TEXT PRIMARY KEY,request_sha TEXT NOT NULL,config_sha TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS attempts(id TEXT PRIMARY KEY,state TEXT);
            """)

            for table in ("journal", "intents"):
                if "actor" not in {
                    r[1] for r in db.execute(f"PRAGMA table_info({table})")
                }:
                    db.execute(
                        f"ALTER TABLE {table} ADD COLUMN actor TEXT NOT NULL DEFAULT 'legacy'"
                    )
        if self._store_path is not None:
            from . import preferences as pref

            try:
                pref.migrate(self, state)
                pref.ensure_binding(state, self.project_root, self.project_id)
            except sqlite3.Error as exc:
                raise ValueError(pref.map_sqlite_error(exc)) from None

    @contextmanager
    def _db(self, *, attach: bool = False) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.row_factory = sqlite3.Row
            if attach:
                if self._store_path is None:
                    raise ValueError("PREFERENCE_CONFLICT")
                from .preferences import check_database_path

                check_database_path(self._store_path)
                db.execute("ATTACH DATABASE ? AS prefs", (str(self._store_path),))
            yield db

    def list(self, resource: str) -> list[dict]:
        if self._store_path is not None and resource in ("profiles", "teams", "templates"):
            from . import preferences as pref

            with pref.read_store(self._store_path, self.project_id) as store:
                return store.items(resource)
        with self._db() as db:
            if resource == "records":
                return [
                    dict(row)
                    for row in db.execute(
                        "SELECT seq,at,resource,action,object_id,command_id,request_sha,actor FROM journal ORDER BY seq DESC LIMIT 200"
                    )
                ]
            return [
                self._decode(row)
                for row in db.execute(
                    "SELECT * FROM settings WHERE resource=? ORDER BY rowid DESC",
                    (resource,),
                )
            ]

    @staticmethod
    def _decode(row: sqlite3.Row) -> dict:
        item = json.loads(row["value"])
        if digest([row["resource"], item]) != row["id"]:
            raise ValueError("SETTING_MISMATCH")
        return {**item, "id": row["id"]}

    def profile(self, key: str) -> dict:
        if self._store_path is not None:
            from . import preferences as pref

            with pref.read_store(self._store_path, self.project_id) as store:
                return pref.project_profile(store, key)
        with self._db() as db:
            row = db.execute(
                "SELECT * FROM settings WHERE resource='profiles' AND id=?", (key,)
            ).fetchone()
            if not row:
                raise ValueError("PROFILE_NOT_FOUND")
            return self._decode(row)

    def agent_enabled(self, profile: dict) -> bool:
        if profile["mode"] != "cli":
            return True
        from .agents import blocked_by

        return not blocked_by(profile["provider"], self.agents_state()["disabled"])

    def require_enabled(self, profile: dict) -> None:
        if not self.agent_enabled(profile):
            raise ValueError("AGENT_DISABLED")

    def validate(self, data: dict, options: dict) -> dict:
        config = validate_config(data)
        if any(
            config[k] > 10000
            for k in ("generations", "candidates", "iterations", "budget", "patience")
        ):
            raise ValueError("BUDGET_LIMIT")
        if config["profile_id"]:
            if "design" in config or self.profile(config["profile_id"])["mode"] != "manual":
                raise ValueError("INVALID_PROFILE")
        if "design" in config:
            design = config["design"]
            if (
                design["mode"] != "explore" or design["formula"]
                or design["max_calls"] > 10000
                or len(design["hypothesis"]) > 500
                or set(design) - {"version", "mode", "hypothesis", "formula", "roles",
                                  "max_calls", "role_limits", "service_pins"}
            ):
                raise ValueError("INVALID_DESIGN")
            profiles = set(design["roles"].values()) - {"", "manual"}
            pinnable = {pid for pid in profiles if self.profile(pid)["mode"] in ("compatible", "cli")}
            if not set(design.get("service_pins", {})) <= pinnable:
                raise ValueError("INVALID_DESIGN")
        check_parameters(config, config["params"], options)
        return config

    def granted(self, run: dict) -> bool:
        """A template or a private job receipt alone can never grant model access."""
        with self._db() as db:
            return db.execute(
                "SELECT 1 FROM model_grants WHERE run_id=? AND config_sha=?",
                (run["run_id"], digest(run["config"])),
            ).fetchone() is not None

    @staticmethod
    def _prepare_grant(db, jobs, command_id: str, request_sha: str, config: dict, replay: bool) -> None:
        """Commit proof alongside the intent. A replay cannot change any host pin."""
        proof = (command_id, request_sha, digest(config))
        if replay:
            if not db.execute(
                "SELECT 1 FROM pending_model_grants WHERE command_id=? "
                "AND request_sha=? AND config_sha=?", proof
            ).fetchone():
                raise ValueError("IDEMPOTENCY_CONFLICT")
            return
        if jobs.receipt(command_id) is not None:
            raise ValueError("IDEMPOTENCY_CONFLICT")
        db.execute("INSERT INTO pending_model_grants VALUES(?,?,?)", proof)

    @staticmethod
    def _finish_grant(db, jobs, command_id: str, request_sha: str, run_id: str) -> None:
        """Bind prior, explicit consent to the exact configuration committed by Jobs."""
        pending = db.execute(
            "SELECT config_sha FROM pending_model_grants WHERE command_id=? AND request_sha=?",
            (command_id, request_sha),
        ).fetchone()
        if pending and digest(jobs.detail(run_id)["config"]) == pending[0]:
            db.execute("INSERT INTO model_grants VALUES(?,?)", (run_id, pending[0]))

    def preferences(self) -> dict:
        from . import preferences as pref

        if self._store_path is None:
            return self._legacy_preferences()
        with pref.read_store(self._store_path, self.project_id) as store:
            return store.snapshot()

    def _legacy_preferences(self) -> dict:
        from . import preferences as pref
        from . import team as team_module
        from .agents import read_settings

        with self._db() as db:
            agents_state = read_settings(db)
            profiles = [
                self._decode(row)
                for row in db.execute(
                    "SELECT * FROM settings WHERE resource='profiles' ORDER BY rowid DESC"
                )
            ]
            teams = [
                self._decode(row)
                for row in db.execute(
                    "SELECT * FROM settings WHERE resource='teams' ORDER BY rowid DESC"
                )
            ]
            templates = [
                self._decode(row)
                for row in db.execute(
                    "SELECT * FROM settings WHERE resource='templates' ORDER BY rowid DESC"
                )
            ]
        roles = team_module.load(self.path.parent)
        agents_value = {
            "default": agents_state["default"],
            "disabled": agents_state["disabled"],
            "models": agents_state["models"],
        }
        return {
            "schema": 1,
            "project_id": "",
            "revision": digest(["legacy-preferences", agents_state["id"],
                                pref.roles_version(roles), [p["id"] for p in profiles],
                                [t["id"] for t in teams], [t["id"] for t in templates]]),
            "agents": {"id": agents_state["id"], "value": agents_value},
            "roles": {"id": pref.roles_version(roles), "value": roles},
            "profiles": profiles,
            "teams": teams,
            "templates": templates,
            "chat": {layer: None for layer in pref.LAYERS},
            "history": {"agents": [], "roles": [],
                        "chat": {layer: [] for layer in pref.LAYERS}},
            "migrations": [],
        }

    def chat_preference(self, layer: str) -> dict | None:
        from . import preferences as pref

        return pref.chat_preference(self, layer)

    def agents_state(self) -> dict:
        from . import preferences as pref

        return pref.current_agents_state(self)

    def dispatch(
        self,
        runtime: object,
        resource: str,
        action: str,
        payload: dict,
        command_id: str,
        actor: str = "local-script",
    ) -> dict:
        if resource == "preferences" and self._store_path is None:
            raise ValueError("PREFERENCE_CONFLICT")
        if resource == "production":
            return runtime.production.dispatch(action, payload, command_id, actor)
        if resource == "assistant":
            return runtime.assistant.dispatch(action, payload, command_id, actor)
        if resource == "team" and action == "test":
            return self._trial(payload, command_id, actor)
        with self._commands:
            return self._dispatch(runtime, resource, action, payload, command_id, actor)

    def _trial(self, payload, command_id, actor):
        from .providers import calls_enabled, disabled_result, smoke

        sha = digest(["test", payload])
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute(
                "SELECT request_sha,response FROM journal WHERE resource='team' AND command_id=?",
                (command_id,),
            ).fetchone()
            if prior:
                if prior[0] != sha:
                    raise ValueError("IDEMPOTENCY_CONFLICT")
                return json.loads(prior[1])
            if db.execute(
                "SELECT 1 FROM intents WHERE resource='team' AND command_id=?",
                (command_id,),
            ).fetchone():
                raise ValueError("IDEMPOTENCY_CONFLICT")
            if set(payload) != {"profile_id"} or not isinstance(
                payload["profile_id"], str
            ):
                raise ValueError("INVALID_PROFILE")
            profile = self.profile(payload["profile_id"])
            if profile["mode"] == "manual":
                raise ValueError("INVALID_PROFILE")
            # Claim before any chargeable work. A crash must never replay inference.
            unknown = dict(ok=True, ready=False, reason="TEST_INTERRUPTED")
            db.execute(
                "INSERT INTO journal VALUES(NULL,?,'team','test',?,?,?,?,?)",
                (
                    datetime.now(timezone.utc).isoformat(),
                    profile["id"],
                    command_id,
                    sha,
                    json.dumps(unknown),
                    actor,
                ),
            )
        if not calls_enabled():
            result = disabled_result()
        elif not self.agent_enabled(profile):
            result = dict(ok=True, ready=False, reason="AGENT_DISABLED")
        else:
            result = smoke(profile, is_enabled=self.agent_enabled)
        with self._db() as db:
            db.execute(
                "UPDATE journal SET response=? WHERE resource='team' AND command_id=?",
                (json.dumps(result), command_id),
            )
            db.execute("INSERT INTO changes VALUES(NULL,'records',?)", (sha,))
        return result

    @staticmethod
    def _event_digest(runtime: object, resource: str, request_sha: str) -> str:
        # Jobs notifications always refer to a queue snapshot, including recovered receipts.
        return digest(runtime.jobs.list()) if resource == "jobs" else request_sha

    def recover(self, runtime: object) -> None:
        """Reconcile private receipts before workers start. Never repeat an uncommitted action."""
        with self._commands, self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            for row in db.execute("SELECT * FROM intents ORDER BY rowid").fetchall():
                resource = row["resource"]
                if resource == "team":
                    from .team import _read_state

                    saved = (
                        (_read_state(runtime.state) or {})
                        .get("receipts", {})
                        .get(row["command_id"])
                    )
                    result = {"ok": True, "roles": saved} if saved else None
                else:
                    result = getattr(runtime, resource).receipt(row["command_id"])
                if result and result["ok"]:
                    identity = result.get("run_id") or result.get("account_id") or resource
                    if resource == "jobs" and row["action"] == "start":
                        self._finish_grant(
                            db, runtime.jobs, row["command_id"], row["request_sha"], identity
                        )
                    db.execute(
                        "INSERT INTO journal VALUES(NULL,?,?,?,?,?,?,?,?)",
                        (
                            row["at"],
                            resource,
                            row["action"],
                            identity,
                            row["command_id"],
                            row["request_sha"],
                            json.dumps(result),
                            row["actor"],
                        ),
                    )
                    db.execute(
                        "INSERT INTO changes VALUES(NULL,?,?)",
                        (
                            resource,
                            self._event_digest(runtime, resource, row["request_sha"]),
                        ),
                    )
            db.execute("DELETE FROM intents")
            db.execute("DELETE FROM pending_model_grants")

            pending = {
                r[0]
                for r in db.execute("SELECT id FROM attempts WHERE state='requested'")
            }
            if pending:
                jobs = runtime.jobs.list()
                changed = False
                for job in jobs:
                    if job["state"] not in ("waiting", "paused"):
                        continue
                    handoff = runtime.jobs.detail(job["run_id"]).get("handoff")
                    if handoff and handoff["handoff_id"] in pending:
                        db.execute(
                            "UPDATE attempts SET state='manual_required' WHERE id=?",
                            (handoff["handoff_id"],),
                        )
                        changed = True
                if changed:
                    db.execute(
                        "INSERT INTO changes VALUES(NULL,'jobs',?)", (digest(jobs),)
                    )
                db.execute("UPDATE attempts SET state='closed' WHERE state='requested'")

    def _dispatch(
        self,
        runtime: object,
        resource: str,
        action: str,
        payload: dict,
        command_id: str,
        actor: str = "local-script",
    ) -> dict:
        from . import preferences as pref

        try:
            return self._dispatch_inner(runtime, resource, action, payload, command_id, actor)
        except sqlite3.Error as exc:
            raise ValueError(pref.map_sqlite_error(exc)) from None

    def _dispatch_inner(
        self,
        runtime: object,
        resource: str,
        action: str,
        payload: dict,
        command_id: str,
        actor: str = "local-script",
    ) -> dict:
        from . import preferences as pref

        checksum = digest([action, payload])
        needs_prefs = (
            self._store_path is not None
            and (
                resource in ("preferences", "agents")
                or (resource == "team" and action == "save")
                or (resource in ("profiles", "teams", "templates") and action == "save")
            )
        )
        with self._db(attach=needs_prefs) as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT * FROM journal WHERE resource=? AND command_id=?",
                (resource, command_id),
            ).fetchone()
            if row:
                if row["request_sha"] != checksum:
                    raise ValueError("IDEMPOTENCY_CONFLICT")
                return json.loads(row["response"])
            store = (
                pref.Store(db, "prefs.", self._store_path, self.project_id)
                if needs_prefs else None
            )
            if store is not None:
                store.assert_identity()
                prior_command = store.command(resource, command_id)
                if prior_command is not None:
                    if prior_command["request_sha"] != checksum:
                        raise ValueError("IDEMPOTENCY_CONFLICT")
                    return prior_command["response"]

            def persist_intent() -> None:
                # Persist only identity and digest before crossing the private database boundary.
                prior = db.execute(
                    "SELECT request_sha FROM intents WHERE resource=? AND command_id=?",
                    (resource, command_id),
                ).fetchone()
                if prior and prior[0] != checksum:
                    raise ValueError("IDEMPOTENCY_CONFLICT")
                if grant:
                    self._prepare_grant(db, runtime.jobs, command_id, checksum, payload, bool(prior))
                db.execute(
                    "INSERT OR IGNORE INTO intents VALUES(?,?,?,?,?,?)",
                    (
                        resource,
                        command_id,
                        datetime.now(timezone.utc).isoformat(),
                        action,
                        checksum,
                        actor,
                    ),
                )
                db.commit()

            grant = False
            if resource == "agents":
                if store is not None:
                    identity, result = pref.project_agents_update(
                        store, action, payload, command_id, actor
                    )
                else:
                    from .agents import update

                    identity, result = update(db, action, payload)
            elif resource == "models" and action == "retry":
                identity, result = runtime.queue_retry(db, payload, command_id, actor)
            elif resource == "team" and action == "save" and store is not None:
                identity, result = pref.project_team_save(store, payload, command_id, actor)
                if not result.get("ok"):
                    raise ValueError(result.get("error", "COMMAND_REJECTED"))
            elif resource == "team":
                if action == "save":
                    persist_intent()
                try:
                    identity, result = runtime.extra(
                        resource, action, payload, command_id
                    )
                except ValueError:
                    db.execute(
                        "DELETE FROM intents WHERE resource=? AND command_id=?",
                        (resource, command_id),
                    )
                    db.commit()
                    raise
                db.execute(
                    "DELETE FROM intents WHERE resource=? AND command_id=?",
                    (resource, command_id),
                )
                if not result.get("ok"):
                    raise ValueError(result.get("error", "COMMAND_REJECTED"))
            elif resource in ("profiles", "templates", "teams") and action == "save":
                name = payload.get("name")
                if not isinstance(name, str) or not name.strip() or len(name) > 100:
                    raise ValueError("INVALID_NAME")
                from . import providers

                if resource == "profiles":
                    if "id" in payload or not {"mode", "provider", "model"} <= set(
                        payload
                    ):
                        raise ValueError("INVALID_PROFILE")
                    providers.validate(payload)
                    self.require_enabled(payload)
                elif resource == "teams":
                    providers.verify_team(payload, self)
                else:
                    if set(payload) != {"name", "config"}:
                        raise ValueError("INVALID_TEMPLATE")
                    payload = {
                        "name": name,
                        "config": self.validate(payload["config"], runtime.options),
                    }
                identity = digest([resource, payload])
                if store is not None:
                    pref.save_item(store, resource, identity, payload, command_id, actor)
                else:
                    db.execute(
                        "INSERT OR IGNORE INTO settings VALUES(?,?,?)",
                        (identity, resource, json.dumps(payload)),
                    )
                result = {"ok": True, "id": identity}
            elif resource == "preferences":
                identity, result = pref.project_preferences_action(
                    store, action, payload, command_id, actor
                )
            elif resource in ("jobs", "books") and action in {
                "start",
                "pause",
                "resume",
                "stop",
                "reply",
            }:
                port = runtime.jobs if resource == "jobs" else runtime.books
                if action == "reply":
                    if resource != "jobs" or set(payload) != {
                        "run_id",
                        "handoff_id",
                        "proposal",
                    }:
                        raise ValueError("INVALID_HANDOFF")
                    run = port.detail(payload["run_id"])
                    runtime.verify_handoff(run, payload["handoff_id"])
                    config = run["config"]
                    if "design" in config:
                        runtime.validate_stage(run, payload["proposal"])
                    else:
                        check_parameters(
                            config, payload["proposal"], runtime.options, proposal=True
                        )
                if action == "start" and resource == "jobs":
                    payload, grant = runtime.prepare_job(payload)
                persist_intent()
                result = port.command(action, payload, command_id)
                if grant:
                    if result.get("ok"):
                        self._finish_grant(db, port, command_id, checksum, result["run_id"])
                    db.execute("DELETE FROM pending_model_grants WHERE command_id=?", (command_id,))
                db.execute(
                    "DELETE FROM intents WHERE resource=? AND command_id=?",
                    (resource, command_id),
                )
                if not result.get("ok"):
                    db.commit()
                    raise ValueError(result.get("error", "COMMAND_REJECTED"))
                identity = (
                    result.get("run_id")
                    or result.get("account_id")
                    or payload.get("account_id")
                )
            else:
                raise ValueError("INVALID_COMMAND")
            if store is not None:
                store.save_command(resource, command_id, checksum, result, pref.now())
            db.execute(
                "INSERT INTO journal VALUES(NULL,?,?,?,?,?,?,?,?)",
                (
                    datetime.now(timezone.utc).isoformat(),
                    resource,
                    action,
                    identity,
                    command_id,
                    checksum,
                    json.dumps(result),
                    actor,
                ),
            )
            db.execute(
                "INSERT INTO changes VALUES(NULL,?,?)",
                (resource, self._event_digest(runtime, resource, checksum)),
            )
            if resource == "preferences" and action == "restore":
                # Existing tabs subscribe to agent / team transitions to invalidate
                # pending confirmations. Restoring a version has the same effect.
                changed = {"roles": "team", "agents": "agents"}.get(result["kind"])
                if changed:
                    db.execute("INSERT INTO changes VALUES(NULL,?,?)", (changed, checksum))
        return result

    def claim(self, handoff_id: str) -> bool:
        with self._db() as db:
            return (
                db.execute(
                    "INSERT OR IGNORE INTO attempts VALUES(?,'requested')",
                    (handoff_id,),
                ).rowcount
                == 1
            )

    def handoff_status(self, handoff_id: str, error: str | None = None) -> str | None:
        with self._db() as db:
            if error:
                db.execute(
                    "UPDATE attempts SET state=? WHERE id=?", (error, handoff_id)
                )
            row = db.execute(
                "SELECT state FROM attempts WHERE id=?", (handoff_id,)
            ).fetchone()
            return ("requested" if row[0] == "queued" else row[0]) if row else None

    def notify(self, resource: str, state: object, *, force: bool = False) -> None:
        version = digest(state)
        with self._db() as db:
            prior = db.execute(
                "SELECT digest FROM changes WHERE resource=? ORDER BY seq DESC LIMIT 1",
                (resource,),
            ).fetchone()
            if force or prior is None or version != prior[0]:
                db.execute("INSERT INTO changes VALUES(NULL,?,?)", (resource, version))

    def changes(self, cursor: int) -> list[dict]:
        with self._db() as db:
            return [
                dict(row)
                for row in db.execute(
                    "SELECT seq,resource FROM changes WHERE seq>? ORDER BY seq LIMIT 100",
                    (cursor,),
                )
            ]
