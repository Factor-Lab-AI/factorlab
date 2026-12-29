"""Joint coverage on a caller-defined point-in-time security and decision grid."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from heapq import nsmallest

Key = tuple[str, str]
_EXAMPLE_LIMIT = 5


class CoverageError(ValueError):
    """Invalid source or non-unique decision key. A null source denotes the expected grid."""

    def __init__(self, code: str, source: str | None = None, key: Key | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.source = source
        self.key = key


def _keys(rows: Iterable[Key], source: str | None = None) -> set[Key]:
    if not isinstance(rows, Iterable) or isinstance(rows, (str, bytes)):
        raise CoverageError("INVALID_KEYS", source)
    keys = set()
    for key in rows:
        if (
            not isinstance(key, tuple)
            or len(key) != 2
            or not all(isinstance(k, str) and k.strip() for k in key)
        ):
            raise CoverageError("INVALID_KEY", source)
        if key in keys:
            raise CoverageError("KEY_AMBIGUOUS", source, key)
        keys.add(key)
    return keys


def _examples(keys: Iterable[Key]) -> list[dict]:
    return [{"sid": sid, "signal_at": at} for sid, at in nsmallest(_EXAMPLE_LIMIT, keys)]


def joint_coverage(
    expected: Iterable[tuple[str, str]], observed: Mapping[str, Iterable[tuple[str, str]]]
) -> dict:
    """Count a key only when every required source can supply it.

    Supply canonical keys after as-of resolution and per-field validity checks.
    Keep optional inputs and future labels out of the prediction denominator.
    Call again with mature labels added for supervised coverage. Extra counts
    are distinct out-of-scope keys. Examples are capped at five per category.
    """
    if not isinstance(observed, Mapping) or any(
        not isinstance(name, str) or not name.strip() for name in observed
    ):
        raise CoverageError("INVALID_SOURCE")
    grid = _keys(expected)
    total = len(grid)
    names = sorted(observed)
    sources = {}
    extra = set()
    # One bit per missing input lets us release each source before reading the next.
    missing = {} if names else dict.fromkeys(grid, 0)
    for index, name in enumerate(names):
        present = _keys(observed[name], name)
        absent = grid - present
        outside = present - grid
        extra.update(outside)
        valid = total - len(absent)
        sources[name] = {
            "observed": len(present),
            "valid": valid,
            "ratio": valid / total if total else None,
            "missing": len(absent),
            "extra": len(outside),
            "missing_examples": _examples(absent),
            "extra_examples": _examples(outside),
        }
        flag = 1 << index
        for key in absent:
            missing[key] = missing.get(key, 0) | flag

    def labels(mask):
        return [name for i, name in enumerate(names) if mask & (1 << i)]

    grouped = Counter(missing.values())
    valid = total - len(missing)
    return {
        "expected": total,
        "valid": valid,
        "ratio": valid / total if total else None,
        "reason": "NO_EXPECTED_SAMPLES" if not total else ("NO_INPUTS" if not names else None),
        "sources": sources,
        "missing": len(missing),
        "missing_reasons": [
            {
                "code": "INPUT_MISSING" if mask else "NO_INPUTS",
                "sources": labels(mask),
                "count": grouped[mask],
            }
            for mask in sorted(grouped)
        ],
        "missing_examples": [
            {"sid": sid, "signal_at": at, "sources": labels(missing[sid, at])}
            for sid, at in nsmallest(_EXAMPLE_LIMIT, missing)
        ],
        "extra": len(extra),
        "extra_examples": _examples(extra),
    }
