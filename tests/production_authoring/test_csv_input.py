"""Unit tests for the strict L1 authoring CSV input reader."""
from __future__ import annotations

import csv
import io
import re
from types import MappingProxyType

import pytest

from factorlab.production.authoring.csv_input import (
    ALLOWED_FILES,
    COLUMNS,
    OPTIONAL_FILES,
    REQUIRED_FILES,
    parse_csv_inputs,
)

INVALID_MESSAGE = re.compile(
    r"PRODUCTION_INPUT_INVALID"
    r"(?:: (?:sessions|membership|bars|reports)\.csv"
    r"(?: line [1-9][0-9]*)?"
    r"(?: column [a-z_]+)?)?"
)

HEADERS = {
    "sessions.csv": ["open_at", "bar_end", "available_at"],
    "membership.csv": ["sid", "start", "end_excl", "available_at"],
    "bars.csv": [
        "sid", "bar_end", "available_at", "open_at", "open_available_at",
        "open", "close", "volume", "execution_open", "split_ratio",
    ],
    "reports.csv": ["sid", "period_end", "available_at", "net_profit"],
}

ROWS = {
    "sessions.csv": [
        ["2025-01-06T09:00:00Z", "2025-01-06T16:00:00Z", "2025-01-05T00:00:00Z"],
    ],
    "membership.csv": [
        ["001", "2025-01-06T00:00:00Z", "", "2025-01-05T00:00:00Z"],
    ],
    "bars.csv": [
        [
            "001", "2025-01-06T16:00:00Z", "2025-01-06T16:03:00Z",
            "2025-01-06T09:00:00Z", "2025-01-06T09:00:00Z",
            "40", "41.2", "1650", "40", "1",
        ],
    ],
    "reports.csv": [
        ["001", "2024-12-31T00:00:00Z", "2025-02-03T11:30:00Z", "-4500.0"],
    ],
}

EXPECTED_SESSIONS = [
    {
        "open_at": "2025-01-06T09:00:00.000000Z",
        "bar_end": "2025-01-06T16:00:00.000000Z",
        "available_at": "2025-01-05T00:00:00.000000Z",
    }
]
EXPECTED_MEMBERSHIP = [
    {
        "sid": "001",
        "start": "2025-01-06T00:00:00.000000Z",
        "end_excl": None,
        "available_at": "2025-01-05T00:00:00.000000Z",
    }
]
EXPECTED_BARS = [
    {
        "sid": "001",
        "bar_end": "2025-01-06T16:00:00.000000Z",
        "available_at": "2025-01-06T16:03:00.000000Z",
        "open_at": "2025-01-06T09:00:00.000000Z",
        "open_available_at": "2025-01-06T09:00:00.000000Z",
        "open": 40.0,
        "close": 41.2,
        "volume": 1650,
        "execution_open": 40.0,
        "split_ratio": 1.0,
    }
]
EXPECTED_REPORTS = [
    {
        "sid": "001",
        "period_end": "2024-12-31T00:00:00.000000Z",
        "available_at": "2025-02-03T11:30:00.000000Z",
        "net_profit": -4500.0,
    }
]


def csv_text(
    header: list[str], rows: list[list[str]], *, bom: bool = False, newline: str = "\n"
) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator=newline)
    writer.writerow(header)
    for row in rows:
        writer.writerow(row)
    text = buffer.getvalue()
    return "\ufeff" + text if bom else text


def base_files(*, reports: bool = False) -> dict[str, str]:
    files = {
        "sessions.csv": csv_text(HEADERS["sessions.csv"], ROWS["sessions.csv"]),
        "membership.csv": csv_text(HEADERS["membership.csv"], ROWS["membership.csv"]),
        "bars.csv": csv_text(HEADERS["bars.csv"], ROWS["bars.csv"]),
    }
    if reports:
        files["reports.csv"] = csv_text(
            HEADERS["reports.csv"], ROWS["reports.csv"]
        )
    return files


def set_cell(
    files: dict[str, str],
    table: str,
    column: str,
    value: str,
    *,
    row_index: int = 0,
    extra_rows: list[list[str]] | None = None,
) -> dict[str, str]:
    header = list(HEADERS[table])
    rows = [list(row) for row in ROWS[table]]
    if extra_rows:
        rows.extend([list(row) for row in extra_rows])
    rows[row_index][header.index(column)] = value
    files[table] = csv_text(header, rows)
    return files


