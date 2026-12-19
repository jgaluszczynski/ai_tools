"""Exercise the real backlog-link CLI against disposable Git repositories."""

import fcntl
import json
import os
import re
import sqlite3
import subprocess
from pathlib import Path

import plans
import pytest
import store

ITEM = "plans/catalog"
DOC = "revisions/t2b.md"
ORIGINAL = b"# Catalog\r\n## Status\r\n- existing"


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root)


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


@pytest.fixture
def owner(tmp_path):
    install = Path.home() / ".cursor/skills/backlog-link"
    install.parent.mkdir(parents=True)
    install.symlink_to(Path(__file__).resolve().parents[2] / "backlog_link")
    root = tmp_path.resolve() / "link owner"
    (root / plans.LINKS).mkdir(parents=True)
    git(root, "init", "-q")
    return root


@pytest.fixture
def source(tmp_path, owner):
    root = tmp_path.resolve() / "my backlog"
    write(root / ITEM / plans.SUMMARY, ORIGINAL)
    write(root / ITEM / DOC, b"T2b writer\n## Status\nactive")
    write(root / "plans/v-done/old/__tldr.md", b"archived")
    git(root, "init", "-q")
    (owner / plans.LINKS / "catalog").symlink_to(root / ITEM)
    return root


@pytest.fixture
def summary(source):
    return source / ITEM / plans.SUMMARY


@pytest.fixture
def db(owner, source):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    with conn:
        conn.execute("CREATE TABLE projects(alias, owner, source, item_id)")
        conn.execute(
            "INSERT INTO projects VALUES('one', ?, ?, ?)",
            (str(owner), str(source), ITEM),
        )
        conn.execute("CREATE TABLE slices(id TEXT PRIMARY KEY, note, project)")
        conn.execute("INSERT INTO slices VALUES('sid', 'private note', 'one')")
        plans.init_db(conn)
        assert conn.in_transaction
    yield conn
    conn.close()


def sync(db, alias="one"):
    return plans.sync(db, store.project(db, alias))


def configure(source, alias="ps"):
    config = Path(os.environ["XDG_CONFIG_HOME"]) / "backlog-link/config.json"
    data = {"default": alias, "sources": {alias: str(source)}}
    write(config, json.dumps(data).encode())


def test_source_and_exact_match(owner, source, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "user config"))
    with pytest.raises(ValueError, match="configuration"):
        plans.resolve_link(owner, None, ITEM)
    assert plans.resolve_link(owner, str(source), ITEM) == source / ITEM
    configure(source)
    assert plans.resolve_link(owner, "ps", ITEM) == source / ITEM
    assert plans.resolve_link(owner, None, ITEM) == source / ITEM
    assert not (owner / plans.RULE).exists()
    with pytest.raises(ValueError, match="configuration"):
        plans.resolve_link(owner, "unknown", ITEM)
    with pytest.raises(ValueError, match="absent"):
        plans.resolve_link(owner, "ps", "plans/no-such-plan")
    with pytest.raises(ValueError):
        plans.resolve_link(owner, "ps", "catalog")
    configure(owner)
    with pytest.raises(ValueError, match="moved"):
        plans.resolve_link(owner, "ps", ITEM)
    configure(owner, str(source))
    with pytest.raises(ValueError, match="remapped"):
        plans.resolve_link(owner, str(source), ITEM)


def test_archive_is_opt_in(owner, source):
    path = str(source)
    old = "plans/v-done/old"
    (owner / plans.LINKS / "old").symlink_to(source / old)
    assert plans.discover(owner, path) == [ITEM]
    assert plans.discover(owner, path, archive=True) == [ITEM, old]
    with pytest.raises(ValueError, match="absent"):
        plans.resolve_link(owner, path, old)
    assert plans.resolve_link(owner, path, old, archive=True) == source / old


def test_moved_broken_and_raw_link(owner, source):
    path = str(source)
    link = owner / plans.LINKS / "catalog"
    link.unlink()
    (link.parent / "other").symlink_to(source / ITEM)
    with pytest.raises(ValueError, match="missing"):
        plans.resolve_link(owner, path, ITEM)
    link.symlink_to(f"{source}/plans/../{ITEM}")
    with pytest.raises(ValueError, match="moved"):
        plans.resolve_link(owner, path, ITEM)
    link.unlink()
    link.symlink_to(source / ITEM)
    (source / ITEM).rename(source / "plans/v-done/catalog")
    with pytest.raises(ValueError, match="broken"):
        plans.resolve_link(owner, path, ITEM)


@pytest.mark.parametrize(
    "bad", ["plans/v-done/old/__tldr.md", "issues", "plans/another"]
)
def test_preflight_before_any_summary_read(owner, source, bad, monkeypatch):
    def forbidden(*args):
        pytest.fail("unsafe discovery ran")

    monkeypatch.setattr(plans, "_backlog", forbidden)
    path = source / bad
    path.unlink(missing_ok=True)
    path.symlink_to(owner)
    with pytest.raises(ValueError, match="unsafe"):
        plans.discover(owner, str(source))


