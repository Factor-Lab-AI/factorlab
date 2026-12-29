"""Static boundary checks: L2 and L3 never import each other or other layers."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]


def _imported_modules(statement: str) -> set[str]:
    code = (
        "import sys;"
        f"{statement};"
        "print('\\n'.join(sorted(sys.modules)))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return {line.strip() for line in result.stdout.splitlines() if line.strip()}


def test_mining_import_does_not_load_other_layers():
    modules = _imported_modules("import factorlab.mining.pipeline")
    assert "factorlab.mining.pipeline" in modules
    forbidden = ("factorlab.training", "factorlab.strategy", "factorlab.simulation",
                 "factorlab.production", "factorlab.web")
    assert not any(
        name == prefix or name.startswith(prefix + ".")
        for name in modules for prefix in forbidden
    )


def test_training_import_does_not_load_mining_or_other_layers():
    modules = _imported_modules("import factorlab.training.pipeline")
    assert "factorlab.training.pipeline" in modules
    forbidden = ("factorlab.mining", "factorlab.strategy", "factorlab.simulation",
                 "factorlab.production", "factorlab.web")
    assert not any(
        name == prefix or name.startswith(prefix + ".")
        for name in modules for prefix in forbidden
    )
