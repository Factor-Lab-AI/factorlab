"""Unit tests for Studio channel configuration pure functions."""

from __future__ import annotations

import copy
from typing import Callable

from factorlab.jobs.channels_config import (
    EFFORT_RE,
    MODEL_RE,
    PROVIDER_RE,
    extract_codex_models,
    merge_models,
    normalize_catalog,
    normalize_commands,
    render_args,
)

COMMANDS_INVALID = "CHANNELS_CONFIG_INVALID"
CATALOG_INVALID = "CHANNELS_CATALOG_INVALID"
CODEX_INVALID = "CODEX_MODELS_INVALID"


def _assert_invalid(
    func: Callable[..., object], *args: object, message: str, label: str = ""
) -> None:
    prefix = f"{label}: " if label else ""
    try:
        result = func(*args)
    except ValueError as exc:
        assert str(exc) == message, (
            f"{prefix}expected ValueError({message!r}), got {str(exc)!r}"
        )
        return
    except Exception as exc:  # pragma: no cover - diagnostic path
        raise AssertionError(
            f"{prefix}expected ValueError({message!r}), "
            f"got {type(exc).__name__}: {exc}"
        ) from exc
    raise AssertionError(
        f"{prefix}expected ValueError({message!r}), got result {result!r}"
    )


def _command(**overrides: object) -> dict[str, object]:
    command: dict[str, object] = {
        "provider": "MYLOCAL",
        "name": "本机",
        "executable": "/absolute/path",
        "args": ["--model", "{model}", "--effort", "{effort}"],
        "models": [{"id": "qwen", "efforts": ["low", "high"]}],
        "timeout_s": 60,
    }
    command.update(overrides)
    return command


def _payload(*commands: object) -> dict[str, object]:
    return {"commands": list(commands)}


def test_normalize_commands_accepts_representative_payload() -> None:
    assert normalize_commands({"commands": []}) == []

    provider_32 = "A" + "1" * 31
    executable_max = "/" + "a" * 1023
    model_id_max = "m" + "a" * 127
    args_max = ["-" + "a" * 255] + [f"--flag-{index}" for index in range(63)]
    models_max = [
        {"id": f"m{index}", "efforts": ["low", "high"]}
        for index in range(64)
    ]
    data = {
        "commands": [
            {
                "timeout_s": 60,
                "models": [
                    {"efforts": ["low", "high"], "id": "qwen"},
                    {"id": model_id_max, "efforts": []},
                ],
                "args": [
                    "--model",
                    "{model}",
                    "--x={model}:{model}:{effort}",
                    "{effort}-suffix",
                    "--plain",
                ],
                "executable": "/absolute/path",
                "name": " 本机 ",
                "provider": "MYLOCAL",
            },
            {
                "provider": "CODEX_2",
                "name": "x",
                "executable": executable_max,
                "args": args_max,
                "models": models_max,
                "timeout_s": 1.5,
            },
            {
                "provider": provider_32,
                "name": "a" * 100,
                "executable": "/a_b-c.d/e",
                "args": ["{model}{effort}", "{model}"],
                "models": [
                    {"id": "a._:/-9", "efforts": ["A" * 32]},
                    {"id": "numbered", "efforts": [f"e{index}" for index in range(32)]},
                ],
                "timeout_s": 600,
            },
            {
                "provider": "ONE",
                "name": "n",
                "executable": "/e",
                "args": [],
                "models": [{"id": "qwen", "efforts": ["LOW", "low"]}],
                "timeout_s": 1,
            },
        ]
    }
    snapshot = copy.deepcopy(data)
    result = normalize_commands(data)
    assert isinstance(result, list)
    assert len(result) == 4
    assert result[0] == {
        "provider": "MYLOCAL",
        "name": " 本机 ",
        "executable": "/absolute/path",
        "args": [
            "--model",
            "{model}",
            "--x={model}:{model}:{effort}",
            "{effort}-suffix",
            "--plain",
        ],
        "models": [
            {"id": "qwen", "efforts": ["low", "high"]},
            {"id": model_id_max, "efforts": []},
        ],
        "timeout_s": 60.0,
    }
    assert tuple(result[0]) == (
        "provider",
        "name",
        "executable",
        "args",
        "models",
        "timeout_s",
    )
    assert tuple(result[0]["models"][0]) == ("id", "efforts")
    assert isinstance(result[0]["timeout_s"], float)
    assert result[1] == {
        "provider": "CODEX_2",
        "name": "x",
        "executable": executable_max,
        "args": args_max,
        "models": models_max,
        "timeout_s": 1.5,
    }
    assert isinstance(result[1]["timeout_s"], float)
    assert result[2] == {
        "provider": provider_32,
        "name": "a" * 100,
        "executable": "/a_b-c.d/e",
        "args": ["{model}{effort}", "{model}"],
        "models": [
            {"id": "a._:/-9", "efforts": ["A" * 32]},
            {"id": "numbered", "efforts": [f"e{index}" for index in range(32)]},
        ],
        "timeout_s": 600.0,
    }
    assert isinstance(result[2]["timeout_s"], float)
    assert result[3] == {
        "provider": "ONE",
        "name": "n",
        "executable": "/e",
        "args": [],
        "models": [{"id": "qwen", "efforts": ["LOW", "low"]}],
        "timeout_s": 1.0,
    }
    assert isinstance(result[3]["timeout_s"], float)
    assert data == snapshot


