"""GET /api/studio/collectors/{pin} returns the full detail with a derived run command."""
from __future__ import annotations

from test_project_studio import client, open_app, original as original, workspace as workspace

from factorlab.production.collectors import save_collector

SPEC = dict(version=1, title="样本", provider="Fixture", description="两条离线记录",
            dependencies=[], table="quotes", keys=["day"], time_column="day", expected_rows=2,
            columns=[dict(name="day", type="TEXT"), dict(name="value", type="REAL")])
CODE = 'def collect():\n    return [{"day":"2026-01-02","value":1.5},{"day":"2026-01-05","value":2.0}]\n'


def test_returns_full_collector_detail_with_a_derived_run_command(workspace):
    root, _ = workspace
    app = open_app(workspace)
    run_id = app.state.studio.run.summary["run_id"]
    pin = save_collector(root, SPEC, CODE, run_id=run_id)
    with client(app) as c:
        res = c.get(f"/api/studio/collectors/{pin}")
        assert res.status_code == 200, res.text
        item = res.json()
        assert item["pin"] == pin
        assert item["spec"] == SPEC
        assert item["script"].startswith("def collect():")
        assert item["command"] == f".venv/bin/python -I -m factorlab collect {pin}"
        assert item["collected"] is False
