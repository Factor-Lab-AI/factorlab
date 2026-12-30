import os

import pytest

from factorlab.production.collectors import store


@pytest.fixture
def fd(tmp_path):
    descriptor = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        yield descriptor
    finally:
        os.close(descriptor)


def test_kind(fd, tmp_path):
    a = tmp_path / "a"
    a.write_bytes(b"ok")
    os.link(a, tmp_path / "b")
    try:
        got = store.read(fd, "a")
    except (ValueError, OSError):
        got = "refused"
    assert got == "refused"


def test_bounded(fd, tmp_path):
    (tmp_path / "a").write_bytes(b"1234")
    try:
        got = store.read(fd, "a", 3)
    except (OSError, ValueError):
        got = "refused"
    assert got == "refused"


def test_swap(fd, tmp_path):
    a = tmp_path / "a"
    a.write_bytes(b"old")
    original = os.open

    def switched(name, *args, **kwargs):
        handle = original(name, *args, **kwargs)
        a.rename(tmp_path / "old")
        a.write_bytes(b"replacement")
        return handle

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "open", switched)
        try:
            got = store.read(fd, "a")
        except (OSError, ValueError):
            got = "refused"
    assert got == "refused"


def test_atomic(fd, tmp_path):
    def interrupt(handle):
        raise OSError("disk")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "fsync", interrupt)
        with pytest.raises(OSError):
            store.write(fd, "a", b"bytes")
    assert not (tmp_path / "a").exists()


def test_replacement(fd, tmp_path):
    store.write(fd, "a", b"old")
    try:
        store.write(fd, "a", b"new", replace=True)
    except OSError:
        pass
    assert store.read(fd, "a") == b"new"


def test_substitution(fd, tmp_path):
    sync = os.fsync

    def change(handle):
        sync(handle)
        if handle != fd:
            temp = next(tmp_path.iterdir())
            temp.rename(tmp_path / "moved")
            temp.symlink_to(tmp_path / "moved")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "fsync", change)
        try:
            store.write(fd, "a", b"bytes")
        except (ValueError, OSError):
            pass
    assert not (tmp_path / "a").is_symlink()


def test_replace_link(fd, tmp_path):
    other = tmp_path / "other"
    other.write_bytes(b"untouched")
    target = tmp_path / "a"
    target.symlink_to(other)
    try:
        store.write(fd, "a", b"bytes", replace=True)
    except (OSError, ValueError):
        pass
    assert target.is_symlink() and other.read_bytes() == b"untouched"


def test_nonblocking(fd, tmp_path):
    os.mkfifo(tmp_path / "pipe")
    with pytest.raises(OSError):
        store.read(fd, "pipe")
    store.write(fd, "single", b"first")
    with pytest.raises(FileExistsError):
        store.write(fd, "single", b"second")
    assert store.read(fd, "single") == b"first"


def test_leaf(fd, tmp_path):
    d = tmp_path / "nested"
    d.mkdir()
    (d / "data").write_bytes(b"private")
    values = []
    for call, args in [
        (store.read, ("nested/data",)),
        (store.write, ("nested/w", b"bad")),
        (store.move_new, ("nested/data", "moved")),
    ]:
        try:
            call(fd, *args)
        except (OSError, ValueError):
            values.append("reject")
    assert values == ["reject"] * 3 and not (d / "w").exists() and (d / "data").exists()


def test_collision(fd, tmp_path):
    from uuid import UUID

    token = UUID(int=1)
    original = tmp_path / ("." + token.hex)
    original.write_bytes(b"prior")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(store, "uuid4", lambda: token)
        with pytest.raises(FileExistsError):
            store.write(fd, "x", b"new")
    assert original.exists() and original.read_bytes() == b"prior"
