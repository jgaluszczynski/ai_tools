# Coding Model Preflight

Recommend Cursor model slugs from public benchmark data, split by task.

## Tasks and roles

`select --json` returns `tasks.coding` and `tasks.planning`. Each score is
`0.60 × CursorBench percentage + 0.40 × Artificial Analysis index`. These
are point values, not ranks. The mix is a preference, not a probability.

- [CursorBench](https://cursor.com/cursorbench) provides the exact effort's
  score and average USD/task from the server-rendered table. The chart
  alone hides some models. No browser or private endpoint is needed.
- [Artificial Analysis](https://artificialanalysis.ai) via OpenRouter supplies
  a family-level signal, often measured at maximum effort. Coding uses
  `coding_index` or the broader `engineering_index`, whichever covers more
  mapped families (coding wins ties). Planning uses `intelligence_index`.
  `weights` identifies the metric; a proxy is flagged in `note`.
- Compare only like scores. With both feeds, rows missing the chosen index
  are not mixed into the weighted ranking. With just one usable signal for
  a task, it gets 100%, confidence drops, and automatic swaps stop.
  CursorBench-only planning is a low-confidence coding proxy. Without
  CursorBench, show one reference effort per family and no cost tiers.
  With no coding data, `used_fallback` is true and `selected_model` is
  the configured fallback, not a measured winner.

| Role | Rule |
| --- | --- |
| `strong` | Highest task score, then lowest task cost, then slug. |
| `similarly_strong` | Next score, within `near_tie_margin` of strong. Labeled `next_best` when the gap is larger. |
| `best_value` | Cheapest within 4 points of strong; default coding `selected_model`. |
| `cost_efficient` | Cheapest within 7 points; repeated, verified work. |
| `budget` | Cheapest within 12 points; opt-in for low-risk work. |

All ranks including the runner-up compete in every price band. Equal costs
prefer higher scores; roles may coincide. The top-level `selected_model`
and `strong_model` are coding shortcuts. `strong_model` is null without
coding scores. For planning, read `tasks.planning.picks` by `role`.

Every pick has `score_gap` (points behind that task's `strong`). Priced
picks also report `savings_pct` relative to `strong` (negative means more
expensive) and `score_per_dollar` (score divided by `cost_per_task`).
The ratio is descriptive: a very cheap model can score well per dollar
and still miss the quality floor. Neither metric uses token prices.
`output_price_per_million` is metadata only, not a task cost or a bill.

`--compare` is stricter. For each supplied base, `comparisons[slug]`
lists `upgrades` in score order with **no score loss** and at least
`min_savings` (20%) lower task cost. A missing baseline, unavailable
source or stale result cannot authorize a swap. Callers must still check
the session's available slugs, user choices and reviewer independence.

## Setup

1. Optional but recommended: create a free [OpenRouter](https://openrouter.ai/)
   API key. Either place it in `.env` in this directory (loaded automatically)
   or export it in your shell:

   ```bash
   echo 'OPENROUTER_API_KEY="sk-or-..."' > .env
   # or: export OPENROUTER_API_KEY="sk-or-..."
   ```

   Without a key the tool can still use CursorBench.

2. Install the skill symlink (once):

   ```bash
   ln -sf "$(pwd)" ~/.cursor/skills/coding-model-preflight
   ```

## Usage

From this directory:

```bash
python3 scripts/preflight.py select --json
python3 scripts/preflight.py select --json --compare claude-opus-5-5-medium
python3 scripts/preflight.py refresh
python3 scripts/preflight.py status --unmapped
```

Cache location: `~/.cache/coding-model-preflight/snapshot.json` (or
`$XDG_CACHE_HOME/coding-model-preflight/snapshot.json`). Refresh after
12 hours or use `select --refresh`. A failed fetch retains that feed's
last good rows and timestamp. Rows expire independently after 72 hours.
`cache.age_hours` is the oldest feed used, not the last successful poll.
`confidence` describes source coverage and freshness, not model quality.
The versioned snapshot ignores caches from earlier schemas.

## Maintaining model mappings

Cursor slugs in `config.json` must be mapped manually to external benchmark
identifiers:

- `slug`: exact Cursor base before the effort suffix.
- `cursorbench`: exact table name before the effort label.
- `efforts`: only confirmed session suffixes, starting with the effort
  measured by Artificial Analysis. `xhigh` maps to `Extra High`.
- `openrouter`: exact dated `model_permaslug` from the benchmarks API.

Run `python3 scripts/preflight.py status --unmapped` after a refresh to see top
external models that are not yet mapped. Add IDs to the matching Cursor slug.

Do not assign another model's score to an unmeasured successor. Verify
new mappings with `select --refresh --json` and the session model list.