def test_normalize_commands_returns_fresh_copies() -> None:
    data = {
        "commands": [
            _command(
                args=["--model", "{model}"],
                models=[{"id": "qwen", "efforts": ["low", "high"]}],
            )
        ]
    }
    snapshot = copy.deepcopy(data)
    result = normalize_commands(data)
    assert isinstance(result, list) and len(result) == 1, (
        f"expected one normalized command, got {result!r}"
    )
    assert result == [
        {
            "provider": "MYLOCAL",
            "name": "本机",
            "executable": "/absolute/path",
            "args": ["--model", "{model}"],
            "models": [{"id": "qwen", "efforts": ["low", "high"]}],
            "timeout_s": 60.0,
        }
    ]
    assert result is not data["commands"]
    assert result[0] is not data["commands"][0]
    assert result[0]["args"] is not data["commands"][0]["args"]
    assert result[0]["models"] is not data["commands"][0]["models"]
    assert result[0]["models"][0] is not data["commands"][0]["models"][0]
    assert (
        result[0]["models"][0]["efforts"]
        is not data["commands"][0]["models"][0]["efforts"]
    )
    result[0]["args"].append("--mutated")
    result[0]["models"][0]["efforts"].append("mutated")
    result[0]["name"] = "changed"
    assert data == snapshot

    source = copy.deepcopy(data)
    fresh = normalize_commands(source)
    source["commands"][0]["name"] = "source-changed"
    source["commands"][0]["args"].append("--source")
    source["commands"][0]["models"][0]["efforts"].append("source")
    assert fresh == [
        {
            "provider": "MYLOCAL",
            "name": "本机",
            "executable": "/absolute/path",
            "args": ["--model", "{model}"],
            "models": [{"id": "qwen", "efforts": ["low", "high"]}],
            "timeout_s": 60.0,
        }
    ]


