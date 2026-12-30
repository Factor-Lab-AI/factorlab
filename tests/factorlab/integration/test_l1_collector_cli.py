"""The `factorlab collect` CLI subcommand runs a reviewed collector and reports a controlled summary."""
from __future__ import annotations

import contextlib
import io
import json

from factorlab.__main__ import main
from factorlab.production.collectors import save_collector
from factorlab.project import load_project
from factorlab.runs import execute
from factorlab.scaffold import create

SPEC = dict(
    version=1, title="样本", provider="Fixture", description="两条离线记录",
    dependencies=[], table="quotes", keys=["day"], time_column="day", expected_rows=2,
    columns=[dict(name="day", type="TEXT"), dict(name="value", type="REAL")],
)
CODE = 'def collect():\n    return [{"day":"2026-01-02","value":1.5},{"day":"2026-01-05","value":2.0}]\n'


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    code = 0
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(argv)
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


def test_collect_subcommand_runs_a_reviewed_source_and_reports_a_controlled_summary(tmp_path):
    root = tmp_path / "proj"
    create(root)
    execute(load_project(root))
    pin = save_collector(root, SPEC, CODE, run_id=None)

    code, out, err = _run(["collect", pin, "--project", str(root)])
    assert code == 0, (code, out, err)
    assert err == "" and "PRIVATE_SENTINEL" not in out and str(root) not in out
    doc = json.loads(out)
    assert set(doc) == {"pin", "status", "collected", "latest", "last_attempt"}
    assert doc["pin"] == pin and doc["status"] == "collected" and doc["collected"] is True
    assert doc["latest"]["table"] == "quotes"
    assert doc["last_attempt"]["status"] == "collected" and doc["last_attempt"]["error_code"] is None

    bad_code, bad_out, bad_err = _run(["collect", "not-a-valid-id", "--project", str(root)])
    assert bad_code == 2 and bad_out == "" and json.loads(bad_err) == {"error": "INVALID_ARGUMENT"}

    unknown_code, unknown_out, unknown_err = _run(["collect", "0" * 64, "--project", str(root)])
    assert unknown_code == 1 and unknown_out == "" and json.loads(unknown_err) == {"error": "SOURCE_NOT_FOUND"}

    help_code, help_out, help_err = _run(["collect", "--help"])
    assert help_code == 0 and help_err == ""
    for marker in ("review", "network", "sandbox", "install", "dependencies", "publish"):
        assert marker in help_out.lower(), marker
    assert ".venv/bin/python -I -m factorlab collect" in help_out
