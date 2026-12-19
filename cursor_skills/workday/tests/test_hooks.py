import io
import json
from contextlib import closing
from types import SimpleNamespace

import hooks
import store


def test_activity_only(tmp_path, capsys, monkeypatch):
    root = str(tmp_path.resolve())

    def event(kind="stop", roots=None):
        return json.dumps(
            {"hook_event_name": kind, "workspace_roots": roots or [root]}
        ).encode()

    def call(raw):
        monkeypatch.setattr(
            hooks.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(raw))
        )
        hooks.main()
        assert json.loads(capsys.readouterr().out) == {}

    for raw in (b"{", b"[]", b" " * hooks.LIMIT + event(), event()):
        call(raw)
    assert not store.profile().exists()
    with closing(store.connect()) as db:
        with store.write(db):
            db.execute("INSERT INTO projects(alias) VALUES ('secret')")
            db.execute(
                "INSERT INTO checkouts VALUES (?, 'secret', 'o/n')", (root,)
            )
        with store.write(db):
            call(event())
        call(event(roots=[root, root]))
        call(event(roots=[str(tmp_path.parent)]))
        context = hooks.handle(event("sessionStart"))
        assert "secret" not in str(context)
        assert "additional_context" in context
        assert not store.project(db, "secret")["activity_at"]
        call(event())
        assert store.project(db, "secret")["activity_at"]
        assert not db.execute("SELECT * FROM slices").fetchall()
