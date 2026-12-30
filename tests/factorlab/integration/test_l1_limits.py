"""Negative cases at the L1 Skill, request and receipt boundaries."""

import copy
import json
from pathlib import Path

import pytest
from test_l1_authoring import as_files, boot, post, request, save
from test_l1_inference import channel as channel
from test_project_studio import client, open_app
from test_project_studio import original as original
from test_project_studio import workspace as workspace

from factorlab.six.authoring import inputs, planner


def test_skill_must_be_project_packaged_and_digest_checked(tmp_path, monkeypatch):
    normal = inputs.skill()
    fake = tmp_path / "site-packages/factorlab/six/authoring/inputs.py"
    root = tmp_path / "site-packages/factorlab/data_skill"
    root.mkdir(parents=True)
    monkeypatch.setattr(inputs, "__file__", str(fake))
    with pytest.raises(ValueError, match="PRODUCTION_SKILL_UNAVAILABLE"):
        inputs.skill()
    (root / "SKILL.md").write_text(normal["instructions"])
    (root / "references").mkdir()
    (root / "references/daily-csv.md").write_text("invalid digest")
    with pytest.raises(ValueError, match="PRODUCTION_SKILL_UNAVAILABLE"):
        inputs.skill()
    (root / "references/daily-csv.md").write_text(normal["fields"])
    try:
        inputs.skill()
        missing_collector_rejected = False
    except ValueError as error:
        missing_collector_rejected = str(error) == "PRODUCTION_SKILL_UNAVAILABLE"
    assert missing_collector_rejected
    source_root = Path(__file__).resolve().parents[3] / "skills/factorlab-data"
    (root / "references/collector.md").write_bytes((source_root / "references/collector.md").read_bytes())
    assert inputs.skill() == normal


@pytest.mark.parametrize(
    "value",
    [
        {"symbols": []},
        {"symbols": ["A", "A"]},
        {"symbols": ["A", 42]},
        {"symbols": ["a/b"]},
        {"start": "2025-02-29"},
        {"start": "2026-2-4"},
        {"days": False},
        {"rebuild": "yes"},
        {"rename": {"wrong": "sid", "again": "sid"}},
        {"rename": {"bad name": "sid"}},
        {"rename": "a"},
        {"start": 1234},
        {"unknown": 5},
        {"delay_minutes": 1441},
        {"symbols": ["A"] * 33},
        {"days": 5, "append_days": 5},
    ],
)
def test_model_types_have_no_coercion(value):
    with pytest.raises(ValueError, match="^CHANNEL_OUTPUT_SCHEMA_INVALID$"):
        planner._reply(json.dumps({"recipe": value}))


def test_accepted_decision_options():
    recipe = dict(symbols=["A", "002"], start="2025-03-01", days=75, delay_minutes=4)
    assert planner._reply(json.dumps({"recipe": recipe})) == {"recipe": recipe}
    rename = {"recipe": {"rename": {"ticker": "sid"}}}
    assert planner._reply(json.dumps(rename)) == rename
    for raw in (
        '{"question":"password=PRIVATE_SENTINEL"}',
        '{"question":"<script>"}',
        '{"question":"file:///PRIVATE_SENTINEL"}',
        '{"recipe":{}}',
    ):
        with pytest.raises(ValueError, match="^CHANNEL_OUTPUT_SCHEMA_INVALID$"):
            planner._reply(raw)


def test_note_alias_and_csv_reader_rejections(workspace):
    rows = as_files(workspace[0])
    cases = [
        ("bad.csv", "x"),
        ("map.md", "x=unknown alias"),
        ("map.txt", " =sid"),
        ("map.txt", "   "),
        ("map.txt", "\nmissing=sid\n"),
        ("map.md", "sid=sid\nsid=bar_end"),
        ("map.txt", "sid=\0id"),
    ]
    for name, content in cases:
        with pytest.raises(ValueError, match="PRODUCTION_INPUT_INVALID"):
            inputs.attachments([*rows, dict(name=name, content=content)], "csv")
    for text in ('"sid', "sid,sid\nA,B\n", "sid\n", "sid\n" + ("A\n" * 20001)):
        with pytest.raises(ValueError, match="PRODUCTION_INPUT_INVALID"):
            inputs.attachments([rows[0] | dict(content=text), *rows[1:]], "csv")
    assert inputs.attachments(
        [*rows, dict(name="field.txt", content="\n  sid=sid \n")], "csv"
    ).mapping == {"sid": "sid"}


def test_skill_parameter_caps_and_unsupported_input(workspace):
    app = open_app(workspace)
    with client(app) as c:
        info = boot(c)
        payload = request(info)
        for part, value, error in (
            ("effort", "max", "CHANNEL_EFFORT_UNAVAILABLE"),
            ("model", "unit", "CHANNEL_MODEL_UNAVAILABLE"),
            ("revision", "a" * 64, "CHANNEL_REVISION_STALE"),
            ("provider", "LAB", "INVALID_PROFILE"),
        ):
            post(c, "generate", payload | dict(model=payload["model"] | {part: value}), code=error)
        post(c, "generate", payload | dict(message="从网页读取实时行情"), code="PRODUCTION_UNSUPPORTED")
        post(c, "generate", payload | dict(files=as_files(workspace[0])), code="PRODUCTION_INPUT_INVALID")
        post(c, "generate", payload | dict(confirm_calls=True), code="INVALID_PROFILE")
        assert c.get("/api/studio/production/" + info["base"] + "?raw=1").status_code == 422
        for query in ("page=0", "page=1&page=2", "page_size=102", "file=secrets"):
            assert c.get("/api/studio/production/table?" + query).status_code == 422
        assert boot(c) == info


