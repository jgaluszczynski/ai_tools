"""Cursor v1 sessionStart / stop: no follow-up, Git or network access."""

import json
import sys
from contextlib import closing
from pathlib import Path

import store

LIMIT = 65536


def handle(raw):
    if len(raw) > LIMIT:
        return {}
    event = json.loads(raw)
    roots = event.get("workspace_roots")
    kind = event.get("hook_event_name")
    if not isinstance(roots, list) or len(roots) != 1:
        return {}
    root = Path(roots[0])
    if not root.is_absolute() or not root.is_dir() or root.resolve() != root:
        return {}
    with closing(
        store.connect(timeout=0.025, create=False, readonly=kind != "stop")
    ) as db:
        checkout = db.execute(
            "SELECT project FROM checkouts WHERE root=?", (str(root),)
        ).fetchone()
        if checkout and kind == "sessionStart":
            return {
                "additional_context": (
                    "Use /workday for explicit project resume requests."
                )
            }
        if checkout and kind == "stop":
            with store.write(db):
                db.execute(
                    """UPDATE projects SET activity_at=?, activity_root=?
                       WHERE alias=?""",
                    (store.now(), str(root), checkout[0]),
                )
    return {}


def main():
    try:
        print(json.dumps(handle(sys.stdin.buffer.read(LIMIT + 1))))
    except Exception:
        print("{}")


if __name__ == "__main__":
    main()
