"""Tests for the review-ensemble run records."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import record  # noqa: E402

URL = "https://github.com/o/r/pull/7"


def make_run(tmp_path, intent="feature-branch", link=""):
    run = tmp_path / "proj/.git/review-ensemble/feat/20261229-120000"
    run.mkdir(parents=True)
    files = {
        "coverage.json": json.dumps(
            {"reviewers": ["lead", "bugbot", "tools"], "validator": "ran"}
        ),
        "issues.json": json.dumps(
            [
                {
                    "id": 1,
                    "reviewers": ["lead", "bugbot"],
                    "severity": "high",
                    "category": "security",
                    "outcome": "kept",
                }
            ]
        ),
        "seats": "lead=claude-opus-5-6-high\n",
        "intent.md": intent,
        "pr_link": link,
        "mode": "full\n",
        "head_sha": "abc\n",
    }
    for name, text in files.items():
        (run / name).write_text(text)
    return run


def fake_output(author):
    def output(*command):
        if command[:3] == ("gh", "pr", "view"):
            return author
        if command[:2] == ("gh", "api"):
            return "me"
        return "git@github.com:o/r.git"

    return output


def test_record_names_models_and_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setattr(record, "output", fake_output("me"))
    run = make_run(tmp_path)

    record.record(run)
    path = record.record(run)

    assert list(record.records_dir().iterdir()) == [path]
    data = json.loads(path.read_text())
    assert data["repo"] == "o/r"
    assert data["group"] == "local"
    assert data["models"] == ["claude-opus-5-6-high", "bugbot"]
    assert data["issues"][0]["models"] == ["claude-opus-5-6-high", "bugbot"]


@pytest.mark.parametrize(
    ("author", "link", "group"),
    [
        ("other", "7", "pr"),
        ("other", "", "pr"),
        ("me", "7", "own_pr"),
        ("me", "", "local"),
    ],
)
def test_group_by_author_and_link(tmp_path, monkeypatch, author, link, group):
    monkeypatch.setattr(record, "output", fake_output(author))
    run = make_run(tmp_path, f"# Title\n\n{URL}\n\nbody", link)
    assert record.build_record(run)["group"] == group


def test_group_is_unknown_without_github(tmp_path, monkeypatch):
    def output(*command):
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(record, "output", output)
    run = make_run(tmp_path, f"# Title\n\n{URL}\n")
    data = record.build_record(run)
    assert data["group"] == "unknown"
    assert data["repo"] == "proj"


def test_missing_run_files_exit_2(tmp_path, capsys):
    assert record.main([str(tmp_path / "a/b/c/d")]) == 2
    assert "record_error" in capsys.readouterr().err
