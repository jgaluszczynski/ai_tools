"""Local profile. No implicit upgrades or takeover of abandoned turns."""

import os
import secrets
import sqlite3
import stat
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

VERSION = 1
SCHEMA = """
CREATE TABLE projects(
    alias TEXT PRIMARY KEY, owner TEXT, owner_repo TEXT, source TEXT,
    source_ref TEXT, item_id TEXT,
    local_folder TEXT, activity_at TEXT, activity_root TEXT
);
CREATE TABLE checkouts(
    root TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(alias)
    ON DELETE CASCADE, repo TEXT NOT NULL, UNIQUE(project,root)
);
CREATE TABLE slices(
    id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(alias)
    ON DELETE CASCADE, root TEXT NOT NULL, repo TEXT NOT NULL,
    label TEXT NOT NULL, branch TEXT NOT NULL, scope TEXT NOT NULL,
    files TEXT NOT NULL, digest TEXT NOT NULL, revision INTEGER DEFAULT 1,
    phase TEXT NOT NULL DEFAULT 'planned', started_at TEXT, updated_at TEXT,
    base_sha TEXT, head_sha TEXT, fingerprint TEXT, checked_fingerprint TEXT,
    pr_number INTEGER, published_sha TEXT, pr_state TEXT,
    note TEXT, checks TEXT, next_action TEXT, blocker TEXT,
    FOREIGN KEY(project,root) REFERENCES checkouts(project,root),
    UNIQUE(repo,pr_number), UNIQUE(repo,branch)
);
CREATE TABLE needs(
    child TEXT REFERENCES slices(id) ON DELETE CASCADE,
    parent TEXT REFERENCES slices(id) ON DELETE NO ACTION,
    PRIMARY KEY(child,parent)
);
CREATE TABLE claims(
    slice_id TEXT PRIMARY KEY REFERENCES slices(id),
    root TEXT NOT NULL UNIQUE REFERENCES checkouts(root),
    token TEXT NOT NULL UNIQUE, claimed_at TEXT NOT NULL,
    old_branch TEXT NOT NULL, old_head TEXT NOT NULL,
    old_fingerprint TEXT NOT NULL, intended_branch TEXT NOT NULL,
    intended_base TEXT, before_checks TEXT
);
"""


def now():
    return datetime.now(timezone.utc).isoformat()


def profile():
    return Path.home() / "Library/Application Support/Workday/profile.sqlite3"


def _private(path, directory=False):
    info = path.lstat()
    if (
        info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != (0o700 if directory else 0o600)
        or not (stat.S_ISDIR if directory else stat.S_ISREG)(info.st_mode)
        or (not directory and info.st_nlink != 1)
    ):
        raise ValueError(f"unsafe Workday ownership/type/permissions: {path}")


def connect(path=None, timeout=1.0, *, readonly=False, create=True):
    path = Path(path or profile()).absolute()
    create = create and not readonly
    if not readonly:
        # Applies to SQLite journals and future files created by this CLI.
        os.umask(0o077)
    if create:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _private(path.parent, directory=True)
    for file in path.parent.iterdir():
        if file.name.startswith(path.name) or file.name.endswith(
            (".bak", ".backup", ".sqlite", ".sqlite3")
        ):
            _private(file)
    if create:
        try:
            path.touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            pass
    _private(path)
    mode = "ro" if readonly else "rw"
    db = sqlite3.connect(
        f"{path.as_uri()}?mode={mode}", uri=True, timeout=timeout
    )
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0 and create:
            with write(db):
                if not db.execute("PRAGMA user_version").fetchone()[0]:
                    if db.execute("SELECT 1 FROM sqlite_master").fetchone():
                        raise ValueError("unrecognized Workday database")
                    for statement in SCHEMA.strip().rstrip(";").split(";"):
                        db.execute(statement)
                    db.execute(f"PRAGMA user_version={VERSION}")
                version = db.execute("PRAGMA user_version").fetchone()[0]
        if version != VERSION:
            raise ValueError(f"unsupported Workday schema version: {version}")
        return db
    except Exception:
        db.close()
        raise


@contextmanager
def write(db):
    with db:
        db.execute("BEGIN IMMEDIATE")
        yield


def one(db, sql, *args):
    row = db.execute(sql, args).fetchone()
    if row is None:
        raise ValueError(f"no matching record: {args}")
    return row


def get(db, key):
    return one(db, "SELECT * FROM slices WHERE id=?", key)


def project(db, alias):
    return one(db, "SELECT * FROM projects WHERE alias=?", alias)


def parents(db, key):
    return [
        row[0]
        for row in db.execute(
            "SELECT parent FROM needs WHERE child=? ORDER BY parent", (key,)
        )
    ]


def guard(db, row, token=None):
    if get(db, row["id"])["revision"] != row["revision"]:
        raise ValueError("stale revision; inspect the slice again")
    claim = db.execute(
        "SELECT token FROM claims WHERE slice_id=?", (row["id"],)
    ).fetchone()
    if (claim[0] if claim else None) != token:
        raise ValueError("turn already claimed or wrong owner token")


def update(db, row, token=None, **fields):
    """Only call inside write(); field names are internal constants."""
    guard(db, row, token)
    fields["updated_at"] = now()
    assignments = ", ".join(f"{key}=?" for key in fields)
    db.execute(
        f"UPDATE slices SET {assignments},revision=revision+1 WHERE id=?",
        (*fields.values(), row["id"]),
    )


def claim(db, row, before, base):
    token = secrets.token_hex(16)
    with write(db):
        guard(db, row)
        if (
            row["phase"] == "planned"
            and db.execute(
                """SELECT 1 FROM slices WHERE project=?
               AND phase NOT IN ('planned','merged')""",
                (row["project"],),
            ).fetchone()
        ):
            raise ValueError("reconcile the active slice with next first")
        db.execute(
            """INSERT INTO claims(slice_id,root,token,claimed_at,old_branch,
               old_head,old_fingerprint,intended_branch,intended_base)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                row["id"],
                row["root"],
                token,
                now(),
                before.branch,
                before.head,
                before.fingerprint,
                row["branch"],
                base,
            ),
        )
    return token


def release(db, key, token):
    deleted = db.execute(
        "DELETE FROM claims WHERE slice_id=? AND token=?", (key, token)
    )
    if not deleted.rowcount:
        raise ValueError("wrong owner token")
