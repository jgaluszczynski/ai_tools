# Claude Code skills

Claude Code ports of the skills in [cursor_skills/](../cursor_skills/),
for a usage-budgeted Claude plan where the only models are Haiku 5.5,
Sonnet 5.5, Opus 5.5, and Fable 5.2.

| Skill | Command | What it does |
| --- | --- | --- |
| [review_ensemble](review_ensemble/README.md) | `/review-ensemble [lite\|mid\|high\|delta] [plan=<path>] [opus=high]` | Multi-seat code review, tiered by complexity rather than size, that reports only high and medium bugs a real caller can trigger |
| [impl_plan](impl_plan/README.md) | `/impl-plan <task>` or `/impl-plan amend <plan> <change>` | Review-hardened implementation plan before coding |
| [batch_review_ensemble](batch_review_ensemble/README.md) | `/batch-review-ensemble [<sha>...\|<a>..<b>\|last=<n>\|pr=<n>] [lite\|mid\|high] [no fix]` | Reviews commits one by one in worktrees, fixes them with subagents, merges the fixes back, then runs lint, tests, and a lite review on the merged branch (Claude only, no Cursor version) |
| [slide_deck](slide_deck/README.md) | `/slide-deck <file.md>\|pr=<n>\|branch=<b>\|diff\|path=<p>\|flow=<what> [theme=dark] [fonts=…]` | Turns Markdown or an implementation (PR, branch, diff, path, flow) into one offline HTML slide deck with notes, a light/dark toggle and an overflow check |
| [catch_up](catch_up/README.md) | say "catch up" / "catch me up" (or `/catch-up`) | Checks live GitHub whether the thread's work is still needed; drops it (closes PR/issues, notifies teammate, stops its processes, settles the thread) or rebases it and gives a 15-second ELI5 status (Claude only) |

`coding_model_preflight` is not ported: it picks models from benchmark data
across vendors, and here the model set is fixed.

## Install

From the repository root, once:

```bash
mkdir -p ~/.claude/skills
ln -sfn "$PWD/claude_skills/review_ensemble" ~/.claude/skills/review-ensemble
ln -sfn "$PWD/claude_skills/impl_plan" ~/.claude/skills/impl-plan
ln -sfn "$PWD/claude_skills/batch_review_ensemble" ~/.claude/skills/batch-review-ensemble
ln -sfn "$PWD/claude_skills/slide_deck" ~/.claude/skills/slide-deck
ln -sfn "$PWD/claude_skills/catch_up" ~/.claude/skills/catch-up
```

Claude Code loads symlinked skill directories; restart a running session
(or start a new one) to see the commands. `impl-plan`,
`batch-review-ensemble` and `slide-deck` set `disable-model-invocation: true`, so they run
only when you type them. `review-ensemble` also runs only when you type
it, with two exceptions under the strict conditions in its SKILL.md ("Who
may start a run"): a `/batch-review-ensemble` run you typed may call it,
and a team-loop dispatcher may start it in a `task/*` worktree with
`caller=team-loop`. `catch-up` is the opposite: its description is the trigger, so writing
"catch up" or "catch me up" starts it.

## Model policy

Prices per million tokens, input / output (snapshot 2026-11):

| Model | Price | Used for |
| --- | --- | --- |
| Haiku 5.5 | $0.10 / $0.50 | edge-case sweep seat, explorers, normalizer, report writer |
| Sonnet 5.5 | $2 / $10 | main reviewer and plan-checker seats; the turn that coordinates a review |
| Opus 5.5 | $4 / $20 | the review validator (low effort; medium in `high`), lead seat in large reviews, architecture seat in project plans; `medium` effort unless the change is very complex or you pass `opus=high` |
| Fable 5.2 | $8 / $40 | never, unless you name it |

Diversity comes from lenses (each seat hunts different bug classes) rather
than from other vendors. Deterministic steps (tier choice, collection,
merge rules, the small-tier report) are Python scripts that cost nothing.

## Differences from the Cursor versions

- No preflight, no non-Claude models, no Bugbot or Security Review seats
  (replaced by `bugs` and `security` lenses).
- Review tiers `lite` / `mid` / `high` / `delta` replace `lite` / `full` /
  `delta`, with cheaper seats in each.
- Every review finding must name its trigger and the real caller that
  reaches it; the validator checks that, and the merge drops a row as
  unreachable only when the validator cites the guard or the empty caller
  search. Low findings are deferred, never in the pick list.
- Rules come from `CLAUDE.md`, `.claude/rules/`, nested `CLAUDE.md`, and
  `AGENTS.md` (Cursor and Copilot rule files still count when present);
  exclusions from `.claude/review-ignore.md`.
- Plans go to `~/.claude/plans/`; reports are printed as a link instead of
  opening in Cursor and TextEdit.