def invalid_message(call) -> str:
    try:
        call()
    except ValueError as error:
        message = str(error)
        assert message.startswith("PRODUCTION_INPUT_INVALID")
        assert INVALID_MESSAGE.fullmatch(message), message
        return message
    raise AssertionError("expected ValueError(PRODUCTION_INPUT_INVALID)")


def raised_message(call) -> str | None:
    try:
        call()
    except ValueError as error:
        return str(error)
    return None


def test_constants_are_preserved() -> None:
    assert REQUIRED_FILES == ("sessions.csv", "membership.csv", "bars.csv")
    assert OPTIONAL_FILES == ("reports.csv",)
    assert ALLOWED_FILES == REQUIRED_FILES + OPTIONAL_FILES
    assert set(COLUMNS) == {"sessions", "membership", "bars", "reports"}
    result = parse_csv_inputs(base_files())
    assert result["sessions"] == EXPECTED_SESSIONS


def test_parses_required_tables_and_preserves_types() -> None:
    result = parse_csv_inputs(base_files())
    assert list(result) == ["sessions", "membership", "bars", "reports"]
    assert result["sessions"] == EXPECTED_SESSIONS
    assert result["membership"] == EXPECTED_MEMBERSHIP
    assert result["bars"] == EXPECTED_BARS
    assert result["reports"] is None
    bar = result["bars"][0]
    assert isinstance(bar["sid"], str)
    assert isinstance(bar["volume"], int) and not isinstance(bar["volume"], bool)
    assert isinstance(bar["open"], float)
    assert isinstance(bar["close"], float)
    assert isinstance(bar["execution_open"], float)
    assert isinstance(bar["split_ratio"], float)


def test_parses_optional_reports_when_present() -> None:
    result = parse_csv_inputs(base_files(reports=True))
    assert result["reports"] == EXPECTED_REPORTS
    assert result["sessions"] == EXPECTED_SESSIONS
    assert result["bars"] == EXPECTED_BARS


def test_bom_shuffled_headers_crlf_and_utc_normalization() -> None:
    sessions_header = ["available_at", "bar_end", "open_at"]
    sessions_rows = [
        [
            "2025-01-04T19:00:00-05:00",
            "2025-01-06T16:00:00+00:00",
            "2025-01-06T17:00:00+08:00",
        ]
    ]
    membership_header = ["available_at", "end_excl", "sid", "start"]
    membership_rows = [
        ["2025-01-05T00:00:00Z", "", "0007", "2025-01-06T00:00:00.123456Z"]
    ]
    bars_header = list(reversed(HEADERS["bars.csv"]))
    bars_rows = [
        [
            "1e0", "5.", "000123", "", ".5", "2025-01-06T17:00:00+08:00",
            "2025-01-06T09:00:00Z", "2025-01-06T16:00:00Z",
            "2025-01-06T16:00:00Z", "0042",
        ]
    ]
    reports_header = ["net_profit", "available_at", "period_end", "sid"]
    reports_rows = [["-4500.0", "2025-02-03T11:30:00Z", "2024-12-31T00:00:00Z", "001"]]
    files = {
        "sessions.csv": csv_text(
            sessions_header, sessions_rows, bom=True, newline="\r\n"
        ),
        "membership.csv": csv_text(
            membership_header, membership_rows, bom=True, newline="\r\n"
        ),
        "bars.csv": csv_text(bars_header, bars_rows, bom=True, newline="\r\n"),
        "reports.csv": csv_text(
            reports_header, reports_rows, bom=True, newline="\r\n"
        ),
    }
    result = parse_csv_inputs(files)
    assert result["sessions"] == EXPECTED_SESSIONS
    assert result["membership"][0]["sid"] == "0007"
    assert result["membership"][0]["start"] == "2025-01-06T00:00:00.123456Z"
    assert result["membership"][0]["end_excl"] is None
    assert result["bars"] == [
        {
            "sid": "0042",
            "bar_end": "2025-01-06T16:00:00.000000Z",
            "available_at": "2025-01-06T16:00:00.000000Z",
            "open_at": "2025-01-06T09:00:00.000000Z",
            "open_available_at": "2025-01-06T09:00:00.000000Z",
            "open": 0.5,
            "close": None,
            "volume": 123,
            "execution_open": 5.0,
            "split_ratio": 1.0,
        }
    ]
    assert result["reports"] == EXPECTED_REPORTS


