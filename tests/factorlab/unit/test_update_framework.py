"""Safe local framework upgrade transaction."""

from __future__ import annotations

import hashlib
from pathlib import Path

import factorlab
from tests.factorlab.unit.update_fixture import (
    make_project,
    make_wheel,
    outcome,
    snapshot,
)


def variant(folder: Path, filename: str, payload: bytes) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    wheel = folder / filename
    wheel.write_bytes(payload)
    pin = f"{hashlib.sha256(payload).hexdigest()}  {filename}\n"
    Path(str(wheel) + ".sha256").write_text(pin, encoding="ascii")
    return wheel


def test_wheel_version_rules_reject_invalid_same_and_downgrade_without_changes(tmp_path):
    root = make_project(tmp_path)
    before = snapshot(root)
    payload = make_wheel(tmp_path / "base", "0.2.0").read_bytes()
    cases = {}
    invalid = {
        "leading_zero": "factorlab_framework-0.02.0-py3-none-any.whl",
        "prerelease": "factorlab_framework-0.2.0rc1-py3-none-any.whl",
        "dev": "factorlab_framework-0.2.0.dev1-py3-none-any.whl",
        "local": "factorlab_framework-0.2.0+local-py3-none-any.whl",
        "two_segments": "factorlab_framework-0.2-py3-none-any.whl",
        "four_segments": "factorlab_framework-0.2.0.1-py3-none-any.whl",
        "prefix": "factorlab_framework-v0.2.0-py3-none-any.whl",
        "windows_tag": "factorlab_framework-0.2.0-py3-none-win32.whl",
    }
    for label, filename in invalid.items():
        cases[label] = outcome(root, variant(tmp_path / label, filename, payload))
    cases["same_version"] = outcome(root, variant(
        tmp_path / "same",
        f"factorlab_framework-{factorlab.__version__}-py3-none-any.whl",
        payload,
    ))
    cases["downgrade"] = outcome(root, variant(
        tmp_path / "lower", "factorlab_framework-0.0.9-py3-none-any.whl", payload))
    assert (cases, snapshot(root) == before) == ({
        **{label: {"error": "WHEEL_VERSION_INVALID"} for label in invalid},
        "same_version": {"error": "UPGRADE_NOT_NEWER"},
        "downgrade": {"error": "UPGRADE_NOT_NEWER"},
    }, True)
