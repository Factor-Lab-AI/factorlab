"""Host-exported Orca model metadata. Listing never starts an agent or a shell."""
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
import stat
import sys
import tempfile

from . import agent_discovery, agent_models, channels_config

ENV = "FACTORLAB_ORCA_CATALOG"
MAX_BYTES = 1024 * 1024
MAX_MODELS = 2048
_IDS = {agent_discovery.orca_id(key) for key in agent_discovery.ENTRIES}
_MODEL = re.compile(r"[a-zA-Z0-9][A-Za-z0-9._:/+-]{0,127}(?:\[[0-9]{1,3}[mk]\])?(?:#[A-Za-z0-9][A-Za-z0-9_-]{0,31})?")
_PRIVATE = re.compile(r"(?i)^(?:[a-z]+:/|sk-|gh[pousr]_|github_pat_|AKIA|eyJ[A-Za-z0-9_-]+\.)")


def valid_id(name: str) -> bool:
    return (len(name) <= 128 and bool(_MODEL.fullmatch(name)) and not _PRIVATE.match(name)
            and ".." not in name and "//" not in name)


def valid_choice(name: str, mode: str) -> bool:
    if mode == "cli":
        return name == agent_models.DEFAULT or valid_id(name)
    if mode == "command":
        return channels_config.valid_model(name)
    return ".." not in name and channels_config.MODEL_RE.fullmatch(name) is not None


def strict_json(raw: bytes) -> object:
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("duplicate key")
        return result

    def invalid(_):
        raise ValueError("invalid number")

    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid)


def _validate(data: object) -> dict[str, list[dict]]:
    if (not isinstance(data, dict) or set(data) != {"version", "agents"}
            or type(data["version"]) is not int or data["version"] != 1
            or not isinstance(data["agents"], dict) or not data["agents"].keys() <= _IDS):
        raise ValueError("CHANNEL_CATALOG_INVALID")
    for agent, items in data["agents"].items():
        if not isinstance(items, list) or len(items) > MAX_MODELS:
            raise ValueError("CHANNEL_CATALOG_INVALID")
        seen = set()
        for item in items:
            if (not isinstance(item, dict) or set(item) != {"id", "efforts"}
                    or not isinstance(item["id"], str) or not valid_id(item["id"])
                    or ("#" in item["id"] and (agent != "opencode" or item["efforts"] != []))
                    or item["id"] in seen):
                raise ValueError("CHANNEL_CATALOG_INVALID")
            seen.add(item["id"])
            levels = item["efforts"]
            if (not isinstance(levels, list) or len(levels) > 32
                    or any(not isinstance(v, str) or not channels_config.EFFORT_RE.fullmatch(v)
                           or _PRIVATE.match(v) for v in levels)
                    or len(set(levels)) != len(levels)):
                raise ValueError("CHANNEL_CATALOG_INVALID")
    return data["agents"]


def read_snapshot(path: str) -> dict[str, list[dict]]:
    if not os.path.isabs(path):
        raise ValueError("CHANNEL_CATALOG_INVALID")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("CHANNEL_CATALOG_INVALID")
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("CHANNEL_CATALOG_INVALID")
    return _validate(strict_json(raw))


def configured() -> dict[str, list[dict]] | None:
    """An explicit broken file fails closed. It must not reactivate offline choices."""
    path = os.getenv(ENV)
    if path is None:
        return {}
    try:
        return read_snapshot(path)
    except (OSError, ValueError, RecursionError):
        return None


def _model(row: object) -> dict:
    if not isinstance(row, dict) or not isinstance(row.get("efforts"), list):
        raise ValueError("CHANNEL_CATALOG_INVALID")
    # Orca's CLI advertises {value, label} pairs. Do not store labels,
    # workspace context, account descriptions or backend-specific options.
    levels = []
    for field in ("efforts", "chatEfforts"):
        options = row.get(field, [])
        if not isinstance(options, list):
            raise ValueError("CHANNEL_CATALOG_INVALID")
        choices = [v.get("value") if isinstance(v, dict) else v for v in options]
        if any(not isinstance(v, str) for v in choices) or len(set(choices)) != len(choices):
            raise ValueError("CHANNEL_CATALOG_INVALID")
        levels.extend(v for v in choices if v not in levels)
    return {"id": row.get("id"), "efforts": levels}


def _project(data: object, previous: dict) -> dict:
    if not isinstance(data, dict) or data.get("ok") is not True:
        raise ValueError("CHANNEL_CATALOG_INVALID")
    result = data.get("result")
    single = isinstance(result, dict)
    if not single and not isinstance(result, list):
        raise ValueError("CHANNEL_CATALOG_INVALID")
    updates = {}
    for entry in ([result] if single else result):
        if (not isinstance(entry, dict) or not isinstance(entry.get("agent"), str)
                or entry["agent"] in updates or not isinstance(entry.get("models"), list)
                or "error" in entry or entry.get("origin") == "unknown"
                or entry.get("listingInProgress") or entry.get("waitExpired") or entry.get("unavailable")):
            raise ValueError("CHANNEL_CATALOG_INVALID")
        updates[entry["agent"]] = [_model(m) for m in entry["models"]]
    # Single-provider imports patch that identity. Keep an explicit empty
    # list for removed agents rather than silently resurrecting offline models.
    agents = previous.copy() if single else dict.fromkeys(previous, [])
    agents.update(updates)
    payload = {"version": 1, "agents": agents}
    _validate(payload)
    return payload


def publish(destination: Path, response: bytes) -> dict:
    """Import only metadata from the public Orca CLI contract."""
    import fcntl

    if len(response) > 4 * MAX_BYTES:
        raise ValueError("CHANNEL_CATALOG_INVALID")
    data = strict_json(response)
    destination = destination.absolute()
    directory = os.open(destination.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        try:
            previous = read_snapshot(str(destination))
        except FileNotFoundError:
            if destination.is_symlink():
                raise ValueError("CHANNEL_CATALOG_INVALID") from None
            previous = {}
        snapshot = _project(data, previous)
        encoded = (json.dumps(snapshot, sort_keys=True, separators=(",", ":")) + "\n").encode()
        if len(encoded) > MAX_BYTES:
            raise ValueError("CHANNEL_CATALOG_INVALID")
        with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
            pending = Path(scratch) / "models"
            with pending.open("xb") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            pending.replace(destination)
    finally:
        os.close(directory)
    return {k: len(value) for k, value in snapshot["agents"].items()}


def main() -> int:
    parser = argparse.ArgumentParser(description="Import JSON from orca agent models --json on stdin")
    parser.add_argument("--output", required=True, type=Path)
    arguments = parser.parse_args()
    try:
        counts = publish(arguments.output, sys.stdin.buffer.read(4 * MAX_BYTES + 1))
    except (OSError, ValueError, RecursionError):
        print("CHANNEL_CATALOG_INVALID", file=sys.stderr)
        return 1
    print(json.dumps({"ok": True, "counts": counts}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