def test_summary_swapped_during_discovery(owner, source, summary, monkeypatch):
    run = plans._backlog

    def swap(*args):
        listing = run(*args)
        write(summary.with_suffix(".new"), ORIGINAL).replace(summary)
        return listing

    monkeypatch.setattr(plans, "_backlog", swap)
    with pytest.raises(RuntimeError, match="changed"):
        plans.resolve_link(owner, str(source), ITEM)


def test_approval_binds_documents_path_and_scope(source, summary):
    folder = source / ITEM
    files = [plans.SUMMARY, DOC]
    scope = "T2b writer; exclude T2c; parent acceptance"
    before = plans.scope_digest(folder, files, scope)
    summary.write_bytes(ORIGINAL + b"\r\n- progress")
    assert plans.scope_digest(folder, files, scope) == before
    assert plans.scope_digest(folder, files[::-1], scope) != before
    assert plans.scope_digest(folder, files, scope + "; split") != before
    assert plans.scope_digest(folder, [DOC], scope) != before
    summary.write_bytes(b"# Changed\n## Status\n")
    assert plans.scope_digest(folder, files, scope) != before
    summary.write_bytes(ORIGINAL)
    moved = folder.rename(source / "plans/new")
    assert plans.scope_digest(moved, files, scope) != before
    moved.rename(folder)
    (folder / DOC).write_text("T2b writer\n## Status\nwithdrawn")
    assert plans.scope_digest(folder, files, scope) != before


@pytest.mark.parametrize("bad", ["../other", "./file", "/other", "a/../file"])
def test_authorized_local_folder_rejects_traversal(tmp_path, bad):
    with pytest.raises(ValueError, match="relative"):
        plans.scope_digest(tmp_path.resolve(), [bad], "task")


def test_reject_linked_summary_revision_directory_and_fifo(source, summary):
    folder = source / ITEM
    assert plans.read_document(folder, DOC).startswith("T2b")
    summary.unlink()
    summary.symlink_to(folder / DOC)
    with pytest.raises(ValueError, match="unsafe"):
        plans.scope_digest(folder, [plans.SUMMARY], "task")
    moved = (folder / DOC).parent.rename(folder / "elsewhere")
    (folder / "revisions").symlink_to(moved)
    with pytest.raises(ValueError, match="unsafe"):
        plans.read_document(folder, DOC)
    os.mkfifo(folder / "pipe")
    with pytest.raises(ValueError, match="unsafe"):
        plans.read_document(folder, "pipe")


def test_queue_is_db_only_transactional_and_cascades(db, tmp_path):
    nonexistent = tmp_path / plans.SUMMARY
    plans.queue(db, "sid", "merged", nonexistent, "T2b")
    db.rollback()
    assert not plans.pending(db)
    with db:
        plans.queue(db, "sid", "merged", nonexistent, "T2b")
        with pytest.raises(RuntimeError, match="transaction"):
            sync(db)
    assert len(plans.pending(db)) == 1
    with db:
        db.execute("DELETE FROM slices")
    assert not plans.pending(db)
    assert not nonexistent.exists()


def enqueue(db, summary, phase="local_done"):
    with db:
        return plans.queue(db, "sid", phase, summary, "T2b writer")


def test_append_scoped_and_idempotent(owner, source, summary, db):
    write(source / ITEM / "private.md", b"personal")
    before = plans.scope_digest(summary.parent, [summary.name], "scope")
    for phase in ("local_done", "in_review", "merged"):
        assert enqueue(db, summary, phase) == enqueue(db, summary, phase)
    reports = sync(db)
    assert len(reports) == 3
    assert all("plans/catalog/__tldr.md: ??" in line for line in reports)
    assert "private" not in str(reports)
    assert not plans.pending(db)
    enqueue(db, summary)
    assert not sync(db)
    data = summary.read_bytes()
    assert data.startswith(ORIGINAL + b"\r\n- ")
    assert data.count(b"<!-- workday:") == 3
    assert len(re.findall(rb"- \d{4}-\d\d-\d\d T2b writer:", data)) == 3
    assert b"private" not in data
    assert b"\n" not in data.replace(b"\r\n", b"")
    assert plans.scope_digest(source / ITEM, [summary.name], "scope") == before
    assert (owner / plans.RULE).is_file()
    exclude = owner / ".git/info/exclude"
    assert b"/.cursor/plans/catalog" in exclude.read_bytes()
    assert not git(source, "ls-files", "--cached")


@pytest.mark.parametrize(
    "bad",
    [
        b"# No section",
        b"## Status\n## Else",
        b"## Status\n## Status",
        b"```\n## Status\n```",
        b"## Status\nDecisions\n=========",
    ],
)
def test_ambiguous_summary_stays_pending(owner, source, summary, db, bad):
    summary.write_bytes(bad)
    enqueue(db, summary)
    assert "pending" in sync(db)[0]
    assert "Status" in plans.pending(db)[0]
    assert summary.read_bytes() == bad
    assert not (owner / plans.RULE).exists()


