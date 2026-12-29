"""The Studio run owns each design receipt and the exact definition used by a job."""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from factorlab.jobs.bridge import _strict_json
from factorlab.project import safe
from . import spec as design

_SCHEMA = """
CREATE TABLE IF NOT EXISTS hypothesis_plugins(
    id TEXT PRIMARY KEY, layer TEXT NOT NULL, version TEXT NOT NULL, spec TEXT NOT NULL,
    summary TEXT NOT NULL, metric TEXT NOT NULL, input_sha256 TEXT NOT NULL,
    skill_sha256 TEXT NOT NULL, hypothesis_sha256 TEXT NOT NULL, design_sha256 TEXT NOT NULL,
    command_id TEXT NOT NULL, created_at TEXT NOT NULL, seal TEXT NOT NULL, state TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS hypothesis_calls(
    command_id TEXT PRIMARY KEY, layer TEXT, model TEXT, skill TEXT, input_sha TEXT,
    state TEXT, prompt_sha TEXT, endpoint_sha TEXT, cost_usd REAL, draft_id TEXT
);
CREATE TABLE IF NOT EXISTS hypothesis_stops(
    actor TEXT, target TEXT, PRIMARY KEY(actor,target)
);
"""


def initialize(db):
    db.executescript(_SCHEMA)
    db.execute("UPDATE hypothesis_calls SET state='interrupted' WHERE state='pending'")


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def plugin_record(
    *,
    plugin_id,
    layer,
    version,
    spec,
    summary,
    metric,
    input_sha256,
    skill_sha256,
    hypothesis_sha256,
    design_sha256,
    command_id,
    created_at,
    state="registered",
):
    fields = dict(
        plugin_id=plugin_id,
        layer=layer,
        version=version,
        spec=spec,
        summary=summary,
        metric=metric,
        input_sha256=input_sha256,
        skill_sha256=skill_sha256,
        hypothesis_sha256=hypothesis_sha256,
        design_sha256=design_sha256,
        command_id=command_id,
        created_at=created_at,
    )
    seal = design.plugin_seal(**fields)
    fields["id"] = fields.pop("plugin_id")
    fields["spec"] = json.dumps(spec, allow_nan=False, sort_keys=True, separators=(",", ":"))
    return dict(fields, seal=seal, state=state)


def insert_pending(db, row):
    db.execute(
        """
        INSERT INTO hypothesis_plugins(id,layer,version,spec,summary,metric,input_sha256,skill_sha256,
                                      hypothesis_sha256,design_sha256,command_id,created_at,seal,state)
        VALUES (:id,:layer,:version,:spec,:summary,:metric,:input_sha256,:skill_sha256,
                :hypothesis_sha256,:design_sha256,:command_id,:created_at,:seal,'pending')
    """,
        row,
    )


def content_matches(old, record):
    return all(
        old[k] == record[k]
        for k in (
            "id",
            "layer",
            "version",
            "spec",
            "summary",
            "metric",
            "input_sha256",
            "skill_sha256",
            "hypothesis_sha256",
            "design_sha256",
        )
    )


def catalog_entry(name, version, definition):
    return dict(
        id=name, version=version, params=definition["params"], choices=definition["choices"]
    )


def parse_row(row, *, available_features=None, project_id=None):
    """Fail closed even for locally edited database rows. Never load a serialized callable."""
    try:
        data = dict(row)
        name = data.pop("id")
        state = data.pop("state")
        seal = data.pop("seal")
        identity = data["design_sha256"]
        if (
            state not in ("pending", "registered")
            or name != "hyp_" + identity[:16]
            or data["version"] != "1.0+" + identity[:12]
            or not all(
                re.fullmatch("[0-9a-f]{64}", data[k])
                for k in ("design_sha256", "input_sha256", "skill_sha256", "hypothesis_sha256")
            )
        ):
            return None
        raw = data["spec"]
        if type(raw) is not str or len(raw) > 65536:
            return None
        unpacked = _strict_json(raw)
        spec = design.validate_spec(data["layer"], unpacked, available_features=available_features)
        data["spec"] = spec
        if (
            spec["metric"] != data["metric"]
            or data["summary"] != design.summary(data["layer"], spec)
            or seal != design.plugin_seal(plugin_id=name, **data)
        ):
            return None
        if project_id is not None and identity != design.design_digest(
            project_id,
            data["layer"],
            data["hypothesis_sha256"],
            spec,
            data["input_sha256"],
            data["skill_sha256"],
        ):
            return None
        data["plugin"] = catalog_entry(name, data["version"], spec)
        return data
    except (KeyError, ValueError, TypeError, RecursionError, OverflowError):
        return None


def listing_entry(row):
    return {
        k: row[k]
        for k in (
            "plugin",
            "summary",
            "metric",
            "spec",
            "input_sha256",
            "skill_sha256",
            "hypothesis_sha256",
            "design_sha256",
            "created_at",
        )
    }


def resolve_plugin(state: Path, layer, name, *, available_features=None, project_id=None):
    if (
        layer not in design.LAYERS
        or not isinstance(name, str)
        or not re.fullmatch("hyp_[0-9a-f]{16}", name)
    ):
        return None
    try:
        path = safe(state, "studio.sqlite")
        if state.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            return None
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                "SELECT * FROM hypothesis_plugins WHERE id=? AND layer=? AND state='registered'",
                (name, layer),
            ).fetchone()
        if row is None:
            return None
        return parse_row(row, available_features=available_features, project_id=project_id)
    except (OSError, ValueError, sqlite3.Error):
        return None
