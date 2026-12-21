import argparse
import sqlite3
import ssl
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import github
import notify
import pytest

REPO = "team/tool"
START = "2026-10-01T00:00:00Z"


def cli(db, *args):
    parser = argparse.ArgumentParser()
    notify.add_commands(parser.add_subparsers())
    parsed = parser.parse_args(args)
    parsed.handler(db, parsed)


@pytest.fixture
def db(tmp_path):
    db = sqlite3.connect(tmp_path / "test profile.sqlite3")
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute(
        """CREATE TABLE slices(id TEXT PRIMARY KEY, repo TEXT, branch TEXT,
           head_sha TEXT, phase TEXT, pr_number INTEGER, started_at TEXT,
           project TEXT)"""
    )
    with db:
        notify.init_db(db)
        db.execute("INSERT INTO github_viewer VALUES (1,42)")
        db.execute("UPDATE alerts SET topic='private-topic'")
        db.execute(
            "INSERT INTO slices VALUES ('s',?,'t2b',?,'in_review',7,?,'a')",
            (REPO, "a" * 40, START),
        )
        notify.track(db, "s")
    yield db
    db.close()


@pytest.fixture(autouse=True)
def network(monkeypatch):
    env = SimpleNamespace(
        calls=[],
        posts=[],
        status=202,
        after=None,
        clock=1_800_000_000,
        viewer=42,
        state="open",
        head_sha="b" * 40,
        fail=False,
        reviews=[],
        comments=[],
    )

    def api(endpoint, *, pages=False):
        env.calls.append(endpoint)
        if endpoint == "/user":
            return {"id": env.viewer}
        if endpoint.endswith("/reviews?per_page=100"):
            return env.reviews
        if endpoint.endswith("/comments?per_page=100"):
            if "/issues/" in endpoint and env.fail:
                raise RuntimeError("private gh error")
            return env.comments
        assert endpoint.startswith("/repos/team/tool/pulls")
        second = endpoint.endswith("/8")
        pr = {
            "number": 8 if second else 7,
            "user": {"id": 42},
            "head": {
                "ref": "t2c" if second else "t2b",
                "repo": {"full_name": REPO},
                "sha": env.head_sha,
            },
            "base": {"repo": {"full_name": REPO}, "ref": "main"},
            "state": "open" if env.state == "open" else "closed",
            "merged_at": START if env.state == "merged" else None,
            "created_at": START,
        }
        return [pr] if pages else pr

    class Connection:
        def __init__(self, host, timeout, *, context):
            assert host == "ntfy.sh" and timeout > 0
            assert context.check_hostname
            assert context.verify_mode == ssl.CERT_REQUIRED
            env.context = context

        def request(self, method, path, body):
            assert method == "POST" and body == b"Review feedback arrived"
            env.posts.append(path)
            if not env.status:
                raise OSError(f"network failure {path}")

        def getresponse(self):
            return SimpleNamespace(
                status=env.status, getheader=lambda _: env.after
            )

        def close(self):
            pass

    monkeypatch.setattr(github, "_api", api)
    monkeypatch.setattr(notify.http.client, "HTTPSConnection", Connection)
    monkeypatch.setattr(notify.time, "time", lambda: env.clock)
    return env