def test_normalize_commands_rejects_invalid_payloads() -> None:
    invalid: list[tuple[str, object]] = []

    for label, value in [
        ("none", None),
        ("list", []),
        ("tuple", ()),
        ("str", "commands"),
        ("int", 1),
        ("bool", True),
        ("float", 1.0),
        ("empty", {}),
        ("commands-dict", {"commands": {}}),
        ("commands-str", {"commands": "x"}),
        ("commands-none", {"commands": None}),
        ("commands-tuple", {"commands": ()}),
        ("extra-key", {"commands": [], "extra": 1}),
        ("wrong-case-key", {"Commands": []}),
        ("non-dict-command-int", _payload(1)),
        ("non-dict-command-none", _payload(None)),
        ("non-dict-command-str", _payload("x")),
        ("non-dict-command-list", _payload([_command()])),
        ("non-dict-command-bool", _payload(True)),
    ]:
        invalid.append((label, value))

    command_keys = (
        "provider",
        "name",
        "executable",
        "args",
        "models",
        "timeout_s",
    )
    for key in command_keys:
        missing = _command()
        del missing[key]
        invalid.append((f"missing:{key}", _payload(missing)))
    invalid.append(("extra-command-key", _payload(_command(extra="x"))))

    for label, value in [
        ("empty", ""),
        ("lowercase", "mylocal"),
        ("mixed-case", "MyLocal"),
        ("starts-digit", "1ABC"),
        ("starts-underscore", "_ABC"),
        ("starts-space", " ABC"),
        ("has-space", "A B"),
        ("has-hyphen", "A-B"),
        ("has-dot", "A.B"),
        ("too-long", "A" * 33),
        ("trailing-newline", "ABC\n"),
        ("unicode", "ÄBC"),
        ("non-str-int", 1),
        ("non-str-none", None),
        ("non-str-bool", True),
    ]:
        invalid.append((f"provider:{label}", _payload(_command(provider=value))))

    for label, value in [
        ("empty", ""),
        ("spaces", "   "),
        ("tab-newline", "\t\n"),
        ("too-long", "a" * 101),
        ("control-newline", "a\nb"),
        ("control-nul", "a\x00b"),
        ("control-del", "a\x7fb"),
        ("control-unit-separator", "a\x1fb"),
        ("control-cr", "a\rb"),
        ("non-str-int", 1),
        ("non-str-none", None),
        ("non-str-bool", True),
        ("non-str-list", ["name"]),
    ]:
        invalid.append((f"name:{label}", _payload(_command(name=value))))

    for label, value in [
        ("empty", ""),
        ("relative", "relative/path"),
        ("no-leading-slash", "absolute/path"),
        ("slash-only", "/"),
        ("trailing-slash", "/path/"),
        ("dotdot-segment", "/a/../b"),
        ("dotdot-root", "/.."),
        ("dotdot-end", "/a/.."),
        ("dotdot-prefix", "/../a"),
        ("too-long", "/" + "a" * 1024),
        ("control-nul", "/a\x00b"),
        ("control-newline", "/a\nb"),
        ("control-del", "/a\x7fb"),
        ("non-str-int", 1),
        ("non-str-none", None),
        ("non-str-bool", True),
        ("non-str-list", ["/path"]),
    ]:
        invalid.append(
            (f"executable:{label}", _payload(_command(executable=value)))
        )

    for label, value in [
        ("none", None),
        ("str", "args"),
        ("tuple", ("--x",)),
        ("dict", {"a": 1}),
        ("int", 1),
        ("bool", True),
        ("too-many", ["--x"] * 65),
        ("item-int", [1]),
        ("item-none", [None]),
        ("item-bool", [True]),
        ("item-bytes", [b"x"]),
        ("item-list", [["--x"]]),
        ("item-empty", [""]),
        ("item-too-long", ["a" * 257]),
        ("control-newline", ["--a\nb"]),
        ("control-nul", ["--a\x00b"]),
        ("control-del", ["--a\x7fb"]),
        ("control-unit-separator", ["--a\x1fb"]),
        ("lone-open-brace", ["{"]),
        ("lone-close-brace", ["}"]),
        ("empty-placeholder", ["{}"]),
        ("dangling-open", ["{model}{"]),
        ("dangling-close", ["}{model}"]),
        ("wrapped-placeholder", ["{{model}}"]),
        ("unknown-placeholder", ["{foo}"]),
        ("uppercase-placeholder", ["{MODEL}"]),
        ("near-placeholder", ["{modell}"]),
        ("unclosed-placeholder", ["{model"]),
        ("unopened-placeholder", ["model}"]),
        ("mixed-invalid-brace", ["{effort}{x}"]),
        ("stray-brace-after", ["{model}{}"]),
    ]:
        invalid.append((f"args:{label}", _payload(_command(args=value))))

    for label, value in [
        ("none", None),
        ("dict", {}),
        ("str", "models"),
        ("tuple", ()),
        ("int", 1),
        ("bool", True),
        ("empty", []),
        (
            "too-many",
            [{"id": f"m{index}", "efforts": []} for index in range(65)],
        ),
        ("item-none", [None]),
        ("item-list", [["id"]]),
        ("item-str", ["x"]),
        ("item-int", [1]),
        ("item-bool", [True]),
        ("item-empty", [{}]),
        ("missing-id", [{"efforts": []}]),
        ("missing-efforts", [{"id": "qwen"}]),
        ("extra-key", [{"id": "qwen", "efforts": [], "extra": 1}]),
        (
            "duplicate-id",
            [
                {"id": "qwen", "efforts": ["low"]},
                {"id": "qwen", "efforts": ["high"]},
            ],
        ),
    ]:
        invalid.append((f"models:{label}", _payload(_command(models=value))))

    for label, value in [
        ("empty", ""),
        ("has-space", "qwen space"),
        ("starts-dash", "-qwen"),
        ("starts-dot", ".qwen"),
        ("starts-slash", "/qwen"),
        ("starts-colon", ":qwen"),
        ("bad-char", "qwen!"),
        ("unicode", "qwén"),
        ("dotdot-substring", "a..b"),
        ("dotdot-only", ".."),
        ("dotdot-suffix", "a.."),
        ("trailing-newline", "qwen\n"),
        ("too-long", "a" * 129),
        ("non-str-int", 1),
        ("non-str-none", None),
        ("non-str-bool", True),
    ]:
        invalid.append(
            (
                f"model-id:{label}",
                _payload(_command(models=[{"id": value, "efforts": []}])),
            )
        )

    for label, value in [
        ("none", None),
        ("dict", {}),
        ("str", "low"),
        ("tuple", ()),
        ("int", 1),
        ("bool", True),
        ("too-many", [f"e{index}" for index in range(33)]),
        ("item-int", [1]),
        ("item-none", [None]),
        ("item-bool", [True]),
        ("item-empty", [""]),
        ("starts-dash", ["-low"]),
        ("starts-underscore", ["_low"]),
        ("has-space", ["low high"]),
        ("trailing-newline", ["low\n"]),
        ("unicode", ["é"]),
        ("too-long", ["a" * 33]),
        ("duplicate", ["low", "low"]),
    ]:
        invalid.append(
            (
                f"efforts:{label}",
                _payload(_command(models=[{"id": "qwen", "efforts": value}])),
            )
        )

    for label, value in [
        ("zero-int", 0),
        ("negative-int", -1),
        ("below-one-float", 0.999),
        ("above-max-float", 600.001),
        ("above-max-int", 601),
        ("bool-true", True),
        ("bool-false", False),
        ("none", None),
        ("str", "60"),
        ("list", []),
        ("dict", {}),
        ("nan", float("nan")),
        ("inf", float("inf")),
        ("negative-inf", float("-inf")),
        ("huge-int", 10**400),
    ]:
        invalid.append(
            (f"timeout_s:{label}", _payload(_command(timeout_s=value)))
        )

    assert invalid
    for label, value in invalid:
        _assert_invalid(
            normalize_commands, value, message=COMMANDS_INVALID, label=label
        )


