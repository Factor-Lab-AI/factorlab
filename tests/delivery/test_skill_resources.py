"""The packaged wheel must carry every factorlab-data Skill reference file."""

from pathlib import Path
from zipfile import ZipFile

from .conftest import source, build

ROOT = Path(__file__).resolve().parents[2]


def test_fresh_build_packages_collector_reference_bytes(tmp_path):
    source(tmp_path)
    proc = build(tmp_path)
    assert proc.returncode == 0, proc.stdout[-1600:] + proc.stderr[-1600:]
    wheel, = (tmp_path / "dist").glob("*.whl")
    with ZipFile(wheel) as archive:
        key = "factorlab/data_skill/references/collector.md"
        assert key in archive.namelist()
        assert archive.read(key) == (ROOT / "skills/factorlab-data/references/collector.md").read_bytes()
