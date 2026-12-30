import sqlite3
from contextlib import closing, contextmanager

import pytest
import test_project_collector_core_transaction_r1 as fixtures

from factorlab.production.collectors import (
    CollectorError,
    collector_database,
    transactions,
)

bound, project, template = fixtures.bound, fixtures.project, fixtures.template


def test_exclusive(bound):
    root, run, registry = bound

    @contextmanager
    def connect():
        with closing(sqlite3.connect(registry.path, timeout=0.02)) as db, db:
            yield db

    with registry._db() as writer:
        writer.execute("BEGIN EXCLUSIVE")
        try:
            with collector_database(root, run, connect):
                result = "unexpected entry"
        except CollectorError as exc:
            result = str(exc)
        except sqlite3.OperationalError as exc:
            result = exc.sqlite_errorname
    assert result == "COLLECTION_BUSY"


def test_caller_error_survives_rollback(bound):
    root, run, registry = bound
    failure = sqlite3.OperationalError("caller")
    failure.sqlite_errorcode = sqlite3.SQLITE_BUSY
    with pytest.raises(sqlite3.OperationalError) as caught:
        with collector_database(root, run, registry._db) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO settings VALUES ('test','x','y')")
            raise failure
    assert caught.value is failure
    with registry._db() as db:
        assert db.execute("SELECT 1 FROM settings WHERE id='test'").fetchone() is None


def test_non_lock_error_preserved(bound, monkeypatch):
    root, run, registry = bound
    failure = sqlite3.OperationalError("synthetic")
    failure.sqlite_errorcode = sqlite3.SQLITE_IOERR

    def fail(db):
        raise failure

    monkeypatch.setattr(transactions, "_schema", fail)
    with pytest.raises(sqlite3.OperationalError) as caught:
        with collector_database(root, run, registry._db):
            pytest.fail("unexpected entry")
    assert caught.value is failure


def test_locked_schema(bound):
    root, run, registry = bound
    uri = registry.path.as_uri() + "?cache=shared"

    @contextmanager
    def connect():
        with closing(sqlite3.connect(uri, uri=True, timeout=0.02)) as db, db:
            yield db

    with connect() as writer:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("CREATE TABLE locked_schema(id INTEGER)")
        try:
            with collector_database(root, run, connect):
                result = "unexpected entry"
        except CollectorError as exc:
            result = str(exc)
        except sqlite3.OperationalError as exc:
            result = exc.sqlite_errorname
        writer.rollback()
    assert result == "COLLECTION_BUSY"
