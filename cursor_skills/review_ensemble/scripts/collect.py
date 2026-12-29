#!/usr/bin/env python3
"""Deterministic collection steps for review-ensemble.

``context RUN_DIR``: write ``instructions.md`` (repo rules in full plus an
index of repo skills) and ``ignore.md`` (standing review exclusions) from
the current directory, the repository root.

``previous RUN_DIR PREV_RUN``: write ``previous.json``, the items a delta
round must re-check: the previous run's rows plus its still-open items.

``comments RUN_DIR PR``: write ``pr_comments.json``, the comments already
posted on the pull request.

``findings RUN_DIR``: in lite and delta mode, where no normalizer runs,
turn the model reviewers' ``findings.<seat>.json`` files into
``normalized.json`` and ``candidates.json``, and record each reviewer's
answer on the previous items in ``previous.json``.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from merge import REQUIRED_CANDIDATE_KEYS, SEVERITIES

RULE_PATHS = (
    ".github/copilot-instructions.md",
    ".github/instructions",
    "AGENTS.md",
    "CLAUDE.md",
    ".cursor/rules",
    ".cursor/BUGBOT.md",
)
IGNORE_PATHS = (
    Path(".cursor/review-ignore.md"),
    Path.home() / ".cursor/review-ignore.md",
)
PREVIOUS_STATUSES = ("fixed", "partial", "not_fixed")


class CollectError(Exception):
    pass


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise CollectError(f"cannot read {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise CollectError(f"invalid JSON in {path}: {exc}") from exc


def write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def rule_files(repo: Path) -> list[Path]:
    files: list[Path] = []
    for rel in RULE_PATHS:
        path = repo / rel
        if path.is_file():
            files.append(path)
        elif path.is_dir():
            files.extend(
                p
                for p in sorted(path.rglob("*"))
                if p.is_file() and p.suffix in (".md", ".mdc")
            )
    return files


def frontmatter_field(text: str, key: str) -> str:
    """Value of ``key`` in YAML frontmatter, folding ``>-`` and ``|`` blocks."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return ""
    value: list[str] = []
    collecting = False
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if collecting:
            if line.startswith((" ", "\t")):
                value.append(line.strip())
                continue
            break
        if line.startswith(f"{key}:"):
            rest = line[len(key) + 1 :].strip()
            if rest in ("", ">", ">-", "|", "|-"):
                collecting = True
            else:
                return rest.strip("'\"")
    return " ".join(value)


def skill_files(repo: Path) -> list[str]:
    out = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "ls-files",
            "--cached",
            "--others",
            "--exclude-standard",
            "SKILL.md",
            "*/SKILL.md",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    # Most repos gitignore .cursor/, so read project skills from disk too.
    local = repo.glob(".cursor/skills/*/SKILL.md")
    found = {p.relative_to(repo).as_posix() for p in local}
    return sorted(found.union(out.splitlines()))


def build_instructions(repo: Path) -> str:
    parts = ["# Repo rules", ""]
    rules = rule_files(repo)
    if not rules:
        parts.append("None.")
    for path in rules:
        rel = path.relative_to(repo)
        body = path.read_text(encoding="utf-8").rstrip()
        parts.extend([f"## {rel}", "", body, ""])
    parts.extend(["", "# Repo skills", ""])
    skills = skill_files(repo)
    if not skills:
        parts.append("None.")
    for rel in skills:
        text = (repo / rel).read_text(encoding="utf-8")
        name = frontmatter_field(text, "name") or Path(rel).parent.name
        description = frontmatter_field(text, "description")
        parts.append(f"- `{rel}` ({name}): {description}")
    return "\n".join(parts).rstrip() + "\n"


def build_ignore(repo: Path, paths: tuple[Path, ...] = IGNORE_PATHS) -> str:
    parts: list[str] = []
    for path in paths:
        full = path if path.is_absolute() else repo / path
        if full.is_file():
            body = full.read_text(encoding="utf-8").strip()
            parts.extend([f"## {path}", "", body, ""])
    if not parts:
        return "No standing exclusions.\n"
    return "\n".join(parts).rstrip() + "\n"


def cmd_context(run_dir: Path, repo: Path) -> str:
    (run_dir / "instructions.md").write_text(
        build_instructions(repo), encoding="utf-8"
    )
    ignore = build_ignore(repo)
    (run_dir / "ignore.md").write_text(ignore, encoding="utf-8")
    exclusions = "none" if ignore.startswith("No ") else "loaded"
    return (
        f"context: {len(rule_files(repo))} rule files, "
        f"{len(skill_files(repo))} skills, exclusions {exclusions}"
    )


def cmd_previous(run_dir: Path, prev_run: Path) -> str:
    merged = load_json(prev_run / "merged.json")
    items: list[dict[str, Any]] = []
    for row in merged.get("rows") or []:
        items.append(
            {
                "severity": row["severity"],
                "file": row["file"],
                "lines": row["lines"],
                "finding": row["finding"],
                "fix": row["fix"],
                "origin": f"row {row['n']}",
            }
        )
    for item in merged.get("previous") or []:
        if item.get("status") != "fixed":
            carried = {k: item[k] for k in ("severity", "file", "lines")}
            carried["finding"] = item["finding"]
            carried["fix"] = item.get("fix", "")
            carried["origin"] = f"{item['label']}, still {item.get('status')}"
            items.append(carried)
    for number, item in enumerate(items, start=1):
        item["label"] = f"P{number}"
        item["reviewer_status"] = {}
    write_json(run_dir / "previous.json", items)
    return f"previous: {len(items)} items from {prev_run.name}"


def gh_json(*args: str) -> Any:
    out = subprocess.run(
        ["gh", *args], capture_output=True, text=True, check=True
    ).stdout
    return json.loads(out)


