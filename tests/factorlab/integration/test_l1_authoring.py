"""The public Studio command boundary, using only pinned synthetic projects."""

from __future__ import annotations

import csv
import hashlib
import io
import uuid
from concurrent.futures import ThreadPoolExecutor

from test_project_studio import client, open_app
from test_project_studio import original as original
from test_project_studio import workspace as workspace

from factorlab.io.artifacts import describe, read_rows
from factorlab.project import load_project
from factorlab.runs import execute, verify


def boot(c):
    reply = c.get("/api/studio/production")
    assert reply.status_code == 200, reply.text
    info = reply.json()
    assert info["skill"]["name"] == "factorlab-data"
    assert len(info["skill"]["sha256"]) == 64
    return info


def post(c, action, payload, key=None, code=None):
    res = c.post(
        "/api/studio/production",
        json={
            "command_id": key or uuid.uuid4().hex,
            "action": action,
            "payload": payload,
        },
    )
    assert "PRIVATE_SENTINEL" not in res.text
    doc = res.json()
    if code:
        assert 400 <= res.status_code < 500 and doc["code"] == code, res.text
    else:
        assert res.status_code == 200 and doc["ok"] is True, res.text
    return doc


def request(info, **updates):
    return (
        dict(
            run_id=info["run_id"],
            revision=info["revision"],
            mode="new",
            release=info["current"],
            source="sample",
            message="生成 60 个交易日的合成行情",
            files=[],
            prior="",
            model=dict(
                provider="LOCAL_RECIPE",
                mode="local",
                model="local-fast",
                effort="medium",
                revision=info["local"]["revision"],
            ),
            confirm_calls=False,
        )
        | updates
    )


def save(info, draft):
    return dict(
        run_id=info["run_id"],
        revision=info["revision"],
        draft_id=draft["draft_id"],
        digest=draft["digest"],
        confirm=True,
    )


def version_root(app, sha):
    return app.state.studio.state / "production" / "versions" / sha


def as_files(root):
    data = load_project(root).source()
    result = []
    for table in ("bars", "membership", "sessions"):
        rows = getattr(data, table)
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=list(rows[0])[::-1])
        writer.writeheader()
        writer.writerows(rows)
        result.append(dict(name=table + ".csv", content="\ufeff" + out.getvalue()))
    return result


def change_volume(files, value):
    # "volume" is first in this fixture. Match the field by name, not punctuation.
    item = next(f for f in files if f["name"] == "bars.csv")
    rows = list(csv.reader(io.StringIO(item["content"].removeprefix("\ufeff"))))
    index = next(i for i, name in enumerate(rows[0]) if name in ("volume", "shares"))
    assert rows[1][index] == "1000"
    rows[1][index] = str(value)
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    item["content"] = "\ufeff" + out.getvalue()
    assert str(value) in item["content"]


