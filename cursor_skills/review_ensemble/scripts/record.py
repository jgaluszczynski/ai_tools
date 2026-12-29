#!/usr/bin/env python3
"""Save one run's reviewer outcomes outside the repository.

``record.py RUN_DIR`` writes one JSON file per run to
``$XDG_DATA_HOME/review-ensemble/runs/`` (default ``~/.local/share``):
which models reported each issue and what happened to it. No finding text
or code is stored. ``workday.py review-stats`` reads these files.

``group`` is ``pr`` for another author's pull request, ``local`` for the
user's own work reviewed without a PR link, ``own_pr`` for the user's own
PR reviewed with a link, and ``unknown`` when GitHub cannot be asked.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit


def records_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share"
    return Path(base) / "review-ensemble" / "runs"


def output(*command: str) -> str:
    return subprocess.run(
        command, capture_output=True, text=True, check=True, timeout=30
    ).stdout.strip()


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip() if path.is_file() else ""


def pr_url(run_dir: Path) -> str:
    """The URL line the skill writes into intent.md for a pull request."""
    lines = read(run_dir / "intent.md").splitlines()
    if len(lines) > 2 and lines[0].startswith("# "):
        if lines[2].startswith("https://") and "/pull/" in lines[2]:
            return lines[2]
    return ""


def group_of(url: str, linked: bool) -> str:
    if not url:
        return "unknown" if linked else "local"
    try:
        author = output(
            "gh", "pr", "view", url, "--json", "author", "-q", ".author.login"
        )
        host = urlsplit(url).netloc
        me = output("gh", "api", "--hostname", host, "user", "-q", ".login")
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    if author != me:
        return "pr"
    return "own_pr" if linked else "local"


def repo_name(run_dir: Path) -> str:
    """``owner/name`` of origin, else the directory holding ``.git``."""
    # RUN_DIR is <git dir>/review-ensemble/<branch>/<timestamp>.
    git_dir = run_dir.parents[2]
    try:
        url = output(
            "git", f"--git-dir={git_dir}", "remote", "get-url", "origin"
        )
    except (OSError, subprocess.SubprocessError):
        return git_dir.parent.name
    parts = url.removesuffix("/").removesuffix(".git")
    return "/".join(parts.replace(":", "/").split("/")[-2:])


def build_record(run_dir: Path) -> dict:
    coverage = json.loads(read(run_dir / "coverage.json"))
    issues = json.loads(read(run_dir / "issues.json"))
    seats = dict(
        line.split("=", 1)
        for line in read(run_dir / "seats").splitlines()
        if "=" in line
    )

    def models(names: list[str]) -> list[str]:
        # Bugbot and Security Review have no slug; tools is not a reviewer.
        return [seats.get(n, n) for n in names if n != "tools"]

    url = pr_url(run_dir)
    return {
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "repo": repo_name(run_dir),
        "branch": run_dir.parent.name,
        "run_dir": str(run_dir),
        "head_sha": read(run_dir / "head_sha"),
        "mode": read(run_dir / "mode"),
        "group": group_of(url, bool(read(run_dir / "pr_link"))),
        "pr_url": url or None,
        "validator": coverage.get("validator"),
        "models": models(coverage.get("reviewers") or []),
        "issues": [
            {
                "id": issue["id"],
                "models": models(issue["reviewers"]),
                "severity": issue["severity"],
                "category": issue["category"],
                "outcome": issue["outcome"],
            }
            for issue in issues
        ],
    }


def record(run_dir: Path) -> Path:
    """Write the run's file; running it again replaces the same file."""
    run_dir = run_dir.resolve()
    data = build_record(run_dir)
    name = "__".join((data["repo"], data["branch"], run_dir.name))
    path = records_dir() / f"{name.replace('/', '_')}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", help="Run directory of a merged run")
    args = parser.parse_args(argv)
    try:
        path = record(Path(args.run_dir))
    except (OSError, ValueError, KeyError) as exc:
        sys.stderr.write(f"record_error: {exc}\n")
        return 2
    print(f"recorded: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