def test_normalize_catalog_accepts_valid_mapping() -> None:
    assert normalize_catalog({}) == {}

    data = {
        "CODEX": [
            {"efforts": ["high", "low"], "id": "gpt-6-luna"},
            {"id": "gpt-6-mini", "efforts": []},
        ],
        "MYLOCAL": [],
        "SECOND": [{"id": "a._:/-9", "efforts": [f"e{index}" for index in range(32)]}],
    }
    expected = {
        "CODEX": [
            {"id": "gpt-6-luna", "efforts": ["high", "low"]},
            {"id": "gpt-6-mini", "efforts": []},
        ],
        "MYLOCAL": [],
        "SECOND": [
            {"id": "a._:/-9", "efforts": [f"e{index}" for index in range(32)]}
        ],
    }
    snapshot = copy.deepcopy(data)
    result = normalize_catalog(data)
    assert isinstance(result, dict)
    assert list(result) == ["CODEX", "MYLOCAL", "SECOND"]
    assert result == expected
    assert data == snapshot
    assert result is not data
    assert result["CODEX"] is not data["CODEX"]
    assert result["CODEX"][0] is not data["CODEX"][0]
    assert result["CODEX"][0]["efforts"] is not data["CODEX"][0]["efforts"]
    assert result["MYLOCAL"] is not data["MYLOCAL"]
    result["CODEX"][0]["efforts"].append("mutated")
    result["MYLOCAL"].append({"id": "x", "efforts": []})
    assert data == snapshot

    source = copy.deepcopy(data)
    fresh = normalize_catalog(source)
    source["CODEX"][0]["efforts"].append("source")
    source["SECOND"][0]["id"] = "changed"
    assert fresh == expected

    shared = normalize_catalog(
        {
            "A": [{"id": "same", "efforts": []}],
            "B": [{"id": "same", "efforts": ["high"]}],
        }
    )
    assert shared == {
        "A": [{"id": "same", "efforts": []}],
        "B": [{"id": "same", "efforts": ["high"]}],
    }


