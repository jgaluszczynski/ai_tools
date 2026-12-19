import json
import shlex
from contextlib import closing

import github
import plans
import pytest
import repo
import store
import workday


@pytest.fixture
def cli(capsys, monkeypatch, offline_git):
    def invoke(*argv, error=None):
        status = workday.main([str(a) for a in argv])
        out, err = capsys.readouterr()
        if error:
            assert status == 1 and error in err, (out, err)
        else:
            assert status == 0, (out, err)
        return out

    def fake_api(endpoint, **kwargs):
        assert endpoint == "/user"
        return {"id": 42}

    monkeypatch.setattr(github, "_api", fake_api)
    monkeypatch.setattr(github, "default_branch", lambda name: "main")
    monkeypatch.setattr(github, "candidates", lambda *args: [])
    invoke("setup-github")
    return invoke


def approve(cli, branch, *extra, project="agg"):
    args = (
        project,
        branch,
        "--label",
        branch.upper(),
        "--scope",
        "Part 3, keep parent tests, exclude withdrawn subtask",
        *extra,
    )
    digest = json.loads(cli("propose", *args))["digest"]
    return cli("approve", *args, "--digest", digest).split()[1]


def get(key):
    with closing(store.connect(readonly=True)) as db:
        return store.get(db, key)


def start(cli, key, *args):
    revision = get(key)["revision"]
    result = cli("start", key, revision, *args)
    return result.split("owner ")[1].split()[0]


def done(cli, key, token):
    cli("before-checks", key, token)
    cli("checked", key, token, "--checks", "pytest passed")
    return cli(
        "checkpoint",
        key,
        token,
        "--done",
        "--did",
        "private detail",
        "--next",
        "publish",
    )


def test_register_ambiguity_drift_forget(cli, offline_git):
    root = offline_git
    plan = root.parent / "plan.md"
    plan.write_text("Part 3")
    cli("register", "agg", root, "org/agg", "--local", root.parent)
    cli("register", "other", root, "org/agg", error="UNIQUE")
    cli("register", "agg", root, "org/agg", error="UNIQUE")
    cli("show", "other", error="no matching")
    a = approve(cli, "one", "--file", plan.name)
    b = approve(cli, "two", "--quick")
    cli("next", "agg", error="unique")
    cli("forget", "--slice", b)
    assert a in cli("show", "agg")
    plan.write_text("withdrawn")
    cli("start", a, 1, error="plan changed")
    assert repo.snapshot(root).branch == "main"
    cli("forget", "--project", "agg")
    assert "agg" not in cli("status")


def test_status_limits_details_to_alias(cli, offline_git):
    root = offline_git
    other = root.parent / "other"
    repo.git(root, "clone", str(root), str(other))
    url = "git@github.com:org/private"
    repo.git(other, "remote", "set-url", "origin", url)
    cli("register", "agg", root, "org/agg")
    cli("register", "other", other, "org/private")
    a = approve(cli, "one", "--quick")
    b = approve(cli, "two", "--quick", project="other")
    with closing(store.connect()) as db, store.write(db):
        for key in (a, b):
            plans.queue(db, key, "merged", root / "__tldr.md", "label")
            db.execute(
                "INSERT INTO pr_candidates VALUES (?,7,'sha','open')", (key,)
            )
        db.execute("INSERT INTO pr_tracking VALUES (?,'off',NULL,NULL)", (b,))
        db.execute("INSERT INTO feedback VALUES (?,'inline',42,1)", (b,))
    scoped = cli("status", "agg")
    assert f"{a} merged:" in scoped and "org/agg#7" in scoped
    assert b not in scoped and "org/private" not in scoped
    assert "pending=1" in scoped
    all_projects = cli("status")
    assert f"{b} merged:" in all_projects and "org/private#7" in all_projects
    assert f"{b}: off" in all_projects


def test_checkpoints_and_verified_resume(cli, offline_git, monkeypatch):
    root = offline_git
    cli("register", "agg", root, "org/agg")
    key = approve(cli, "work", "--quick")
    with monkeypatch.context() as m:
        m.chdir(root.parent)
        cli("start", key, 1, error="registered target")
    token = start(cli, key)
    cli("start", key, 1, error="stale")
    cli("start", key, 2, error="claimed")
    cli("before-checks", key, token)
    path = root / "new"
    path.write_bytes(b"\0")
    cli("checked", key, token, "--checks", "yes", error="rerun")
    cli("before-checks", key, token)
    cli("checked", key, token, "--checks", "yes")
    path.write_bytes(b"\0after")
    args = ("checkpoint", key, token, "--did", "WIP", "--next", "tests")
    cli(*args, "--done", error="stale checks")
    cli(*args)
    assert not get(key)["checked_fingerprint"]
    assert "WIP" in cli("status", "agg")
    path.write_bytes(b"surprise")
    cli("start", key, get(key)["revision"], error="changed")
    path.write_bytes(b"\0after")
    token = start(cli, key)
    done(cli, key, token)
    assert get(key)["phase"] == "local_done"
    assert "wait" in cli("next", "agg")


