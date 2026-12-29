"""Tests for the review-ensemble collection steps."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import collect  # noqa: E402


def finding(**overrides):
    base = {
        "severity": "medium",
        "confidence": 80,
        "category": "correctness",
        "file": "src/app.py",
        "lines": "10-12",
        "issue": "Breaks when x is None.",
        "evidence": "line 10",
        "fix": "Guard x.",
    }
    base.update(overrides)
    return base


def write_findings(run, seat, findings, **extra):
    data = {"findings": findings, "checked": "read src/app.py", "declined": []}
    data.update(extra)
    (run / f"findings.{seat}.json").write_text(json.dumps(data))


def test_frontmatter_folded_description():
    text = (
        "---\nname: demo\ndescription: >-\n  First line\n  second line\n"
        "disable-model-invocation: true\n---\n# Body\n"
    )
    assert collect.frontmatter_field(text, "name") == "demo"
    assert collect.frontmatter_field(text, "description") == (
        "First line second line"
    )


def test_frontmatter_missing():
    assert collect.frontmatter_field("# No frontmatter\n", "name") == ""


def test_context_writes_rules_skills_and_ignore(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / ".cursor/rules").mkdir(parents=True)
    (repo / ".cursor/rules/style.mdc").write_text("Use poetry.\n")
    (repo / "AGENTS.md").write_text("Run make test.\n")
    (repo / "tools/skills/demo").mkdir(parents=True)
    (repo / "tools/skills/demo/SKILL.md").write_text(
        "---\nname: demo\ndescription: How to write demo tests.\n---\n"
    )
    (repo / ".cursor/review-ignore.md").write_text("- tc_id is out of scope\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    monkeypatch.setattr(
        collect, "IGNORE_PATHS", (Path(".cursor/review-ignore.md"),)
    )
    run = tmp_path / "run"
    run.mkdir()

    reply = collect.cmd_context(run, repo)

    instructions = (run / "instructions.md").read_text()
    assert "## AGENTS.md\n\nRun make test." in instructions
    assert "## .cursor/rules/style.mdc\n\nUse poetry." in instructions
    assert (
        "- `tools/skills/demo/SKILL.md` (demo): How to write demo tests."
        in instructions
    )
    assert "tc_id is out of scope" in (run / "ignore.md").read_text()
    assert reply == "context: 2 rule files, 1 skills, exclusions loaded"


def test_gitignored_project_skills_are_listed_once(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for name in ("ignored", "tracked"):
        (tmp_path / ".cursor/skills" / name).mkdir(parents=True)
        (tmp_path / ".cursor/skills" / name / "SKILL.md").write_text("# S\n")
    (tmp_path / ".gitignore").write_text(".cursor/skills/ignored/\n")
    assert collect.skill_files(tmp_path) == [
        ".cursor/skills/ignored/SKILL.md",
        ".cursor/skills/tracked/SKILL.md",
    ]


def test_ignore_absent(tmp_path):
    assert collect.build_ignore(tmp_path, (Path("missing.md"),)) == (
        "No standing exclusions.\n"
    )


def test_previous_carries_rows_and_open_items(tmp_path):
    prev = tmp_path / "prev"
    prev.mkdir()
    row = {
        "n": 1,
        "severity": "high",
        "file": "src/app.py",
        "lines": "10",
        "finding": "A",
        "fix": "Fix A",
    }
    item = dict(row, label="P1", status="partial")
    item.pop("n")
    fixed = dict(item, label="P2", status="fixed", finding="B")
    (prev / "merged.json").write_text(
        json.dumps({"rows": [row], "previous": [item, fixed]})
    )
    run = tmp_path / "run"
    run.mkdir()

    collect.cmd_previous(run, prev)

    items = json.loads((run / "previous.json").read_text())
    assert [i["label"] for i in items] == ["P1", "P2"]
    assert [i["finding"] for i in items] == ["A", "A"]
    assert items[0]["origin"] == "row 1"
    assert items[1]["origin"] == "P1, still partial"
    assert items[0]["reviewer_status"] == {}


def test_findings_numbers_candidates_and_records_previous(tmp_path):
    (tmp_path / "previous.json").write_text(
        json.dumps([{"label": "P1", "reviewer_status": {}}])
    )
    (tmp_path / "tools.txt").write_text("command: make test\nok\n")
    write_findings(
        tmp_path,
        "lead",
        [finding(), finding(severity="high")],
        previous=[{"label": "P1", "status": "fixed", "evidence": "line 3"}],
        declined=["style nit"],
    )
    write_findings(
        tmp_path,
        "sol",
        [finding(file="src/other.py")],
        checked="read it, budget reached",
        previous=[{"label": "P9", "status": "fixed"}],
    )

    reply = collect.cmd_findings(tmp_path)

    normalized = json.loads((tmp_path / "normalized.json").read_text())
    assert normalized["reviewers"] == ["lead", "sol"]
    assert [c["id"] for c in normalized["candidates"]] == [1, 2, 3]
    assert normalized["agreement"]["3"] == [
        {"reviewer": "sol", "severity": "medium"}
    ]
    assert normalized["budget_reached"] == ["sol"]
    assert normalized["tools"] == "command: make test"
    assert normalized["declined_shared"] == ["lead: style nit"]
    candidates = json.loads((tmp_path / "candidates.json").read_text())
    assert not {"lead", "sol"} & set(json.dumps(candidates).split('"'))
    previous = json.loads((tmp_path / "previous.json").read_text())
    assert previous[0]["reviewer_status"] == {
        "lead": {"status": "fixed", "evidence": "line 3"}
    }
    assert reply == "collected: 3 candidates from lead, sol, 1 previous items"


def test_findings_carry_the_stated_assumption(tmp_path):
    write_findings(
        tmp_path, "lead", [finding(assumption="Ids are unique."), finding()]
    )
    collect.cmd_findings(tmp_path)
    candidates = json.loads((tmp_path / "candidates.json").read_text())
    assert [c["assumption"] for c in candidates] == ["Ids are unique.", None]


def test_findings_discovers_seats_in_stable_order(tmp_path):
    (tmp_path / "previous.json").write_text(
        json.dumps([{"label": "P1", "reviewer_status": {}}])
    )
    write_findings(tmp_path, "new-seat_2", [finding()])
    write_findings(
        tmp_path,
        "astra",
        [finding()],
        previous=[{"label": "P1", "status": "partial", "evidence": "line 8"}],
    )
    ignored = ("findings.bugbot.md", "findings..json", "findings.x.old.json")
    for name in ignored:
        (tmp_path / name).write_text("not a model response")
    (tmp_path / "findings.dir.json").mkdir()

    collect.cmd_findings(tmp_path)

    normalized = json.loads((tmp_path / "normalized.json").read_text())
    assert normalized["reviewers"] == ["astra", "new-seat_2"]
    assert normalized["agreement"]["1"][0]["reviewer"] == "astra"
    assert normalized["agreement"]["2"][0]["reviewer"] == "new-seat_2"
    previous = json.loads((tmp_path / "previous.json").read_text())
    assert previous[0]["reviewer_status"]["astra"]["status"] == "partial"
    candidates = json.loads((tmp_path / "candidates.json").read_text())
    assert all("reviewer" not in c for c in candidates)
    assert "new-seat_2" not in json.dumps(candidates)


def test_invalid_new_seat_is_not_silently_dropped(tmp_path):
    write_findings(tmp_path, "lead", [])
    write_findings(tmp_path, "custom", "invalid")
    with pytest.raises(collect.CollectError, match="findings.custom.json"):
        collect.cmd_findings(tmp_path)
    assert not (tmp_path / "normalized.json").exists()


@pytest.mark.parametrize(
    "bad",
    [
        {"findings": [finding(severity="critical")]},
        {"findings": [{"severity": "low"}]},
        {"findings": "none"},
        {
            "findings": [],
            "previous": [{"label": "P1", "status": "maybe"}],
        },
    ],
    ids=["severity", "missing-key", "not-array", "bad-status"],
)
def test_findings_malformed_is_error(tmp_path, capsys, bad):
    (tmp_path / "previous.json").write_text(
        json.dumps([{"label": "P1", "reviewer_status": {}}])
    )
    (tmp_path / "findings.lead.json").write_text(json.dumps(bad))
    assert collect.main(["findings", str(tmp_path)]) == 2
    assert "collect_error:" in capsys.readouterr().err
    assert not (tmp_path / "normalized.json").exists()


def test_findings_without_reviewers_is_error(tmp_path):
    with pytest.raises(collect.CollectError, match="no findings"):
        collect.cmd_findings(tmp_path)


def test_comments_keeps_posted_bodies_only(tmp_path, monkeypatch):
    def item(n, body, **extra):
        return {"html_url": f"u{n}", "user": {"login": "a"}, "body": body} | (
            extra
        )

    replies = {
        "repos/o/r/pulls/7/comments": [
            [item(1, "bug", path="a.py", line=None, original_line=4)]
        ],
        "repos/o/r/pulls/7/reviews": [
            [item(2, ""), item(3, "draft", state="PENDING")]
        ],
        "repos/o/r/issues/7/comments": [[item(4, "note")], [item(5, "more")]],
    }

    def fake_gh(*args):
        if args[0] == "pr":
            return {"url": "https://github.com/o/r/pull/7"}
        return replies[args[-1]]

    monkeypatch.setattr(collect, "gh_json", fake_gh)

    reply = collect.cmd_comments(tmp_path, "7")

    saved = json.loads((tmp_path / "pr_comments.json").read_text())
    assert [c["url"] for c in saved] == ["u1", "u4", "u5"]
    assert saved[0]["line"] == 4
    assert reply.startswith("comments: 3 on ")