def test_normalize_catalog_rejects_invalid_data() -> None:
    invalid: list[tuple[str, object]] = []

    for label, value in [
        ("none", None),
        ("list", []),
        ("tuple", ()),
        ("str", "catalog"),
        ("int", 1),
        ("bool", True),
        ("float", 1.0),
    ]:
        invalid.append((f"top:{label}", value))

    for label, key in [
        ("empty", ""),
        ("lowercase", "codex"),
        ("starts-digit", "1CODEX"),
        ("starts-underscore", "_CODEX"),
        ("has-hyphen", "CO-DEX"),
        ("has-space", "CODE X"),
        ("too-long", "A" * 33),
        ("trailing-newline", "CODEX\n"),
        ("int-key", 1),
        ("none-key", None),
        ("bool-key", True),
        ("float-key", 1.0),
    ]:
        invalid.append((f"provider-key:{label}", {key: []}))

    for label, value in [
        ("none", None),
        ("dict", {}),
        ("str", "x"),
        ("tuple", ()),
        ("int", 1),
        ("bool", True),
        ("item-int", [1]),
        ("item-none", [None]),
        ("item-list", [["id"]]),
        ("item-str", ["x"]),
        ("item-bool", [True]),
        ("item-empty", [{}]),
        ("missing-id", [{"efforts": []}]),
        ("missing-efforts", [{"id": "qwen"}]),
        ("extra-key", [{"id": "qwen", "efforts": [], "extra": 1}]),
        (
            "duplicate-id",
            [
                {"id": "qwen", "efforts": ["low"]},
                {"id": "qwen", "efforts": ["high"]},
            ],
        ),
    ]:
        invalid.append((f"value:{label}", {"CODEX": value}))

    for label, value in [
        ("empty", ""),
        ("starts-dash", "-qwen"),
        ("starts-dot", ".qwen"),
        ("starts-slash", "/qwen"),
        ("starts-colon", ":qwen"),
        ("has-space", "qwen space"),
        ("bad-char", "qwen!"),
        ("unicode", "qwén"),
        ("dotdot-substring", "a..b"),
        ("dotdot-only", ".."),
        ("trailing-newline", "qwen\n"),
        ("too-long", "a" * 129),
        ("non-str-int", 1),
        ("non-str-none", None),
        ("non-str-bool", True),
    ]:
        invalid.append(
            (
                f"model-id:{label}",
                {"CODEX": [{"id": value, "efforts": []}]},
            )
        )

    for label, value in [
        ("none", None),
        ("dict", {}),
        ("str", "low"),
        ("tuple", ()),
        ("int", 1),
        ("bool", True),
        ("too-many", [f"e{index}" for index in range(33)]),
        ("item-int", [1]),
        ("item-none", [None]),
        ("item-bool", [True]),
        ("item-empty", [""]),
        ("starts-dash", ["-low"]),
        ("starts-underscore", ["_low"]),
        ("has-space", ["low high"]),
        ("trailing-newline", ["low\n"]),
        ("unicode", ["é"]),
        ("too-long", ["a" * 33]),
        ("duplicate", ["low", "low"]),
    ]:
        invalid.append(
            (
                f"efforts:{label}",
                {"CODEX": [{"id": "qwen", "efforts": value}]},
            )
        )

    assert invalid
    for label, value in invalid:
        _assert_invalid(
            normalize_catalog, value, message=CATALOG_INVALID, label=label
        )