def test_quoted_fields_with_commas_and_escaped_quotes() -> None:
    rows = [
        list(ROWS["bars.csv"][0]),
        list(ROWS["bars.csv"][0]),
    ]
    rows[0][0] = "00,1"
    rows[1][0] = 'A"B'
    files = base_files()
    files["bars.csv"] = csv_text(HEADERS["bars.csv"], rows)
    result = parse_csv_inputs(files)
    assert [row["sid"] for row in result["bars"]] == ["00,1", 'A"B']
    assert result["bars"][1]["volume"] == 1650


def test_empty_close_end_excl_and_numeric_boundaries() -> None:
    membership_rows = [
        list(ROWS["membership.csv"][0]),
        ["002", "2025-01-06T00:00:00Z", "2025-02-01T00:00:00+01:00", "2025-01-05T00:00:00Z"],
    ]
    bars_rows = [
        list(ROWS["bars.csv"][0]),
        list(ROWS["bars.csv"][0]),
        list(ROWS["bars.csv"][0]),
    ]
    bars_rows[0][6] = ""
    bars_rows[0][7] = "0"
    bars_rows[1][5] = ".5"
    bars_rows[1][6] = "1e2"
    bars_rows[1][7] = "9223372036854775807"
    bars_rows[1][8] = "+5."
    bars_rows[1][9] = "2E-1"
    bars_rows[2][7] = "000001"
    reports_rows = [
        ["001", "2024-12-31T00:00:00Z", "2025-02-03T11:30:00Z", value]
        for value in ["-4500.0", "0", "+12.5", ".5", "5.", "1e3", "-0.0", "-0"]
    ]
    files = base_files(reports=True)
    files["membership.csv"] = csv_text(HEADERS["membership.csv"], membership_rows)
    files["bars.csv"] = csv_text(HEADERS["bars.csv"], bars_rows)
    files["reports.csv"] = csv_text(HEADERS["reports.csv"], reports_rows)
    result = parse_csv_inputs(files)
    assert result["membership"][0]["end_excl"] is None
    assert result["membership"][1]["end_excl"] == "2025-01-31T23:00:00.000000Z"
    assert result["bars"][0]["close"] is None
    assert result["bars"][0]["volume"] == 0
    assert result["bars"][1]["open"] == 0.5
    assert result["bars"][1]["close"] == 100.0
    assert result["bars"][1]["volume"] == 9223372036854775807
    assert result["bars"][1]["execution_open"] == 5.0
    assert result["bars"][1]["split_ratio"] == 0.2
    assert result["bars"][2]["volume"] == 1
    assert [row["net_profit"] for row in result["reports"]] == [
        -4500.0, 0.0, 12.5, 0.5, 5.0, 1000.0, 0.0, 0.0
    ]


def test_rename_maps_headers_before_validation() -> None:
    sessions_header = ["day_open", "day_end", "known"]
    files = base_files()
    files["sessions.csv"] = csv_text(sessions_header, ROWS["sessions.csv"])
    result = parse_csv_inputs(
        files,
        {"day_open": "open_at", "day_end": "bar_end", "known": "available_at"},
    )
    assert result["sessions"] == EXPECTED_SESSIONS
    assert result["bars"] == EXPECTED_BARS
    assert parse_csv_inputs(base_files(), {}) == parse_csv_inputs(base_files(), None)
    assert parse_csv_inputs(base_files(), {"sid": "sid"})["bars"] == EXPECTED_BARS
    padded = base_files()
    padded_header = [" open_at", "bar_end", "available_at"]
    padded["sessions.csv"] = csv_text(padded_header, ROWS["sessions.csv"])
    assert parse_csv_inputs(padded, {" open_at": "open_at"})["sessions"] == EXPECTED_SESSIONS


def test_rename_key_only_in_optional_reports() -> None:
    files = base_files(reports=True)
    reports_header = ["ticker", "period_end", "available_at", "net_profit"]
    files["reports.csv"] = csv_text(reports_header, ROWS["reports.csv"])
    result = parse_csv_inputs(files, {"ticker": "sid"})
    assert result["reports"] == EXPECTED_REPORTS
    assert result["sessions"] == EXPECTED_SESSIONS


def test_shared_rename_key_valid_in_multiple_tables() -> None:
    files = base_files()
    sessions_header = ["open_at", "bar_end", "avail"]
    membership_header = ["sid", "start", "end_excl", "avail"]
    files["sessions.csv"] = csv_text(sessions_header, ROWS["sessions.csv"])
    files["membership.csv"] = csv_text(membership_header, ROWS["membership.csv"])
    result = parse_csv_inputs(files, {"avail": "available_at"})
    assert result["sessions"] == EXPECTED_SESSIONS
    assert result["membership"] == EXPECTED_MEMBERSHIP
    assert result["bars"] == EXPECTED_BARS


