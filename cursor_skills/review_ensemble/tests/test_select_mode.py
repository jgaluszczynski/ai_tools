"""Tests for review-ensemble mode selection."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import select_mode  # noqa: E402


def choose(override=None, **kwargs):
    args = {
        "prev_sha": None,
        "relation": None,
        "full_files": ["src/app.py"],
        "full_lines": 400,
        "delta_files": [],
    }
    args.update(kwargs)
    return select_mode.choose_mode(override, **args)


@pytest.mark.parametrize(
    "path",
    [
        ".github/workflows/ci.yml",
        "src/auth/session.py",
        "app/oauth_client.py",
        "deploy/certs/server.crt",
        "config/tls/ca.pem",
        "Jenkinsfile",
        "lib/SecretStore.java",
    ],
)
def test_sensitive_paths(path):
    assert select_mode.is_sensitive(path)


@pytest.mark.parametrize(
    "path", ["src/app.py", "README.md", "tests/test_jobs.py", "docs/ci.md"]
)
def test_ordinary_paths(path):
    assert not select_mode.is_sensitive(path)


def test_first_small_review_is_lite():
    assert choose(full_lines=149) == ("lite", "149 changed lines")


def test_first_large_review_is_full():
    assert choose(full_lines=150)[0] == "full"


def test_sensitive_path_beats_lite():
    mode, reason = choose(
        full_files=["src/app.py", ".github/workflows/ci.yml"], full_lines=10
    )
    assert mode == "full"
    assert ".github/workflows/ci.yml" in reason


def test_second_round_is_delta():
    mode, reason = choose(
        prev_sha="3f2a91c0ffee",
        relation="ancestor",
        delta_files=["src/app.py"],
    )
    assert mode == "delta"
    assert "3f2a91c" in reason


def test_second_round_checks_only_delta_paths_for_sensitivity():
    mode, _ = choose(
        prev_sha="abc1234",
        relation="ancestor",
        full_files=[".github/workflows/ci.yml", "src/app.py"],
        delta_files=["src/app.py"],
    )
    assert mode == "delta"
    mode, _ = choose(
        prev_sha="abc1234",
        relation="ancestor",
        delta_files=["src/auth.py"],
    )
    assert mode == "full"


def test_second_round_without_changes_is_none():
    assert choose(prev_sha="abc1234", relation="ancestor")[0] == "none"


def test_rewritten_branch_is_not_delta():
    mode, reason = choose(
        prev_sha="abc1234", relation="diverged", delta_files=["src/app.py"]
    )
    assert mode == "full"
    assert "rewritten" in reason


@pytest.mark.parametrize("override", ["full", "lite"])
def test_override_wins(override):
    mode, reason = choose(
        override,
        prev_sha="abc1234",
        relation="ancestor",
        full_files=["src/auth.py"],
        delta_files=["src/auth.py"],
    )
    assert (mode, reason) == (override, "requested")


def test_delta_override_needs_previous_run():
    assert choose("delta")[0] == "full"
    assert choose("delta", prev_sha="abc1234", relation="diverged")[0] == (
        "delta"
    )
    assert choose("delta", prev_sha="abc1234", relation="missing")[0] == (
        "full"
    )


def git(repo, *args):
    subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.com",
            *args,
        ],
        check=True,
        capture_output=True,
    )


def head(repo):
    return subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def complete_run(runs_dir, name, sha):
    run = runs_dir / name
    run.mkdir(parents=True)
    for file, text in {
        "report.md": "# report\n",
        "merged.json": "{}\n",
        "head_sha": sha + "\n",
        "diff_mode": "branch\n",
    }.items():
        (run / file).write_text(text)
    return run


def test_select_end_to_end(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "app.py").write_text("x = 1\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    base = head(repo)
    (repo / "app.py").write_text("x = 2\ny = 3\n")
    (repo / "poetry.lock").write_text("lock\n" * 500)
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "change")
    runs = tmp_path / "runs"

    first = select_mode.select(repo, runs, base, "branch", None)
    assert first["MODE"] == "lite"
    assert first["PREV_RUN"] == ""

    reviewed = head(repo)
    (runs / "20260101-000000-incomplete").mkdir(parents=True)
    prev = complete_run(runs, "20260101-000000", reviewed)
    assert select_mode.select(repo, runs, base, "branch", None)["MODE"] == (
        "none"
    )

    (repo / "app.py").write_text("x = 2\ny = 4\n")
    git(repo, "commit", "-qam", "fix")
    second = select_mode.select(repo, runs, base, "branch", None)
    assert second["MODE"] == "delta"
    assert second["PREV_RUN"] == str(prev)
    assert second["PREV_SHA"] == reviewed

    uncommitted = select_mode.select(repo, runs, base, "uncommitted", None)
    assert uncommitted["MODE"] != "delta"


def test_main_prints_shell_assignments(tmp_path, capsys):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "a b.py").write_text("x = 1\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    code = select_mode.main(
        [
            "--repo",
            str(repo),
            "--runs-dir",
            str(tmp_path / "runs"),
            "--base",
            head(repo),
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "MODE=lite\n" in out
    assert "MODE_REASON='0 changed lines'\n" in out


def test_bad_base_is_select_error(tmp_path, capsys):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    code = select_mode.main(
        ["--repo", str(repo), "--runs-dir", str(tmp_path), "--base", "nope"]
    )
    assert code == 2
    assert "select_error:" in capsys.readouterr().err
