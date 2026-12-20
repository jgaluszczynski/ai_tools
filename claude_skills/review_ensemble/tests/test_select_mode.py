"""Tests for review-ensemble mode selection."""

from __future__ import annotations

import json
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
        "full": select_mode.Complexity(6, ["sample"]),
        "delta_files": [],
        "delta": select_mode.Complexity(),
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


def score(points, *signals):
    return select_mode.Complexity(points, list(signals))


def test_first_simple_review_is_lite():
    assert choose(full=score(3, "149 lines")) == (
        "lite",
        "lite",
        "complexity 3 (149 lines)",
    )


@pytest.mark.parametrize(
    "points,tier",
    [(0, "lite"), (4, "lite"), (5, "mid"), (10, "mid"), (11, "high")],
)
def test_score_picks_tier(points, tier):
    assert choose(full=score(points, "x"))[:2] == (tier, tier)


def test_sensitive_path_lifts_lite_to_mid():
    mode, seats, reason = choose(
        full_files=["src/app.py", ".github/workflows/ci.yml"],
        full=score(1, "10 lines"),
    )
    assert (mode, seats) == ("mid", "mid")
    assert ".github/workflows/ci.yml" in reason


def test_risky_small_change_is_lifted_to_mid():
    mode, seats, reason = choose(full=score(4, "80 lines"), full_risky=3)
    assert (mode, seats) == ("mid", "mid")
    assert reason == (
        "complexity 4 (80 lines); lifted to mid: " + select_mode.RISKY_NOTE
    )
    assert choose(full=score(4, "80 lines"), full_risky=2)[0] == "lite"


def test_risky_delta_runs_mid_seats():
    mode, seats, reason = choose(
        prev_sha="abc1234",
        relation="ancestor",
        delta_files=["src/jobs.py"],
        delta=score(1, "20 lines"),
        delta_risky=4,
    )
    assert (mode, seats) == ("delta", "mid")
    assert select_mode.RISKY_NOTE in reason


def test_large_sensitive_change_is_high():
    assert choose(full_files=["src/auth.py"], full=score(12, "x"))[0] == "high"


def test_small_sensitive_change_is_mid():
    assert choose(full_files=["src/auth.py"], full=score(0))[0] == "mid"


