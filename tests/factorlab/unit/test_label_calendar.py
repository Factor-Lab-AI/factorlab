"""L2 and L3 labels share a market calendar even on days without a single quote."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest

from factorlab.io import artifacts
from factorlab.io.causal import format_instant, parse_instant
from factorlab.mining.labels import forward_label as mining_label
from factorlab.mining.pipeline import MiningFold, run_mining
from factorlab.training.labels import forward_label as training_label
from factorlab.training.pipeline import TrainingFold, run_training

_DOMAIN = {
    "market": "SYN",
    "id_space": "synthetic.v1",
    "universe": "four",
    "calendar": "WEEKDAYS",
    "timezone": "UTC",
}
_SIDS = ("S1", "S2", "S3", "S4")
_GAP_INDEX = 10
_CALENDAR_AVAILABLE = "2024-12-01T00:00:00.000000Z"
_MEMBERSHIP_START = "2025-01-01T00:00:00.000000Z"
_FOLD = "fold_gap"


def _weekdays(count: int = 17, start: date = date(2025, 3, 10)) -> tuple[date, ...]:
    days: list[date] = []
    current = start
    while len(days) < count:
        if current.weekday() < 5:
            days.append(current)
        current += timedelta(days=1)
    return tuple(days)


_DAYS = _weekdays()


def _close_ts(day: date) -> str:
    return f"{day.isoformat()}T16:00:00.000000Z"


def _open_ts(day: date) -> str:
    return f"{day.isoformat()}T09:00:00.000000Z"


def _open_price(sid: str, day_index: int) -> float:
    return 100.0 + _SIDS.index(sid) * 10 + day_index * 2


def _sessions(days: tuple[date, ...] = _DAYS) -> list[dict]:
    return [
        {
            "bar_end": _close_ts(day),
            "open_at": _open_ts(day),
            "available_at": _CALENDAR_AVAILABLE,
        }
        for day in days
    ]


def _bars(days: tuple[date, ...] = _DAYS) -> list[dict]:
    rows: list[dict] = []
    for day_index, day in enumerate(days):
        if day_index == _GAP_INDEX:
            continue
        for sid_index, sid in enumerate(_SIDS):
            open_price = 100.0 + sid_index * 10 + day_index * 2
            rows.append({
                "sid": sid,
                "bar_end": _close_ts(day),
                "available_at": _close_ts(day),
                "close": open_price + 1.0,
                "open": open_price,
                "volume": 1000.0,
            })
    return rows


def _membership(days: tuple[date, ...] = _DAYS) -> list[dict]:
    gap_close_end = f"{days[_GAP_INDEX].isoformat()}T09:00:00.000000Z"
    resume_start = f"{days[_GAP_INDEX + 1].isoformat()}T09:00:00.000000Z"
    rows: list[dict] = []
    for sid in _SIDS:
        rows.append({
            "sid": sid,
            "start": _MEMBERSHIP_START,
            "end_excl": gap_close_end,
            "available_at": _MEMBERSHIP_START,
        })
        rows.append({
            "sid": sid,
            "start": resume_start,
            "end_excl": None,
            "available_at": resume_start,
        })
    return rows


def _publish_gap_d1(root: Path) -> Path:
    return artifacts.publish(
        root,
        kind="dataset",
        name="gap_calendar_d1",
        version="2025.1",
        tables={
            "bars": artifacts.Table(
                columns={
                    "sid": "text",
                    "bar_end": "instant",
                    "available_at": "instant",
                    "close": "float64",
                    "open": {"type": "float64", "nullable": True},
                    "volume": "float64",
                },
                key=("sid", "bar_end", "available_at"),
                rows=_bars(),
                role="market_bar",
                grain="security_time",
                domain=_DOMAIN,
                frequency="1d",
                clock={"event": "bar_end", "known": "available_at", "rule": "source_timestamp"},
            ),
            "membership": artifacts.Table(
                columns={
                    "sid": "text",
                    "start": "instant",
                    "end_excl": {"type": "instant", "nullable": True},
                    "available_at": "instant",
                },
                key=("sid", "start", "available_at"),
                rows=_membership(),
                role="universe_membership",
                grain="security_interval",
                domain=_DOMAIN,
                frequency="event",
                clock={"event": "start", "known": "available_at"},
            ),
            "sessions": artifacts.Table(
                columns={
                    "bar_end": "instant",
                    "open_at": "instant",
                    "available_at": "instant",
                },
                key=("bar_end",),
                rows=_sessions(),
                role="session_calendar",
                grain="session",
                domain=_DOMAIN,
                frequency="1d",
                clock={"event": "bar_end", "known": "available_at"},
            ),
        },
        producer={"id": "test.label_calendar_d1", "version": "1.0"},
        quality={"status": "pass", "policy": "synthetic_test"},
        capabilities=["daily_open_close", "pit_membership", "sessions"],
    )


def _mining_fold(days: tuple[date, ...] = _DAYS) -> MiningFold:
    settlement_end = format_instant(
        parse_instant(_close_ts(days[16])) + timedelta(microseconds=1)
    )
    return MiningFold(
        fold=_FOLD,
        warmup_start=_close_ts(days[0]),
        signal_start=_close_ts(days[5]),
        signal_end_excl=_close_ts(days[13]),
        settlement_end_excl=settlement_end,
        as_of=_close_ts(days[16]),
    )


def _training_folds(days: tuple[date, ...] = _DAYS) -> tuple[TrainingFold, ...]:
    return (
        TrainingFold(
            fold="fit-gap",
            fit_start=_close_ts(days[0]),
            fit_through=_close_ts(days[13]),
            selection_through=_close_ts(days[13]),
            score_start=_close_ts(days[14]),
            score_end_excl=_close_ts(days[16]),
            as_of=_close_ts(days[16]),
        ),
        TrainingFold(
            fold="score-gap",
            fit_start=_close_ts(days[0]),
            fit_through=_close_ts(days[6]),
            selection_through=_close_ts(days[6]),
            score_start=_close_ts(days[7]),
            score_end_excl=_close_ts(days[13]),
            as_of=_close_ts(days[13]),
        ),
    )


def _observed(result) -> tuple:
    value = None if result.value is None else round(result.value, 12)
    return (
        result.reason,
        result.entry_at,
        result.exit_at,
        value,
        result.label_known_at,
    )


def _label_obs(row: dict) -> tuple:
    value = row["value"]
    return (
        row["reason"],
        row["entry_at"],
        row["exit_at"],
        None if value is None else round(value, 12),
        row["label_known_at"],
    )


def _label_row(rows: list[dict], sid: str, signal_at: str) -> dict:
    found = [
        row
        for row in rows
        if row["fold"] == _FOLD and row["sid"] == sid and row["signal_at"] == signal_at
    ]
    assert len(found) == 1
    return found[0]


def _training_obs(row: dict) -> tuple:
    value = row["value"]
    return (
        row["reason"],
        row["entry_at"],
        row["exit_at"],
        None if value is None else round(value, 12),
        row["label_known_at"],
        row["usable"],
    )


def _training_row(
    rows: list[dict], fold: str, stage: str, sid: str, signal_at: str
) -> dict:
    found = [
        row
        for row in rows
        if row["fold"] == fold
        and row["stage"] == stage
        and row["sid"] == sid
        and row["signal_at"] == signal_at
    ]
    assert len(found) == 1
    return found[0]


@pytest.mark.parametrize("forward_label", [mining_label, training_label], ids=["L2", "L3"])
def test_gap_day_planned_entry_uses_declared_sessions(forward_label):
    result = forward_label(
        "S1",
        _close_ts(_DAYS[9]),
        _bars(),
        _membership(),
        horizon=1,
        known_as_of=_close_ts(_DAYS[16]),
        sessions=_sessions(),
    )
    assert _observed(result) == (
        "MISSING_ENTRY",
        _open_ts(_DAYS[10]),
        _open_ts(_DAYS[11]),
        None,
        None,
    )


@pytest.mark.parametrize("forward_label", [mining_label, training_label], ids=["L2", "L3"])
def test_gap_day_planned_exit_uses_declared_sessions(forward_label):
    result = forward_label(
        "S1",
        _close_ts(_DAYS[8]),
        _bars(),
        _membership(),
        horizon=1,
        known_as_of=_close_ts(_DAYS[16]),
        sessions=_sessions(),
    )
    assert _observed(result) == (
        "MISSING_EXIT",
        _open_ts(_DAYS[9]),
        _open_ts(_DAYS[10]),
        None,
        None,
    )


@pytest.mark.parametrize("forward_label", [mining_label, training_label], ids=["L2", "L3"])
def test_gap_day_inside_horizon_still_counts_as_session(forward_label):
    result = forward_label(
        "S1",
        _close_ts(_DAYS[8]),
        _bars(),
        _membership(),
        horizon=2,
        known_as_of=_close_ts(_DAYS[16]),
        sessions=_sessions(),
    )
    expected_value = round(
        _open_price("S1", 11) / _open_price("S1", 9) - 1.0, 12
    )
    assert _observed(result) == (
        "OK",
        _open_ts(_DAYS[9]),
        _open_ts(_DAYS[11]),
        expected_value,
        _close_ts(_DAYS[11]),
    )


@pytest.mark.parametrize("forward_label", [mining_label, training_label], ids=["L2", "L3"])
def test_declared_empty_sessions_is_unmatured_without_bar_fallback(forward_label):
    result = forward_label(
        "S1",
        _close_ts(_DAYS[9]),
        _bars(),
        _membership(),
        horizon=1,
        known_as_of=_close_ts(_DAYS[16]),
        sessions=[],
    )
    assert _observed(result) == ("UNMATURED", None, None, None, None)


@pytest.mark.parametrize("forward_label", [mining_label, training_label], ids=["L2", "L3"])
def test_undeclared_sessions_keeps_legacy_bar_calendar(forward_label):
    result = forward_label(
        "S1",
        _close_ts(_DAYS[9]),
        _bars(),
        _membership(),
        horizon=1,
        known_as_of=_close_ts(_DAYS[16]),
        sessions=None,
    )
    expected_value = round(
        _open_price("S1", 12) / _open_price("S1", 11) - 1.0, 12
    )
    assert _observed(result) == (
        "OK",
        _close_ts(_DAYS[11]),
        _close_ts(_DAYS[12]),
        expected_value,
        _close_ts(_DAYS[12]),
    )


@pytest.mark.parametrize("forward_label", [mining_label, training_label], ids=["L2", "L3"])
def test_session_beyond_maturity_cutoff_is_ignored(forward_label):
    # Exit session day 11 is not matured at the day-10 close cutoff.
    result = forward_label(
        "S1",
        _close_ts(_DAYS[8]),
        _bars(),
        _membership(),
        horizon=2,
        known_as_of=_close_ts(_DAYS[10]),
        sessions=_sessions(),
    )
    assert _observed(result) == ("UNMATURED", None, None, None, None)


@pytest.mark.parametrize("forward_label", [mining_label, training_label], ids=["L2", "L3"])
def test_session_published_after_cutoff_is_ignored(forward_label):
    sessions = _sessions()
    for row in sessions:
        if row["bar_end"] == _close_ts(_DAYS[11]):
            row["available_at"] = f"{_DAYS[12].isoformat()}T00:00:00.000000Z"
    result = forward_label(
        "S1",
        _close_ts(_DAYS[8]),
        _bars(),
        _membership(),
        horizon=2,
        known_as_of=_close_ts(_DAYS[11]),
        sessions=sessions,
    )
    assert _observed(result) == ("UNMATURED", None, None, None, None)


@pytest.mark.parametrize("forward_label", [mining_label, training_label], ids=["L2", "L3"])
def test_late_exit_bar_row_is_unmatured_even_with_visible_sessions(forward_label):
    bars = _bars()
    for row in bars:
        if row["sid"] == "S1" and row["bar_end"] == _close_ts(_DAYS[11]):
            row["available_at"] = f"{_DAYS[12].isoformat()}T01:00:00.000000Z"
    result = forward_label(
        "S1",
        _close_ts(_DAYS[8]),
        bars,
        _membership(),
        horizon=2,
        known_as_of=_close_ts(_DAYS[11]),
        sessions=_sessions(),
    )
    assert _observed(result) == ("UNMATURED", None, None, None, None)


@pytest.mark.parametrize("forward_label", [mining_label, training_label], ids=["L2", "L3"])
def test_latest_visible_session_revision_supplies_open_at(forward_label):
    sessions = _sessions()
    exit_bar_end = _close_ts(_DAYS[11])
    sessions.append({
        "bar_end": exit_bar_end,
        "open_at": f"{_DAYS[11].isoformat()}T09:30:00.000000Z",
        "available_at": f"{_DAYS[11].isoformat()}T00:00:00.000000Z",
    })
    sessions.append({
        "bar_end": exit_bar_end,
        "open_at": f"{_DAYS[11].isoformat()}T08:00:00.000000Z",
        "available_at": "2025-06-01T00:00:00.000000Z",
    })
    result = forward_label(
        "S1",
        _close_ts(_DAYS[8]),
        _bars(),
        _membership(),
        horizon=2,
        known_as_of=_close_ts(_DAYS[16]),
        sessions=sessions,
    )
    expected_value = round(
        _open_price("S1", 11) / _open_price("S1", 9) - 1.0, 12
    )
    assert _observed(result) == (
        "OK",
        _open_ts(_DAYS[9]),
        f"{_DAYS[11].isoformat()}T09:30:00.000000Z",
        expected_value,
        _close_ts(_DAYS[11]),
    )


@pytest.fixture(scope="module")
def gap_d1(tmp_path_factory) -> Path:
    return _publish_gap_d1(tmp_path_factory.mktemp("label-calendar-d1") / "releases")


def _run_mining(d1: Path, root: Path, *, horizon: int) -> Path:
    return run_mining(
        d1,
        None,
        work_dir=root / "work",
        out_root=root / "out",
        name=f"gap_factors_h{horizon}",
        version="2025.1",
        domain=_DOMAIN,
        folds=(_mining_fold(),),
        run_id=f"label-calendar-h{horizon}",
        horizon=horizon,
        budget=1,
        seed=7,
    )


@pytest.fixture(scope="module")
def mining_h1(gap_d1, tmp_path_factory) -> Path:
    return _run_mining(gap_d1, tmp_path_factory.mktemp("mining-h1"), horizon=1)


@pytest.fixture(scope="module")
def mining_h2(gap_d1, tmp_path_factory) -> Path:
    return _run_mining(gap_d1, tmp_path_factory.mktemp("mining-h2"), horizon=2)


def test_mining_h1_gap_entry_is_missing_with_planned_sessions(mining_h1):
    rows = artifacts.read_rows(mining_h1, "label_value")
    assert all(row["signal_at"] != _close_ts(_DAYS[10]) for row in rows)
    row = _label_row(rows, "S1", _close_ts(_DAYS[9]))
    assert _label_obs(row) == (
        "MISSING_ENTRY",
        _open_ts(_DAYS[10]),
        _open_ts(_DAYS[11]),
        None,
        None,
    )


def test_mining_h1_gap_exit_is_missing_with_planned_sessions(mining_h1):
    rows = artifacts.read_rows(mining_h1, "label_value")
    row = _label_row(rows, "S1", _close_ts(_DAYS[8]))
    assert _label_obs(row) == (
        "MISSING_EXIT",
        _open_ts(_DAYS[9]),
        _open_ts(_DAYS[10]),
        None,
        None,
    )


def test_mining_h2_gap_day_counts_in_horizon(mining_h2):
    rows = artifacts.read_rows(mining_h2, "label_value")
    row = _label_row(rows, "S1", _close_ts(_DAYS[8]))
    expected_value = round(
        _open_price("S1", 11) / _open_price("S1", 9) - 1.0, 12
    )
    assert _label_obs(row) == (
        "OK",
        _open_ts(_DAYS[9]),
        _open_ts(_DAYS[11]),
        expected_value,
        _close_ts(_DAYS[11]),
    )


def test_mining_h2_gap_entry_is_missing_with_planned_sessions(mining_h2):
    rows = artifacts.read_rows(mining_h2, "label_value")
    row = _label_row(rows, "S1", _close_ts(_DAYS[9]))
    assert _label_obs(row) == (
        "MISSING_ENTRY",
        _open_ts(_DAYS[10]),
        _open_ts(_DAYS[12]),
        None,
        None,
    )


def test_mining_h2_gap_exit_is_missing_with_planned_sessions(mining_h2):
    rows = artifacts.read_rows(mining_h2, "label_value")
    row = _label_row(rows, "S1", _close_ts(_DAYS[7]))
    assert _label_obs(row) == (
        "MISSING_EXIT",
        _open_ts(_DAYS[8]),
        _open_ts(_DAYS[10]),
        None,
        None,
    )


@pytest.fixture(scope="module")
def training_release(gap_d1, tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("label-calendar-training")
    return run_training(
        gap_d1,
        None,
        work_dir=root / "work",
        out_root=root / "out",
        name="gap_models",
        version="2025.1",
        domain=_DOMAIN,
        folds=_training_folds(),
        run_id="label-calendar-training",
        horizon=2,
        budget=1,
        seed=7,
        features=["d1:close"],
    )


def test_training_fit_gap_missing_entry_uses_declared_calendar(training_release):
    rows = artifacts.read_rows(training_release, "label_value")
    row = _training_row(rows, "fit-gap", "fit", "S1", _close_ts(_DAYS[9]))
    assert _training_obs(row) == (
        "MISSING_ENTRY",
        _open_ts(_DAYS[10]),
        _open_ts(_DAYS[12]),
        None,
        None,
        0,
    )


def test_training_fit_gap_missing_exit_uses_declared_calendar(training_release):
    rows = artifacts.read_rows(training_release, "label_value")
    row = _training_row(rows, "fit-gap", "fit", "S1", _close_ts(_DAYS[7]))
    assert _training_obs(row) == (
        "MISSING_EXIT",
        _open_ts(_DAYS[8]),
        _open_ts(_DAYS[10]),
        None,
        None,
        0,
    )


def test_training_fit_gap_ok_label_counts_gap_day(training_release):
    rows = artifacts.read_rows(training_release, "label_value")
    row = _training_row(rows, "fit-gap", "fit", "S1", _close_ts(_DAYS[8]))
    expected_value = round(
        _open_price("S1", 11) / _open_price("S1", 9) - 1.0, 12
    )
    assert _training_obs(row) == (
        "OK",
        _open_ts(_DAYS[9]),
        _open_ts(_DAYS[11]),
        expected_value,
        _close_ts(_DAYS[11]),
        1,
    )


def test_training_model_state_n_train_matches_usable_fit_labels(training_release):
    labels = artifacts.read_rows(training_release, "label_value")
    states = artifacts.read_rows(training_release, "model_state")
    for fold in ("fit-gap", "score-gap"):
        fold_states = [row for row in states if row["fold"] == fold]
        assert len(fold_states) == 1
        state = fold_states[0]
        assert state["trial"] == "trial_0"
        fit_rows = [
            row
            for row in labels
            if row["fold"] == fold and row["stage"] == "fit"
        ]
        usable_count = sum(1 for row in fit_rows if row["usable"] == 1)
        assert state["n_train"] == usable_count
    gap_missing = _training_row(labels, "fit-gap", "fit", "S1", _close_ts(_DAYS[9]))
    assert gap_missing["usable"] == 0
    gap_ok = _training_row(labels, "fit-gap", "fit", "S1", _close_ts(_DAYS[8]))
    assert gap_ok["usable"] == 1


def test_training_score_gap_missing_exit_uses_declared_calendar(training_release):
    rows = artifacts.read_rows(training_release, "label_value")
    row = _training_row(rows, "score-gap", "score", "S1", _close_ts(_DAYS[7]))
    assert _training_obs(row) == (
        "MISSING_EXIT",
        _open_ts(_DAYS[8]),
        _open_ts(_DAYS[10]),
        None,
        None,
        0,
    )


def test_training_score_gap_ok_label_counts_gap_day(training_release):
    rows = artifacts.read_rows(training_release, "label_value")
    row = _training_row(rows, "score-gap", "score", "S1", _close_ts(_DAYS[8]))
    expected_value = round(
        _open_price("S1", 11) / _open_price("S1", 9) - 1.0, 12
    )
    assert _training_obs(row) == (
        "OK",
        _open_ts(_DAYS[9]),
        _open_ts(_DAYS[11]),
        expected_value,
        _close_ts(_DAYS[11]),
        1,
    )


def test_training_score_gap_missing_entry_uses_declared_calendar(training_release):
    rows = artifacts.read_rows(training_release, "label_value")
    row = _training_row(rows, "score-gap", "score", "S1", _close_ts(_DAYS[9]))
    assert _training_obs(row) == (
        "MISSING_ENTRY",
        _open_ts(_DAYS[10]),
        _open_ts(_DAYS[12]),
        None,
        None,
        0,
    )


@pytest.mark.parametrize("forward_label", [mining_label, training_label], ids=["L2", "L3"])
@pytest.mark.parametrize("defect,reason", [
    ("missing", "MISSING_FIELD"),
    ("zero_length", "INVALID_SESSION_CLOCK"),
    ("late_calendar", "INVALID_SESSION_CLOCK"),
])
def test_invalid_calendar_is_rejected(forward_label, defect, reason):
    sessions = _sessions()
    session = sessions[_GAP_INDEX]
    if defect == "missing":
        del session["open_at"]
    elif defect == "zero_length":
        session["open_at"] = session["bar_end"]
    else:
        session["available_at"] = _open_ts(_DAYS[_GAP_INDEX + 1])
    with pytest.raises(ValueError, match=f"^{reason}$"):
        forward_label(
            "S1", _close_ts(_DAYS[9]), _bars(), _membership(),
            known_as_of=_close_ts(_DAYS[16]), sessions=sessions,
        )
