"""Exercise installed entry points, not Python mocks of their interfaces."""

import json
import shlex
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
import repo
import store


@pytest.fixture
def installed(offline_git, monkeypatch):
    home = offline_git.parent
    assert Path.home().resolve() == home
    source = Path(__file__).resolve().parents[2]
    skills = home / ".cursor/skills"
    skills.mkdir(parents=True)
    runtime = store.profile().parent / "runtime"
    runtime.mkdir(parents=True)
    (runtime / "python3").symlink_to(sys.executable)
    for name in ("workday", "memo"):
        shutil.copytree(
            source / name,
            runtime / name,
            ignore=shutil.ignore_patterns("tests", "__pycache__"),
        )
        (skills / name).symlink_to(runtime / name)
    (skills / "backlog-link").symlink_to(source / "backlog_link")
    assert (skills / "memo/SKILL.md").is_file()

    # Git sees a github.com origin, but its SSH transport is local upload-pack.
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "ssh:file")
    monkeypatch.setenv("GIT_SSH_VARIANT", "ssh")
    local_ssh = """sh -c 'exec git upload-pack "$HOME/origin.git"'"""
    monkeypatch.setenv("GIT_SSH_COMMAND", local_ssh)
    gh = home / "fake gh"
    gh.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "path = sys.argv[-1].split('?')[0]\n"
        "print(json.dumps(json.loads(os.environ['RESPONSES'])[path]))\n"
    )
    gh.chmod(0o700)
    monkeypatch.setenv("WORKDAY_GH", str(gh))
    responses = {
        "/user": {"id": 42},
        "/repos/org/agg": {"full_name": "org/agg", "default_branch": "main"},
    }

    def run(*args, script="workday/scripts/workday.py", text=""):
        monkeypatch.setenv("RESPONSES", json.dumps(responses))
        return subprocess.check_output(
            [runtime / "python3", "-B", skills / script, *args],
            input=text,
            text=True,
            cwd=offline_git,
        )

    return run, responses


def test_installed_workflow(installed, offline_git):
    run, responses = installed
    root = offline_git
    backlog = root.parent / "my backlog"
    folder = backlog / "plans/catalog"
    folder.mkdir(parents=True)
    repo.git(backlog, "init")
    summary = folder / "__tldr.md"
    summary.write_text("# Catalog\n## Status\n")
    plan = folder / "part3.md"
    plan.write_text("T2b writer → T2c golden files")
    link = "backlog-link/scripts/backlog_link.py"
    run("init", backlog, "--name", "ps", script=link)
    run("link", "plans/catalog", script=link)
    run("setup-github")
    run("register", "agg", root, "org/agg", "--item", "plans/catalog")
    event = {"hook_event_name": "stop", "workspace_roots": [str(root)]}
    hook = run(script="workday/scripts/hooks.py", text=json.dumps(event))
    assert json.loads(hook) == {}
    assert json.loads(run("show", "agg").splitlines()[0])["activity_at"]
    run("memo", "--date", "2000-01-01", "--project", "agg", text="private")
    assert json.loads(run("due"))[0]["text"] == "private"

    def approve(label, scope, *needs):
        spec = ("agg", label.lower(), "--label", label, "--scope", scope)
        bundle = (*spec, "--file", plan.name, *needs)
        digest = json.loads(run("propose", *bundle))["digest"]
        return run("approve", *bundle, "--digest", digest).split()[1]

    def preview():
        paths = store.profile(), summary, root / ".git/index", root / "tracked"
        before = [p.read_bytes() for p in paths]
        refs = repo.git(root, "show-ref")
        result = run("preview", "agg")
        assert [p.read_bytes() for p in paths] == before
        assert repo.git(root, "show-ref") == refs
        return result

    key = approve("T2b", "writer")
    assert key in preview()
    token = run("start", key, "1").split()[1]
    (root / "tracked").write_text("writer")
    run("before-checks", key, token)
    repo.git(root, "diff", "--check")
    run("checked", key, token, "--checks", "git diff --check")
    out = run(
        "checkpoint", key, token, "--done", "--did=private", "--next=publish"
    )
    review = next(s for s in out.splitlines() if s.startswith("/review"))
    assert shlex.split(review) == ["/review-ensemble", f"plan={plan}"]
    assert "T2b: finished locally" in summary.read_text()

    repo.git(root, "commit", "-am", "manual publication")
    head = repo.snapshot(root).head
    name = {"full_name": "org/agg"}
    pr = {
        "number": 7,
        "user": {"id": 42},
        "head": {"repo": name, "ref": "t2b", "sha": head},
        "base": {"repo": name, "ref": "main"},
        "state": "open",
        "created_at": datetime.now(UTC).isoformat(),
        "merged_at": None,
    }
    api = "/repos/org/agg"
    responses[api + "/pulls"] = [[pr]]
    responses[api + "/pulls/7"] = pr
    responses[api + "/pulls/7/reviews"] = [[]]
    responses[api + "/pulls/7/comments"] = [[]]
    url = "https://github.com/org/agg/pull/7"
    comment = {"id": 1, "user": {"id": 9}, "html_url": url}
    responses[api + "/issues/7/comments"] = [[comment]]
    assert "unbound" in run("poll")
    revision = json.loads(run("show", "agg").splitlines()[-1])["revision"]
    run("bind", key, str(revision), "7", head)
    health = run("poll")
    assert "pending=0" in health and "active (open)" in health
    following = approve("T2c", "golden files", "--needs", key)
    assert f"conversation {url}" in preview()
    assert "in_review; wait" in run("next", "agg")

    repo.git(root, "push", str(root.parent / "origin.git"), "HEAD:main")
    pr.update(
        state="closed",
        merged_at=datetime.now(UTC).isoformat(),
        merge_commit_sha=head,
    )
    assert following in preview()
    assert following in run("next", "agg")
    assert summary.read_text().count("<!-- workday:") == 3
    assert "private" not in summary.read_text()
