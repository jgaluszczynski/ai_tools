#!/usr/bin/env python3
"""Pick the review-ensemble mode (full, delta, lite) for the current branch.

Prints ``MODE``, ``MODE_REASON``, ``PREV_RUN``, and ``PREV_SHA`` as shell
assignments for ``eval``. ``MODE=none`` means nothing changed since the last
review of this branch.
"""

from __future__ import annotations

import argparse
import re
import shlex
import subprocess
import sys
from pathlib import Path

MODES = ("full", "delta", "lite")
LITE_MAX_LINES = 150
SENSITIVE_PATTERNS = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"(^|/)\.github/(workflows|actions)/",
        r"(^|/)\.gitlab-ci\.ya?ml$",
        r"(^|/)\.circleci/",
        r"(^|/)Jenkinsfile",
        r"(^|/)azure-pipelines\.ya?ml$",
        r"(auth|oauth|login|security|crypto|secret|credential|permission|rbac)",
        r"(^|/)(certs?|keys?|ssl|tls)/",
        r"\.(pem|key|crt|cer|csr|p12|pfx|jks|keystore)$",
    )
)
LOCKFILES = {
    "poetry.lock",
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "Cargo.lock",
    "go.sum",
    "uv.lock",
    "Gemfile.lock",
    "composer.lock",
}


def git(
    repo: Path, *args: str, check: bool = True
) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=check,
    )


def is_sensitive(path: str) -> bool:
    return any(p.search(path) for p in SENSITIVE_PATTERNS)


def is_lockfile(path: str) -> bool:
    return Path(path).name in LOCKFILES


def diff_stats(repo: Path, rev: str) -> tuple[list[str], int]:
    """Files and changed line count from ``rev`` to the working tree."""
    out = git(repo, "diff", "--numstat", "--no-renames", rev).stdout
    files: list[str] = []
    lines = 0
    for row in out.splitlines():
        added, deleted, path = row.split("\t", 2)
        files.append(path)
        if not is_lockfile(path) and added != "-":
            lines += int(added) + int(deleted)
    untracked = git(repo, "ls-files", "--others", "--exclude-standard").stdout
    for path in untracked.splitlines():
        files.append(path)
        if not is_lockfile(path):
            try:
                lines += (repo / path).read_bytes().count(b"\n")
            except OSError:
                pass
    return files, lines


def find_previous_run(runs_dir: Path) -> Path | None:
    """Latest completed branch-mode run in ``runs_dir``."""
    if not runs_dir.is_dir():
        return None
    for run in sorted(runs_dir.iterdir(), reverse=True):
        needed = ("report.md", "merged.json", "head_sha", "diff_mode")
        if not all((run / name).is_file() for name in needed):
            continue
        if (run / "diff_mode").read_text().strip() == "branch":
            return run
    return None


def prev_relation(repo: Path, prev_sha: str) -> str:
    """``ancestor``, ``diverged`` (rebased or amended), or ``missing``."""
    code = git(
        repo, "merge-base", "--is-ancestor", prev_sha, "HEAD", check=False
    ).returncode
    return {0: "ancestor", 1: "diverged"}.get(code, "missing")


def summarize(paths: list[str]) -> str:
    more = f" and {len(paths) - 1} more" if len(paths) > 1 else ""
    return f"{paths[0]}{more}"


def choose_mode(
    override: str | None,
    *,
    prev_sha: str | None,
    relation: str | None,
    full_files: list[str],
    full_lines: int,
    delta_files: list[str],
) -> tuple[str, str]:
    """Return ``(mode, reason)``. ``relation`` is None when no previous run."""
    short = (prev_sha or "")[:7]
    if override == "full":
        return "full", "requested"
    if override == "lite":
        return "lite", "requested"
    if override == "delta":
        if relation in ("ancestor", "diverged"):
            return "delta", f"requested, changes since the review at {short}"
        return "full", "delta requested but no usable previous run"

    second_round = relation == "ancestor"
    files = delta_files if second_round else full_files
    sensitive = [f for f in files if is_sensitive(f)]
    if sensitive:
        return "full", f"touches {summarize(sensitive)}"
    if second_round:
        if not delta_files:
            return "none", f"nothing changed since the review at {short}"
        return "delta", f"second round, changes since the review at {short}"
    if full_lines < LITE_MAX_LINES:
        return "lite", f"{full_lines} changed lines"
    if relation == "diverged":
        return "full", f"branch was rewritten since the review at {short}"
    return "full", f"first review, {full_lines} changed lines"


def select(
    repo: Path,
    runs_dir: Path,
    base: str,
    diff_mode: str,
    override: str | None,
) -> dict[str, str]:
    full_files, full_lines = diff_stats(
        repo, base if diff_mode == "branch" else "HEAD"
    )
    prev = find_previous_run(runs_dir) if diff_mode == "branch" else None
    prev_sha = (prev / "head_sha").read_text().strip() if prev else None
    relation = prev_relation(repo, prev_sha) if prev_sha else None
    delta_files: list[str] = []
    if relation in ("ancestor", "diverged"):
        delta_files, _ = diff_stats(repo, prev_sha)
    mode, reason = choose_mode(
        override,
        prev_sha=prev_sha,
        relation=relation,
        full_files=full_files,
        full_lines=full_lines,
        delta_files=delta_files,
    )
    use_prev = mode in ("delta", "none")
    return {
        "MODE": mode,
        "MODE_REASON": reason,
        "PREV_RUN": str(prev) if use_prev and prev else "",
        "PREV_SHA": prev_sha if use_prev and prev_sha else "",
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".", help="Repository root")
    parser.add_argument("--runs-dir", required=True, help="This branch's runs")
    parser.add_argument("--base", required=True, help="Merge-base SHA")
    parser.add_argument(
        "--diff-mode", choices=("branch", "uncommitted"), default="branch"
    )
    parser.add_argument("--override", choices=MODES)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        out = select(
            Path(args.repo).resolve(),
            Path(args.runs_dir),
            args.base,
            args.diff_mode,
            args.override,
        )
    except subprocess.CalledProcessError as exc:
        sys.stderr.write(f"select_error: {exc.stderr.strip() or exc}\n")
        return 2
    for key, value in out.items():
        sys.stdout.write(f"{key}={shlex.quote(value)}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
