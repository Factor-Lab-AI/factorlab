"""Ordinary dialogue prompts stay inside the 32 KiB channel budget.

This is a regression test for the ordinary dialogue branch (request=None), not
proof of collector dispatch; collector dispatch is covered on the M1 selection path.
"""

import json

from factorlab.six.authoring import inputs, planner
from factorlab.six.authoring.inputs import Files

LIMIT = 32 * 1024
TABLES = ("bars", "membership", "sessions", "reports")


def _bytes(prompt: dict) -> int:
    return len(json.dumps(prompt, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8"))


def test_ordinary_dialogue_prompt_with_2400_chinese_characters_stays_within_budget():
    message = "测" * 2400
    files = Files(csv={}, mapping={}, headers={t: ["day", "sid"] for t in TABLES}, counts={t: 400 for t in TABLES})
    payload = dict(
        message=message,
        source="auto",
        mode="new",
        model={"mode": "command", "model": "unit", "effort": "low"},
        confirm_calls=True,
    )
    skill = inputs.skill()
    prompt = planner._prompt(payload, skill, files, {}, None, None)
    size = len(prompt.encode("utf-8"))
    assert size <= LIMIT, f"prompt bytes {size} over {LIMIT}"
