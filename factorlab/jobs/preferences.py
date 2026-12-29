"""Project-scoped Studio preference history, legacy upgrade and validation."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import sqlite3
import stat
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from .team_roles import default_roles, normalize_roles

SCHEMA_VERSION = "1"
STORE_DIR_PARTS = ("artifacts", "preferences")
STORE_FILE = "studio.sqlite"
MARKER_FILE = "project-preferences.json"
LAYERS = ("L1", "L2", "L3", "L4", "L5")
ITEM_KINDS = ("profiles", "teams", "templates")
LEGACY_RESOURCES = ("agents", "profiles", "teams", "templates")
_DEFAULT_ROLES = default_roles()
_DEFAULT_AGENTS = {"default": {}, "disabled": [], "models": {}}
_PROVIDER_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,31}")
_MODE_RE = re.compile(r"[a-z][a-z0-9_-]{0,31}")
_MODEL_RE = re.compile(r"[A-Za-z0-9@][A-Za-z0-9._:@+-]{0,127}")
_EFFORT_RE = re.compile(r"[A-Za-z0-9_-]{1,32}")
_REVISION_RE = re.compile(r"[A-Za-z0-9._:-]{1,128}")
_SHA_RE = re.compile(r"[0-9a-f]{64}")
_ID_RE = re.compile(r"[a-f0-9]{32}")
_SAFE_IDENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
_TABLES = {"meta", "singletons", "history", "items", "commands", "migrations"}

_SCHEMA = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE singletons(kind TEXT NOT NULL, key TEXT NOT NULL DEFAULT '',
  version_id TEXT NOT NULL, value TEXT NOT NULL, updated_at TEXT NOT NULL,
  command_id TEXT, actor TEXT, PRIMARY KEY(kind, key));
CREATE TABLE history(kind TEXT NOT NULL, key TEXT NOT NULL DEFAULT '',
  version_id TEXT NOT NULL, value TEXT NOT NULL, created_at TEXT NOT NULL,
  action TEXT NOT NULL, command_id TEXT, actor TEXT, prev_id TEXT,
  PRIMARY KEY(kind, key, version_id));
CREATE TABLE items(kind TEXT NOT NULL, id TEXT NOT NULL, value TEXT NOT NULL,
  created_at TEXT NOT NULL, command_id TEXT, actor TEXT,
  origin TEXT NOT NULL DEFAULT 'local', PRIMARY KEY(kind, id));
CREATE TABLE commands(resource TEXT NOT NULL, command_id TEXT NOT NULL,
  request_sha TEXT NOT NULL, response TEXT NOT NULL, at TEXT NOT NULL,
  PRIMARY KEY(resource, command_id));
CREATE TABLE migrations(name TEXT PRIMARY KEY, detail TEXT NOT NULL, at TEXT NOT NULL);
"""


def digest(obj: object) -> str:
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    ).hexdigest()


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _fail(code: str) -> ValueError:
    return ValueError(code)


def map_sqlite_error(exc: BaseException) -> str:
    text = str(exc).lower()
    if any(token in text for token in (
        "not a database", "malformed", "corrupt", "encrypted", "bad parameter",
    )):
        return "PREFERENCE_CORRUPT"
    return "PREFERENCE_UNAVAILABLE"


def default_agents_value() -> dict:
    return {"default": {}, "disabled": [], "models": {}}


def agent_version(value: dict) -> str:
    return digest(["agents", value])


def roles_version(value: dict) -> str:
    return digest(["roles", value])


def chat_version(layer: str, selection: dict) -> str:
    return digest(["chat", layer, selection])


# ---------------------------------------------------------------------------
# Pure validation


def validate_selection(raw: object, *, error: str = "PREFERENCE_INVALID") -> dict:
    if not isinstance(raw, dict) or set(raw) != {
        "mode", "provider", "model", "effort", "revision", "local",
    }:
        raise _fail(error)
    if type(raw["local"]) is not bool:
        raise _fail(error)
    for key in ("mode", "provider", "model", "effort", "revision"):
        if not isinstance(raw[key], str):
            raise _fail(error)
    mode, provider, model = raw["mode"], raw["provider"], raw["model"]
    effort, revision, local = raw["effort"], raw["revision"], raw["local"]
    if (_MODE_RE.fullmatch(mode) is None
            or _PROVIDER_RE.fullmatch(provider) is None
            or _MODEL_RE.fullmatch(model) is None or ".." in model
            or (effort != "" and _EFFORT_RE.fullmatch(effort) is None)
            or _REVISION_RE.fullmatch(revision) is None
            or local != (mode == "local")):
        raise _fail(error)
    return {
        "mode": mode,
        "provider": provider,
        "model": model,
        "effort": effort,
        "revision": revision,
        "local": local,
    }


def validate_agents_value(raw: object, *, error: str = "PREFERENCE_CORRUPT") -> dict:
    if not isinstance(raw, dict) or set(raw) != {"default", "disabled", "models"}:
        raise _fail(error)
    default = raw["default"]
    if not isinstance(default, dict):
        raise _fail(error)
    if default:
        if (set(default) != {"provider", "revision"}
                or not isinstance(default["provider"], str)
                or not isinstance(default["revision"], str)
                or _PROVIDER_RE.fullmatch(default["provider"]) is None
                or _REVISION_RE.fullmatch(default["revision"]) is None):
            raise _fail(error)
    disabled = raw["disabled"]
    if (not isinstance(disabled, list)
            or any(not isinstance(item, str) or not item or len(item) > 64 for item in disabled)):
        raise _fail(error)
    models = raw["models"]
    if not isinstance(models, dict):
        raise _fail(error)
    for provider, choice in models.items():
        if (not isinstance(provider, str) or _PROVIDER_RE.fullmatch(provider) is None
                or not isinstance(choice, dict)
                or set(choice) != {"model", "effort", "revision"}
                or not isinstance(choice["model"], str)
                or not isinstance(choice["effort"], str)
                or not isinstance(choice["revision"], str)
                or _MODEL_RE.fullmatch(choice["model"]) is None or ".." in choice["model"]
                or (choice["effort"] != "" and _EFFORT_RE.fullmatch(choice["effort"]) is None)
                or _REVISION_RE.fullmatch(choice["revision"]) is None):
            raise _fail(error)
    return {
        "default": dict(default),
        "disabled": sorted(set(disabled)),
        "models": {
            provider: dict(choice) for provider, choice in sorted(models.items())
        },
    }


def validate_roles_value(raw: object, *, error: str = "PREFERENCE_CORRUPT") -> dict:
    try:
        return normalize_roles(raw)
    except ValueError:
        raise _fail(error) from None


def _validate_item_value(kind: str, raw: object, *, error: str = "PREFERENCE_CORRUPT") -> dict:
    if not isinstance(raw, dict):
        raise _fail(error)
    if kind == "profiles":
        if not isinstance(raw.get("name"), str) or not isinstance(raw.get("mode"), str):
            raise _fail(error)
    elif kind == "teams":
        if not isinstance(raw.get("name"), str) or not isinstance(raw.get("roles"), dict):
            raise _fail(error)
    elif kind == "templates":
        if not isinstance(raw.get("name"), str) or not isinstance(raw.get("config"), dict):
            raise _fail(error)
    return copy.deepcopy(raw)


