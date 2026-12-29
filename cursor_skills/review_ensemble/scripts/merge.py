#!/usr/bin/env python3
"""Apply the review-ensemble merge rules to a run directory.

Reads ``normalized.json``, ``verdicts*.json``, and ``changed_files.txt``
from the run directory, plus ``previous.json`` and
``previous_verdicts.json`` in delta mode and ``pr_comments.json`` when the
PR's comments were fetched; writes ``merged.json``,
``coverage.json``, ``issues.json``, ``summary.md``, and ``pick_list.md``;
prints ``summary.md`` and the pick list to stdout.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

SEVERITIES = ("high", "medium", "low")
PRIORITY_CATEGORIES = {"correctness", "security", "reliability"}
VERDICTS = ("keep", "drop")
PREVIOUS_STATUSES = ("fixed", "partial", "not_fixed")
MAX_ROWS = 10
REQUIRED_CANDIDATE_KEYS = (
    "id",
    "severity",
    "category",
    "file",
    "lines",
    "issue",
    "fix",
)


class MergeError(Exception):
    pass


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise MergeError(f"cannot read {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise MergeError(f"invalid JSON in {path}: {exc}") from exc


def norm_path(path: str) -> str:
    path = path.strip()
    while path.startswith("./"):
        path = path[2:]
    return path


def load_changed_files(run_dir: Path) -> set[str]:
    path = run_dir / "changed_files.txt"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise MergeError(f"cannot read {path}: {exc}") from exc
    return {norm_path(line) for line in lines if line.strip()}


def load_verdicts(run_dir: Path) -> dict[int, dict[str, Any]]:
    files = sorted(run_dir.glob("verdicts*.json"))
    if not files:
        raise MergeError("no verdicts*.json in run dir (use --no-validator)")
    verdicts: dict[int, dict[str, Any]] = {}
    for path in files:
        data = load_json(path)
        if not isinstance(data, list):
            raise MergeError(f"{path.name} must be a JSON array")
        for item in data:
            if not isinstance(item, dict) or "id" not in item:
                raise MergeError(f"{path.name}: verdict without id")
            vid = item["id"]
            if not isinstance(vid, int):
                raise MergeError(f"{path.name}: verdict id {vid!r} not int")
            if vid in verdicts:
                raise MergeError(f"{path.name}: duplicate verdict id {vid}")
            verdict = item.get("verdict")
            if verdict not in VERDICTS:
                raise MergeError(
                    f"{path.name}: id {vid} has verdict {verdict!r}"
                )
            verdicts[vid] = item
    return verdicts


def validate_candidate(candidate: Any) -> dict[str, Any]:
    if not isinstance(candidate, dict):
        raise MergeError("candidate is not an object")
    for key in REQUIRED_CANDIDATE_KEYS:
        if key not in candidate:
            raise MergeError(f"candidate missing key {key!r}: {candidate}")
    if not isinstance(candidate["id"], int):
        raise MergeError(f"candidate id {candidate['id']!r} not int")
    if candidate["severity"] not in SEVERITIES:
        raise MergeError(
            f"candidate {candidate['id']} has severity "
            f"{candidate['severity']!r}"
        )
    return candidate


def reviewer_names(agreement: Any, cid: int) -> list[str]:
    if not isinstance(agreement, list) or not agreement:
        raise MergeError(f"candidate {cid} has no agreement entry")
    names: list[str] = []
    for entry in agreement:
        if not isinstance(entry, dict) or "reviewer" not in entry:
            raise MergeError(f"candidate {cid}: malformed agreement entry")
        name = str(entry["reviewer"])
        if name not in names:
            names.append(name)
    return names


def duplicate_roots(
    verdicts: dict[int, dict[str, Any]] | None, ids: set[int]
) -> dict[int, int]:
    """Map each candidate the validator marked ``duplicate_of`` to its root."""
    targets: dict[int, int] = {}
    for cid, verdict in (verdicts or {}).items():
        target = verdict.get("duplicate_of")
        if target is None:
            continue
        if not isinstance(target, int) or target == cid or target not in ids:
            raise MergeError(f"id {cid} has duplicate_of {target!r}")
        targets[cid] = target
    roots: dict[int, int] = {}
    for cid in targets:
        seen = {cid}
        root = targets[cid]
        while root in targets:
            if root in seen:
                raise MergeError(f"duplicate_of cycle through id {cid}")
            seen.add(root)
            root = targets[root]
        roots[cid] = root
    return roots


def load_comment_urls(run_dir: Path) -> set[str] | None:
    """URLs of the PR's comments, or None when they were not fetched."""
    path = run_dir / "pr_comments.json"
    if not path.is_file():
        return None
    return {str(c["url"]) for c in load_json(path)}


