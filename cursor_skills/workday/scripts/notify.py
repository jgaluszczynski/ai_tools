"""Poll without accessing checkouts. Only an interactive bind opts in."""

import fcntl
import http.client
import os
import secrets
import ssl
import sys
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

import github

SCHEMA = """
CREATE TABLE IF NOT EXISTS github_viewer(
    id INTEGER PRIMARY KEY CHECK(id=1), viewer INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS alerts(
    singleton INTEGER PRIMARY KEY CHECK(singleton=1), topic TEXT,
    scanned TEXT, scan_error TEXT, sent TEXT, send_error TEXT,
    failures INTEGER DEFAULT 0, retry_at INTEGER DEFAULT 0
);
INSERT OR IGNORE INTO alerts(singleton) VALUES (1);
CREATE TABLE IF NOT EXISTS pr_tracking(
    slice_id TEXT PRIMARY KEY REFERENCES slices(id) ON DELETE CASCADE,
    mode TEXT NOT NULL, observed TEXT, head_sha TEXT
);
CREATE TABLE IF NOT EXISTS pr_candidates(
    slice_id TEXT REFERENCES slices(id) ON DELETE CASCADE,
    number INTEGER, head_sha TEXT, state TEXT, PRIMARY KEY(slice_id,number)
);
CREATE TABLE IF NOT EXISTS feedback(
    slice_id TEXT REFERENCES slices(id) ON DELETE CASCADE,
    kind TEXT, event_id INTEGER, pending INTEGER NOT NULL,
    PRIMARY KEY(slice_id,kind,event_id)
)
"""


def init_db(db):
    # executescript would commit the caller's schema transaction.
    for statement in SCHEMA.split(";"):
        db.execute(statement)


def track(db, slice_id):
    """Join the bind transaction; never undo retirement or opt-out."""
    db.execute("DELETE FROM pr_candidates WHERE slice_id=?", (slice_id,))
    db.execute(
        """INSERT OR IGNORE INTO pr_tracking(slice_id,mode)
           SELECT id,'active' FROM slices
           WHERE id=? AND pr_number IS NOT NULL""",
        (slice_id,),
    )


@contextmanager
def _lock(db):
    path = Path(db.execute("PRAGMA database_list").fetchone()[2])
    if not path.is_absolute():
        raise ValueError("Polling requires a local Workday profile")
    fd = os.open(
        path.with_name(path.name + ".poll.lock"),
        os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
        0o600,
    )
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Workday poll already running") from None
        yield
    finally:
        os.close(fd)


def _targets(db):
    return {
        row["id"]: row
        for row in db.execute(
            """SELECT id,repo,branch,started_at,slices.head_sha,
                      pr_number,observed
               FROM slices LEFT JOIN pr_tracking ON slice_id=id
               WHERE (pr_number IS NOT NULL AND mode='active')
                  OR (pr_number IS NULL AND mode IS NULL
                      AND phase IN ('local_done','in_progress')
                      AND started_at IS NOT NULL)"""
        )
    }


def _read(row, viewer):
    repo, number = row["repo"], row["pr_number"]
    args = repo, row["branch"], viewer, row["started_at"]
    if number is None:
        return github.candidates(*args), []
    pr = github.pull(repo, number)
    github.verify_pr(pr, *args)
    return [pr], github.feedback(repo, number, viewer, include_empty=True)


def _record(db, row, prs, events):
    key = row["id"]
    if row["pr_number"] is None:
        db.execute("DELETE FROM pr_candidates WHERE slice_id=?", (key,))
        db.executemany(
            "INSERT INTO pr_candidates VALUES (?,?,?,?)",
            [(key, p["number"], p["head_sha"], p["state"]) for p in prs],
        )
        return

    pr = prs[0]
    baseline = row["observed"] is None
    for event in events:
        db.execute(
            "INSERT OR IGNORE INTO feedback VALUES (?,?,?,?)",
            (
                key,
                event["kind"],
                event["id"],
                not baseline and not event.get("empty"),
            ),
        )
    mode = "active" if pr["state"] == "open" else "retired"
    db.execute(
        "UPDATE pr_tracking SET mode=?,observed=?,head_sha=? WHERE slice_id=?",
        (mode, pr["state"], pr["head_sha"], key),
    )


