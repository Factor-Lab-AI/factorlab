"""Transactional local framework upgrade for one initialized project."""

from __future__ import annotations

import argparse
import copy
import hashlib
import io
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import tomllib
import uuid
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from email.parser import BytesParser
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from . import __version__, environment
from .locks import live_business_locks, project_lock
from .project import load_project
from .scaffold import ProjectError

_WHEEL_NAME = re.compile(
    r"factorlab_framework-((?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*))"
    r"-py3-none-any\.whl"
)
_MAX_WHEEL = 256 * 1024 * 1024
_REQUIRED = frozenset({
    "factorlab/__init__.py",
    "factorlab/scaffold.py",
    "factorlab/update_framework.py",
})


class UpgradeError(Exception):
    """Stable, redacted upgrade failure."""

    def __init__(self, code: str, message: str = "", hint: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.message = message
        self.hint = hint


@dataclass(frozen=True, slots=True)
class Candidate:
    path: Path
    name: str
    version: str
    version_tuple: tuple[int, int, int]
    sha256: str
    data: bytes
    lock: bytes


def _version(text: str) -> tuple[int, int, int] | None:
    match = _WHEEL_NAME.fullmatch(text)
    if not match:
        return None
    parts = match.group(1).split(".")
    return tuple(int(part) for part in parts)  # type: ignore[return-value]


def _read_regular(path: Path, limit: int) -> bytes:
    try:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise OSError
        with path.open("rb") as stream:
            return stream.read(limit + 1)
    except OSError:
        raise UpgradeError("WHEEL_UNVERIFIED", "无法读取用户指定的本地 wheel 或摘要文件。") from None


def _verify_wheel(wheel: Path, version: str, numbers: tuple[int, int, int]) -> Candidate:
    data = _read_regular(wheel, _MAX_WHEEL)
    pin = _read_regular(Path(str(wheel) + ".sha256"), 4096)
    try:
        tokens = pin.decode("ascii").split()
    except UnicodeError:
        raise UpgradeError("WHEEL_UNVERIFIED", "wheel 摘要文件格式无效。") from None
    checksum = hashlib.sha256(data).hexdigest()
    if tokens != [checksum, wheel.name]:
        raise UpgradeError("WHEEL_UNVERIFIED",
                           "wheel 与同目录 .whl.sha256 不一致；摘要只证明二者声明一致，请从可信渠道取得成对文件。")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
            if len(names) != len(set(names)):
                raise ValueError
            expected_prefix = f"factorlab_framework-{version}.dist-info/"
            for name in names:
                if not name or name.startswith("/") or "\\" in name:
                    raise ValueError
                trimmed = name.rstrip("/")
                parts = trimmed.split("/")
                if any(part in ("", ".", "..") for part in parts):
                    raise ValueError
                if not (name.startswith("factorlab/") or name.startswith(expected_prefix)
                        or name == expected_prefix.rstrip("/")):
                    raise ValueError
            if not _REQUIRED <= set(names):
                raise ValueError
            metadata_name = expected_prefix + "METADATA"
            if metadata_name not in names or archive.testzip() is not None:
                raise ValueError
            members = {name: archive.read(name) for name in names if not name.endswith("/")}
    except Exception:  # noqa: BLE001 - every malformed archive is a public verification failure
        raise UpgradeError("WHEEL_UNVERIFIED", "wheel 压缩包不完整、格式异常或缺少必需成员。") from None
    if "factorlab/starter/requirements.lock.in" not in members:
        raise UpgradeError("INVALID_LOCK", "新 wheel 缺少内置哈希依赖锁。")
    init = members["factorlab/__init__.py"].decode("utf-8", "replace")
    versions = re.findall(r'(?m)^__version__\s*=\s*"([^"]+)"', init)
    metadata = BytesParser().parsebytes(members[metadata_name])
    if (len(versions) != 1 or versions[0] != version
            or metadata.get("Name") != "factorlab-framework"
            or metadata.get("Version") != version):
        raise UpgradeError("WHEEL_UNVERIFIED",
                           "wheel 文件名、包版本、METADATA 或 factorlab/__init__.py 的版本不一致。")
    lock = members["factorlab/starter/requirements.lock.in"]
    try:
        pins = environment._pins(lock)
        required = set()
        for raw in metadata.get_all("Requires-Dist") or []:
            req = Requirement(raw)
            if req.marker is not None and not any(
                    req.marker.evaluate({"extra": extra}) for extra in ("research", "studio")):
                continue
            required.add(canonicalize_name(req.name))
    except ProjectError:
        raise UpgradeError("INVALID_LOCK", "新 wheel 内置的依赖锁不是严格的带哈希精确锁。") from None
    except ValueError:
        raise UpgradeError("WHEEL_UNVERIFIED", "wheel METADATA 的依赖声明无效。") from None
    if not required <= set(pins):
        raise UpgradeError("INVALID_LOCK", "新 wheel 内置的哈希锁未覆盖其声明的依赖。")
    return Candidate(wheel, wheel.name, version, numbers, checksum, data, lock)


@dataclass(frozen=True, slots=True)
class State:
    root: Path
    pyproject: bytes
    lock: bytes
    marker: bytes
    old_wheel_name: str
    old_wheel: bytes
    config: dict


def _check_regular(path: Path, code: str, message: str) -> bytes:
    try:
        info = path.lstat()
    except OSError:
        raise UpgradeError(code, message) from None
    if stat.S_ISLNK(info.st_mode):
        raise UpgradeError("UNSAFE_PROJECT_PATH", "项目包含不允许的符号链接：.factorlab、.venv 或锁定文件。")
    if not stat.S_ISREG(info.st_mode):
        raise UpgradeError(code, message)
    try:
        return path.read_bytes()
    except OSError:
        raise UpgradeError(code, message) from None


def _gate(root: Path) -> State:
    files = {}
    for name in ("factorlab.toml", "pyproject.toml", "requirements.lock", "framework-wheel.sha256"):
        files[name] = _check_regular(
            root / name, "PROJECT_INCOMPLETE",
            "项目不完整：缺少 factorlab.toml、pyproject.toml、requirements.lock 或 framework-wheel.sha256；"
            "请参考 README.md 的「新环境恢复」。")
    for name in (".factorlab", ".venv"):
        path = root / name
        if path.is_symlink():
            raise UpgradeError("UNSAFE_PROJECT_PATH", "项目包含不允许的符号链接：.factorlab 或 .venv。")
        if not path.is_dir():
            raise UpgradeError("PROJECT_INCOMPLETE",
                               "项目不完整：缺少 .factorlab 或 .venv；请参考 README.md 的「新环境恢复」。")
    old_name = f"factorlab_framework-{__version__}-py3-none-any.whl"
    old_wheel = _check_regular(
        root / ".factorlab" / old_name, "PROJECT_INCOMPLETE",
        "项目不完整：缺少当前版本的本地 wheel；请参考 README.md 的「新环境恢复」。")
    python = root / ".venv" / "bin" / "python"
    if not python.is_file() or not os.access(python, os.X_OK):
        raise UpgradeError("PROJECT_INCOMPLETE",
                           "项目不完整：.venv/bin/python 不可用；请参考 README.md 的「新环境恢复」。")
    try:
        live = live_business_locks(root)
    except ProjectError as exc:
        raise UpgradeError(str(exc), "项目的 artifacts 或锁路径不安全，拒绝升级。") from None
    if live:
        raise UpgradeError("UPGRADE_BUSY",
                           "检测到 Studio、运行、采集或恢复仍在运行并持有锁；请先停止相关进程后重试。")
    try:
        project = load_project(root)
    except ProjectError as exc:
        code = str(exc)
        raise UpgradeError(code, "项目完整性、依赖、版本绑定或插件校验未通过；请先按 README.md 核对项目。") from None
    return State(root, files["pyproject.toml"], files["requirements.lock"],
                 files["framework-wheel.sha256"], old_name, old_wheel, project.config)


class _Interrupted(Exception):
    def __init__(self, signum: int) -> None:
        super().__init__(signum)
        self.signum = signum


class _RecoveryError(Exception):
    pass


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _fsync_dir(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _write_new(path: Path, data: bytes, mode: int = 0o600) -> None:
    with path.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.chmod(path, mode)


def _same_root(root: Path, identity: tuple[int, int]) -> bool:
    try:
        info = root.lstat()
    except OSError:
        return False
    return (stat.S_ISDIR(info.st_mode) and not stat.S_ISLNK(info.st_mode)
            and (info.st_dev, info.st_ino) == identity)


def _verify_root(root: Path, identity: tuple[int, int]) -> None:
    if not _same_root(root, identity):
        raise UpgradeError("PROJECT_CHANGED", "项目根目录在升级期间被替换，已停止且不会写入替换目录。")


def _clone_tree(source: Path, target: Path) -> None:
    shutil.copytree(source, target, symlinks=True)


def _environment_digest(directory: Path) -> str:
    """Include modes and link targets without following interpreter symlinks."""
    digest = hashlib.sha256()
    for path in sorted(directory.rglob("*")):
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode):
            value = os.readlink(path)
        elif stat.S_ISREG(mode):
            with path.open("rb") as stream:
                value = hashlib.file_digest(stream, "sha256").hexdigest()
        elif stat.S_ISDIR(mode):
            value = ""
        else:
            raise _RecoveryError("环境包含特殊文件")
        digest.update(json.dumps([str(path.relative_to(directory)), mode, value]).encode())
    return digest.hexdigest()


def _directory_id(path: Path) -> list[int]:
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise _RecoveryError("事务目录已替换")
    return [info.st_dev, info.st_ino]


def _remove_tree(path: Path) -> None:
    if path.is_symlink():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def _clean_env() -> dict[str, str]:
    return {key: value for key, value in os.environ.items()
            if not key.startswith(("PYTHON", "GIT_", "UV_", "PIP_"))
            and key not in ("VIRTUAL_ENV", "CONDA_PREFIX")}


def _stop_process(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, sig)
        except OSError:
            pass
        try:
            process.wait(timeout=5)
            return
        except subprocess.TimeoutExpired:
            continue


def _run(args: list[str], *, cwd: Path, env: dict[str, str], timeout: int, code: str,
         message: str, out_path: Path, err_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("wb") as out, err_path.open("wb") as err:
        try:
            process = subprocess.Popen(
                args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                start_new_session=True,
            )
        except OSError:
            raise UpgradeError(code, message) from None
        try:
            try:
                returncode = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                _stop_process(process)
                raise UpgradeError(code, message + "（超时）") from None
        except BaseException:
            _stop_process(process)
            raise
    if returncode != 0:
        raise UpgradeError(code, message)


def _read_project_file(root: Path, relative: str) -> bytes:
    path = root
    for part in relative.split("/"):
        if part in ("", ".", ".."):
            raise UpgradeError("UNSAFE_PROJECT_PATH", "项目路径不安全。")
        path = path / part
        try:
            info = path.lstat()
        except OSError:
            raise UpgradeError("PROJECT_INCOMPLETE", "项目文件缺失。") from None
        if stat.S_ISLNK(info.st_mode):
            raise UpgradeError("UNSAFE_PROJECT_PATH", "项目包含不允许的符号链接。")
    if not stat.S_ISREG(info.st_mode):
        raise UpgradeError("PROJECT_INCOMPLETE", "项目文件缺失。")
    try:
        return path.read_bytes()
    except OSError:
        raise UpgradeError("PROJECT_INCOMPLETE", "项目文件不可读。") from None


def _rewrite_pyproject(raw: bytes, old: str, new: str) -> bytes:
    try:
        text = raw.decode("utf-8")
        before = tomllib.loads(text)
    except (UnicodeError, ValueError):
        raise UpgradeError("INVALID_CONFIG", "pyproject.toml 无法解析。") from None
    pattern = re.compile(
        r"(?i)(?P<prefix>factorlab[-_.]framework\s*\[\s*(?:research\s*,\s*studio|studio\s*,\s*research)\s*\]\s*==\s*)"
        + r"(?P<old>" + re.escape(old) + r")(?![\w.+-])")
    matches = list(pattern.finditer(text))
    if len(matches) != 1:
        raise UpgradeError("INVALID_CONFIG", "pyproject.toml 中未找到唯一的框架版本依赖声明。")
    match = matches[0]
    updated = text[:match.start("old")] + new + text[match.end("old"):]
    try:
        after = tomllib.loads(updated)
    except ValueError:
        raise UpgradeError("INVALID_CONFIG", "更新后的 pyproject.toml 无法解析。") from None
    project = before.get("project")
    if not isinstance(project, dict) or not isinstance(project.get("dependencies"), list):
        raise UpgradeError("INVALID_CONFIG", "pyproject.toml 缺少依赖声明。")
    expected = copy.deepcopy(before)
    dependencies = []
    replaced = 0
    for item in project["dependencies"]:
        if isinstance(item, str) and re.match(r"(?i)^\s*factorlab[-_.]framework(?![\w.-])", item):
            normalized = re.sub(r"\s", "", item).lower().replace("_", "-")
            if normalized not in (f"factorlab-framework[research,studio]=={old}",
                                  f"factorlab-framework[studio,research]=={old}"):
                raise UpgradeError("INVALID_CONFIG", "pyproject.toml 的框架版本声明不符合要求。")
            dependencies.append(item.replace(old, new, 1))
            replaced += 1
        else:
            dependencies.append(item)
    if replaced != 1:
        raise UpgradeError("INVALID_CONFIG", "pyproject.toml 中框架版本声明不唯一。")
    expected["project"]["dependencies"] = dependencies
    if after != expected:
        raise UpgradeError("INVALID_CONFIG", "更新 pyproject.toml 会改动依赖声明以外的内容，已拒绝。")
    return updated.encode("utf-8")


def _make_stage(root: Path) -> Path:
    local = root / ".factorlab"
    stage = Path(tempfile.mkdtemp(prefix=".upgrade-stage-", dir=local))
    os.chmod(stage, 0o700)
    (stage / "logs").mkdir(mode=0o700)
    return stage


def _install_environment(root: Path, stage: Path, state: State, candidate: Candidate,
                         new_pyproject: bytes, offline: bool) -> dict:
    new_dir = stage / "new"
    new_dir.mkdir(mode=0o700)
    marker = f"{candidate.sha256}  {candidate.name}\n".encode("ascii")
    _write_new(new_dir / candidate.name, candidate.data)
    _write_new(new_dir / "requirements.lock", candidate.lock)
    _write_new(new_dir / "framework-wheel.sha256", marker)
    _write_new(new_dir / "pyproject.toml", new_pyproject)
    env = _clean_env()
    uv = shutil.which("uv")
    if not uv:
        raise UpgradeError("INSTALL_FAILED", "未找到 uv，无法创建新环境；项目未改动。")
    extra = ["--offline"] if offline else []
    logs = stage / "logs"
    base = getattr(sys, "_base_executable", "") or sys.executable
    if not (Path(base).is_file() and os.access(base, os.X_OK)):
        base = sys.executable
    venv = stage / "venv"
    _run([uv, "--no-config", *extra, "venv", "--no-project", "--relocatable",
          "--python", base, str(venv)], cwd=stage, env=env, timeout=180,
         code="ENVIRONMENT_FAILED", message="无法创建新的虚拟环境；项目未改动。",
         out_path=logs / "venv.out", err_path=logs / "venv.err")
    python = venv / "bin" / "python"
    if not python.is_file() or not os.access(python, os.X_OK):
        raise UpgradeError("ENVIRONMENT_FAILED", "新虚拟环境的 Python 不可用；项目未改动。")
    install = [uv, "--no-config", *extra, "pip", "install", "--python", str(python), "--no-build"]
    _run([*install, "--require-hashes", "-r", str(new_dir / "requirements.lock")],
         cwd=stage, env=env, timeout=600, code="INSTALL_FAILED",
         message="按新 wheel 内置哈希锁安装依赖失败；项目未改动。",
         out_path=logs / "deps.out", err_path=logs / "deps.err")
    _run([*install, "--no-deps", str(new_dir / candidate.name)],
         cwd=stage, env=env, timeout=180, code="INSTALL_FAILED",
         message="安装新框架 wheel 失败；项目未改动。",
         out_path=logs / "wheel.out", err_path=logs / "wheel.err")
    _run([uv, "--no-config", *extra, "pip", "check", "--python", str(python)],
         cwd=stage, env=env, timeout=120, code="INSTALL_FAILED",
         message="新环境依赖一致性检查失败；项目未改动。",
         out_path=logs / "pip-check.out", err_path=logs / "pip-check.err")
    import_check = (
        "import sys\n"
        "from pathlib import Path\n"
        "import factorlab, fastapi, uvicorn\n"
        "from factorlab import environment\n"
        "assert factorlab.__version__ == sys.argv[1]\n"
        "assert Path(factorlab.__file__).resolve().is_relative_to(Path(sys.argv[2]).resolve())\n"
        "environment.bind(Path(sys.argv[3]).read_bytes())\n"
    )
    _run([str(python), "-I", "-B", "-c", import_check, candidate.version, str(venv),
          str(new_dir / "requirements.lock")], cwd=stage, env=env, timeout=120,
         code="ENVIRONMENT_FAILED", message="新环境导入、版本或依赖绑定校验失败；项目未改动。",
         out_path=logs / "import.out", err_path=logs / "import.err")
    shadow = stage / "check-project"
    shadow.mkdir(mode=0o700)
    (shadow / ".factorlab").mkdir(mode=0o700)
    _write_new(shadow / ".factorlab" / candidate.name, candidate.data)
    _write_new(shadow / "factorlab.toml", _read_project_file(root, "factorlab.toml"))
    _write_new(shadow / "pyproject.toml", new_pyproject)
    _write_new(shadow / "requirements.lock", candidate.lock)
    _write_new(shadow / "framework-wheel.sha256", marker)
    config = state.config
    files = ["configs/research.toml", "configs/replay.toml"]
    source = config.get("source")
    if isinstance(source, dict):
        files.append(f"production/{source['module']}.py")
    for layer, folder in (("factors", "factors"), ("models", "models"), ("strategies", "strategies")):
        for spec in config.get(layer, []):
            files.append(f"{folder}/{spec['module']}.py")
    for relative in files:
        destination = shadow / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        _write_new(destination, _read_project_file(root, relative), mode=0o644)
    out = logs / "check.out"
    _run([str(python), "-I", "-B", "-m", "factorlab", "check", "--project", str(shadow)],
         cwd=stage, env=env, timeout=120, code="CHECK_FAILED",
         message="新环境对项目副本的 check 校验失败；项目未改动。",
         out_path=out, err_path=logs / "check.err")
    try:
        result = json.loads(out.read_bytes())
        valid = (result.get("framework") == candidate.version
                 and result.get("project_id") == config.get("project_id"))
    except (ValueError, AttributeError):
        valid = False
    if not valid:
        raise UpgradeError("CHECK_FAILED", "新环境 check 输出与预期版本或项目不一致；项目未改动。")
    return {"marker": marker, "python": python}


def _make_backup(root: Path, state: State, candidate: Candidate) -> tuple[Path, dict]:
    local = root / ".factorlab"
    backups = local / "backups"
    if backups.is_symlink() or (backups.exists() and not backups.is_dir()):
        raise UpgradeError("UNSAFE_PROJECT_PATH", "备份目录路径不安全。")
    backups.mkdir(mode=0o700, exist_ok=True)
    backup = None
    for _ in range(20):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        attempt = backups / f"{stamp}-{uuid.uuid4().hex[:8]}"
        try:
            attempt.mkdir(mode=0o700)
            backup = attempt
            break
        except FileExistsError:
            continue
    if backup is None:
        raise UpgradeError("UPGRADE_FAILED", "无法创建唯一备份目录；项目未改动。")
    (backup / "wheel").mkdir(mode=0o700)
    _write_new(backup / "wheel" / state.old_wheel_name, state.old_wheel)
    _write_new(backup / "framework-wheel.sha256", state.marker)
    _write_new(backup / "pyproject.toml", state.pyproject)
    _write_new(backup / "requirements.lock", state.lock)
    _clone_tree(root / ".venv", backup / "venv")
    env_digest = _environment_digest(backup / "venv")
    if env_digest != _environment_digest(root / ".venv"):
        raise UpgradeError("PROJECT_CHANGED", "旧环境与备份不一致，已停止切换。")
    manifest = {
        "protocol": "factorlab.upgrade/1",
        "state": "prepared",
        "old_version": __version__,
        "new_version": candidate.version,
        "old_wheel": state.old_wheel_name,
        "old_wheel_sha256": _sha256(state.old_wheel),
        "venv_sha256": env_digest,
        "new_wheel": candidate.name,
        "new_wheel_sha256": candidate.sha256,
        "created_at": _iso(),
    }
    _write_manifest(backup, manifest)
    _fsync_dir(backup)
    _fsync_dir(backups)
    return backup, manifest


def _write_manifest(backup: Path, manifest: dict) -> None:
    data = (json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
    temp = backup / f".manifest-{uuid.uuid4().hex}.tmp"
    _write_new(temp, data, mode=0o600)
    os.replace(temp, backup / "manifest.json")
    _fsync_dir(backup)


def _write_journal(root: Path, journal: dict) -> None:
    local = root / ".factorlab"
    data = (json.dumps(journal, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
    if journal["state"] == "switching":
        # The shell can identify this one stage by inode without evaluating journal paths.
        witness = root / journal["stage"] / "switching.json"
        _write_new(witness, data)
        os.link(witness, local / "upgrade-journal.json")
    else:
        temp = local / f".upgrade-journal-{uuid.uuid4().hex}.tmp"
        _write_new(temp, data)
        os.replace(temp, local / "upgrade-journal.json")
    _fsync_dir(local)


def _journal_exists(root: Path) -> bool:
    return (root / ".factorlab" / "upgrade-journal.json").exists()


def _rollback(root: Path, identity: tuple[int, int], journal: dict, backup: Path, stage: Path) -> None:
    if not _same_root(root, identity):
        raise _RecoveryError("项目根目录已替换")
    local = root / ".factorlab"
    old_name = journal["old"]["wheel"]
    new_name = journal["new"]["wheel"]
    _validate_journal(root, journal)
    # Check every destination before changing any of them. A user edit stops recovery.
    expected = {
        "framework-wheel.sha256": journal["old"]["marker_sha256"],
        "pyproject.toml": journal["old"]["pyproject_sha256"],
        "requirements.lock": journal["old"]["lock_sha256"],
    }
    restore = {}
    for name, digest in expected.items():
        data = (backup / name).read_bytes()
        target = root / name
        if _sha256(data) != digest or target.is_symlink():
            raise _RecoveryError("备份文件或恢复目标不安全")
        current = _sha256(target.read_bytes())
        if current != digest:
            if current != journal["new"]["files"][name]:
                raise _RecoveryError("项目文件已被修改")
            restore[target] = data
    old_path = local / old_name
    old_data = (backup / "wheel" / old_name).read_bytes()
    if (_sha256(old_data) != journal["old"]["wheel_sha256"] or old_path.is_symlink()
            or (old_path.exists() and old_path.read_bytes() != old_data)):
        raise _RecoveryError("旧 wheel 或其备份已变化")
    target = root / ".venv"
    saved = stage / "old-venv"
    old_env = saved if saved.exists() else target
    if (_directory_id(old_env) != journal["old"]["venv"]
            or _environment_digest(old_env) != journal["old"]["venv_sha256"]
            or _environment_digest(backup / "venv") != journal["old"]["venv_sha256"]):
        raise _RecoveryError("旧环境或其备份已变化")
    if saved.exists():
        if target.is_symlink() or target.exists():
            if _directory_id(target) != journal["new"]["venv"]:
                raise _RecoveryError("当前环境已被替换")
            # The switched environment can contain user files added after a crash.
            # Reserve a fresh directory outside the stage that rollback removes.
            retained = backup / "switched"
            try:
                retained.mkdir(mode=0o700)
            except FileExistsError:
                retained = Path(tempfile.mkdtemp(prefix="switched-", dir=backup))
            os.rename(target, retained / ".venv")
            _fsync_dir(retained)
            _fsync_dir(backup)
        os.rename(saved, target)
    for target, data in restore.items():
        temp = stage / f".restore-{uuid.uuid4().hex}"
        _write_new(temp, data, mode=0o644)
        os.replace(temp, target)
    if not old_path.exists():
        temp = stage / f".restore-{uuid.uuid4().hex}"
        _write_new(temp, old_data, mode=0o644)
        os.link(temp, old_path)
    new_path = local / new_name
    if (not new_path.is_symlink() and new_path.exists()
            and new_path.samefile(stage / "new" / new_name)
            and _sha256(new_path.read_bytes()) == journal["new"]["wheel_sha256"]):
        new_path.unlink()
    _fsync_dir(root)
    _fsync_dir(local)
    # Verification after restore.
    for name, digest in expected.items():
        if _sha256((root / name).read_bytes()) != digest:
            raise _RecoveryError("恢复后的文件与旧摘要不一致")
    if _sha256((local / old_name).read_bytes()) != journal["old"]["wheel_sha256"]:
        raise _RecoveryError("恢复后的旧 wheel 不一致")
    try:
        manifest = json.loads((backup / "manifest.json").read_bytes())
        if isinstance(manifest, dict):
            manifest["state"] = "rolled_back"
            _write_manifest(backup, manifest)
    except (OSError, ValueError):
        pass
    (local / "upgrade-journal.json").unlink(missing_ok=True)
    _fsync_dir(local)
    try:
        _remove_tree(stage)
    except OSError:
        pass


def _transaction_digest(journal: dict) -> str:
    binding = {k: v for k, v in journal.items() if k not in ("state", "committed_at")}
    return _sha256(json.dumps(binding, sort_keys=True).encode())


def _validate_journal(root: Path, journal: dict) -> tuple[Path, Path]:
    local = root / ".factorlab"
    if (not isinstance(journal, dict) or journal.get("protocol") != "factorlab.upgrade/1"
            or not re.fullmatch(r"\.factorlab/backups/[0-9]{8}T[0-9]{6}Z-[a-f0-9]{8}", journal["backup"])
            or not re.fullmatch(r"\.factorlab/\.upgrade-stage-[a-z0-9_]{8}", journal["stage"])
            or not _version(journal["old"]["wheel"]) or not _version(journal["new"]["wheel"])):
        raise _RecoveryError("事务日志格式无效")
    backup = root / journal["backup"]
    stage = root / journal["stage"]
    if (backup.parent.is_symlink() or backup.is_symlink() or stage.is_symlink()
            or (backup / "wheel").is_symlink() or (backup / "venv").is_symlink()
            or (backup / "manifest.json").is_symlink()
            or journal["directories"] != [_directory_id(p) for p in (root, local, backup)]
            or (stage.exists() and _directory_id(stage) != journal["stage_id"])):
        raise _RecoveryError("事务目录已替换")
    manifest = json.loads((backup / "manifest.json").read_bytes())
    if (manifest["transaction_sha256"] != _transaction_digest(journal)
            or (journal["state"] == "committed" and manifest["state"] != "committed")
            or (journal["state"] == "switching" and not (
                stage / "switching.json").samefile(local / "upgrade-journal.json"))):
        raise _RecoveryError("事务日志与备份不匹配")
    return backup, stage


def _recover(root: Path, identity: tuple[int, int]) -> str | None:
    local = root / ".factorlab"
    journal_path = local / "upgrade-journal.json"
    if local.is_symlink():
        raise UpgradeError("UNSAFE_PROJECT_PATH", "项目包含不允许的符号链接：.factorlab。")
    if journal_path.is_symlink():
        raise UpgradeError("UPGRADE_RECOVERY_FAILED", "事务日志路径不安全，无法自动恢复；请保留现场。")
    if not journal_path.exists():
        return None
    try:
        journal = json.loads(journal_path.read_bytes())
    except (OSError, ValueError):
        raise UpgradeError("UPGRADE_RECOVERY_FAILED", "升级事务日志损坏，无法自动恢复；请保留现场并联系维护者。") from None
    try:
        backup, stage = _validate_journal(root, journal)
    except (_RecoveryError, OSError, KeyError, TypeError, ValueError):
        raise UpgradeError("UPGRADE_RECOVERY_FAILED", "升级事务日志内容无效，无法自动恢复；请保留现场。") from None
    if journal.get("state") == "committed":
        try:
            if stage.exists():
                _remove_tree(stage)
            journal_path.unlink(missing_ok=True)
            _fsync_dir(local)
        except OSError:
            raise UpgradeError("UPGRADE_RECOVERY_FAILED", "上次升级已提交，但清理临时文件失败；请检查 .factorlab 权限后重试。") from None
        return "cleaned"
    if journal.get("state") != "switching":
        raise UpgradeError("UPGRADE_RECOVERY_FAILED", "升级事务状态无法识别，请保留现场。")
    if not backup.is_dir():
        raise UpgradeError("UPGRADE_RECOVERY_FAILED", "缺少升级备份，无法自动恢复；请保留现场。")
    try:
        _rollback(root, identity, journal, backup, stage)
    except (_RecoveryError, OSError, KeyError, TypeError, ValueError):
        raise UpgradeError("UPGRADE_RECOVERY_FAILED", "自动恢复未完成；请保留现场并重新运行升级入口。") from None
    return "rolled_back"


def _verify_inputs(root: Path, identity: tuple[int, int], state: State,
                   candidate: Candidate, wheel: Path) -> None:
    _verify_root(root, identity)
    current = {
        "pyproject.toml": _check_regular(root / "pyproject.toml", "PROJECT_CHANGED", "项目文件已变化。"),
        "requirements.lock": _check_regular(root / "requirements.lock", "PROJECT_CHANGED", "项目文件已变化。"),
        "framework-wheel.sha256": _check_regular(root / "framework-wheel.sha256", "PROJECT_CHANGED", "项目文件已变化。"),
        "wheel": _check_regular(root / ".factorlab" / state.old_wheel_name, "PROJECT_CHANGED", "本地 wheel 已变化。"),
    }
    if (current["pyproject.toml"] != state.pyproject or current["requirements.lock"] != state.lock
            or current["framework-wheel.sha256"] != state.marker or current["wheel"] != state.old_wheel):
        raise UpgradeError("PROJECT_CHANGED", "项目在升级期间被修改，已取消且未切换。")
    try:
        wheel_bytes = wheel.read_bytes()
        sidecar = Path(str(wheel) + ".sha256").read_bytes().decode("ascii").split()
    except (OSError, UnicodeError):
        raise UpgradeError("PROJECT_CHANGED", "新 wheel 或摘要文件在升级期间不可读，已取消。") from None
    if wheel_bytes != candidate.data or sidecar != [candidate.sha256, candidate.name]:
        raise UpgradeError("PROJECT_CHANGED", "新 wheel 或摘要文件在升级期间发生变化，已取消。")
    try:
        live = live_business_locks(root)
    except ProjectError as exc:
        raise UpgradeError(str(exc), "项目的 artifacts 或锁路径不安全，拒绝升级。") from None
    if live:
        raise UpgradeError("UPGRADE_BUSY",
                           "检测到 Studio、运行、采集或恢复在准备期间启动并持有锁；请先停止相关进程后重试。")


def _commit(root: Path, identity: tuple[int, int], stage: Path, backup: Path, manifest: dict,
            state: State, candidate: Candidate, new_pyproject: bytes, marker: bytes) -> str:
    local = root / ".factorlab"
    old_name = state.old_wheel_name
    new_name = candidate.name
    journal = {
        "protocol": "factorlab.upgrade/1",
        "state": "switching",
        "txn_id": uuid.uuid4().hex,
        "old_version": __version__,
        "new_version": candidate.version,
        "backup": backup.relative_to(root).as_posix(),
        "stage": stage.relative_to(root).as_posix(),
        "stage_id": _directory_id(stage),
        "directories": [_directory_id(p) for p in (root, local, backup)],
        "old": {
            "venv": _directory_id(root / ".venv"),
            "venv_sha256": manifest["venv_sha256"],
            "wheel": old_name,
            "wheel_sha256": _sha256(state.old_wheel),
            "marker_sha256": _sha256(state.marker),
            "pyproject_sha256": _sha256(state.pyproject),
            "lock_sha256": _sha256(state.lock),
        },
        "new": {
            "wheel": new_name, "wheel_sha256": candidate.sha256,
            "venv": _directory_id(stage / "venv"),
            "files": {"framework-wheel.sha256": _sha256(marker),
                      "requirements.lock": _sha256(candidate.lock),
                      "pyproject.toml": _sha256(new_pyproject)},
        },
    }
    journal_written = False
    committed = False
    try:
        _verify_root(root, identity)
        manifest["transaction_sha256"] = _transaction_digest(journal)
        _write_manifest(backup, manifest)
        _write_journal(root, journal)
        journal_written = True
        _verify_root(root, identity)
        os.rename(root / ".venv", stage / "old-venv")
        _verify_root(root, identity)
        os.rename(stage / "venv", root / ".venv")
        _verify_root(root, identity)
        old_path = local / old_name
        if old_path.is_symlink():
            raise UpgradeError("UNSAFE_PROJECT_PATH", "旧 wheel 路径不安全。")
        old_path.unlink()
        _verify_root(root, identity)
        if (local / new_name).is_symlink():
            raise UpgradeError("UNSAFE_PROJECT_PATH", "新 wheel 路径不安全。")
        # Retain the staged inode as proof of ownership through commit or rollback.
        os.link(stage / "new" / new_name, local / new_name)
        _verify_root(root, identity)
        os.replace(stage / "new" / "framework-wheel.sha256", root / "framework-wheel.sha256")
        os.replace(stage / "new" / "requirements.lock", root / "requirements.lock")
        os.replace(stage / "new" / "pyproject.toml", root / "pyproject.toml")
        _fsync_dir(root)
        _fsync_dir(local)
        _verify_root(root, identity)
        env = _clean_env()
        logs = stage / "logs"
        logs.mkdir(mode=0o700, exist_ok=True)
        _run([str(root / ".venv/bin/python"), "-I", "-B", "-m", "factorlab", "check",
              "--project", str(root)], cwd=root, env=env, timeout=120, code="CHECK_FAILED",
             message="切换后的最终 check 校验失败，正在回滚。",
             out_path=logs / "final.out", err_path=logs / "final.err")
        try:
            result = json.loads((logs / "final.out").read_bytes())
            final_ok = (result.get("framework") == candidate.version
                        and result.get("project_id") == state.config.get("project_id"))
        except (ValueError, AttributeError):
            final_ok = False
        if not final_ok:
            raise UpgradeError("CHECK_FAILED", "切换后的最终 check 输出与预期不一致，正在回滚。")
        if (local / new_name).read_bytes() != candidate.data:
            raise UpgradeError("PROJECT_CHANGED", "切换后的本地 wheel 与快照不一致，正在回滚。")
        if _sha256((root / "framework-wheel.sha256").read_bytes()) != _sha256(marker):
            raise UpgradeError("PROJECT_CHANGED", "切换后的摘要文件不一致，正在回滚。")
        if _sha256((root / "requirements.lock").read_bytes()) != _sha256(candidate.lock):
            raise UpgradeError("PROJECT_CHANGED", "切换后的依赖锁不一致，正在回滚。")
        if _sha256((root / "pyproject.toml").read_bytes()) != _sha256(new_pyproject):
            raise UpgradeError("PROJECT_CHANGED", "切换后的 pyproject.toml 不一致，正在回滚。")
        manifest["state"] = "committed"
        manifest["committed_at"] = _iso()
        _write_manifest(backup, manifest)
        _write_journal(root, dict(journal, state="committed", committed_at=manifest["committed_at"]))
        committed = True
    except Exception as exc:
        if not committed:
            if journal_written or _journal_exists(root):
                try:
                    _rollback(root, identity, journal, backup, stage)
                except Exception:
                    raise UpgradeError("UPGRADE_ROLLBACK_FAILED",
                                       "升级切换失败且回滚未完成；请保留现场并重新运行升级入口。") from None
            if isinstance(exc, UpgradeError):
                raise
            if isinstance(exc, _Interrupted):
                raise UpgradeError("UPGRADE_INTERRUPTED", "升级被中断，已回滚到升级前状态；请重新执行。") from None
            raise UpgradeError("UPGRADE_FAILED", "升级切换失败，已回滚到升级前状态；请重新执行升级。") from exc
    warnings = []
    try:
        if _same_root(stage, tuple(journal["stage_id"])):
            _remove_tree(stage)
    except OSError:
        warnings.append("临时目录清理失败")
    try:
        (local / "upgrade-journal.json").unlink(missing_ok=True)
        _fsync_dir(local)
    except OSError:
        warnings.append("事务日志清理失败")
    return "ok" if not warnings else "warning: " + "；".join(warnings)


def _guard_demo(root: Path) -> None:
    parts = root.parts
    if (re.fullmatch(r"[0-9a-f]{64}", root.name)
            and len(parts) >= 4 and parts[-4:-1] == ("var", "demo", "releases")
            and (root / "receipt.json").is_file()):
        raise UpgradeError(
            "DEMO_PROTECTED",
            "这是 var/demo/releases 下的已验演示冻结副本，禁止原地升级以保留发布链。"
            "请将整个副本复制到 var/demo 之外的可写目录（例如 cp -R var/demo/releases/<release> <可写目录>），"
            "在新副本运行 ./update-framework.sh；或使用 python3 -I scripts/build.py 重新构建并发布演示。")


def _upgrade_locked(root: Path, wheel: Path, offline: bool,
                    identity: tuple[int, int]) -> dict:
    _verify_root(root, identity)
    recovered = _recover(root, identity)
    if recovered == "rolled_back":
        raise UpgradeError("UPGRADE_RETRY_REQUIRED",
                           "检测到上次升级中断，已恢复到升级前状态；请重新执行升级。")
    if recovered == "cleaned":
        raise UpgradeError("UPGRADE_RETRY_REQUIRED",
                           "上次升级已提交，已清理残留临时文件；请确认后重新执行升级。")
    _guard_demo(root)
    numbers = _version(wheel.name)
    if numbers is None:
        raise UpgradeError("WHEEL_VERSION_INVALID",
                           "新 wheel 文件名必须为 factorlab_framework-X.Y.Z-py3-none-any.whl，"
                           "X、Y、Z 为非负十进制整数且无前导零，不支持预发布、dev 或本地版本。")
    current = _version(f"factorlab_framework-{__version__}-py3-none-any.whl")
    if current is None:
        raise UpgradeError("CURRENT_VERSION_INVALID",
                           "当前项目框架版本不是规范的 X.Y.Z 数字版本，无法自动升级。")
    version = wheel.name[len("factorlab_framework-"):-len("-py3-none-any.whl")]
    if numbers <= current:
        raise UpgradeError("UPGRADE_NOT_NEWER",
                           "仅支持升级到严格更高的 X.Y.Z 版本，已拒绝同版本或降级 wheel。")
    candidate = _verify_wheel(wheel, version, numbers)
    state = _gate(root)
    if os.path.lexists(root / ".factorlab" / candidate.name):
        raise UpgradeError("WHEEL_EXISTS", "同名 wheel 已存在，已保留原文件并停止升级。")
    new_pyproject = _rewrite_pyproject(state.pyproject, __version__, candidate.version)
    stage_id = None
    try:
        _verify_root(root, identity)
        stage = _make_stage(root)
        stage_id = tuple(_directory_id(stage))
        installed = _install_environment(root, stage, state, candidate, new_pyproject, offline)
        _verify_inputs(root, identity, state, candidate, wheel)
        backup, manifest = _make_backup(root, state, candidate)
        _verify_inputs(root, identity, state, candidate, wheel)
        _verify_root(stage, stage_id)
        cleanup = _commit(root, identity, stage, backup, manifest, state, candidate,
                          new_pyproject, installed["marker"])
        return {
            "old_version": __version__,
            "new_version": candidate.version,
            "wheel": candidate.name,
            "wheel_sha256": candidate.sha256,
            "backup": backup.relative_to(root).as_posix(),
            "cleanup": cleanup,
        }
    except _Interrupted:
        raise UpgradeError("UPGRADE_INTERRUPTED", "升级被中断，已回滚到升级前状态；请重新执行。") from None
    except UpgradeError:
        raise
    except Exception:
        raise UpgradeError("UPGRADE_FAILED", "升级失败，项目保持原状；请查看提示后重试。") from None
    finally:
        if (stage_id is not None and _same_root(root, identity)
                and _same_root(stage, stage_id) and not _journal_exists(root)):
            try:
                _remove_tree(stage)
            except OSError:
                pass


def _install_signals() -> dict:
    previous = {}

    def handler(signum, frame):
        raise _Interrupted(signum)

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        try:
            previous[sig] = signal.signal(sig, handler)
        except (OSError, ValueError):
            pass
    return previous


def _restore_signals(previous: dict) -> None:
    for sig, handler in previous.items():
        try:
            signal.signal(sig, handler)
        except (OSError, ValueError):
            pass


def upgrade(project: Path, wheel: Path, *, offline: bool = False) -> dict:
    root = Path(project).expanduser().absolute()
    try:
        info = root.lstat()
    except OSError:
        raise UpgradeError("PROJECT_NOT_FOUND", "找不到项目目录。") from None
    if stat.S_ISLNK(info.st_mode):
        raise UpgradeError("UNSAFE_PROJECT_PATH", "项目根目录不能是符号链接。")
    if not stat.S_ISDIR(info.st_mode):
        raise UpgradeError("PROJECT_NOT_FOUND", "找不到项目目录。")
    try:
        with project_lock(root, exclusive=True, busy="UPGRADE_BUSY", error=UpgradeError):
            previous = _install_signals()
            try:
                return _upgrade_locked(root, Path(wheel).expanduser(), offline, (info.st_dev, info.st_ino))
            finally:
                _restore_signals(previous)
    except ProjectError as exc:
        raise UpgradeError(str(exc), "项目检查失败。") from None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="factorlab.update_framework", add_help=True)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--wheel", required=True, type=Path)
    parser.add_argument("--offline", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    try:
        result = upgrade(args.project, args.wheel, offline=args.offline)
    except UpgradeError as exc:
        print(f"错误：{exc.message or exc.code}（代码 {exc.code}）", file=sys.stderr)
        if exc.hint:
            print(exc.hint, file=sys.stderr)
        return 1
    except Exception:  # noqa: BLE001 - never leak paths, tokens or raw plugin details
        print("错误：升级失败，项目保持原状或已回滚。（代码 UPGRADE_FAILED）", file=sys.stderr)
        return 1
    print(f"框架升级完成：{result['old_version']} -> {result['new_version']}")
    print(f"新 wheel：{result['wheel']}  SHA-256：{result['wheel_sha256']}")
    print(f"备份位置：{result['backup']}（含旧 .venv、旧 wheel、framework-wheel.sha256、pyproject.toml、requirements.lock）")
    if result["cleanup"] != "ok":
        print(f"清理提示：{result['cleanup']}")
    print("新环境校验：.venv/bin/factorlab check 已通过；升级未改动业务代码、配置、artifacts/current.json 或模型调用开关。")
    print(f"历史运行核验：用备份中的旧环境与旧元数据隔离核对——复制项目并把 {result['backup']}/venv、wheel、framework-wheel.sha256、pyproject.toml、requirements.lock 还原到旧副本后执行 .venv/bin/python -I -B -m factorlab verify --run <旧ID>。")
    print("启动方式：确认或创建新运行后再启动——先执行 .venv/bin/factorlab run，再 ./start.sh；脚本不会自动执行 run。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
