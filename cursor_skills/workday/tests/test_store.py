import os
import sqlite3
from contextlib import closing

import pytest
import repo
import store


def test_private_creation_and_readonly(tmp_path):
    path = store.profile()
    assert tmp_path in path.parents
    with pytest.raises(FileNotFoundError):
        store.connect(readonly=True)
    assert not path.parent.exists()
    os.umask(0)
    with closing(store.connect()) as db:
        assert db.row_factory == sqlite3.Row
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert path.stat().st_mode & 0o777 == 0o600
        assert path.parent.stat().st_mode & 0o777 == 0o700
        with store.write(db):
            db.execute("INSERT INTO projects(alias) VALUES ('test')")
            journal = path.with_suffix(".sqlite3-journal")
            assert journal.stat().st_mode & 0o777 == 0o600
    with closing(store.connect(readonly=True)) as db:
        assert store.project(db, "test")["alias"] == "test"
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            db.execute("DELETE FROM projects")


@pytest.mark.parametrize("suffix", ["", "-wal", "-shm", "-journal", ".bak"])
def test_modes(suffix):
    store.connect().close()
    path = store.profile()
    target = path.with_name(path.name + suffix)
    target.touch()
    target.chmod(0o644)
    with pytest.raises(ValueError, match="unsafe"):
        store.connect()


def test_unknown_schema_and_unsafe_home():
    with closing(store.connect()) as db:
        db.execute("PRAGMA user_version=99")
    with pytest.raises(ValueError, match="version"):
        store.connect()
    store.profile().parent.chmod(0o755)
    with pytest.raises(ValueError, match="unsafe"):
        store.connect()


def test_concurrent_claim_revision_and_timeout():
    with (
        closing(store.connect()) as db,
        closing(store.connect(timeout=0)) as b,
    ):
        with store.write(db):
            db.execute("INSERT INTO projects(alias) VALUES ('test')")
            db.execute("INSERT INTO checkouts VALUES ('/', 'test', 'o/r')")
            db.executemany(
                """INSERT INTO slices
                   (id,project,root,repo,label,branch,scope,files,digest)
                   VALUES (?,'test','/','o/r','label',?,'scope','[]','abc')""",
                [("1", "one"), ("2", "two")],
            )
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                with store.write(b):
                    pytest.fail("second writer")
        item = store.get(b, "1")
        state = repo.State("main", "sha", "fp", False)
        token = store.claim(db, item, state, "base")
        with pytest.raises(ValueError, match="claimed"):
            store.claim(b, item, state, "base")
        with pytest.raises(sqlite3.IntegrityError, match="root"):
            store.claim(b, store.get(b, "2"), state, "base")
        with pytest.raises(ValueError, match="token"), store.write(b):
            store.release(b, "1", "impostor")
        with store.write(db):
            store.update(db, item, token, note="private handoff")
            store.release(db, "1", token)
        with pytest.raises(ValueError, match="stale"), store.write(b):
            store.update(b, item, note="stale")
        assert store.get(b, "1")["note"] == "private handoff"
