# Review Ensemble (Claude Code)

Claude Code skill that reviews a diff with one to five seats in parallel,
each with its own lens (bugs, contracts, security, edge-case sweep, or a
cross-file lead), validates every candidate with an independent model that
must quote the real caller, applies the merge rules with a script, and
ends with a deduplicated findings table, exact fixes, and a one-line
`Fix: ... / Skip: ...` pick list.

Ported from [cursor_skills/review_ensemble](../../cursor_skills/review_ensemble/README.md),
which runs on Cursor's unlimited model allowlist. This version uses only
Claude models and is built for a usage-budgeted plan. See
[SKILL.md](SKILL.md) for the run steps, [prompts/](prompts/) and
[lenses/](lenses/) for what each stage is told, [scripts/](scripts/) for
tier selection (`select_mode.py`), collection (`collect.py`) and the merge
rules (`merge.py`).

## Setup

From the repository root, once:

```bash
mkdir -p ~/.claude/skills
ln -sfn "$PWD/claude_skills/review_ensemble" ~/.claude/skills/review-ensemble
```

Invoke it with `/review-ensemble`, optionally followed by `lite`, `mid`,
`high`, `delta`, `plan=<path>`, `opus=high|medium`, `uncommitted`, or
`base=<rev>` (diff against that revision; never selects `delta`, and a
later run never takes a delta from it). It runs only when you name it. The
one exception: [batch_review_ensemble](../batch_review_ensemble/README.md)
calls it once per commit, and only when every condition in "Who may start
a run" in [SKILL.md](SKILL.md) holds. Those runs carry
`caller=batch-review-ensemble`, never ask you anything, and hand back a
result file instead of a pick list.

Standing exclusions go in `.claude/review-ignore.md` (per repo) or
`~/.claude/review-ignore.md` (every repo), one item per line.

## Tiers and cost

| Tier | Picked when | Seats | Validator | Report |
| --- | --- | --- | --- | --- |
| `lite` | complexity score 0-4, no sensitive paths, < 3 risky hits | Sonnet medium (general) | Opus low | script |
| `mid` | score 5-10, sensitive paths, or a lite diff with 3+ risky hits | Sonnet high (bugs + contracts + security), Haiku high (sweep) | Opus low | Haiku merger |
| `high` | score 11+ | Opus medium/high (lead), Sonnet high (bugs), Sonnet medium (contracts), Sonnet medium (security, sensitive paths only), Haiku high (sweep) | Opus medium (Haiku normalizer first) | Haiku merger |
| `delta` | second round on the same branch | lite seats on the delta (mid seats when it scores 5+, is sensitive, or is risky) + a status for every earlier item | Opus low | script / Haiku |

Prices per million tokens, input / output: Haiku 5.5 $0.10 / $0.50,
Sonnet 5.5 $2 / $10, Opus 5.5 $4 / $20, Fable 5.2 $8 / $40 (snapshot
2026-11). Rough cost per run, in units of one Sonnet-medium review:
lite and delta about 1.5-2, mid about 3.5, high about 7-8. These are
estimates from seat counts and prices, not measurements.

The complexity score measures what makes a change hard to review rather
than how long it is. A 600-line rename or reformat scores 0. A 10-line
change to a function that 30 other files call, with a new parameter, is
`high`. Points:

| Signal | Points |
| --- | --- |
| Changed lines (renames and whitespace excluded, tests at half) | 1 per 50, at most 6 |
| Decision points added (`if`, `for`, `while`, `case`, `catch`, `&&`, `\|\|`, ...) | 1 per 2, at most 8 |
| Files outside the diff that reference a changed symbol | 3+: 2, 10+: 4, 25+: 7 |
| Changed or removed definition that other files call | 3 each, at most 6 |
| Contract file (schema, API spec, package manifest, `__init__.py`) | 3 |
| 3+ risky hits | 3 |
| 20+ logic lines and no test file changed | 2 |
| File with a `high` finding in an earlier review of any branch | 2 each, at most 4 |

Risky hits are changed lines or paths about locks, threads, atomics,
transactions, migrations, caching, or retries. Prose files (`.md`, `.rst`,
`.txt`, ...), lockfiles and whole-file deletions are reviewed but never
score.

### Team-loop mode

An agent-team dispatcher can review a task's draft PR between fix rounds
with `claude -p "/review-ensemble caller=team-loop repo=<worktree>
result=<file> plan=<task file>"`. It runs only in a `task/*` worktree of a
repository that has `orchestrator/rules.yml`, writes its result under
`<git common dir>/team-loop/`, asks nothing, and never applies fixes. See
"Who may start a run" in SKILL.md.

The coordinating turn (running the scripts, launching seats, printing the
summary) runs on Sonnet at medium effort through the skill's `model` and
`effort` frontmatter, whatever model your session uses. Applying the fixes
afterwards happens in your next turn, on your session's model.

The Opus lead runs at `medium` effort unless you pass `opus=high` or at
least two very-high-complexity signals hold (over 1500 lines; over 25
files across 3+ top-level directories; locks, threads, transactions,
migrations, caching, or retries in the changed lines; sensitive paths).
Fable is never used unless you pass `model=fable`.

## What gets reported

Only `high` and `medium` defects that can happen in real use. Each finding
carries a `trigger` (the inputs or state) and a `reach` (the caller or
entry point that delivers them and why its guards do not stop it). The
validator checks the reach against the code and returns `reachable`. A
`reachable: false` verdict drops the row only when it cites what blocks
the path (`blocked_by`: the guard's `path:line`, or the caller searches
that came back empty). Without that citation, a `high` or multi-reviewer
row stays, flagged `reach not confirmed`, so a validator that simply
missed the caller cannot delete a real bug.
Out by design: inputs the types, schema, framework, or an upstream
validator rule out; code without callers; impossible states; races without
concurrency; future misuse; style; anything lint catches. Rows the
validator grades `low` go to the `Deferred:` line, not the pick list.

## Why these choices

- **Lenses instead of vendors.** The Cursor version got diversity from
  four model families. Here every seat is Claude, so seats split the bug
  classes instead (bugs, contracts, security, sweep, lead) and read
  different code first. A Haiku sweep seat costs about 1/20 of a Sonnet
  seat and adds recall on edge cases; the validator removes its noise.
- **Validator off the seated model and effort, never Haiku.** A model
  favors findings it produced. The validator never sees reviewer names,
  and in `lite`, `mid`, and `delta` it is a model no seat uses (Opus low).
  In `high` every model is seated, so the validator is Opus medium with
  anonymized, deduplicated candidates. It decides alone on every
  single-reviewer finding and has to trace callers, the hardest call in
  the pipeline, so the cheapest model never holds that gate.
- **No Bugbot or Security Review.** The built-in `/code-review` and
  `/security-review` commands run in the main conversation, cannot write
  to the run directory, and cannot be pinned to a model or effort.
  Embedding them would double the spend. The `bugs` and `security` lenses
  cover their bug classes; both commands stay available on their own.
- **Scripts over models where judgment is not needed.** Tier selection,
  collection, the merge rules, and the lite/delta report are deterministic
  Python (zero tokens, covered by `tests/`). Models run only for review,
  validation, deduplication in `high`, and fix write-ups in `mid`/`high`.
- **No preflight.** The model set is fixed, so the Cursor preflight skill
  (benchmark-driven model selection) is not ported.

The research behind the validator, the file-based pipeline, and the
Copilot-style inputs is in the [Cursor README](../../cursor_skills/review_ensemble/README.md#why-a-validator)
and applies unchanged.

## Tests

```bash
poetry run pytest claude_skills/review_ensemble/tests
```
