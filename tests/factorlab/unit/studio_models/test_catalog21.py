"""A role option must map to exactly one provider and transport."""

import json

from factorlab.jobs import channels, providers


def test_ambiguous_provider_preserves_local_choice(monkeypatch):
    local = dict(provider="LAB", mode="command", name="本机命令")
    monkeypatch.setattr(channels, "catalog", lambda: [local])
    models = [dict(id="tiny", efforts=["low"])]
    monkeypatch.setenv(
        "FACTORLAB_HTTP_MODELS", json.dumps({"LAB": models, "REMOTE": models})
    )
    items = providers.catalog()
    assert [(p["provider"], p["mode"]) for p in items] == [
        ("LAB", "command"),
        ("REMOTE", "compatible"),
    ]
    assert items[0] == local


def test_channel_listing_stays_behind_the_runtime_port(monkeypatch):
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from factorlab.web.six.studio import mount

    monkeypatch.setattr(providers, "catalog", lambda: [{"provider": "WRONG"}])
    app = FastAPI()
    expected = [{"provider": "FIXTURE"}]
    mount(app, SimpleNamespace(channels=lambda: expected))
    with TestClient(app) as client:
        assert client.get("/api/studio/channels").json() == expected
