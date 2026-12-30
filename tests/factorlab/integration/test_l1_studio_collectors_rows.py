"""GET /api/studio/collectors/{pin}/rows paginates a collected release's rows."""
from __future__ import annotations

from test_project_studio import client, open_app, original as original, workspace as workspace

from factorlab.production.collectors import collect_source, save_collector

SPEC = dict(version=1, title="样本", provider="Fixture", description="两条离线记录",
            dependencies=[], table="quotes", keys=["day"], time_column="day", expected_rows=2,
            columns=[dict(name="day", type="TEXT"), dict(name="value", type="REAL")])
CODE = 'def collect():\n    return [{"day":"2026-01-02","value":1.5},{"day":"2026-01-05","value":2.0}]\n'


def test_paginates_a_collected_release_one_row_per_page(workspace):
    root, _ = workspace
    app = open_app(workspace)
    run_id = app.state.studio.run.summary["run_id"]
    pin = save_collector(root, SPEC, CODE, run_id=run_id)
    collect_source(root, pin, run_id=run_id)
    with client(app) as c:
        res = c.get(f"/api/studio/collectors/{pin}/rows", params={"page": 1, "page_size": 1})
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["total"] == 2
        assert body["page"] == 1 and body["page_size"] == 1
        assert body["table"] == "quotes"
        assert body["rows"] == [{"day": "2026-01-02", "value": 1.5}]


def test_studio_rows_encode_only_unsafe_integer_cells(workspace):
    from factorlab.production.collectors import collection_rows

    root, _ = workspace
    app = open_app(workspace)
    run_id = app.state.studio.run.summary["run_id"]
    values = [-(2**53 + 1), -(2**53), -(2**53 - 1), 2**53 - 1, 2**53, 2**53 + 1]
    records = [{"day": f"2026-01-{n:02}", "value": value, "label": str(value)}
               for n, value in enumerate(values, 1)]
    spec = SPEC | {"expected_rows": len(records), "columns": [
        {"name": "day", "type": "TEXT"}, {"name": "value", "type": "INTEGER"},
        {"name": "label", "type": "TEXT"},
    ]}
    pin = save_collector(root, spec, f"def collect():\n    return {records!r}\n", run_id=run_id)
    collect_source(root, pin, run_id=run_id)
    expected = [dict(record, value=str(value)) if abs(value) >= 2**53 else record
                for record, value in zip(records, values, strict=True)]
    with client(app) as c:
        response = c.get(f"/api/studio/collectors/{pin}/rows")
    assert response.status_code == 200
    assert collection_rows(root, run_id, pin)["rows"] == records
    assert response.json()["rows"] == expected
