

from test_project_collector_core_runtime import (
    root, RUN, SPEC, CODE, outcome, runner, store, preview_collector,
)


def test_zombie(root):
    with store.context(root, RUN) as ctx:
        try:
            result = outcome(runner.execute, ctx, preview_collector(SPEC, "def collect(): raise RuntimeError"))
        except PermissionError:
            result = "raw killpg EPERM"
    assert result == "COLLECTION_FAILED"
