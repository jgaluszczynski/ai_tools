"""Pull-only local memos and undated highlights."""

import json
import sqlite3
import subprocess
import sys
from datetime import date
from pathlib import Path


def init_db(db):
    db.execute(
        """CREATE TABLE IF NOT EXISTS memos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project TEXT REFERENCES projects(alias) ON DELETE CASCADE,
            text TEXT NOT NULL,
            due TEXT,
            pinned INTEGER NOT NULL,
            completed INTEGER NOT NULL DEFAULT 0
        )"""
    )


def _date(value):
    try:
        if date.fromisoformat(value).isoformat() == value:
            return value
    except ValueError:
        pass
    raise ValueError("Expected a valid local date (YYYY-MM-DD)")


def _pick_date():
    picker = Path(__file__).resolve().with_name("picker.js")
    try:
        result = subprocess.run(
            ["/usr/bin/osascript", "-l", "JavaScript", str(picker)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=300,
        )
    except PermissionError:
        raise RuntimeError(
            "Access to osascript denied; use --date YYYY-MM-DD"
        ) from None
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeError(
            "Date picker unavailable or timed out; use --date YYYY-MM-DD"
        ) from None
    if result.returncode:
        raise RuntimeError(
            "Date picker failed or GUI access was denied; check access "
            "in a logged-in Mac session or use --date YYYY-MM-DD"
        )
    value = result.stdout.strip()
    if value == "HEADLESS":
        raise RuntimeError("No Mac display; use --date YYYY-MM-DD")
    if value == "CANCELLED":
        return None
    return _date(value)


def _check_project(db, project):
    if (
        project is not None
        and not db.execute(
            "SELECT 1 FROM projects WHERE alias = ?", (project,)
        ).fetchone()
    ):
        raise ValueError("Unknown project; use an exact registered alias")


def _add(db, args):
    _check_project(db, args.project)
    text = sys.stdin.read(4097)
    if not text.strip() or "\0" in text or len(text) > 4096:
        raise ValueError("Supply 1–4096 nonblank text characters via stdin")

    due = None
    if not args.pin:
        due = _pick_date() if args.date is None else _date(args.date)
        if due is None:
            print("Cancelled; nothing saved.")
            return

    try:
        with db:
            row = db.execute(
                "INSERT INTO memos(project, text, due, pinned) "
                "VALUES (?, ?, ?, ?)",
                (args.project, text, due, args.pin),
            )
    except sqlite3.IntegrityError:
        raise ValueError(
            "Project no longer registered; nothing saved"
        ) from None
    print(f"Saved memo {row.lastrowid}: {due or 'pinned'}")


def _list(db, args):
    _check_project(db, args.project)
    query = "SELECT id, project, due, text FROM memos WHERE completed = 0"
    params = []
    if args.pins:
        query += " AND pinned = 1 AND due IS NULL"
    else:
        query += " AND due <= ?"
        params.append(date.today().isoformat())
    if args.project is not None:
        query += " AND project = ?"
        params.append(args.project)
    rows = db.execute(query + " ORDER BY due, id", params)
    print(json.dumps([dict(row) for row in rows], ensure_ascii=False))


_CHANGES = {
    "unpin": ("Unpinned", "UPDATE memos SET pinned=0 WHERE id=? AND pinned=1"),
    "complete": (
        "Completed",
        "UPDATE memos SET completed=1 WHERE id=? AND completed=0",
    ),
    "forget-memo": ("Forgot", "DELETE FROM memos WHERE id=?"),
}


def _change(db, args):
    if not 0 < args.id < 2**63:
        raise ValueError("Expected a positive memo ID in range")
    action, statement = _CHANGES[args.memo_action]
    with db:
        result = db.execute(statement, (args.id,))
        if not result.rowcount:
            raise ValueError("No matching memo in the requested state")
    print(f"{action} memo {args.id}")


def add_commands(subparsers):
    for name, help_text in (
        ("memo", "Save stdin with a local date (Mac picker by default)"),
        ("pin", "Pin undated text from stdin"),
        ("due", "Show incomplete memos due today or overdue"),
        ("pins", "Show incomplete undated pins"),
    ):
        command = subparsers.add_parser(name, help=help_text)
        command.add_argument("--project", metavar="ALIAS")
        if name == "memo":
            command.add_argument("--date", metavar="YYYY-MM-DD")
        if name in ("memo", "pin"):
            command.set_defaults(handler=_add, pin=name == "pin")
        else:
            command.set_defaults(handler=_list, pins=name == "pins")

    for name in _CHANGES:
        command = subparsers.add_parser(name, help=f"{name} by memo ID")
        command.add_argument("id", type=int)
        command.set_defaults(handler=_change, memo_action=name)
