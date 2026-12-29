"""Public exports and bundled sample inputs for the authoring engine."""
from __future__ import annotations

import csv
import inspect
import io

import factorlab.production.authoring as authoring
from factorlab.production.authoring.csv_input import COLUMNS, parse_csv_inputs


def test_public_exports_and_signatures():
    expected = {
        "make_data": ["source", "files", "base", "recipe", "name", "version"],
        "offline_recipe": ["message", "source"],
        "render_script": ["data", "recipe"],
        "from_snapshot": ["prices", "reports"],
        "write_inputs": ["project_root", "data"],
    }
    assert set(authoring.__all__) >= set(expected) | {"SAMPLE_FILES"}
    for name, params in expected.items():
        func = getattr(authoring, name)
        assert callable(func)
        assert list(inspect.signature(func).parameters) == params
    assert "from_snapshot" in dir(authoring)
    assert "SAMPLE_FILES" in dir(authoring)


def test_sample_files_are_deterministic_three_table_csv():
    files = authoring.SAMPLE_FILES
    assert isinstance(files, dict)
    assert list(files) == ["sessions.csv", "membership.csv", "bars.csv"]
    assert all(isinstance(name, str) and isinstance(text, str) for name, text in files.items())
    parsed = parse_csv_inputs(files)
    assert isinstance(parsed, dict)
    assert len(parsed["sessions"]) == 60
    assert len(parsed["membership"]) == 4
    assert len(parsed["bars"]) == 240
    assert parsed["reports"] is None
    assert {row["sid"] for row in parsed["bars"]} == {"A", "B", "C", "D"}
    for name, text in files.items():
        rows = list(csv.reader(io.StringIO(text, newline="")))
        assert rows[0] == list(COLUMNS[name[:-4]])
        assert len(rows) > 1


def test_unknown_public_attribute_raises_attribute_error():
    try:
        getattr(authoring, "missing_authoring_symbol")
    except AttributeError:
        pass
    else:
        assert False, "expected AttributeError"
