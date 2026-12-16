#!/usr/bin/env python3
"""Pick the review-ensemble tier (lite, mid, high, delta) for a branch.

Prints shell assignments for ``eval``:

- ``MODE``: ``lite``, ``mid``, ``high``, ``delta``, or ``none`` (nothing
  changed since the last review of this branch).
- ``SEATS``: the seat set to launch, ``lite``, ``mid``, or ``high``. Equal to
  ``MODE`` except in ``delta``, which runs ``lite`` seats, or ``mid`` seats
  when the delta is large or sensitive.
- ``OPUS_EFFORT``: ``medium`` or ``high`` for the Opus lead seat (only used
  when ``SEATS=high``), with ``OPUS_REASON``.
- ``SENSITIVE``: ``1`` when the reviewed range touches a sensitive path.
- ``MODE_REASON``, ``PREV_RUN``, ``PREV_SHA``.
"""

from __future__ import annotations

import argparse
import re
import shlex
import subprocess
import sys
from pathlib import Path

TIERS = ("lite", "mid", "high")
OVERRIDES = (*TIERS, "delta")
LITE_MAX_LINES = 150
MID_MAX_LINES = 600
VERY_LARGE_LINES = 1500
WIDE_FILES = 25
WIDE_DIRS = 3
RISKY_HITS = 3
RISKY_NOTE = "touches concurrency/transaction/migration/cache code"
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
# Concurrency, transactions, migrations, caching: the bug classes where a
# deeper Opus pass pays off. Matched against changed lines and paths;
# letters only as boundaries, so ``run_in_transaction`` matches and
# ``block`` does not.
RISKY_PATTERN = re.compile(
    r"(?<![a-z])(dead)?(lock(s|ed|ing)?|mutex|semaphore|thread(s|ing)?|"
    r"atomic|concurren[a-z]*|race|transaction(s|al)?|rollback|"
    r"migrat[a-z]*|cache[sd]?|caching|invalidat[a-z]*|retry|retries|"
    r"idempoten[a-z]*)(?![a-z])",
    re.IGNORECASE,
)
PROSE_SUFFIXES = {".md", ".mdx", ".markdown", ".rst", ".txt", ".adoc"}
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


def is_prose(path: str) -> bool:
    """Docs and prompts: reviewed, but they never size the tier."""
    return Path(path).suffix.lower() in PROSE_SUFFIXES


def is_sensitive(path: str) -> bool:
    if is_prose(path):
        return False
    return any(p.search(path) for p in SENSITIVE_PATTERNS)


def is_lockfile(path: str) -> bool:
    return Path(path).name in LOCKFILES


def is_light(path: str) -> bool:
    """Files whose lines do not count toward the tier or the Opus signals."""
    return is_lockfile(path) or is_prose(path)


def diff_stats(repo: Path, rev: str) -> tuple[list[str], int]:
    """Files and changed line count from ``rev`` to the working tree."""
    out = git(repo, "diff", "--numstat", "--no-renames", rev).stdout
    files: list[str] = []
    lines = 0
    for row in out.splitlines():
        added, deleted, path = row.split("\t", 2)
        files.append(path)
        # A whole-file deletion needs a caller check, not a line-by-line
        # read: keep the path, but do not let its size pick the tier.
        removed = added == "0" and not (repo / path).exists()
        if not is_light(path) and added != "-" and not removed:
            lines += int(added) + int(deleted)
    untracked = git(repo, "ls-files", "--others", "--exclude-standard").stdout
    for path in untracked.splitlines():
        files.append(path)
        if not is_light(path):
            try:
                lines += (repo / path).read_bytes().count(b"\n")
            except OSError:
                pass
    return files, lines


def risky_hits(repo: Path, rev: str, files: list[str]) -> int:
    """Changed lines and paths that mention concurrency, transactions,
    migrations, or caching. Lockfiles and prose files are skipped."""
    hits = sum(1 for f in files if not is_light(f) and RISKY_PATTERN.search(f))
    out = git(repo, "diff", "-U0", "--no-renames", rev, check=False).stdout
    skip = False
    for line in out.splitlines():
        if line.startswith("diff --git"):
            skip = is_light(line.rsplit(" ", 1)[-1])
            continue
        if skip or line.startswith(("+++", "---")):
            continue
        if line[:1] in "+-" and RISKY_PATTERN.search(line):
            hits += 1
    return hits


def find_previous_run(runs_dir: Path) -> Path | None:
    """Latest completed branch-mode run in ``runs_dir``. Runs marked
    ``pinned_base`` (an explicit ``base=``) reviewed only part of the branch,
    so a delta from them would skip the rest; they are never used."""
    if not runs_dir.is_dir():
        return None
    for run in sorted(runs_dir.iterdir(), reverse=True):
        needed = ("report.md", "merged.json", "head_sha", "diff_mode")
        if not all((run / name).is_file() for name in needed):
            continue
        if (run / "pinned_base").exists():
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


def tier_for(lines: int, sensitive: bool) -> str:
    if sensitive:
        return "mid" if lines <= MID_MAX_LINES else "high"
    if lines < LITE_MAX_LINES:
        return "lite"
    if lines <= MID_MAX_LINES:
        return "mid"
    return "high"


