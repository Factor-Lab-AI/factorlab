"""A manual alias cannot impersonate a catalog choice or erase its revision."""
import json

import pytest

from factorlab.jobs import providers


def test_http_requires_catalog_revision_for_registered_alias(monkeypatch, tmp_path):
    monkeypatch.setenv('FACTORLAB_HTTP_MODELS', json.dumps({
        "LOCAL": [{"id":"small", "efforts":["low"]}],
    }))
    monkeypatch.setenv('FACTORLAB_LOCAL_BASE_URL', 'http://localhost:9000/v1')
    monkeypatch.delenv('FACTORLAB_CHANNELS_FILE', raising=False)
    alias = dict(name="one", mode="compatible", provider="LOCAL", model="other")
    def denied(item):
        try:
            providers.validate(item)
        except ValueError:
            return True
        return False
    assert denied(alias)
    assert denied(dict(alias, model="small"))
    rev = next(providers._http())["revision"]
    listed = dict(alias, model="small", effort="low", revision=rev)
    assert not denied(listed)
    assert denied(dict(listed, effort="high"))
    assert denied(dict(listed, model="other"))
    assert denied(dict(listed, revision="a"*64))
    assert denied(dict(alias, provider="CODEX"))
    assert not denied(dict(alias, provider="FREE"))
    assert not denied(dict(alias, mode="manual"))
    assert not providers.check(dict(alias, id="profile"))["ready"]
    path = tmp_path / "registered.json"
    path.write_text(json.dumps({"commands":[dict(provider="FREE", name="Local",
        executable="/no/such/executable", args=[], models=[dict(id="other",efforts=[])], timeout_s=5)]}))
    monkeypatch.setenv("FACTORLAB_CHANNELS_FILE",str(path))
    assert denied(dict(alias, provider="FREE"))
    monkeypatch.setenv('FACTORLAB_LOCAL_BASE_URL', 'http://localhost:9001/v1')
    assert not providers.check(dict(listed, id="profile"))["ready"]


@pytest.mark.parametrize("raw", [
    "{", "[]", '{"LOCAL":[]}', '{"LOCAL":1}', '{"lower":[{}]}',
    '{"LOCAL":[{"id":"a","efforts":["bad effort"]}]}',
    '{"LOCAL":[{"id":"a","efforts":[]},{"id":"a","efforts":[]}]}',
])
def test_malformed_http_registration_does_not_appear_in_the_catalog(monkeypatch, raw):
    monkeypatch.setenv("FACTORLAB_HTTP_MODELS", raw)
    assert list(providers._http()) == []


def test_incomplete_profiles_cannot_be_run(monkeypatch):
    monkeypatch.delenv("FACTORLAB_HTTP_MODELS", raising=False)
    monkeypatch.delenv("FACTORLAB_CHANNELS_FILE", raising=False)
    monkeypatch.delenv("FACTORLAB_LOCAL_BASE_URL", raising=False)
    alias = dict(id="api", name="Alias", provider="LOCAL", mode="compatible", model="unit")
    for bad in (dict(model=".."), dict(mode="command"), dict(mode="cli"),
                dict(model=True), dict(provider=[]), dict(provider="invalid")):
        with pytest.raises(ValueError, match="INVALID_PROFILE"):
            providers.validate(alias | bad)
    with pytest.raises(ValueError, match="CHANNEL_UNKNOWN"):
        providers.validate(dict(alias, effort="", revision="0"*64))
    with pytest.raises(ValueError, match="INVALID_TEAM"):
        providers.verify_team({"roles": {}, "confirm_calls": True}, None)
    monkeypatch.setenv("FACTORLAB_ENABLE_MODEL_CALLS", "1")
    assert providers.smoke(alias) == {"ok": True, "ready": False, "reason": "TEST_FAILED"}