def test_create_publish_reopen_and_consume_independently(workspace):
    root, dist = workspace
    before = verify(root).summary
    marker = (root / "artifacts/current.json").read_bytes()
    original_code = (root / "production/prices.py").read_bytes()
    app = open_app(workspace)
    with client(app) as c:
        info = boot(c)
        assert info["revision"] == 0 and info["base"] == info["current"]
        assert info["releases"] == [] and info["base"] in before["releases"].values()
        payload = request(info)
        page = post(c, "generate", payload, "round1")
        assert page == post(c, "generate", payload, "round1")
        assert page["status"] == "ready"
        d = page["preview"]
        assert (d["days"], d["symbols"], d["rows"]) == (60, 4, 240)
        assert d["sample"] and d["script"] and "def build(" in d["script"]
        assert {"artifact.sqlite", "manifest.json"} <= {f["name"] for f in d["files"]}
        assert boot(c)["current"] == info["current"]
        cmd = save(info, d)
        for bad in (False, 1, "true"):
            post(c, "save", cmd | {"confirm": bad}, code="INVALID_COMMAND")
        post(c, "save", cmd | {"digest": "0" * 64}, code="PRODUCTION_INVALID_DRAFT")
        result = post(c, "save", cmd, "save1")
        assert post(c, "save", cmd, "save1") == result
        assert result["revision"] == 1
        sha = result["release"]["release_sha256"]
        assert sha == d["release_sha256"] == boot(c)["current"]
        assert result["release"]["name"] == "sample_daily"
        assert (root / "artifacts/current.json").read_bytes() == marker
        assert (root / "production/prices.py").read_bytes() == original_code
        assert verify(root).summary == before
        v = version_root(app, sha)
        public = v / "published" / "dataset" / d["name"] / d["version"]
        assert describe(public, expected_sha=sha)["kind"] == "dataset"
        assert len(read_rows(public, "bars", columns=["sid"])) == 240
        for item in d["files"]:
            raw = (public / item["name"]).read_bytes()
            assert item["bytes"] == len(raw) and hashlib.sha256(raw).hexdigest() == item["sha256"]
        project = load_project(v / "project")
        assert project.config["source"]["id"] == d["name"]
        assert (project.root / "production" / (d["module"] + ".py")).read_text() == d["script"]
        built = project.source()
        assert len(built.bars) == 240 and built.name == "sample_daily"
        assert execute(project).summary["fills"] == 28
        assert verify(root).summary == before
    with client(open_app(workspace)) as c:
        assert boot(c)["current"] == sha
        data = c.get(
            "/api/studio/production/table",
            params={
                "release_sha256": sha,
                "table": "bars",
                "page": 2,
                "page_size": 15,
            },
        ).json()
        assert data["total"] == 240 and len(data["items"]) == 15
        assert c.get("/api/studio/production/" + sha).json()["script"] == d["script"]
        assert (
            c.get(
                "/api/artifacts/table",
                params={
                    "release_sha256": info["base"],
                    "table": "bars",
                },
            ).json()["total"]
            == 240
        )


def test_edit_several_rounds_preserves_baseline_and_open(workspace):
    app = open_app(workspace)
    with client(app) as c:
        info = boot(c)
        old = c.get("/api/studio/production/" + info["base"]).json()
        assert old["name"] == "prices" and old["rows"] == 240
        p = request(info, mode="edit", source="current", message="追加 5 个交易日")
        d = post(c, "generate", p)["preview"]
        assert d["days"] == 65 and d["rows"] == 260 and d["previous"]["rows"] == 240
        assert d["parent"] == info["base"] and d["previous_script"] != d["script"]
        update = p | dict(prior=d["draft_id"], message="收盘后 3 分钟才可知")
        d2 = post(c, "generate", update)["preview"]
        assert d2["rows"] == 260
        post(c, "save", save(info, d), code="PRODUCTION_INVALID_DRAFT")
        saved = post(c, "save", save(info, d2))["release"]
        assert saved["parent"] == info["base"] and saved["name"] == "prices"
        path = version_root(app, saved["release_sha256"]) / "published/dataset/prices" / saved["version"]
        bars = read_rows(
            path,
            "bars",
            columns=["sid", "available_at", "open_at", "open_available_at", "execution_open"],
        )
        assert len(bars) == 260 and all("T16:03:" in b["available_at"] for b in bars)
        assert all(x["open_at"] == x["open_available_at"] for x in bars)
        assert len(read_rows(path, "execution", columns=["sid"])) == 260
        assert c.get("/api/studio/production/" + info["base"]).json() == old
        second = boot(c)
        d3 = post(c, "generate", request(second, mode="edit", source="current", message="重新生成产物"))[
            "preview"
        ]
        assert d3["name"] == "prices" and d3["rows"] == 260 and d3["version"] != saved["version"]


