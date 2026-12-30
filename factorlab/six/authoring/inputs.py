"""Tightly scoped inputs for the Studio daily-source editor."""

from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass
from pathlib import Path

from factorlab.project import digest, safe

SKILL_FILES = {
    "SKILL.md": "232b568c8fe63f9a5ccdd8c4c3c86a0a0a2d0f10da30ae81698486cb9c64e301",
    "references/daily-csv.md": "ffbdc3a39b2b9c7ece855874291b1e854f6543a33560dbe98d65198923ddbf58",
    "references/collector.md": "55b1fe95dc6774bdff933f859ae49ba36cb2360209ed6efafa52f6b2f7b35a9c",
}
CSV_REQUIRED = {"sessions.csv", "membership.csv", "bars.csv"}
GENERATE_KEYS = {
    "run_id",
    "revision",
    "mode",
    "release",
    "source",
    "message",
    "files",
    "model",
    "confirm_calls",
    "prior",
}
MODEL_KEYS = {"mode", "provider", "model", "effort", "revision"}
INVALID_INPUT = "PRODUCTION_INPUT_INVALID"
IDENTIFIER = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]{0,63}")
SHA = re.compile(r"[0-9a-f]{64}")


def require(ok: object, code: str = "INVALID_COMMAND") -> None:
    if not ok:
        raise ValueError(code)


def sha(value: object) -> bool:
    return isinstance(value, str) and SHA.fullmatch(value) is not None


def skill() -> dict:
    """Installed code must not resolve instructions from HOME, cwd or a sibling."""
    package = Path(__file__).resolve().parents[2]
    directory = package / "data_skill"
    try:
        checkout = package.parent
        if (
            not directory.exists()
            and checkout.name not in {"site-packages", "dist-packages"}
            and (checkout / "pyproject.toml").is_file()
            and (checkout / "scripts/build.py").is_file()
        ):
            directory = safe(checkout, "skills", "factorlab-data")
        raw = []
        for rel, pin in SKILL_FILES.items():
            file = safe(directory, *rel.split("/"))
            require(not directory.is_symlink() and file.is_file() and file.stat().st_size <= 16384)
            content = file.read_bytes()
            require(hashlib.sha256(content).hexdigest() == pin)
            raw.append(content.decode("utf-8"))
    except (OSError, ValueError):
        raise ValueError("PRODUCTION_SKILL_UNAVAILABLE") from None
    return dict(
        name="factorlab-data",
        sha256=digest(SKILL_FILES),
        instructions=raw[0],
        fields=raw[1],
        collector=raw[2],
    )


def local_channel(pin: str) -> dict:
    return dict(
        name="本地规则",
        provider="LOCAL_RECIPE",
        mode="local",
        description="本机日频配方，不调用外部模型",
        installed=True,
        auth="ready",
        revision=pin,
        models=[
            dict(id="local-fast", efforts=["low", "medium"]),
            dict(id="local-review", efforts=["medium", "high"]),
        ],
    )


@dataclass(frozen=True)
class Files:
    csv: dict[str, str]
    mapping: dict[str, str]
    headers: dict[str, list[str]]
    counts: dict[str, int]


def _mapping(text: str) -> dict[str, str]:
    result = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        key, _, value = (x.strip() for x in line.partition("="))
        require(
            IDENTIFIER.fullmatch(key)
            and IDENTIFIER.fullmatch(value)
            and key not in result
            and value not in result.values(),
            INVALID_INPUT,
        )
        result[key] = value
    return result


def attachments(items: list, source: str) -> Files:
    require(len(items) <= 5 and (source == "csv" or not items), INVALID_INPUT)
    files, mapping, headers, counts = {}, {}, {}, {}
    for item in items:
        require(type(item) is dict and set(item) == {"name", "content"}, INVALID_INPUT)
        name, content = item["name"], item["content"]
        require(
            isinstance(name, str)
            and isinstance(content, str)
            and content.strip()
            and "\0" not in content,
            INVALID_INPUT,
        )
        size = len(content.encode("utf-8"))
        text = content.removeprefix("\ufeff")
        if re.fullmatch(r"[\w -]{1,90}\.(txt|md)", name):
            require(not mapping and size <= 4096, INVALID_INPUT)
            mapping = _mapping(text)
            require(mapping, INVALID_INPUT)
            continue
        require(
            name in CSV_REQUIRED | {"reports.csv"} and name not in files and size <= 768 * 1024,
            INVALID_INPUT,
        )
        files[name] = text
    if source == "csv":
        require(CSV_REQUIRED <= files.keys(), "PRODUCTION_FILES_REQUIRED")
    for name, content in files.items():
        label = name.removesuffix(".csv")
        try:
            reader = csv.reader(io.StringIO(content, newline=""), strict=True)
            header = next(reader, [])
            require(
                header
                and all(IDENTIFIER.fullmatch(h) for h in header)
                and len(set(header)) == len(header) <= 32,
                INVALID_INPUT,
            )
            headers[label] = header
            count = 0
            for row in reader:
                count += 1
                require(len(row) == len(header) and count <= 20000, INVALID_INPUT)
            require(count, INVALID_INPUT)
            counts[label] = count
        except csv.Error:
            raise ValueError(INVALID_INPUT) from None
    require(all(any(key in h for h in headers.values()) for key in mapping), INVALID_INPUT)
    return Files(files, mapping, headers, counts)


def validate_request(payload: dict) -> Files:
    require(
        set(payload) == GENERATE_KEYS
        and type(payload["revision"]) is int
        and payload["mode"] in ("new", "edit")
        and payload["source"] in ("auto", "sample", "example", "current", "csv")
        and (sha(payload["release"]) or (payload["source"] == "auto" and payload["release"] == ""))
        and isinstance(payload["prior"], str)
        and (not payload["prior"] or sha(payload["prior"]))
        and type(payload["confirm_calls"]) is bool
        and isinstance(payload["message"], str)
        and 0 < len(payload["message"].strip()) <= 2400
        and len(payload["message"]) <= 2400
        and "\0" not in payload["message"]
        and isinstance(payload["files"], list)
    )
    if payload["source"] == "auto":
        require(payload["mode"] == "new" and not payload["files"], INVALID_INPUT)
    spec = payload["model"]
    require(
        isinstance(spec, dict)
        and set(spec) == MODEL_KEYS
        and all(type(v) is str and len(v) <= 192 for v in spec.values())
    )
    require(spec["mode"] in ("cli", "command", "compatible", "local"), "INVALID_PROFILE")
    return attachments(payload["files"], payload["source"])
