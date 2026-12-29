"""Tests for the review-ensemble merge rules."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

SCRIPT_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import merge  # noqa: E402

CHANGED = ["src/auth.py", "src/api.py", "src/jobs.py"]


def candidate(cid, severity="medium", **overrides):
    base = {
        "id": cid,
        "severity": severity,
        "confidence": 80,
        "category": "correctness",
        "file": "src/auth.py",
        "lines": f"{cid * 10}-{cid * 10 + 5}",
        "issue": f"Issue {cid} occurs on every input.",
        "evidence": f"line {cid * 10}",
        "fix": f"Fix {cid}",
        "fix_source": "reviewer",
    }
    base.update(overrides)
    return base


def verdict(cid, status="keep", **overrides):
    base = {
        "id": cid,
        "true_at_head": status == "keep",
        "verifiable": "src/auth.py:10" if status == "keep" else None,
        "actionable_specific": True,
        "author_would_fix": True,
        "generic": False,
        "severity": None,
        "corrected_issue": None,
        "verdict": status,
        "reason": "holds" if status == "keep" else "not true at head",
    }
    base.update(overrides)
    return base


def agree(*reviewers, severity="medium"):
    return [{"reviewer": r, "severity": severity} for r in reviewers]


def write_run(
    tmp_path,
    candidates,
    agreement,
    verdicts=None,
    changed=CHANGED,
    **normalized_extra,
):
    normalized = {
        "reviewers": ["sonnet", "sol", "lead", "neon", "bugbot", "security"],
        "budget_reached": [],
        "tools": "skipped: no read-only command",
        "candidates": candidates,
        "agreement": {str(k): v for k, v in agreement.items()},
        "duplicates_merged": 0,
        "checked_union": "read src/auth.py",
        "declined_shared": [],
    }
    normalized.update(normalized_extra)
    (tmp_path / "normalized.json").write_text(json.dumps(normalized))
    (tmp_path / "changed_files.txt").write_text("\n".join(changed) + "\n")
    if verdicts is not None:
        (tmp_path / "verdicts.json").write_text(json.dumps(verdicts))
    return tmp_path


def rows(out):
    return out["result"]["rows"]


def test_validator_drop_beats_agreement(tmp_path):
    run = write_run(
        tmp_path,
        [candidate(1, "high")],
        {1: agree("sonnet", "sol", "lead", severity="high")},
        [verdict(1, "drop")],
    )
    out = merge.run(run)
    assert rows(out) == []
    assert out["result"]["coverage"]["validator_dropped"] == 1
    assert out["result"]["verdict"]["status"] == "ready"


def test_two_reviewers_keep(tmp_path):
    run = write_run(
        tmp_path,
        [candidate(1, "low")],
        {1: agree("sonnet", "bugbot", severity="low")},
        [verdict(1)],
    )
    out = merge.run(run)
    assert [r["id"] for r in rows(out)] == [1]
    assert rows(out)[0]["agreed_by"] == ["sonnet", "bugbot"]


def test_single_medium_with_keep_keeps(tmp_path):
    run = write_run(
        tmp_path, [candidate(1, "medium")], {1: agree("lead")}, [verdict(1)]
    )
    out = merge.run(run)
    assert [r["id"] for r in rows(out)] == [1]
    assert out["result"]["verdict"]["status"] == "ready with fixes"


def test_single_low_drops_even_with_keep(tmp_path):
    run = write_run(
        tmp_path,
        [candidate(1, "low")],
        {1: agree("lead", severity="low")},
        [verdict(1)],
    )
    out = merge.run(run)
    assert rows(out) == []
    assert out["result"]["coverage"]["single_low"] == 1


def test_stated_assumption_is_flagged_not_an_issue(tmp_path):
    stated = "We assume venue ids are unique."
    run = write_run(
        tmp_path,
        [candidate(1, "high"), candidate(2, "low", assumption=stated)],
        {1: agree("bugbot", severity="high"), 2: agree("lead")},
        [verdict(1, assumption=stated), verdict(2, assumption=stated)],
    )
    out = merge.run(run)
    result = out["result"]
    assert rows(out) == []
    assert [r["label"] for r in result["flagged"]] == ["A1", "A2"]
    assert result["verdict"]["status"] == "ready"
    assert "Assumptions to confirm: A1, A2." in out["summary"]
    assert "### Assumptions to confirm" in out["summary"]
    assert stated in out["summary"]
    assert result["pick_list"] == "Nothing to fix."


def test_validator_null_assumption_keeps_the_issue(tmp_path):
    run = write_run(
        tmp_path,
        [candidate(1, "high", assumption="Stated, but the code differs.")],
        {1: agree("lead", severity="high")},
        [verdict(1, assumption=None)],
    )
    out = merge.run(run)
    assert [r["id"] for r in rows(out)] == [1]
    assert out["result"]["flagged"] == []
    assert out["result"]["verdict"]["status"] == "not ready"
    assert "Assumptions to confirm" not in out["summary"]


def test_unchecked_budget_drops_single_keeps_multi(tmp_path):
    run = write_run(
        tmp_path,
        [candidate(1, "high"), candidate(2, "high")],
        {1: agree("sonnet", severity="high"), 2: agree("sol", "neon")},
        [
            verdict(
                1, reason="unchecked: budget", verifiable=None, severity=None
            ),
            verdict(
                2,
                reason="unchecked: budget",
                verifiable=None,
                severity="low",
            ),
        ],
    )
    out = merge.run(run)
    kept = rows(out)
    assert [r["id"] for r in kept] == [2]
    assert kept[0]["severity"] == "high"
    assert "(reviewers:" not in kept[0]["finding"]
    assert out["result"]["coverage"]["unchecked"] == 1


def test_validator_severity_overrides_with_suffix(tmp_path):
    run = write_run(
        tmp_path,
        [candidate(1, "high")],
        {1: agree("security", "neon", severity="high")},
        [verdict(1, severity="medium")],
    )
    out = merge.run(run)
    row = rows(out)[0]
    assert row["severity"] == "medium"
    assert row["finding"].endswith("(reviewers: high)")
    assert out["result"]["verdict"]["status"] == "ready with fixes"


def test_corrected_issue_replaces_text(tmp_path):
    run = write_run(
        tmp_path,
        [candidate(1, "medium")],
        {1: agree("sonnet")},
        [verdict(1, corrected_issue="Issue 1 occurs only when x is None.")],
    )
    out = merge.run(run)
    row = rows(out)[0]
    assert row["finding"] == "Issue 1 occurs only when x is None."
    assert row["corrected"] is True
    assert out["result"]["coverage"]["text_corrected"] == 1


def test_out_of_diff_drops_before_verdict_lookup(tmp_path):
    run = write_run(
        tmp_path,
        [candidate(1, "high", file="./src/other.py")],
        {1: agree("sonnet", "sol", severity="high")},
        [],
    )
    out = merge.run(run)
    assert rows(out) == []
    assert out["result"]["coverage"]["out_of_diff"] == 1


def test_leading_dot_slash_in_candidate_path_is_in_diff(tmp_path):
    run = write_run(
        tmp_path,
        [candidate(1, "medium", file="./src/auth.py")],
        {1: agree("sonnet", "sol")},
        [verdict(1)],
    )
    assert [r["id"] for r in rows(merge.run(run))] == [1]


def test_ordering_high_priority_categories_first(tmp_path):
    cands = [
        candidate(1, "medium", category="correctness"),
        candidate(2, "high", category="performance"),
        candidate(3, "high", category="security", file="src/api.py"),
        candidate(4, "low", category="tests", file="src/jobs.py"),
        candidate(5, "high", category="correctness", file="src/jobs.py"),
    ]
    agreement = {
        1: agree("sonnet", "sol"),
        2: agree("lead", "neon", severity="high"),
        3: agree("security", "sol", severity="high"),
        4: agree("sonnet", "bugbot", severity="low"),
        5: agree("sonnet", "sol", "lead", severity="high"),
    }
    verdicts = [verdict(c["id"]) for c in cands]
    run = write_run(tmp_path, cands, agreement, verdicts)
    out = merge.run(run)
    assert [r["id"] for r in rows(out)] == [5, 3, 2, 1, 4]
    assert [r["n"] for r in rows(out)] == [1, 2, 3, 4, 5]
    assert out["result"]["verdict"] == {
        "status": "not ready",
        "sentence": "Rows 1, 2, 3 are high.",
    }


def test_cap_ten_rows_and_deferred_line(tmp_path):
    ids = list(range(1, 14))
    cands = [candidate(i, "low") for i in ids]
    agreement = {i: agree("sonnet", "sol", severity="low") for i in ids}
    run = write_run(tmp_path, cands, agreement, [verdict(i) for i in ids])
    out = merge.run(run)
    assert len(rows(out)) == 10
    assert [r["id"] for r in out["result"]["deferred"]] == [11, 12, 13]
    assert "Deferred: `src/auth.py:110-115`" in out["summary"]
    assert "| 10 | low |" in out["summary"]
    assert "| 11 |" not in out["summary"]


def test_no_validator_mode_applies_unchecked_rule(tmp_path):
    run = write_run(
        tmp_path,
        [candidate(1, "high"), candidate(2, "high")],
        {1: agree("sonnet", severity="high"), 2: agree("sol", "neon")},
    )
    out = merge.run(run, no_validator=True)
    assert [r["id"] for r in rows(out)] == [2]
    assert out["coverage"]["validator"] == "none (--no-validator)"


def test_summary_and_files_written(tmp_path):
    run = write_run(
        tmp_path,
        [candidate(1, "medium", issue="Pipe | in text")],
        {1: agree("sonnet", "sol")},
        [verdict(1)],
        duplicates_merged=3,
        budget_reached=["lead"],
    )
    out = merge.run(run)
    summary = (run / "summary.md").read_text()
    assert summary == out["summary"]
    assert summary.startswith("### Verdict\n\nready with fixes: Rows 1")
    assert "| `src/auth.py:10-15` | Pipe \\| in text | sonnet, sol |" in summary
    assert (
        "Omitted 3 findings (3 duplicates, 0 single-reviewer low, "
        "0 validator dropped, 0 unchecked (budget), 0 out of diff)."
    ) in summary
    assert "Text corrected: 0 rows." in summary
    merged = json.loads((run / "merged.json").read_text())
    assert merged["rows"][0]["n"] == 1
    coverage = json.loads((run / "coverage.json").read_text())
    assert coverage["budget_reached"] == ["lead"]
    assert coverage["duplicates"] == 3


def test_empty_table_renders_ready(tmp_path):
    run = write_run(tmp_path, [], {}, [])
    out = merge.run(run)
    assert "ready: No finding survived" in out["summary"]
    assert "No findings." in out["summary"]


def test_empty_review_needs_no_validator(tmp_path):
    run = write_run(tmp_path, [], {})
    out = merge.run(run)
    assert out["coverage"]["validator"] == "not needed"
    assert "ready: No findings to validate." in out["summary"]


def test_no_new_findings_still_requires_delta_recheck(tmp_path):
    run = write_run(tmp_path, [], {})
    write_previous(run, [prev_item("P1")])
    with pytest.raises(merge.MergeError, match="no verdicts"):
        merge.run(run)


def test_split_verdict_files_are_merged(tmp_path):
    run = write_run(
        tmp_path,
        [candidate(1, "medium"), candidate(2, "medium")],
        {1: agree("sonnet", "sol"), 2: agree("lead", "neon")},
    )
    (run / "verdicts.1.json").write_text(json.dumps([verdict(1)]))
    (run / "verdicts.2.json").write_text(json.dumps([verdict(2, "drop")]))
    out = merge.run(run)
    assert [r["id"] for r in rows(out)] == [1]


@pytest.mark.parametrize(
    "mutate",
    [
        lambda c, v: v.clear(),
        lambda c, v: c[0].__setitem__("severity", "critical"),
        lambda c, v: c[0].pop("fix"),
        lambda c, v: v[0].__setitem__("verdict", "maybe"),
        lambda c, v: v.append(dict(v[0])),
    ],
    ids=[
        "missing-verdict",
        "unknown-severity",
        "missing-candidate-key",
        "unknown-verdict",
        "duplicate-verdict-id",
    ],
)
def test_malformed_input_exits_nonzero(tmp_path, capsys, mutate):
    cands = [candidate(1, "medium")]
    verdicts = [verdict(1)]
    mutate(cands, verdicts)
    run = write_run(tmp_path, cands, {1: agree("sonnet", "sol")}, verdicts)
    assert merge.main([str(run)]) == 2
    assert "merge_error:" in capsys.readouterr().err
    assert not (run / "merged.json").exists()


def test_missing_agreement_entry_is_error(tmp_path):
    run = write_run(tmp_path, [candidate(1, "medium")], {}, [verdict(1)])
    with pytest.raises(merge.MergeError, match="no agreement entry"):
        merge.run(run)


def test_no_verdict_file_without_flag_is_error(tmp_path):
    run = write_run(tmp_path, [candidate(1)], {1: agree("sonnet", "sol")})
    assert merge.main([str(run)]) == 2


def test_duplicate_of_folds_reviewers_into_root(tmp_path):
    run = write_run(
        tmp_path,
        [candidate(1, "low"), candidate(2, "low"), candidate(3, "low")],
        {1: agree("lead"), 2: agree("sol"), 3: agree("sol")},
        [verdict(1), verdict(2, duplicate_of=1), verdict(3, duplicate_of=2)],
    )
    out = merge.run(run)
    assert [r["id"] for r in rows(out)] == [1]
    assert rows(out)[0]["agreed_by"] == ["lead", "sol"]
    assert out["result"]["coverage"]["duplicates"] == 2


@pytest.mark.parametrize(
    "dups", [{1: 2, 2: 1}, {1: 1}, {1: 9}], ids=["cycle", "self", "unknown"]
)
def test_bad_duplicate_of_is_error(tmp_path, dups):
    verdicts = [verdict(1, duplicate_of=dups.get(1)), verdict(2)]
    if 2 in dups:
        verdicts[1]["duplicate_of"] = dups[2]
    run = write_run(
        tmp_path,
        [candidate(1), candidate(2)],
        {1: agree("lead"), 2: agree("sol")},
        verdicts,
    )
    with pytest.raises(merge.MergeError, match="duplicate_of"):
        merge.run(run)


def write_previous(run, items, checks=None):
    (run / "previous.json").write_text(json.dumps(items))
    if checks is not None:
        (run / "previous_verdicts.json").write_text(json.dumps(checks))


def prev_item(label, *answers, severity="high"):
    return {
        "label": label,
        "severity": severity,
        "file": "src/auth.py",
        "lines": "10",
        "finding": f"Old {label}",
        "fix": f"Fix {label}",
        "reviewer_status": {
            seat: {"status": status, "evidence": f"{seat} saw {status}"}
            for seat, status in answers
        },
    }


def test_previous_status_validator_wins_else_reviewers(tmp_path):
    run = write_run(tmp_path, [], {}, [])
    write_previous(
        run,
        [
            prev_item("P1", ("lead", "fixed"), ("sol", "fixed")),
            prev_item("P2", ("lead", "fixed"), ("sol", "partial")),
            prev_item("P3", ("lead", "fixed")),
            prev_item("P4"),
            prev_item("P5", ("lead", "not_fixed"), ("sol", "not_fixed")),
        ],
        [{"label": "P3", "status": "partial", "evidence": "src/auth.py:12"}],
    )
    out = merge.run(run)
    statuses = {p["label"]: p["status"] for p in out["result"]["previous"]}
    assert statuses == {
        "P1": "fixed",
        "P2": "disputed",
        "P3": "partial",
        "P4": "unchecked",
        "P5": "not_fixed",
    }
    assert out["result"]["previous"][2]["evidence"] == "src/auth.py:12"
    assert out["result"]["verdict"]["sentence"] == (
        "No finding survived the panel and the validator. "
        "Previous items still open: P2, P3, P4, P5."
    )
    assert out["result"]["pick_list"] == (
        "Fix: P2, P3, P4 / Skip: P5 (left unfixed last round)"
    )
    summary = out["summary"]
    assert summary.index("### Previous findings") < summary.index(
        "### Findings"
    )
    assert "| P3 | high | `src/auth.py:10` | Old P3 | partial |" in summary


def test_previous_verdicts_ignored_without_validator(tmp_path):
    run = write_run(tmp_path, [], {})
    write_previous(
        run,
        [prev_item("P1", ("lead", "fixed"), ("sol", "fixed"))],
        [{"label": "P1", "status": "not_fixed", "evidence": ""}],
    )
    out = merge.run(run, no_validator=True)
    assert out["result"]["previous"][0]["status"] == "fixed"
    assert out["result"]["pick_list"] == "Nothing to fix."


@pytest.mark.parametrize(
    "check",
    [{"label": "P9", "status": "fixed"}, {"label": "P1", "status": "maybe"}],
    ids=["unknown-label", "unknown-status"],
)
def test_bad_previous_verdict_is_error(tmp_path, check):
    run = write_run(tmp_path, [], {}, [])
    write_previous(run, [prev_item("P1")], [check])
    with pytest.raises(merge.MergeError, match="previous_verdicts"):
        merge.run(run)


def test_pick_list_splits_by_severity_and_is_written(tmp_path, capsys):
    run = write_run(
        tmp_path,
        [candidate(1, "high"), candidate(2, "low"), candidate(3, "medium")],
        {
            1: agree("sonnet", "sol", severity="high"),
            2: agree("sonnet", "sol", severity="low"),
            3: agree("lead"),
        },
        [verdict(1), verdict(2), verdict(3)],
    )
    assert merge.main([str(run)]) == 0
    line = "Fix: 1, 2 / Skip: 3 (low, deferrable)"
    assert (run / "pick_list.md").read_text() == line + "\n"
    assert capsys.readouterr().out.endswith(f"\nPick list: {line}\n")
    assert "### Previous findings" not in (run / "summary.md").read_text()


def test_issue_log_keeps_dropped_issues_and_their_reviewers(tmp_path):
    run = write_run(
        tmp_path,
        [candidate(1, "high"), candidate(2), candidate(3), candidate(4, "low")],
        {
            1: agree("lead"),
            2: agree("sol"),
            3: agree("neon"),
            4: agree("sol", severity="low"),
        },
        [
            verdict(1),
            verdict(2, duplicate_of=1),
            verdict(3, "drop"),
            verdict(4, severity="low"),
        ],
    )
    merge.run(run)
    log = json.loads((run / "issues.json").read_text())
    assert [(i["id"], i["reviewers"], i["outcome"]) for i in log] == [
        (1, ["lead", "sol"], "kept"),
        (3, ["neon"], "validator_dropped"),
        (4, ["sol"], "single_low"),
    ]
    assert "issues" not in json.loads((run / "merged.json").read_text())


URL = "https://github.com/o/r/pull/1#discussion_r1"


def write_comments(run):
    (run / "pr_comments.json").write_text(json.dumps([{"url": URL}]))


def test_finding_already_on_pr_is_counted_not_listed(tmp_path):
    run = write_run(
        tmp_path,
        [candidate(1, "high"), candidate(2, "medium")],
        {1: agree("sol", severity="high"), 2: agree("lead")},
        [verdict(1, on_pr=URL), verdict(2)],
    )
    write_comments(run)
    out = merge.run(run)
    assert [r["id"] for r in rows(out)] == [2]
    assert out["result"]["pick_list"] == "Fix: 1 / Skip: none"
    assert out["result"]["verdict"]["status"] == "not ready"
    assert (
        "Already flagged on the PR: 1 duplicate finding(s), left out "
        f"([high]({URL}))."
    ) in out["summary"]
    assert "Issue 1" not in out["summary"]


def test_only_on_pr_findings_leaves_an_empty_table(tmp_path):
    run = write_run(
        tmp_path,
        [candidate(1), candidate(2)],
        {1: agree("lead"), 2: agree("sol")},
        [verdict(1), verdict(2, duplicate_of=1, on_pr=URL)],
    )
    write_comments(run)
    out = merge.run(run)
    assert rows(out) == []
    assert out["result"]["pick_list"] == "Nothing to fix."
    assert out["result"]["verdict"]["status"] == "ready with fixes"
    assert "No new findings." in out["summary"]


def test_on_pr_url_must_come_from_the_fetched_comments(tmp_path):
    run = write_run(
        tmp_path, [candidate(1)], {1: agree("lead")}, [verdict(1, on_pr=URL)]
    )
    with pytest.raises(merge.MergeError, match="not in pr_comments.json"):
        merge.run(run)


def test_previous_item_keeps_its_pr_comment(tmp_path):
    run = write_run(tmp_path, [], {}, [])
    write_previous(
        run,
        [prev_item("P1")],
        [{"label": "P1", "status": "partial", "on_pr": URL}],
    )
    write_comments(run)
    assert merge.run(run)["result"]["previous"][0]["on_pr"] == URL