def test_crash_after_branch_creation(cli, offline_git, monkeypatch):
    root = offline_git
    cli("register", "agg", root, "org/agg")
    key = approve(cli, "recover", "--quick")
    original = repo.create

    def crash(*args):
        original(*args)
        raise RuntimeError("simulated crash")

    monkeypatch.setattr(repo, "create", crash)
    cli("start", key, 1, error="simulated crash")
    claim = json.loads(cli("inspect", key).splitlines()[-1])
    state = repo.snapshot(root)
    cli("recover", key, claim["token"], "unseen", error="inspect")
    cli("recover", key, claim["token"], state.fingerprint)
    assert get(key)["phase"] == "in_progress"
    done(cli, key, start(cli, key))
    assert repo.snapshot(root) == state


@pytest.fixture
def existing(cli, offline_git, monkeypatch):
    root = offline_git
    repo.git(root, "checkout", "-b", "feature/T2b_writer")
    repo.git(root, "commit", "--allow-empty", "-m", "already published")
    pr = dict(
        repo="org/agg",
        head_repo="org/agg",
        branch="feature/T2b_writer",
        base="main",
        number=7,
        state="open",
        head_sha=repo.snapshot(root).head,
        author_id=42,
        created_at="2024-01-01T00:00:00Z",
    )
    monkeypatch.setattr(github, "pull", lambda *args: pr.copy())
    monkeypatch.setattr(github, "feedback", lambda *args: [])
    plan = root.parent / "split.md"
    plan.write_text("Part 3: T2b writer, then T2c golden files")
    cli("register", "agg", root, "org/agg", "--local", root.parent)
    bundle = (
        "agg",
        pr["branch"],
        "--existing",
        "--label",
        "T2b",
        "--file",
        plan.name,
        "--scope",
        "writer",
    )
    digest = json.loads(cli("propose", *bundle))["digest"]
    key = cli("approve", *bundle, "--digest", digest).split()[1]
    return pr, key, bundle


def test_adopt_open_then_merge_and_start(cli, offline_git, existing):
    pr, key, _ = existing
    args = ("adopt", key, 1, 7, pr["head_sha"])
    before = store.profile().read_bytes()
    assert "open" in cli(*args, "--preview")
    assert store.profile().read_bytes() == before
    cli(*args)
    assert get(key)["started_at"] == pr["created_at"]
    assert "in_review; wait" in cli("next", "agg")
    child = approve(cli, "t2c", "--file", "split.md", "--needs", key)
    cli("start", child, 1, error="not the unique")
    root = offline_git
    repo.git(root, "push", str(root.parent / "origin.git"), "HEAD:main")
    pr.update(state="merged", merge_sha=pr["head_sha"])
    assert child in cli("next", "agg")
    start(cli, child)
    assert repo.snapshot(root).branch == "t2c"
    assert get(child)["base_sha"] == pr["head_sha"]


def test_adopt_squash_after_branch_deletion(cli, offline_git, existing):
    pr, key, _ = existing
    root = offline_git
    repo.git(root, "checkout", "main")
    repo.git(root, "branch", "-D", pr["branch"])
    repo.git(root, "commit", "--allow-empty", "-m", "squash")
    pr.update(state="merged", merge_sha=repo.snapshot(root).head)
    args = ("adopt", key, 1, 7, pr["head_sha"])
    cli(*args, error="not proven")
    assert get(key)["phase"] == "planned"
    repo.git(root, "push", str(root.parent / "origin.git"), "HEAD:main")
    cli(*args)
    assert get(key)["phase"] == "merged"
    assert get(key)["published_sha"] != pr["merge_sha"]
    assert repo.snapshot(root).branch == "main"


def test_adopt_rejects_conflicting_evidence(cli, offline_git, existing):
    pr, key, _ = existing
    args = ("adopt", key, 1, 7, pr["head_sha"])
    cli("bind", *args[1:], error="no active")
    cli("adopt", key, 2, 7, pr["head_sha"], error="stale")
    for field, value in (
        ("author_id", 9),
        ("branch", "other"),
        ("head_repo", "fork/agg"),
        ("head_sha", "b" * 40),
        ("base", "other"),
        ("state", "closed"),
    ):
        original = pr[field]
        pr[field] = value
        cli(*args, error="PR")
        pr[field] = original
    (offline_git / "unrelated").touch()
    cli(*args, error="clean")
    assert get(key)["phase"] == "planned"


def test_bound_amendment_needs_fresh_slice(cli, offline_git, existing):
    pr, key, bundle = existing
    cli("adopt", key, 1, 7, pr["head_sha"])
    revision = get(key)["revision"]
    expanded = (*bundle[:-1], "writer plus extra models")
    digest = json.loads(cli("propose", *expanded))["digest"]
    cli(
        "approve",
        *expanded,
        "--digest",
        digest,
        "--amend",
        key,
        "--revision",
        revision,
        error="new slice",
    )
    assert get(key)["scope"] == "writer"
    extra = approve(cli, "extra-models", "--file", "split.md", "--needs", key)
    root = offline_git
    repo.git(root, "push", str(root.parent / "origin.git"), "HEAD:main")
    pr.update(state="merged", merge_sha=pr["head_sha"])
    assert extra in cli("next", "agg")
    assert get(extra)["phase"] == "planned" and not get(extra)["pr_number"]