@pytest.fixture
def empty_macos_trust(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    for key in ("SSL_CERT_FILE", "SSL_CERT_DIR"):
        monkeypatch.delenv(key, raising=False)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    monkeypatch.setattr(context, "load_verify_locations", Mock())
    monkeypatch.setattr(ssl, "create_default_context", lambda: context)
    monkeypatch.setattr(
        ssl, "get_default_verify_paths", lambda: SimpleNamespace(capath=None)
    )
    return context


@pytest.mark.parametrize(
    "platform, roots, capath, override, fallback",
    [
        ("darwin", 0, None, None, True),
        ("darwin", 1, None, None, False),
        ("darwin", 0, "/lazy", None, False),
        ("darwin", 0, None, "SSL_CERT_FILE", False),
        ("darwin", 0, None, "SSL_CERT_DIR", False),
        ("linux", 0, None, None, False),
    ],
)
def test_system_ca_fallback(
    monkeypatch,
    network,
    empty_macos_trust,
    platform,
    roots,
    capath,
    override,
    fallback,
):
    context = empty_macos_trust
    monkeypatch.setattr(sys, "platform", platform)
    if override:
        monkeypatch.setenv(override, "/custom")
    monkeypatch.setattr(context, "cert_store_stats", lambda: {"x509_ca": roots})
    monkeypatch.setattr(
        ssl, "get_default_verify_paths", lambda: SimpleNamespace(capath=capath)
    )
    notify._post("private-topic")
    assert network.context is context
    if fallback:
        context.load_verify_locations.assert_called_once_with(
            cafile="/etc/ssl/cert.pem"
        )
    else:
        context.load_verify_locations.assert_not_called()


def test_tls_failure_keeps_feedback_pending(db, network, empty_macos_trust):
    empty_macos_trust.load_verify_locations.side_effect = ssl.SSLError(
        "private-topic"
    )
    notify.poll(db)
    network.comments = [event(1)]
    health = notify.poll(db)
    assert "pending=2" in health and "ntfy unavailable" in health
    assert "private-topic" not in health and not network.posts


def event(key, **fields):
    return {
        "id": key,
        "user": {"id": 12, "type": "Bot"},
        "body": "private feedback",
        "html_url": "https://github.com/team/tool/pull/7",
        "submitted_at": START,
        **fields,
    }


def test_silent_complete_baseline_then_group_across_prs(db, network):
    with db:
        db.execute(
            "INSERT INTO slices VALUES ('s2',?,'t2c',?,'in_review',8,?,'b')",
            (REPO, "c" * 40, START),
        )
        notify.track(db, "s2")
    network.reviews = [event(1, state="APPROVED", body="")]
    network.comments = [event(2)]
    network.fail = True
    assert "stale" in notify.poll(db)
    assert not db.execute("SELECT * FROM feedback").fetchall()
    network.fail = False
    assert "pending=0" in notify.poll(db)
    network.comments[0]["body"] = network.reviews[0]["body"] = "edited"
    notify.poll(db)
    assert not network.posts
    network.comments.extend([event(3), event(4), event(5, user={"id": 42})])
    network.reviews.append(event(3, state="CHANGES_REQUESTED", body=""))
    network.status = 302
    assert "pending=10" in notify.poll(db)
    assert network.posts == ["/private-topic"]
    notify.poll(db)
    assert len(network.posts) == 1
    network.clock += 300
    network.status = 204
    assert "pending=0" in notify.poll(db)
    notify.poll(db)
    assert len(network.posts) == 2
    assert "private feedback" not in "\n".join(db.iterdump())


def test_pending_final_alert_retries_even_when_github_is_stale(db, network):
    notify.poll(db)
    network.state = "closed"
    network.comments = [event(1)]
    network.status = 429
    network.after = "600"
    assert "retired" in notify.poll(db)
    network.viewer = 43
    network.status = 204
    network.clock += 300
    assert "pending=2" in notify.poll(db)
    assert len(network.posts) == 1
    network.clock += 300
    health = notify.poll(db)
    assert "pending=0" in health and "stale" in health
    notify.poll(db)
    assert len(network.posts) == 2


@pytest.mark.parametrize("fields", [{}, {"body": False}, {"body": []}])
def test_incomplete_review_cannot_retire_or_consume_id(db, network, fields):
    notify.poll(db)
    network.state = "closed"
    review = event(1, state="COMMENTED")
    del review["body"]
    network.reviews = [{**review, **fields}]
    health = notify.poll(db)
    assert "stale" in health and "active" in health
    assert not db.execute("SELECT * FROM feedback").fetchall()
    assert not network.posts
    network.reviews = [
        {**review, "body": "now complete"},
        event(2, state="APPROVED", body=None),
    ]
    assert "retired" in notify.poll(db)
    notify.poll(db)
    assert network.posts == ["/private-topic"]


@pytest.mark.parametrize("state", ["closed", "merged"])
def test_final_complete_scan_retires_and_reopen_requires_opt_in(
    db, network, state
):
    original = db.execute("SELECT * FROM slices").fetchall()
    notify.poll(db)
    network.state = state
    network.comments = [event(1)]
    network.fail = True
    assert "active" in notify.poll(db)
    network.fail = False
    assert "retired" in notify.poll(db)
    assert len(network.posts) == 1
    with pytest.raises(ValueError, match="open"):
        cli(db, "alerts", "track", "s")
    network.state = "open"
    network.head_sha = "f" * 40
    network.comments.append(event(2))
    network.calls.clear()
    with db:
        notify.track(db, "s")
    notify.poll(db)
    assert network.calls == ["/user"]
    cli(db, "alerts", "track", "s")
    assert "active (open)" in notify.health(db)
    saved = db.execute("SELECT head_sha FROM pr_tracking").fetchone()
    assert saved[0] == network.head_sha
    network.status = 503
    assert "pending=2" in notify.poll(db)
    assert len(network.posts) == 2
    network.status = 200
    network.clock += 300
    assert "pending=0" in notify.poll(db)
    notify.poll(db)
    assert len(network.posts) == 3
    assert db.execute("SELECT * FROM slices").fetchall() == original


def test_retrack_before_first_complete_scan_remains_silent(db, network):
    cli(db, "alerts", "untrack", "s")
    network.comments.append(event(1))
    cli(db, "alerts", "track", "s")
    assert "pending=0" in notify.poll(db)
    assert not network.posts


def test_uncertain_delivery_untrack_and_clear_are_separate(db, network):
    notify.poll(db)
    network.status = None
    network.comments = [event(1)]
    health = notify.poll(db)
    assert "pending=2" in health and "private-topic" not in health
    cli(db, "alerts", "untrack", "s")
    with db:
        notify.track(db, "s")
    network.clock += 3600
    network.status = 429
    network.after = "7200"
    network.calls.clear()
    assert "pending=2" in notify.poll(db)
    assert network.calls == ["/user"]
    network.clock += 3600
    notify.poll(db)
    assert len(network.posts) == 2
    cli(db, "alerts", "clear")
    network.clock += 7200
    assert "pending=0" in notify.poll(db)
    assert len(network.posts) == 2
    with db:
        db.execute("DELETE FROM slices")
    assert not db.execute("SELECT * FROM feedback").fetchall()
    assert not db.execute("SELECT * FROM pr_tracking").fetchall()


def test_local_setup_rotation_and_test_only_by_request(
    db, network, monkeypatch, capsys
):
    with db:
        db.execute("UPDATE alerts SET topic=NULL")
    with pytest.raises(ValueError, match="terminal"):
        cli(db, "alerts", "setup")
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    cli(db, "alerts", "setup")
    first = capsys.readouterr().out.strip().split("/")[-1]
    assert len(first) == 64
    with pytest.raises(ValueError, match="rotate"):
        cli(db, "alerts", "setup")
    cli(db, "alerts", "rotate")
    second = capsys.readouterr().out.strip().split("/")[-1]
    assert first != second and len(second) == 64
    cli(db, "poll")
    assert not network.posts
    cli(db, "alerts", "test")
    cli(db, "alerts", "health")
    assert network.posts == ["/" + second]
    assert second not in capsys.readouterr().out


def test_wrong_viewer_and_overlap_do_not_advance(db, network):
    network.viewer = 43
    network.comments.append(event(1))
    assert "stale" in notify.poll(db)
    assert network.calls == ["/user"]
    assert not db.execute("SELECT * FROM feedback").fetchall()
    with notify._lock(db), pytest.raises(RuntimeError, match="running"):
        cli(db, "poll")
    assert network.calls == ["/user"]


def test_account_switch_during_scan_discards_batch(db, network, monkeypatch):
    api = github._api

    def switch(endpoint, **kwargs):
        if "/issues/" in endpoint:
            network.viewer = 43
        return api(endpoint, **kwargs)

    network.comments = [event(1)]
    monkeypatch.setattr(github, "_api", switch)
    assert "stale" in notify.poll(db)
    assert not db.execute("SELECT * FROM feedback").fetchall()
    assert "not scanned" in notify.health(db)
    assert not network.posts


def test_manual_commit_is_only_a_candidate_until_verified_binding(db, network):
    with db:
        db.execute("DELETE FROM pr_tracking")
        db.execute("UPDATE slices SET phase='local_done', pr_number=NULL")
    original = db.execute("SELECT * FROM slices").fetchone()
    assert "unbound s: team/tool#7" in notify.poll(db)
    assert db.execute("SELECT * FROM slices").fetchone() == original
    assert all("comments" not in call for call in network.calls)
    with pytest.raises(ValueError, match="bind"):
        cli(db, "alerts", "track", "s")
    with db:
        db.execute("UPDATE slices SET pr_number=7, head_sha=?", ("b" * 40,))
        notify.track(db, "s")
    assert "unbound" not in notify.poll(db)
    network.comments.append(event(1))
    notify.poll(db)
    assert network.posts == ["/private-topic"]
