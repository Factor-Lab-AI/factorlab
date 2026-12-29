"""The automatic bridge and manual stages share the note limit."""

import json
from unittest.mock import patch

import pytest

from factorlab.jobs import bridge
from factorlab.jobs.bridge_proposal import parse_proposal
from factorlab.six.planning import check_reply, stage_fields


def _reply(proposal, allowed, *, version=2):
    profile = dict(id="m", name="stub", provider="LOCAL", model="fixture", mode="compatible")
    handoff = dict(handoff_id="test", context=dict(iteration=1, binding={"version": version}),
                   allowed_params=allowed)
    config = dict(layer="L2", dataset="project", params={}, seed=1)
    response = json.dumps({"choices": [{"message": {"content": json.dumps(proposal)}}]}).encode()
    with patch.dict("os.environ", {"FACTORLAB_LOCAL_BASE_URL": "http://127.0.0.1:1234/v1"}), \
            patch.object(bridge, "_post_json", return_value=response):
        return bridge.request_proposal(profile, handoff, config)


def test_only_project_stage_notes_get_the_larger_limit():
    note = {"note": "a" * 201}
    spec = {"note": {"type": "str"}}
    try:
        parse_proposal(json.dumps(note), spec)
    except ValueError:
        blocked = True
    else:
        blocked = False
    assert blocked
    with pytest.raises(ValueError, match="proposal rejected"):
        _reply(note, spec, version=1)
    assert _reply(note, spec) == note


def _accepts(role, note):
    allowed = stage_fields(role, {}, {})
    proposal = {"note": note}
    if role == "reviewer":
        proposal["approve"] = True
    context = {"role": role, "binding": {"allowed": allowed}}
    try:
        check_reply({}, context, proposal, {})
    except ValueError:
        manual = False
    else:
        manual = True
    try:
        automatic = _reply(proposal, allowed) == proposal
    except ValueError:
        automatic = False
    return manual, automatic


def test_stage_note_length_matches_the_manual_contract():
    assert _accepts("lead", "字" * 201) == (True, True)
    for role in ("lead", "analyst", "reviewer", "researcher", "engineer"):
        for n in (200, 201, 500, 501):
            assert _accepts(role, "字" * n) == (n <= 500, n <= 500)
    assert _reply({'approve': True}, stage_fields("reviewer", {}, {})) == {"approve": True}


@pytest.mark.parametrize("key, enum", [("note", True), ("window", True), ("window", False)])
def test_string_parameters_keep_the_200_character_limit(key, enum):
    value = "a" * 201
    spec = {"type": "str"}
    if enum:
        spec["enum"] = [value]
    with pytest.raises(ValueError):
        _reply({key: value}, {key: spec})


@pytest.mark.parametrize("prefix", ["\n", "`", "/tmp/", "file://", "C:/", "~/", "\\"])
def test_long_notes_still_go_through_the_content_filter(prefix):
    assert not _accepts("lead", prefix + "a" * 300)[1]
