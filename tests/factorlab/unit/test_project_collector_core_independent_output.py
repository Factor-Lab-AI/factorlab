import io

from factorlab.production.collectors import output
from factorlab.production.collectors.schema import CollectorError

SPEC = dict(
    columns=[
        dict(name="id", type="INTEGER"),
        dict(name="d", type="TEXT"),
        dict(name="v", type="REAL"),
        dict(name="note", type="TEXT"),
    ],
    keys=["id"],
    time_column="d",
    expected_rows=None,
)
ROW = dict(id=1, d="2026-02-08", v=1, note=None)
EARLY = dict(ROW, id=2, d="2026-01-01", v=1.5)


def test_records():
    stream = io.BytesIO()
    expected = b'[{"d":"2026-02-08","id":1,"note":null,"v":1}]'
    assert (
        hasattr(output, "validate")
        and output.validate(SPEC, [ROW], stream=stream)
        and stream.getvalue() == expected
    )


def test_range():
    assert output.validate(SPEC, [ROW, EARLY]) == ("2026-01-01", "2026-02-08")


def result(rows, spec=SPEC):
    try:
        return output.validate(spec, rows)
    except CollectorError as exc:
        return str(exc)
    except (TypeError, ValueError, KeyError, OverflowError) as exc:
        return type(exc).__name__


def test_no_time():
    assert result([dict(ROW, id=2**63 - 1, d=None)], dict(SPEC, time_column=None)) == (None, None)


def test_empty():
    assert result([]) == "INVALID_OUTPUT"
    assert result([], dict(SPEC, expected_rows=1)) == "INCOMPLETE_OUTPUT"


def test_limit():
    assert result([ROW] * 100001) == "INVALID_OUTPUT"


def test_declared():
    assert result([ROW], dict(SPEC, expected_rows=2)) == "INCOMPLETE_OUTPUT"


def test_shape():
    class Alias(str):
        pass

    bad = [1, dict(ROW, x=0), {"d": "2026-02-08"}, {Alias(k): v for k, v in ROW.items()}]
    assert [result([r]) for r in bad] == ["INVALID_OUTPUT"] * 4


def test_duplicate():
    assert result([ROW, dict(EARLY, id=1)]) == "INVALID_OUTPUT"


def test_required():
    bad = [
        result([dict(ROW, id=None)]),
        result([dict(ROW, d=None)]),
        result([dict(ROW, note="")], dict(SPEC, keys=["note"])),
    ]
    assert bad == ["INVALID_OUTPUT"] * 3


def test_integer():
    assert [result([dict(ROW, id=x)]) for x in [True, 1.0, -(2**63) - 1, 2**63]] == [
        "INVALID_OUTPUT"
    ] * 4


def test_real():
    assert [result([dict(ROW, v=x)]) for x in [True, "1", float("inf"), float("nan")]] == [
        "INVALID_OUTPUT"
    ] * 4


def test_precision():
    bad = [2**53 + 1, -(2**53 + 1), 2**54 + 2, 2**63 - 1, 2**1024]
    assert [result([dict(ROW, v=x)]) for x in bad] == ["INVALID_OUTPUT"] * len(bad)


def test_sqlite_real():
    import sqlite3
    from contextlib import closing

    values = [2**53 + 2, 2**63, ((1 << 53) - 1) << 971]
    rows = [dict(ROW, id=i, v=v) for i, v in enumerate(values)]
    output.validate(SPEC, rows)
    with closing(sqlite3.connect(":memory:")) as db:
        try:
            got = [db.execute("select cast(? as real)", (r["v"],)).fetchone()[0] for r in rows]
        except OverflowError:
            got = "unrepresentable"
    assert got == values


def test_text():
    assert [result([dict(ROW, note=x)]) for x in [0, "a\0b", "界" * 1366, "\ud800"]] == [
        "INVALID_OUTPUT"
    ] * 4


def test_calendar():
    bad = ["2026-02-30", "20260102", "2025-01-01T23:61:00Z", "2026-02-08T00:00:00+00:00"]
    assert [result([dict(ROW, d=x)]) for x in bad] == ["INVALID_OUTPUT"] * len(bad)


def test_uniform():
    assert result([ROW, dict(EARLY, d="2026-01-01T00:00:00Z")]) == "INVALID_OUTPUT"


def test_utc():
    a, b = "2026-02-08T12:00:00Z", "2026-02-08T12:00:00.0000001Z"
    assert result([dict(ROW, d=b), dict(EARLY, d=a)]) == (a, b)


def test_payload():
    rows = [dict(ROW, id=i, note="x" * 4096) for i in range(8192)]
    assert result(rows) == "INVALID_OUTPUT"


def test_precedence():
    assert result([dict(ROW, v=True)], dict(SPEC, expected_rows=2)) == "INVALID_OUTPUT"


def test_strict_text():
    called = []

    class Sneaky(str):
        def strip(self):
            called.append("strip")
            return super().strip()

    assert result([dict(ROW, d=Sneaky(ROW["d"]))]) == "INVALID_OUTPUT" and not called
