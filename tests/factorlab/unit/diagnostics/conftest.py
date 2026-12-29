"""Shared fixtures for diagnostics unit tests."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from factorlab.diagnostics import clock as diag_clock


class FakeClock:
    def __init__(self) -> None:
        self.current = datetime(2026, 12, 28, 12, 0, 0, 0, tzinfo=timezone.utc)
        self.t = 100.0

    def now(self) -> datetime:
        return self.current

    def monotonic(self) -> float:
        return self.t

    def advance(self, **kwargs) -> datetime:
        self.current = self.current + timedelta(**kwargs)
        return self.current


@pytest.fixture
def clock(monkeypatch):
    fake = FakeClock()
    monkeypatch.setattr(diag_clock, "now", fake.now)
    monkeypatch.setattr(diag_clock, "monotonic", fake.monotonic)
    return fake


@pytest.fixture
def root(tmp_path):
    path = tmp_path / "project"
    path.mkdir()
    return path


@pytest.fixture
def write_project():
    def make(path: Path, *, protocol: str = "factorlab.project/1", name: str = "synthetic",
             project_id: str = "a" * 32) -> Path:
        (path / "factorlab.toml").write_text(
            f'protocol = "{protocol}"\n'
            f'name = "{name}"\n'
            f'project_id = "{project_id}"\n'
            'factors = []\nmodels = []\nstrategies = []\n\n'
            '[source]\nid = "prices"\nversion = "1.0"\nmodule = "prices"\n',
            encoding="utf-8",
        )
        return path
    return make


def header_line(created: datetime, seg_id: str) -> bytes:
    return json.dumps(
        {"format": "factorlab-log/1", "id": seg_id,
         "created_at": created.strftime("%Y-%m-%dT%H:%M:%SZ")},
        separators=(",", ":"),
    ).encode() + b"\n"


@pytest.fixture
def make_segment(root):
    def make(created: datetime, seg_id: str = "0123456789abcdef", body: bytes = b"",
             size: int | None = None, *, header: bool = True,
             base: Path | None = None) -> Path:
        base_path = base if base is not None else root
        logs = base_path / "artifacts" / "logs"
        logs.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(logs, 0o700)
        name = f"app-{created.strftime('%Y%m%dT%H%M%SZ')}-{seg_id}.jsonl"
        path = logs / name
        raw = (header_line(created, seg_id) if header else b"") + body
        with path.open("wb") as stream:
            stream.write(raw)
            if size is not None:
                stream.truncate(size)
        os.chmod(path, 0o600)
        return path
    return make
