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
        "delta_lines": 0,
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


@pytest.mark.parametrize(
    "path", ["docs/security.md", "lenses/auth-review.md", "notes/secret.txt"]
)
def test_prose_is_never_sensitive(path):
    assert not select_mode.is_sensitive(path)


def test_prose_does_not_size_the_tier(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "app.py").write_text("x = 1\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    base = head(repo)
    (repo / "README.md").write_text("with lock and transaction\n" * 800)
    (repo / "app.py").write_text("x = 2\n")
    files, lines = select_mode.diff_stats(repo, base)
    assert lines == 2
    assert select_mode.risky_hits(repo, base, files) == 0


def test_deleted_file_is_listed_but_not_sized(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "big.json").write_text("{}\n" * 900)
    (repo / "app.py").write_text("x = 1\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    base = head(repo)
    git(repo, "rm", "-q", "big.json")
    (repo / "app.py").write_text("x = 2\n")
    files, lines = select_mode.diff_stats(repo, base)
    assert "big.json" in files
    assert lines == 2


def test_opus_ignores_prose_for_wide_signal():
    files = [f"{d}/f{i}.md" for d in ("a", "b", "c") for i in range(9)]
    assert select_mode.opus_effort(None, lines=2000, files=files, hits=0) == (
        "medium",
        "default",
    )


def test_first_small_review_is_lite():
    assert choose(full_lines=149) == ("lite", "lite", "149 changed lines")


@pytest.mark.parametrize(
    "lines,tier", [(150, "mid"), (600, "mid"), (601, "high"), (5000, "high")]
)
def test_size_picks_tier(lines, tier):
    assert choose(full_lines=lines)[:2] == (tier, tier)


def test_sensitive_path_lifts_lite_to_mid():
    mode, seats, reason = choose(
        full_files=["src/app.py", ".github/workflows/ci.yml"], full_lines=10
    )
    assert (mode, seats) == ("mid", "mid")
    assert ".github/workflows/ci.yml" in reason


def test_risky_small_change_is_lifted_to_mid():
    mode, seats, reason = choose(full_lines=80, full_risky=3)
    assert (mode, seats) == ("mid", "mid")
    assert reason == "80 changed lines; " + select_mode.RISKY_NOTE
    assert choose(full_lines=80, full_risky=2)[0] == "lite"


def test_risky_delta_runs_mid_seats():
    mode, seats, reason = choose(
        prev_sha="abc1234",
        relation="ancestor",
        delta_files=["src/jobs.py"],
        delta_lines=20,
        delta_risky=4,
    )
    assert (mode, seats) == ("delta", "mid")
    assert select_mode.RISKY_NOTE in reason


def test_large_sensitive_change_is_high():
    assert choose(full_files=["src/auth.py"], full_lines=700)[0] == "high"


def test_second_round_is_delta_on_lite_seats():
    mode, seats, reason = choose(
        prev_sha="3f2a91c0ffee",
        relation="ancestor",
        delta_files=["src/app.py"],
        delta_lines=40,
    )
    assert (mode, seats) == ("delta", "lite")
    assert "3f2a91c" in reason


def test_second_round_checks_only_delta_paths_for_sensitivity():
    mode, seats, _ = choose(
        prev_sha="abc1234",
        relation="ancestor",
        full_files=[".github/workflows/ci.yml", "src/app.py"],
        delta_files=["src/app.py"],
    )
    assert (mode, seats) == ("delta", "lite")
    mode, seats, _ = choose(
        prev_sha="abc1234",
        relation="ancestor",
        delta_files=["src/auth.py"],
    )
    assert (mode, seats) == ("delta", "mid")


def test_large_delta_runs_mid_seats():
    mode, seats, _ = choose(
        prev_sha="abc1234",
        relation="ancestor",
        delta_files=["src/app.py"],
        delta_lines=700,
    )
    assert (mode, seats) == ("delta", "mid")


def test_second_round_without_changes_is_none():
    assert choose(prev_sha="abc1234", relation="ancestor")[0] == "none"


def test_rewritten_branch_is_not_delta():
    mode, _, reason = choose(
        prev_sha="abc1234", relation="diverged", delta_files=["src/app.py"]
    )
    assert mode == "mid"
    assert "rewritten" in reason


@pytest.mark.parametrize("override", ["lite", "mid", "high"])
def test_override_wins(override):
    result = choose(
        override,
        prev_sha="abc1234",
        relation="ancestor",
        full_files=["src/auth.py"],
        delta_files=["src/auth.py"],
    )
    assert result == (override, override, "requested")


def test_delta_override_needs_previous_run():
    mode, _, reason = choose("delta")
    assert mode == "mid"
    assert reason.startswith("delta requested but no usable previous run")
    assert (
        choose(
            "delta",
            prev_sha="abc1234",
            relation="diverged",
            delta_files=["a.py"],
        )[0]
        == "delta"
    )
    assert choose("delta", prev_sha="abc1234", relation="missing")[0] == "mid"


def test_opus_medium_by_default():
    assert select_mode.opus_effort(
        None, lines=900, files=["a/x.py"], hits=0
    ) == ("medium", "default")


def test_opus_high_needs_two_signals():
    effort, reason = select_mode.opus_effort(
        None, lines=2000, files=["a/x.py"], hits=5
    )
    assert effort == "high"
    assert "2000 lines" in reason and "concurrency" in reason
    assert (
        select_mode.opus_effort(None, lines=2000, files=["a/x.py"], hits=0)[0]
        == "medium"
    )


def test_opus_wide_change_counts_as_signal():
    files = [f"{d}/f{i}.py" for d in ("a", "b", "c") for i in range(9)]
    effort, reason = select_mode.opus_effort(
        None, lines=100, files=files + ["src/auth.py"], hits=0
    )
    assert effort == "high"
    assert "dirs" in reason and "sensitive" in reason


@pytest.mark.parametrize("override", ["medium", "high"])
def test_opus_override(override):
    assert select_mode.opus_effort(override, lines=1, files=[], hits=0) == (
        override,
        "requested",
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
    assert first["SEATS"] == "lite"
    assert first["OPUS_EFFORT"] == "medium"
    assert first["SENSITIVE"] == "0"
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
    assert second["SEATS"] == "lite"
    assert second["PREV_RUN"] == str(prev)
    assert second["PREV_SHA"] == reviewed

    uncommitted = select_mode.select(repo, runs, base, "uncommitted", None)
    assert uncommitted["MODE"] != "delta"

    later = complete_run(runs, "20260102-000000", head(repo))
    (later / "pinned_base").write_text(base + "\n")
    assert select_mode.find_previous_run(runs) == prev

    pinned = select_mode.select(repo, runs, base, "branch", None, no_delta=True)
    assert pinned["MODE"] == "lite"
    assert pinned["PREV_RUN"] == ""
    assert pinned["PREV_SHA"] == ""


def test_risky_hits_counts_changed_lines_not_lockfiles(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "jobs.py").write_text("x = 1\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    base = head(repo)
    (repo / "jobs.py").write_text(
        "with lock:\n    run_in_transaction()\nretries = 3\nplain = 1\n"
    )
    (repo / "poetry.lock").write_text("lock\n" * 50)
    (repo / "migrations").mkdir()
    (repo / "migrations" / "0001.py").write_text("x = 1\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "change")
    files, _ = select_mode.diff_stats(repo, base)
    # 3 keyword lines in jobs.py (lock, run_in_transaction, retries)
    # + the migrations/ path; poetry.lock (path and content) is skipped.
    assert select_mode.risky_hits(repo, base, files) == 4


@pytest.mark.parametrize(
    "text,hit",
    [
        ("run_in_transaction()", True),
        ("acquire_lock()", True),
        ("deadlock", True),
        ("block = 1", False),
        ("clock()", False),
        ("traceback", False),
    ],
)
def test_risky_pattern_boundaries(text, hit):
    assert bool(select_mode.RISKY_PATTERN.search(text)) is hit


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
    assert "SEATS=lite\n" in out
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