def test_rename_rejects_unused_key() -> None:
    message = invalid_message(
        lambda: parse_csv_inputs(base_files(), {"missing_col": "sid"})
    )
    assert message == "PRODUCTION_INPUT_INVALID"


@pytest.mark.parametrize(
    "rename",
    [
        ["ticker", "sid"],
        "ticker=sid",
        42,
        {1: "sid"},
        {"ticker": 1},
        {"": "sid"},
        {"ticker": ""},
        {"ticker": "not_a_column"},
        {"ticker": "SENTINEL_TARGET"},
    ],
)
def test_rename_invalid_definition(rename) -> None:
    files = base_files()
    message = invalid_message(lambda: parse_csv_inputs(files, rename))
    assert message == "PRODUCTION_INPUT_INVALID"
    assert "SENTINEL" not in message


def test_rename_duplicate_after_mapping_rejected() -> None:
    files = base_files()
    header = HEADERS["bars.csv"] + ["ticker"]
    files["bars.csv"] = csv_text(header, [ROWS["bars.csv"][0] + ["001"]])
    message = invalid_message(
        lambda: parse_csv_inputs(files, {"ticker": "sid"})
    )
    assert message == "PRODUCTION_INPUT_INVALID: bars.csv line 1"


def test_rename_cross_table_conflict_rejected() -> None:
    files = base_files()
    sessions_header = ["open_at", "bar_end", "ts"]
    files["sessions.csv"] = csv_text(sessions_header, ROWS["sessions.csv"])
    bars_header = HEADERS["bars.csv"] + ["ts"]
    files["bars.csv"] = csv_text(bars_header, [ROWS["bars.csv"][0] + ["2025-01-06T16:03:00Z"]])
    message = invalid_message(lambda: parse_csv_inputs(files, {"ts": "available_at"}))
    assert message == "PRODUCTION_INPUT_INVALID: bars.csv line 1"


def test_rename_target_must_fit_each_table() -> None:
    files = base_files()
    header = HEADERS["bars.csv"][:-1] + ["ticker"]
    files["bars.csv"] = csv_text(header, [ROWS["bars.csv"][0][:-1] + ["001"]])
    message = invalid_message(
        lambda: parse_csv_inputs(files, {"ticker": "net_profit"})
    )
    assert message == "PRODUCTION_INPUT_INVALID: bars.csv line 1"


@pytest.mark.parametrize("missing", REQUIRED_FILES)
def test_missing_required_table_exact_message(missing: str) -> None:
    files = base_files()
    del files[missing]
    assert raised_message(lambda: parse_csv_inputs(files)) == "PRODUCTION_FILES_REQUIRED"


def test_missing_required_table_with_optional_or_empty_mapping() -> None:
    assert raised_message(lambda: parse_csv_inputs({})) == "PRODUCTION_FILES_REQUIRED"
    only_reports = {"reports.csv": csv_text(HEADERS["reports.csv"], ROWS["reports.csv"])}
    assert raised_message(lambda: parse_csv_inputs(only_reports)) == "PRODUCTION_FILES_REQUIRED"


@pytest.mark.parametrize(
    "files",
    [None, [], ("sessions.csv",), "sessions.csv", 7, set()],
)
def test_files_must_be_mapping(files) -> None:
    message = invalid_message(lambda: parse_csv_inputs(files))
    assert message == "PRODUCTION_INPUT_INVALID"


@pytest.mark.parametrize(
    "bad_name",
    [
        "SENTINEL.csv",
        "../SENTINEL.csv",
        "sub/SENTINEL.csv",
        "sub\\SENTINEL.csv",
        "./sessions.csv",
        "SESSIONS.CSV",
        "sessions.SENTINEL.csv",
        " bars.csv",
        "bars.csv ",
        "",
        "bars.csv\x00SENTINEL",
    ],
)
def test_invalid_file_keys_do_not_echo(bad_name: str) -> None:
    files = base_files()
    files[bad_name] = "x"
    message = invalid_message(lambda: parse_csv_inputs(files))
    assert message == "PRODUCTION_INPUT_INVALID"
    assert "SENTINEL" not in message


def test_non_string_file_key_rejected() -> None:
    files: dict = base_files()
    files[1] = "x"
    message = invalid_message(lambda: parse_csv_inputs(files))
    assert message == "PRODUCTION_INPUT_INVALID"


