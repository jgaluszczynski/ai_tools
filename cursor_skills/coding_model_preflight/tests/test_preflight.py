"""Offline tests for the two benchmark adapters, model policy and cache."""

from __future__ import annotations

import json
import os
import sys
from datetime import timedelta
from pathlib import Path

import pytest

SCRIPT_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import preflight as pf  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
ASTRA = "gpt-6.3-astra"
SOL = "gpt-6.2-sol"
OPUS = "claude-opus-5-5-medium"


@pytest.fixture
def config():
    return pf.load_config(pf.DEFAULT_CONFIG_PATH)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")

    def unexpected(*args, **kwargs):
        pytest.fail("unexpected network request")

    monkeypatch.setattr(pf, "http_get", unexpected)


@pytest.fixture
def snapshot(config, monkeypatch):
    rows = [
        ("openai/gpt-6.3-astra-20261211", 68, 64),
        ("openai/gpt-6.2-sol-20261117", 61, 57),
        ("google/gemini-4-neon-20261118", 67, 62),
        ("anthropic/claude-opus-5.5-20260921", 65, 59),
        ("anthropic/claude-sonnet-5.5-20260928", 59, 55),
        ("vendor/new", 85, 82),
    ]

    def fetch(url, timeout, max_bytes, headers=None):
        if url == pf.CURSORBENCH_URL:
            assert headers is None
            return (FIXTURES / "cursorbench.html").read_bytes()
        assert url == pf.OPENROUTER_URL
        assert headers == {"Authorization": "Bearer test"}
        data = [
            {
                "model_permaslug": name,
                "coding_index": None,
                "engineering_index": eng,
                "intelligence_index": iq,
            }
            for name, eng, iq in rows
        ]
        return json.dumps({"data": data}).encode()

    monkeypatch.setattr(pf, "http_get", fetch)
    return pf.refresh_cache(config, None)


def roles(task):
    return {p["role"]: p["slug"] for p in task["picks"]}


def test_config_maps_real_efforts(config):
    mapping = {name: slug for slug, name, _ in pf.mappings(config)}
    assert mapping["Gemini 4 Neon Extra High"] == "gemini-4-neon-xhigh"
    assert mapping["Haiku 5.5 Medium"] == "claude-haiku-5-5-thinking-medium"
    assert mapping["GPT-6.2 Sol Medium"] == f"{SOL}-medium"
    assert config["fallback_model"] in mapping.values()


@pytest.mark.parametrize("key", ["cursorbench_weight", "min_savings"])
@pytest.mark.parametrize("bad", [-0.1, 0, 1, 1.1])
def test_invalid_fractions(config, key, bad, tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({**config, key: bad}))
    with pytest.raises(pf.ConfigError, match=key):
        pf.load_config(path)


def test_duplicate_slug(config, tmp_path):
    config["models"].append(config["models"][0])
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config))
    with pytest.raises(pf.ConfigError, match="Duplicate"):
        pf.load_config(path)


def test_cursorbench_table_not_just_chart(snapshot):
    rows = snapshot["sources"]["cursorbench"]["records"]
    assert rows["GPT-6.3 Astra Max"] == {"score": 67.7, "cost_per_task": 11.36}
    assert rows["Sonnet 5.5 High"]["cost_per_task"] == 1.41
    assert "New & Unknown" in rows
    assert "Invalid cost" not in rows
    assert "Invalid score" not in rows


def test_openrouter_indices_and_token_price(monkeypatch):
    body = (FIXTURES / "openrouter_coding.json").read_bytes()
    monkeypatch.setattr(pf, "http_get", lambda *a, **k: body)
    rows, as_of = pf.fetch_openrouter("test", 10, 100000)
    assert len(rows) == 4
    assert rows["anthropic/claude-opus-5"] == {
        "coding_index": 69.4,
        "intelligence_index": 70.0,
        "output_price_per_million": 75.0,
    }
    assert as_of == "2026-09-11T09:00:00.000Z"


@pytest.mark.parametrize("body", [b"not a table", b"{}", b'{"data":[]}'])
def test_bad_schema_fails_closed(monkeypatch, body):
    monkeypatch.setattr(pf, "http_get", lambda *a, **k: body)
    with pytest.raises(pf.SourceError):
        pf.fetch_cursorbench(10, 10000)
    with pytest.raises(pf.SourceError):
        pf.fetch_openrouter("test", 10, 10000)


