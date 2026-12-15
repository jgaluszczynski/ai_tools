---
name: coding-model-preflight
description: >-
  Recommend cost-effective Cursor models for coding and planning using 60%
  CursorBench, 40% Artificial Analysis via OpenRouter and CursorBench cost
  per task. Use before substantial coding or planning work, or when asked
  which model to use. Skip trivial edits and explicit model choices.
---

# Coding Model Preflight

Before selecting a model for substantial coding or planning work, run from
this skill directory:

```bash
python3 scripts/preflight.py select --json
```

## Use the result

1. Pick the task:
   - `tasks.coding` for implementation, refactor, debugging, test generation,
     and code review.
   - `tasks.planning` for analysis, architecture, and plan writing before
     code. Plan-then-implement work uses planning for the plan and coding for
     the edits.
2. Choose by `role` in that task's `picks`, not array position. `strong`
   is the score ceiling (`strong_model` at the top level is coding only);
   `similarly_strong` or `next_best` is the runner-up. The value tiers
   minimize dollars per CursorBench task within a quality margin of `strong`:
   - `best_value` (4 points): default for substantial work. `selected_model`
     is this coding pick when priced.
   - `cost_efficient` (7): repeated work with independent verification.
   - `budget` (12): only low-risk work or an explicit cost-first request.
   - Prefer `strong` for maximum-quality requests. Respect a calling
     skill's seat policy over these general defaults.
3. Use exact slugs in `available_subagent_models`. If unavailable, try the
   next tighter value tier, then `strong`, then the runner-up. Do not
   guess a successor, launch a duplicate seat or override a user choice.
4. Compare the recommendation to `strong` once: `score`, `score_gap`
   (points behind), `cost_per_task`, `savings_pct`, confidence, weights,
   snapshot age and any `note`. When presenting tiers, group roles sharing
   a slug. `score_per_dollar` is context, never a ranking rule. These are
   proxies, not review recall or a bill. Do not ask to switch chats for
   routine savings.
5. With stale, failed, single-source or fallback data, disclose the limit;
   don't automatically change an existing model. No price means no
   savings claim. Pass the resolved slug to delegated work.

## Recurring seats

Run `select --json --compare <base-slug> ...` once per workflow. Read
`tasks.<task>.comparisons[base].upgrades` in order. Only fresh two-source
comparisons qualify: at least the base score and at least 20% cheaper
per task. Take the first available option that respects the caller's
independence and pinning rules. Absent comparison or empty list: keep
the base. A value tier alone is **not** evidence to replace a seat.

## Review churn

These scores do not predict pull-request comment volume. If a cheaper
choice causes repeated rework on recent PRs, report the evidence and
recommend a tighter tier. Judge savings over the completed change.

If the user explicitly selected a model, do not override them. Offer the
preflight result only on request.

## Maintenance

If important slugs appear in `exclusions` or `status --unmapped` shows a new
top external model, suggest updating [config.json](config.json). See
[README.md](README.md) for mapping instructions.