@pytest.mark.parametrize("bad_value", [None, 123, b"bytes", ["csv"], {"a": "b"}])
def test_non_string_file_value_rejected(bad_value) -> None:
    files = base_files()
    files["bars.csv"] = bad_value
    message = invalid_message(lambda: parse_csv_inputs(files))
    assert message == "PRODUCTION_INPUT_INVALID"


def test_nul_in_file_value_rejected_without_echo() -> None:
    files = base_files(reports=True)
    files["bars.csv"] = files["bars.csv"].replace("1650", "1650\x00SENTINEL_NUL")
    message = invalid_message(lambda: parse_csv_inputs(files))
    assert message == "PRODUCTION_INPUT_INVALID"
    assert "SENTINEL" not in message
    files = base_files(reports=True)
    files["reports.csv"] = files["reports.csv"] + "\x00SENTINEL_NUL"
    assert invalid_message(lambda: parse_csv_inputs(files)) == "PRODUCTION_INPUT_INVALID"


@pytest.mark.parametrize(
    "content",
    ["", "\ufeff", "   \n\t\n", "\ufeff  \n"],
)
def test_empty_and_whitespace_files_rejected(content: str) -> None:
    for table in ALLOWED_FILES:
        files = base_files(reports=True)
        files[table] = content
        message = invalid_message(lambda: parse_csv_inputs(files))
        assert message == f"PRODUCTION_INPUT_INVALID: {table} line 1"


@pytest.mark.parametrize(
    "content_kind", ["header_newline", "header_no_newline"]
)
def test_header_only_files_rejected(content_kind: str) -> None:
    for table in ALLOWED_FILES:
        header = HEADERS[table]
        content = ",".join(header) + ("\n" if content_kind == "header_newline" else "")
        files = base_files(reports=True)
        files[table] = content
        message = invalid_message(lambda: parse_csv_inputs(files))
        assert message == f"PRODUCTION_INPUT_INVALID: {table} line 1"


@pytest.mark.parametrize(
    ("table", "header"),
    [
        ("sessions.csv", ["open_at", "bar_end", "available_at", "open_at"]),
        ("sessions.csv", ["open_at", "open_at", "available_at"]),
        ("sessions.csv", ["open_at", "bar_end", "SENTINEL_UNKNOWN"]),
        ("sessions.csv", ["open_at", "bar_end"]),
        ("sessions.csv", ["open_at", "", "available_at"]),
        ("membership.csv", ["sid", "start", "end_excl", "SENTINEL_UNKNOWN"]),
        ("bars.csv", ["sid", "bar_end", "\ufeffavailable_at"]),
        ("reports.csv", ["sid", "period_end", "available_at", "net_profit", "net_profit"]),
    ],
)
def test_header_errors(table: str, header: list[str]) -> None:
    files = base_files(reports=True)
    files[table] = csv_text(header, [["x"] * len(header)])
    message = invalid_message(lambda: parse_csv_inputs(files))
    assert message == f"PRODUCTION_INPUT_INVALID: {table} line 1"
    assert "SENTINEL" not in message


def test_unknown_header_with_rename_still_rejected() -> None:
    files = base_files()
    header = ["open_at", "bar_end", "SENTINEL_UNKNOWN"]
    files["sessions.csv"] = csv_text(header, ROWS["sessions.csv"])
    files["membership.csv"] = csv_text(
        ["sid", "start", "end_excl", "SENTINEL_UNKNOWN"],
        [["001", "2025-01-06T00:00:00Z", "", "2025-01-05T00:00:00Z"]],
    )
    message = invalid_message(
        lambda: parse_csv_inputs(files, {"SENTINEL_UNKNOWN": "sid"})
    )
    assert message == "PRODUCTION_INPUT_INVALID: sessions.csv line 1"
    assert "SENTINEL" not in message


def test_row_width_and_blank_line_errors() -> None:
    files = base_files()
    files["bars.csv"] = csv_text(HEADERS["bars.csv"], [ROWS["bars.csv"][0][:-1]])
    assert invalid_message(lambda: parse_csv_inputs(files)) == (
        "PRODUCTION_INPUT_INVALID: bars.csv line 2"
    )
    files = base_files()
    files["bars.csv"] = csv_text(HEADERS["bars.csv"], [ROWS["bars.csv"][0] + ["extra"]])
    assert invalid_message(lambda: parse_csv_inputs(files)) == (
        "PRODUCTION_INPUT_INVALID: bars.csv line 2"
    )
    row_line = csv_text(HEADERS["bars.csv"], ROWS["bars.csv"]).splitlines()
    raw = "\n".join([row_line[0], row_line[1], "", row_line[1]]) + "\n"
    files["bars.csv"] = raw
    assert invalid_message(lambda: parse_csv_inputs(files)) == (
        "PRODUCTION_INPUT_INVALID: bars.csv line 3"
    )


