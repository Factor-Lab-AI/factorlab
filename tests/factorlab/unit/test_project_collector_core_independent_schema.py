import hashlib
import json

from factorlab.production.collectors import schema

SPEC = dict(
    version=1,
    title="样本",
    provider="Fixture",
    description="两条离线记录",
    dependencies=[],
    table="quotes",
    columns=[dict(name="day", type="TEXT"), dict(name="value", type="REAL")],
    keys=["day"],
    time_column="day",
    expected_rows=2,
)
CODE = 'def collect():\n    return [{"day":"2026-01-02","value":1.5},{"day":"2026-01-05","value":2.0}]\n'


def test_identity():
    sha = hashlib.sha256(CODE.encode()).hexdigest()
    pin = hashlib.sha256(
        json.dumps(
            dict(spec=SPEC, script_sha256=sha),
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    expected = dict(
        spec=SPEC,
        script=CODE,
        script_sha256=sha,
        pin=pin,
        script_path=f"production/collectors/{pin}/collect.py",
    )
    assert (
        getattr(schema, "preview_collector", None)
        and schema.preview_collector(SPEC, CODE) == expected
    )


def test_newline():
    variants = [CODE.replace("\n", "\r\n"), CODE.replace("\n", "\r"), CODE + "\n", CODE.rstrip()]
    assert [schema.preview_collector(SPEC, text) for text in variants] == [
        schema.preview_collector(SPEC, CODE)
    ] * 4


def outcome(spec=SPEC, code=CODE):
    try:
        schema.preview_collector(spec, code)
    except schema.CollectorError as exc:
        return str(exc)
    return "accepted"


def test_trim():
    padded = dict(SPEC, title=" 样本 ", description=" 两条离线记录 ", provider=" Fixture ")
    assert schema.preview_collector(padded, CODE) == schema.preview_collector(SPEC, CODE)


def test_fields():
    variants = [dict(extra=1)]
    assert [outcome(dict(SPEC, **patch)) for patch in variants] == ["INVALID_SPEC"] * len(variants)


def test_version():
    variants = [dict(version=True), dict(version=2), dict(version=1.0)]
    assert [outcome(dict(SPEC, **patch)) for patch in variants] == ["INVALID_SPEC"] * len(variants)


def test_labels():
    variants = [
        dict(title=" "),
        dict(title="x" * 121),
        dict(provider="p" * 81),
        dict(description="a" * 1001),
    ]
    assert [outcome(dict(SPEC, **patch)) for patch in variants] == ["INVALID_SPEC"] * len(variants)


def test_controls():
    variants = [dict(title="a\nb"), dict(provider="p\x7f")]
    assert [outcome(dict(SPEC, **patch)) for patch in variants] == ["INVALID_SPEC"] * len(variants)


def test_count():
    variants = [dict(expected_rows=True), dict(expected_rows=0), dict(expected_rows=100001)]
    assert [outcome(dict(SPEC, **patch)) for patch in variants] == ["INVALID_SPEC"] * len(variants)


def test_columns():
    variants = [
        dict(columns=[]),
        dict(columns=SPEC["columns"] * 33),
        dict(columns=[dict(name="day", type="TEXT", x=1)]),
    ]
    assert [outcome(dict(SPEC, **patch)) for patch in variants] == ["INVALID_SPEC"] * len(variants)


def test_identifier():
    variants = [
        dict(table="9x"),
        dict(table="ü"),
        dict(table="_" * 64),
        dict(columns=SPEC["columns"] + [dict(name="!", type="TEXT")]),
    ]
    assert [outcome(dict(SPEC, **patch)) for patch in variants] == ["INVALID_SPEC"] * len(variants)


def test_reserved():
    variants = [
        dict(table="SQLITE_x"),
        dict(columns=SPEC["columns"] + [dict(name="sqlite_b", type="TEXT")]),
    ]
    assert [outcome(dict(SPEC, **patch)) for patch in variants] == ["INVALID_SPEC"] * len(variants)


def test_distinct():
    variants = [dict(columns=SPEC["columns"] + [dict(name="Day", type="TEXT")])]
    assert [outcome(dict(SPEC, **patch)) for patch in variants] == ["INVALID_SPEC"] * len(variants)


def test_types():
    variants = [dict(columns=SPEC["columns"] + [dict(name="x", type="INT")])]
    assert [outcome(dict(SPEC, **patch)) for patch in variants] == ["INVALID_SPEC"] * len(variants)


def test_keys():
    variants = [dict(keys=[]), dict(keys=["day", "day"]), dict(keys="day")]
    assert [outcome(dict(SPEC, **patch)) for patch in variants] == ["INVALID_SPEC"] * len(variants)


def test_reference():
    variants = [dict(keys=["Day"]), dict(keys=["x"])]
    assert [outcome(dict(SPEC, **patch)) for patch in variants] == ["INVALID_SPEC"] * len(variants)


def test_time():
    variants = [dict(time_column="value"), dict(time_column="DAY")]
    assert [outcome(dict(SPEC, **patch)) for patch in variants] == ["INVALID_SPEC"] * len(variants)


def test_packages():
    variants = [dict(dependencies=["p" + str(i) for i in range(17)]), dict(dependencies="abc")]
    assert [outcome(dict(SPEC, **patch)) for patch in variants] == ["INVALID_SPEC"] * len(variants)


def test_distribution():
    variants = [
        dict(dependencies=[x]) for x in ["p" * 101, "", "-p", "p;exit", "p>=1", "https://x"]
    ]
    assert [outcome(dict(SPEC, **patch)) for patch in variants] == ["INVALID_SPEC"] * len(variants)


def test_pep503():
    variants = [dict(dependencies=["AB.c==1", "ab__-C==2"]), dict(dependencies=["p", "p"])]
    assert [outcome(dict(SPEC, **patch)) for patch in variants] == ["INVALID_SPEC"] * len(variants)


def test_spec_size():
    variants = [
        dict(
            title="😀" * 120,
            provider="😀" * 80,
            description="😀" * 1000,
            dependencies=[str(i).zfill(100) for i in range(16)],
            columns=[dict(name="a" + str(i).zfill(62), type="INTEGER") for i in range(64)],
            keys=["a" + str(i).zfill(62) for i in range(64)],
            time_column=None,
        )
    ]
    assert [outcome(dict(SPEC, **patch)) for patch in variants] == ["INVALID_SPEC"] * len(variants)


def test_encoding():
    variants = ["", "  ", "\ufeff" + CODE, CODE + "\x00", CODE + "#" + "界" * 22000]
    assert [outcome(code=text) for text in variants] == ["INVALID_SCRIPT"] * len(variants)


def test_syntax():
    variants = [CODE + "return 3", "def collect(: pass"]
    assert [outcome(code=text) for text in variants] == ["INVALID_SCRIPT"] * len(variants)


def test_entry():
    variants = ["pass", "async " + CODE, CODE + CODE, "def main(): pass"]
    assert [outcome(code=text) for text in variants] == ["INVALID_SCRIPT"] * len(variants)


def test_signature():
    variants = [
        CODE.replace("()", args)
        for args in ["(x)", "(x=1)", "(*args)", "(**kwargs)", "(x, /)", "(*,x=1)"]
    ]
    assert [outcome(code=text) for text in variants] == ["INVALID_SCRIPT"] * len(variants)


def test_decorator():
    variants = ["@wrapper\n" + CODE, CODE + "@wrapper\ndef other(): pass"]
    assert [outcome(code=text) for text in variants] == ["INVALID_SCRIPT"] * len(variants)


def test_side_effect():
    variants = [
        CODE + s
        for s in [
            "run()",
            "x = run()",
            "def f(x=run()): pass",
            "def f() -> run(): pass",
            "if True: run()",
            "x.y = 1",
            "class A: run()",
        ]
    ]
    assert [outcome(code=text) for text in variants] == ["INVALID_SCRIPT"] * len(variants)


def test_rebind():
    variants = [
        CODE + s
        for s in [
            "collect=2",
            "import sys as collect",
            "from a import collect",
            "from a import *",
            "async def collect(): pass",
        ]
    ]
    assert [outcome(code=text) for text in variants] == ["INVALID_SCRIPT"] * len(variants)


def test_credential():
    variants = [
        CODE + s
        for s in [
            "API_KEY = 'synthetic'",
            "    token = 'synthetic'",
            "    f(password='synthetic')",
            "    h={'Authorization':'Bearer synthetic'}",
            "    u='https://a?api_key=synthetic'",
        ]
    ]
    assert [outcome(code=text) for text in variants] == ["INVALID_SCRIPT"] * len(variants)


def test_environment():
    text = 'import os\nimport thirdparty as api\ndef collect():\n    token=os.environ["API_TOKEN"]\n    return api.fetch(token=token)\n'
    assert outcome(dict(SPEC, dependencies=["thirdparty==1.0"]), text) == "accepted"


def test_embedded():
    variants = [
        "    key = 'synthetic'",
        "    import os\n    return os.getenv('API_KEY','synthetic')",
        "    url='https://demo:synthetic@example.invalid'",
        "    api_key='syn'+'thetic'",
        "    headers={'X-Api-Key':'synthetic'}",
    ]
    assert [outcome(code=CODE + s) for s in variants] == ["INVALID_SCRIPT"] * len(variants)


def test_ordinary():
    variants = ["@wrap\ndef helper(): pass\n" + CODE]
    assert [outcome(code=text) for text in variants] == ["INVALID_SCRIPT"] * len(variants)


def test_spec_credentials():
    assert (
        outcome(dict(SPEC, description="https://demo.invalid/?api_key=synthetic")) == "INVALID_SPEC"
    )


def test_immutable():
    import copy

    original = copy.deepcopy(SPEC)
    preview = schema.preview_collector(original, CODE)
    original["columns"].reverse()
    original["dependencies"].append("other")
    assert (
        preview == schema.preview_collector(SPEC, CODE)
        and preview["pin"] != schema.preview_collector(original, CODE)["pin"]
    )


def test_normal_script():
    code = 'import os\nimport thirdparty as client\n\ndef collect():\n    key = "day"\n    token=os.getenv("TOKEN")\n    return client.rows(key,token)\n'
    assert outcome(code=code) == "accepted"


def test_defaults():
    variants = [
        "def fetch(api_key='synthetic'): pass",
        "def fetch(*, password='synthetic'): pass",
        "def fetch():\n    return 'Bearer synthetic_key_fixture'",
    ]
    assert [outcome(code=CODE + text) for text in variants] == ["INVALID_SCRIPT"] * len(variants)
