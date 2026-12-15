# Impl Plan

Cursor skill that turns a task request into a review-hardened implementation
plan before any code is written. See [SKILL.md](SKILL.md) for the phases,
plan template and prompts.

## Setup

Install the skill symlink (once):

```bash
cd impl_plan && ln -sfn "$(pwd)" ~/.cursor/skills/impl-plan
```

Invoke it explicitly with `/impl-plan <task description>`. The skill has
`disable-model-invocation: true`, so the agent loads it only when named.

Requires the [coding-model-preflight](../coding_model_preflight/README.md)
skill to be installed at `~/.cursor/skills/coding-model-preflight`; without
it the skill continues on the current model and marks the plan
`Preflight: unavailable`.

Plans are written to `~/.cursor/plans/<slug>.plan.md` unless the user names
a path. Plans longer than about 400 lines are split: shared intent, context
and decisions stay in `<slug>.plan.md`, and each PR gets
`<slug>.pr<n>.md`, so an implementation chat loads only the PR it works on.
The default planner is GPT-6.3 Astra Medium. Project plans check that
base and the three panel bases once against the planning scores from
preflight. Only an available model scoring at least as well for ≥20%
less per benchmark task may replace a base. Keep the three reviewer
providers distinct and avoid the author model. No automatic changes on
stale or single-source data; a chat switch always needs user approval.
Small and rescope checks start with Sol High and require no extra poll.

Phase 0 shows the resolved default alongside the planning `strong`,
`best_value` and `cost_efficient` picks, grouping roles that name the same
model. Compare the points given up with the dollars saved per benchmark
task. `budget` is opt-in. A tier is an explicit choice, not permission to
replace a standing seat. Any switch and panel conflicts share one question
batch; the panel is checked against the actual author at every effort.

## Sizes

The skill sizes the task first and picks the review depth; the user can
override the size.

| Size | Review | Plan |
| --- | --- | --- |
| Quick | none | none; the skill offers to do the task directly |
| Small (one or two change areas) | one model checks the plan against the code | about 150 lines at most; no decision records, milestones or PR descriptions |
| Project | full phases below | full template, split per PR above about 400 lines |
| Amend (`/impl-plan amend <plan> <change>`) | self-review for a regroup, one-model check of the changed sections for a scope change | the existing plan, updated in place with an Amendments entry |

## Phases (Project)

| Phase | Who | Output |
| --- | --- | --- |
| 0 Preflight | orchestrator | planning tiers compared, author and independent panel resolved |
| 1 Pre-evaluation | orchestrator + `explore` subagents | draft plan: intent, context, change areas, product assumptions, risks, open questions |
| 2 Review | Sonnet 5.5 High, GPT-6.2 Sol High, Gemini 4 Neon Medium or qualifying upgrades in parallel | findings verified and merged into strengthening proposals |
| 3 Strengthen | orchestrator or one delegated subagent | final plan with milestones, tasks grouped into PRs (each with its own intent), review log; split per PR when large |

The user is asked whenever a decision is theirs to own (architecture,
contracts, data shape, conflicting requirements, scope, trade-offs, missing
reviewer models). Routine details become recorded assumptions instead.

Every size except Quick has a product-assumptions gate: behaviour the code
cannot confirm (for example "expired certs can be renewed") is listed as
`confirm with owner` before tasks are written, and stays that way until the
user names who confirmed it.

## Borrowed patterns

- [obra/superpowers](https://github.com/obra/superpowers) `writing-plans` and
  `brainstorming`: announce-at-start, Size the Work, Review Focus, task
  Interfaces (Consumes/Produces), the Self-Review checklist (coverage,
  consistency, "lines that decide nothing", proportion), the execution
  handoff question, "say defaults out loud".
- [alirezarezvani/claude-skills](https://github.com/alirezarezvani/claude-skills)
  `adversarial-reviewer`: severity table with required action, the 2+
  reviewers promotion rule, reviewer anti-patterns.
- [Jeffallan/claude-skills](https://github.com/Jeffallan/claude-skills)
  `architecture-designer`: ADR-style Decisions (Status / Context / Decision /
  Alternatives / Consequences) and the MUST / MUST NOT block.

## Relation to other skills

- `coding-model-preflight` picks the planning and coding models from
  benchmark data.
- `review-ensemble` reviews a code diff after implementation. `impl-plan`
  reviews the plan before it, so the review panel there is tuned for design
  and risk reading rather than diff reading. Each PR description carries a
  `Plan: <per-PR file>` line; review-ensemble picks it up from the PR body
  (or from `/review-ensemble plan=<file>`) and checks the PR's code
  against that PR's intent and acceptance criteria.
