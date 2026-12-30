

import json
from test_project_collector_core_runtime_history import (
    root, RUN, SPEC, CODE, ROWS, outcome, folder, collect_source, save_collector, change, VARIABLE,
    get_collector, list_collectors, store, collection_rows, index,
)


def test_failure(root):
    script = VARIABLE.replace("n = int", "if Path('fail').exists(): return []\n    n = int")
    pin = save_collector(root, SPEC, script)
    old = change(root, pin, 2)
    (root / "fail").touch()
    result = outcome(collect_source, root, pin)
    info = get_collector(root, RUN, pin)
    receipt = json.loads((folder(root, pin) / "receipt.json").read_bytes())["receipt"]
    assert result == "INCOMPLETE_OUTPUT" and collection_rows(root, RUN, pin)["rows"] == ROWS
    assert len(index(root, pin)) == 1 and info["latest"] == old
    (root / "fail").unlink()
    assert change(root, pin, 3) != old
    assert info["status"] == "failed" and info["last_attempt"] == receipt["last_attempt"] == dict(
        status="failed", error_code="INCOMPLETE_OUTPUT", at=info["last_attempt"]["at"]
    )