def test_weighting_and_effort_costs(config, snapshot):
    rec = pf.recommend(config, snapshot, [OPUS])
    coding, planning = (rec["tasks"][k] for k in pf.TASKS)
    assert coding["weights"] == {"cursorbench": 0.6, "engineering_index": 0.4}
    assert "proxy" in coding["note"]
    assert planning["weights"] == {
        "cursorbench": 0.6,
        "intelligence_index": 0.4,
    }
    assert coding["picks"][0]["score"] == 67.82
    assert planning["picks"][0]["score"] == 66.22
    assert rec["strong_model"] == f"{ASTRA}-max"
    assert rec["selected_model"] == f"{ASTRA}-high"
    assert rec["selected"]["savings_pct"] == 62.4
    assert rec["selected"]["score_gap"] == 3.36
    assert rec["selected"]["score_per_dollar"] == 15.1
    assert roles(coding) == {
        "strong": f"{ASTRA}-max",
        "similarly_strong": "gemini-4-neon-xhigh",
        "best_value": f"{ASTRA}-high",
        "cost_efficient": f"{ASTRA}-medium",
        "budget": f"{SOL}-high",
    }
    assert roles(planning)["next_best"] == "gemini-4-neon-xhigh"
    assert coding["comparisons"][OPUS]["score"] == 56.0
    assert planning["comparisons"][OPUS]["score"] == 53.6
    for task in (coding, planning):
        for pick in task["picks"]:
            assert pick["score_gap"] == pytest.approx(
                task["picks"][0]["score"] - pick["score"]
            )
            cost = pick["cost_per_task"]
            assert pick["savings_pct"] == round(100 * (1 - cost / 11.36), 1)
            assert pick["score_per_dollar"] == round(pick["score"] / cost, 2)
        first = task["comparisons"][OPUS]["upgrades"][0]
        assert first["slug"] == f"{ASTRA}-medium"
        assert first["cost_per_task"] == 1.86


def test_coding_index_when_available_and_distinct_planning(config, snapshot):
    aa = snapshot["sources"]["openrouter"]["records"]
    for key, row in aa.items():
        row["coding_index"] = 90 if "sol-" in key else 50
    rec = pf.recommend(config, snapshot)
    coding = rec["tasks"]["coding"]
    assert coding["weights"] == {"cursorbench": 0.6, "coding_index": 0.4}
    assert roles(coding)["strong"] == f"{SOL}-high"
    assert roles(rec["tasks"]["planning"])["strong"] == f"{ASTRA}-max"


def test_no_mixed_score_scales(config, snapshot):
    aa = snapshot["sources"]["openrouter"]["records"]
    del aa["openai/gpt-6.3-astra-20261211"]["engineering_index"]
    task = pf.recommend(config, snapshot)["tasks"]["coding"]
    assert roles(task)["strong"] == "gemini-4-neon-xhigh"
    assert "missing engineering_index" in task["note"]


def test_second_is_eligible_and_price_ties_prefer_quality(config):
    ranked = [
        {"slug": "top", "score": 80, "cost_per_task": 10},
        {"slug": "second", "score": 76, "cost_per_task": 2},
        {"slug": "third", "score": 75, "cost_per_task": 2},
        {"slug": "weak", "score": 67.99, "cost_per_task": 0.01},
    ]
    picks = pf.build_picks(ranked, config)
    assert [p["slug"] for p in picks[2:]] == ["second"] * 3


def test_exact_swap_threshold_and_no_quality_trade(config):
    rows = [
        dict(slug=slug, family=slug, score=score, cost_per_task=cost)
        for slug, score, cost in [
            ("expensive", 95, 8.01),
            ("better", 90, 7),
            ("base", 80, 10),
            ("equal", 80, 8),
            ("weaker", 79.99, 1),
        ]
    ]
    result = pf.compare_seats(rows, ["base", "missing"], config["min_savings"])
    assert "missing" not in result
    assert [r["slug"] for r in result["base"]["upgrades"]] == [
        "better",
        "equal",
    ]


