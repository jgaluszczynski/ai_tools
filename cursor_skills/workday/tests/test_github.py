import json
import sqlite3
import subprocess
from urllib.parse import parse_qs, urlsplit

import github
import notify
import pytest

REPO = "team/tool"
START = "2026-10-01T00:00:00+00:00"
HEAD = "a" * 40


def raw_pr(number=7, *, author=42, source=REPO, **fields):
    return {
        "number": number,
        "user": {"id": author},
        "head": {"repo": {"full_name": source}, "ref": "t2b", "sha": HEAD},
        "base": {"repo": {"full_name": "Team/Tool"}, "ref": "trunk"},
        "created_at": "2026-10-02T00:00:00Z",
        "state": "open",
        "merged_at": None,
        "merge_commit_sha": "b" * 40,
        **fields,
    }


@pytest.fixture
def gh(monkeypatch):
    monkeypatch.setenv("WORKDAY_GH", "/test path/gh")
    responses = {}

    def run(cmd, **kwargs):
        assert cmd[:6] == [
            "/test path/gh",
            "api",
            "--hostname",
            "github.com",
            "--method",
            "GET",
        ]
        assert kwargs["stdin"] == subprocess.DEVNULL
        assert kwargs["check"] and 0 < kwargs["timeout"] <= 60
        assert kwargs["env"]["GH_PROMPT_DISABLED"] == "1"
        url = urlsplit(cmd[-1])
        if url.query:
            assert cmd[6:-1] == ["--paginate", "--slurp"]
            query = parse_qs(url.query)
            assert query["per_page"] == ["100"]
            if url.path.endswith("/pulls"):
                assert query["head"] == ["team:t2b"]
                assert query["state"] == ["all"]
        value = responses[url.path]
        if isinstance(value, Exception):
            raise value
        return subprocess.CompletedProcess(cmd, 0, json.dumps(value).encode())

    monkeypatch.setattr(subprocess, "run", run)
    return responses


def test_pinned_account_and_read_only_verification(gh):
    db = sqlite3.connect(":memory:")
    db.execute("BEGIN")
    notify.init_db(db)
    gh["/user"] = {"id": 42}
    with pytest.raises(RuntimeError, match="Set up"):
        github.verify_viewer(db)
    assert github.pin_viewer(db) == 42
    assert db.in_transaction
    db.commit()
    writes = db.total_changes
    assert github.verify_viewer(db) == 42
    assert db.total_changes == writes
    gh["/user"] = {"id": 43}
    for check in (github.verify_viewer, github.pin_viewer):
        with pytest.raises(RuntimeError, match="mismatch"):
            check(db)
    gh["/user"] = subprocess.TimeoutExpired("private", 1)
    with pytest.raises(RuntimeError, match="unavailable") as error:
        github.verify_viewer(db)
    assert "private" not in str(error.value)
    db.close()


def test_publication_requires_matching_repo_author_time_and_head(gh):
    gh["/repos/team/tool"] = {
        "full_name": "Team/Tool",
        "default_branch": "trunk",
    }
    assert github.default_branch(REPO) == "trunk"
    gh["/repos/team/tool/pulls"] = [
        [
            raw_pr(1, author=9),
            raw_pr(2, source="fork/tool"),
            raw_pr(3, created_at="2026-09-30T23:59:59Z"),
            raw_pr(4),
        ],
        [raw_pr(5), raw_pr(5)],
    ]
    matches = github.candidates(REPO, "t2b", 42, START)
    assert [pr["number"] for pr in matches] == [4, 5]
    gh["/repos/team/tool/pulls/4"] = raw_pr(4)
    pr = github.pull(REPO, 4)
    assert pr == matches[0]
    assert pr["merge_sha"] is None
    github.verify_pr(pr, REPO, "t2b", 42, START, HEAD)
    for changed in (
        {"repo": "other/tool"},
        {"head_repo": "fork/tool"},
        {"branch": "other"},
        {"head_sha": "f" * 40},
        {"author_id": 37},
    ):
        with pytest.raises(ValueError):
            github.verify_pr({**pr, **changed}, REPO, "t2b", 42, START, HEAD)


def test_merge_result_reachable_not_original_tip(tmp_path):
    def git(*args):
        return subprocess.check_output(
            [
                "git",
                "-c",
                "user.email=test@example.org",
                "-c",
                "user.name=Test",
                *args,
            ],
            cwd=tmp_path,
            text=True,
        ).strip()

    git("init", "-b", "trunk")
    git("commit", "--allow-empty", "-m", "base")
    stale = git("rev-parse", "HEAD")
    git("commit", "--allow-empty", "-m", "squash")
    result = git("rev-parse", "HEAD")
    git("commit", "--allow-empty", "-m", "another change")
    default = git("rev-parse", "HEAD")
    refs = git("show-ref")
    pr = github._pr(
        raw_pr(
            state="closed",
            merged_at="2026-10-03T00:00:00Z",
            merge_commit_sha=result,
        )
    )
    assert pr["head_sha"] == HEAD and pr["state"] == "merged"
    github.verify_merge(pr, REPO, "trunk", tmp_path, default)
    for sha in (stale, "d" * 40):
        with pytest.raises(RuntimeError, match="fetch"):
            github.verify_merge(pr, REPO, "trunk", tmp_path, sha)
    for changed in (
        {"state": "closed"},
        {"base": "old"},
        {"repo": "other/tool"},
        {"merge_sha": None},
    ):
        with pytest.raises(ValueError):
            github.verify_merge(
                {**pr, **changed}, REPO, "trunk", tmp_path, default
            )
    assert git("show-ref") == refs
    assert not (tmp_path / ".git" / "FETCH_HEAD").exists()


def test_paginated_feedback_policy(gh):
    def item(key, author=9, **fields):
        return {
            "user": {"id": author, "type": "Bot"},
            "id": key,
            "html_url": f"https://github.com/team/tool/pull/7#{key}",
            "submitted_at": START,
            **fields,
        }

    gh["/repos/team/tool/pulls/7/reviews"] = [
        [
            item(1, state="PENDING", body="draft", submitted_at=None),
            item(2, state="APPROVED", body=" "),
            item(3, state="APPROVED", body="nice"),
        ],
        [
            item(4, state="CHANGES_REQUESTED", body=None),
            item(5, author=42, state="COMMENTED", body="mine"),
        ],
    ]
    gh["/repos/team/tool/pulls/7/comments"] = [[item(3)], [item(4)]]
    last = "/repos/team/tool/issues/7/comments"
    gh[last] = [[item(3)], [item(4, author=42)]]
    events = github.feedback(REPO, 7, 42)
    assert [(e["kind"], e["id"]) for e in events] == [
        ("review", 3),
        ("review", 4),
        ("inline", 3),
        ("inline", 4),
        ("conversation", 3),
    ]
    assert all(set(e) == {"kind", "id", "url"} for e in events)
    gh[last] = [[item(3)], {"message": "partial"}]
    with pytest.raises(RuntimeError, match="Incomplete"):
        github.feedback(REPO, 7, 42)