def test_extract_codex_models_accepts_and_merges() -> None:
    assert extract_codex_models({"models": []}) == []

    data = {
        "version": 1,
        "models": [
            "not-a-dict",
            None,
            {
                "slug": "hidden",
                "visibility": "hidden",
                "supported_reasoning_levels": [{"effort": "high"}],
            },
            {
                "slug": "no-visibility",
                "supported_reasoning_levels": [{"effort": "high"}],
            },
            {
                "slug": "bad slug",
                "visibility": "list",
                "supported_reasoning_levels": [{"effort": "low"}],
            },
            {
                "slug": "a..b",
                "visibility": "list",
                "supported_reasoning_levels": [{"effort": "low"}],
            },
            {
                "slug": 123,
                "visibility": "list",
                "supported_reasoning_levels": [{"effort": "low"}],
            },
            {
                "slug": "gpt-6-luna",
                "visibility": "list",
                "supported_reasoning_levels": [
                    {"effort": "high"},
                    "not-a-dict",
                    {"effort": "low"},
                    {"effort": "high"},
                    {"effort": "invalid effort"},
                    {"effort": 7},
                    {},
                ],
            },
            {
                "slug": "gpt-6-mini",
                "visibility": "list",
                "supported_reasoning_levels": "broken",
            },
            {
                "slug": "no-levels",
                "visibility": "list",
            },
            {
                "slug": "gpt-6-luna",
                "visibility": "list",
                "supported_reasoning_levels": [
                    {"effort": "low"},
                    {"effort": "medium"},
                    {"effort": "HIGH"},
                ],
            },
            {
                "slug": "gpt-6-luna",
                "visibility": "hidden",
                "supported_reasoning_levels": [{"effort": "ignored"}],
            },
            {
                "slug": "a._:/-9",
                "visibility": "list",
                "supported_reasoning_levels": [{"effort": "e" * 32}],
            },
        ],
    }
    expected = [
        {"id": "gpt-6-luna", "efforts": ["high", "low", "medium", "HIGH"]},
        {"id": "gpt-6-mini", "efforts": []},
        {"id": "no-levels", "efforts": []},
        {"id": "a._:/-9", "efforts": ["e" * 32]},
    ]
    snapshot = copy.deepcopy(data)
    result = extract_codex_models(data)
    assert isinstance(result, list)
    assert result == expected
    assert data == snapshot
    assert result[0] is not data["models"][7]
    assert result[0]["efforts"] is not data["models"][7]["supported_reasoning_levels"][0]
    result[0]["efforts"].append("mutated")
    result.append({"id": "extra", "efforts": []})
    assert data == snapshot

    source = copy.deepcopy(data)
    fresh = extract_codex_models(source)
    source["models"][7]["supported_reasoning_levels"].append({"effort": "source"})
    source["models"][12]["slug"] = "changed"
    assert fresh == expected


