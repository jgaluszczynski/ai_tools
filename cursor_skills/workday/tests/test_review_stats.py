import json
from datetime import datetime, timedelta, timezone

import review_stats
import workday


def save(name, group, issues, age_days=0, repo="o/r"):
    recorded = datetime.now(timezone.utc) - timedelta(days=age_days)
    path = review_stats.records_dir() / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "recorded_at": recorded.isoformat(),
                "repo": repo,
                "group": group,
                "models": ["opus", "sol"],
                "issues": issues,
            }
        )
    )


def issue(outcome, *models, severity="medium"):
    return {"models": list(models), "outcome": outcome, "severity": severity}


def test_counts_unique_shared_and_rejected(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    save(
        "a",
        "local",
        [
            issue("kept", "opus", "sol", severity="high"),
            issue("on_pr", "opus"),
            issue("validator_dropped", "sol"),
            issue("single_low", "sol"),
        ],
    )
    save("b", "pr", [issue("kept", "sol")], repo="o/other")
    save("old", "pr", [issue("kept", "opus")], age_days=30)

    assert workday.main(["review-stats"]) == 0

    out = capsys.readouterr().out
    every, pr, local = out.split("## ")[1:]
    assert "2 runs in 2 repos. 3 confirmed findings" in every
    assert "| opus | 2 | 2 | 2 | 0 | 100% | 1 | 1 | 1.0 |" in every
    assert "| sol | 2 | 4 | 2 | 1 | 67% | 1 | 1 | 1.0 |" in every
    assert "| opus + sol | 1 | 2 |" in every
    assert "1 runs in 1 repos. 1 confirmed" in pr
    assert "1 runs in 1 repos. 2 confirmed" in local


def test_all_time_and_no_runs(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    assert workday.main(["review-stats"]) == 0
    assert capsys.readouterr().out.count("No runs.") == 3

    save("old", "own_pr", [issue("kept", "opus")], age_days=30)
    assert workday.main(["review-stats", "--days", "0"]) == 0
    out = capsys.readouterr().out
    assert "1 runs in 1 repos" in out
    assert out.count("No runs.") == 2
    assert not (tmp_path / "Library").exists()
