

from importlib import metadata
from test_project_collector_core_runtime import (
    root, RUN, SPEC, CODE, outcome, runner, store, preview_collector,
)


def launch(root, requirements):
    script = CODE.replace("return", "open('entered', 'w').close()\n    return")
    with store.context(root, RUN) as ctx:
        return outcome(runner.execute, ctx, preview_collector(dict(SPEC, dependencies=requirements), script))


def test_dependency(root):
    (root / "demo_missing.py").touch()
    result = launch(root, ["pytest", "demo-missing"])
    assert (result, (root / "entered").exists()) == ("COLLECTION_FAILED", False)


def test_pin(root, monkeypatch):
    info = root / "demo_pkg-1.2.3.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: Demo-Pkg\nVersion: 1.2.3\n")
    monkeypatch.syspath_prepend(str(root))
    assert metadata.version("demo-pkg") == "1.2.3"
    assert isinstance(launch(root, ["Demo_Pkg==1.2.3", "pytest"]), list)
    (root / "entered").unlink()
    result = launch(root, ["pytest", "Demo_Pkg==1.2.4"])
    assert (result, (root / "entered").exists()) == ("COLLECTION_FAILED", False)


def test_startup(root):
    script = CODE.replace("return", "open('entered', 'w').close()\n    return")
    def start():
        with store.context(root, RUN) as ctx:
            (root / "artifacts/current.json").write_text("{}")
            return runner.execute(ctx, preview_collector(SPEC, script))

    result = outcome(start)
    assert (result, (root / "entered").exists()) == ("SOURCE_INTEGRITY", False)


def test_swap(root, monkeypatch):
    real = runner.subprocess.Popen
    original = root.with_name("moved")

    def swap(*args, **kwargs):
        root.rename(original)
        root.mkdir()
        return real(*args, **kwargs)

    monkeypatch.setattr(runner.subprocess, "Popen", swap)
    result = outcome(launch, root, [])
    assert (result, (root / "entered").exists(), (original / "entered").exists()) == (
        "SOURCE_INTEGRITY", False, False
    )