def test_no_key_keyless_cursorbench(config, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY")
    body = (FIXTURES / "cursorbench.html").read_bytes()
    monkeypatch.setattr(pf, "http_get", lambda *args: body)
    snapshot = pf.refresh_cache(config, None)
    rec = pf.recommend(config, snapshot, [OPUS])
    assert rec["sources"]["openrouter"]["status"] == "not_configured"
    assert rec["confidence"] == "medium"
    assert rec["tasks"]["coding"]["weights"] == {"cursorbench": 1}
    assert rec["tasks"]["coding"]["comparisons"] == {}
    assert rec["tasks"]["planning"]["confidence"] == "low"
    assert not rec["used_fallback"]


def test_openrouter_only_no_fake_efforts_or_costs(config, snapshot):
    del snapshot["sources"]["cursorbench"]
    task = pf.recommend(config, snapshot, [OPUS])["tasks"]["coding"]
    assert task["weights"] == {"engineering_index": 1}
    assert task["confidence"] == "medium"
    assert task["comparisons"] == {}
    assert list(roles(task).values()) == [
        f"{ASTRA}-max",
        "gemini-4-neon-xhigh",
    ]
    assert all(p["cost_per_task"] is None for p in task["picks"])
    for pick in task["picks"]:
        assert "score_per_dollar" not in pick
        assert "savings_pct" not in pick


def test_no_data_uses_fallback(config):
    rec = pf.recommend(config, {"sources": {}})
    assert rec["selected_model"] == config["fallback_model"]
    assert rec["strong_model"] is None
    assert rec["used_fallback"] and rec["confidence"] == "low"
    assert not any(task["picks"] for task in rec["tasks"].values())


def test_partial_failure_preserves_age_then_expires(
    config, snapshot, monkeypatch
):
    cb = snapshot["sources"]["cursorbench"]
    cb["fetched_at"] = (pf.utc_now() - timedelta(hours=20)).isoformat()

    def fail(*args):
        raise pf.SourceError("timeout")

    monkeypatch.setattr(pf, "fetch_cursorbench", fail)
    updated = pf.refresh_cache(config, snapshot)
    rec = pf.recommend(config, updated, [OPUS])
    assert rec["sources"]["cursorbench"]["status"] == "timeout"
    assert rec["cache"]["age_hours"] == 20
    assert rec["cache"]["used_stale_data"]
    assert rec["tasks"]["coding"]["comparisons"] == {}
    assert rec["selected"]["cost_per_task"] == 4.27
    cb["fetched_at"] = (pf.utc_now() - timedelta(hours=73)).isoformat()
    expired = pf.recommend(config, updated)
    assert not expired["sources"]["cursorbench"]["usable"]
    assert expired["selected"]["cost_per_task"] is None


def test_recent_fetch_does_not_revive_expired_upstream_data(config, snapshot):
    old = pf.utc_now() - timedelta(hours=73)
    snapshot["sources"]["openrouter"]["as_of"] = old.isoformat()
    rec = pf.recommend(config, snapshot, [OPUS])
    assert rec["sources"]["openrouter"]["usable"] is False
    assert rec["tasks"]["coding"]["weights"] == {"cursorbench": 1}
    assert rec["tasks"]["coding"]["comparisons"] == {}


def test_read_only_cache_keeps_live_results(config, snapshot, monkeypatch):
    def denied(_):
        raise PermissionError("read-only")

    monkeypatch.setattr(pf, "write_cache", denied)
    result = pf.refresh_cache(config, None)
    assert pf.recommend(config, result)["selected_model"] == f"{ASTRA}-high"


def test_cache_ttl_and_all_failed_refresh(config, snapshot, monkeypatch):
    def fail(*args):
        raise pf.SourceError("timeout")

    monkeypatch.setattr(pf, "fetch_cursorbench", fail)
    monkeypatch.setattr(pf, "fetch_openrouter", fail)
    assert pf.ensure_snapshot(config) == snapshot
    old = (pf.utc_now() - timedelta(hours=20)).isoformat()
    snapshot["generated_at"] = old
    pf.write_cache(snapshot)
    updated = pf.ensure_snapshot(config)
    assert updated["generated_at"] == old
    assert all(s["status"] == "timeout" for s in updated["sources"].values())
    assert not list(pf.cache_path().parent.glob("*.tmp"))


@pytest.mark.parametrize("value", ["{", '{"schema_version":2,"sources":{}}'])
def test_old_or_corrupt_cache_is_ignored(value):
    pf.cache_path().parent.mkdir()
    pf.cache_path().write_text(value)
    assert pf.load_cache() is None


def test_load_dotenv(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text('OPENROUTER_API_KEY="from-dotenv"\n')
    pf.load_dotenv(path)
    assert os.environ["OPENROUTER_API_KEY"] == "test"
    monkeypatch.delenv("OPENROUTER_API_KEY")
    pf.load_dotenv(path)
    assert os.environ["OPENROUTER_API_KEY"] == "from-dotenv"


def test_cli(snapshot, capsys):
    assert pf.main(["select", "--json", "--compare", OPUS]) == 0
    rec = json.loads(capsys.readouterr().out)
    assert rec["selected"]["role"] == "best_value"
    assert rec["tasks"]["coding"]["comparisons"][OPUS]["upgrades"]
    assert pf.main(["status", "--unmapped"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert {r["external_id"] for r in status["unmapped"]} == {
        "New & Unknown",
        "vendor/new",
    }
    assert pf.main(["select"]) == 0
    output = capsys.readouterr().out
    assert "$4.27/task" in output
    assert "15.10 pts/$" in output
    assert "3.36 pts behind" in output


def test_main_invalid_config_exit_code(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{}")
    assert pf.main(["--config", str(bad), "select"]) == 1
