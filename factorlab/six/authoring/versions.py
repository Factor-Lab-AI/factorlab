"""Stage versioned business sources without mutating the active Studio run."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

import tomllib

from factorlab import __version__
from factorlab.api import DailyData
from factorlab.io.artifacts import describe
from factorlab.production.authoring import (
    from_snapshot,
    make_data,
    render_script,
    write_inputs,
)
from factorlab.production.daily import publish_daily
from factorlab.project import Project, digest, safe
from factorlab.runs import Run

from .inputs import Files, require
from .sources import synthetic_data

INVALID_DRAFT = "PRODUCTION_INVALID_DRAFT"
SCOPE = "PRODUCTION_SCOPE"


def _hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inventory(folder: Path) -> str:
    """The independent project's later CLI runs are not inputs to its source."""
    info = {}
    for child in ("project", "published"):
        base = safe(folder, child)
        require(base.is_dir(), INVALID_DRAFT)
        stack = [base]
        while stack:
            for path in stack.pop().iterdir():
                require(not path.is_symlink(), INVALID_DRAFT)
                if path.is_dir():
                    if path.name == "__pycache__" or path == folder / "project/artifacts":
                        continue
                    stack.append(path)
                else:
                    require(path.is_file(), INVALID_DRAFT)
                    info[path.relative_to(folder).as_posix()] = _hash(path)
    return digest(info)


def _toml(value: object) -> str:
    """Registered plugin settings have only inline tables, arrays and JSON scalars."""
    if isinstance(value, dict):
        parts = [f"{json.dumps(k)} = {_toml(v)}" for k, v in value.items()]
        return "{ " + ", ".join(parts) + " }"
    if isinstance(value, list):
        return "[" + ", ".join(map(_toml, value)) + "]"
    return json.dumps(value, allow_nan=False, ensure_ascii=False)


def _project(folder: Path, project: Project, data: DailyData, script: str) -> None:
    # Only copy the registered project input set. Never copy the old production tree,
    # account files, hidden files, credentials or arbitrary paths in the workspace.
    for name, expected in project.files.items():
        if name == "factorlab.toml" or name.startswith("production/"):
            continue
        src = safe(project.root, *name.split("/"))
        dest = safe(folder, *name.split("/"))
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        require(_hash(dest) == expected, "PROJECT_CONFLICT")
    if "framework-wheel.sha256" in project.files:
        name = f"factorlab_framework-{__version__}-py3-none-any.whl"
        wheel = safe(project.root, ".factorlab", name)
        dest = safe(folder, ".factorlab", name)
        dest.parent.mkdir()
        shutil.copyfile(wheel, dest)
        require(
            (folder / "framework-wheel.sha256").read_text().split() == [_hash(dest), name],
            "PROJECT_CONFLICT",
        )
    registration = dict(id=data.name, module=data.name, version=data.version)
    declaration = project.config | {"source": registration}
    text = "\n".join(f"{k} = {_toml(v)}" for k, v in declaration.items() if k != "source")
    text += "\n\n[source]\n" + "".join(f"{k} = {_toml(v)}\n" for k, v in registration.items())
    require(tomllib.loads(text) == declaration, INVALID_DRAFT)
    (folder / "factorlab.toml").write_text(text, encoding="utf-8")
    (folder / "production").mkdir()
    (folder / "production" / (data.name + ".py")).write_text(script, encoding="utf-8")
    write_inputs(folder, data)


def counts(data: DailyData) -> dict:
    return dict(
        days=len(data.sessions), rows=len(data.bars), symbols=len({row["sid"] for row in data.bars})
    )


def _artifacts(prices: Path, reports: Path | None) -> list[dict]:
    files = []
    for folder, prefix in ((prices, ""), (reports, "reports/")):
        if folder:
            for name in ("artifact.sqlite", "manifest.json"):
                file = safe(folder, name)
                files.append(dict(name=prefix + name, sha256=_hash(file), bytes=file.stat().st_size))
    return files


@dataclass(frozen=True)
class Snapshot:
    prices: Path
    reports: Path | None
    meta: dict
    script: str = ""

    @property
    def release(self) -> dict:
        return self.meta["release"]

    @property
    def pin(self) -> str:
        return self.release["release_sha256"]

    def manifest(self) -> dict:
        return describe(self.prices, expected_sha=self.pin)

    def data(self) -> DailyData:
        self.manifest()
        if self.reports:
            describe(self.reports, expected_sha=self.meta["reports"])
        return from_snapshot(self.prices, self.reports)

    def preview(
        self, *, base: DailyData | None = None, previous: str = "", draft_id: str = "", token: str = ""
    ) -> dict:
        data = self.data()
        sample = data.bars[:8]
        if base is not None:
            # Prefer the actual new or changed rows; count revisions separately.
            old = {(b["sid"], b["bar_end"], b["available_at"]): b for b in base.bars}
            changed = [b for b in data.bars if old.get((b["sid"], b["bar_end"], b["available_at"])) != b]
            sample = changed[:8] or sample
        # DailyData is normalized to fixed-width UTC instants by the authoring port.
        visible = any(b["close"] is not None and b["available_at"] <= b["bar_end"] for b in data.bars)
        warnings = [] if visible else ["NO_CLOSE_AT_SIGNAL"]
        if self.meta.get("research_window_ok") is False:
            warnings.append("RESEARCH_WINDOW_UNMET")
        scope = "independent" if self.release.get("independent") else "window"
        return dict(
            **self.release,
            **counts(data),
            source=self.meta["source"],
            warnings=warnings,
            previous=counts(base) if base is not None else None,
            sample=sample,
            script=self.script or render_script(data, {"rebuild": True}),
            previous_script=previous,
            module=self.meta["module"],
            checks=["daily", "events", "manifest", scope, "script"],
            files=_artifacts(self.prices, self.reports),
            draft_id=draft_id,
            digest=token or self.pin,
        )