def _now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def _scan(db):
    # No DB lock across network requests. A switch of gh account discards
    # the batch; failed pages invalidate only the affected PR's scan.
    targets = _targets(db)
    complete = {}
    try:
        viewer = github.verify_viewer(db)
        for key, row in targets.items():
            try:
                complete[key] = _read(row, viewer)
            except (ValueError, RuntimeError, OSError):
                continue
        if targets:
            github.verify_viewer(db)
    except (ValueError, RuntimeError, OSError):
        with db:
            db.execute(
                "UPDATE alerts SET scan_error='stale: check gh auth/viewer'"
            )
        return

    with db:
        db.execute("BEGIN IMMEDIATE")
        current = _targets(db)
        for key, results in complete.items():
            if current.get(key) == targets[key]:
                _record(db, targets[key], *results)
        if current != targets or len(complete) != len(targets):
            db.execute(
                "UPDATE alerts SET scan_error='stale: incomplete GitHub scan'"
            )
        else:
            db.execute("UPDATE alerts SET scanned=?,scan_error=NULL", [_now()])


def _retry_after(value):
    if not value:
        return 0
    try:
        if value.isdecimal():
            return min(int(time.time()) + int(value), 253402300799)
        return int(parsedate_to_datetime(value).timestamp())
    except (ValueError, TypeError, OverflowError):
        return 0


def _tls_context():
    context = ssl.create_default_context()
    # OpenSSL loads CA directories lazily, so an empty store alone isn't enough.
    if (
        sys.platform == "darwin"
        and "SSL_CERT_FILE" not in os.environ
        and "SSL_CERT_DIR" not in os.environ
        and not context.cert_store_stats()["x509_ca"]
        and not ssl.get_default_verify_paths().capath
    ):
        context.load_verify_locations(cafile="/etc/ssl/cert.pem")
    return context


def _post(topic):
    connection = http.client.HTTPSConnection(
        "ntfy.sh", timeout=15, context=_tls_context()
    )
    try:
        connection.request("POST", "/" + topic, b"Review feedback arrived")
        response = connection.getresponse()
        return response.status, _retry_after(response.getheader("Retry-After"))
    finally:
        connection.close()


def _pending(db):
    sql = "SELECT count(*) FROM feedback WHERE pending"
    return db.execute(sql).fetchone()[0]


def _send(db, *, test=False):
    row = db.execute("SELECT * FROM alerts").fetchone()
    if not row["topic"]:
        if test:
            raise ValueError("Run alerts setup first")
        return
    if row["retry_at"] > time.time():
        if test:
            raise ValueError("Delivery backoff active; try later")
        return
    try:
        status, retry_at = _post(row["topic"])
    except (OSError, http.client.HTTPException, ValueError):
        status, retry_at = 0, 0
    with db:
        if 200 <= status < 300:
            db.execute(
                """UPDATE alerts SET sent=?,send_error=NULL,
                   failures=0,retry_at=0""",
                (_now(),),
            )
            if not test:
                db.execute("UPDATE feedback SET pending=0 WHERE pending")
            return
        delay = min(3600, 300 * 2 ** min(row["failures"], 4))
        db.execute(
            """UPDATE alerts SET send_error=?,failures=failures+1,
               retry_at=?""",
            (
                f"ntfy HTTP {status}" if status else "ntfy unavailable",
                max(int(time.time()) + delay, retry_at),
            ),
        )
    if test:
        raise RuntimeError("Test delivery failed; see alerts health")


