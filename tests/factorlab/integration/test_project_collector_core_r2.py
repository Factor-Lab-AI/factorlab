"""Second review of integrated project collectors, local synthetic inputs only."""
from test_project_collector_core_runtime import SPEC, CODE, RUN, outcome, root, store
from factorlab.production.collectors import (
    preview_collector, save_collector, get_collector, collect_source, collection_rows,
)


def test_controls():
    assert outcome(preview_collector, SPEC, "# note\x01\n"+CODE) == "INVALID_SCRIPT"


def test_comments():
    bad = ["# api_key=SYNTHETIC_ONLY", "# token=example", "# password='sample'"]
    assert [outcome(preview_collector, SPEC, CODE+text) for text in bad] == ["INVALID_SCRIPT"]*3


def test_description():
    source = '# Read api_key from the environment\nimport os\ndef collect():\n    token = os.environ["TOKEN"]\n    return []'
    assert preview_collector(SPEC, source)["script"] == source+"\n"


def test_joined():
    examples = ['api_key=f"fixture"', 'return {"api_key":f"fixture"}', 'return dict(token=f"fixture")']
    assert [outcome(preview_collector, SPEC, "def collect(): "+s) for s in examples] == [
        "INVALID_SCRIPT"] * 3


def test_count():
    source = "def collect():\n    token_count=5\n    return []"
    assert isinstance(outcome(preview_collector, SPEC, source), dict)


def test_reread(root, monkeypatch):
    pin = save_collector(root, SPEC, CODE)
    complete = collect_source(root, pin)
    with store.context(root, RUN) as ctx, store.source(ctx, pin, writer=True) as writer:
        receipt, _ = ctx.load(writer, pin)
        attempt = dict(receipt["last_attempt"], status="running")
        ctx.commit(writer, dict(receipt, last_attempt=attempt))
        lock = store.fcntl.flock

        def interleave(fd, mode):
            if mode & store.fcntl.LOCK_SH and not store.os.path.sameopenfile(fd, ctx.lock):
                ctx.commit(writer, receipt)
                lock(writer, store.fcntl.LOCK_UN)
            return lock(fd, mode)

        monkeypatch.setattr(store.fcntl, "flock", interleave)
        observed = get_collector(root, RUN, pin)
    assert observed == complete


def test_cap(root):
    pin = save_collector(root, SPEC, CODE)
    prior = collect_source(root, pin)
    with store.context(root, RUN) as ctx, store.source(ctx, pin, writer=True) as fd:
        receipt, _ = ctx.load(fd, pin)
        # Exercise the real encoded byte boundary without thousands of runs.
        entry = receipt["releases"][0]
        sample = dict(receipt, releases=[dict(entry, release_sha256=f"{i:064x}") for i in range(26000)])
        observed = []
        for offset in (-1, 0, 1):
            sample["padding"] = ""
            size = (8 << 20) + offset - len(ctx.envelope(sample))
            sample["padding"] = "a" * size
            result = outcome(ctx.commit, fd, sample)
            observed.append((result, len(store.read(fd, "receipt.json", 9 << 20))))
            if offset < 1:
                ctx.load(fd, pin)
                ctx.commit(fd, receipt)
    assert (observed, outcome(get_collector, root, RUN, pin)) == (
        [(None, (8 << 20)-1), (None, 8 << 20),
         ("COLLECTION_FAILED", len(ctx.envelope(receipt)))], prior)


def test_full(root, monkeypatch):
    import json
    from test_project_collector_core_runtime_repeat import VARIABLE, change, folder

    pin = save_collector(root, SPEC, VARIABLE)
    old = change(root, pin, 1)
    receipt = folder(root, pin)/"receipt.json"
    monkeypatch.setattr(store, "MAX_RECEIPT_BYTES", receipt.stat().st_size + 100)
    (root/"value").write_text("2")
    result = outcome(collect_source, root, pin)
    seen = json.loads(receipt.read_bytes())["receipt"]
    assert (result, seen["last_attempt"]["status"], get_collector(root, RUN, pin)["latest"],
            len(seen["releases"])) == ("COLLECTION_FAILED", "failed", old, 1)


def test_stopped_writer(root):
    import subprocess
    import sys

    pin = save_collector(root, SPEC, CODE)
    old = collect_source(root, pin)["latest"]
    with store.context(root, RUN) as ctx, store.source(ctx, pin, writer=True) as fd:
        receipt, _ = ctx.load(fd, pin)
        receipt["last_attempt"]["status"] = "running"
        ctx.commit(fd, receipt)
    source = root/"artifacts"/"state"/RUN/"production"/"collectors"/pin
    child = """import fcntl, os, sys
fd = os.open(sys.argv[1], os.O_DIRECTORY)
fcntl.flock(fd, fcntl.LOCK_EX)
print("held", flush=True)
sys.stdin.read()
"""
    with subprocess.Popen([sys.executable, "-I", "-c", child, str(source)],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
        try:
            assert process.stdout.readline() == b"held\n"
            assert store.get_collector(root, RUN, pin)["status"] == "running"
        finally:
            process.kill()
            process.wait(timeout=5)
    after = store.get_collector(root, RUN, pin)
    assert after["status"] == "failed" and after["latest"] == old