def test_extract_codex_models_rejects_invalid_container() -> None:
    invalid: list[tuple[str, object]] = [
        ("none", None),
        ("list", []),
        ("tuple", ()),
        ("str", "models"),
        ("int", 1),
        ("bool", True),
        ("float", 1.0),
        ("empty", {}),
        ("models-none", {"models": None}),
        ("models-str", {"models": "x"}),
        ("models-dict", {"models": {}}),
        ("models-tuple", {"models": ()}),
        ("models-int", {"models": 1}),
        ("models-bool", {"models": True}),
        ("wrong-key", {"model": []}),
    ]
    for label, value in invalid:
        _assert_invalid(
            extract_codex_models, value, message=CODEX_INVALID, label=label
        )


def test_merge_models_merges_in_order_and_copies() -> None:
    base = [
        {"id": "a", "efforts": ["low"]},
        {"id": "b", "efforts": []},
        {"id": "d", "efforts": ["high", "low"]},
    ]
    extra = [
        {"id": "b", "efforts": ["high", "low"]},
        {"id": "c", "efforts": ["x"]},
        {"id": "a", "efforts": ["med", "low"]},
        {"id": "d", "efforts": ["high", "max"]},
        {"id": "c", "efforts": ["x", "y"]},
    ]
    base_snapshot = copy.deepcopy(base)
    extra_snapshot = copy.deepcopy(extra)
    result = merge_models(base, extra)
    assert isinstance(result, list)
    assert result == [
        {"id": "a", "efforts": ["low", "med"]},
        {"id": "b", "efforts": ["high", "low"]},
        {"id": "d", "efforts": ["high", "low", "max"]},
        {"id": "c", "efforts": ["x", "y"]},
    ]
    assert base == base_snapshot
    assert extra == extra_snapshot
    assert result[0] is not base[0]
    assert result[0]["efforts"] is not base[0]["efforts"]
    result[0]["efforts"].append("mutated")
    result.append({"id": "z", "efforts": []})
    assert base == base_snapshot
    assert extra == extra_snapshot
    assert merge_models([], []) == []
    assert merge_models([], [{"id": "x", "efforts": ["low", "low"]}]) == [
        {"id": "x", "efforts": ["low"]}
    ]
    assert merge_models([{"id": "x", "efforts": []}], []) == [
        {"id": "x", "efforts": []}
    ]


def test_render_args_renders_placeholders_and_tokens() -> None:
    assert PROVIDER_RE.pattern == r"^[A-Z][A-Z0-9_]{0,31}$"
    assert MODEL_RE.pattern == r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$"
    assert EFFORT_RE.pattern == r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$"

    template = ["--model", "{model}", "--effort", "{effort}", "--plain"]
    assert render_args(template, "qwen", "high") == [
        "--model",
        "qwen",
        "--effort",
        "high",
        "--plain",
    ]
    assert render_args(
        [
            "{model}:{effort}",
            "--m={model}{model}",
            "{effort}{effort}",
            "{effort}end",
            "start{model}",
            "--plain",
        ],
        "a._:/-9",
        "a_b-9",
    ) == [
        "a._:/-9:a_b-9",
        "--m=a._:/-9a._:/-9",
        "a_b-9a_b-9",
        "a_b-9end",
        "starta._:/-9",
        "--plain",
    ]
    long_model = "a" * 128
    long_effort = "e" * 32
    assert render_args(("{model}", "{effort}"), long_model, long_effort) == [
        long_model,
        long_effort,
    ]
    assert render_args([], "qwen", "high") == []
    assert template == ["--model", "{model}", "--effort", "{effort}", "--plain"]
    result = render_args(template, "qwen", "high")
    assert result is not template
    assert render_args(["--literal", "{model}tail"], "qwen", "low") == [
        "--literal",
        "qwentail",
    ]