def check_on_pr(item: dict[str, Any], urls: set[str] | None, who: str) -> None:
    url = item.get("on_pr")
    if url is not None and url not in (urls or set()):
        raise MergeError(f"{who} has on_pr {url!r}, not in pr_comments.json")


def is_unchecked(verdict: dict[str, Any] | None) -> bool:
    if verdict is None:
        return True
    reason = verdict.get("reason") or ""
    return str(reason).strip().lower().startswith("unchecked")


def sort_key(row: dict[str, Any]) -> tuple[int, int, int, int]:
    return (
        SEVERITIES.index(row["severity"]),
        0 if row["category"] in PRIORITY_CATEGORIES else 1,
        -len(row["agreed_by"]),
        row["id"],
    )


def load_previous(
    run_dir: Path, *, no_validator: bool
) -> list[dict[str, Any]] | None:
    """Previous items with a final status, or None outside delta mode."""
    path = run_dir / "previous.json"
    if not path.is_file():
        return None
    items = load_json(path)
    if not isinstance(items, list):
        raise MergeError("previous.json must be a JSON array")
    labels = {item.get("label") for item in items}
    checks: dict[str, dict[str, Any]] = {}
    verdict_path = run_dir / "previous_verdicts.json"
    if not no_validator and verdict_path.is_file():
        data = load_json(verdict_path)
        if not isinstance(data, list):
            raise MergeError("previous_verdicts.json must be a JSON array")
        for check in data:
            label = check.get("label") if isinstance(check, dict) else None
            if label not in labels:
                raise MergeError(f"previous_verdicts.json: unknown {label!r}")
            if check.get("status") not in PREVIOUS_STATUSES:
                raise MergeError(
                    f"previous_verdicts.json: {label} has status "
                    f"{check.get('status')!r}"
                )
            checks[label] = check
    return [resolve_previous(item, checks.get(item["label"])) for item in items]


def resolve_previous(
    item: dict[str, Any], check: dict[str, Any] | None
) -> dict[str, Any]:
    """The validator's status wins; otherwise reviewers must agree."""
    answers = item.get("reviewer_status") or {}
    if check is not None:
        status, evidence = check["status"], str(check.get("evidence") or "")
    else:
        statuses = {a["status"] for a in answers.values()}
        if len(statuses) == 1:
            status = statuses.pop()
            evidence = next(iter(answers.values())).get("evidence", "")
        else:
            status = "disputed" if statuses else "unchecked"
            evidence = "; ".join(
                f"{seat}: {a['status']}" for seat, a in answers.items()
            )
    resolved = {
        k: item.get(k, "")
        for k in ("label", "severity", "file", "lines", "finding", "fix")
    }
    resolved.update(status=status, evidence=evidence)
    if check is not None and check.get("on_pr"):
        resolved["on_pr"] = check["on_pr"]
    return resolved


