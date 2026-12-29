"""A demo launcher may only serve an explicitly verified installation."""
import hashlib
import json
import shutil
import subprocess
import sys

import pytest

from scripts import demo


def command(root, *args):
    return subprocess.run([sys.executable, "-I", root / "scripts/demo.py", *args],
                          cwd=root.parent, capture_output=True, text=True, timeout=12)


def test_no_receipt_never_succeeds(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    shutil.copy2(demo.__file__, scripts / "demo.py")
    result = command(tmp_path, "--check")
    assert result.returncode != 0
    assert result.stderr.strip() == "DEMO_NOT_BUILT"
    assert not (tmp_path / "var/demo/current.json").exists()
    for value in ("../outside", "a" * 63, "1" * 65):
        assert command(tmp_path, "--check", "--release", value).stderr.strip() == "DEMO_INVALID_RELEASE"
    for port in ("0", "-1", "65536"):
        assert command(tmp_path, "--port", port).returncode != 0


def test_the_verified_artifact_and_demo_source_must_both_match(tmp_path, monkeypatch):
    candidate = b"wheel"
    name = "factorlab_framework-0.1.0-py3-none-any.whl"
    store = tmp_path / "var/demo"
    payload = {"source_sha256": "tree", "wheel": name, "wheel_sha256": hashlib.sha256(candidate).hexdigest()}
    key = hashlib.sha256(demo._encode(payload)).hexdigest()
    receipt = {**payload, "release": key}
    project = store / "releases" / key
    project.mkdir(parents=True)
    saved = project / "receipt.json"
    saved.write_bytes(demo._encode(receipt))
    current = store / "current.json"
    current.write_bytes(saved.read_bytes())
    dist = tmp_path / "dist" / name
    dist.parent.mkdir()
    dist.write_bytes(candidate)
    pin = dist.with_suffix(".whl.sha256")
    pin.write_text(f"{receipt['wheel_sha256']}  {name}\n")
    monkeypatch.setattr(demo, "source_digest", lambda _: "tree")
    seen = []
    monkeypatch.setattr(demo, "_checked_project", lambda *args: seen.append(args))
    select = getattr(demo, "select", None)
    assert callable(select)
    assert select(tmp_path) == (project, receipt)
    assert seen == [(project, receipt)]
    pin.write_text("invalid")
    with pytest.raises(SystemExit, match="DEMO_WHEEL_CHANGED"):
        select(tmp_path)
    dist.write_bytes(b"other")
    with pytest.raises(SystemExit, match="DEMO_WHEEL_CHANGED"):
        select(tmp_path)
    monkeypatch.setattr(demo, "source_digest", lambda _: "dirty")
    with pytest.raises(SystemExit, match="DEMO_REBUILD_REQUIRED"):
        select(tmp_path)
    # An explicitly named, verified historical build is allowed and never promoted.
    assert select(tmp_path, key) == (project, receipt)
    current.write_text(json.dumps(dict(receipt, source_sha256="dirty")))
    with pytest.raises(SystemExit, match="DEMO_INVALID_RECEIPT"):
        select(tmp_path)
    assert select(tmp_path, key) == (project, receipt)
    saved.write_text(json.dumps(dict(receipt, release="0"*64)))
    with pytest.raises(SystemExit, match="DEMO_INVALID_RECEIPT"):
        select(tmp_path, key)


def test_demo_env_ignores_host_login_and_permission(monkeypatch, tmp_path):
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    monkeypatch.setenv("FACTORLAB_DEMO_API_KEY", "PRIVATE")
    monkeypatch.setenv("FACTORLAB_CHANNELS_FILE", "PRIVATE")
    monkeypatch.setenv("CODEX_HOME", "PRIVATE")
    env = demo.runtime_env(tmp_path)
    assert "PRIVATE" not in json.dumps(env)
    assert env["FACTORLAB_ENABLE_MODEL_CALLS"] == "0" and env["HOME"] == str(tmp_path)
    assert env["PATH"] == "/usr/bin:/bin"
    assert len(json.loads(env["FACTORLAB_HTTP_MODELS"])["DEMO"]) >= 2


def test_rejects_linked_and_invalid_selections(tmp_path):
    with pytest.raises(SystemExit, match="DEMO_NOT_BUILT"):
        demo.select(tmp_path)
    with pytest.raises(SystemExit, match="DEMO_INVALID_RELEASE"):
        demo.select(tmp_path, "../outside")
    (tmp_path / "candidate").write_bytes(b"not json")
    (tmp_path / "var/demo/current.json").symlink_to(tmp_path / "candidate")
    with pytest.raises(SystemExit, match="DEMO_UNSAFE_PATH"):
        demo.select(tmp_path)


def test_stop_signals_apply_to_the_selected_demo_only(tmp_path, monkeypatch):
    handlers = {}
    selection = (tmp_path, {"release": "chosen"})
    monkeypatch.setattr(demo, "select", lambda root, key: selection)
    monkeypatch.setattr(demo.signal, "signal", lambda sig, callback: handlers.update({sig:callback}))
    monkeypatch.setattr(sys, "argv", ["demo.py"])
    def run(root, selected, port, follow, stopped):
        assert port == 8131 and selected == selection and follow and not stopped.is_set()
        handlers[demo.signal.SIGTERM](demo.signal.SIGTERM, None)
        assert stopped.is_set()
        return 0
    monkeypatch.setattr(demo, "serve", run)
    assert demo.main() == 0
