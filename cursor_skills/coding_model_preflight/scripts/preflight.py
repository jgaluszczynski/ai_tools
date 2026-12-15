#!/usr/bin/env python3
"""Recommend Cursor model slugs from task quality and cost per task."""

from __future__ import annotations

import argparse
import json
import math
import os
import ssl
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from http.client import HTTPException
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 3
CURSORBENCH_URL = "https://cursor.com/cursorbench"
OPENROUTER_URL = (
    "https://openrouter.ai/api/v1/benchmarks"
    "?source=artificial-analysis&max_results=100"
)
SOURCES = ("cursorbench", "openrouter")
TASKS = ("coding", "planning")
EFFORTS = {
    "max": "Max",
    "xhigh": "Extra High",
    "high": "High",
    "medium": "Medium",
    "low": "Low",
    "minimal": "Minimal",
}

SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = SKILL_DIR / "config.json"
ENV_FILE = SKILL_DIR / ".env"


class ConfigError(Exception):
    pass


class SourceError(Exception):
    def __init__(self, kind: str, message: str = "") -> None:
        self.kind = kind
        super().__init__(message or kind)


@dataclass
class Candidate:
    slug: str
    family: str
    cursorbench_score: float | None
    cost_per_task: float | None
    coding_index: float | None
    engineering_index: float | None
    intelligence_index: float | None
    output_price_per_million: float | None


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def cache_path() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(base) / "coding-model-preflight" / "snapshot.json"


def load_dotenv(path: Path = ENV_FILE) -> None:
    """Load KEY=VALUE pairs from .env without overriding existing env."""
    if not path.is_file():
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        key = key.strip()
        if not key or key in os.environ:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ[key] = value


def mappings(config):
    for model in config["models"]:
        for effort in model["efforts"]:
            yield (
                f"{model['slug']}-{effort}",
                f"{model['cursorbench']} {EFFORTS[effort]}",
                model,
            )


