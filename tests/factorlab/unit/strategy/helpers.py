"""Synthetic release builders and port stubs shared by L4 strategy unit tests."""
from __future__ import annotations

import json
from pathlib import Path

from factorlab.io import artifacts

DOMAIN = {
    "market": "US",
    "id_space": "syn.us.v1",
    "universe": "SYN",
    "calendar": "XNYS",
    "timezone": "America/New_York",
}

T0 = "2024-01-02T21:00:00.000000Z"
T1 = "2024-01-03T21:00:00.000000Z"
T2 = "2024-01-04T21:00:00.000000Z"
T3 = "2024-01-05T21:00:00.000000Z"
O0 = "2024-01-02T14:30:00.000000Z"
O1 = "2024-01-03T14:30:00.000000Z"
O2 = "2024-01-04T14:30:00.000000Z"
O3 = "2024-01-05T14:30:00.000000Z"
K0 = "2024-01-02T21:05:00.000000Z"
K1 = "2024-01-03T21:05:00.000000Z"
K2 = "2024-01-04T21:05:00.000000Z"
K3 = "2024-01-05T21:05:00.000000Z"
S0 = "2024-01-02T21:10:00.000000Z"
S1 = "2024-01-03T21:10:00.000000Z"
S2 = "2024-01-04T21:10:00.000000Z"
S3 = "2024-01-05T21:10:00.000000Z"
FIT = "2023-12-29T21:00:00.000000Z"
SEL = "2023-12-29T21:00:00.000000Z"


def _normalise(columns, rows):
    out = []
    for row in rows:
        extra = set(row) - set(columns)
        if extra:
            raise AssertionError(f"unknown columns: {sorted(extra)}")
        out.append({name: row.get(name) for name in columns})
    return out


def publish_dataset(
    root,
    bars,
    *,
    membership=None,
    name="DEMO_D",
    version="r1",
    open_at=True,
    domain=DOMAIN,
    clock=None,
    key=None,
):
    columns = {"sid": "text", "bar_end": "instant", "available_at": "instant", "open": "float64", "close": "float64"}
    if open_at:
        columns["open_at"] = "instant"
    if any("volume" in row for row in bars):
        columns["volume"] = "int64"
    rows = _normalise(columns, bars)
    if key is None:
        key = ["sid", "bar_end", "available_at"]
    tables = {
        "bars": artifacts.Table(
            columns=columns,
            key=key,
            rows=rows,
            role="bar",
            grain="security_time",
            domain=domain,
            frequency="1d",
            clock=clock if clock is not None else {"event": "bar_end", "known": "available_at"},
        )
    }
    if membership is not None:
        mcols = {"sid": "text", "start": "instant", "end_excl": "instant", "available_at": "instant"}
        tables["membership"] = artifacts.Table(
            columns=mcols,
            key=["sid", "start", "available_at"],
            rows=_normalise(mcols, membership),
            role="membership",
            grain="security_interval",
            domain=domain,
            frequency="event",
            clock={"event": "start", "known": "available_at"},
        )
    return artifacts.publish(root, kind="dataset", name=name, version=version, tables=tables)


def publish_factor(
    root,
    values,
    *,
    dataset_path=None,
    name="DEMO_F",
    version="r1",
    domain=DOMAIN,
    clock=None,
):
    columns = {"sid": "text", "signal_at": "instant", "available_at": "instant", "name": "text", "value": "float64"}
    rows = _normalise(columns, values)
    table = artifacts.Table(
        columns=columns,
        key=["sid", "name", "signal_at", "available_at"],
        rows=rows,
        role="factor_value",
        grain="security_time",
        domain=domain,
        frequency="1d",
        clock=clock if clock is not None else {"event": "signal_at", "known": "available_at"},
    )
    inputs = [artifacts.reference(dataset_path, "dataset")] if dataset_path is not None else []
    return artifacts.publish(root, kind="factor", name=name, version=version, tables={"factor_value": table}, inputs=inputs)


