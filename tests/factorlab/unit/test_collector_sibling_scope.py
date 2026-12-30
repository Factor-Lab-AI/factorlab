"""All code below is synthetic text. No script is imported or executed."""
import test_project_collector_core_transaction_ports as fixtures
from factorlab.production import collectors as api
from factorlab.production.collectors import schema, store

project, template, active = fixtures.project, fixtures.template, fixtures.active
SPEC, observe = fixtures.SPEC, fixtures.observe
BAD = """def round_value(raw):
    from fractions import Fraction as Ratio
    return Ratio(raw)

def normalize(raw):
    return Ratio(raw)

def collect():
    return [{"day": str(normalize(2))}]
"""


def test_cross_function_import_is_not_a_global(active):
    root, run, db = active
    scripts = root / "production/collectors"
    records = root / "artifacts/state" / run / "production/collectors"
    previous = api.save_collector(root, SPEC, fixtures.CODE, run_id=run)
    before = api.list_collectors(root, run)
    operations = (
        observe(api.preview_collector, SPEC, BAD),
        observe(api.save_collector, root, SPEC, BAD, run_id=run),
        observe(api.stage_collector, root, SPEC, BAD, run_id=run, tx=db),
    )
    assert operations == ("INVALID_SCRIPT",) * 3, tuple(str(v)[:25] for v in operations)
    assert {p.name for p in scripts.iterdir()} == {previous}
    assert {p.name for p in records.iterdir()} == {previous}
    assert api.list_collectors(root, run) == before


def test_valid_bindings_are_not_sandboxed():
    valid = [
        "from fractions import Fraction as Ratio\n" + BAD,
        "Ratio = 2\n" + BAD,
        "def Ratio(x): return x\n" + BAD,
        BAD.replace("normalize(raw)", "normalize(raw, Ratio)"),
        BAD.replace("return Ratio(raw)", "Ratio = int; return Ratio(raw)"),
        BAD.replace("return Ratio(raw)", "from math import ceil as Ratio; return Ratio(raw)"),
        BAD.replace("Ratio", "int"),
        BAD.replace("Ratio", "__file__"),
        BAD.replace("    from fractions", "    global Ratio\n    from fractions"),
        BAD.replace("    return Ratio(raw)", "    return lambda Ratio: Ratio(raw)"),
        BAD.replace("    return Ratio(raw)", "    return [Ratio for Ratio in raw]"),
        BAD.replace("    return Ratio(raw)", "    x: Ratio\n    return raw"),
        BAD.replace("def normalize(raw):\n    return Ratio(raw)",
                    "def outer(Ratio):\n    def inner(raw): return Ratio(raw)\n    return inner"),
        "def collect():\n    import missing_provider_xyz as local\n    return local.rows()",
    ]
    assert all(isinstance(observe(api.preview_collector, SPEC, code), dict) for code in valid)


def test_registered_failed_script_stays_readable_and_checked(project):
    root, run = project
    pin = schema.digest(schema.canonical(dict(spec=SPEC, script_sha256=schema.digest(BAD.encode()))))
    attempt = dict(status="failed", at="2026-01-01T00:00:00Z", error_code="COLLECTION_FAILED")
    with store.context(root, run) as ctx, store.source(ctx, pin, writer=True, create=True) as fd:
        with ctx.scripts(pin, create=True) as folder:
            store.ensure_script(ctx, fd, folder, dict(pin=pin, script=BAD))
        ctx.commit(fd, dict(spec=SPEC, pin=pin, releases=[], last_attempt=None))
        ctx.commit(fd, dict(spec=SPEC, pin=pin, releases=[], last_attempt=attempt))
    detail = api.get_collector(root, run, pin)
    assert detail["script"] == BAD and detail["last_attempt"] == attempt
    assert api.list_collectors(root, run)[0]["status"] == "failed"
    path = root / detail["script_path"]
    path.write_text(BAD + "# changed\n")
    assert observe(api.get_collector, root, run, pin) == "SOURCE_INTEGRITY"
