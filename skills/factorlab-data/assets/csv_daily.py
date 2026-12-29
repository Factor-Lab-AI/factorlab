"""Load normalized UTF-8 CSV files from the business project's data directory."""

import csv
from pathlib import Path

from factorlab.api import DailyData


# Replace the fictional domain and currency together with the source mapping.
DOMAIN = {
    "market": "SYN", "id_space": "synthetic.v1", "universe": "skill.csv",
    "calendar": "WEEKDAYS", "timezone": "UTC",
}
CURRENCY = "USD"
COLUMNS = {
    "sessions": ("open_at", "bar_end", "available_at"),
    "membership": ("sid", "start", "end_excl", "available_at"),
    "bars": ("sid", "bar_end", "available_at", "open_at", "open_available_at",
             "open", "close", "volume", "execution_open", "split_ratio"),
    "reports": ("sid", "period_end", "available_at", "net_profit"),
}


def _value(field: str, text: str) -> str | int | float | None:
    if not text and field in ("end_excl", "close"):
        return None
    if field == "volume":
        return int(text)
    if field in ("open", "close", "execution_open", "split_ratio", "net_profit"):
        return float(text)
    # Keep identifiers as strings and preserve time offsets for the framework.
    return text


def _read(root: Path, table: str) -> list[dict]:
    path = root / f"{table}.csv"
    if root.is_symlink() or path.is_symlink():
        raise ValueError(f"{table}: INPUT_LINK")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        fields = next(reader, [])
        if sorted(fields) != sorted(COLUMNS[table]):
            raise ValueError(f"{table}: INVALID_HEADER")
        rows = []
        for values in reader:
            if len(values) != len(fields):
                raise ValueError(f"{table}:{reader.line_num}: INVALID_ROW_WIDTH")
            row = {}
            for field, text in zip(fields, values):
                try:
                    row[field] = _value(field, text)
                except ValueError:
                    raise ValueError(f"{table}:{reader.line_num}: INVALID_{field}") from None
            rows.append(row)
        return rows


def build() -> DailyData:
    root = Path(__file__).resolve().parents[1] / "data"
    try:
        reports = _read(root, "reports")
    except FileNotFoundError:
        reports = None
    return DailyData(
        name="csv_daily", version="1.0", domain=DOMAIN, currency=CURRENCY,
        sessions=_read(root, "sessions"), membership=_read(root, "membership"),
        bars=_read(root, "bars"), reports=reports,
    )