def test_multiline_quoted_row_reports_row_start_line() -> None:
    files = base_files()
    files["membership.csv"] = (
        "sid,start,end_excl,available_at\n"
        '"00\n1",2025-01-06T00:00:00Z,,2025-01-05T00:00:00Z\n'
    )
    message = invalid_message(lambda: parse_csv_inputs(files))
    assert message == "PRODUCTION_INPUT_INVALID: membership.csv line 2 column sid"


@pytest.mark.parametrize(
    "raw",
    [
        # Unterminated quote in a data row.
        "sid,start,end_excl,available_at\n"
        '"001,2025-01-06T00:00:00Z,,2025-01-05T00:00:00Z\n',
        # Characters after a closing quote.
        'sid,start,end_excl,available_at\n"001"x,2025-01-06T00:00:00Z,,2025-01-05T00:00:00Z\n',
        # Stray quote inside an unquoted field.
        'sid,start,end_excl,available_at\n00"1,2025-01-06T00:00:00Z,,2025-01-05T00:00:00Z\n',
        # Malformed quoting in the header.
        'sid"x,start,end_excl,available_at\n001,2025-01-06T00:00:00Z,,2025-01-05T00:00:00Z\n',
        # Unterminated quote in the header.
        '"sid,start,end_excl,available_at\n001,2025-01-06T00:00:00Z,,2025-01-05T00:00:00Z\n',
    ],
)
def test_malformed_quotes_rejected(raw: str) -> None:
    files = base_files()
    files["membership.csv"] = raw
    message = invalid_message(lambda: parse_csv_inputs(files))
    assert message.startswith("PRODUCTION_INPUT_INVALID: membership.csv line ")


@pytest.mark.parametrize(
    ("table", "column"),
    [
        ("sessions.csv", "open_at"),
        ("sessions.csv", "bar_end"),
        ("sessions.csv", "available_at"),
        ("membership.csv", "start"),
        ("membership.csv", "available_at"),
        ("bars.csv", "bar_end"),
        ("bars.csv", "available_at"),
        ("bars.csv", "open_at"),
        ("bars.csv", "open_available_at"),
        ("reports.csv", "period_end"),
        ("reports.csv", "available_at"),
    ],
)
def test_instant_columns_rejected(table: str, column: str) -> None:
    bad_values = [
        "",
        " ",
        "2025-01-06T09:00:00",
        "2025-01-06",
        "not-a-time",
        "2025-02-30T00:00:00Z",
        "2025-01-06T09:00:00z",
        "2025-13-01T00:00:00Z",
        "SENTINEL_TIME",
    ]
    for value in bad_values:
        files = base_files(reports=True)
        set_cell(files, table, column, value)
        message = invalid_message(lambda: parse_csv_inputs(files))
        assert message == f"PRODUCTION_INPUT_INVALID: {table} line 2 column {column}"
        assert "SENTINEL" not in message


def test_end_excl_allows_empty_but_rejects_bad_instants() -> None:
    for value in [" ", "2025-01-06T00:00:00", "not-a-time", "2025-02-30T00:00:00Z", "SENTINEL_END"]:
        files = base_files()
        set_cell(files, "membership.csv", "end_excl", value)
        message = invalid_message(lambda: parse_csv_inputs(files))
        assert message == "PRODUCTION_INPUT_INVALID: membership.csv line 2 column end_excl"
        assert "SENTINEL" not in message
    files = base_files()
    set_cell(files, "membership.csv", "end_excl", "")
    assert parse_csv_inputs(files)["membership"] == EXPECTED_MEMBERSHIP


@pytest.mark.parametrize("table", ["membership.csv", "bars.csv", "reports.csv"])
def test_sid_validation_and_preservation(table: str) -> None:
    bad_values = ["", "   ", "\t", "00\x01", "00\x7f", "00\x1f", "SENTINEL_SID\x01", "\n"]
    for value in bad_values:
        files = base_files(reports=True)
        set_cell(files, table, "sid", value)
        message = invalid_message(lambda: parse_csv_inputs(files))
        assert message == f"PRODUCTION_INPUT_INVALID: {table} line 2 column sid"
        assert "SENTINEL" not in message
    for value in ["0001", " 001 ", "A B"]:
        files = base_files(reports=True)
        set_cell(files, table, "sid", value)
        result = parse_csv_inputs(files)
        key = table[:-4]
        assert result[key][0]["sid"] == value


