import argparse
import io
import json
import sqlite3
import subprocess
import sys
from datetime import date

import memos
import pytest


@pytest.fixture
def db():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("CREATE TABLE projects(alias TEXT PRIMARY KEY)")
    db.execute("INSERT INTO projects VALUES ('demo')")
    memos.init_db(db)
    assert db.in_transaction
    db.commit()
    yield db
    db.close()


@pytest.fixture
def cli(db, monkeypatch, capsys):
    parser = argparse.ArgumentParser()
    memos.add_commands(parser.add_subparsers(required=True))

    def no_gui(*args, **kwargs):
        pytest.fail("Unexpected picker")

    monkeypatch.setattr(subprocess, "run", no_gui)

    def run(*argv, text=""):
        monkeypatch.setattr(sys, "stdin", io.StringIO(text))
        args = parser.parse_args(argv)
        assert args.handler(db, args) in (None, 0)
        output = capsys.readouterr()
        assert not output.err
        return output.out

    return run


def test_selection_and_scope(db, cli, monkeypatch, tmp_path):
    scripts = tmp_path / "Application Support" / "scripts"
    monkeypatch.setattr(memos, "__file__", str(scripts / "memos.py"))
    selection = "  private '$(command)' 📝\n    second line"

    def picker(argv, **options):
        assert argv == [
            "/usr/bin/osascript",
            "-l",
            "JavaScript",
            str(scripts / "picker.js"),
        ]
        assert options["stdin"] == options["stderr"] == subprocess.DEVNULL
        assert selection not in repr(options)
        assert not db.in_transaction
        return subprocess.CompletedProcess(argv, 0, "2028-02-29\n")

    monkeypatch.setattr(subprocess, "run", picker)
    saved = cli("memo", "--project", "demo", text=selection)
    assert "2028-02-29" in saved and "private" not in saved
    row = db.execute("SELECT * FROM memos").fetchone()
    assert (row["project"], row["text"], row["due"]) == (
        "demo",
        selection,
        "2028-02-29",
    )
    cli("pin", text="global")
    db.execute("DELETE FROM projects WHERE alias='demo'")
    assert [r[0] for r in db.execute("SELECT text FROM memos")] == ["global"]


@pytest.mark.parametrize(
    "result, message",
    [
        (subprocess.CompletedProcess([], 0, "CANCELLED\n"), None),
        (subprocess.CompletedProcess([], 0, "HEADLESS"), "display.*--date"),
        (subprocess.CompletedProcess([], 1, "", "private"), "denied.*--date"),
        (PermissionError("private"), "denied.*--date"),
        (FileNotFoundError("private"), "unavailable.*--date"),
        (subprocess.TimeoutExpired("private", 300), "timed out.*--date"),
        (subprocess.CompletedProcess([], 0, "private"), "valid local date"),
    ],
)
def test_picker_writes_nothing(db, cli, monkeypatch, result, message):
    def picker(*args, **kwargs):
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(subprocess, "run", picker)
    before = db.total_changes
    if message is None:
        assert "Cancelled" in cli("memo", text="private")
    else:
        with pytest.raises((RuntimeError, ValueError), match=message) as exc:
            cli("memo", text="private")
        assert "private" not in str(exc.value)
    assert db.total_changes == before


def test_project_removed_while_picker_open(db, cli, monkeypatch):
    def picker():
        with db:
            db.execute("DELETE FROM projects WHERE alias='demo'")
        return "2026-12-31"

    monkeypatch.setattr(memos, "_pick_date", picker)
    with pytest.raises(ValueError, match="no longer registered"):
        cli("memo", "--project", "demo", text="private")
    assert not db.execute("SELECT * FROM memos").fetchall()


@pytest.mark.parametrize("value", ["2027-02-29", "20261231", "2026-W01-1", ""])
def test_invalid_explicit_dates(db, cli, value):
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        cli("memo", "--date", value, text="note")
    assert not db.in_transaction


def test_require_text_and_exact_project_before_picker(cli):
    for text in ("", "  \n", "x\0y", "x" * 4097):
        with pytest.raises(ValueError, match="stdin"):
            cli("memo", text=text)
    with pytest.raises(ValueError, match="Unknown project"):
        cli("memo", "--project", "Demo", text="note")


def test_local_midnight_due_and_completion(db, cli, monkeypatch):
    class LocalDate(date):
        @classmethod
        def today(cls):
            return local_day

    monkeypatch.setattr(memos, "date", LocalDate)
    local_day = date(2026, 12, 31)
    cli("memo", "--date", "2027-01-01", text="tomorrow")
    cli("memo", "--date", "2026-12-31", "--project", "demo", text="today")
    cli("memo", "--date", "2026-12-30", text="overdue")
    cli("pin", text="undated")

    def due(*args):
        return [row["text"] for row in json.loads(cli("due", *args))]

    assert due() == ["overdue", "today"]
    assert due("--project", "demo") == ["today"]
    local_day = date(2027, 1, 1)
    assert due() == ["overdue", "today", "tomorrow"]
    cli("complete", "2")
    assert due() == ["overdue", "tomorrow"]
    assert db.execute("SELECT completed FROM memos WHERE id=2").fetchone()[0]


def test_pin_lifecycle_and_forget_only_selected_record(db, cli):
    cli("pin", "--project", "demo", text="one")
    cli("pin", text="two")
    cli("memo", "--date", "2000-01-01", text="dated")
    assert [r["text"] for r in json.loads(cli("pins"))] == ["one", "two"]
    assert len(json.loads(cli("pins", "--project", "demo"))) == 1
    cli("unpin", "1")
    cli("complete", "2")
    assert json.loads(cli("pins")) == []
    assert db.execute("SELECT count(*) FROM memos").fetchone()[0] == 3
    with pytest.raises(ValueError, match="No matching"):
        cli("unpin", "3")
    cli("forget-memo", "3")
    cli("pin", text="new")
    assert json.loads(cli("pins"))[0]["id"] == 4
    with pytest.raises(ValueError, match="No matching"):
        cli("forget-memo", "3")
    assert [r[0] for r in db.execute("SELECT id FROM memos ORDER BY id")] == [
        1,
        2,
        4,
    ]