def choose_mode(
    override: str | None,
    *,
    prev_sha: str | None,
    relation: str | None,
    full_files: list[str],
    full_lines: int,
    delta_files: list[str],
    delta_lines: int = 0,
    full_risky: int = 0,
    delta_risky: int = 0,
) -> tuple[str, str, str]:
    """Return ``(mode, seats, reason)``. ``relation`` is None without a
    previous run. ``*_risky`` counts changed lines and paths about locks,
    threads, transactions, migrations, caching, or retries: a small diff
    with that many hits gets ``mid`` seats instead of one ``lite`` seat."""
    short = (prev_sha or "")[:7]
    full_sensitive = [f for f in full_files if is_sensitive(f)]
    if override in TIERS:
        return override, override, "requested"

    note = ""
    second_round = relation == "ancestor"
    if override == "delta":
        if relation in ("ancestor", "diverged"):
            second_round = True
        else:
            note = "delta requested but no usable previous run; "

    if second_round:
        if not delta_files:
            return (
                "none",
                "none",
                f"nothing changed since the review at {short}",
            )
        sens = [f for f in delta_files if is_sensitive(f)]
        reason = f"second round, changes since the review at {short}"
        if sens:
            return "delta", "mid", f"{reason}; touches {summarize(sens)}"
        if delta_lines > MID_MAX_LINES:
            return "delta", "mid", f"{reason}; {delta_lines} changed lines"
        if delta_risky >= RISKY_HITS:
            return "delta", "mid", f"{reason}; {RISKY_NOTE}"
        return "delta", "lite", reason

    tier = tier_for(full_lines, bool(full_sensitive))
    if full_sensitive:
        reason = f"touches {summarize(full_sensitive)}, {full_lines} lines"
    elif relation == "diverged":
        reason = (
            f"branch was rewritten since the review at {short}, "
            f"{full_lines} changed lines"
        )
    else:
        reason = f"{full_lines} changed lines"
    if tier == "lite" and full_risky >= RISKY_HITS:
        tier, reason = "mid", f"{reason}; {RISKY_NOTE}"
    return tier, tier, note + reason


def opus_effort(
    override: str | None,
    *,
    lines: int,
    files: list[str],
    hits: int,
) -> tuple[str, str]:
    """Opus runs at ``high`` only when asked or when at least two
    very-high-complexity signals hold."""
    if override in ("medium", "high"):
        return override, "requested"
    files = [f for f in files if not is_prose(f)]
    dirs = {f.split("/", 1)[0] for f in files if "/" in f}
    signals = []
    if lines > VERY_LARGE_LINES:
        signals.append(f"{lines} lines")
    if len(files) > WIDE_FILES and len(dirs) >= WIDE_DIRS:
        signals.append(f"{len(files)} files in {len(dirs)} dirs")
    if hits >= RISKY_HITS:
        signals.append("concurrency/transaction/migration/cache code")
    sensitive = [f for f in files if is_sensitive(f)]
    if sensitive:
        signals.append("sensitive paths")
    if len(signals) >= 2:
        return "high", "very high complexity: " + ", ".join(signals)
    return "medium", "default"


def select(
    repo: Path,
    runs_dir: Path,
    base: str,
    diff_mode: str,
    override: str | None,
    opus: str | None = None,
    no_delta: bool = False,
) -> dict[str, str]:
    """``no_delta`` ignores earlier runs: the caller fixed the base itself
    (``base=``), so a second-round delta would review the wrong range."""
    rev = base if diff_mode == "branch" else "HEAD"
    full_files, full_lines = diff_stats(repo, rev)
    use_runs = diff_mode == "branch" and not no_delta
    prev = find_previous_run(runs_dir) if use_runs else None
    prev_sha = (prev / "head_sha").read_text().strip() if prev else None
    relation = prev_relation(repo, prev_sha) if prev_sha else None
    delta_files: list[str] = []
    delta_lines = 0
    delta_risky = 0
    if relation in ("ancestor", "diverged"):
        delta_files, delta_lines = diff_stats(repo, prev_sha)
        delta_risky = risky_hits(repo, prev_sha, delta_files)
    full_risky = risky_hits(repo, rev, full_files)
    mode, seats, reason = choose_mode(
        override,
        prev_sha=prev_sha,
        relation=relation,
        full_files=full_files,
        full_lines=full_lines,
        delta_files=delta_files,
        delta_lines=delta_lines,
        full_risky=full_risky,
        delta_risky=delta_risky,
    )
    use_prev = mode in ("delta", "none")
    files = delta_files if mode == "delta" else full_files
    lines = delta_lines if mode == "delta" else full_lines
    effort, effort_reason = "medium", "not seated"
    if seats == "high":
        hits = delta_risky if mode == "delta" else full_risky
        effort, effort_reason = opus_effort(
            opus, lines=lines, files=files, hits=hits
        )
    return {
        "MODE": mode,
        "SEATS": seats,
        "MODE_REASON": reason,
        "OPUS_EFFORT": effort,
        "OPUS_REASON": effort_reason,
        "SENSITIVE": "1" if any(is_sensitive(f) for f in files) else "0",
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
    parser.add_argument("--override", choices=OVERRIDES)
    parser.add_argument("--opus", choices=("medium", "high"))
    parser.add_argument(
        "--no-delta",
        action="store_true",
        help="Ignore earlier runs (explicit base=); never select delta",
    )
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
            args.opus,
            args.no_delta,
        )
    except subprocess.CalledProcessError as exc:
        sys.stderr.write(f"select_error: {exc.stderr.strip() or exc}\n")
        return 2
    for key, value in out.items():
        sys.stdout.write(f"{key}={shlex.quote(value)}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
