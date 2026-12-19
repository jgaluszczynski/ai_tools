"""Read github.com evidence without consulting or changing the active repo."""

import json
import os
import re
import sqlite3
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlencode

from repo import git


def _api(endpoint: str, *, pages=False):
    gh = os.environ.get("WORKDAY_GH", "gh")
    cmd = [gh, "api", "--hostname", "github.com", "--method", "GET"]
    if pages:
        cmd.extend(["--paginate", "--slurp"])
    try:
        result = subprocess.run(
            [*cmd, endpoint],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=True,
            timeout=45,
            env={
                **os.environ,
                "GH_PROMPT_DISABLED": "1",
                "GH_NO_UPDATE_NOTIFIER": "1",
                "GH_PAGER": "cat",
            },
        )
        data = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        raise RuntimeError(
            "GitHub unavailable; check gh auth and limits"
        ) from None
    if not pages and isinstance(data, dict):
        return data
    if pages and isinstance(data, list) and data:
        if all(isinstance(page, list) for page in data):
            rows = [item for page in data for item in page]
            if all(isinstance(row, dict) for row in rows):
                return rows
    raise RuntimeError("Incomplete GitHub response")


def _id(value) -> int:
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError("Missing GitHub ID")
    return value


def _repo(value) -> str:
    if (
        not isinstance(value, str)
        or not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", value)
        or value.split("/")[1] in (".", "..")
    ):
        raise ValueError("Expected GitHub owner/repo")
    return value.lower()


def _ref(value) -> str:
    if (
        not isinstance(value, str)
        or not value
        or any(c.isspace() for c in value)
    ):
        raise ValueError("Missing GitHub branch")
    return value


def _sha(value) -> str:
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{40}", value):
        raise ValueError("Missing GitHub commit SHA")
    return value


def _utc(value) -> datetime:
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is not None:
            return stamp.astimezone(UTC)
    except (TypeError, ValueError, OverflowError):
        pass
    raise ValueError("Missing UTC publication time")


def pin_viewer(db: sqlite3.Connection) -> int:
    viewer = _id(_api("/user").get("id"))
    db.execute("INSERT OR IGNORE INTO github_viewer VALUES (1, ?)", (viewer,))
    return _check_viewer(db, viewer)


def _check_viewer(db, viewer):
    saved = db.execute("SELECT viewer FROM github_viewer").fetchone()
    if not saved:
        raise RuntimeError("Set up the GitHub viewer first")
    if saved[0] != viewer:
        raise RuntimeError("GitHub account mismatch; check gh auth")
    return viewer


def verify_viewer(db: sqlite3.Connection) -> int:
    return _check_viewer(db, _id(_api("/user").get("id")))


def default_branch(repo: str) -> str:
    data = _api(f"/repos/{_repo(repo)}")
    if _repo(data.get("full_name")) != _repo(repo):
        raise ValueError("GitHub repository changed")
    return _ref(data.get("default_branch"))


def _pr(data: dict) -> dict:
    try:
        head, base = data["head"], data["base"]
        state = data["state"]
        if state not in ("open", "closed"):
            raise ValueError("Unknown GitHub PR state")
        # The list endpoint supplies merged_at, but not the merged boolean.
        if data["merged_at"] is not None:
            _utc(data["merged_at"])
            if state != "closed" or data.get("merged") is False:
                raise ValueError("Conflicting GitHub merge state")
            state = "merged"
        elif data.get("merged"):
            raise ValueError("Conflicting GitHub merge state")
        return {
            "number": _id(data["number"]),
            "repo": _repo(base["repo"]["full_name"]),
            "head_repo": _repo(head["repo"]["full_name"]),
            "branch": _ref(head["ref"]),
            "base": _ref(base["ref"]),
            "head_sha": _sha(head["sha"]),
            "state": state,
            "merge_sha": data.get("merge_commit_sha")
            if state == "merged"
            else None,
            "author_id": _id(data["user"]["id"]),
            "created_at": _utc(data["created_at"]).isoformat(),
        }
    except (KeyError, TypeError):
        raise ValueError("Incomplete GitHub PR") from None


