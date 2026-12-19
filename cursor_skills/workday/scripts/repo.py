"""Git facts for explicitly trusted checkout roots. Never publish or clean."""

import hashlib
import os
import re
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path


def git(root, *args):
    if any(
        k in os.environ
        for k in (
            "GIT_DIR",
            "GIT_WORK_TREE",
            "GIT_INDEX_FILE",
            "GIT_COMMON_DIR",
        )
    ):
        raise ValueError("unset Git path overrides first")
    result = subprocess.run(
        ["git", "--no-replace-objects", "-c", "core.fsmonitor=false", *args],
        cwd=root,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=45,
        env={
            **os.environ,
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_NO_LAZY_FETCH": "1",
            "GIT_TERMINAL_PROMPT": "0",
        },
    )
    if result.returncode:
        raise RuntimeError(f"git {args[0]} failed in {root}; inspect locally")
    return result.stdout


def verify(root, expected=None):
    if (
        not root.is_absolute()
        or root.resolve(strict=True) != root
        or Path(os.fsdecode(git(root, "rev-parse", "--show-toplevel")[:-1]))
        != root
    ):
        raise ValueError(f"not the canonical checkout root: {root}")
    url = (
        git(root, "remote", "get-url", "--all", "origin").decode().rstrip("\n")
    )
    match = re.fullmatch(
        r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
        r"([a-z0-9-]+/[a-z0-9_.-]+?)(?:\.git)?/?",
        url,
        re.I,
    )
    if not match or (expected and match[1].lower() != expected.lower()):
        raise ValueError(f"unexpected github.com origin at {root}")
    return match[1].lower()


@dataclass(frozen=True)
class State:
    branch: str
    head: str
    fingerprint: str
    dirty: bool


def _content(path):
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return b"missing"
    if stat.S_ISLNK(mode):
        return b"link:" + os.fsencode(os.readlink(path))
    if not stat.S_ISREG(mode):
        raise ValueError(f"unsupported working-tree entry: {path}")
    with open(
        path, "rb", opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW)
    ) as f:
        return str(mode).encode() + hashlib.file_digest(f, "sha256").digest()


def snapshot(root):
    git_dir = Path(
        os.fsdecode(git(root, "rev-parse", "--absolute-git-dir")[:-1])
    )
    for marker in (
        "index.lock",
        "MERGE_HEAD",
        "REVERT_HEAD",
        "CHERRY_PICK_HEAD",
        "BISECT_LOG",
        "rebase-merge",
        "rebase-apply",
        "sequencer",
    ):
        if (git_dir / marker).exists():
            raise ValueError(f"Git operation in progress: {marker}")
    branch = git(root, "symbolic-ref", "--short", "HEAD").decode().strip()
    head = git(root, "rev-parse", "--verify", "HEAD").decode().strip()
    index = git(root, "ls-files", "--stage", "-z")
    paths = git(
        root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"
    )
    digest = hashlib.sha256()
    for value in (branch.encode(), head.encode(), index, paths):
        digest.update(hashlib.sha256(value).digest())
    for filename in paths.split(b"\0")[:-1]:
        path = root / os.fsdecode(filename)
        if path.parent.resolve() != path.parent:
            raise ValueError("symlink in tracked parent directory")
        digest.update(hashlib.sha256(_content(path)).digest())
    dirty = bool(git(root, "status", "--porcelain=v1", "-z", "-uall"))
    return State(branch, head, digest.hexdigest(), dirty)


def check_branch(branch):
    if not re.fullmatch("[a-z0-9][a-z0-9-]{0,62}", branch):
        raise ValueError("use a short lowercase branch like t2c-golden-files")


def check_published_tip(root, branch, published_sha):
    """A missing branch is fine. Compare to the PR head, not its squash."""
    ref = f"refs/heads/{branch}"
    entries = git(
        root, "for-each-ref", "--format=%(refname) %(objectname)", ref
    )
    for entry in entries.decode().splitlines():
        name, tip = entry.split(" ")
        if name == ref and tip != published_sha:
            raise ValueError(
                f"{branch} differs from PR head {published_sha}; inspect and "
                "reconcile potentially unpublished commits before advancing"
            )


def fresh(root, branch):
    check_branch(branch)
    if git(root, "branch", "--list", branch) or git(
        root, "ls-remote", "--heads", "origin", f"refs/heads/{branch}"
    ):
        raise ValueError("branch already exists")


def default_sha(root, branch, *, preview):
    ref = f"refs/heads/{branch}"
    git(root, "check-ref-format", ref)
    if not preview:
        git(
            root,
            "fetch",
            "--no-tags",
            "--no-recurse-submodules",
            "--no-write-fetch-head",
            "origin",
            ref,
        )
    line = git(root, "ls-remote", "--refs", "origin", ref).decode().strip()
    sha, _, name = line.partition("\t")
    if not re.fullmatch("[a-f0-9]{40}", sha) or name != ref:
        raise ValueError("could not verify live default SHA")
    try:
        git(root, "cat-file", "-e", f"{sha}^{{commit}}")
    except RuntimeError:
        raise RuntimeError(
            f"{branch}@{sha} unavailable; fetch required"
        ) from None
    return sha


def create(root, before, branch, sha):
    fresh(root, branch)
    if before.dirty or snapshot(root) != before:
        raise ValueError("checkout changed or dirty; refusing to branch")
    git(
        root,
        "checkout",
        "--no-overwrite-ignore",
        "--no-track",
        "-b",
        branch,
        sha,
    )
    after = snapshot(root)
    if after.dirty or after.branch != branch or after.head != sha:
        raise ValueError("unexpected checkout after branch creation; inspect")
    return after