# ---------------------------------------------------------------------------
# Filesystem and store lifecycle


def _check_dir(path: Path, *, create: bool) -> None:
    try:
        if path.is_symlink():
            raise _fail("PREFERENCE_CONFLICT")
        if path.exists():
            if not path.is_dir():
                raise _fail("PREFERENCE_CONFLICT")
            return
        if create:
            path.mkdir(parents=True, exist_ok=True)
            if path.is_symlink() or not path.is_dir():
                raise _fail("PREFERENCE_CONFLICT")
    except OSError:
        raise _fail("PREFERENCE_UNAVAILABLE") from None


def resolve_project_paths(
    project_root: Path, project_id: str, *, create: bool = True
) -> tuple[Path, Path, Path]:
    if not isinstance(project_id, str) or _ID_RE.fullmatch(project_id) is None:
        raise _fail("PREFERENCE_CONFLICT")
    try:
        root = Path(project_root)
    except TypeError:
        raise _fail("PREFERENCE_CONFLICT") from None
    try:
        if root.is_symlink() or not root.is_dir():
            raise _fail("PREFERENCE_CONFLICT")
        root = root.resolve()
    except OSError:
        raise _fail("PREFERENCE_CONFLICT") from None
    try:
        from factorlab.project import identity

        config = identity(root)
    except Exception:
        raise _fail("PREFERENCE_CONFLICT") from None
    if config.get("project_id") != project_id:
        raise _fail("PREFERENCE_CONFLICT")
    artifacts = root / "artifacts"
    _check_dir(artifacts, create=create)
    prefs_dir = artifacts / "preferences"
    _check_dir(prefs_dir, create=create)
    store = prefs_dir / STORE_FILE
    try:
        if store.is_symlink() or (store.exists() and not store.is_file()):
            raise _fail("PREFERENCE_CONFLICT")
    except OSError:
        raise _fail("PREFERENCE_UNAVAILABLE") from None
    return root, prefs_dir, store


def check_database_path(path: Path) -> None:
    """Recheck the resolved project path and SQLite sidecars at each open, including ATTACH."""
    try:
        if path.parent.resolve(strict=True) != path.parent:
            raise _fail("PREFERENCE_CONFLICT")
        for suffix in ("", "-journal", "-wal", "-shm"):
            try:
                info = path.with_name(path.name + suffix).lstat()
            except FileNotFoundError:
                if not suffix:
                    raise _fail("PREFERENCE_CORRUPT") from None
                continue
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise _fail("PREFERENCE_CONFLICT")
    except FileNotFoundError:
        raise _fail("PREFERENCE_CORRUPT") from None
    except (OSError, RuntimeError):
        raise _fail("PREFERENCE_UNAVAILABLE") from None


