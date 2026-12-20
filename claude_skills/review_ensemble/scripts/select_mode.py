#!/usr/bin/env python3
"""Pick the review-ensemble tier (lite, mid, high, delta) for a branch.

The base tier comes from a complexity score, not from the changed-line
count: complexity added (new decision points), blast radius (files outside
the diff that reference the changed symbols), changed signatures and
contract files, a missing test change, risky code, and earlier ``high``
findings on the same files. Size still counts, but capped, and renames and
whitespace-only changes are not counted. See ``complexity``.

Prints shell assignments for ``eval``:

- ``MODE``: ``lite``, ``mid``, ``high``, ``delta``, or ``none`` (nothing
  changed since the last review of this branch).
- ``SEATS``: the seat set to launch, ``lite``, ``mid``, or ``high``. Equal to
  ``MODE`` except in ``delta``, which runs ``lite`` seats, or ``mid`` seats
  when the delta is large or sensitive.
- ``OPUS_EFFORT``: ``medium`` or ``high`` for the Opus lead seat (only used
  when ``SEATS=high``), with ``OPUS_REASON``.
- ``SENSITIVE``: ``1`` when the reviewed range touches a sensitive path.
- ``SCORE``: the complexity score of the reviewed range (the delta in
  ``delta`` mode).
- ``MODE_REASON``, ``PREV_RUN``, ``PREV_SHA``.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

TIERS = ("lite", "mid", "high")
OVERRIDES = (*TIERS, "delta")
# Complexity score cut-offs: up to LITE_MAX_SCORE is lite, up to
# MID_MAX_SCORE is mid, above is high. Points per signal are in
# ``complexity``.
LITE_MAX_SCORE = 4
MID_MAX_SCORE = 10
LINES_PER_POINT = 50
MAX_SIZE_POINTS = 6
MAX_BRANCH_POINTS = 8
FAN_IN_POINTS = ((25, 7), (10, 4), (3, 2))
SIGNATURE_POINTS = 3
MAX_SIGNATURE_POINTS = 6
CONTRACT_POINTS = 3
RISKY_POINTS = 3
UNTESTED_POINTS = 2
UNTESTED_MIN_LINES = 20
HISTORY_POINTS = 2
MAX_HISTORY_POINTS = 4
MAX_SYMBOLS = 30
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
# Decision points: each one is a new path through the code to review.
BRANCH_PATTERN = re.compile(
    r"(?<![\w$])(if|elif|for|foreach|while|case|catch|except|when|match|"
    r"guard|unless|until)(?![\w$])|&&|\|\|"
)
COMMENT_PREFIXES = ("#", "//", "/*", "*", "--", ";", "<!--")
STRING_PATTERN = re.compile(
    r"(\"[^\"\\\n]*(?:\\.[^\"\\\n]*)*\"" r"|'[^'\\\n]*(?:\\.[^'\\\n]*)*')"
)
DOC_QUOTES = ('"""', "'''")
# A definition line, in most languages: the name is group 1.
DEF_PATTERN = re.compile(
    r"^\s*(?:@\w+\s+)?(?:export\s+)?(?:default\s+)?"
    r"(?:(?:public|private|protected|internal|static|async|final|abstract|"
    r"override|virtual|pub(?:\([^)]*\))?|unsafe|extern|inline)\s+)*"
    r"(?:def|function\*?|func|fn|class|interface|struct|enum|trait|module)"
    r"\s+(?:\([^)]*\)\s*)?([A-Za-z_$][\w$]*)"
    r"|^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*"
    r"(?:async\s*)?(?:\(|function\b|[A-Za-z_$][\w$]*\s*=>)"
)
# Names too common to say anything about callers.
COMMON_SYMBOLS = {
    "main",
    "init",
    "__init__",
    "setup",
    "teardown",
    "run",
    "test",
    "self",
    "this",
    "data",
    "value",
    "result",
    "config",
    "default",
    "index",
    "props",
    "render",
    "handler",
    "callback",
    "options",
    "args",
    "kwargs",
    "name",
}
# Interface files: a change here reaches consumers outside the repo.
CONTRACT_PATTERN = re.compile(
    r"\.(proto|graphql|gql|avsc|thrift)$"
    r"|(^|/)(openapi|swagger)[^/]*\.(ya?ml|json)$"
    r"|(^|/)schemas?(/|\.)|\.d\.ts$|(^|/)api/|(^|/)__init__\.py$"
    r"|(^|/)(pyproject\.toml|package\.json|setup\.cfg|setup\.py|go\.mod|"
    r"Cargo\.toml)$",
    re.IGNORECASE,
)
TEST_PATTERN = re.compile(
    r"(^|/)(tests?|spec|specs|__tests__|testing)/|(^|/)test_[^/]*$"
    r"|_test\.[a-z]+$|\.(test|spec)\.[a-z]+$|Tests?\.[a-z]+$"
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


def code_part(text: str, in_doc: bool) -> tuple[str, bool]:
    """The code on one line, without comments, string literals and
    docstring bodies, so English words like "for" and "if" in prose do not
    count as decision points. ``in_doc`` carries an open triple-quoted
    string from line to line."""
    stripped = text.strip()
    quotes = sum(stripped.count(q) for q in DOC_QUOTES)
    if in_doc:
        return "", quotes % 2 == 0
    if quotes % 2 == 1:
        return "", True
    if quotes or stripped.startswith(COMMENT_PREFIXES):
        return "", False
    return STRING_PATTERN.sub("", text), False


def is_test(path: str) -> bool:
    return bool(TEST_PATTERN.search(path))


def is_contract(path: str) -> bool:
    return not is_prose(path) and bool(CONTRACT_PATTERN.search(path))


def def_name(line: str) -> str | None:
    match = DEF_PATTERN.match(line)
    if not match:
        return None
    return match.group(1) or match.group(2)


@dataclass
class Complexity:
    """A score and the signals behind it, for ``MODE_REASON``."""

    score: int = 0
    signals: list[str] = field(default_factory=list)

    def reason(self) -> str:
        detail = ", ".join(self.signals) or "trivial change"
        return f"complexity {self.score} ({detail})"


@dataclass
class _Scan:
    lines: float = 0
    logic_lines: int = 0
    tests_changed: bool = False
    branches_added: int = 0
    branches_removed: int = 0
    symbols: set[str] = field(default_factory=set)
    signatures: set[str] = field(default_factory=set)
    files: set[str] = field(default_factory=set)
    contracts: list[str] = field(default_factory=list)


def _new_path(raw: str) -> str:
    """``a => b`` and ``dir/{a => b}/f`` rename forms to the new path."""
    if "{" in raw and " => " in raw:
        pre, rest = raw.split("{", 1)
        mid, post = rest.split("}", 1)
        return (pre + mid.split(" => ", 1)[1] + post).replace("//", "/")
    if " => " in raw:
        return raw.split(" => ", 1)[1]
    return raw


def _scan(repo: Path, rev: str) -> _Scan:
    """One pass over the diff with renames detected and whitespace ignored,
    so moved files and reformatting do not count as change."""
    scan = _Scan()
    numstat = git(repo, "diff", "--numstat", "-M", "-w", rev).stdout
    for row in numstat.splitlines():
        added, deleted, raw = row.split("\t", 2)
        path = _new_path(raw)
        scan.files.add(path)
        if is_light(path) or added == "-":
            continue
        if added == "0" and not (repo / path).exists():
            continue
        count = int(added) + int(deleted)
        if is_test(path):
            scan.tests_changed = True
            scan.lines += count / 2
        else:
            scan.lines += count
            scan.logic_lines += count
        if is_contract(path):
            scan.contracts.append(path)
    patch = git(repo, "diff", "-U0", "-M", "-w", rev, check=False).stdout
    path, code, header = "", False, False
    doc = {"+": False, "-": False}
    for line in patch.splitlines():
        if line.startswith("diff --git"):
            header, code = True, False
            doc = {"+": False, "-": False}
            continue
        if header and line.startswith("+++ "):
            path = line[4:].removeprefix("b/")
            code = not (is_light(path) or is_test(path) or path == "/dev/null")
            continue
        if line.startswith("@@"):
            header = False
        if header or not code:
            continue
        if line.startswith("@@"):
            name = def_name(line.split("@@", 2)[-1])
            if name:
                scan.symbols.add(name)
            continue
        sign, text = line[:1], line[1:]
        if sign not in "+-" or not text.strip():
            continue
        name = def_name(text)
        if name:
            scan.symbols.add(name)
            if sign == "-":
                scan.signatures.add(name)
        text, doc[sign] = code_part(text, doc[sign])
        hits = len(BRANCH_PATTERN.findall(text))
        if sign == "+":
            scan.branches_added += hits
        else:
            scan.branches_removed += hits
    untracked = git(repo, "ls-files", "--others", "--exclude-standard").stdout
    for path in untracked.splitlines():
        scan.files.add(path)
        if is_light(path):
            continue
        try:
            text = (repo / path).read_text(errors="replace")
        except OSError:
            continue
        rows = text.splitlines()
        if is_test(path):
            scan.tests_changed = True
            scan.lines += len(rows) / 2
            continue
        scan.lines += len(rows)
        scan.logic_lines += len(rows)
        if is_contract(path):
            scan.contracts.append(path)
        in_doc = False
        for row in rows:
            code_text, in_doc = code_part(row, in_doc)
            scan.branches_added += len(BRANCH_PATTERN.findall(code_text))
            name = def_name(row)
            if name:
                scan.symbols.add(name)
    return scan


def _referencing_files(
    repo: Path, names: list[str], exclude: set[str]
) -> set[str]:
    """Tracked code files outside ``exclude`` that mention any of
    ``names`` as a whole word."""
    if not names:
        return set()
    args = ["grep", "-l", "-w", "-F"]
    for name in names:
        args += ["-e", name]
    out = git(repo, *args, check=False).stdout
    return {f for f in out.splitlines() if f not in exclude and not is_light(f)}


def _keep_symbol(name: str) -> bool:
    return len(name) >= 4 and name.lower() not in COMMON_SYMBOLS


def past_high_files(history_root: Path | None, skip: Path | None) -> set[str]:
    """Files with a ``high`` finding in an earlier review of any branch,
    read from ``merged.json`` under ``history_root`` (the
    ``review-ensemble`` runs directory). ``skip`` is this branch's runs,
    whose findings the delta rechecks anyway."""
    found: set[str] = set()
    if not history_root or not history_root.is_dir():
        return found
    for merged in history_root.glob("*/*/merged.json"):
        if skip and merged.parent.parent == skip:
            continue
        try:
            rows = json.loads(merged.read_text()).get("rows", [])
        except (OSError, ValueError, AttributeError):
            continue
        for row in rows:
            if isinstance(row, dict) and row.get("severity") == "high":
                if isinstance(row.get("file"), str):
                    found.add(row["file"])
    return found


def complexity(
    repo: Path,
    rev: str,
    *,
    risky: int = 0,
    history: set[str] | None = None,
) -> Complexity:
    """Score the change from ``rev`` to the working tree.

    Points per signal:

    - changed lines (renames and whitespace excluded, tests at half):
      1 per 50, at most 6
    - decision points added (if, for, while, case, catch, &&, ...):
      1 per 2, at most 8
    - files outside the diff that reference a changed symbol:
      3+ gives 2, 10+ gives 4, 25+ gives 7
    - a changed or removed definition that other files call: 3 each,
      at most 6
    - a contract file (schema, API, package manifest, ``__init__``): 3
    - 3+ risky hits (locks, transactions, migrations, caches, retries): 3
    - 20+ logic lines and no test file changed: 2
    - a file with a ``high`` finding in an earlier review: 2 each, at
      most 4
    """
    scan = _scan(repo, rev)
    result = Complexity()

    def add(points: int, signal: str) -> None:
        if points > 0:
            result.score += points
            result.signals.append(signal)

    lines = int(scan.lines)
    add(min(MAX_SIZE_POINTS, lines // LINES_PER_POINT), f"{lines} lines")
    branches = max(
        scan.branches_added - scan.branches_removed, scan.branches_added // 3
    )
    add(
        min(MAX_BRANCH_POINTS, branches // 2),
        f"{branches} decision points added",
    )
    symbols = sorted(n for n in scan.symbols if _keep_symbol(n))[:MAX_SYMBOLS]
    callers = _referencing_files(repo, symbols, scan.files)
    fan_in = next((p for n, p in FAN_IN_POINTS if len(callers) >= n), 0)
    add(fan_in, f"{len(callers)} files reference the changed code")
    changed_sigs = [
        n
        for n in sorted(scan.signatures)
        if _keep_symbol(n) and _referencing_files(repo, [n], scan.files)
    ]
    add(
        min(MAX_SIGNATURE_POINTS, SIGNATURE_POINTS * len(changed_sigs)),
        f"signature changed: {summarize(changed_sigs)}" if changed_sigs else "",
    )
    if scan.contracts:
        add(CONTRACT_POINTS, f"contract file {summarize(scan.contracts)}")
    if risky >= RISKY_HITS:
        add(RISKY_POINTS, RISKY_NOTE)
    if scan.logic_lines >= UNTESTED_MIN_LINES and not scan.tests_changed:
        add(UNTESTED_POINTS, "no test file changed")
    hot = sorted(f for f in scan.files if history and f in history)
    add(
        min(MAX_HISTORY_POINTS, HISTORY_POINTS * len(hot)),
        f"earlier high findings in {summarize(hot)}" if hot else "",
    )
    return result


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


def tier_for(score: int, sensitive: bool) -> str:
    if score > MID_MAX_SCORE:
        return "high"
    if sensitive or score > LITE_MAX_SCORE:
        return "mid"
    return "lite"


def choose_mode(
    override: str | None,
    *,
    prev_sha: str | None,
    relation: str | None,
    full_files: list[str],
    full: Complexity,
    delta_files: list[str],
    delta: Complexity | None = None,
    full_risky: int = 0,
    delta_risky: int = 0,
) -> tuple[str, str, str]:
    """Return ``(mode, seats, reason)``. ``relation`` is None without a
    previous run. ``full`` and ``delta`` are the complexity scores of the
    whole branch and of the changes since the previous review. ``*_risky``
    counts changed lines and paths about locks, threads, transactions,
    migrations, caching, or retries: a lite diff with that many hits gets
    ``mid`` seats instead of one ``lite`` seat."""
    delta = delta or Complexity()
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
        if delta.score > LITE_MAX_SCORE:
            return "delta", "mid", f"{reason}; {delta.reason()}"
        if delta_risky >= RISKY_HITS:
            return "delta", "mid", f"{reason}; {RISKY_NOTE}"
        return "delta", "lite", reason

    tier = tier_for(full.score, bool(full_sensitive))
    if full_sensitive:
        reason = f"touches {summarize(full_sensitive)}, {full.reason()}"
    elif relation == "diverged":
        reason = (
            f"branch was rewritten since the review at {short}, "
            f"{full.reason()}"
        )
    else:
        reason = full.reason()
    if tier == "lite" and full_risky >= RISKY_HITS:
        tier, reason = "mid", f"{reason}; lifted to mid: {RISKY_NOTE}"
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
    history_root = runs_dir.parent
    history = past_high_files(history_root, runs_dir)
    delta_files: list[str] = []
    delta_lines = 0
    delta_risky = 0
    delta = Complexity()
    if relation in ("ancestor", "diverged"):
        delta_files, delta_lines = diff_stats(repo, prev_sha)
        delta_risky = risky_hits(repo, prev_sha, delta_files)
        delta = complexity(repo, prev_sha, risky=delta_risky, history=history)
    full_risky = risky_hits(repo, rev, full_files)
    full = complexity(repo, rev, risky=full_risky, history=history)
    mode, seats, reason = choose_mode(
        override,
        prev_sha=prev_sha,
        relation=relation,
        full_files=full_files,
        full=full,
        delta_files=delta_files,
        delta=delta,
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
        "SCORE": str(delta.score if mode == "delta" else full.score),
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