def publish_model(
    root,
    predictions,
    *,
    dataset_path=None,
    factor_path=None,
    name="DEMO_M",
    version="r1",
    domain=DOMAIN,
    with_model=True,
    clock=None,
):
    columns = {
        "sid": "text",
        "signal_at": "instant",
        "available_at": "instant",
        "score": "float64",
        "fold": "text",
        "fit_through": "instant",
        "selection_through": "instant",
        "is_oos": "int64",
        "output": "text",
    }
    if with_model:
        columns["model"] = "text"
    rows = _normalise(columns, predictions)
    key = ["sid", "signal_at", "available_at"] + (["model"] if with_model else [])
    table = artifacts.Table(
        columns=columns,
        key=key,
        rows=rows,
        role="prediction",
        grain="security_time",
        domain=domain,
        frequency="1d",
        clock=clock if clock is not None else {"event": "signal_at", "known": "available_at"},
    )
    inputs = []
    if dataset_path is not None:
        inputs.append(artifacts.reference(dataset_path, "dataset"))
    if factor_path is not None:
        inputs.append(artifacts.reference(factor_path, "factor"))
    return artifacts.publish(root, kind="model", name=name, version=version, tables={"prediction": table}, inputs=inputs)


class FakeSlices:
    """In-memory port stub with the frozen factorlab.io.slices surface."""

    def __init__(self):
        self.calls = []

    def materialize(
        self,
        source,
        table,
        dest,
        *,
        layer,
        run,
        fold,
        purpose,
        start,
        end_excl,
        as_of,
        columns,
        time_col,
        known_col="available_at",
        key=None,
        interval_end_col=None,
        expected_sha=None,
    ):
        artifacts.describe(source, expected_sha=expected_sha)
        rows = artifacts.read_rows(source, table, columns=list(columns))
        selected = []
        for row in rows:
            event = row[time_col]
            known = row.get(known_col)
            overlaps = event is not None and event < end_excl
            if interval_end_col is not None:
                end = row.get(interval_end_col)
                overlaps = overlaps and (end is None or end > start)
            else:
                overlaps = overlaps and event >= start
            if overlaps and (known is None or known <= as_of):
                selected.append(row)
        directory = Path(dest)
        directory.mkdir(parents=True, exist_ok=True)
        manifest = directory / "slice.json"
        manifest.write_text(
            json.dumps(
                {
                    "layer": layer,
                    "run": run,
                    "fold": fold,
                    "purpose": purpose,
                    "table": table,
                    "rows": selected,
                }
            ),
            encoding="utf-8",
        )
        self.calls.append(
            {
                "source": str(source),
                "table": table,
                "fold": fold,
                "purpose": purpose,
                "start": start,
                "end_excl": end_excl,
                "as_of": as_of,
                "columns": list(columns),
                "time_col": time_col,
                "key": key,
                "interval_end_col": interval_end_col,
                "expected_sha": expected_sha,
            }
        )
        return manifest

    def read_slice(self, manifest, *, layer, run, fold, purpose, consumer, expected_digest):
        assert consumer == "research" and expected_digest == Path(manifest).parent.name
        data = json.loads(Path(manifest).read_text(encoding="utf-8"))
        actual = (data["layer"], data["run"], data["fold"], data["purpose"])
        if actual != (layer, run, fold, purpose):
            raise ValueError("SLICE_MISMATCH")
        return data["rows"]


def bar(sid, bar_end, available_at, open_, close, *, open_at=None, volume=1000):
    row = {"sid": sid, "bar_end": bar_end, "available_at": available_at, "open": open_, "close": close, "volume": volume}
    if open_at is not None:
        row["open_at"] = open_at
    return row


def prediction(
    sid,
    signal_at,
    available_at,
    score,
    *,
    model="linear_rank",
    fold="m_fold0",
    fit_through=FIT,
    selection_through=SEL,
    is_oos=1,
    output="security_score",
):
    return {
        "sid": sid,
        "model": model,
        "output": output,
        "signal_at": signal_at,
        "available_at": available_at,
        "score": score,
        "fold": fold,
        "fit_through": fit_through,
        "selection_through": selection_through,
        "is_oos": is_oos,
    }


def factor_value(sid, signal_at, available_at, name, value):
    return {"sid": sid, "signal_at": signal_at, "available_at": available_at, "name": name, "value": value}