def test_csv_reads_contents_and_preserves_text_ids(workspace):
    app = open_app(workspace)
    with client(app) as c:
        info = boot(c)
        files = as_files(workspace[0])
        for f in files:
            f["content"] = f["content"].replace(",B\r\n", ",001\r\n")
        files[0]["content"] = files[0]["content"].replace("volume", "shares")
        files.append(dict(name="mapping.md", content="shares=volume"))
        payload = request(info, source="csv", message="导入 CSV 行情", files=files)
        first = post(c, "generate", payload)["preview"]
        assert first["name"] == "csv_daily" and first["rows"] == 240
        change_volume(files, 912345)
        d = post(c, "generate", payload)["preview"]
        assert d["release_sha256"] != first["release_sha256"]
        result = post(c, "save", save(info, d))["release"]
        path = (
            version_root(app, result["release_sha256"])
            / "published/dataset/csv_daily"
            / result["version"]
        )
        bars = read_rows(path, "bars", columns=["sid", "volume"])
        assert "001" in {x["sid"] for x in bars}
        assert 912345 in {x["volume"] for x in bars}


def test_scope_order_and_stale_publication(workspace):
    app = open_app(workspace)
    with client(app) as a, client(app) as b:
        info = boot(a)
        payload = request(info)
        d = post(a, "generate", payload, "known")["preview"]
        post(a, "generate", payload | dict(message="调整"), "known", "IDEMPOTENCY_CONFLICT")
        post(b, "save", save(info, d), code="PRODUCTION_INVALID_DRAFT")
        post(b, "generate", payload | dict(prior=d["draft_id"]), code="PRODUCTION_INVALID_DRAFT")
        post(b, "generate", payload | dict(release="f" * 64), code="PRODUCTION_SCOPE")
        post(a, "generate", payload | dict(run_id="f" * 64), code="PRODUCTION_SCOPE")
        assert a.get("/api/studio/production/" + "f" * 64).is_error
        assert a.get("/api/studio/production?path=user").is_error
        second = post(b, "generate", payload)["preview"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = [
                pool.submit(
                    c.post,
                    "/api/studio/production",
                    json=dict(command_id=key, action="save", payload=save(info, x)),
                )
                for c, x, key in ((a, d, "s1"), (b, second, "s2"))
            ]
        assert sorted(f.result().status_code for f in replies) == [200, 409]
        assert len(boot(a)["releases"]) == 1
        assert any(row["resource"] == "production" for row in a.get("/api/studio/records").json())
        post(a, "generate", payload, code="STALE_REVISION")


def test_rejects_malformed_commands_and_attachments(workspace):
    app = open_app(workspace)
    with client(app) as c:
        info = boot(c)
        p = request(info)
        for change in (
            dict(revision=False),
            dict(mode="run"),
            dict(source="path"),
            dict(message=" "),
            dict(message="a" * 2401),
            dict(confirm_calls=0),
            dict(model=[]),
            dict(files={}),
            dict(script="arbitrary"),
            dict(prior=42),
        ):
            post(c, "generate", p | change, code="INVALID_COMMAND")
        for name, content in (
            ("../bars.csv", "x"),
            ("bars.csv", ""),
            ("data.sqlite", "x"),
            ("bars.csv", "a" * 790000),
            ("field.txt", "a" * 4097),
            ("bars.csv", "a\0"),
        ):
            post(
                c,
                "generate",
                p | dict(source="csv", files=[dict(name=name, content=content)]),
                code="PRODUCTION_INPUT_INVALID",
            )
        one = dict(name="bars.csv", content="sid\nA")
        post(c, "generate", p | dict(source="csv", files=[one, one]), code="PRODUCTION_INPUT_INVALID")
        post(c, "generate", p | dict(source="csv", files=[one]), code="PRODUCTION_FILES_REQUIRED")
        post(c, "generate", p | dict(message="生成 10 个交易日的合成行情"), code="PRODUCTION_WINDOW")
        for value in ("manual", "javascript", ""):
            post(c, "generate", p | dict(model=p["model"] | dict(mode=value)), code="INVALID_PROFILE")
        post(c, "remove", {}, code="INVALID_COMMAND")
        assert boot(c)["releases"] == []
        assert (
            c.post(
                "/api/studio/production",
                content=b" " * 1048577,
                headers={"content-type": "application/json"},
            ).status_code
            == 413
        )
        assert c.get("/api/studio/production/table").is_error
