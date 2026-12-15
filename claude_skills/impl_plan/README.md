# Impl Plan

Claude Code skill that turns a task request into a review-hardened
implementation plan before any code is written. See [SKILL.md](SKILL.md) for
the phases, plan template and prompts. Ported from `cursor_skills/impl_plan`;
the model-preflight phase is dropped and every subagent is a Claude model.

## Setup

Install the skill symlink (once, from the repo root):

```bash
ln -sfn "$PWD/claude_skills/impl_plan" ~/.claude/skills/impl-plan
```

Invoke it explicitly with `/impl-plan <task description>` or
`/impl-plan amend <plan> <change>`. The skill has
`disable-model-invocation: true`, so Claude loads it only when named.

Plans are written to `~/.claude/plans/<slug>.plan.md` unless the user names
a path or the repo has a `plans/` or `docs/plans/` directory. Plans longer
than about 400 lines are split: shared intent, context and decisions stay in
`<slug>.plan.md`, and each PR gets `<slug>.pr<n>.md`, so an implementation
session loads only the PR it works on.

The plan and per-PR templates live in `templates/` and the subagent
prompts in `prompts/`. `SKILL.md` holds only the flow, so the planner
loads a template only in the phase that uses it, and each subagent reads
its own prompt file from a short launch message instead of the planner
writing the whole prompt out.

## Models

The planner is the current session's model; the skill never asks to switch.
Subagents are launched with the Agent tool with an explicit `model` and
`effort`:

| Role | Model | Effort |
| --- | --- | --- |
| Code explorers (at most 5 for Project, 2 for Small and Amend) | Haiku 5.5 (`Explore`) | - |
| Small and Amend plan checker | Sonnet 5.5 | medium |
| Panel seat `dev-qa` (code assumptions, sequencing, verification, regressions) | Sonnet 5.5 | high |
| Panel seat `arch-product` (architecture, contracts, data and migration, scope, product assumptions) | Opus 5.5 | medium |
| Strengthener (Phase 3, when more than 5 proposals or new exploration) | Sonnet 5.5 | medium |

Both panel seats get the identical reviewer prompt with a different lens
appended; the 2+ reviewers promotion rule still applies. Opus runs at
`high` only when the draft has more than 8 change areas, a data migration,
spans more than one repository, or the user says `opus=high`, and the skill
says why. Fable is never used unless the user names it.

### Cost

List prices per million tokens (input / output): Haiku 5.5 $0.10 / $0.50,
Sonnet 5.5 $2 / $10, Opus 5.5 $4 / $20. On top of the planner's own
session:

- Small: about one Sonnet run (the plan checker), plus up to 2 cheap Haiku
  explorers.
- Project: Sonnet high + Opus medium for the panel, plus a Sonnet
  strengthener when Phase 3 is delegated, plus up to 5 Haiku explorers.
- Amend: nothing extra for a regroup; one Sonnet check for a rescope.

## Sizes

The skill sizes the task first and picks the review depth; the user can
override the size.

| Size | Review | Plan |
| --- | --- | --- |
| Quick | none | none; the skill offers to do the task directly |
| Small (one or two change areas) | one Sonnet check of the plan against the code | about 150 lines at most; no decision records, milestones or PR descriptions |
| Project | full phases below | full template, split per PR above about 400 lines |
| Amend (`/impl-plan amend <plan> <change>`) | self-review for a regroup, one Sonnet check of the changed sections for a scope change | the existing plan, updated in place with an Amendments entry |

## Phases (Project)

| Phase | Who | Output |
| --- | --- | --- |
| 1 Pre-evaluation | orchestrator + Haiku `Explore` subagents | draft plan: intent, context, change areas, product assumptions, risks, open questions |
| 2 Review | `dev-qa` (Sonnet 5.5 high) and `arch-product` (Opus 5.5 medium) in parallel | findings verified and merged into strengthening proposals |
| 3 Strengthen | orchestrator or one delegated Sonnet subagent | final plan with milestones, tasks grouped into PRs (each with its own intent), review log; split per PR when large |

The user is asked whenever a decision is theirs to own (architecture,
contracts, data shape, conflicting requirements, scope, trade-offs, a
reviewer model that cannot be launched). Routine details become recorded
assumptions instead.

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

- `review-ensemble` reviews a code diff after implementation. `impl-plan`
  reviews the plan before it, so the review panel there is tuned for design
  and risk reading rather than diff reading. Each PR description carries a
  `Plan: <per-PR file>` line; review-ensemble picks it up from the PR body
  (or from `/review-ensemble plan=<file>`) and checks the PR's code
  against that PR's intent and acceptance criteria.
