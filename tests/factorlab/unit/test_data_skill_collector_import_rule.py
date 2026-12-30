"""collector.md's sample must obey its own top-level script contract."""

import ast
import json
import re
import subprocess
import sys
from pathlib import Path

from factorlab.production.collectors import preview_collector

SKILL_ROOT = Path(__file__).resolve().parents[3] / "skills/factorlab-data"


def _allowed(node):
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return False
    if isinstance(node, ast.Expr):
        return isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
    if isinstance(node, ast.Assign):
        return all(isinstance(t, ast.Name) for t in node.targets)
    if isinstance(node, ast.AnnAssign):
        return isinstance(node.target, ast.Name)
    return isinstance(node, ast.FunctionDef) and not node.decorator_list


def test_collector_sample_respects_top_level_contract(tmp_path):
    text = SKILL_ROOT.joinpath("references/collector.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```json\n(.*?)\n```", text, flags=re.S)
    problems = []
    if len(blocks) != 1:
        problems.append(f"expected one json sample, got {len(blocks)}")
    else:
        sample = json.loads(blocks[0])
        spec, code = sample.get("spec"), sample.get("code")
        if sample.get("kind") != "collector" or not isinstance(code, str):
            problems.append("sample is not a collector object")
        else:
            tree = ast.parse(code)
            for node in tree.body:
                if not _allowed(node):
                    problems.append(f"top-level {type(node).__name__} violates contract")
            entries = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "collect"]
            if len(entries) != 1:
                problems.append("collect() missing")
            elif not any(isinstance(n, ast.Import) for n in ast.walk(entries[0])):
                problems.append("sample must import inside collect()")
            try:
                preview_collector(spec, code)
            except ValueError as exc:
                problems.append(f"sample rejected: {exc}")
            seen = []
            for name, csv_text in (
                ("a", "alpha,10.5\nbeta,11.0\n"),
                ("b", "gamma,20.25\ndelta,21.0\nomega,22.0\n"),
            ):
                folder = tmp_path / name
                folder.mkdir()
                (folder / "collect.py").write_text(code, encoding="utf-8")
                (folder / "quotes.csv").write_text(csv_text, encoding="utf-8")
                run = subprocess.run(
                    [sys.executable, "-B", "-c",
                     "import json,runpy; print(json.dumps(runpy.run_path('collect.py', run_name='__collector__')['collect'](), ensure_ascii=False))"],
                    cwd=folder, capture_output=True, text=True, check=False,
                )
                if run.returncode:
                    problems.append(f"sample run failed: {run.stderr.strip().splitlines()[-1:]}")
                    break
                rows = json.loads(run.stdout)
                if len(rows) != len(csv_text.strip().splitlines()):
                    problems.append(f"sample rows {len(rows)} != input lines")
                    break
                if any(set(row) != {"item", "value"} for row in rows):
                    problems.append("sample rows do not match columns")
                    break
                seen.append(json.dumps(rows, sort_keys=True))
            if len(seen) == 2 and seen[0] == seen[1]:
                problems.append("sample output does not change with local input")
    assert not problems, "; ".join(problems)