def cmd_comments(run_dir: Path, pr: str) -> str:
    url = gh_json("pr", "view", pr, "--json", "url")["url"]
    host, owner, repo, _, number = url.split("/")[-5:]
    base = f"repos/{owner}/{repo}"
    comments: list[dict[str, Any]] = []
    # Inline comments, review summaries, and conversation comments.
    for endpoint in (
        f"{base}/pulls/{number}/comments",
        f"{base}/pulls/{number}/reviews",
        f"{base}/issues/{number}/comments",
    ):
        pages = gh_json(
            "api", "--hostname", host, "--paginate", "--slurp", endpoint
        )
        for item in (item for page in pages for item in page):
            body = (item.get("body") or "").strip()
            # A pending review is a draft nobody else can see.
            if not body or item.get("state") == "PENDING":
                continue
            comments.append(
                {
                    "url": item["html_url"],
                    "author": (item.get("user") or {}).get("login", ""),
                    "path": item.get("path"),
                    "line": item.get("line") or item.get("original_line"),
                    "body": body,
                }
            )
    write_json(run_dir / "pr_comments.json", comments)
    return f"comments: {len(comments)} on {url}"


def check_finding(seat: str, index: int, finding: Any) -> dict[str, Any]:
    where = f"findings.{seat}.json finding {index}"
    if not isinstance(finding, dict):
        raise CollectError(f"{where} is not an object")
    for key in REQUIRED_CANDIDATE_KEYS:
        if key != "id" and key not in finding:
            raise CollectError(f"{where} missing key {key!r}")
    if finding["severity"] not in SEVERITIES:
        raise CollectError(f"{where} has severity {finding['severity']!r}")
    return finding


def cmd_findings(run_dir: Path) -> str:
    previous_path = run_dir / "previous.json"
    previous = load_json(previous_path) if previous_path.is_file() else []
    by_label = {item["label"]: item for item in previous}

    reviewers: list[str] = []
    budget: list[str] = []
    checked: list[str] = []
    declined: list[str] = []
    candidates: list[dict[str, Any]] = []
    agreement: dict[str, list[dict[str, str]]] = {}

    paths = run_dir.glob("findings.*.json")
    for path in sorted(paths, key=lambda p: p.stem):
        seat = path.stem.removeprefix("findings.")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", seat) or not path.is_file():
            continue
        data = load_json(path)
        if not isinstance(data, dict) or not isinstance(
            data.get("findings"), list
        ):
            raise CollectError(f"{path.name}: findings must be an array")
        reviewers.append(seat)
        seat_checked = str(data.get("checked") or "")
        if "budget reached" in seat_checked:
            budget.append(seat)
        if seat_checked:
            checked.append(f"{seat}: {seat_checked}")
        declined.extend(f"{seat}: {d}" for d in data.get("declined") or [])
        for index, raw in enumerate(data["findings"], start=1):
            finding = check_finding(seat, index, raw)
            cid = len(candidates) + 1
            candidate = {
                key: finding.get(key)
                for key in (
                    "severity",
                    "confidence",
                    "category",
                    "file",
                    "lines",
                    "issue",
                    "evidence",
                    "fix",
                    "assumption",
                )
            }
            candidates.append(
                {"id": cid, **candidate, "fix_source": "reviewer"}
            )
            agreement[str(cid)] = [
                {"reviewer": seat, "severity": finding["severity"]}
            ]
        for answer in data.get("previous") or []:
            label = answer.get("label") if isinstance(answer, dict) else None
            if label not in by_label:
                continue
            status = answer.get("status")
            if status not in PREVIOUS_STATUSES:
                raise CollectError(
                    f"{path.name}: {label} has status {status!r}"
                )
            by_label[label]["reviewer_status"][seat] = {
                "status": status,
                "evidence": str(answer.get("evidence") or ""),
            }

    if not reviewers:
        raise CollectError("no findings.<seat>.json in run dir")
    tools_path = run_dir / "tools.txt"
    tools = "skipped: not run"
    if tools_path.is_file():
        lines = tools_path.read_text(encoding="utf-8").splitlines()
        tools = lines[0] if lines else tools
    normalized = {
        "reviewers": reviewers,
        "budget_reached": budget,
        "tools": tools,
        "candidates": candidates,
        "agreement": agreement,
        "duplicates_merged": 0,
        "checked_union": "; ".join(checked),
        "declined_shared": declined,
    }
    write_json(run_dir / "normalized.json", normalized)
    write_json(run_dir / "candidates.json", candidates)
    if previous:
        write_json(previous_path, previous)
    return (
        f"collected: {len(candidates)} candidates from "
        f"{', '.join(reviewers)}, {len(previous)} previous items"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    context = sub.add_parser("context", help="Write instructions.md, ignore.md")
    context.add_argument("run_dir")
    previous = sub.add_parser("previous", help="Write previous.json")
    previous.add_argument("run_dir")
    previous.add_argument("prev_run")
    comments = sub.add_parser("comments", help="Write pr_comments.json")
    comments.add_argument("run_dir")
    comments.add_argument("pr")
    findings = sub.add_parser("findings", help="Normalize without a model")
    findings.add_argument("run_dir")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    run_dir = Path(args.run_dir)
    try:
        if args.command == "context":
            out = cmd_context(run_dir, Path.cwd())
        elif args.command == "previous":
            out = cmd_previous(run_dir, Path(args.prev_run))
        elif args.command == "comments":
            out = cmd_comments(run_dir, args.pr)
        else:
            out = cmd_findings(run_dir)
    except (CollectError, KeyError, subprocess.CalledProcessError) as exc:
        sys.stderr.write(f"collect_error: {exc}\n")
        return 2
    sys.stdout.write(out + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
