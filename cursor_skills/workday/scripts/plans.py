"""Resolve trusted plan documents and deliver queued, public milestones."""

import fcntl
import hashlib
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ARCHIVES = {"v-done", "x-cancelled", "withdrawn"}
SUMMARY = "__tldr.md"
LINKS = Path(".cursor/plans")
RULE = Path(".cursor/rules/backlog-links.mdc")


def _directory(path: Path) -> Path:
    if not path.is_absolute() or path.resolve() != path or not path.is_dir():
        raise ValueError(f"missing or unsafe directory: {path}")
    return path


def _relative(name: str) -> Path:
    path = Path(name)
    if (
        not path.parts
        or path.is_absolute()
        or ".." in path.parts
        or name != str(path)
    ):
        raise ValueError("expected an exact relative plan path")
    return path


def _regular(path: Path) -> os.stat_result:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"unsafe file: {path}")
    return info


def resolve_source(source: str | None) -> Path:
    """Pin this path at registration; aliases are never local paths."""
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    config = Path(base) / "backlog-link/config.json"
    data = json.loads(config.read_text()) if config.exists() else {}
    if not isinstance(data, dict) or not isinstance(
        data.get("sources", {}), dict
    ):
        raise ValueError("invalid backlog-link config")
    sources = data.get("sources", {})
    if source is None or not Path(source).is_absolute():
        name = source if source is not None else data.get("default")
        if not isinstance(name, str) or not isinstance(sources.get(name), str):
            raise ValueError("missing backlog-link configuration for source")
        source = sources[name]
    # backlog-link looks up even absolute --source arguments in its alias map.
    path = Path(source).expanduser()
    if sources.get(str(path), str(path)) != str(path):
        raise ValueError("trusted backlog source remapped by configuration")
    return _directory(path)


