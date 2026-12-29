"""Resolve one trusted project, never global plugin names or ambient search paths."""

from __future__ import annotations

import contextlib
import hashlib
import importlib.machinery
import importlib.util
import inspect
import io
import json
import math
import re
import sys
import tomllib
import uuid
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import __version__, environment
from .api import DailyData, FactorPlugin, ModelPlugin, Rule
from .scaffold import ProjectError

PROTOCOL = "factorlab.project/1"
_FOLDERS = {"source": "production", "factors": "factors", "models": "models", "strategies": "strategies"}
_ID = r"[A-Za-z][A-Za-z0-9_]{0,63}"


def digest(data: object) -> str:
    raw = json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def safe(root: Path, *parts: str) -> Path:
    path = root
    for part in parts:
        if not part or "/" in part or "\\" in part or part in (".", ".."):
            raise ProjectError("UNSAFE_PROJECT_PATH")
        path = path / part
        if path.is_symlink():
            raise ProjectError("UNSAFE_PROJECT_PATH")
    return path


def _read(root: Path, key: str, files: dict[str, str]) -> bytes:
    try:
        data = safe(root, *key.split("/")).read_bytes()
    except OSError:
        raise ProjectError("INVALID_CONFIG") from None
    files[key] = hashlib.sha256(data).hexdigest()
    return data


def _document(root: Path, key: str, files: dict[str, str]) -> dict:
    data = _read(root, key, files)
    try:
        return tomllib.loads(data.decode("utf-8"))
    except ValueError:
        raise ProjectError("INVALID_CONFIG") from None