def load_config(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        for key in ("cursorbench_weight", "min_savings"):
            if not 0 < raw[key] < 1:
                raise ConfigError(f"{key} must be between 0 and 1")
        margins = raw["cost_margins"]
        if not (
            0
            <= raw["near_tie_margin"]
            <= margins["best_value"]
            <= margins["cost_efficient"]
            <= margins["budget"]
        ):
            raise ConfigError("Expected increasing quality margins")
        if not 0 < raw["soft_ttl_hours"] < raw["hard_ttl_hours"]:
            raise ConfigError("Invalid cache TTLs")
        for key in ("timeout_seconds", "max_body_bytes"):
            if not isinstance(raw[key], int) or raw[key] <= 0:
                raise ConfigError(f"Invalid {key}")
        slugs, names = set(), set()
        for slug, name, model in mappings(raw):
            if slug in slugs or name in names:
                raise ConfigError(f"Duplicate mapping: {slug} / {name}")
            if not model["openrouter"]:
                raise ConfigError(f"Missing OpenRouter ID for {slug}")
            slugs.add(slug)
            names.add(name)
        if raw["fallback_model"] not in slugs:
            raise ConfigError("fallback_model is not a configured slug")
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise ConfigError(f"Invalid config at {path}: {exc}") from exc
    return raw


def ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    for path in (
        "/etc/ssl/cert.pem",
        "/private/etc/ssl/cert.pem",
        "/opt/homebrew/etc/openssl@3/cert.pem",
        "/usr/local/etc/openssl@3/cert.pem",
    ):
        if os.path.isfile(path):
            try:
                ctx.load_verify_locations(path)
                break
            except ssl.SSLError:
                continue
    return ctx


def http_get(
    url: str, timeout: int, max_bytes: int, headers: dict | None = None
) -> bytes:
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(
            req, timeout=timeout, context=ssl_context()
        ) as resp:
            data = resp.read(max_bytes + 1)
    except TimeoutError as exc:
        raise SourceError("timeout", "request timed out") from exc
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise SourceError("auth", f"HTTP {exc.code}") from exc
        raise SourceError("http", f"HTTP {exc.code}") from exc
    except (OSError, HTTPException) as exc:
        raise SourceError("http", str(exc)) from exc

    if len(data) > max_bytes:
        raise SourceError("schema", "response too large")
    return data


class Leaderboard(HTMLParser):
    """Read all table rows, including models hidden in the chart."""

    def __init__(self):
        super().__init__()
        self.cells = []
        self.in_cell = False
        self.rows = {}

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.cells = []
        elif tag == "td":
            self.cells.append("")
            self.in_cell = True

    def handle_data(self, data):
        if self.in_cell:
            self.cells[-1] += data

    def handle_endtag(self, tag):
        if tag == "td":
            self.in_cell = False
        if tag != "tr" or len(self.cells) < 4:
            return
        rank, name, percent, dollars = (s.strip() for s in self.cells[:4])
        if not (rank.isdigit() and name and percent.endswith("%")):
            return
        if not dollars.startswith("$"):
            return
        try:
            score = float(percent[:-1])
            cost = float(dollars[1:].replace(",", ""))
        except ValueError:
            return
        if 0 <= score <= 100 and 0 < cost < math.inf:
            self.rows[name] = {"score": score, "cost_per_task": cost}


def fetch_cursorbench(timeout, max_bytes):
    body = http_get(CURSORBENCH_URL, timeout, max_bytes)
    parser = Leaderboard()
    parser.feed(body.decode("utf-8", errors="replace"))
    parser.close()
    if not parser.rows:
        raise SourceError("schema", "no CursorBench score and task cost rows")
    return parser.rows, None


def fetch_openrouter(api_key, timeout, max_bytes):
    if not api_key:
        raise SourceError("not_configured", "OPENROUTER_API_KEY not set")

    body = http_get(
        OPENROUTER_URL,
        timeout,
        max_bytes,
        headers={"Authorization": f"Bearer {api_key}"},
    )
    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise SourceError("schema", "invalid JSON") from exc
    if not isinstance(payload, dict) or not isinstance(
        payload.get("data"), list
    ):
        raise SourceError("schema", "missing data array")

    rows = {}
    for item in payload["data"]:
        if not isinstance(item, dict):
            continue
        key = item.get("model_permaslug")
        if not isinstance(key, str) or not key:
            continue
        row = {}
        for metric in (
            "coding_index",
            "engineering_index",
            "intelligence_index",
        ):
            value = item.get(metric)
            if type(value) in (float, int) and 0 <= value <= 100:
                row[metric] = value
        if not row:
            continue
        pricing = item.get("pricing")
        if isinstance(pricing, dict):
            try:
                price = float(pricing.get("completion")) * 1_000_000
                if 0 < price < math.inf:
                    row["output_price_per_million"] = price
            except (TypeError, ValueError):
                pass
        rows[key] = row
    if not rows:
        raise SourceError("schema", "no usable benchmark rows")
    meta = payload.get("meta")
    return rows, meta.get("as_of") if isinstance(meta, dict) else None


def load_cache() -> dict[str, Any] | None:
    path = cache_path()
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        print(f"warning: corrupt cache at {path}", file=sys.stderr)
        return None
    if not isinstance(raw, dict) or not isinstance(raw.get("sources"), dict):
        return None
    if raw.get("schema_version") != SCHEMA_VERSION:
        return None
    return raw


def write_cache(snapshot: dict[str, Any]) -> None:
    path = cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(snapshot, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(tmp_name, path)
    except OSError:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def age_hours(timestamp):
    try:
        delta = utc_now() - datetime.fromisoformat(timestamp)
        return delta.total_seconds() / 3600
    except (TypeError, ValueError):
        return math.inf


def refresh_cache(config, snapshot):
    if not snapshot:
        snapshot = {"schema_version": SCHEMA_VERSION, "sources": {}}
    sources = snapshot["sources"]
    args = config["timeout_seconds"], config["max_body_bytes"]
    for name in SOURCES:
        try:
            if name == "cursorbench":
                rows, as_of = fetch_cursorbench(*args)
            else:
                rows, as_of = fetch_openrouter(
                    os.environ.get("OPENROUTER_API_KEY"), *args
                )
            sources[name] = {
                "status": "ok",
                "records": rows,
                "fetched_at": utc_now().isoformat(),
                "as_of": as_of,
            }
            snapshot["generated_at"] = sources[name]["fetched_at"]
        except SourceError as exc:
            # Preserve the individual source timestamp as well as its rows.
            source = sources.setdefault(name, {})
            source.update(status=exc.kind, error=str(exc))
    try:
        write_cache(snapshot)
    except PermissionError as exc:
        # Sandboxed callers can still use the results of this poll.
        print(f"warning: cannot persist cache: {exc}", file=sys.stderr)
    return snapshot


def ensure_snapshot(config, *, force_refresh=False):
    snapshot = load_cache()
    if (
        force_refresh
        or not snapshot
        or age_hours(snapshot.get("generated_at")) >= config["soft_ttl_hours"]
    ):
        return refresh_cache(config, snapshot)
    return snapshot


def build_candidates(config, cursorbench, openrouter):
    candidates, exclusions = [], []
    for slug, name, model in mappings(config):
        cb = cursorbench.get(name, {})
        aa = openrouter.get(model["openrouter"], {})
        if not cb:
            # Without CursorBench use AA's measured effort only, never clones.
            primary = f"{model['slug']}-{model['efforts'][0]}"
            if cursorbench or not aa or slug != primary:
                exclusions.append({"slug": slug, "reason": "no task row"})
                continue
        candidates.append(
            Candidate(
                slug=slug,
                family=model["slug"],
                cursorbench_score=cb.get("score"),
                cost_per_task=cb.get("cost_per_task"),
                coding_index=aa.get("coding_index"),
                engineering_index=aa.get("engineering_index"),
                intelligence_index=aa.get("intelligence_index"),
                output_price_per_million=aa.get("output_price_per_million"),
            )
        )
    return candidates, exclusions


def rank_candidates(candidates, task, weight):
    # Use a single metric and a single scale across the whole comparison.
    metrics = (
        ("coding_index", "engineering_index")
        if task == "coding"
        else ("intelligence_index",)
    )
    metric = max(
        metrics,
        key=lambda m: len(
            {c.family for c in candidates if getattr(c, m) is not None}
        ),
    )
    if not any(getattr(c, metric) is not None for c in candidates):
        metric = None
    has_cb = any(c.cursorbench_score is not None for c in candidates)
    weights = {}
    if has_cb:
        weights["cursorbench"] = weight if metric else 1.0
    if metric:
        weights[metric] = 1 - weight if has_cb else 1.0
    ranked = []
    for c in candidates:
        score = 0
        if metric:
            value = getattr(c, metric)
            if value is None:
                continue
            score += weights[metric] * value
        if has_cb:
            score += weights["cursorbench"] * c.cursorbench_score
        if weights:
            ranked.append({**asdict(c), "score": round(score, 6)})
    ranked.sort(
        key=lambda r: (-r["score"], r["cost_per_task"] or math.inf, r["slug"])
    )
    return ranked, weights


def build_picks(ranked, config):
    if not ranked:
        return []
    top = ranked[0]

    def pick(row, role):
        gap = round(top["score"] - row["score"], 6)
        result = dict(row, role=role, score_gap=gap)
        cost = row["cost_per_task"]
        if cost and top["cost_per_task"]:
            savings = 1 - cost / top["cost_per_task"]
            result["savings_pct"] = round(100 * savings, 1)
            result["score_per_dollar"] = round(row["score"] / cost, 2)
        return result

    picks = [pick(top, "strong")]
    if len(ranked) > 1:
        second = ranked[1]
        gap = round(top["score"] - second["score"], 6)
        close = gap <= config["near_tie_margin"]
        role = "similarly_strong" if close else "next_best"
        picks.append(pick(second, role))
    if not top["cost_per_task"]:
        return picks
    priced = [r for r in ranked if r["cost_per_task"]]
    for role in ("best_value", "cost_efficient", "budget"):
        floor = round(top["score"] - config["cost_margins"][role], 6)
        # Stable min keeps the strongest model at equal cost, including #2.
        choice = min(
            (r for r in priced if r["score"] >= floor),
            key=lambda r: r["cost_per_task"],
        )
        picks.append(pick(choice, role))
    return picks


def compare_seats(ranked, slugs, min_savings):
    comparisons = {}
    for slug in slugs:
        base = next((r for r in ranked if r["slug"] == slug), None)
        if not base or not base["cost_per_task"]:
            continue
        limit = base["cost_per_task"] * (1 - min_savings)
        comparisons[slug] = {
            "score": base["score"],
            "cost_per_task": base["cost_per_task"],
            "upgrades": [
                {
                    k: row[k]
                    for k in ("slug", "family", "score", "cost_per_task")
                }
                for row in ranked
                if row["score"] >= base["score"]
                and row["cost_per_task"] <= round(limit, 8)
            ],
        }
    return comparisons


def recommend(config, snapshot, compare=()):
    sources, records = {}, {}
    for name in SOURCES:
        src = snapshot["sources"].get(name, {})
        age = age_hours(src.get("fetched_at"))
        usable = 0 <= age < config["hard_ttl_hours"]
        if (
            src.get("as_of")
            and age_hours(src["as_of"]) >= config["hard_ttl_hours"]
        ):
            usable = False
        records[name] = src.get("records", {}) if usable else {}
        sources[name] = {
            **{k: v for k, v in src.items() if k != "records"},
            "age_hours": round(age, 1) if math.isfinite(age) else None,
            "usable": bool(records[name]),
        }
    candidates, exclusions = build_candidates(config, **records)
    tasks = {}
    used = set()
    for task in TASKS:
        ranked, weights = rank_candidates(
            candidates, task, config["cursorbench_weight"]
        )
        names = {
            "cursorbench" if m == "cursorbench" else "openrouter"
            for m in weights
        }
        used.update(names)
        stale = any(
            age_hours(sources[n]["fetched_at"]) >= config["soft_ttl_hours"]
            or sources[n]["status"] != "ok"
            for n in names
        )
        notes = []
        if weights and len(ranked) < len(candidates):
            metric = next(m for m in weights if m != "cursorbench")
            missing = len(candidates) - len(ranked)
            notes.append(f"{missing} efforts missing {metric}; not ranked")
        if "engineering_index" in weights:
            notes.append("engineering_index is a coding proxy")
        if len(weights) == 1:
            notes.append("single source; no weighted seat changes")
        if task == "planning" and "intelligence_index" not in weights:
            notes.append(
                "no planning index; coding proxy only"
                if ranked
                else "no planning scores"
            )
        if stale:
            notes.append("stale or failed source refresh")
        confidence = "high"
        if stale or len(weights) < 2:
            confidence = "medium"
        if not ranked or (
            task == "planning"
            and len(weights) == 1
            and "cursorbench" in weights
        ):
            confidence = "low"
        picks = build_picks(ranked, config)
        entry = {"weights": weights, "confidence": confidence, "picks": picks}
        if notes:
            entry["note"] = "; ".join(notes)
        if compare:
            entry["comparisons"] = (
                compare_seats(ranked, compare, config["min_savings"])
                if confidence == "high"
                else {}
            )
        tasks[task] = entry

    coding = tasks["coding"]
    picks = coding["picks"]
    selected = next((p for p in picks if p["role"] == "best_value"), None)
    if not selected and picks:
        selected = picks[0]
    ages = [age_hours(sources[n]["fetched_at"]) for n in used]
    oldest = max(ages, default=0)
    return {
        "selected_model": selected["slug"]
        if selected
        else config["fallback_model"],
        "strong_model": picks[0]["slug"] if picks else None,
        "selected": selected,
        "confidence": coding["confidence"],
        "tasks": tasks,
        "cache": {
            "generated_at": snapshot.get("generated_at"),
            "age_hours": round(oldest, 1) if used else None,
            "used_stale_data": oldest >= config["soft_ttl_hours"],
        },
        "sources": sources,
        "exclusions": exclusions,
        "used_fallback": not picks,
    }


def format_human(rec):
    lines = [f"Recommended: {rec['selected_model']} ({rec['confidence']})"]
    for name, src in rec["sources"].items():
        lines.append(
            f"{name}: {src.get('status', 'missing')}, "
            f"age (hours): {src['age_hours']}"
        )
    if rec["used_fallback"]:
        lines.append("No coding scores; configured fallback.")
    for task, entry in rec["tasks"].items():
        lines.append(f"{task} ({entry['confidence']}): {entry['weights']}")
        if "note" in entry:
            lines.append(entry["note"])
        for pick in entry["picks"]:
            line = f"  {pick['role']}: {pick['slug']} {pick['score']:.2f}"
            if pick["score_gap"]:
                line += f" ({pick['score_gap']:.2f} pts behind strong)"
            if pick["cost_per_task"] is not None:
                line += f" ${pick['cost_per_task']:.2f}/task"
            if "score_per_dollar" in pick:
                line += f" ({pick['score_per_dollar']:.2f} pts/$)"
                if pick["role"] != "strong":
                    line += f" savings vs strong: {pick['savings_pct']}%"
            lines.append(line)
        for slug, comparison in entry.get("comparisons", {}).items():
            upgrades = ", ".join(r["slug"] for r in comparison["upgrades"])
            lines.append(f"  {slug} upgrades: {upgrades or 'none'}")
    return "\n".join(lines)


def collect_unmapped(config, snapshot, limit=20):
    mapped = {
        "cursorbench": {name for _, name, _ in mappings(config)},
        "openrouter": {m["openrouter"] for m in config["models"]},
    }
    output = []
    for name in SOURCES:
        rows = snapshot["sources"].get(name, {}).get("records", {})
        metric = "score" if name == "cursorbench" else "intelligence_index"
        missing = sorted(
            rows.keys() - mapped[name],
            key=lambda k: (-rows[k].get(metric, 0), k),
        )
        output.extend(
            {"source": name, "external_id": key, **rows[key]}
            for key in missing[:limit]
        )
    return output


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=str(DEFAULT_CONFIG_PATH))
    sub = parser.add_subparsers(dest="command", required=True)
    select = sub.add_parser("select", help="Recommend a Cursor model slug")
    select.add_argument("--json", action="store_true")
    select.add_argument("--refresh", action="store_true")
    select.add_argument("--compare", nargs="+", metavar="SLUG", default=[])
    refresh = sub.add_parser("refresh", help="Refresh benchmark cache")
    refresh.add_argument("--json", action="store_true")
    status = sub.add_parser("status", help="Show cache and source status")
    status.add_argument("--unmapped", action="store_true")
    args = parser.parse_args(argv)
    try:
        config = load_config(Path(args.config))
        if args.command == "status":
            snapshot = load_cache()
            if not snapshot:
                print("No cache present.", file=sys.stderr)
                return 1
        else:
            snapshot = ensure_snapshot(
                config, force_refresh=args.command == "refresh" or args.refresh
            )
    except (ConfigError, OSError) as exc:
        print(f"preflight_error: {exc}", file=sys.stderr)
        return 1

    if args.command == "select":
        rec = recommend(config, snapshot, args.compare)
        print(json.dumps(rec, indent=2) if args.json else format_human(rec))
    else:
        result = {"generated_at": snapshot.get("generated_at"), "sources": {}}
        for name, src in snapshot["sources"].items():
            result["sources"][name] = {
                "status": src["status"],
                "record_count": len(src.get("records", {})),
                "fetched_at": src.get("fetched_at"),
            }
        if args.command == "status" and args.unmapped:
            result["unmapped"] = collect_unmapped(config, snapshot)
        print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