def pull(repo: str, number: int) -> dict:
    pr = _pr(_api(f"/repos/{_repo(repo)}/pulls/{_id(number)}"))
    if pr["number"] != number or pr["repo"] != _repo(repo):
        raise ValueError("Unexpected GitHub PR")
    return pr


def verify_pr(pr, repo, branch, viewer_id, started_at, head_sha=None) -> None:
    if (
        pr["repo"] != _repo(repo)
        or pr["head_repo"] != _repo(repo)
        or pr["branch"] != branch
        or pr["author_id"] != _id(viewer_id)
        or _utc(pr["created_at"]) < _utc(started_at)
    ):
        raise ValueError("check PR repo, branch, author and publication time")
    if head_sha is not None and pr["head_sha"] != _sha(head_sha):
        raise ValueError(
            "PR head mismatch; inspect local commits and the full GitHub "
            "head SHA before binding"
        )


def candidates(repo, branch, viewer_id, started_at) -> list[dict]:
    repo = _repo(repo)
    _utc(started_at)
    _id(viewer_id)
    owner = repo.split("/")[0]
    query = urlencode(
        {"head": f"{owner}:{_ref(branch)}", "state": "all", "per_page": 100}
    )
    matches = {}
    for data in _api(f"/repos/{repo}/pulls?{query}", pages=True):
        pr = _pr(data)
        try:
            verify_pr(pr, repo, branch, viewer_id, started_at)
        except ValueError:
            continue
        if matches.setdefault(pr["number"], pr) != pr:
            raise RuntimeError("PR changed during GitHub pagination")
    return list(matches.values())


def verify_merge(
    pr, repo, default_branch, checkout: Path, default_sha: str
) -> None:
    if (
        pr["repo"] != _repo(repo)
        or pr["head_repo"] != _repo(repo)
        or pr["state"] != "merged"
        or pr["base"] != _ref(default_branch)
    ):
        raise ValueError("Need a verified merge into the live default branch")
    # A squash/rebase result may include none of the PR's original commits.
    try:
        git(
            checkout,
            "merge-base",
            "--is-ancestor",
            _sha(pr["merge_sha"]),
            _sha(default_sha),
        )
    except (RuntimeError, OSError, subprocess.SubprocessError):
        raise RuntimeError(
            "Merge not proven at default SHA; fetch and check history"
        ) from None


def feedback(repo, number, viewer_id, *, include_empty=False) -> list[dict]:
    """Polls also remember empty submitted reviews to ignore later edits."""
    root = f"/repos/{_repo(repo)}"
    number = _id(number)
    events = []
    for kind, endpoint in (
        ("review", f"pulls/{number}/reviews"),
        ("inline", f"pulls/{number}/comments"),
        ("conversation", f"issues/{number}/comments"),
    ):
        for row in _api(f"{root}/{endpoint}?per_page=100", pages=True):
            user = row.get("user")
            if not isinstance(user, dict):
                raise ValueError("Missing feedback author")
            if _id(user.get("id")) == viewer_id:
                continue
            event = {"kind": kind, "id": _id(row.get("id"))}
            if kind == "review":
                state = row.get("state")
                if state == "PENDING":
                    continue
                if state not in (
                    "APPROVED",
                    "CHANGES_REQUESTED",
                    "COMMENTED",
                    "DISMISSED",
                ) or not row.get("submitted_at"):
                    raise ValueError("Incomplete GitHub review")
                body = row.get("body")
                if "body" not in row or (
                    body is not None and not isinstance(body, str)
                ):
                    raise ValueError("Incomplete GitHub review body")
                if state != "CHANGES_REQUESTED" and not (body or "").strip():
                    if not include_empty:
                        continue
                    event["empty"] = True
            url = row.get("html_url")
            if not isinstance(url, str) or not url.startswith(
                "https://github.com/"
            ):
                raise ValueError("Invalid GitHub feedback link")
            events.append({**event, "url": url})
    return events
