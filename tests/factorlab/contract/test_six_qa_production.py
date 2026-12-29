"""Independent L1 publication and calibration checks."""
from __future__ import annotations

import pytest

from factorlab.io.artifacts import describe, read_rows
from factorlab.production import produce
from factorlab.production.errors import ProductionError


def _recipe():
    return {
        "product": dict(name="qa", version="r1", start="2026-01-05",
                        end_excl="2026-01-08", timezone="America/New_York", calendar="XNYS"),
        "tables": [
            dict(name="bars", source="prices", frequency="1d",
                 key=["sid", "bar_end", "available_at"], expected_symbols=["A"],
                 columns=["sid", "bar_end", "available_at", "close"],
                 mapping={"close": "raw_close"}),
        ],
    }


def _bar(day, close):
    return dict(sid="A", bar_end=f"2026-01-{day}T16:00:00-05:00",
                available_at=f"2026-01-{day}T16:05:00-05:00", raw_close=close)


def test_source_rows_cross_check_public_rows_and_audit(tmp_path):
    path = produce(tmp_path, _recipe(), {"prices": [_bar("08", 999), _bar("06", "12.5"), _bar("05", 10)]})
    rows = read_rows(path, "bars")
    assert [(r["bar_end"], r["available_at"], r["close"]) for r in rows] == [
        ("2026-01-05T21:00:00.000000Z", "2026-01-05T21:05:00.000000Z", 10.0),
        ("2026-01-06T21:00:00.000000Z", "2026-01-06T21:05:00.000000Z", 12.5),
    ]
    audit = read_rows(path, "calibration")[0]
    assert (audit["out_of_window"], audit["actual"]) == (1, 2)
    assert next(t for t in describe(path)["tables"] if t["name"] == "bars")["coverage"]["valid"] == 2


def test_calendar_denominator_includes_entire_missing_session(tmp_path):
    path = produce(tmp_path, _recipe(), {"prices": [_bar("05", 10), _bar("07", 12)]})
    audit = read_rows(path, "calibration")[0]
    assert (audit["expected"], audit["actual"], audit["missing"]) == (3, 2, 1)


def test_membership_started_before_window_still_intersects(tmp_path):
    recipe = _recipe()
    recipe["tables"].append(dict(
        name="membership", source="members", frequency="event",
        columns=["sid", "start", "end_excl", "available_at"],
        key=["sid", "start", "available_at"],
    ))
    membership = dict(sid="A", start="2025-12-01T00:00:00Z",
                      end_excl="2026-01-06T00:00:00Z", available_at="2025-12-01T00:00:00Z")
    path = produce(tmp_path, recipe, {"prices": [_bar("05", 10)], "members": [membership]})
    assert [row["sid"] for row in read_rows(path, "membership")] == ["A"]


def test_calibration_failure_preserves_frozen_release(tmp_path):
    recipe = _recipe()
    path = produce(tmp_path, recipe, {"prices": [_bar("05", 10)]})
    before = {p.relative_to(tmp_path): (p.read_bytes(), p.stat().st_mtime_ns)
              for p in tmp_path.rglob("*") if p.is_file()}
    recipe["product"]["version"] = "r2"
    with pytest.raises(ProductionError, match="DUPLICATE_KEY"):
        produce(tmp_path, recipe, {"prices": [_bar("05", 10), _bar("05", 99)]})
    assert not (path.parent / "r2").exists()
    assert {p.relative_to(tmp_path): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in tmp_path.rglob("*") if p.is_file()} == before
