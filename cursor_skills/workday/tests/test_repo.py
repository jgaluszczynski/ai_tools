import pytest
import repo


def test_origin_and_exact_root(offline_git):
    root = offline_git
    assert repo.verify(root, "Org/Agg") == "org/agg"
    nested = root / "nested"
    nested.mkdir()
    with pytest.raises(ValueError, match="canonical"):
        repo.verify(nested)
    for url in (
        "https://github.com/org/agg.git",
        "ssh://git@github.com/org/agg",
    ):
        repo.git(root, "remote", "set-url", "origin", url)
        assert repo.verify(root) == "org/agg"
    repo.git(root, "remote", "set-url", "origin", "https://evil.org/org/agg")
    with pytest.raises(ValueError, match="origin"):
        repo.verify(root, "org/agg")


def test_same_head_changes_and_link_text(offline_git):
    root = offline_git
    initial = repo.snapshot(root)
    seen = {initial.fingerprint}

    def changed():
        state = repo.snapshot(root)
        assert state.head == initial.head and state.dirty
        assert state.fingerprint not in seen
        seen.add(state.fingerprint)
        return state

    (root / "tracked").write_bytes(b"\0binary")
    changed()
    repo.git(root, "add", "tracked")
    changed()
    (root / "tracked").write_bytes(b"initial")
    changed()
    path = root / "extra"
    path.write_bytes(b"abc")
    changed()
    path.write_bytes(b"xyz")
    changed()
    outside = root.parent / "outside"
    path.unlink()
    path.symlink_to(outside)
    link = changed()
    outside.write_text("not followed")
    assert repo.snapshot(root) == link
    path.unlink()
    path.symlink_to("new-target")
    changed()
    with pytest.raises(ValueError, match="dirty"):
        repo.create(root, initial, "new", initial.head)
    assert repo.snapshot(root).branch == "main"


def test_preflight_and_collisions(offline_git):
    root = offline_git
    before = repo.snapshot(root)
    for preview in (True, False):
        assert repo.default_sha(root, "main", preview=preview) == before.head
    repo.create(root, before, "t2c", before.head)
    with pytest.raises(ValueError, match="exists"):
        repo.fresh(root, "t2c")
    (root / ".git" / "MERGE_HEAD").write_text(before.head)
    with pytest.raises(ValueError, match="operation"):
        repo.snapshot(root)


def test_preview_reports_missing_default_without_fetch(offline_git):
    root = offline_git
    origin = root.parent / "origin.git"
    other = root.parent / "other"
    repo.git(root, "clone", str(origin), str(other))
    repo.git(other, "config", "user.name", "Test")
    repo.git(other, "config", "user.email", "other@example.com")
    repo.git(other, "commit", "--allow-empty", "-m", "remote only")
    repo.git(other, "push", str(origin), "main")
    before = repo.git(root, "show-ref")
    with pytest.raises(RuntimeError, match="fetch required"):
        repo.default_sha(root, "main", preview=True)
    assert repo.git(root, "show-ref") == before
    sha = repo.default_sha(root, "main", preview=False)
    assert sha == repo.snapshot(other).head