def test_second_round_is_delta_on_lite_seats():
    mode, seats, reason = choose(
        prev_sha="3f2a91c0ffee",
        relation="ancestor",
        delta_files=["src/app.py"],
        delta=score(1, "40 lines"),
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


def test_complex_delta_runs_mid_seats():
    mode, seats, reason = choose(
        prev_sha="abc1234",
        relation="ancestor",
        delta_files=["src/app.py"],
        delta=score(5, "12 files reference the changed code"),
    )
    assert (mode, seats) == ("delta", "mid")
    assert "12 files reference" in reason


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
    assert "MODE_REASON='complexity 0 (trivial change)'\n" in out
    assert "SCORE=0\n" in out


def test_bad_base_is_select_error(tmp_path, capsys):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    code = select_mode.main(
        ["--repo", str(repo), "--runs-dir", str(tmp_path), "--base", "nope"]
    )
    assert code == 2
    assert "select_error:" in capsys.readouterr().err


# Complexity score, on real repositories.


def make_repo(tmp_path, files):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    write(repo, files)
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    return repo, head(repo)


def write(repo, files):
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def commit(repo, msg="change"):
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", msg)


def test_pure_rename_of_a_large_file_scores_zero(tmp_path):
    body = "".join(
        f"def f{i}(x):\n    if x:\n        return {i}\n" for i in range(200)
    )
    repo, base = make_repo(tmp_path, {"old/big.py": body})
    (repo / "new").mkdir()
    git(repo, "mv", "old/big.py", "new/big.py")
    commit(repo)
    result = select_mode.complexity(repo, base)
    assert result.score == 0
    assert result.reason() == "complexity 0 (trivial change)"


def test_whitespace_only_reformat_scores_zero(tmp_path):
    body = "".join(f"x{i} = {i}\n" for i in range(300))
    repo, base = make_repo(tmp_path, {"app.py": body})
    write(repo, {"app.py": body.replace(" = ", "  =  ")})
    commit(repo)
    assert select_mode.complexity(repo, base).score == 0


def test_large_flat_data_change_stays_below_high(tmp_path):
    repo, base = make_repo(
        tmp_path, {"app.py": "x = 1\n", "tests/test_app.py": "x\n"}
    )
    write(
        repo,
        {
            "app.py": "".join(f"ROW_{i} = {i}\n" for i in range(800)),
            "tests/test_app.py": "y\n",
        },
    )
    commit(repo)
    result = select_mode.complexity(repo, base)
    assert result.score == select_mode.MAX_SIZE_POINTS
    assert select_mode.tier_for(result.score, False) == "mid"


def test_small_change_to_widely_used_function_is_high(tmp_path):
    files = {
        "core/money.py": (
            "def convert_amount(value, rate):\n    return value * rate\n"
        ),
    }
    for i in range(30):
        files[f"svc/s{i}.py"] = (
            "from core.money import convert_amount\n"
            f"total = convert_amount({i}, 2)\n"
        )
    repo, base = make_repo(tmp_path, files)
    write(
        repo,
        {
            "core/money.py": (
                "def convert_amount(value, rate, currency):\n"
                "    if currency is None or rate <= 0:\n"
                "        raise ValueError(currency)\n"
                "    if currency == 'JPY':\n"
                "        return round(value * rate)\n"
                "    for fee in FEES:\n"
                "        value -= fee\n"
                "    return value * rate\n"
            )
        },
    )
    commit(repo)
    result = select_mode.complexity(repo, base)
    assert "30 files reference the changed code" in result.signals
    assert "signature changed: convert_amount" in result.signals
    assert select_mode.tier_for(result.score, False) == "high"


def test_fan_in_ignores_the_changed_files_themselves(tmp_path):
    repo, base = make_repo(
        tmp_path,
        {
            "a.py": "def helper_thing():\n    return 1\n",
            "b.py": "from a import helper_thing\n",
        },
    )
    write(
        repo,
        {
            "a.py": "def helper_thing():\n    return 2\n",
            "b.py": "from a import helper_thing\nhelper_thing()\n",
        },
    )
    commit(repo)
    result = select_mode.complexity(repo, base)
    assert not any("reference" in s for s in result.signals)


def test_decision_points_count(tmp_path):
    repo, base = make_repo(
        tmp_path, {"app.py": "x = 1\n", "tests/test_app.py": "x\n"}
    )
    code = "".join(
        f"def f{i}(a, b):\n    if a and b:\n        return 1\n"
        f"    while a or b:\n        a -= 1\n"
        for i in range(4)
    )
    write(repo, {"app.py": code, "tests/test_app.py": "y\n"})
    commit(repo)
    result = select_mode.complexity(repo, base)
    assert "8 decision points added" in result.signals


def test_tests_count_half_and_satisfy_the_test_signal(tmp_path):
    repo, base = make_repo(tmp_path, {"app.py": "x = 1\n"})
    write(
        repo,
        {
            "app.py": "".join(f"y{i} = {i}\n" for i in range(30)),
            "tests/test_app.py": "".join(f"t{i} = {i}\n" for i in range(200)),
        },
    )
    commit(repo)
    result = select_mode.complexity(repo, base)
    assert "131 lines" in result.signals
    assert "no test file changed" not in result.signals


def test_logic_without_tests_is_flagged(tmp_path):
    repo, base = make_repo(tmp_path, {"app.py": "x = 1\n"})
    write(repo, {"app.py": "".join(f"y{i} = {i}\n" for i in range(30))})
    commit(repo)
    assert "no test file changed" in select_mode.complexity(repo, base).signals


def test_contract_file_counts(tmp_path):
    repo, base = make_repo(tmp_path, {"api/schema.proto": "message A {}\n"})
    write(repo, {"api/schema.proto": "message A { int32 b = 1; }\n"})
    commit(repo)
    result = select_mode.complexity(repo, base)
    assert any(
        s.startswith("contract file api/schema.proto") for s in result.signals
    )


def test_earlier_high_findings_raise_the_score(tmp_path):
    repo, base = make_repo(tmp_path, {"jobs.py": "x = 1\n"})
    write(repo, {"jobs.py": "x = 2\n"})
    commit(repo)
    runs_root = tmp_path / "review-ensemble"
    other = runs_root / "feature_old" / "20260101-000000"
    other.mkdir(parents=True)
    (other / "merged.json").write_text(
        json.dumps({"rows": [{"file": "jobs.py", "severity": "high"}]})
    )
    mine = runs_root / "this_branch"
    history = select_mode.past_high_files(runs_root, mine)
    assert history == {"jobs.py"}
    result = select_mode.complexity(repo, base, history=history)
    assert "earlier high findings in jobs.py" in result.signals
    assert select_mode.past_high_files(runs_root, other.parent) == set()


@pytest.mark.parametrize(
    "line,name",
    [
        ("def load_rows(path):", "load_rows"),
        ("    async def fetch(self):", "fetch"),
        ("export function parseQuery(q) {", "parseQuery"),
        ("export const useThing = (a) => a", "useThing"),
        ("func (s *Server) Handle(w http.ResponseWriter) {", "Handle"),
        ("pub fn decode(buf: &[u8]) -> Result<()> {", "decode"),
        ("public class OrderService {", "OrderService"),
        ("x = compute()", None),
    ],
)
def test_def_name(line, name):
    assert select_mode.def_name(line) == name


@pytest.mark.parametrize(
    "raw,path",
    [
        ("old/a.py => new/a.py", "new/a.py"),
        ("src/{old => new}/a.py", "src/new/a.py"),
        ("src/{ => sub}/a.py", "src/sub/a.py"),
        ("src/a.py", "src/a.py"),
    ],
)
def test_new_path(raw, path):
    assert select_mode._new_path(raw) == path


@pytest.mark.parametrize(
    "line,in_doc,code,still_doc",
    [
        ("    if x and y:", False, "    if x and y:", False),
        ("    # wait for the lock if needed", False, "", False),
        ('    msg = "retry if it fails"', False, "    msg = ", False),
        ('    """Return rows for the page.', False, "", True),
        ("    if this happens, stop", True, "", True),
        ('    """', True, "", False),
        ('    """One-line docstring for x."""', False, "", False),
    ],
)
def test_code_part_skips_prose(line, in_doc, code, still_doc):
    assert select_mode.code_part(line, in_doc) == (code, still_doc)


def test_comments_and_docstrings_add_no_decision_points(tmp_path):
    repo, base = make_repo(tmp_path, {"app.py": "x = 1\n"})
    write(
        repo,
        {
            "app.py": (
                "def load():\n"
                '    """Load rows for the page if any.\n\n'
                "    Loops while there is more, for each page.\n"
                '    """\n'
                "    # if the cache is cold, wait for it\n"
                '    return "if or for"\n'
            )
        },
    )
    commit(repo)
    signals = select_mode.complexity(repo, base).signals
    assert not any("decision points" in s for s in signals)