def test_volume_rejections() -> None:
    bad_values = [
        "-1", "+1", "1.0", "1e3", " 1", "1 ", "", "NaN", "nan", "abc",
        "1_000", "12,3", "9223372036854775808", "9" * 25, "999999999999999999999",
        "١٢", "0x10",
    ]
    for value in bad_values:
        files = base_files()
        set_cell(files, "bars.csv", "volume", value)
        message = invalid_message(lambda: parse_csv_inputs(files))
        assert message == "PRODUCTION_INPUT_INVALID: bars.csv line 2 column volume"
        if value:
            assert value not in message


@pytest.mark.parametrize("column", ["open", "close", "execution_open", "split_ratio"])
def test_price_and_split_ratio_rejections(column: str) -> None:
    bad_values = [
        "0", "0.0", "-1", "-0.0", "nan", "NaN", "inf", "-inf",
        "Infinity", "1e999", "-1e999", " 1", "1 ", "1_0", "1,0", "abc",
        "0x10", "1..2", ".", "+", "-", "1e", "1e+", "SENTINEL_NUM",
    ]
    if column != "close":
        bad_values.insert(0, "")
    for value in bad_values:
        files = base_files()
        set_cell(files, "bars.csv", column, value)
        message = invalid_message(lambda: parse_csv_inputs(files))
        assert message == f"PRODUCTION_INPUT_INVALID: bars.csv line 2 column {column}"
        assert "SENTINEL" not in message


def test_net_profit_rejections() -> None:
    bad_values = [
        "", " ", "nan", "NaN", "inf", "-inf", "Infinity", "1e999",
        "-1e999", " 1", "1 ", "1_0", "1,2", "abc", "0x1", "SENTINEL_NP",
    ]
    for value in bad_values:
        files = base_files(reports=True)
        set_cell(files, "reports.csv", "net_profit", value)
        message = invalid_message(lambda: parse_csv_inputs(files))
        assert message == "PRODUCTION_INPUT_INVALID: reports.csv line 2 column net_profit"
        assert "SENTINEL" not in message


def test_line_numbers_identify_bad_cell() -> None:
    files = base_files()
    extra = [list(ROWS["bars.csv"][0]), list(ROWS["bars.csv"][0])]
    set_cell(
        files, "bars.csv", "volume", "SENTINEL_BAD_VOLUME",
        row_index=2, extra_rows=extra,
    )
    message = invalid_message(lambda: parse_csv_inputs(files))
    assert message == "PRODUCTION_INPUT_INVALID: bars.csv line 4 column volume"
    assert "SENTINEL" not in message


def test_no_causal_or_cross_table_validation_and_row_order() -> None:
    sessions_rows = [
        ["2025-01-08T09:00:00Z", "2025-01-08T16:00:00Z", "2025-01-09T00:00:00Z"],
        ["2025-01-07T09:00:00Z", "2025-01-07T16:00:00Z", "2025-01-06T00:00:00Z"],
        ["2025-01-07T09:00:00Z", "2025-01-07T16:00:00Z", "2025-01-06T00:00:00Z"],
    ]
    membership_rows = [
        ["001", "2025-02-01T00:00:00Z", "2025-01-01T00:00:00Z", "2025-03-01T00:00:00Z"],
        ["001", "2025-02-01T00:00:00Z", "", "2025-03-01T00:00:00Z"],
    ]
    bar_rows = [
        list(ROWS["bars.csv"][0]),
        list(ROWS["bars.csv"][0]),
        list(ROWS["bars.csv"][0]),
    ]
    bar_rows[0][0] = "002"
    bar_rows[1][0] = "001"
    bar_rows[2][0] = "002"
    reports_rows = [
        ["001", "2025-01-06T00:00:00Z", "2025-01-01T00:00:00Z", "5"],
        ["002", "2024-01-06T00:00:00Z", "2025-01-01T00:00:00Z", "-5"],
    ]
    files = base_files(reports=True)
    files["sessions.csv"] = csv_text(HEADERS["sessions.csv"], sessions_rows)
    files["membership.csv"] = csv_text(HEADERS["membership.csv"], membership_rows)
    files["bars.csv"] = csv_text(HEADERS["bars.csv"], bar_rows)
    files["reports.csv"] = csv_text(HEADERS["reports.csv"], reports_rows)
    result = parse_csv_inputs(files)
    assert len(result["sessions"]) == 3
    assert result["sessions"][0]["open_at"] == "2025-01-08T09:00:00.000000Z"
    assert result["sessions"][1]["open_at"] == "2025-01-07T09:00:00.000000Z"
    assert result["sessions"][0]["available_at"] == "2025-01-09T00:00:00.000000Z"
    assert result["membership"][0]["end_excl"] == "2025-01-01T00:00:00.000000Z"
    assert result["membership"][1]["end_excl"] is None
    assert [row["sid"] for row in result["bars"]] == ["002", "001", "002"]
    assert [row["sid"] for row in result["reports"]] == ["001", "002"]
    assert [row["net_profit"] for row in result["reports"]] == [5.0, -5.0]