def test_refresh_failure_retry_without_duplicate(
    owner, source, summary, db, monkeypatch
):
    summary.write_bytes(b"## Status\n")
    marker = enqueue(db, summary)
    run = plans._backlog

    def fail_refresh(root, *args):
        if args == ("status",):
            raise RuntimeError("refresh failed")
        return run(root, *args)

    with monkeypatch.context() as patch:
        patch.setattr(plans, "_backlog", fail_refresh)
        sync(db)
    assert "refresh failed" in plans.pending(db)[0]
    saved = summary.read_bytes()
    assert marker.encode() in saved and b"\r" not in saved
    sync(db)
    assert summary.read_bytes() == saved
    assert not plans.pending(db)
    assert (owner / plans.RULE).exists()


def test_competing_writer(owner, source, summary, db):
    enqueue(db, summary)
    with summary.open("rb") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        sync(db)
    assert "another Workday writer" in plans.pending(db)[0]
    assert summary.read_bytes() == ORIGINAL
    sync(db)
    assert not plans.pending(db)


@pytest.mark.parametrize("after_append", [False, True])
def test_interrupted_sync(
    owner, source, summary, db, monkeypatch, after_append
):
    key = enqueue(db, summary)

    def interrupt(*args):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(
            plans.os if after_append else plans,
            "fsync" if after_append else "_guard_refresh",
            interrupt,
        )
        with pytest.raises(KeyboardInterrupt):
            sync(db)
    assert plans.pending(db)
    assert (key.encode() in summary.read_bytes()) is after_append
    sync(db)
    assert not plans.pending(db)
    assert summary.read_bytes().count(key.encode()) == 1


@pytest.mark.parametrize("when", [1, 2])
def test_editor_save(owner, source, summary, db, monkeypatch, when):
    enqueue(db, summary)
    enqueue(db, summary, "in_review")
    guard = plans._guard_refresh
    calls = 0
    replacement = b"## Status\neditor save"

    def editor(*args):
        nonlocal calls
        calls += 1
        guard(*args)
        if calls == when:
            write(summary.with_suffix(".new"), replacement).replace(summary)

    monkeypatch.setattr(plans, "_guard_refresh", editor)
    sync(db)
    assert "concurrent" in plans.pending(db)[0]
    assert len(plans.pending(db)) == 2
    assert summary.read_bytes() == replacement


@pytest.mark.parametrize("target", [plans.RULE, Path(".git/info/exclude")])
def test_unsafe_refresh_defers(owner, source, summary, db, target):
    enqueue(db, summary)
    path = owner / target
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    path.symlink_to(summary)
    sync(db)
    assert "unsafe" in plans.pending(db)[0]
    assert summary.read_bytes() == ORIGINAL


def test_unmanaged_rule_is_not_overwritten(owner, source, summary, db):
    enqueue(db, summary)
    rule = write(owner / plans.RULE, b"my local rule")
    sync(db)
    assert "not managed" in plans.pending(db)[0]
    assert summary.read_bytes() == ORIGINAL
    assert rule.read_bytes() == b"my local rule"


@pytest.fixture
def other(owner):
    git(
        owner,
        "-c",
        "user.name=Local",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-qm",
        "base",
        "--allow-empty",
    )
    other = owner.parent / "other"
    git(owner, "worktree", "add", "-q", "--detach", str(other))
    return other


def test_worktrees_must_agree_before_any_edit(
    owner, other, source, summary, db
):
    exclude = owner / ".git/info/exclude"
    original = exclude.read_bytes()
    enqueue(db, summary)
    sync(db)
    assert "worktrees disagree" in plans.pending(db)[0]
    assert summary.read_bytes() == ORIGINAL
    assert not (owner / plans.RULE).exists()
    assert exclude.read_bytes() == original
    (other / plans.LINKS).mkdir(parents=True)
    (other / plans.LINKS / "catalog").symlink_to(source / ITEM)
    with db:
        db.execute("UPDATE projects SET owner=?", (str(other),))
    sync(db)
    assert not plans.pending(db)
    assert (other / plans.RULE).is_file()


def test_shared_summary_respects_owner(other, source, summary, db):
    independent = other.parent / "independent"
    (independent / plans.LINKS).mkdir(parents=True)
    git(independent, "init", "-q")
    (independent / plans.LINKS / "catalog").symlink_to(source / ITEM)
    enqueue(db, summary)
    assert "worktrees disagree" in sync(db)[0]
    with db:
        db.execute(
            "INSERT INTO projects VALUES ('two', ?, ?, ?)",
            (str(independent), str(source), ITEM),
        )
        db.execute("INSERT INTO slices VALUES('sid2', 'note', 'two')")
        plans.queue(db, "sid2", "local_done", summary, "T2c")
    assert len(sync(db, "two")) == 1
    assert not plans.pending(db, "two")
    assert "worktrees disagree" in plans.pending(db, "one")[0]
    assert "T2c" in summary.read_text() and "T2b" not in summary.read_text()
