"""A portable analysis skill must use the installed local CLI without reading business files."""

import re
import subprocess
import sys
from pathlib import Path

import yaml

from factorlab.__main__ import _parser
from factorlab.diagnostics import bind, emit

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills/factorlab-logs"


def test_logs_skill_uses_the_public_command_with_valid_filters():
    instructions = SKILL / "SKILL.md"
    assert instructions.is_file(), "A log triage Skill must be selectable in a business workspace"
    _, header, body = instructions.read_text().split("---", 2)
    doc = yaml.safe_load(header)
    assert doc["name"] == "factorlab-logs" and "日志" in doc["description"]
    entry = yaml.safe_load((SKILL / "agents/openai.yaml").read_text())["interface"]
    assert "$factorlab-logs" in entry["default_prompt"]
    examples = re.findall(r"^\.venv/bin/factorlab logs (.+)$", body, re.M)
    assert examples
    for example in examples:
        args = _parser().parse_args(["logs", *example.split()])
        assert args.command == "logs"
    assert all(
        flag in body
        for flag in [
            "--trace-id",
            "--code",
            "--component",
            "--since",
            "corrupt_lines",
            "partial",
            "unknown_count",
        ]
    )
    assert "只读" in body and "不重试" in body and "原始" in body


def test_example_is_executable_outside_the_checkout_without_side_effects(wheel, tmp_path):
    project = tmp_path / "analysis project"
    subprocess.run(
        [
            sys.executable,
            "-I",
            ROOT / "skills/factorlab-init/scripts/create.py",
            project,
            "--wheel",
            wheel,
            "--offline",
        ],
        cwd=tmp_path,
        check=True,
        timeout=220,
    )
    import json

    run = json.loads((project / "artifacts/current.json").read_bytes())["run_id"]
    with bind(project, run_id=run) as trace_id:
        assert emit(
            "model.result",
            level="ERROR",
            code="CHANNEL_OUTPUT_PARSE_FAILED",
            layer="L2",
            operation="hypothesis",
            result_type="invalid",
            result_kind="failure",
            status="failed",
        )
        assert emit(
            "api.command",
            level="ERROR",
            code="CHANNEL_OUTPUT_PARSE_FAILED",
            resource="hypotheses",
            action="generate",
        )
    logs = project / "artifacts/logs"
    original = {f.name: f.read_bytes() for f in logs.iterdir()}
    result = subprocess.run(
        [project / ".venv/bin/factorlab", "logs", "--project", project, "--trace-id", trace_id],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=10,
        check=True,
    )
    data = json.loads(result.stdout)
    assert data["trace"]["count"] == 2
    assert data["models"]["cost_usd"]["known_total"] is None
    assert data["models"]["by_result"]["failure"] == 1
    assert {f.name: f.read_bytes() for f in logs.iterdir()} == original