def test_sentinels_never_echoed() -> None:
    sentinel = "PRIVATE_SENTINEL_42"
    files = base_files()
    set_cell(files, "bars.csv", "volume", sentinel)
    message = invalid_message(lambda: parse_csv_inputs(files))
    assert message == "PRODUCTION_INPUT_INVALID: bars.csv line 2 column volume"
    assert sentinel not in message
    files = base_files()
    header = ["open_at", "bar_end", sentinel]
    files["sessions.csv"] = csv_text(header, [["x", "y", "z"]])
    message = invalid_message(lambda: parse_csv_inputs(files))
    assert message == "PRODUCTION_INPUT_INVALID: sessions.csv line 1"
    assert sentinel not in message
    files = base_files()
    files[f"../{sentinel}.csv"] = "x"
    message = invalid_message(lambda: parse_csv_inputs(files))
    assert message == "PRODUCTION_INPUT_INVALID"
    assert sentinel not in message
    files = base_files()
    files["bars.csv"] = files["bars.csv"].replace("1650", f"1650\x00{sentinel}")
    message = invalid_message(lambda: parse_csv_inputs(files))
    assert message == "PRODUCTION_INPUT_INVALID"
    assert sentinel not in message


def test_mapping_proxy_inputs_and_output_shape() -> None:
    files = MappingProxyType(base_files())
    result = parse_csv_inputs(files, MappingProxyType({"sid": "sid"}))
    assert result["sessions"] == EXPECTED_SESSIONS
    assert result["membership"] == EXPECTED_MEMBERSHIP
    assert result["bars"] == EXPECTED_BARS
    assert result["reports"] is None
    assert all(isinstance(rows, list) for key, rows in result.items() if key != "reports")


@pytest.mark.parametrize(
    ("table", "column", "value"),
    [
        ("sessions.csv", "open_at", "0001-01-01T00:00:00+14:00"),
        ("sessions.csv", "bar_end", "9999-12-31T23:00:00-14:00"),
        ("sessions.csv", "available_at", "0001-01-01T00:00:00+14:00"),
        ("membership.csv", "start", "0001-01-01T00:00:00+14:00"),
        ("membership.csv", "end_excl", "9999-12-31T23:00:00-14:00"),
        ("membership.csv", "available_at", "9999-12-31T23:00:00-14:00"),
        ("bars.csv", "bar_end", "0001-01-01T00:00:00+14:00"),
        ("bars.csv", "open_at", "9999-12-31T23:00:00-14:00"),
        ("bars.csv", "open_available_at", "0001-01-01T00:00:00+14:00"),
        ("bars.csv", "available_at", "0001-01-01T00:00:00+14:00"),
        ("reports.csv", "period_end", "0001-01-01T00:00:00+14:00"),
        ("reports.csv", "available_at", "9999-12-31T23:00:00-14:00"),
    ],
)
def test_extreme_timezone_instants_reject_with_stable_error(
    table: str, column: str, value: str
) -> None:
    files = base_files(reports=True)
    set_cell(files, table, column, value)
    try:
        parse_csv_inputs(files)
    except ValueError as error:
        message = str(error)
    except Exception as error:
        raise AssertionError(
            f"expected ValueError(PRODUCTION_INPUT_INVALID), got {type(error).__name__}"
        ) from error
    else:
        raise AssertionError("expected ValueError(PRODUCTION_INPUT_INVALID)")
    assert message == f"PRODUCTION_INPUT_INVALID: {table} line 2 column {column}"
    assert value not in message