def test_merge_blocks_unpublished_local_tip(cli, offline_git, existing):
    pr, key, _ = existing
    cli("adopt", key, 1, 7, pr["head_sha"])
    child = approve(cli, "t2c", "--file", "split.md", "--needs", key)
    root = offline_git
    repo.git(root, "push", str(root.parent / "origin.git"), "HEAD:main")
    repo.git(root, "commit", "--allow-empty", "-m", "not pushed")
    pr.update(state="merged", merge_sha=pr["head_sha"])
    cli("preview", "agg", error="unpublished")
    repo.git(root, "checkout", "main")
    cli("next", "agg", error="unpublished")
    cli("start", child, 1, error="unpublished")
    assert get(key)["phase"] == "in_review"
    assert repo.snapshot(root).branch == "main"


def test_daily_flow(cli, offline_git, monkeypatch):
    root = offline_git
    source = root.parent / "source"
    folder = source / "plans/agg"
    folder.mkdir(parents=True)
    summary = folder / "__tldr.md"
    summary.write_text("# Summary\n## Status\n")
    plan = folder / "split.md"
    plan.write_text("Part 3: T2b → T2c; retain parent checks")
    monkeypatch.setattr(plans, "resolve_link", lambda *args: folder)
    monkeypatch.setattr(plans, "sync", lambda *args: ["pending"])
    cli(
        "register",
        "agg",
        root,
        "org/agg",
        "--source",
        source,
        "--item",
        "plans/agg",
    )
    b = approve(cli, "t2b", "--file", plan.name)
    c = approve(cli, "t2c", "--file", plan.name, "--needs", b)
    token = start(cli, b)
    (root / "tracked").write_text("T2b")
    assert f"plan={shlex.quote(str(plan))}" in done(cli, b, token)
    repo.git(root, "commit", "-am", "manual T2b")
    state = repo.snapshot(root)
    pr = dict(
        repo="org/agg",
        head_repo="org/agg",
        branch="t2b",
        base="main",
        number=10,
        state="open",
        head_sha=state.head,
        author_id=42,
        created_at=store.now(),
        merge_sha=None,
    )
    monkeypatch.setattr(github, "candidates", lambda *args: [pr])
    monkeypatch.setattr(github, "pull", lambda *args: pr.copy())
    monkeypatch.setattr(
        github, "feedback", lambda *args: [{"kind": "inline", "url": "review"}]
    )
    out = cli("next", "agg", error="explicitly bind")
    assert "unbound candidate" in out
    pr["created_at"] = "2000-01-01T00:00:00Z"
    args = b, get(b)["revision"], 10, state.head
    cli("adopt", *args, error="never-started")
    cli("bind", *args, error="publication time")
    pr["created_at"] = store.now()
    cli("bind", b, get(b)["revision"], 10, state.head)
    assert get(b)["phase"] == "in_review"
    assert "inline review" in cli("next", "agg")
    cli("start", c, 1, error="not the unique")
    token = start(cli, b, "--fix")
    (root / "tracked").write_text("fix")
    done(cli, b, token)
    assert get(b)["pr_state"] == "open"
    assert "local_done" in cli("next", "agg")
    repo.git(root, "commit", "-am", "manual fix")
    state = repo.snapshot(root)
    pr["head_sha"] = state.head
    cli("bind", b, get(b)["revision"], 10, state.head)
    pr.update(state="closed")
    assert "closed" in cli("next", "agg")
    pr.update(state="merged", merge_sha=state.head)
    cli("next", "agg", error="not proven")
    origin = root.parent / "origin.git"
    repo.git(root, "push", str(origin), "HEAD:refs/heads/main")
    db_before = store.profile().read_bytes()
    refs = repo.git(root, "show-ref")
    index = (root / ".git/index").read_bytes()
    content = summary.read_bytes()
    assert c in cli("preview", "agg")
    assert store.profile().read_bytes() == db_before
    assert repo.git(root, "show-ref") == refs
    assert (root / ".git/index").read_bytes() == index
    assert repo.snapshot(root) == state and summary.read_bytes() == content
    assert c in cli("next", "agg")
    assert get(b)["phase"] == "merged"
    assert "parent tests" in get(c)["scope"]
    start(cli, c)
    assert repo.snapshot(root).branch == "t2c"
    assert get(c)["base_sha"] == pr["merge_sha"]
    with closing(store.connect(readonly=True)) as db:
        events = db.execute("SELECT phase,line FROM milestones").fetchall()
        assert [e[0] for e in events] == ["local_done", "in_review", "merged"]
        assert all("private" not in e[1] for e in events)
        mode = db.execute("SELECT mode FROM pr_tracking").fetchone()[0]
        assert mode == "active"