def identity(root: Path, files: dict[str, str] | None = None) -> dict:
    if root.is_symlink():
        raise ProjectError("UNSAFE_PROJECT_PATH")
    config = _document(root, "factorlab.toml", files if files is not None else {})
    if config.get("protocol") != PROTOCOL:
        raise ProjectError("UNSUPPORTED_PROTOCOL")
    if (set(config) != {"protocol", "project_id", "name", *_FOLDERS}
            or not isinstance(config["project_id"], str)
            or not re.fullmatch(r"[a-f0-9]{32}", config["project_id"])
            or not isinstance(config["name"], str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", config["name"])):
        raise ProjectError("INVALID_CONFIG")
    return config


def _distribution(root: Path, files: dict[str, str]) -> dict:
    """Bind the version declaration, runtime lock and, for Skill installs, the build."""
    metadata = _document(root, "pyproject.toml", files).get("project")
    deps = metadata.get("dependencies") if isinstance(metadata, dict) else None
    if not isinstance(deps, list) or not all(isinstance(d, str) for d in deps):
        raise ProjectError("FRAMEWORK_MISMATCH")
    pins = [re.sub(r"\s", "", d).lower().replace("_", "-") for d in deps
            if re.match(r"(?i)^\s*factorlab[-_.]framework(?![\w.-])", d)]
    exact = rf"factorlab-framework\[(research,studio|studio,research)\]=={re.escape(__version__)}"
    if len(pins) != 1 or not re.fullmatch(exact, pins[0]):
        raise ProjectError("FRAMEWORK_MISMATCH")
    lock = _read(root, "requirements.lock", files)
    marker = "framework-wheel.sha256"
    name = f"factorlab_framework-{__version__}-py3-none-any.whl"
    wheel = safe(root, ".factorlab", name)
    if not safe(root, marker).exists() and not wheel.exists():
        return environment.bind(lock)
    try:
        pin = _read(root, marker, files).decode("ascii").split()
        data = wheel.read_bytes()
        if pin != [hashlib.sha256(data).hexdigest(), name]:
            raise ValueError
        package = Path(__file__).resolve().parent
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            archive.getinfo("factorlab/__init__.py")
            for member in archive.namelist():
                if member.startswith("factorlab/") and not member.endswith("/"):
                    local = safe(package, *member.split("/")[1:])
                    if local.read_bytes() != archive.read(member):
                        raise ValueError
    except (OSError, ValueError, KeyError, zipfile.BadZipFile):
        raise ProjectError("WHEEL_MISMATCH") from None
    return environment.bind(lock)


def _specs(layer: str, value: object) -> list[dict]:
    items = [value] if layer == "source" else value
    if not isinstance(items, list) or not items:
        raise ProjectError("INVALID_REGISTRATION")
    seen = set()
    for spec in items:
        required = {"id", "version", "module"}
        optional = {"search"} if layer != "source" else set()
        if (not isinstance(spec, dict) or not required <= set(spec) <= (required | optional)
                or not all(isinstance(spec[k], str) for k in required)
                or not re.fullmatch(_ID, spec["id"]) or not re.fullmatch(_ID, spec["module"])
                or not re.fullmatch(r"[A-Za-z0-9][\w.+-]{0,62}", spec["version"])):
            raise ProjectError("INVALID_REGISTRATION")
        if spec["id"] in seen:
            raise ProjectError("DUPLICATE_PLUGIN")
        seen.add(spec["id"])
    return items


class _Loader(importlib.machinery.SourceFileLoader):
    """Compile exactly the bytes pinned in memory, even with stale .pyc files."""

    def __init__(self, path: Path, raw: bytes):
        super().__init__("_factorlab_" + uuid.uuid4().hex, str(path))
        self.raw = raw

    def get_code(self, fullname: str):
        return self.source_to_code(self.raw, self.path)


def _build(path: Path, raw: bytes, is_source: bool) -> object:
    loader = _Loader(path, raw)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = module
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            loader.exec_module(module)
            factory = module.build
            inspect.signature(factory).bind()
            return factory if is_source else factory()
    except (Exception, SystemExit):
        raise ProjectError("PLUGIN_LOAD_FAILED") from None
    finally:
        del sys.modules[loader.name]


def _match(obj: object, kind: type, spec: dict) -> None:
    if not isinstance(obj, kind) or (obj.name, obj.version) != (spec["id"], spec["version"]):
        raise ProjectError("PLUGIN_MISMATCH")


def _validate_plugin(layer: str, plugin: object, spec: dict) -> None:
    cls, ports = {
        "factors": (FactorPlugin, {"compute": 3}),
        "models": (ModelPlugin, {"fit": 4, "predict": 2}),
        "strategies": (Rule, {"decide": 2}),
    }[layer]
    _match(plugin, cls, spec)
    try:
        for name, count in ports.items():
            inspect.signature(getattr(plugin, name)).bind(*([None] * count))
        if isinstance(plugin, FactorPlugin):
            from .mining.factors import factor_plugins
            factor_plugins({plugin.name: plugin})
            if not set(plugin.requires) <= {"bars", "sessions", "membership", "reports"}:
                raise ValueError("UNKNOWN_INPUT")
        elif isinstance(plugin, ModelPlugin):
            from .training.plugins import model_plugins
            model_plugins({plugin.name: plugin})
        params = dict(plugin.params if isinstance(plugin, Rule) else plugin.default_params)
        digest(params)
    except (TypeError, ValueError):
        raise ProjectError("INVALID_PLUGIN") from None

    choices = spec.get("search", {})
    if not isinstance(choices, dict):
        raise ProjectError("INVALID_SEARCH_SPACE")
    for key, values in choices.items():
        default = params.get(key)
        if (not re.fullmatch(_ID, key) or key in ("plugin", "note", "constructor", "prototype")
                or type(default) not in (int, float, bool, str)
                or not isinstance(values, list) or not 1 <= len(values) <= 256
                or any(type(v) is not type(default) for v in values)
                or (isinstance(default, str) and not all(re.fullmatch(_ID, v) for v in values))
                or (type(default) in (float, int) and not all(abs(v) <= 2 ** 53 - 1 for v in values))
                or default not in values or len(set(values)) != len(values)):
            raise ProjectError("INVALID_SEARCH_SPACE")


def _settings(research: dict, replay: dict, plugins: dict) -> None:
    counts = ("warmup", "search_start", "search_end", "decision_start", "decision_end")
    if (set(research) != {*counts, "horizon", "seed", "features", "signal"}
            or not all(type(research[k]) is int for k in (*counts, "horizon", "seed"))
            or research["warmup"] < 1 or research["horizon"] < 1
            or any(research[x] >= research[y] for x, y in zip(counts, counts[1:]))):
        raise ProjectError("INVALID_RESEARCH")
    fields = research["features"]
    valid = {"d1:open", "d1:close", "d1:volume"} | {"factor:" + k for k in plugins["factors"]}
    signals = {"model:" + k for k, v in plugins["models"].items() if v.entity_kind == "security"}
    if (not isinstance(fields, list) or not fields
            or not all(isinstance(f, str) and f in valid for f in fields)
            or len(fields) != len(set(fields)) or not isinstance(research["signal"], str)
            or research["signal"] not in signals):
        raise ProjectError("INVALID_RESEARCH")
    numeric = ("initial_cash", "fee_bps", "slippage_bps")
    if (set(replay) != {*numeric, "benchmark"}
            or not all(type(replay[k]) in (int, float) and math.isfinite(replay[k]) for k in numeric)
            or replay["initial_cash"] <= 0 or not 0 <= replay["fee_bps"] < 10000
            or not 0 <= replay["slippage_bps"] < 10000
            or not isinstance(replay["benchmark"], str) or not replay["benchmark"]):
        raise ProjectError("INVALID_REPLAY")


@dataclass(frozen=True, slots=True)
class Project:
    root: Path
    config: dict
    research: dict
    replay: dict
    files: dict[str, str]
    runtime: dict
    producer: Callable[[], DailyData]
    factors: dict[str, FactorPlugin]
    models: dict[str, ModelPlugin]
    rules: dict[str, Rule]

    @property
    def project_sha256(self) -> str:
        return digest({"framework": __version__, "environment": self.runtime, "files": self.files})

    def check_files(self) -> None:
        """Reject edits made between configuration, computation and publication."""
        try:
            for key, sha in self.files.items():
                content = safe(self.root, *key.split("/")).read_bytes()
                if hashlib.sha256(content).hexdigest() != sha:
                    raise ValueError
        except (OSError, ValueError):
            raise ProjectError("PROJECT_CHANGED") from None

    def source(self) -> DailyData:
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                data = self.producer()
        except (Exception, SystemExit):
            raise ProjectError("SOURCE_FAILED") from None
        _match(data, DailyData, self.config["source"])
        return data

    def catalog(self) -> dict:
        """Publish only parameters explicitly exposed by the project author."""
        catalog = {}
        for layer, group, plugins in (("L2", "factors", self.factors), ("L3", "models", self.models),
                                      ("L4", "strategies", self.rules)):
            catalog[layer] = []
            for spec in self.config[group]:
                plugin = plugins[spec["id"]]
                params = plugin.params if isinstance(plugin, Rule) else plugin.default_params
                choices = spec.get("search", {})
                catalog[layer].append(dict(id=plugin.name, version=plugin.version,
                                           params={k: params[k] for k in choices}, choices=choices))
        return catalog

    def summary(self) -> dict:
        return dict(project=self.config["name"], project_id=self.config["project_id"],
                    framework=__version__, project_sha256=self.project_sha256,
                    plugins=dict(source=[self.config["source"]["id"]], factors=list(self.factors),
                                 models=list(self.models), strategies=list(self.rules)))


def load_project(root: Path) -> Project:
    """Load versioned local plugins without importing or writing another project."""
    files = {}
    config = identity(root, files)
    root = root.resolve()
    runtime = _distribution(root, files)
    research = _document(root, "configs/research.toml", files)
    replay = _document(root, "configs/replay.toml", files)
    plugins = {}
    for layer, folder in _FOLDERS.items():
        plugins[layer] = {}
        for spec in _specs(layer, config[layer]):
            path = safe(root, folder, spec["module"] + ".py")
            if not path.is_file():
                raise ProjectError("PLUGIN_NOT_FOUND")
            raw = _read(root, path.relative_to(root).as_posix(), files)
            plugin = _build(path, raw, layer == "source")
            if layer != "source":
                _validate_plugin(layer, plugin, spec)
            plugins[layer][spec["id"]] = plugin
    _settings(research, replay, plugins)
    producer, = plugins["source"].values()
    return Project(root, config, research, replay, files, runtime, producer, plugins["factors"],
                   plugins["models"], plugins["strategies"])
