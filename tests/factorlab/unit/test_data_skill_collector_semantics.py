"""Red-first coverage for collector delivery semantics, time columns and the local sample."""

import json
import re
import subprocess
import sys
from pathlib import Path

from factorlab.production.collectors import preview_collector

SKILL_ROOT = Path(__file__).resolve().parents[3] / "skills/factorlab-data"


def _samples():
    text = SKILL_ROOT.joinpath("references/collector.md").read_text(encoding="utf-8")
    return [json.loads(block) for block in re.findall(r"```json\n(.*?)\n```", text, flags=re.S)]


def test_collector_delivery_time_column_and_local_sample(tmp_path):
    skill = SKILL_ROOT.joinpath("SKILL.md").read_text(encoding="utf-8")
    collector = SKILL_ROOT.joinpath("references/collector.md").read_text(encoding="utf-8")
    split = skill.split("## 先分流：新建采集脚本，还是研究接入", 1)[1].split("\n## ", 1)[0]
    problems = []

    for phrase in ("真实 `collect()` 采集", "后才算交付", "采集成功才算交付", "必须实际采集"):
        if phrase in split:
            problems.append(f"skill contradiction: {phrase}")
    for phrase in ("只产出", "结构化方案", "待用户审阅确认", "save_collector", "另行授权"):
        if phrase not in split:
            problems.append(f"skill missing: {phrase}")

    if "成对" in skill or "成对" in collector:
        problems.append("paired time column wording")
    if "不需要任何第三方依赖" in collector:
        problems.append("blanket dependency claim")
    for phrase in ("`day`", '"time_column": null', '"time_column":null'):
        if phrase not in collector:
            problems.append(f"collector missing: {phrase}")
    if not re.search(r"按实际来源|按来源实际|实际所需的?依赖", collector):
        problems.append("dependencies must follow the actual source")

    samples = _samples()
    if len(samples) != 1:
        problems.append(f"expected one json sample, got {len(samples)}")
    else:
        sample = samples[0]
        spec, code = sample.get("spec"), sample.get("code")
        if sample.get("kind") != "collector" or not isinstance(code, str):
            problems.append("sample is not a collector object")
        else:
            try:
                preview_collector(spec, code)
            except ValueError as exc:
                problems.append(f"sample rejected: {exc}")
            seen = []
            for name, text in (
                ("a", "2025-01-02,10.5\n2025-01-03,11.0\n"),
                ("b", "2025-02-04,20.25\n2025-02-05,21.0\n2025-02-06,22.0\n"),
            ):
                folder = tmp_path / name
                folder.mkdir()
                (folder / "collect.py").write_text(code, encoding="utf-8")
                (folder / "quotes.csv").write_text(text, encoding="utf-8")
                run = subprocess.run(
                    [sys.executable, "-B", "-c",
                     "import json,runpy; print(json.dumps(runpy.run_path('collect.py', run_name='__collector__')['collect'](), ensure_ascii=False))"],
                    cwd=folder, capture_output=True, text=True, check=False,
                )
                if run.returncode:
                    problems.append(f"sample run failed: {run.stderr.strip().splitlines()[-1:]}")
                    break
                rows = json.loads(run.stdout)
                if len(rows) != len(text.strip().splitlines()):
                    problems.append(f"sample rows {len(rows)} != input lines {len(text.strip().splitlines())}")
                    break
                seen.append(json.dumps(rows, sort_keys=True))
            if len(seen) == 2 and seen[0] == seen[1]:
                problems.append("sample output does not change with local input")
            text_all = json.dumps(spec, ensure_ascii=False)
            if "BlueFeed" in text_all or "AAA" in code or "1.5" in code:
                problems.append("sample still fakes market quotes")

    assert not problems, "; ".join(problems)