def merge(
    normalized: dict[str, Any],
    verdicts: dict[int, dict[str, Any]] | None,
    changed_files: set[str],
    previous: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Apply the merge rules. ``verdicts`` is None in --no-validator mode."""
    candidates = normalized.get("candidates")
    if not isinstance(candidates, list):
        raise MergeError("normalized.json: candidates must be an array")
    agreement_map = normalized.get("agreement")
    if not isinstance(agreement_map, dict):
        raise MergeError("normalized.json: agreement must be an object")

    counts = {
        "duplicates": int(normalized.get("duplicates_merged") or 0),
        "single_low": 0,
        "validator_dropped": 0,
        "unchecked": 0,
        "out_of_diff": 0,
        "text_corrected": 0,
    }
    rows: list[dict[str, Any]] = []
    on_pr: list[dict[str, Any]] = []

    checked = [validate_candidate(raw) for raw in candidates]
    names = {
        c["id"]: reviewer_names(agreement_map.get(str(c["id"])), c["id"])
        for c in checked
    }
    roots = duplicate_roots(verdicts, set(names))
    for cid, root in roots.items():
        names[root].extend(n for n in names[cid] if n not in names[root])
    # A comment matched on any duplicate flags the whole finding.
    posted = {
        roots.get(cid, cid): v["on_pr"]
        for cid, v in (verdicts or {}).items()
        if v.get("on_pr")
    }

    # One entry per issue, dropped ones included, for the run statistics.
    issue_log: dict[int, dict[str, Any]] = {}

    for cand in checked:
        cid = cand["id"]
        if cid in roots:
            counts["duplicates"] += 1
            continue
        agreed_by = names[cid]
        multi = len(agreed_by) >= 2
        entry = issue_log[cid] = {
            "id": cid,
            "reviewers": agreed_by,
            "severity": cand["severity"],
            "category": str(cand["category"]),
        }

        if norm_path(str(cand["file"])) not in changed_files:
            counts["out_of_diff"] += 1
            entry["outcome"] = "out_of_diff"
            continue

        verdict: dict[str, Any] | None = None
        if verdicts is not None:
            verdict = verdicts.get(cid)
            if verdict is None:
                raise MergeError(f"no verdict for candidate {cid}")
            if verdict["verdict"] == "drop":
                counts["validator_dropped"] += 1
                entry["outcome"] = "validator_dropped"
                continue

        severity = cand["severity"]
        finding = str(cand["issue"]).strip()
        corrected = False
        # The validator's answer wins, including an explicit null.
        assumption = cand.get("assumption")
        if verdict is not None and not is_unchecked(verdict):
            assumption = verdict.get("assumption", assumption)

        if is_unchecked(verdict):
            if not multi:
                counts["unchecked"] += 1
                entry["outcome"] = "unchecked"
                continue
        else:
            assert verdict is not None
            if not multi and severity == "low" and not assumption:
                counts["single_low"] += 1
                entry["outcome"] = "single_low"
                continue
            corrected_issue = verdict.get("corrected_issue")
            if corrected_issue:
                finding = str(corrected_issue).strip()
                corrected = True
                counts["text_corrected"] += 1
            validator_severity = verdict.get("severity")
            if (
                validator_severity in SEVERITIES
                and validator_severity != severity
            ):
                finding = f"{finding} (reviewers: {severity})"
                severity = validator_severity

        (on_pr if cid in posted else rows).append(
            {
                "id": cid,
                "severity": severity,
                "reviewers_severity": cand["severity"],
                "category": str(cand["category"]),
                "file": norm_path(str(cand["file"])),
                "lines": str(cand["lines"]),
                "finding": finding,
                "corrected": corrected,
                "agreed_by": agreed_by,
                "fix": str(cand["fix"]),
                "fix_source": str(cand.get("fix_source") or "reviewer"),
                "evidence": str(cand.get("evidence") or ""),
                "assumption": str(assumption or "").strip(),
                **({"on_pr": posted[cid]} if cid in posted else {}),
            }
        )

    rows.sort(key=sort_key)
    flagged = [r for r in rows if r["assumption"]]
    issues = [r for r in rows if not r["assumption"]]
    kept = issues[:MAX_ROWS]
    deferred = issues[MAX_ROWS:]
    for number, row in enumerate(kept, start=1):
        row["n"] = number
    for number, row in enumerate(flagged, start=1):
        row["label"] = f"A{number}"
    for outcome, group in (
        ("kept", kept),
        ("deferred", deferred),
        ("assumption", flagged),
        ("on_pr", on_pr),
    ):
        for row in group:
            issue_log[row["id"]].update(
                outcome=outcome, severity=row["severity"]
            )

    counts["omitted"] = (
        counts["duplicates"]
        + counts["single_low"]
        + counts["validator_dropped"]
        + counts["unchecked"]
        + counts["out_of_diff"]
    )

    on_pr.sort(key=sort_key)
    result = {
        "on_pr": on_pr,
        "rows": kept,
        "deferred": deferred,
        "flagged": flagged,
        "verdict": build_verdict(
            kept, previous, [r for r in on_pr if not r["assumption"]]
        ),
        "coverage": counts,
        "issues": list(issue_log.values()),
    }
    if flagged:
        labels = ", ".join(r["label"] for r in flagged)
        result["verdict"]["sentence"] += f" Assumptions to confirm: {labels}."
    if previous is not None:
        result["previous"] = previous
    result["pick_list"] = build_pick_list(kept, previous)
    return result


def still_open(previous: list[dict[str, Any]] | None) -> list[str]:
    return [p["label"] for p in previous or [] if p["status"] != "fixed"]


def build_verdict(
    rows: list[dict[str, Any]],
    previous: list[dict[str, Any]] | None = None,
    on_pr: list[dict[str, Any]] | None = None,
) -> dict[str, str]:
    open_items = still_open(previous)
    suffix = (
        f" Previous items still open: {', '.join(open_items)}."
        if (open_items)
        else ""
    )
    severities = {r["severity"] for r in on_pr or []}
    if on_pr:
        suffix += f" Already raised on the PR and not listed: {len(on_pr)}."
    if not rows:
        status = "ready"
        if "high" in severities:
            status = "not ready"
        elif "medium" in severities:
            status = "ready with fixes"
        head = (
            "No new findings."
            if on_pr
            else "No finding survived the panel and the validator."
        )
        return {"status": status, "sentence": head + suffix}
    high = [str(r["n"]) for r in rows if r["severity"] == "high"]
    if high:
        return {
            "status": "not ready",
            "sentence": f"Rows {', '.join(high)} are high." + suffix,
        }
    numbers = ", ".join(str(r["n"]) for r in rows)
    return {
        "status": "not ready" if "high" in severities else "ready with fixes",
        "sentence": f"Rows {numbers} should be fixed before merge." + suffix,
    }


def build_pick_list(
    rows: list[dict[str, Any]], previous: list[dict[str, Any]] | None = None
) -> str:
    """One line the author can edit and paste back: ``Fix: ... / Skip: ...``."""
    fix: list[str] = []
    skip: list[str] = []
    for row in rows:
        if row["severity"] == "low":
            skip.append(f"{row['n']} (low, deferrable)")
        else:
            fix.append(str(row["n"]))
    for item in previous or []:
        if item["status"] == "not_fixed":
            skip.append(f"{item['label']} (left unfixed last round)")
        elif item["status"] != "fixed":
            fix.append(item["label"])
    if not fix and not skip:
        return "Nothing to fix."
    fix_text = ", ".join(fix) or "none"
    skip_text = ", ".join(skip) or "none"
    return f"Fix: {fix_text} / Skip: {skip_text}"


def cell(text: str) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def render_table(rows: list[dict[str, Any]]) -> str:
    lines = [
        "| # | Sev | Category | Location | Finding | Agreed by |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        location = f"`{row['file']}:{row['lines']}`"
        lines.append(
            f"| {row['n']} | {row['severity']} | {cell(row['category'])} "
            f"| {location} | {cell(row['finding'])} "
            f"| {', '.join(row['agreed_by'])} |"
        )
    return "\n".join(lines)


def render_previous(previous: list[dict[str, Any]]) -> str:
    lines = [
        "| # | Sev | Location | Previous finding | Status | Evidence |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for item in previous:
        location = f"`{item['file']}:{item['lines']}`"
        lines.append(
            f"| {item['label']} | {item['severity']} | {location} "
            f"| {cell(item['finding'])} | {item['status']} "
            f"| {cell(item['evidence'])} |"
        )
    return "\n".join(lines)


def render_deferred(deferred: list[dict[str, Any]]) -> str:
    items = [
        f"`{row['file']}:{row['lines']}` - {cell(row['finding'])}"
        for row in deferred
    ]
    return "Deferred: " + "; ".join(items)


def render_flagged(flagged: list[dict[str, Any]]) -> str:
    lines = [
        "Stated in the PR description, so flagged and not counted as issues.",
        "",
        "| # | Location | Stated in the PR | If it does not hold | Raised by |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in flagged:
        lines.append(
            f"| {row['label']} | `{row['file']}:{row['lines']}` "
            f"| {cell(row['assumption'])} | {cell(row['finding'])} "
            f"| {', '.join(row['agreed_by'])} |"
        )
    return "\n".join(lines)


def render_on_pr(on_pr: list[dict[str, Any]]) -> str:
    links = ", ".join(f"[{r['severity']}]({r['on_pr']})" for r in on_pr)
    return (
        f"Already flagged on the PR: {len(on_pr)} duplicate finding(s), "
        f"left out ({links})."
    )


def coverage_lines(counts: dict[str, int]) -> list[str]:
    return [
        (
            f"Omitted {counts['omitted']} findings "
            f"({counts['duplicates']} duplicates, "
            f"{counts['single_low']} single-reviewer low, "
            f"{counts['validator_dropped']} validator dropped, "
            f"{counts['unchecked']} unchecked (budget), "
            f"{counts['out_of_diff']} out of diff)."
        ),
        f"Text corrected: {counts['text_corrected']} rows.",
    ]


def render_summary(result: dict[str, Any]) -> str:
    verdict = result["verdict"]
    parts = [
        "### Verdict",
        "",
        f"{verdict['status']}: {verdict['sentence']}",
        "",
    ]
    if "previous" in result:
        parts.extend(["### Previous findings", ""])
        if result["previous"]:
            parts.append(render_previous(result["previous"]))
        else:
            parts.append("None.")
        parts.append("")
    parts.extend(["### Findings", ""])
    if result["rows"]:
        parts.append(render_table(result["rows"]))
    else:
        parts.append("No new findings." if result["on_pr"] else "No findings.")
    if result["on_pr"]:
        parts.extend(["", render_on_pr(result["on_pr"])])
    if result["deferred"]:
        parts.extend(["", render_deferred(result["deferred"])])
    if result["flagged"]:
        parts.extend(["", "### Assumptions to confirm", ""])
        parts.append(render_flagged(result["flagged"]))
    parts.extend(["", *coverage_lines(result["coverage"])])
    return "\n".join(parts) + "\n"


def build_coverage(
    normalized: dict[str, Any],
    result: dict[str, Any],
    *,
    no_validator: bool,
) -> dict[str, Any]:
    coverage = dict(result["coverage"])
    coverage["reviewers"] = list(normalized.get("reviewers") or [])
    coverage["budget_reached"] = list(normalized.get("budget_reached") or [])
    coverage["tools"] = str(normalized.get("tools") or "skipped: not run")
    coverage["checked_union"] = str(normalized.get("checked_union") or "")
    coverage["declined_shared"] = list(normalized.get("declined_shared") or [])
    coverage["validator"] = "none (--no-validator)" if no_validator else "ran"
    return coverage


def run(run_dir: Path, *, no_validator: bool = False) -> dict[str, Any]:
    normalized = load_json(run_dir / "normalized.json")
    if not isinstance(normalized, dict):
        raise MergeError("normalized.json must be an object")
    changed_files = load_changed_files(run_dir)
    previous = load_previous(run_dir, no_validator=no_validator)
    urls = load_comment_urls(run_dir)
    for item in previous or []:
        check_on_pr(item, urls, f"previous {item['label']}")
    skipped = (
        normalized.get("candidates") == []
        and not previous
        and not any(run_dir.glob("verdicts*.json"))
    )
    if skipped:
        verdicts = {}
    else:
        verdicts = None if no_validator else load_verdicts(run_dir)
    for cid, verdict in (verdicts or {}).items():
        check_on_pr(verdict, urls, f"id {cid}")

    result = merge(normalized, verdicts, changed_files, previous)
    # Kept out of merged.json, which the merger reads.
    issues = result.pop("issues")
    coverage = build_coverage(normalized, result, no_validator=no_validator)
    if skipped:
        coverage["validator"] = "not needed"
        result["verdict"]["sentence"] = "No findings to validate."
    summary = render_summary(result)
    if urls and verdicts is None:
        summary += "PR comments: not compared (no validator).\n"

    (run_dir / "merged.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8"
    )
    (run_dir / "coverage.json").write_text(
        json.dumps(coverage, indent=2) + "\n", encoding="utf-8"
    )
    (run_dir / "issues.json").write_text(
        json.dumps(issues, indent=2) + "\n", encoding="utf-8"
    )
    (run_dir / "summary.md").write_text(summary, encoding="utf-8")
    (run_dir / "pick_list.md").write_text(
        result["pick_list"] + "\n", encoding="utf-8"
    )
    return {"result": result, "coverage": coverage, "summary": summary}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", help="Run directory written by the skill")
    parser.add_argument(
        "--no-validator",
        action="store_true",
        help="No verdicts available: treat every candidate as unchecked",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        out = run(Path(args.run_dir), no_validator=args.no_validator)
    except MergeError as exc:
        sys.stderr.write(f"merge_error: {exc}\n")
        return 2
    sys.stdout.write(out["summary"])
    sys.stdout.write(f"\nPick list: {out['result']['pick_list']}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