def _release(doc: dict, parent: str) -> dict:
    return dict(
        name=doc["name"],
        version=doc["version"],
        kind="dataset",
        tables=[t["name"] for t in doc["tables"]],
        release_sha256=doc["release_sha256"],
        parent=parent,
    )


def original(run: Run) -> Snapshot:
    source = run.receipt["config"]["source"]
    prices = run.release("dataset", source["id"])
    pins = run.summary["releases"]
    doc = describe(prices, expected_sha=pins[prices.relative_to(run.root).as_posix()])
    reports_key = f"dataset/{source['id']}_reports/{source['version']}"
    reports = run.root / reports_key if reports_key in pins else None
    return Snapshot(
        prices,
        reports,
        dict(
            release=_release(doc, ""),
            reports=pins.get(reports_key),
            module=source["module"],
            source="current",
        ),
    )


def saved(folder: Path, meta: dict) -> Snapshot:
    require(not folder.is_symlink() and inventory(folder) == meta["inventory"], INVALID_DRAFT)
    release = meta["release"]
    name, version = release["name"], release["version"]
    prices = safe(folder, "published", "dataset", name, version)
    reports = (
        safe(folder, "published", "dataset", name + "_reports", version) if meta["reports"] else None
    )
    script = safe(folder, "project", "production", meta["module"] + ".py")
    doc = describe(prices, expected_sha=release["release_sha256"])
    expected = _release(doc, release["parent"])
    if "research_window_ok" in meta:
        expected["independent"] = True
    require(expected == release, INVALID_DRAFT)
    if reports:
        describe(reports, expected_sha=meta["reports"])
    return Snapshot(prices, reports, meta, script.read_text(encoding="utf-8"))


def candidate_name(payload: dict, base: Snapshot, releases: list[dict]) -> tuple[str, str]:
    if payload["mode"] == "edit":
        name = base.release["name"]
    else:
        name = {
            "auto": "synthetic_daily",
            "current": "prices_copy",
            "sample": "sample_daily",
            "example": "csv_daily",
            "csv": "csv_daily",
        }[payload["source"]]
    versions = {r["version"] for r in releases if r["name"] == name}
    # A derived version is always a new source identity, including an edit of history.
    minor = max((int(v[2:]) for v in versions if re.fullmatch(r"1\.\d{1,8}", v)), default=-1)
    return name, f"1.{minor + 1}"


def _consumer_ready(project: Project, data: DailyData) -> bool:
    settings = project.research
    enough = settings["decision_end"] + settings["horizon"] < len(data.sessions)
    benchmark = project.replay["benchmark"]
    prices = any(r["sid"] == benchmark for r in data.bars)
    reports = data.reports or not any("reports" in f.requires for f in project.factors.values())
    return enough and prices and reports


def stage(
    folder: Path,
    project: Project,
    base: Snapshot,
    previous: Snapshot | None,
    payload: dict,
    files: Files,
    recipe: dict,
    name: str,
    version: str,
) -> tuple[Snapshot, dict]:
    """Prepare everything privately before any database row can reference the version."""
    source = payload["source"]
    bound = payload["mode"] == "edit" or source == "current"
    standalone = source == "auto" or (bound and base.release.get("independent", False))
    original_data = None if source == "auto" else base.data()
    inputs = original_data if previous is None else previous.data()
    effective = source
    if previous is not None and not ({"days", "start", "symbols", "rename"} & recipe.keys()):
        effective = "current"
    if files.mapping and effective == "csv":
        mapping = recipe.get("rename", {})
        require(all(mapping.get(k, v) == v for k, v in files.mapping.items()), "PRODUCTION_INPUT_INVALID")
        recipe = recipe | {"rename": mapping | files.mapping}
    if effective in ("sample", "example"):
        require(
            recipe.get("days", 60) * len(recipe.get("symbols", "ABCD")) <= 20000,
            "PRODUCTION_INPUT_INVALID",
        )
    if effective == "auto":
        data = synthetic_data(recipe, name, version)
    else:
        data = make_data(effective, files.csv if effective == "csv" else {}, inputs, recipe, name, version)
    require(len(data.bars) <= 20000, "PRODUCTION_INPUT_INVALID")
    ready = _consumer_ready(project, data)
    require(standalone or ready, "PRODUCTION_WINDOW")
    script = render_script(data, recipe)
    folder.mkdir(mode=0o700)
    _project(folder / "project", project, data, script)
    prices, reports = publish_daily(folder / "published", data)
    doc = describe(prices)
    meta = dict(
        release=_release(doc, base.pin if bound else ""),
        reports=describe(reports)["release_sha256"] if reports else None,
        module=data.name,
        source=source,
        inventory=inventory(folder),
    )
    if standalone:
        meta["release"]["independent"] = True
        meta["research_window_ok"] = ready
    snap = Snapshot(prices, reports, meta, script)
    prior_script = (base.script or render_script(original_data, {"rebuild": True})) if bound else ""
    summary = snap.preview(base=original_data if bound else None, previous=prior_script)
    require(counts(data) == {key: summary[key] for key in counts(data)}, INVALID_DRAFT)
    return snap, summary