def test_render_args_omits_default_effort_and_flag() -> None:
    assert render_args(
        ["--model", "{model}", "--effort", "{effort}"], "qwen", ""
    ) == ["--model", "qwen"]
    assert render_args(
        ["--effort", "{effort}", "--model", "{model}"], "qwen", ""
    ) == ["--model", "qwen"]
    assert render_args(["--model", "{model}", "--flag"], "qwen", "") == [
        "--model",
        "qwen",
        "--flag",
    ]
    assert render_args(["{model}", "{effort}"], "qwen", "") == ["qwen"]
    assert render_args(["--effort=", "{effort}"], "qwen", "") == ["--effort="]
    assert render_args(["-{model}", "{effort}"], "x", "") == ["-x"]
    assert render_args(["--a", "--b", "{effort}"], "qwen", "") == ["--a"]
    assert render_args(["--effort", "{effort}", "{effort}"], "qwen", "") == []
    assert render_args(
        ["-{model}", "--effort", "{effort}", "{effort}"], "x", ""
    ) == ["-x"]
    assert render_args(["--effort", "{effort}", "--x"], "qwen", "") == ["--x"]
    assert render_args(
        ["--m={model}{effort}", "pre{effort}", "{effort}suffix", "--plain"],
        "qwen",
        "",
    ) == ["--plain"]
    assert render_args(["{model}-{effort}", "--plain"], "qwen", "") == ["--plain"]
    assert render_args(["--flag", "not-{effort}", "tail"], "qwen", "") == [
        "--flag",
        "tail",
    ]


def test_render_args_rejects_invalid_model_or_effort() -> None:
    invalid_models: list[tuple[str, object]] = [
        ("empty", ""),
        ("starts-dot", ".qwen"),
        ("starts-dash", "-qwen"),
        ("starts-slash", "/qwen"),
        ("starts-colon", ":qwen"),
        ("has-space", "qwen x"),
        ("bad-char", "qwen!"),
        ("dotdot", "a..b"),
        ("dotdot-only", ".."),
        ("too-long", "a" * 129),
        ("newline", "qwen\n"),
        ("unicode", "qwén"),
        ("none", None),
        ("int", 1),
        ("bool", True),
    ]
    for label, model in invalid_models:
        _assert_invalid(
            render_args,
            ["{model}"],
            model,
            "high",
            message=COMMANDS_INVALID,
            label=f"model:{label}",
        )

    invalid_efforts: list[tuple[str, object]] = [
        ("space", " "),
        ("starts-dash", "-low"),
        ("starts-underscore", "_low"),
        ("has-space", "low high"),
        ("bad-char", "low!"),
        ("newline", "low\n"),
        ("unicode", "é"),
        ("too-long", "a" * 33),
        ("none", None),
        ("int", 1),
        ("bool", True),
        ("list", ["low"]),
    ]
    for label, effort in invalid_efforts:
        _assert_invalid(
            render_args,
            ["{effort}"],
            "qwen",
            effort,
            message=COMMANDS_INVALID,
            label=f"effort:{label}",
        )


def test_normalize_commands_rejects_duplicate_provider() -> None:
    duplicate = _payload(
        _command(
            provider="DUP",
            name="first",
            executable="/bin/first",
            args=[],
            models=[{"id": "one", "efforts": []}],
            timeout_s=10,
        ),
        _command(
            provider="DUP",
            name="second",
            executable="/bin/second",
            args=["{model}"],
            models=[{"id": "two", "efforts": ["low"]}],
            timeout_s=20,
        ),
    )
    _assert_invalid(
        normalize_commands,
        duplicate,
        message=COMMANDS_INVALID,
        label="duplicate-provider",
    )
