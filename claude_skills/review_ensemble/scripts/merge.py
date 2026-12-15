#!/usr/bin/env python3
"""Apply the review-ensemble merge rules to a run directory.

Reads ``normalized.json``, ``verdicts*.json``, and ``changed_files.txt``
from the run directory, plus ``previous.json`` and
``previous_verdicts.json`` in delta mode; writes ``merged.json``,
``coverage.json``, ``summary.md``, and ``pick_list.md``; prints
``summary.md`` and the pick list to stdout.

With ``--write-report`` (lite and delta tiers, which run no merger model)
it also writes ``report.md`` from the reviewers' own fixes.

A verdict with ``reachable: false`` drops its row only when it cites what
blocks the path (``blocked_by``: the guard's ``path:line``, or the caller
searches that came back empty). An uncited ``reachable: false`` cannot
silently delete a bug: a ``high`` or multi-reviewer row stays, flagged
``reach not confirmed``, with the reviewers' severity. Rows whose final
severity is ``low`` never enter the table; they go to the ``Deferred:``
line.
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
        "unreachable": 0,
        "reach_unproven": 0,
        "text_corrected": 0,
    }
    rows: list[dict[str, Any]] = []

    checked = [validate_candidate(raw) for raw in candidates]
    names = {
        c["id"]: reviewer_names(agreement_map.get(str(c["id"])), c["id"])
        for c in checked
    }
    roots = duplicate_roots(verdicts, set(names))
    for cid, root in roots.items():
        names[root].extend(n for n in names[cid] if n not in names[root])

    for cand in checked:
        cid = cand["id"]
        if cid in roots:
            counts["duplicates"] += 1
            continue
        agreed_by = names[cid]
        multi = len(agreed_by) >= 2

        if norm_path(str(cand["file"])) not in changed_files:
            counts["out_of_diff"] += 1
            continue

        verdict: dict[str, Any] | None = None
        if verdicts is not None:
            verdict = verdicts.get(cid)
            if verdict is None:
                raise MergeError(f"no verdict for candidate {cid}")
        unproven = False
        if verdict is not None and verdict.get("reachable") is False:
            if str(verdict.get("blocked_by") or "").strip():
                counts["unreachable"] += 1
                continue
            if not multi and cand["severity"] != "high":
                counts["reach_unproven"] += 1
                continue
            unproven = True
        if verdict is not None and not unproven:
            if verdict["verdict"] == "drop":
                counts["validator_dropped"] += 1
                continue

        severity = cand["severity"]
        finding = str(cand["issue"]).strip()
        corrected = False

        if unproven:
            finding = (
                f"{finding} (reach not confirmed: the validator found no "
                "caller but cited no guard)"
            )
        elif is_unchecked(verdict):
            if not multi:
                counts["unchecked"] += 1
                continue
        else:
            assert verdict is not None
            if not multi and severity == "low":
                counts["single_low"] += 1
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

        rows.append(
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
                "trigger": str(cand.get("trigger") or ""),
                "reach": str(
                    (None if unproven else (verdict or {}).get("reach"))
                    or cand.get("reach")
                    or ""
                ),
            }
        )

    rows.sort(key=sort_key)
    table = [r for r in rows if r["severity"] != "low"]
    kept = table[:MAX_ROWS]
    deferred = table[MAX_ROWS:] + [r for r in rows if r["severity"] == "low"]
    for number, row in enumerate(kept, start=1):
        row["n"] = number

    counts["omitted"] = (
        counts["duplicates"]
        + counts["single_low"]
        + counts["validator_dropped"]
        + counts["unchecked"]
        + counts["out_of_diff"]
        + counts["unreachable"]
        + counts["reach_unproven"]
    )

    result = {
        "rows": kept,
        "deferred": deferred,
        "verdict": build_verdict(kept, previous),
        "coverage": counts,
    }
    if previous is not None:
        result["previous"] = previous
    result["pick_list"] = build_pick_list(kept, previous)
    return result


def still_open(previous: list[dict[str, Any]] | None) -> list[str]:
    return [p["label"] for p in previous or [] if p["status"] != "fixed"]


def build_verdict(
    rows: list[dict[str, Any]], previous: list[dict[str, Any]] | None = None
) -> dict[str, str]:
    open_items = still_open(previous)
    suffix = (
        f" Previous items still open: {', '.join(open_items)}."
        if (open_items)
        else ""
    )
    if not rows:
        return {
            "status": "ready",
            "sentence": "No finding survived the panel and the validator."
            + suffix,
        }
    high = [str(r["n"]) for r in rows if r["severity"] == "high"]
    if high:
        return {
            "status": "not ready",
            "sentence": f"Rows {', '.join(high)} are high." + suffix,
        }
    numbers = ", ".join(str(r["n"]) for r in rows)
    return {
        "status": "ready with fixes",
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


def coverage_lines(counts: dict[str, int]) -> list[str]:
    return [
        (
            f"Omitted {counts['omitted']} findings "
            f"({counts['duplicates']} duplicates, "
            f"{counts['single_low']} single-reviewer low, "
            f"{counts['validator_dropped']} validator dropped, "
            f"{counts['unchecked']} unchecked (budget), "
            f"{counts['out_of_diff']} out of diff, "
            f"{counts['unreachable']} unreachable, "
            f"{counts['reach_unproven']} single medium with unproven reach)."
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
        parts.append("No findings.")
    if result["deferred"]:
        parts.extend(["", render_deferred(result["deferred"])])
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


def render_fix_block(row: dict[str, Any]) -> str:
    lines = [
        f"#### {row['n']}. `{row['file']}:{row['lines']}` - "
        f"{cell(row['finding'])}"
    ]
    if row.get("trigger"):
        lines.append(f"Trigger: {cell(row['trigger'])}")
    if row.get("reach"):
        lines.append(f"Reached from: {cell(row['reach'])}")
    lines.append(f"Change: {row['fix'].strip()}")
    return "\n".join(lines)


def render_previous_block(item: dict[str, Any]) -> str:
    return "\n".join(
        [
            f"#### {item['label']}. `{item['file']}:{item['lines']}` - "
            f"{cell(item['finding'])} ({item['status']})",
            f"Still open: {cell(item['evidence']) or 'see the finding'}",
            f"Change: {str(item.get('fix') or '').strip()}",
        ]
    )


def render_report(
    summary: str, result: dict[str, Any], coverage: dict[str, Any], seats: str
) -> str:
    """The report for tiers that run no merger model."""
    blocks = [render_fix_block(row) for row in result["rows"]]
    blocks.extend(
        render_previous_block(item)
        for item in result.get("previous") or []
        if item["status"] in ("partial", "disputed", "unchecked")
    )
    reviewers = ", ".join(coverage["reviewers"]) or "none"
    cov = [*coverage_lines(result["coverage"]), f"Reviewers: {reviewers}"]
    if coverage["budget_reached"]:
        cov.append(f"Budget reached: {', '.join(coverage['budget_reached'])}")
    if seats:
        cov.append(f"Seats: {seats}")
    cov.append(f"Validator: {coverage['validator']}")
    cov.append(f"Tools pass: {coverage['tools']}")
    if coverage["checked_union"]:
        cov.append(f"Checked: {coverage['checked_union']}")
    declined = coverage["declined_shared"]
    cov.append("Declined: " + ("; ".join(declined) if declined else "none"))
    parts = [
        summary.rstrip(),
        "",
        "### Fixes",
        "",
        "\n\n".join(blocks) if blocks else "None.",
        "",
        "### Coverage",
        "",
        *(f"- {line}" for line in cov),
        "",
        "### Pick list",
        "",
        result["pick_list"],
        "Reply with this line, edited as you like, to apply the fixes.",
    ]
    return "\n".join(parts) + "\n"


def run(
    run_dir: Path,
    *,
    no_validator: bool = False,
    write_report: bool = False,
    seats: str = "",
) -> dict[str, Any]:
    normalized = load_json(run_dir / "normalized.json")
    if not isinstance(normalized, dict):
        raise MergeError("normalized.json must be an object")
    changed_files = load_changed_files(run_dir)
    previous = load_previous(run_dir, no_validator=no_validator)
    skipped = (
        normalized.get("candidates") == []
        and not previous
        and not any(run_dir.glob("verdicts*.json"))
    )
    if skipped:
        verdicts = {}
    else:
        verdicts = None if no_validator else load_verdicts(run_dir)

    result = merge(normalized, verdicts, changed_files, previous)
    coverage = build_coverage(normalized, result, no_validator=no_validator)
    if skipped:
        coverage["validator"] = "not needed"
        result["verdict"]["sentence"] = "No findings to validate."
    summary = render_summary(result)

    (run_dir / "merged.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8"
    )
    (run_dir / "coverage.json").write_text(
        json.dumps(coverage, indent=2) + "\n", encoding="utf-8"
    )
    (run_dir / "summary.md").write_text(summary, encoding="utf-8")
    (run_dir / "pick_list.md").write_text(
        result["pick_list"] + "\n", encoding="utf-8"
    )
    if write_report:
        (run_dir / "report.md").write_text(
            render_report(summary, result, coverage, seats), encoding="utf-8"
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
    parser.add_argument(
        "--write-report",
        action="store_true",
        help="Also write report.md (tiers without a merger model)",
    )
    parser.add_argument(
        "--seats", default="", help="SEATS line for the report's Coverage"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        out = run(
            Path(args.run_dir),
            no_validator=args.no_validator,
            write_report=args.write_report,
            seats=args.seats,
        )
    except MergeError as exc:
        sys.stderr.write(f"merge_error: {exc}\n")
        return 2
    sys.stdout.write(out["summary"])
    sys.stdout.write(f"\nPick list: {out['result']['pick_list']}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