def health(db, alias=None) -> str:
    row = db.execute("SELECT * FROM alerts").fetchone()
    lines = [
        f"alerts={'configured' if row['topic'] else 'disabled'} "
        f"scan={row['scanned'] or 'never'} pending={_pending(db)} "
        f"sent={row['sent'] or 'never'}"
    ]
    if row["scan_error"]:
        lines.append(row["scan_error"])
    if row["send_error"]:
        retry = datetime.fromtimestamp(row["retry_at"], UTC)
        lines.append(f"{row['send_error']}; backoff until {retry.isoformat()}")
    for item in db.execute(
        """SELECT slice_id,repo,number,state FROM pr_candidates
           JOIN slices ON id=slice_id WHERE pr_number IS NULL
           AND (? IS NULL OR project=?) ORDER BY slice_id,number""",
        (alias, alias),
    ):
        lines.append(
            f"unbound {item['slice_id']}: {item['repo']}#{item['number']} "
            f"{item['state']}; refresh local head and bind"
        )
    for item in db.execute(
        """SELECT slice_id,mode,observed FROM pr_tracking
           JOIN slices ON id=slice_id WHERE (? IS NULL OR project=?)
           ORDER BY slice_id""",
        (alias, alias),
    ):
        lines.append(
            f"{item['slice_id']}: {item['mode']} "
            f"({item['observed'] or 'not scanned'})"
        )
    return "\n".join(lines)


def poll(db):
    with _lock(db):
        _scan(db)
        if _pending(db):
            _send(db)
        return health(db)


def _set_tracking(db, key, active):
    row = db.execute("SELECT * FROM slices WHERE id=?", (key,)).fetchone()
    if not row:
        raise ValueError("Unknown slice")
    if active:
        if not row["pr_number"]:
            raise ValueError("Refresh local head and bind a verified PR first")
        viewer = github.verify_viewer(db)
        pr = github.pull(row["repo"], row["pr_number"])
        github.verify_pr(
            pr, row["repo"], row["branch"], viewer, row["started_at"]
        )
        if pr["state"] != "open":
            raise ValueError("Only open PRs can be re-tracked")
    with db:
        db.execute("BEGIN IMMEDIATE")
        if (
            db.execute("SELECT * FROM slices WHERE id=?", (key,)).fetchone()
            != row
        ):
            raise ValueError("Slice changed; retry")
        db.execute("DELETE FROM pr_candidates WHERE slice_id=?", (key,))
        db.execute(
            """INSERT INTO pr_tracking(slice_id,mode) VALUES (?,?)
               ON CONFLICT(slice_id) DO UPDATE SET mode=excluded.mode""",
            (key, "active" if active else "off"),
        )
        if active:
            # NULL means the first complete feedback scan is still due.
            db.execute(
                """UPDATE pr_tracking SET head_sha=?,
                   observed=CASE WHEN observed IS NOT NULL THEN 'open' END
                   WHERE slice_id=?""",
                (pr["head_sha"], key),
            )


def _topic(db, rotate):
    if not sys.stdout.isatty():
        raise ValueError("Run topic setup or rotation in a local terminal")
    configured = db.execute("SELECT topic FROM alerts").fetchone()[0]
    if bool(configured) != rotate:
        raise ValueError(
            "Use alerts rotate" if configured else "Use alerts setup"
        )
    topic = secrets.token_hex(32)
    with db:
        db.execute("UPDATE alerts SET topic=?", (topic,))
    print(f"Subscribe privately to https://ntfy.sh/{topic}")


def _command(db, args):
    action = args.alert_action
    if action == "poll":
        print(poll(db))
    elif action == "health":
        print(health(db))
    else:
        with _lock(db):
            if action in ("setup", "rotate"):
                _topic(db, action == "rotate")
                return
            if action == "test":
                _send(db, test=True)
            elif action == "clear":
                with db:
                    db.execute("UPDATE feedback SET pending=0 WHERE pending")
            else:
                _set_tracking(db, args.slice_id, action == "track")
            print(health(db))


def add_commands(subparsers):
    subparsers.add_parser(
        "poll", help="Scan once and retry pending alerts"
    ).set_defaults(handler=_command, alert_action="poll")
    alerts = subparsers.add_parser("alerts", help="Manage review alerts")
    commands = alerts.add_subparsers(dest="alert_action", required=True)
    for action in (
        "setup",
        "rotate",
        "health",
        "test",
        "clear",
        "track",
        "untrack",
    ):
        parser = commands.add_parser(action)
        parser.set_defaults(handler=_command)
        if action in ("track", "untrack"):
            parser.add_argument("slice_id")