def test_header_rejection_and_request_replay_do_not_disclose_inputs(channel, monkeypatch, workspace):
    app, c, p, out, log = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    files = as_files(workspace[0])
    files[0]["content"] = files[0]["content"].replace("volume", "secret", 1)
    post(c, "generate", p | dict(files=files, source="csv"), code="PRODUCTION_INPUT_INVALID")
    assert not log.exists()
    out.write_text('{"question":"请确认日期范围"}')
    question = post(c, "generate", p, "question1")
    assert post(c, "generate", p, "question1") == question
    assert len(log.read_text().splitlines()) == 1
    with app.state.studio.registry._db() as db:
        raw = " ".join(db.iterdump())
    assert "请确认日期范围" not in raw and p["message"] not in raw
    assert "2025-01-06T09" not in raw and "secret" not in raw


def test_csv_mapping_and_reports_are_validated_before_save(channel, monkeypatch, workspace):
    app, c, p, out, log = channel
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    files = as_files(workspace[0])
    files[0]["content"] = files[0]["content"].replace("volume", "shares", 1)
    out.write_text('{"recipe":{"rename":{"shares":"volume"}}}')
    d = post(c, "generate", p | dict(files=files, source="csv"))["preview"]
    assert d["rows"] == 240
    before = boot(c)
    changed = copy.deepcopy(files)
    changed[0]["content"] = changed[0]["content"].replace("A\r\n", "Z\r\n", 1)
    post(
        c,
        "generate",
        p | dict(files=changed, source="csv", prior=d["draft_id"]),
        code="PRODUCTION_INVALID_DRAFT",
    )
    assert len(log.read_text().splitlines()) == 1 and boot(c) == before


def test_invalid_config_wont_record_a_private_value(workspace):
    app = open_app(workspace)
    with client(app) as c:
        info = boot(c)
        p = request(info)
        attempted = p | dict(model=p["model"] | dict(provider="PRIVATE_SENTINEL"))
        post(c, "generate", attempted, code="INVALID_PROFILE")
        with app.state.studio.registry._db() as db:
            assert "PRIVATE_SENTINEL" not in " ".join(db.iterdump())


def test_expiring_memory_never_approves_or_reissues_retired_drafts(workspace):
    app = open_app(workspace)
    with client(app) as c:
        info = boot(c)
        p = request(info)
        first = post(c, "generate", p, "previous")["preview"]
        service = app.state.studio.production
        root = service.drafts[first["draft_id"]].root()
        assert root.is_dir()
        for index in range(16):
            service._remember(service.drafts, str(index), object())
        assert not root.exists()
        post(c, "save", save(info, first), code="PRODUCTION_INVALID_DRAFT")
        post(c, "generate", p, "previous", code="PRODUCTION_INVALID_DRAFT")


def test_no_implicit_external_calls_in_demo(channel, monkeypatch):
    _, c, p, _, calls = channel
    monkeypatch.setenv("FACTORLAB_DEMO_AGENT_DIRS", "[]")
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    post(c, "generate", p, code="MODEL_CALLS_DISABLED")
    assert not calls.exists()


def test_save_and_followup_recheck_skill_bytes(workspace, monkeypatch):
    app = open_app(workspace)
    with client(app) as c:
        info = boot(c)
        p = request(info)
        draft = post(c, "generate", p)["preview"]
        with monkeypatch.context() as patch:
            patch.setitem(inputs.SKILL_FILES, "SKILL.md", "0" * 64)
            assert c.get("/api/studio/production").json()["code"] == "PRODUCTION_SKILL_UNAVAILABLE"
            post(c, "save", save(info, draft), code="PRODUCTION_SKILL_UNAVAILABLE")
            post(c, "generate", p | dict(prior=draft["draft_id"]), code="PRODUCTION_SKILL_UNAVAILABLE")
        assert boot(c) == info


def test_damaged_wheel_cannot_use_adjacent_source_documents(tmp_path, monkeypatch):
    """A stray pyproject.toml next to a damaged installation is not a source checkout."""
    normal = inputs.skill()
    site = tmp_path / "site-packages"
    fake = site / "factorlab/six/authoring/inputs.py"
    accidental = site / "skills/factorlab-data"
    (accidental / "references").mkdir(parents=True)
    (site / "pyproject.toml").write_text("[project]\nname='other'")
    (accidental / "SKILL.md").write_text(normal["instructions"])
    (accidental / "references/daily-csv.md").write_text(normal["fields"])
    monkeypatch.setattr(inputs, "__file__", str(fake))
    with pytest.raises(ValueError, match="PRODUCTION_SKILL_UNAVAILABLE"):
        inputs.skill()
