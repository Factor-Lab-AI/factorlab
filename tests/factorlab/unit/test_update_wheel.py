"""Wheel snapshot verification rejects tampered or incomplete packages."""

from __future__ import annotations

import hashlib
from pathlib import Path

from tests.factorlab.unit.update_fixture import make_project, make_wheel, outcome, snapshot


def test_wheel_integrity_failures_are_rejected_without_project_changes(tmp_path):
    root = make_project(tmp_path)
    before = snapshot(root)
    cases = {}
    cases["missing_file"] = outcome(root, tmp_path / "absent" / "factorlab_framework-0.2.0-py3-none-any.whl")
    missing_sidecar = make_wheel(tmp_path / "missing_sidecar", "0.2.0")
    Path(str(missing_sidecar) + ".sha256").unlink()
    cases["missing_sidecar"] = outcome(root, missing_sidecar)
    cases["wrong_digest"] = outcome(root, make_wheel(
        tmp_path / "wrong_digest", "0.2.0",
        sidecar_bytes=("0" * 64 + "  factorlab_framework-0.2.0-py3-none-any.whl\n").encode()))
    cases["wrong_sidecar_name"] = outcome(root, make_wheel(
        tmp_path / "wrong_sidecar_name", "0.2.0",
        sidecar_bytes=(hashlib.sha256(make_wheel(tmp_path / "unused", "0.2.0").read_bytes()).hexdigest()
                       + "  factorlab_framework-0.9.9-py3-none-any.whl\n").encode()))
    cases["extra_sidecar_token"] = outcome(root, make_wheel(
        tmp_path / "extra_sidecar_token", "0.2.0",
        sidecar_bytes=(hashlib.sha256(
            make_wheel(tmp_path / "unused2", "0.2.0").read_bytes()).hexdigest()
            + "  factorlab_framework-0.2.0-py3-none-any.whl extra\n").encode()))
    cases["truncated_zip"] = outcome(root, make_wheel(tmp_path / "truncated", "0.2.0", corrupt_payload=True))
    corrupt = make_wheel(tmp_path / "crc", "0.2.0")
    raw = bytearray(corrupt.read_bytes())
    import struct
    import zipfile
    with zipfile.ZipFile(corrupt) as archive:
        target = archive.getinfo("factorlab/scaffold.py")
    header = target.header_offset
    name_length = struct.unpack("<H", raw[header + 26:header + 28])[0]
    extra_length = struct.unpack("<H", raw[header + 28:header + 30])[0]
    data_offset = header + 30 + name_length + extra_length
    raw[data_offset + 4] ^= 0xFF
    corrupt.write_bytes(bytes(raw))
    Path(str(corrupt) + ".sha256").write_text(
        f"{hashlib.sha256(bytes(raw)).hexdigest()}  {corrupt.name}\n", encoding="ascii")
    cases["crc_mismatch"] = outcome(root, corrupt)
    for member in ("factorlab/__init__.py", "factorlab/scaffold.py",
                   "factorlab/update_framework.py", "factorlab/starter/requirements.lock.in"):
        cases["missing_" + member.rsplit("/", 1)[-1]] = outcome(root, make_wheel(
            tmp_path / ("omit_" + member.replace("/", "_")), "0.2.0", omit={member}))
    cases["path_traversal"] = outcome(root, make_wheel(
        tmp_path / "traversal", "0.2.0", extra_members={"../escape.txt": b"x"}))
    cases["wrong_metadata_version"] = outcome(root, make_wheel(
        tmp_path / "metadata_version", "0.2.0", metadata_version="0.2.1"))
    cases["wrong_metadata_name"] = outcome(root, make_wheel(
        tmp_path / "metadata_name", "0.2.0",
        extra_members={"factorlab_framework-0.2.0.dist-info/METADATA":
                       b"Metadata-Version: 2.1\nName: other\nVersion: 0.2.0\n"}))
    cases["wrong_init_version"] = outcome(root, make_wheel(
        tmp_path / "init_version", "0.2.0", init_version="0.2.1"))
    cases["malformed_lock"] = outcome(root, make_wheel(
        tmp_path / "malformed_lock", "0.2.0", lock_bytes=b"not a hashed lock\n"))
    cases["uncovered_dependency"] = outcome(root, make_wheel(
        tmp_path / "uncovered", "0.2.0",
        lock_bytes=b"annotated-doc==0.0.7 --hash=sha256:" + b"0" * 64 + b"\n"))
    assert (cases, snapshot(root) == before) == ({
        "missing_file": {"error": "WHEEL_UNVERIFIED"},
        "missing_sidecar": {"error": "WHEEL_UNVERIFIED"},
        "wrong_digest": {"error": "WHEEL_UNVERIFIED"},
        "wrong_sidecar_name": {"error": "WHEEL_UNVERIFIED"},
        "extra_sidecar_token": {"error": "WHEEL_UNVERIFIED"},
        "truncated_zip": {"error": "WHEEL_UNVERIFIED"},
        "crc_mismatch": {"error": "WHEEL_UNVERIFIED"},
        "missing___init__.py": {"error": "WHEEL_UNVERIFIED"},
        "missing_scaffold.py": {"error": "WHEEL_UNVERIFIED"},
        "missing_update_framework.py": {"error": "WHEEL_UNVERIFIED"},
        "missing_requirements.lock.in": {"error": "INVALID_LOCK"},
        "path_traversal": {"error": "WHEEL_UNVERIFIED"},
        "wrong_metadata_version": {"error": "WHEEL_UNVERIFIED"},
        "wrong_metadata_name": {"error": "WHEEL_UNVERIFIED"},
        "wrong_init_version": {"error": "WHEEL_UNVERIFIED"},
        "malformed_lock": {"error": "INVALID_LOCK"},
        "uncovered_dependency": {"error": "INVALID_LOCK"},
    }, True)