def _run(cwd: Path, *args: str) -> str:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("GIT_")
        or k in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")
    }
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_LITERAL_PATHSPECS="1")
    try:
        result = subprocess.run(
            args, cwd=cwd, env=env, capture_output=True, check=True, timeout=15
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        command = "Git" if args[0] == "git" else "backlog-link"
        message = f"{command} failed; check installation and access"
        raise RuntimeError(message) from exc
    return os.fsdecode(result.stdout)


def _backlog(root: Path, *args: str) -> str:
    cli = Path.home() / ".cursor/skills/backlog-link/scripts/backlog_link.py"
    return _run(root, sys.executable, "-I", "-B", str(cli), *args)


def _inventory(source: Path) -> dict:
    """Mirror backlog-link's enumeration before it filters archived items."""
    folders = []

    def children(parent):
        if parent.is_symlink():
            raise ValueError(f"unsafe backlog folder: {parent}")
        if parent.is_dir():
            for child in parent.iterdir():
                if child.name.startswith("."):
                    continue
                if child.is_symlink():
                    raise ValueError(f"unsafe backlog folder: {child}")
                if child.is_dir():
                    yield child

    for item in children(source / "plans"):
        if item.name in ARCHIVES:
            folders.extend(children(item))
        else:
            folders.append(item)
    for flat in (source / "issues", source / "ideas"):
        if flat.is_symlink() or flat.is_dir():
            folders.append(flat)
    known = {}
    for folder in folders:
        summary = _directory(folder) / SUMMARY
        try:
            document = _identity(_regular(summary))
        except FileNotFoundError:
            document = None
        known[str(folder.relative_to(source))] = (
            _identity(folder.lstat()),
            document,
        )
    return known


def discover(
    root: Path, source: str | None, *, archive: bool = False
) -> list[str]:
    """Return only validated exact IDs. Discovery never runs `status`."""
    trusted = resolve_source(source)
    if _git(_directory(root), "rev-parse", "--show-toplevel") != str(root):
        raise ValueError("wrong backlog link owner")
    for folder in (root / ".cursor", root / LINKS):
        if folder.is_symlink():
            raise ValueError("unsafe backlog link directory")
    known = _inventory(trusted)
    args = ["list", "--json", "--source", str(trusted)]
    if archive:
        args.append("--all")
    items = json.loads(_backlog(root, *args))
    if _inventory(trusted) != known or resolve_source(source) != trusted:
        raise RuntimeError("backlog changed during discovery")
    if not isinstance(items, list) or not all(
        isinstance(item, dict) and isinstance(item.get("id"), str)
        for item in items
    ):
        raise ValueError("malformed backlog discovery result")
    ids = [item["id"] for item in items]
    expected = {key for key in known if archive or len(Path(key).parts) < 3}
    if set(ids) != expected or len(ids) != len(expected):
        raise ValueError("unexpected backlog discovery result")
    return ids


def _check_link(root: Path, folder: Path) -> None:
    link = _directory(root / LINKS) / folder.name
    if not link.is_symlink() or os.readlink(link) != str(folder):
        raise ValueError("missing or moved backlog link")
    if not folder.is_dir() or link.resolve() != folder:
        raise ValueError("broken or redirected backlog link")


def resolve_link(
    root: Path, source: str | None, item_id: str, *, archive: bool = False
) -> Path:
    trusted = resolve_source(source)
    folder = trusted / _relative(item_id)
    if (root / LINKS / folder.name).is_symlink():
        _check_link(root, folder)
    if item_id not in discover(root, str(trusted), archive=archive):
        raise ValueError("plan absent from selected backlog items")
    if resolve_source(source) != trusted:
        raise ValueError("backlog configuration changed")
    _check_link(root, folder)
    return _directory(folder)


def _identity(info: os.stat_result) -> tuple:
    return info.st_dev, info.st_ino, info.st_size, info.st_ctime_ns


def _snapshot(path: Path) -> tuple:
    _directory(path.parent)
    return _identity(_regular(path))


@contextmanager
def _document(path: Path, *, append: bool = False):
    # Pin every component, not just the final file, during open.
    before = _snapshot(path)
    flags = os.O_RDWR | os.O_APPEND if append else os.O_RDONLY
    flags_dir = os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open("/", flags_dir)
    try:
        for part in path.parent.parts[1:]:
            child = os.open(part, flags_dir, dir_fd=parent)
            os.close(parent)
            parent = child
        fd = os.open(
            path.name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent
        )
    finally:
        os.close(parent)
    with os.fdopen(fd, "r+b" if append else "rb", buffering=0) as stream:
        if before != _identity(os.fstat(fd)) or before != _snapshot(path):
            raise RuntimeError("plan changed while opening")
        data = stream.read()
        if before != _snapshot(path):
            raise RuntimeError("plan changed while reading")
        yield stream, data, before


def read_document(folder: Path, name: str) -> str:
    """Read one relative document from an explicitly authorized folder."""
    with _document(folder / _relative(name)) as (_, data, _):
        return data.decode()


def _status_start(text: str) -> int | None:
    # Support simple ATX headings. Defer ambiguous code or Setext sections.
    headings = list(re.finditer(r"^ {0,3}#{1,6}[ \t]+(.*)$", text, re.M))
    status = [h for h in headings if h[1].strip() == "Status"]
    if len(status) != 1 or status[0] != headings[-1]:
        return None
    end = status[0].end()
    fences = re.findall(r"^ {0,3}(?:```|~~~)", text[:end], re.M)
    if len(fences) % 2 or re.search(
        r"^ {0,3}(?:```|~~~|(?:=+|-+)\s*$)", text[end:], re.M
    ):
        return None
    return end


def scope_digest(folder: Path, files: list[str], scope: str) -> str:
    """Bind approval to the folder, ordered documents and slice scope."""
    bundle = [str(_directory(folder)), scope]
    snapshots = {}
    for name in files:
        path = folder / _relative(name)
        with _document(path) as (_, data, before):
            snapshots[path] = before
            if name == SUMMARY:
                text = data.decode()
                end = _status_start(text)
                if end is not None:
                    data = text[:end].rstrip("\r").encode()
            bundle.extend((name, hashlib.sha256(data).hexdigest()))
    if any(before != _snapshot(path) for path, before in snapshots.items()):
        raise RuntimeError("plan changed during approval check")
    return hashlib.sha256(json.dumps(bundle).encode()).hexdigest()


# Queue with the checkpoint. Neither queue nor pending touches a checkout.
PHASES = {
    "local_done": "finished locally",
    "in_review": "in review",
    "merged": "merged",
}


def init_db(db: sqlite3.Connection) -> None:
    db.execute(
        """CREATE TABLE IF NOT EXISTS milestones(
            id TEXT PRIMARY KEY,
            slice_id TEXT NOT NULL REFERENCES slices(id) ON DELETE CASCADE,
            phase TEXT NOT NULL, summary TEXT NOT NULL, line TEXT NOT NULL,
            reason TEXT DEFAULT 'awaiting interactive sync'
        )"""
    )


def queue(
    db: sqlite3.Connection,
    slice_id: str,
    phase: str,
    summary: Path,
    label: str,
) -> str:
    if (
        phase not in PHASES
        or not summary.is_absolute()
        or summary.name != SUMMARY
    ):
        raise ValueError("invalid backlog milestone")
    if not re.fullmatch(r"[\w .-]{1,80}", label) or not label.strip():
        raise ValueError("expected a public single-line milestone label")
    key = hashlib.sha256(json.dumps([slice_id, phase]).encode()).hexdigest()
    day = datetime.now(timezone.utc).date()
    line = f"- {day} {label}: {PHASES[phase]}. <!-- workday:{key} -->"
    db.execute(
        """INSERT INTO milestones(id,slice_id,phase,summary,line)
           VALUES (?,?,?,?,?) ON CONFLICT(id) DO NOTHING""",
        (key, slice_id, phase, str(summary), line),
    )
    return key


def pending(db: sqlite3.Connection, alias: str | None = None) -> list[str]:
    return [
        f"{row['slice_id']} {row['phase']}: {row['reason']}"
        for row in db.execute(
            """SELECT m.* FROM milestones m JOIN slices s ON s.id=m.slice_id
               WHERE m.reason IS NOT NULL AND (? IS NULL OR s.project=?)
               ORDER BY m.rowid""",
            (alias, alias),
        )
    ]


def _git(root, *args):
    return _run(root, "git", *args).removesuffix("\n")


def _links(root: Path) -> dict[str, str]:
    folder = root / LINKS
    if not folder.exists() and not folder.is_symlink():
        return {}
    return {
        link.name: os.readlink(link)
        for link in _directory(folder).iterdir()
        if link.is_symlink()
    }


def _guard_refresh(owner: Path, source: Path, folder: Path, common: Path):
    """`status` rewrites the owner's rule and the shared Git exclude."""
    _check_link(owner, folder)
    if _git(owner, "rev-parse", "--show-toplevel") != str(owner):
        raise ValueError("wrong backlog link owner")
    links = _links(owner)
    known = {str(source / key) for key in _inventory(source)}
    for name, target in links.items():
        if target not in known or name != Path(target).name:
            raise ValueError("untrusted backlog link in owner")
    listing = _git(owner, "worktree", "list", "--porcelain", "-z")
    roots = [
        Path(field.removeprefix("worktree "))
        for field in listing.split("\0")
        if field.startswith("worktree ")
    ]
    if owner not in roots or common != roots[0] / ".git":
        raise ValueError("unsafe shared Git directory")
    for root in roots:
        if _links(_directory(root)) != links:
            raise ValueError("worktrees disagree on backlog links")
    exclude = _git(owner, "rev-parse", "--git-path", "info/exclude")
    if owner / exclude != common / "info/exclude":
        raise ValueError("unexpected Git exclude path")
    for path in (owner / RULE, common / "info/exclude"):
        if path.parent.is_symlink() or path.is_symlink():
            raise ValueError("unsafe backlog refresh path")
        if path.parent.exists():
            _directory(path.parent)
        if path.exists():
            _snapshot(path)
    rule = owner / RULE
    if rule.exists() and not read_document(owner, str(RULE)).startswith(
        "---\ndescription: Backlog plans linked into this repo by backlog-link"
    ):
        raise ValueError("backlog rule is not managed by backlog-link")


def _verify(stream, path, expected):
    stream.seek(0)
    info = _identity(os.fstat(stream.fileno()))
    if stream.read() != expected or _snapshot(path) != info:
        raise RuntimeError("concurrent summary edit; inspect before retry")
    return info


def _deliver(owner, source, path, common, row):
    with _document(path, append=True) as (stream, data, before):
        fd = stream.fileno()
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        text = data.decode()
        marker = f"<!-- workday:{row['id']} -->"
        if marker in text:
            if text.count(marker) != 1 or row["line"] not in text.splitlines():
                raise ValueError("ambiguous or edited milestone marker")
        else:
            if _status_start(text) is None:
                raise ValueError("need one final Status section")
            newline = b"\r\n" if b"\r\n" in data else b"\n"
            prefix = b"" if data.endswith(b"\n") else newline
            addition = prefix + row["line"].encode() + newline
            _guard_refresh(owner, source, path.parent, common)
            if _verify(stream, path, data) != before:
                raise RuntimeError("concurrent summary edit")
            if stream.write(addition) != len(addition):
                raise RuntimeError("incomplete milestone append")
            os.fsync(fd)
            data += addition
        saved = _verify(stream, path, data)
        _guard_refresh(owner, source, path.parent, common)
        if _verify(stream, path, data) != saved:
            raise RuntimeError("concurrent summary edit before refresh")
        _backlog(owner, "status")
        _check_link(owner, path.parent)
        relative = str(path.relative_to(source))
        state = _git(
            source, "status", "--porcelain", "-z", "-uall", "--", relative
        )
        if _verify(stream, path, data) != saved:
            raise RuntimeError("concurrent summary edit during refresh")
        return f"{relative}: {state[:2].strip() or 'clean'}"


def _sync_one(owner, source, item_id, row):
    folder = resolve_link(owner, str(source), item_id)
    if _git(source, "rev-parse", "--show-toplevel") != str(source):
        raise ValueError("wrong backlog Git root")
    common = _git(
        owner, "rev-parse", "--path-format=absolute", "--git-common-dir"
    )
    # Serialize across linked worktrees, without holding a SQLite transaction.
    lock = os.open(_directory(Path(common)), os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return _deliver(owner, source, folder / SUMMARY, Path(common), row)
    finally:
        os.close(lock)


def sync(db: sqlite3.Connection, project: sqlite3.Row) -> list[str]:
    """Interactive only. A NULL reason acknowledges delivery permanently."""
    if db.in_transaction:
        raise RuntimeError("finish the checkpoint transaction before sync")
    alias = project["alias"]
    owner = Path(project["owner"])
    trusted = Path(project["source"])
    item_id = project["item_id"]
    summary = trusted / _relative(item_id) / SUMMARY
    rows = db.execute(
        """SELECT m.* FROM milestones m JOIN slices s ON s.id=m.slice_id
           JOIN projects p ON p.alias=s.project
           WHERE p.alias=? AND p.owner=? AND m.summary=?
           AND m.reason IS NOT NULL ORDER BY m.rowid""",
        (alias, str(owner), str(summary)),
    ).fetchall()
    reports = []
    for row in rows:
        reason = None
        try:
            report = _sync_one(owner, trusted, item_id, row)
        except BlockingIOError:
            reason = "another Workday writer is syncing"
        except OSError as exc:
            reason = f"backlog access failed: {exc.strerror}"
        except (RuntimeError, ValueError) as exc:
            reason = str(exc)
        with db:
            db.execute(
                """UPDATE milestones SET reason=?
                   WHERE id=? AND reason IS NOT NULL AND slice_id IN (
                       SELECT s.id FROM slices s JOIN projects p
                       ON p.alias=s.project WHERE p.alias=? AND p.owner=?
                   )""",
                (reason, row["id"], alias, str(owner)),
            )
        result = f"pending: {reason}" if reason else report
        reports.append(f"{row['slice_id']} {row['phase']}: {result}")
        if reason:
            # Don't append later events to a conflicted summary this turn.
            break
    return reports
