import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    previous = os.umask(0o077)
    yield
    os.umask(previous)


@pytest.fixture
def offline_git(tmp_path, monkeypatch):
    import repo

    root = tmp_path.resolve() / "trusted root"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    git = repo.git
    git(root, "init", "-b", "main")
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "test@example.com")
    (root / "tracked").write_bytes(b"initial")
    git(root, "add", "tracked")
    git(root, "commit", "-m", "initial")
    origin = root.parent / "origin.git"
    git(root, "clone", "--bare", str(root), str(origin))
    git(root, "remote", "add", "origin", "git@github.com:org/agg.git")

    def offline(root, *args):
        if args[0] in {"fetch", "ls-remote"}:
            args = [str(origin) if arg == "origin" else arg for arg in args]
        return git(root, *args)

    monkeypatch.setattr(repo, "git", offline)
    return root