def _connect(path: Path, *, readonly: bool = False) -> sqlite3.Connection:
    check_database_path(path)
    if readonly:
        conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=10)
    else:
        conn = sqlite3.connect(str(path), timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def validate_meta(conn: sqlite3.Connection, prefix: str, store_path: Path,
                  expected_pid: str) -> None:
    try:
        if store_path.is_symlink() or not store_path.is_file():
            raise _fail("PREFERENCE_CONFLICT")
        if store_path.stat().st_size == 0:
            raise _fail("PREFERENCE_CORRUPT")
    except OSError:
        raise _fail("PREFERENCE_UNAVAILABLE") from None
    rows = {row[0]: row[1] for row in conn.execute(f"SELECT key, value FROM {prefix}meta")}
    if rows.get("schema") is None or rows.get("project_id") is None:
        raise _fail("PREFERENCE_CORRUPT")
    if rows["schema"] != SCHEMA_VERSION:
        raise _fail("PREFERENCE_CONFLICT")
    if rows["project_id"] != expected_pid:
        raise _fail("PREFERENCE_CONFLICT")
    tables = {
        row[0]
        for row in conn.execute(
            f"SELECT name FROM {prefix}sqlite_master WHERE type='table'"
        )
    }
    if not _TABLES <= tables:
        raise _fail("PREFERENCE_CORRUPT")


def _validate_existing_store(store: Path, project_id: str) -> None:
    if store.is_symlink() or not store.is_file():
        raise _fail("PREFERENCE_CONFLICT")
    try:
        if store.stat().st_size == 0:
            raise _fail("PREFERENCE_CORRUPT")
    except OSError:
        raise _fail("PREFERENCE_UNAVAILABLE") from None
    try:
        with _close_conn(_connect(store, readonly=True)) as conn:
            validate_meta(conn, "", store, project_id)
    except ValueError:
        raise
    except sqlite3.Error as exc:
        raise _fail(map_sqlite_error(exc)) from None


@contextmanager
def _close_conn(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    try:
        yield conn
    finally:
        conn.close()


def init_store(store_path: Path, project_id: str) -> None:
    if store_path.exists() or store_path.is_symlink():
        _validate_existing_store(store_path, project_id)
        return
    prefs_dir = store_path.parent
    tmp = prefs_dir / f".studio.{uuid.uuid4().hex}.tmp"
    try:
        conn = sqlite3.connect(str(tmp), timeout=10)
        try:
            conn.executescript(_SCHEMA)
            conn.execute("INSERT INTO meta VALUES('schema', ?)", (SCHEMA_VERSION,))
            conn.execute("INSERT INTO meta VALUES('project_id', ?)", (project_id,))
            conn.commit()
        finally:
            conn.close()
        with open(tmp, "rb") as handle:
            os.fsync(handle.fileno())
        try:
            os.link(tmp, store_path)
            tmp.unlink()
        except FileExistsError:
            pass
        try:
            dir_fd = os.open(prefs_dir, os.O_RDONLY)
        except OSError:
            dir_fd = None
        if dir_fd is not None:
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
    except ValueError:
        raise
    except sqlite3.Error as exc:
        raise _fail(map_sqlite_error(exc)) from None
    except OSError:
        raise _fail("PREFERENCE_UNAVAILABLE") from None
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
    _validate_existing_store(store_path, project_id)


def open_project(project_root: Path, project_id: str) -> tuple[Path, Path]:
    root, _prefs_dir, store = resolve_project_paths(project_root, project_id, create=True)
    init_store(store, project_id)
    return root, store


def _compute_run_key(state: Path, root: Path) -> str:
    resolved_state = state.resolve()
    standard = (root / "artifacts" / "state").resolve()
    if resolved_state.parent == standard and _SAFE_IDENT.fullmatch(resolved_state.name):
        return "run:" + resolved_state.name
    return "state:" + digest(str(resolved_state))


def ensure_binding(state: Path, root: Path, project_id: str) -> None:
    marker = state / MARKER_FILE
    rel = os.path.relpath(root, state)
    payload = {"version": 1, "project_id": project_id, "root": rel}
    try:
        if marker.is_symlink() or (marker.exists() and not marker.is_file()):
            raise _fail("PREFERENCE_CONFLICT")
        if marker.exists():
            try:
                raw = json.loads(marker.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise _fail("PREFERENCE_CONFLICT") from None
            if (not isinstance(raw, dict)
                    or set(raw) != {"version", "project_id", "root"}
                    or raw["version"] != 1
                    or raw["project_id"] != project_id
                    or not isinstance(raw["root"], str)
                    or not raw["root"]
                    or Path(raw["root"]).is_absolute()
                    or "\x00" in raw["root"]):
                raise _fail("PREFERENCE_CONFLICT")
            try:
                resolved = (state.resolve() / raw["root"]).resolve()
            except OSError:
                raise _fail("PREFERENCE_CONFLICT") from None
            if resolved != root:
                raise _fail("PREFERENCE_CONFLICT")
            return
        encoded = json.dumps(payload, sort_keys=True, allow_nan=False)
        temp = state / f".{MARKER_FILE}.{uuid.uuid4().hex}.tmp"
        try:
            with open(temp, "w", encoding="utf-8") as handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, marker)
        finally:
            temp.unlink(missing_ok=True)
    except ValueError:
        raise
    except OSError:
        raise _fail("PREFERENCE_UNAVAILABLE") from None


@contextmanager
def bound_store(state: Path) -> Iterator["Store | None"]:
    """Yield a read-only project store for a bound state, or None for legacy states."""
    state = Path(state)
    marker = state / MARKER_FILE
    if not marker.exists() and not marker.is_symlink():
        yield None
        return
    if state.is_symlink() or marker.is_symlink() or not marker.is_file():
        raise _fail("PREFERENCE_CONFLICT")
    try:
        raw = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise _fail("PREFERENCE_CONFLICT") from None
    if (not isinstance(raw, dict)
            or set(raw) != {"version", "project_id", "root"}
            or raw["version"] != 1
            or not isinstance(raw["project_id"], str)
            or _ID_RE.fullmatch(raw["project_id"]) is None
            or not isinstance(raw["root"], str)
            or not raw["root"] or "\x00" in raw["root"]
            or Path(raw["root"]).is_absolute()):
        raise _fail("PREFERENCE_CONFLICT")
    try:
        derived = (state.resolve() / raw["root"]).resolve()
    except OSError:
        raise _fail("PREFERENCE_CONFLICT") from None
    if derived.is_symlink() or not derived.is_dir():
        raise _fail("PREFERENCE_CONFLICT")
    try:
        root, _prefs_dir, store_path = resolve_project_paths(
            derived, raw["project_id"], create=False
        )
    except ValueError as exc:
        if str(exc) == "PREFERENCE_CONFLICT":
            raise
        raise
    if root != derived:
        raise _fail("PREFERENCE_CONFLICT")
    if not store_path.exists():
        raise _fail("PREFERENCE_CORRUPT")
    try:
        conn = _connect(store_path, readonly=True)
    except sqlite3.Error as exc:
        raise _fail(map_sqlite_error(exc)) from None
    try:
        validate_meta(conn, "", store_path, raw["project_id"])
    except ValueError:
        conn.close()
        raise
    except sqlite3.Error as exc:
        conn.close()
        raise _fail(map_sqlite_error(exc)) from None
    try:
        yield Store(conn, "", store_path, raw["project_id"])
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Store read/write helpers


class Store:
    """Thin SQLite facade; callers own transactions for attached writes."""

    def __init__(self, conn: sqlite3.Connection, prefix: str,
                 store_path: Path, project_id: str):
        self.conn = conn
        self.prefix = prefix
        self.path = store_path
        self.project_id = project_id

    def _t(self, name: str) -> str:
        return f"{self.prefix}{name}"

    def assert_identity(self) -> None:
        validate_meta(self.conn, self.prefix, self.path, self.project_id)

    # -- reads

    def singleton(self, kind: str, key: str = "") -> dict | None:
        row = self.conn.execute(
            f"SELECT * FROM {self._t('singletons')} WHERE kind=? AND key=?", (kind, key)
        ).fetchone()
        if not row:
            return None
        try:
            value = json.loads(row["value"])
        except ValueError:
            raise _fail("PREFERENCE_CORRUPT") from None
        if kind == "agents":
            value = validate_agents_value(value)
            expected = agent_version(value)
        elif kind == "roles":
            value = validate_roles_value(value)
            expected = roles_version(value)
        elif kind == "chat":
            if key not in LAYERS:
                raise _fail("PREFERENCE_CORRUPT")
            value = validate_selection(value, error="PREFERENCE_CORRUPT")
            expected = chat_version(key, value)
        else:
            raise _fail("PREFERENCE_CORRUPT")
        if expected != row["version_id"]:
            raise _fail("PREFERENCE_CORRUPT")
        return {
            "id": row["version_id"],
            "value": value,
            "updated_at": row["updated_at"],
        }

    def current_agents(self) -> dict:
        entry = self.singleton("agents")
        if entry is None:
            return default_agents_value()
        return entry["value"]

    def current_agents_entry(self) -> dict | None:
        return self.singleton("agents")

    def current_roles(self) -> dict:
        entry = self.singleton("roles")
        if entry is None:
            return dict(_DEFAULT_ROLES)
        return entry["value"]

    def current_roles_entry(self) -> dict | None:
        return self.singleton("roles")

    def current_chat(self, layer: str) -> dict | None:
        if layer not in LAYERS:
            raise _fail("PREFERENCE_INVALID")
        return self.singleton("chat", layer)

    def history(self, kind: str, key: str = "") -> list[dict]:
        rows = self.conn.execute(
            f"SELECT rowid, * FROM {self._t('history')} WHERE kind=? AND key=? ORDER BY rowid DESC",
            (kind, key),
        ).fetchall()
        entries = [self._history_entry(row) for row in rows]
        entries.sort(key=lambda entry: entry["order"], reverse=True)
        return [{k: v for k, v in entry.items() if k != "order"} for entry in entries]

    def _history_entry(self, row: sqlite3.Row) -> dict:
        kind, key = row["kind"], row["key"]
        try:
            value = json.loads(row["value"])
        except ValueError:
            raise _fail("PREFERENCE_CORRUPT") from None
        if kind == "agents":
            value = validate_agents_value(value)
            expected = agent_version(value)
        elif kind == "roles":
            value = validate_roles_value(value)
            expected = roles_version(value)
        elif kind == "chat":
            value = validate_selection(value, error="PREFERENCE_CORRUPT")
            expected = chat_version(key, value)
        else:
            raise _fail("PREFERENCE_CORRUPT")
        if expected != row["version_id"]:
            raise _fail("PREFERENCE_CORRUPT")
        return {
            "id": row["version_id"],
            "at": row["created_at"],
            "action": row["action"],
            "actor": row["actor"] or "",
            "value": value,
            "order": row["rowid"],
        }

    def history_entry(self, kind: str, key: str, version_id: str) -> dict | None:
        row = self.conn.execute(
            f"SELECT rowid, * FROM {self._t('history')} WHERE kind=? AND key=? AND version_id=?",
            (kind, key, version_id),
        ).fetchone()
        if not row:
            return None
        entry = self._history_entry(row)
        return {k: v for k, v in entry.items() if k != "order"}

    def items(self, kind: str) -> list[dict]:
        rows = self.conn.execute(
            f"SELECT * FROM {self._t('items')} WHERE kind=? ORDER BY rowid DESC", (kind,)
        ).fetchall()
        result = []
        for row in rows:
            try:
                value = json.loads(row["value"])
            except ValueError:
                raise _fail("PREFERENCE_CORRUPT") from None
            value = _validate_item_value(kind, value)
            if digest([kind, value]) != row["id"]:
                raise _fail("PREFERENCE_CORRUPT")
            result.append({**value, "id": row["id"]})
        return result

    def item(self, kind: str, item_id: str) -> dict | None:
        row = self.conn.execute(
            f"SELECT * FROM {self._t('items')} WHERE kind=? AND id=?", (kind, item_id)
        ).fetchone()
        if not row:
            return None
        try:
            value = json.loads(row["value"])
        except ValueError:
            raise _fail("PREFERENCE_CORRUPT") from None
        value = _validate_item_value(kind, value)
        if digest([kind, value]) != row["id"]:
            raise _fail("PREFERENCE_CORRUPT")
        return {**value, "id": row["id"]}

    def command(self, resource: str, command_id: str) -> dict | None:
        row = self.conn.execute(
            f"SELECT * FROM {self._t('commands')} WHERE resource=? AND command_id=?",
            (resource, command_id),
        ).fetchone()
        if not row:
            return None
        try:
            response = json.loads(row["response"])
        except ValueError:
            raise _fail("PREFERENCE_CORRUPT") from None
        return {"request_sha": row["request_sha"], "response": response}

    def migrations(self) -> list[dict]:
        rows = self.conn.execute(
            f"SELECT rowid, * FROM {self._t('migrations')} ORDER BY rowid"
        ).fetchall()
        result = []
        for row in rows:
            try:
                detail = json.loads(row["detail"])
            except ValueError:
                raise _fail("PREFERENCE_CORRUPT") from None
            result.append({"name": row["name"], "at": row["at"], "detail": detail})
        return result

    def has_migration(self, name: str) -> bool:
        return self.conn.execute(
            f"SELECT 1 FROM {self._t('migrations')} WHERE name=?", (name,)
        ).fetchone() is not None

    def revision(self) -> str:
        layers = {layer: None for layer in LAYERS}
        for layer in LAYERS:
            entry = self.singleton("chat", layer)
            layers[layer] = entry["id"] if entry else None
        item_ids = {
            kind: sorted(item["id"] for item in self.items(kind)) for kind in ITEM_KINDS
        }
        agents = self.singleton("agents")
        roles = self.singleton("roles")
        agents_id = agents["id"] if agents else agent_version(default_agents_value())
        roles_id = roles["id"] if roles else roles_version(dict(_DEFAULT_ROLES))
        return digest(["preferences", agents_id, roles_id, item_ids, layers])

    def snapshot(self) -> dict:
        agents_entry = self.singleton("agents")
        if agents_entry is None:
            agents_value = default_agents_value()
            agents_id = agent_version(agents_value)
        else:
            agents_value, agents_id = agents_entry["value"], agents_entry["id"]
        roles_entry = self.singleton("roles")
        if roles_entry is None:
            roles_value = dict(_DEFAULT_ROLES)
            roles_id = roles_version(roles_value)
        else:
            roles_value, roles_id = roles_entry["value"], roles_entry["id"]
        chat = {}
        for layer in LAYERS:
            entry = self.singleton("chat", layer)
            chat[layer] = (
                None if entry is None
                else {"id": entry["id"], "value": entry["value"], "updated_at": entry["updated_at"]}
            )
        history = {
            "agents": self.history("agents"),
            "roles": self.history("roles"),
            "chat": {layer: self.history("chat", layer) for layer in LAYERS},
        }
        return {
            "schema": 1,
            "project_id": self.project_id,
            "revision": self.revision(),
            "agents": {"id": agents_id, "value": agents_value},
            "roles": {"id": roles_id, "value": roles_value},
            "profiles": self.items("profiles"),
            "teams": self.items("teams"),
            "templates": self.items("templates"),
            "chat": chat,
            "history": history,
            "migrations": self.migrations(),
        }

    # -- writes (caller owns transaction)

    def insert_history(self, kind: str, key: str, version_id: str, value: dict,
                       action: str, command_id: str | None, actor: str | None,
                       at: str, prev_id: str | None) -> None:
        self.conn.execute(
            f"INSERT OR IGNORE INTO {self._t('history')}"
            "(kind,key,version_id,value,created_at,action,command_id,actor,prev_id)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (kind, key, version_id, json.dumps(value, sort_keys=True), at, action,
             command_id, actor, prev_id),
        )

    def set_singleton(self, kind: str, key: str, version_id: str, value: dict,
                      at: str, command_id: str | None, actor: str | None,
                      action: str, prev_id: str | None) -> None:
        self.conn.execute(
            f"INSERT INTO {self._t('singletons')}"
            "(kind,key,version_id,value,updated_at,command_id,actor) VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT(kind,key) DO UPDATE SET version_id=excluded.version_id,"
            "value=excluded.value,updated_at=excluded.updated_at,"
            "command_id=excluded.command_id,actor=excluded.actor",
            (kind, key, version_id, json.dumps(value, sort_keys=True), at, command_id, actor),
        )
        if kind in ("agents", "roles", "chat"):
            self.insert_history(kind, key, version_id, value, action, command_id, actor,
                                at, prev_id)

    def insert_item(self, kind: str, item_id: str, value: dict, at: str,
                    command_id: str | None, actor: str | None, origin: str) -> bool:
        cursor = self.conn.execute(
            f"INSERT OR IGNORE INTO {self._t('items')}"
            "(kind,id,value,created_at,command_id,actor,origin) VALUES(?,?,?,?,?,?,?)",
            (kind, item_id, json.dumps(value, sort_keys=True), at, command_id, actor, origin),
        )
        return cursor.rowcount == 1

    def save_command(self, resource: str, command_id: str, request_sha: str,
                     response: dict, at: str) -> None:
        self.conn.execute(
            f"INSERT INTO {self._t('commands')}(resource,command_id,request_sha,response,at)"
            " VALUES(?,?,?,?,?)",
            (resource, command_id, request_sha,
             json.dumps(response, sort_keys=True), at),
        )

    def record_migration(self, name: str, detail: dict, at: str) -> None:
        self.conn.execute(
            f"INSERT INTO {self._t('migrations')}(name,detail,at) VALUES(?,?,?)",
            (name, json.dumps(detail, sort_keys=True), at),
        )


@contextmanager
def read_store(store_path: Path, project_id: str) -> Iterator[Store]:
    try:
        conn = _connect(store_path, readonly=True)
    except sqlite3.Error as exc:
        raise _fail(map_sqlite_error(exc)) from None
    try:
        validate_meta(conn, "", store_path, project_id)
        yield Store(conn, "", store_path, project_id)
    except ValueError:
        raise
    except sqlite3.Error as exc:
        raise _fail(map_sqlite_error(exc)) from None
    finally:
        conn.close()


@contextmanager
def write_store(store_path: Path, project_id: str) -> Iterator[Store]:
    if store_path.is_symlink() or not store_path.is_file():
        raise _fail("PREFERENCE_CONFLICT")
    try:
        conn = _connect(store_path, readonly=False)
        conn.isolation_level = None
    except sqlite3.Error as exc:
        raise _fail(map_sqlite_error(exc)) from None
    store = Store(conn, "", store_path, project_id)
    try:
        conn.execute("BEGIN IMMEDIATE")
        validate_meta(conn, "", store_path, project_id)
        yield store
        conn.execute("COMMIT")
    except ValueError:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    except sqlite3.Error as exc:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise _fail(map_sqlite_error(exc)) from None
    except BaseException:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Legacy upgrade


class _LegacyReject(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _legacy_from_state(state: Path, *, strict: bool) -> dict | None:
    """Read only settings/current roles from a legacy run state directory."""
    state = Path(state)
    if state.is_symlink() or not state.is_dir():
        raise _LegacyReject("symlink")
    found = False
    agents_value = None
    items: dict[str, list[tuple[str, dict]]] = {kind: [] for kind in ITEM_KINDS}
    roles_value = None
    db_path = state / "studio.sqlite"
    if db_path.exists() or db_path.is_symlink():
        if db_path.is_symlink() or not db_path.is_file():
            raise _LegacyReject("symlink")
        try:
            conn = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=10)
            conn.row_factory = sqlite3.Row
            try:
                table = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='settings'"
                ).fetchone()
                rows = (
                    conn.execute(
                        "SELECT id, resource, value FROM settings WHERE resource IN "
                        "('agents','profiles','teams','templates') ORDER BY rowid"
                    ).fetchall()
                    if table else []
                )
            finally:
                conn.close()
        except sqlite3.Error as exc:
            raise _LegacyReject("corrupt:" + map_sqlite_error(exc))
        for row in rows:
            resource = row["resource"]
            try:
                raw = json.loads(row["value"])
            except ValueError:
                raise _LegacyReject("corrupt")
            if not isinstance(raw, dict):
                raise _LegacyReject("corrupt")
            if digest([resource, raw]) != row["id"]:
                raise _LegacyReject("corrupt")
            found = True
            if resource == "agents":
                try:
                    value = validate_agents_value(raw)
                except ValueError:
                    raise _LegacyReject("corrupt") from None
                if agents_value is not None and agents_value != value:
                    raise _LegacyReject("corrupt")
                agents_value = value
            else:
                try:
                    value = _validate_item_value(resource, raw)
                except ValueError:
                    raise _LegacyReject("corrupt") from None
                items[resource].append((row["id"], value))
    team_path = state / "team.json"
    if team_path.exists() or team_path.is_symlink():
        if team_path.is_symlink() or not team_path.is_file():
            raise _LegacyReject("symlink")
        try:
            from . import team as team_module

            raw = json.loads(team_path.read_text(encoding="utf-8"))
            state_data = team_module._validate_state(raw)
        except (OSError, ValueError):
            raise _LegacyReject("corrupt") from None
        roles_value = state_data["roles"]
        found = True
    if not found:
        if strict and (state.is_symlink() or not state.is_dir()):
            raise _fail("PREFERENCE_CORRUPT")
        return None
    return {
        "agents": agents_value,
        "roles": roles_value,
        "profiles": items["profiles"],
        "teams": items["teams"],
        "templates": items["templates"],
    }


