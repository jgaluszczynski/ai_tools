"""Tests for backlog_link against a fake backlog and a fake target repo."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import backlog_link as bl  # noqa: E402


def write(path: Path, text: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.fixture
def backlog(tmp_path):
    root = tmp_path / "backlog"
    write(
        root / "plans/json-reports/__tldr.md",
        "# JSON reports: TL;DR\n\n**Goal:** versioned JSON reports.\n",
    )
    write(root / "plans/json-reports/p7.plan.md")
    write(root / "plans/aggregator/__tldr.md", "# Aggregator\n")
    write(root / "plans/aggregator/withdrawn/old.plan.md")
    write(root / "plans/v-done/auth/_exec_summary.md")
    write(root / "plans/v-done/json-reports/old.md")
    write(root / "issues/flaky.md")
    (root / "ideas").mkdir()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root.resolve()


@pytest.fixture
def repo(tmp_path, monkeypatch, backlog):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    monkeypatch.chdir(root / "src")
    assert bl.main(["init", str(backlog), "--name", "ps"]) == 0
    return root.resolve()


def exclude(repo: Path) -> str:
    return (repo / ".git/info/exclude").read_text()


def test_init_stores_source_and_keeps_first_default(repo, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    bl.main(["init", str(other)])
    config = bl.load_config()
    assert config["default"] == "ps"
    assert config["sources"]["other"] == str(other.resolve())
    bl.main(["init", str(other), "--default"])
    assert bl.load_config()["default"] == "other"


def test_list_hides_archived_and_reads_tldr(repo, capsys):
    bl.main(["list", "--json"])
    items = {i["id"]: i for i in json.loads(capsys.readouterr().out)}
    assert set(items) == {
        "plans/aggregator",
        "plans/json-reports",
        "issues",
        "ideas",
    }
    assert items["plans/json-reports"]["summary"] == "versioned JSON reports."
    assert items["plans/aggregator"]["summary"] == "Aggregator"
    assert items["plans/aggregator"]["files"] == 2

    write(
        bl.resolve_source(None) / "plans/aggregator/__tldr.md",
        "**Goal:** " + "x" * 200,
    )
    assert (
        len(bl.summarize(bl.resolve_source(None) / "plans/aggregator")) == 100
    )

    bl.main(["list", "--all", "--json"])
    ids = {i["id"] for i in json.loads(capsys.readouterr().out)}
    assert {"plans/v-done/auth", "plans/v-done/json-reports"} <= ids


def test_link_creates_symlink_rule_and_exclude(repo, backlog, capsys):
    assert bl.main(["link", "json-reports", "issues"]) == 0
    link = repo / ".cursor/plans/json-reports"
    assert link.is_symlink()
    assert Path(os.readlink(link)) == backlog / "plans/json-reports"
    assert (repo / ".cursor/plans/issues").resolve() == backlog / "issues"

    rule = (repo / bl.RULE_PATH).read_text()
    assert "alwaysApply: true" in rule
    assert str(backlog / "plans/json-reports") in rule
    assert "/.cursor/plans/json-reports" in exclude(repo)
    assert f"/{bl.RULE_PATH.as_posix()}" in exclude(repo)
    status = subprocess.run(
        ["git", "status", "--short", "--untracked-files=all"],
        cwd=repo,
        capture_output=True,
        text=True,
    ).stdout
    assert status == ""

    capsys.readouterr()
    bl.main(["list", "--json"])
    items = {i["id"]: i for i in json.loads(capsys.readouterr().out)}
    assert items["plans/json-reports"]["linked"] is True
    assert items["plans/aggregator"]["linked"] is False


def test_link_is_idempotent_and_exclude_block_not_duplicated(repo, capsys):
    bl.main(["link", "json-reports"])
    assert bl.main(["link", "json-reports"]) == 0
    assert "already linked" in capsys.readouterr().out
    assert exclude(repo).count(bl.EXCLUDE_BEGIN) == 1


def test_link_refuses_existing_entry(repo, capsys):
    write(repo / ".cursor/plans/json-reports/mine.md")
    assert bl.main(["link", "json-reports"]) == 2
    assert "already exists" in capsys.readouterr().err
    assert not (repo / ".cursor/plans/json-reports").is_symlink()


def test_link_name_prefers_active_item_over_archived(repo, backlog):
    bl.main(["link", "json-reports"])
    target = os.readlink(repo / ".cursor/plans/json-reports")
    assert Path(target) == backlog / "plans/json-reports"


def test_link_unknown_name_fails(repo, capsys):
    assert bl.main(["link", "nope"]) == 2
    assert "matches none" in capsys.readouterr().err


def test_link_archived_by_full_id(repo, backlog):
    assert bl.main(["link", "plans/v-done/auth"]) == 0
    assert (repo / ".cursor/plans/auth").resolve() == (
        backlog / "plans/v-done/auth"
    )


def test_link_without_names_needs_terminal(repo, capsys, monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert bl.main(["link"]) == 2
    assert "run in a terminal" in capsys.readouterr().err


def test_source_override_by_path(repo, tmp_path):
    other = tmp_path / "other"
    write(other / "plans/feature-x/__tldr.md", "**Goal:** x\n")
    assert bl.main(["link", "feature-x", "--source", str(other)]) == 0
    assert (repo / ".cursor/plans/feature-x").resolve() == (
        other / "plans/feature-x"
    ).resolve()


def test_unlink_removes_link_rule_and_exclude_block(repo, backlog):
    bl.main(["link", "json-reports"])
    assert bl.main(["unlink", "json-reports"]) == 0
    assert not (repo / ".cursor/plans/json-reports").exists()
    assert not (repo / bl.RULE_PATH).exists()
    assert bl.EXCLUDE_BEGIN not in exclude(repo)
    assert (backlog / "plans/json-reports/p7.plan.md").exists()


def test_unlink_refuses_regular_folder(repo, capsys):
    write(repo / ".cursor/plans/mine/a.md")
    assert bl.main(["unlink", "mine"]) == 2
    assert (repo / ".cursor/plans/mine/a.md").exists()


def test_broken_links_reported_and_pruned(repo, backlog, capsys):
    bl.main(["link", "aggregator", "json-reports"])
    (backlog / "plans/aggregator").rename(backlog / "plans/v-done/aggregator")
    capsys.readouterr()
    bl.main(["status"])
    assert "BROKEN .cursor/plans/aggregator" in capsys.readouterr().out
    assert "(missing)" in (repo / bl.RULE_PATH).read_text()

    assert bl.main(["unlink", "--broken"]) == 0
    assert not (repo / ".cursor/plans/aggregator").is_symlink()
    assert (repo / ".cursor/plans/json-reports").is_symlink()
    assert "aggregator" not in exclude(repo)


def test_status_shows_backlog_changes(repo, capsys):
    bl.main(["link", "json-reports"])
    write(repo / ".cursor/plans/json-reports/p7.plan.md", "edited\n")
    capsys.readouterr()
    bl.main(["status"])
    out = capsys.readouterr().out
    assert "p7.plan.md" in out


def test_adopt_moves_file_and_links_feature(repo, backlog, tmp_path):
    plan = write(tmp_path / "home-plans/new.plan.md", "plan\n")
    assert bl.main(["adopt", str(plan), "--into", "plans/new-feature"]) == 0
    assert not plan.exists()
    assert (backlog / "plans/new-feature/new.plan.md").read_text() == "plan\n"
    linked = repo / ".cursor/plans/new-feature/new.plan.md"
    assert linked.read_text() == "plan\n"


def test_adopt_refuses_bad_destination_and_overwrite(repo, tmp_path, capsys):
    plan = write(tmp_path / "p7.plan.md")
    assert bl.main(["adopt", str(plan), "--into", "plans/v-done"]) == 2
    assert bl.main(["adopt", str(plan), "--into", "elsewhere"]) == 2
    assert bl.main(["adopt", str(plan), "--into", "plans/json-reports"]) == 2
    assert "already exists" in capsys.readouterr().err
    assert plan.exists()


def test_missing_source_is_a_usage_error(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "empty"))
    monkeypatch.chdir(tmp_path)
    assert bl.main(["list"]) == 2
    assert "run `init <path>`" in capsys.readouterr().err
