"""Review-ensemble efficiency across repositories, per reviewer model.

Reads the run records written by review-ensemble's ``scripts/record.py``.
Never touches the Workday profile.
"""

import json
import os
from collections import Counter
from datetime import datetime, timedelta, timezone
from itertools import combinations
from pathlib import Path

# A finding that survived validation and the merge rules.
CONFIRMED = {"kept", "deferred", "on_pr"}
GROUPS = (
    ("all", "All runs", None),
    ("pr", "PR (another author)", "pr"),
    ("local", "Local (mine, no PR link)", "local"),
)


def records_dir():
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share"
    return Path(base) / "review-ensemble" / "runs"


def load(days):
    since = None
    if days:
        since = datetime.now(timezone.utc) - timedelta(days=days)
    runs = []
    for path in sorted(records_dir().glob("*.json")):
        run = json.loads(path.read_text(encoding="utf-8"))
        if not since or datetime.fromisoformat(run["recorded_at"]) >= since:
            runs.append(run)
    return runs


def percent(part, whole):
    return f"{100 * part / whole:.0f}%" if whole else "-"


def summarize(runs):
    """Counts per model and per pair of models."""
    models, pairs, together = {}, Counter(), Counter()
    confirmed = shared = 0
    for run in runs:
        seated = sorted(set(run["models"]))
        for model in seated:
            models.setdefault(model, Counter())["runs"] += 1
        together.update(combinations(seated, 2))
        for issue in run["issues"]:
            found = sorted(set(issue["models"]))
            ok = issue["outcome"] in CONFIRMED
            confirmed += ok
            shared += ok and len(found) > 1
            if ok:
                pairs.update(combinations(found, 2))
            for model in found:
                count = models.setdefault(model, Counter())
                count["reported"] += 1
                count["rejected"] += issue["outcome"] == "validator_dropped"
                if ok:
                    count["confirmed"] += 1
                    count["solo"] += len(found) == 1
                    count["high"] += issue["severity"] == "high"
    return models, pairs, together, confirmed, shared


def render(title, runs):
    lines = [f"## {title}", ""]
    if not runs:
        return "\n".join(lines + ["No runs.", ""])
    models, pairs, together, confirmed, shared = summarize(runs)
    repos = len({run["repo"] for run in runs})
    lines += [
        f"{len(runs)} runs in {repos} repos. {confirmed} confirmed findings "
        f"({confirmed / len(runs):.1f} per run), {shared} found by 2+ models.",
        "",
        "| Model | Runs | Reported | Confirmed | Rejected | Precision "
        "| Only this model | High | Confirmed per run |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for model, c in sorted(
        models.items(), key=lambda m: (-m[1]["confirmed"], m[0])
    ):
        per_run = f"{c['confirmed'] / c['runs']:.1f}" if c["runs"] else "-"
        precision = percent(c["confirmed"], c["confirmed"] + c["rejected"])
        lines.append(
            f"| {model} | {c['runs']} | {c['reported']} | {c['confirmed']} "
            f"| {c['rejected']} | {precision} | {c['solo']} | {c['high']} "
            f"| {per_run} |"
        )
    if pairs:
        lines += [
            "",
            "| Both found | Confirmed findings | Runs together |",
            "| --- | --- | --- |",
        ]
        for pair, count in sorted(pairs.items(), key=lambda p: (-p[1], p[0])):
            lines.append(
                f"| {pair[0]} + {pair[1]} | {count} | {together[pair]} |"
            )
    return "\n".join(lines + [""])


def report(args):
    if args.days < 0:
        raise ValueError("--days must be 0 or more")
    runs = load(args.days)
    window = f"last {args.days} days" if args.days else "all time"
    print(f"Review-ensemble stats, {window}, from {records_dir()}\n")
    for _, title, group in GROUPS:
        print(render(title, [r for r in runs if group in (None, r["group"])]))


def add_commands(commands):
    p = commands.add_parser(
        "review-stats", help="review-ensemble findings per model"
    )
    p.add_argument(
        "--days", type=int, default=14, help="window; 0 means all time"
    )