def _registered_legacy_sources(root: Path, project_id: str) -> tuple[list[dict], list[dict], list[str]]:
    """Verify and read registered runs from current.json without activating them."""
    index_path = root / "artifacts" / "current.json"
    if not index_path.exists() and not index_path.is_symlink():
        return [], [], []
    if index_path.is_symlink() or not index_path.is_file():
        raise _fail("PREFERENCE_CONFLICT")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise _fail("PREFERENCE_CONFLICT") from None
    if (not isinstance(index, dict) or index.get("project_id") != project_id
            or not isinstance(index.get("runs"), dict)):
        raise _fail("PREFERENCE_CONFLICT")
    sources: list[dict] = []
    rejected: list[dict] = []
    enumerated: list[str] = []
    artifacts = root / "artifacts"
    runs_path = artifacts / "runs"
    state_path = artifacts / "state"
    if runs_path.is_symlink() or state_path.is_symlink():
        raise _fail("PREFERENCE_CONFLICT")
    runs_dir = runs_path if runs_path.is_dir() else None
    state_root = state_path if state_path.is_dir() else None
    for run_id in sorted(index["runs"]):
        pin = index["runs"][run_id]
        if (not isinstance(run_id, str) or _SHA_RE.fullmatch(run_id) is None
                or not isinstance(pin, str) or _SHA_RE.fullmatch(pin) is None):
            rejected.append({"run_id": str(run_id)[:64], "reason": "index_entry"})
            continue
        enumerated.append(run_id)
        if runs_dir is None:
            continue
        base = runs_dir / run_id
        if base.is_symlink():
            rejected.append({"run_id": run_id, "reason": "symlink"})
            continue
        if not base.exists():
            continue
        if not base.is_dir():
            rejected.append({"run_id": run_id, "reason": "symlink"})
            continue
        receipt_path = base / "receipt.json"
        if receipt_path.is_symlink() or not receipt_path.is_file():
            rejected.append({"run_id": run_id, "reason": "receipt_symlink" if receipt_path.is_symlink() else "receipt_missing"})
            continue
        try:
            raw = receipt_path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != pin:
                rejected.append({"run_id": run_id, "reason": "receipt_hash"})
                continue
            if len(raw) > 16 * 1024 * 1024:
                rejected.append({"run_id": run_id, "reason": "receipt_too_large"})
                continue
            receipt = json.loads(raw.decode("utf-8"))
        except (OSError, ValueError):
            rejected.append({"run_id": run_id, "reason": "receipt_corrupt"})
            continue
        summary = receipt.get("summary") if isinstance(receipt, dict) else None
        if (not isinstance(summary, dict)
                or summary.get("project_id") != project_id
                or summary.get("run_id") != run_id
                or not isinstance(summary.get("releases"), dict)):
            rejected.append({"run_id": run_id, "reason": "receipt_scope"})
            continue
        if state_root is None:
            continue
        state_dir = state_root / run_id
        if state_dir.is_symlink():
            rejected.append({"run_id": run_id, "reason": "symlink"})
            continue
        if not state_dir.exists():
            continue
        if not state_dir.is_dir():
            rejected.append({"run_id": run_id, "reason": "symlink"})
            continue
        binding_path = state_dir / "binding.json"
        if binding_path.is_symlink() or not binding_path.is_file():
            rejected.append({"run_id": run_id, "reason": "binding_symlink" if binding_path.is_symlink() else "binding_missing"})
            continue
        try:
            binding = json.loads(binding_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            rejected.append({"run_id": run_id, "reason": "binding"})
            continue
        expected = {key: summary[key] for key in ("project_id", "run_id", "releases")}
        if binding != expected:
            rejected.append({"run_id": run_id, "reason": "binding"})
            continue
        try:
            legacy = _legacy_from_state(state_dir, strict=False)
        except _LegacyReject as exc:
            rejected.append({"run_id": run_id, "reason": exc.reason})
            continue
        if legacy is None:
            continue
        sources.append({
            "source": "registered",
            "run_id": run_id,
            "state": state_dir,
            "run_key": "run:" + run_id,
            "data": legacy,
        })
    return sources, rejected, enumerated


def _merge_legacy(store: Store, sources: list[dict], *, at: str,
                  rejected: list[dict], mode: str) -> tuple[dict, list[dict]]:
    conflicts: list[dict] = []
    imported = {"agents": False, "roles": False, "profiles": 0, "teams": 0, "templates": 0,
                "source_runs": []}

    # Immutable items: preserve every version from every verified source.
    for source in sources:
        data = source["data"]
        imported["source_runs"].append(source.get("run_id"))
        for kind in ITEM_KINDS:
            for item_id, value in data[kind]:
                if store.insert_item(kind, item_id, value, at, None, "legacy", "legacy"):
                    imported[kind] += 1

    agent_sources = [(s, s["data"]["agents"]) for s in sources if s["data"]["agents"] is not None]
    if agent_sources:
        imported["agents"] = True
        union_disabled = sorted({
            provider for _, state in agent_sources for provider in state["disabled"]
        })
        source_ids = [s.get("run_id") for s, _ in agent_sources]
        existing = store.current_agents_entry()
        if existing is not None:
            current = copy.deepcopy(existing["value"])
            merged = {
                "default": dict(current["default"]),
                "disabled": union_disabled,
                "models": copy.deepcopy(current["models"]),
            }
            if merged["default"] and merged["default"]["provider"] in union_disabled:
                merged["default"] = {}
            merged_id = agent_version(merged)
            for source, state in agent_sources:
                version_id = agent_version(state)
                store.insert_history("agents", "", version_id, state, "legacy",
                                     None, "legacy", at, None)
                if state != merged:
                    conflicts.append({
                        "kind": "agents",
                        "sources": [source.get("run_id")],
                        "detail": "legacy differs from current preferences",
                    })
            if merged_id != existing["id"]:
                store.set_singleton("agents", "", merged_id, merged, at, None, "legacy",
                                    "legacy", existing["id"])
        else:
            authoritative = next(
                (state for source, state in agent_sources if source["source"] == "current"),
                None,
            )
            default_conflict = False
            model_conflicts: set[str] = set()
            if authoritative is not None:
                default = dict(authoritative["default"])
                models = copy.deepcopy(authoritative["models"])
            else:
                distinct_defaults = []
                for _, state in agent_sources:
                    if state["default"] and state["default"] not in distinct_defaults:
                        distinct_defaults.append(state["default"])
                if len(distinct_defaults) == 1:
                    default = dict(distinct_defaults[0])
                else:
                    default = {}
                    default_conflict = len(distinct_defaults) > 1
                providers = sorted({p for _, state in agent_sources for p in state["models"]})
                models = {}
                for provider in providers:
                    entries = []
                    for _, state in agent_sources:
                        if provider in state["models"] and state["models"][provider] not in entries:
                            entries.append(state["models"][provider])
                    if len(entries) == 1:
                        models[provider] = dict(entries[0])
                    else:
                        model_conflicts.add(provider)
            if default and default["provider"] in union_disabled:
                default = {}
            result = {"default": default, "disabled": union_disabled, "models": models}
            result_id = agent_version(result)
            for source, state in agent_sources:
                version_id = agent_version(state)
                store.insert_history("agents", "", version_id, state, "legacy",
                                     None, "legacy", at, None)
                if authoritative is not None and source["source"] != "current":
                    if (state["default"] != result["default"]
                            or state["models"] != result["models"]):
                        conflicts.append({
                            "kind": "agents",
                            "sources": [source.get("run_id")],
                            "detail": "legacy differs from current run",
                        })
            if default_conflict:
                conflicts.append({"kind": "agents", "field": "default", "sources": source_ids})
            for provider in sorted(model_conflicts):
                conflicts.append({
                    "kind": "agents", "field": "models." + provider, "sources": source_ids,
                })
            store.set_singleton("agents", "", result_id, result, at, None, "legacy",
                                "legacy", None)

    role_sources = [(s, s["data"]["roles"]) for s in sources if s["data"]["roles"] is not None]
    if role_sources:
        imported["roles"] = True
        existing_roles = store.current_roles_entry()
        if existing_roles is not None:
            current_id = existing_roles["id"]
            for source, roles in role_sources:
                version_id = roles_version(roles)
                store.insert_history("roles", "", version_id, roles, "legacy",
                                     None, "legacy", at, None)
                if version_id != current_id:
                    conflicts.append({
                        "kind": "roles", "sources": [source.get("run_id")],
                        "detail": "legacy differs from current roles",
                    })
        else:
            authoritative = next(
                (roles for source, roles in role_sources if source["source"] == "current"),
                None,
            )
            distinct = []
            for _, roles in role_sources:
                if roles not in distinct:
                    distinct.append(roles)
            for source, roles in role_sources:
                store.insert_history("roles", "", roles_version(roles), roles, "legacy",
                                     None, "legacy", at, None)
            if authoritative is not None:
                chosen = normalize_roles(authoritative)
            elif len(distinct) == 1:
                chosen = normalize_roles(distinct[0])
            else:
                chosen = None
                conflicts.append({
                    "kind": "roles",
                    "sources": [source.get("run_id") for source, _ in role_sources],
                })
            if chosen is not None:
                chosen_id = roles_version(chosen)
                store.set_singleton("roles", "", chosen_id, chosen, at, None, "legacy",
                                    "legacy", None)

    detail = {
        "mode": mode,
        "imported": imported,
        "conflicts": conflicts,
        "rejected": rejected,
        "sources": [
            {"run_id": source.get("run_id"), "kind": source["source"]}
            for source in sources
        ],
    }
    return detail, conflicts


def migrate(registry: object, state: Path) -> None:
    """Perform first-upgrade enumeration and the current state's one-time migration."""
    root: Path = registry.project_root  # type: ignore[attr-defined]
    project_id: str = registry.project_id  # type: ignore[attr-defined]
    store_path: Path = registry._store_path  # type: ignore[attr-defined]
    state = Path(state)
    run_key = _compute_run_key(state, root)
    with write_store(store_path, project_id) as store:
        at = now()
        if not store.has_migration("upgrade:initial"):
            sources, rejected, enumerated = _registered_legacy_sources(root, project_id)
            current_id = None
            standard = (root / "artifacts" / "state").resolve()
            if state.resolve().parent == standard and _SAFE_IDENT.fullmatch(state.resolve().name):
                current_id = state.resolve().name
            for source in sources:
                if current_id is not None and source.get("run_id") == current_id:
                    source["source"] = "current"
            processed_keys = {source["run_key"] for source in sources}
            if run_key not in processed_keys:
                try:
                    legacy = _legacy_from_state(state, strict=True)
                except _LegacyReject as exc:
                    if exc.reason == "symlink":
                        raise _fail("PREFERENCE_CONFLICT") from None
                    raise _fail("PREFERENCE_CORRUPT") from None
                if legacy is not None:
                    sources.append({
                        "source": "current",
                        "run_id": current_id,
                        "state": state,
                        "run_key": run_key,
                        "data": legacy,
                    })
            detail, _conflicts = _merge_legacy(store, sources, at=at,
                                               rejected=rejected, mode="initial")
            detail["enumerated"] = enumerated
            store.record_migration("upgrade:initial", detail, at)
            for source in sources:
                store.record_migration("legacy:" + source["run_key"], {
                    "run_id": source.get("run_id"),
                    "mode": "initial",
                    "imported": detail["imported"],
                }, at)
        elif not store.has_migration("legacy:" + run_key):
            try:
                legacy = _legacy_from_state(state, strict=True)
            except _LegacyReject as exc:
                if exc.reason == "symlink":
                    raise _fail("PREFERENCE_CONFLICT") from None
                raise _fail("PREFERENCE_CORRUPT") from None
            if legacy is not None:
                current_id = None
                standard = (root / "artifacts" / "state").resolve()
                if state.resolve().parent == standard and _SAFE_IDENT.fullmatch(state.resolve().name):
                    current_id = state.resolve().name
                source = {
                    "source": "current",
                    "run_id": current_id,
                    "state": state,
                    "run_key": run_key,
                    "data": legacy,
                }
                detail, _conflicts = _merge_legacy(store, [source], at=at,
                                                   rejected=[], mode="per_run")
                store.record_migration("legacy:" + run_key, detail, at)


# ---------------------------------------------------------------------------
# Legacy registry-level helpers used by Registry


def current_agents_state(registry: object) -> dict:
    if getattr(registry, "_store_path", None) is None:
        from .agents import read_settings

        with registry._db() as db:  # type: ignore[attr-defined]
            return read_settings(db)
    with read_store(registry._store_path, registry.project_id) as store:  # type: ignore[attr-defined]
        entry = store.singleton("agents")
        if entry is None:
            value = default_agents_value()
            return {**value, "id": agent_version(value)}
        return {**entry["value"], "id": entry["id"]}


def chat_preference(registry: object, layer: str) -> dict | None:
    if layer not in LAYERS:
        raise _fail("PREFERENCE_INVALID")
    if getattr(registry, "_store_path", None) is None:
        return None
    with read_store(registry._store_path, registry.project_id) as store:  # type: ignore[attr-defined]
        entry = store.singleton("chat", layer)
        if entry is None:
            return None
        return {"id": entry["id"], "selection": entry["value"]}


# ---------------------------------------------------------------------------
# Team binding helpers (direct team.load / team.save)


def bound_team_load(state: Path) -> dict | None:
    with bound_store(state) as store:
        if store is None:
            return None
        return store.current_roles()


def bound_team_save(state: Path, roles: dict, command_id: str) -> dict | None:
    with bound_store(state) as ro:
        if ro is None:
            return None
        project_id = ro.project_id
    marker = Path(state) / MARKER_FILE
    try:
        raw = json.loads(marker.read_text(encoding="utf-8"))
        root = (Path(state).resolve() / raw["root"]).resolve()
        _root, _prefs_dir, store_path = resolve_project_paths(
            root, raw["project_id"], create=False
        )
    except ValueError:
        raise
    except OSError:
        raise _fail("PREFERENCE_CONFLICT") from None
    canonical = normalize_roles(roles)
    request_sha = digest(["save", {"roles": canonical}])
    at = now()
    with write_store(store_path, project_id) as store:
        prior = store.command("team", command_id)
        if prior is not None:
            if prior["request_sha"] != request_sha:
                raise _fail("IDEMPOTENCY_CONFLICT")
            return prior["response"]
        current = store.current_roles()
        current_id = roles_version(current)
        new_id = roles_version(canonical)
        result = {"ok": True, "roles": dict(canonical)}
        if new_id != current_id:
            store.set_singleton("roles", "", new_id, canonical, at, command_id,
                                "local-script", "save", current_id)
        store.save_command("team", command_id, request_sha, result, at)
        return result


# ---------------------------------------------------------------------------
# Project operations (called by Registry)


def project_profile(store: Store, key: str) -> dict:
    item = store.item("profiles", key)
    if item is None:
        raise _fail("PROFILE_NOT_FOUND")
    return item


def _valid_command_id(command_id: object) -> bool:
    return (
        isinstance(command_id, str)
        and bool(command_id.strip())
        and len(command_id) <= 200
        and not any(ord(ch) < 32 or ord(ch) == 127 for ch in command_id)
    )


def _check_preference_payload(action: str, payload: dict) -> None:
    if not isinstance(payload, dict):
        raise _fail("PREFERENCE_INVALID")
    if action == "chat":
        if set(payload) != {"layer", "selection", "expected_revision"}:
            raise _fail("PREFERENCE_INVALID")
        if not isinstance(payload["layer"], str) or payload["layer"] not in LAYERS:
            raise _fail("PREFERENCE_INVALID")
        if not isinstance(payload["expected_revision"], str):
            raise _fail("PREFERENCE_INVALID")
        validate_selection(payload["selection"])
    elif action == "restore":
        allowed = {"kind", "id", "expected_revision"}
        if set(payload) - allowed - {"key"} or not {"kind", "id", "expected_revision"} <= set(payload):
            raise _fail("PREFERENCE_INVALID")
        kind = payload["kind"]
        if kind not in ("agents", "roles", "chat"):
            raise _fail("PREFERENCE_INVALID")
        if not isinstance(payload["id"], str) or not payload["id"] or len(payload["id"]) > 128:
            raise _fail("PREFERENCE_INVALID")
        if not isinstance(payload["expected_revision"], str):
            raise _fail("PREFERENCE_INVALID")
        if kind == "chat":
            if set(payload) != {"kind", "id", "expected_revision", "key"}:
                raise _fail("PREFERENCE_INVALID")
            if not isinstance(payload["key"], str) or payload["key"] not in LAYERS:
                raise _fail("PREFERENCE_INVALID")
        elif "key" in payload:
            raise _fail("PREFERENCE_INVALID")
    else:
        raise _fail("PREFERENCE_INVALID")


def _validate_restored_agents(store: Store, value: dict) -> dict:
    from . import agents as agents_module
    from . import providers

    candidates = {c["provider"]: c for c in providers.catalog() if c["mode"] == "cli"}
    current = store.current_agents()
    union_disabled = sorted(set(current["disabled"]) | set(value["disabled"]))
    default = dict(value["default"])
    if default and agents_module.blocked_by(default["provider"], union_disabled):
        raise _fail("AGENT_DISABLED")
    if default:
        row = candidates.get(default["provider"])
        if row is None:
            raise _fail("AGENT_DISABLED")
        if not row["installed"]:
            raise _fail("CHANNEL_NOT_INSTALLED")
        if row["agent"]["catalog"] == "invalid":
            raise _fail("CHANNEL_CATALOG_INVALID")
        if not row["agent"]["supported"]:
            raise _fail("CHANNEL_UNSAFE")
        if row["revision"] != default["revision"]:
            raise _fail("CHANNEL_REVISION_STALE")
    models = {}
    for provider, choice in value["models"].items():
        if agents_module.blocked_by(provider, union_disabled):
            raise _fail("AGENT_DISABLED")
        row = candidates.get(provider)
        if row is None or not row["installed"]:
            raise _fail("CHANNEL_NOT_INSTALLED")
        if row["agent"]["catalog"] == "invalid":
            raise _fail("CHANNEL_CATALOG_INVALID")
        if not row["agent"]["supported"]:
            raise _fail("CHANNEL_UNSAFE")
        if row["revision"] != choice["revision"]:
            raise _fail("CHANNEL_REVISION_STALE")
        choices = {item["id"]: item["efforts"] for item in row["models"]}
        if not choices or choice["model"] not in choices:
            raise _fail("CHANNEL_MODEL_UNAVAILABLE")
        if choice["effort"] and choice["effort"] not in choices[choice["model"]]:
            raise _fail("CHANNEL_EFFORT_UNAVAILABLE")
        models[provider] = dict(choice)
    return {"default": default, "disabled": union_disabled, "models": models}


def project_preferences_action(store: Store, action: str, payload: dict,
                               command_id: str, actor: str) -> tuple[str, dict]:
    if not _valid_command_id(command_id):
        raise _fail("INVALID_COMMAND_ID")
    _check_preference_payload(action, payload)
    at = now()
    if action == "chat":
        layer = payload["layer"]
        selection = validate_selection(payload["selection"])
        current = store.singleton("chat", layer)
        current_id = current["id"] if current else ""
        if payload["expected_revision"] != current_id:
            raise _fail("STALE_PREFERENCE")
        version_id = chat_version(layer, selection)
        result = {"ok": True, "layer": layer, "id": version_id, "selection": selection}
        if current_id != version_id:
            store.set_singleton("chat", layer, version_id, selection, at, command_id, actor,
                                "select", current_id)
        return layer, result
    kind = payload["kind"]
    version_id = payload["id"]
    expected = payload["expected_revision"]
    if kind == "chat":
        layer = payload["key"]
        current = store.singleton("chat", layer)
        current_id = current["id"] if current else ""
        if expected != current_id:
            raise _fail("STALE_PREFERENCE")
        entry = store.history_entry("chat", layer, version_id)
        if entry is None:
            raise _fail("PREFERENCE_VERSION_NOT_FOUND")
        value = entry["value"]
        if current_id != version_id:
            store.set_singleton("chat", layer, version_id, value, at, command_id, actor,
                                "restore", current_id)
        return layer, {"ok": True, "kind": "chat", "key": layer, "id": version_id, "value": value}
    if kind == "agents":
        current = store.current_agents_entry()
        current_id = current["id"] if current else agent_version(default_agents_value())
        if expected != current_id:
            raise _fail("STALE_PREFERENCE")
        entry = store.history_entry("agents", "", version_id)
        if entry is None:
            raise _fail("PREFERENCE_VERSION_NOT_FOUND")
        merged = _validate_restored_agents(store, entry["value"])
        merged_id = agent_version(merged)
        result = {"ok": True, "kind": "agents", "id": merged_id, "value": merged}
        if merged_id != current_id:
            store.set_singleton("agents", "", merged_id, merged, at, command_id, actor,
                                "restore", current_id)
        return "agents", result
    current = store.current_roles_entry()
    current_id = current["id"] if current else roles_version(dict(_DEFAULT_ROLES))
    if expected != current_id:
        raise _fail("STALE_PREFERENCE")
    entry = store.history_entry("roles", "", version_id)
    if entry is None:
        raise _fail("PREFERENCE_VERSION_NOT_FOUND")
    roles = normalize_roles(entry["value"])
    for pid in roles.values():
        if pid not in ("", "manual"):
            if store.item("profiles", pid) is None:
                raise _fail("PROFILE_NOT_FOUND")
    new_id = roles_version(roles)
    result = {"ok": True, "kind": "roles", "id": new_id, "value": roles}
    if new_id != current_id:
        store.set_singleton("roles", "", new_id, roles, at, command_id, actor,
                            "restore", current_id)
    return "roles", result


def project_agents_update(store: Store, action: str, payload: dict,
                          command_id: str, actor: str) -> tuple[str, dict]:
    from . import agents as agents_module
    from . import providers

    current_entry = store.singleton("agents")
    if current_entry is None:
        current_value = default_agents_value()
        current_id = agent_version(current_value)
    else:
        current_value, current_id = current_entry["value"], current_entry["id"]
    state_with_id = {**current_value, "id": current_id}
    cli = {c["provider"]: c for c in providers.catalog() if c["mode"] == "cli"}
    identity, new_value, version = agents_module.apply_update(
        state_with_id, action, payload, cli
    )
    at = now()
    if version != current_id:
        store.set_singleton("agents", "", version, new_value, at, command_id, actor,
                            action, current_id)
    return identity, {"ok": True, "id": version}


def project_team_save(store: Store, payload: dict, command_id: str,
                      actor: str) -> tuple[str, dict]:
    if set(payload) != {"roles"}:
        raise _fail("INVALID_COMMAND")
    roles = payload["roles"]
    for pid in roles.values() if isinstance(roles, dict) else ():
        if isinstance(pid, str) and pid not in ("", "manual"):
            if store.item("profiles", pid) is None:
                raise _fail("PROFILE_NOT_FOUND")
    if not _valid_command_id(command_id):
        raise _fail("INVALID_COMMAND_ID")
    canonical = normalize_roles(roles)
    current = store.current_roles()
    current_id = roles_version(current)
    new_id = roles_version(canonical)
    at = now()
    result = {"ok": True, "roles": dict(canonical)}
    if new_id != current_id:
        store.set_singleton("roles", "", new_id, canonical, at, command_id, actor,
                            "save", current_id)
    return "team", result


def save_item(store: Store, resource: str, identity: str, payload: dict,
              command_id: str, actor: str) -> None:
    store.insert_item(resource, identity, payload, now(), command_id, actor, "local")
