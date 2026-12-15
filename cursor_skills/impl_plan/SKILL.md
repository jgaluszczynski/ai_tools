---
name: impl-plan
description: >-
  Produces a review-hardened implementation plan before any code is written.
  Sizes the task first and picks the review depth: quick tasks get no plan,
  small ones a short plan checked by one model, projects the full flow
  (coding-model-preflight, code exploration, change areas, coding and product
  assumptions, risks and decisions from dev, QA and PM/PO perspectives, a
  multi-model panel review, milestones, PR-grouped tasks, one plan file per
  PR for large plans, execution handoff). `/impl-plan amend <plan>` updates
  part of an existing plan without re-exploring. Use when the user asks to
  plan a task, feature, refactor or migration, wants a plan challenged before
  coding, wants an existing plan regrouped or rescoped, or names this skill.
disable-model-invocation: true
---

# Impl Plan

Size the work, then run the flow that size needs. Every flow ends in a gate.
The output is a plan file, not code.

**Announce at start:** "I'm using the impl-plan skill; the output is a
reviewed plan, not code."

## Must / must not

MUST: keep the subject request's wording as the intent; write every default
you take into the plan and say it to the user (a default they never heard is
one they could not reject); verify every reviewer finding against the code
before acting on it; record every finding's fate (applied, rejected, noted,
dismissed); list every product assumption with its status before tasks are
written; stop at the handoff.

MUST NOT: edit source files, start implementation or open pull requests;
write code or function bodies into the plan; change a Decision with Status
`decided (user)` or an Assumption marked `(user)` without asking again; mark
a product assumption confirmed unless the user says who confirmed it; drop a
finding silently; over-specify for hypothetical scale or needs the request
does not name.

## Size and route

Size the work from the request before Phase 0, say the size in plain words,
and let the user override it. If it grows mid-way, stop, say so, and step up
a size; never step down silently.

| Size | When | Flow |
| --- | --- | --- |
| Quick | One obvious edit, nothing to decide | No plan. Say this skill is overkill and offer to do it directly. Stop. |
| Small | One or two change areas, no decision that needs a record (architecture, public contract, data shape, migration) | [Small flow](#small-flow): one-model check, plan of about 150 lines at most |
| Project | Anything else | Phases 0-3 below |
| Amend | Invocation is `/impl-plan amend <plan path> <change>` | [Amend flow](#amend-flow) |

A Small plan that cannot fit in about 150 lines, or that needs a Decision
record, is a Project: step up.

## Terminology and question lifecycle

Reviewers return **findings**; the orchestrator turns accepted findings into
**proposals** (edits to the plan). **Assumptions** are coding defaults the
panel may challenge against the code. **Product assumptions** define
behaviour the code cannot confirm (for example "expired certs can be
renewed"); only the user or a named owner can confirm them. **Decisions**
are ADR-style records for choices that matter (architecture, contracts, data
shape, migration, trade-offs, scope); Small plans have none.

**Open questions** holds only questions not yet asked. At every gate, each
answered question becomes a Decision with Status `decided (user)` (in a
Small plan, an Assumption marked `(user)`); a question answered "you decide"
or left unanswered becomes a Decision with Status `pending` whose Decision
field holds the default taken (in a Small plan, an Assumption marked
`(default)`). Nothing stays in Open questions after a gate. "Decisions
pending" means records with Status `pending`.

## Ask-the-user rule

Stop and ask (with `AskQuestion` when available, otherwise inline) whenever a
step produces a decision the user must own:

- architecture or public-contract choice, data model or migration shape
- conflicting or mutually exclusive requirements
- scope that can be read two ways leading to materially different work
- a security, backward-compatibility or performance trade-off
- a product assumption (ask whether it is confirmed, and by whom)
- a task too large for one plan (see Phase 1 step 6)

Batch all pending questions into one call per gate, then apply the question
lifecycle to every answer. Never block on a question that has a safe
default. Routine details are not questions: pick a default and record it
under **Assumptions**.

## Product-assumptions gate

Runs in every flow except Quick, before any task is written. List every
assumption that defines user-visible or business behaviour and that the code
cannot confirm: what users may do, what happens on expiry, failure or
retry, who owns a resource, which limits apply. Code shows what is built,
not what the owner wants; "the code allows it" is not confirmation. Write
each as `P<n>` with Status `confirm with owner`. Ask about all of them in
the gate's question batch; a P becomes `confirmed (<who>)` only when the
user names who confirmed it (themselves included). A task that relies on an
unconfirmed P lists it under `Depends on`, and the handoff repeats every P
still marked `confirm with owner`.

## Phase 0 - Model preflight and panel check

Project flow only. Run once from `~/.cursor/skills/coding-model-preflight`:

```bash
python3 scripts/preflight.py select --json --compare \
  gpt-6.3-astra-medium claude-sonnet-5-5-high gpt-6.2-sol-high gemini-4-neon-medium
```

1. The planning base for chat and Phase 3 is `gpt-6.3-astra-medium`.
   Resolve it first, then the [panel](#panel), against exact slugs in
   `available_subagent_models`. User-selected models are pinned.
2. For each unpinned base, use `tasks.planning.comparisons[base]`, not
   coding picks. Take the first available `upgrades` row that preserves
   three different panel providers, avoids other seats' reserved models
   and keeps reviewers independent of the planner (exclude other efforts
   of the same model). Otherwise keep the base. Upgrades require fresh
   two-source data, at least the base score and ≥20% lower cost/task.
   A new `strong` or `cost_efficient` alone cannot justify a switch.
3. Missing script, failed or malformed output, stale or single-source
   result, or no measured planner: stay on the current chat, keep panel
   bases, record `Preflight: unavailable` and explain why. If the planner
   slug isn't available, stay on the current chat and inherit for Phase 3.
4. **One gate, one question batch.** With fresh measured data and no
   planner pin, show the resolved planner as the default alongside
   `strong`, `best_value` and `cost_efficient` from `tasks.planning.picks`
   by role. Include `budget` only on explicit request. Never use the
   top-level coding picks. Group identical slugs and show only available
   choices: planning score, gap to strong, USD/task and savings vs strong
   when priced. For a default outside the tiers use its comparison or
   upgrade row. Tiers are user options, not automatic replacements.
   - If the default differs from the chat or its slug is unknown, offer
     to continue here or stop for a switch to the default or a named tier.
     On a switch, echo the task and chosen slug for resuming. Don't ask
     for a switch when the planner is pinned or preflight is unavailable.
   - Include panel conflicts in the same batch: offer to skip or use a
     named, available independent alternative. Check conflicts for each
     offered author and recheck against the actual author before launch.
     Never silently replace a user pin.
5. Record the chosen planner (`base`, `upgrade`, `user` or `current`),
   confidence, snapshot age, any `note` and actual reviewer slugs. For
   each upgrade note both scores and costs. Never present benchmark
   costs as a bill or scores as guaranteed plan quality.

## Phase 1 - Pre-evaluation and decomposition (orchestrator)

Understand the request and the code well enough to name every change area,
state how it would be coded as challengeable assumptions, and name its
risks. Think as a team would: a developer (where does this touch, what
breaks), a QA engineer (how is it verified, what is hard to test, what
regresses), and a PM/PO (user-visible outcome, what is in and out of scope,
what is ambiguous).

1. **Capture intent.** One paragraph stating what the change must accomplish
   and why, from the user's words and any linked tickets or files. List
   everything that is unclear.
2. **Explore the code.** Launch at most 5 `explore` subagents in parallel,
   one per distinct area (entry points, data and storage, config, tests, CI,
   external contracts, docs), each with the [explore prompt](#explore-prompt).
   Use direct search for narrow questions. Record `git rev-parse HEAD` and
   whether the working tree has uncommitted changes; the working tree is
   the baseline the plan builds on.
3. **Decompose.** Name each change area as *what changes, where, why*, then
   state the intended approach as assumptions: which modules, functions or
   classes change, the shape of new or changed contracts, data flow,
   migration strategy, libraries. Write them as `Assumes: ...` so the panel
   can challenge them; do not write code. Where two approaches are viable
   and the choice is user-owned, put it under **Open questions**; otherwise
   decide it and record a Decision with Status `default`, alternatives
   included.
4. **List product assumptions** per the
   [product-assumptions gate](#product-assumptions-gate).
5. **Surface risk.** Per area: difficulty, security, backward compatibility
   and migration, data integrity, performance, observability, test gaps,
   dependencies between areas, and anything only domain knowledge can
   answer. Then write **Review focus**: the five input classes or failure
   modes the intent implies but nothing in the plan yet verifies, most
   likely to bite a user first.
6. **Gate.** If the draft has more than 8 change areas or spans several
   repositories, ask the user to split the task or approve a phased plan.
   Apply the ask-the-user rule to the open questions and product
   assumptions, and the question lifecycle to the answers.
7. **Write the draft plan** from the [plan template](#plan-template) to
   `~/.cursor/plans/<kebab-slug>.plan.md`, unless the user names a path or
   the repo has a `plans/` or `docs/plans/` directory. If the file exists
   and the user did not name it, add a numeric suffix; never overwrite. Read
   the file back once, then tell the user the path.

## Phase 2 - Multi-model plan review

### Panel

| Short name | Base slug |
| --- | --- |
| `sonnet` | `claude-sonnet-5-5-high` |
| `sol` | `gpt-6.2-sol-high` |
| `neon` | `gemini-4-neon-medium` |

Seats were resolved in Phase 0. If `Task` rejects a slug at launch, treat it
as the same gate: ask once whether to drop the seat or use the named
same-family alternative, then relaunch that reviewer only.

### Severity

| Severity | Meaning for a plan | Required action |
| --- | --- | --- |
| `critical` | Executing the plan as written would break current behavior, lose data, open a security hole, or build the wrong thing | Must be resolved in the plan before handoff |
| `warning` | Likely rework, edge-case bugs, hard-to-review PRs, or a gap a reviewer would block on | Resolve, or reject with a one-line reason that lands in the Review log's Not applied table |
| `nit` | Wording, ordering, small omissions | Orchestrator's discretion |

### Launch

In one turn, launch every seated reviewer in parallel as a `generalPurpose`
subagent with `model` set to its slug, `description` set to
`Plan reviewer <short name>`, and the [reviewer prompt](#reviewer-prompt).
Use the identical prompt for all of them; diversity comes from the models.
In Multitask mode set `run_in_background: true`.

Synthesis starts only when every seated reviewer has returned or exhausted
its retry. Per reviewer:

- Failed before returning: retry once with the same prompt.
- Returned prose, fenced or truncated JSON: strip code fences; if still not
  valid JSON with the documented keys, retry once with the original prompt
  plus "your previous output was not valid JSON; return only the JSON
  object". After that, treat the text as prose findings tagged lone and
  assign each a severity (capped at `warning`) and category yourself.
- Still missing: name it in the synthesis header. With fewer than two
  reviewers returned, tag every finding lone and state that consensus was
  not possible.

### Synthesize (orchestrator)

The parent agent merges findings; it does not act as another reviewer.

1. Match findings by underlying issue; same issue with different wording,
   section or severity still matches.
2. Verify each finding against the code and the plan. Drop findings whose
   evidence does not hold.
3. Tag each as **consensus** (2+ reviewers) or **lone**. **Promotion rule:**
   a consensus finding moves up one severity (`nit` to `warning`, `warning`
   to `critical`). When matched findings propose incompatible changes, keep
   the one with more agreement and record the other under Disagreements;
   with equal agreement and a user-owned choice, make it a question instead
   of a proposal.
4. Classify after promotion, first rule that matches wins: unverified or
   wrong is **dismissed**; out of scope is **noted**; contradicts a Decision
   with Status `decided (user)` is a **question** for the user, never
   auto-accepted; category `product-assumption` is **accepted** as a new or
   corrected P with Status `confirm with owner`, and the P goes into the
   questions; `critical` is **accepted**; `warning` is **accepted** or
   **rejected** by the orchestrator with a one-line reason; `nit` is
   **noted**.
5. Turn every accepted finding into a numbered proposal in the form
   `<n>. [<reviewers>] <plan section> - <what the plan should say>`. Dedupe
   the reviewers' `questions_for_user` with the questions from steps 3-4
   and keep those that meet the ask-the-user rule.
6. Present the [synthesis](#synthesis-format) to the user. Ask the kept
   questions and any proposal that touches a user-owned decision; apply the
   question lifecycle to the answers. If there are none, continue to
   Phase 3 without waiting.

## Phase 3 - Strengthen the plan

1. Apply the proposals yourself when there are 5 or fewer and none needs new
   code exploration. Otherwise delegate to one `generalPurpose` subagent
   (model: the Phase 0 planning model when available in this session, else
   inherit) with the [strengthener prompt](#strengthener-prompt). The
   strengthener receives accepted proposals, the Not applied table and user
   decisions; never delegate a decision the user or the orchestrator has
   not made.
2. The strengthened plan keeps the template and fills **Milestones**,
   **Tasks**, **PRs** and **Review log**; **Open questions** must be empty
   (question lifecycle applied to any that remain). Every Review focus line
   is pinned to the task that owns the code as a Verification entry. Group
   tasks into PRs that each ship one reviewable outcome; every PR gets an
   Intent paragraph stating what that PR alone must accomplish, because
   `review-ensemble` checks the PR's code against it. Each Description
   carries a `Plan: <path>` line (`~` for the home directory, so the PR
   body does not expose the username); review-ensemble finds the plan
   through it. After a split, point it at the per-PR file.
3. **Self-review** before reporting, with the intent in front of you; fix
   inline, no second pass:
   - Coverage: every requirement in Intent and every change area maps to a
     task; every accepted proposal is reflected (grep the plan).
   - Consistency: names, contracts and `Assumes:` lines agree across change
     areas and tasks (a contract called one thing in CA2 and another in T5
     is a bug); every `Consumes:` has a matching `Produces:`.
   - PRs: every task is in exactly one PR; a PR depends only on earlier
     PRs; each PR's Intent is covered by its tasks' acceptance criteria.
   - Product assumptions: each has a status; every task relying on one
     still marked `confirm with owner` lists it under `Depends on`.
   - Lines that decide nothing ("handle edge cases", "add validation",
     "TBD") are gaps: replace or remove them.
   - Proportion: a plan longer than the change it describes has started
     writing the code; cut detail that the implementer can decide alone.
     No task contains implementation code (commands under Verification are
     fine).
   - Every task has acceptance criteria, verification and interfaces; every
     Review focus line is pinned; Open questions is empty.
   - Each proposal the strengthener reported `not applied`: apply it
     yourself when the reason is mechanical; when it needs a new decision,
     ask the user in one batch or record a Decision with Status `pending`.
4. **Split** when the plan is longer than about 400 lines, following
   [Split layout](#split-layout).
5. **Handoff.** Report the plan path (and per-PR file paths when split),
   milestones, PRs with their task titles, decisions pending, product
   assumptions still marked `confirm with owner`, and a note that each PR
   Description's `Plan:` line lets `/review-ensemble` find that PR's plan
   (`/review-ensemble plan=<file>` before the PR exists). Then ask the user to review the plan and choose how it will be
   executed, with one recommendation and a one-sentence reason (how much
   the tasks depend on each other's interfaces, how many there are, what a
   shipped mistake would cost): **subagent-driven** (a fresh implementer
   per task, a fresh reviewer after each, a whole-branch review at the end;
   most thorough, costs a fresh context per task) or **native** (this
   session implements every task, one reviewer on the whole branch at the
   end; cheapest). Stop. Implementation is a separate request.

## Small flow

No Phase 0 gate, no panel, no Decisions, Perspectives, Milestones or PR
descriptions. Run on the current chat model. Without a PR description
there is no `Plan:` line, so review with `/review-ensemble plan=<plan
path>`, or add `Plan: <plan path>` to the PR body yourself.

1. Phase 1 steps 1-5 with direct search and at most 2 `explore` subagents.
   User-owned answers become Assumptions marked `(user)`. Ask the open
   questions and product assumptions in one batch.
2. Write tasks (all in one PR unless the user asks otherwise) and the plan
   from the [plan template](#plan-template), keeping only the sections
   marked `small`. About 150 lines at most; if it does not fit, step up to
   Project.
3. **One-model check.** Launch one `generalPurpose` subagent with the
   [reviewer prompt](#reviewer-prompt), `description: "Plan checker"`, and
   `model` set to the first available of `sol`, `sonnet`, `neon` (Panel
   bases) outside the chat model's family when known. Reuse a fresh
   Phase 0 comparison if already available for this task, subject to
   the same upgrade rules. Do not poll or launch a panel for this check.
   If no independent checker is available, report `Check: unavailable`.
   Retry once on failure or invalid JSON; if it still fails, say so and
   write `Check: failed` in the Review log.
4. Verify each finding against the code, then apply the Phase 2
   classification without promotion. Apply accepted findings yourself and
   ask any resulting questions in one batch. The Review log is one line:
   `Check: <slug> | applied: <n, ...> | rejected: <n> (<reason>), ... |
   noted: <n>`.
5. Self-review (Phase 3 step 3, skipping the PRs and strengthener items),
   then hand off: plan path, task titles, product assumptions still marked
   `confirm with owner`, `/review-ensemble plan=<plan path>`, and
   recommend native execution unless the tasks say otherwise. Stop.

## Amend flow

`/impl-plan amend <plan path> <change>` updates part of an existing plan
(regroup PRs, reorder tasks, change scope) without exploring from scratch.
No Phase 0 gate; run on the current chat model.

1. Read the plan in full, including every per-PR file when it is split.
   Compare the header's code state with `git rev-parse HEAD`; if they
   differ, run `git diff --stat <plan sha> HEAD` on the files the plan
   names, read the ones that changed, and list every `Assumes:` line they
   invalidate.
2. Classify the change and say it in one line:
   - **Regroup**: moves tasks between PRs or reorders them; no contract,
     scope or decision changes.
   - **Rescope**: adds, removes or changes a requirement, change area or
     contract.
   A change that touches a Decision with Status `decided (user)`, or an
   Assumption marked `(user)`, is a question first.
3. Regroup: edit Tasks, PRs and Milestones only, then self-review the PRs
   and Consistency items (Phase 3 step 3). Rescope: explore only the new or
   changed areas (direct search, at most 2 `explore` subagents), update the
   affected sections, run the product-assumptions gate on new behaviour,
   then run the Small flow's one-model check with `Review scope` set to the
   changed sections. Apply findings as in the Small flow.
4. Append an entry to **Amendments**, update the header's code state, and
   re-apply [Split layout](#split-layout) (split a plan that crossed about
   400 lines; rewrite per-PR files whose PR changed; delete the files of
   PRs the change dissolved and say which).
5. Hand off: changed sections, the new PR list, which per-PR files changed
   (an implementation chat that loaded an old one must reload it), product
   assumptions still marked `confirm with owner`. Stop.

## Split layout

Above about 400 lines, keep shared context in the plan file and move each
PR into its own file, so an implementation chat or a review loads only the
PR it needs.

- `<slug>.plan.md` keeps the header, Intent, Context, Scope, Assumptions,
  Product assumptions, Decisions, Change areas, Risks and concerns, Review
  focus, Perspectives, Verification strategy, Milestones, Review log and
  Amendments. Its **PRs** section becomes an index: one line per PR with
  title, file name, tasks and dependencies. Its Tasks section is removed.
- `<slug>.pr<n>.md`, one per PR, next to the plan, from the
  [per-PR template](#per-pr-template). It must be usable alone: it copies,
  one line each, every Decision, Assumption and product assumption its
  tasks rely on, and holds those tasks in full.

Read every file back once after splitting.

## Red flags

| Thought | Reality |
| --- | --- |
| "The tasks are obvious, skip the panel" | Obvious to the author is the blind spot the panel exists for. Size it as Small if it really is small; that still gets one check. |
| "I'll fill in sensible defaults" | Good. Write them down and say them. A default the user never heard is one they could not reject. |
| "The code allows renewal, so renewal is intended" | Code shows what is built, not what the owner wants. That is a product assumption: `confirm with owner`. |
| "Regrouping needs a fresh plan" | Use the Amend flow; re-exploring settled areas costs a full run and can quietly change decisions. |
| "No reviewer found anything" | Check the prompt reached them with the plan path and code state; an empty panel on a non-trivial plan is a launch failure, not a verdict. |
| "This finding restates the plan" | Not a finding. Dismiss it with that reason. |
| "The user approved the idea" | Approval covers what they saw. A plan section they have not read is not approved. |
| "I'll decide this one for them" | If it is in the ask-the-user list, ask. Batch it, do not skip it. |

## Plan template

Sections marked `small` are the only ones a Small plan keeps.

```markdown
# <Title>                <!-- small -->

Size: <small | project> | Preflight: <planning slug (role) | unavailable | skipped (small)> | Code state: <HEAD sha>, <clean | uncommitted changes>

## Intent                <!-- small -->
<one paragraph: what must change and why>

## Context               <!-- small -->
- Entry points / affected modules: `path` - current behavior
- Tests and CI touching this area: `path`
- External contracts (APIs, schemas, configs, consumers): ...

## Scope                 <!-- small -->
In: ...
Out: ...

## Assumptions           <!-- small -->
- A1 ... <(user) | (default) in Small plans>

## Product assumptions   <!-- small -->
- P1 <behaviour the code cannot confirm> | Source: <ticket, user, or none> | Status: confirm with owner | confirmed (<who>)

## Open questions        <!-- small; empty after each gate -->
- Q1 ... (not yet asked)

## Decisions
### D1 <title>
Status: decided (user) | default | pending
Context: <why a choice is needed, one or two sentences>
Decision: <what was chosen, or the default taken while pending>
Alternatives considered: <one line each, why not>
Consequences: <positive / negative; the trade-off accepted>

## Change areas          <!-- small -->
### CA1 <name>
What / where / why. Depends on: - | Decisions: D1
Assumes: <modules and symbols touched, contract shape, data flow, migration, libraries>

## Risks and concerns    <!-- small: bullets instead of the table -->
| # | Area | Concern | Kind | Mitigation idea |
| --- | --- | --- | --- | --- |
Kind: difficulty, security, compat, migration, data, perf, observability, test-gap, dependency, other

## Review focus          <!-- small -->
<up to five lines: input class or failure mode the intent implies but nothing verifies yet, and the behavior a reasonable person expects; most likely first. In Phase 3 each line is pinned to the owning task's Verification.>

## Perspectives
- Dev: ...
- QA: how it is verified; what is hard to test; which regressions to guard
- PM/PO: user-visible outcome; acceptance; what "done" means

## Verification strategy
...

## Milestones            <!-- Phase 3 -->
1. M1 <name> - exit criteria

## Tasks                 <!-- small; Phase 3; moved to per-PR files when split -->
### T1 <imperative title, e.g. "auth: validate token expiry before session lookup">
Milestone: M1 | PR: PR1 | Areas: CA1 | Depends on: - <tasks, and any P still marked confirm with owner>
Scope: ...
Interfaces:
- Consumes: <what this task uses from earlier tasks: exact names and types>
- Produces: <what later tasks rely on: exact names and types>
Acceptance criteria: ...
Verification: <tests or commands; includes pinned Review focus lines>
Risks: ...

## PRs                   <!-- Phase 3; an index of per-PR files when split -->
### PR1 <PR title>
Tasks: T1, T2 | Depends on: -
Intent: <what this PR alone must accomplish and why; review-ensemble checks the code against it>
Description (paste-ready):
<one-paragraph summary>

Plan: <path of this PR's plan file, ~ for the home directory>
- [ ] T1 <title>
- [ ] T2 <title>

## Review log            <!-- small: one Check line; Phase 3 -->
| Proposal | Reviewers | Applied to |
| --- | --- | --- |
Not applied: <Not applied table from the synthesis, verbatim>

## Amendments            <!-- added by the Amend flow -->
- <date> - "<change, verbatim>" - <regroup | rescope> - sections: ... - check: <slug | none>
```

## Per-PR template

```markdown
# PR<n> <PR title>

Plan: <path to <slug>.plan.md> | PR <n> of <N> | Depends on: <PR ids | -> | Code state: <HEAD sha>

## Intent
<what this PR alone must accomplish and why; the claim review-ensemble checks the code against>

## Scope
In: ...
Out: <including what later PRs do>

## Inherited
- D2 <decision, one line>
- A3 <assumption, one line>
- P1 <product assumption> | Status: <confirm with owner | confirmed (<who>)>

## Tasks
<this PR's task blocks, in full>

## Review focus
<the lines pinned to this PR's tasks>

## Description (paste-ready)
<one-paragraph summary>

Plan: <path of this file, ~ for the home directory>
- [ ] T3 <title>
```

## Explore prompt

```text
Read-only exploration; do not edit any file.

Repository: <absolute repo path>
Task being planned: <verbatim user request>
Your area: <one area, e.g. "config loading and env resolution">
Questions: <specific questions for this area>

Return bullets only: `path:lines - current behavior` for everything relevant
to the task in your area, then `Unknowns:` (what you could not determine) and
`Also inspect:` (adjacent areas worth a look). No design proposals.
```

## Reviewer prompt

```text
You are one independent reviewer of an implementation plan. Read-only: do not
edit any file and do not implement anything.

Repository: <absolute repo path>
Code state: <HEAD sha>, <clean | uncommitted changes present>; treat the
working tree, including uncommitted changes, as the current code the plan
builds on.
Plan: <absolute plan path>
Intent: <intent paragraph>
Files named in the plan: <list from Context and Change areas>
Plan stage: <"Milestones and tasks are added after your review; put
splitting or ordering constraints under `sequencing`." (Project) | "Tasks
are included; check them too." (Small, Amend)>
Review scope: <"the whole plan" | the sections an amendment changed; read
the rest only for context and report findings only on these>

Read the plan in full, then every file it names and their direct neighbors
(callers, schemas, tests, contracts) so you can verify its claims. Each
change area states its coding approach as `Assumes:` lines; challenge them
against the code (wrong module, contract that cannot hold, migration that
breaks consumers, library that does not fit) and name the better assumption.
Do not report the absence of code itself. Decisions with Status
`decided (user)` and Assumptions marked `(user)` are the user's: do not
propose changing them; if one is unsafe, raise it under questions_for_user
with evidence.

Review adversarially as a senior developer, a QA engineer and a product
owner would. Look for: wrong assumptions about the current code, missing
change areas, unaddressed risks (security, backward compatibility,
migration, data integrity, performance, observability), design flaws,
sequencing problems, scope that is ambiguous or quietly widened or narrowed,
verification gaps (a Review focus line nothing will test), and anything
that would make the resulting pull requests hard to review. Also look for
behaviour the plan treats as settled that only a product owner can confirm
(what users may do, expiry, retry, ownership, limits) and that is missing
from Product assumptions; report it with category `product-assumption` and
propose the P line.

Severity: critical = executing the plan as written breaks current behavior,
loses data, opens a security hole or builds the wrong thing; warning =
likely rework, edge-case bugs, hard-to-review PRs or a gap a reviewer would
block on; nit = wording, ordering, small omissions.

Not findings: restating what the plan says; "looks good" without having
read the code; hedged wording ("might possibly") where you have evidence,
state the consequence plainly. Propose what the plan should say, including
corrected `Assumes:` lines; do not write code.

Return JSON and nothing else:
{
  "findings": [
    {
      "severity": "critical" | "warning" | "nit",
      "category": "wrong-assumption" | "missing-area" | "design-flaw" | "sequencing" | "scope" | "verification" | "security" | "compat" | "product-assumption" | "risk",
      "plan_section": "Change areas / CA2",
      "evidence": "relative/path.py:40-58 - what the code does; or the plan section, doc path or absent artifact that proves it",
      "issue": "one or two sentences",
      "proposal": "what the plan should add or change"
    }
  ],
  "questions_for_user": ["only decisions the plan author cannot make alone"],
  "strengths": ["at most 3, one line each"]
}
`risk` is for risks not covered by the other categories. At most 15
findings, highest severity first. Return "findings": [] only when you read
the code and the plan holds.
```

## Strengthener prompt

```text
Revise the implementation plan at <absolute plan path> in place.

Repository: <absolute repo path>
Code state: <HEAD sha>, <clean | uncommitted changes present>
Accepted proposals, apply all, format `<n>. [<reviewers>] <section> - <change>`:
<numbered list>
Not applied table (copy verbatim under Review log, do not act on it):
<table>
User decisions: <answers from the user>

Read the plan in full first. Rules: keep the template and section order.
Update `Assumes:` lines where a proposal changes the approach; do not write
code. Do not add or remove change areas, Scope items, Assumptions, Product
assumptions or Decisions except as a proposal directs; never change a
Decision with Status `decided (user)` or mark a product assumption
confirmed. Fill Milestones (ordered, each with exit criteria), Tasks
(imperative titles, each with Milestone, PR, Areas, Depends on including
any product assumption still marked `confirm with owner` it relies on,
Scope, Interfaces with Consumes/Produces in exact names and types,
Acceptance criteria, Verification, Risks; every change area covered by at
least one task; every Review focus line pinned to the owning task's
Verification), PRs (each a reviewable outcome with Tasks, Depends on on
earlier PRs only, an Intent paragraph stating what that PR alone must
accomplish, and a paste-ready Description with a `Plan: <plan path>` line, `~` for the
home directory), and Review log (one row per
accepted proposal, with its reviewers, plus the Not applied table). If
tasking needs a choice the plan does not settle, add a Decision with Status
`pending` instead of choosing. Open questions must be empty: an answered
one becomes a Decision with Status `decided (user)`; anything else becomes
a Decision with Status `pending` holding the default taken. Read the
referenced code when a proposal needs it. Do not split the plan into files
and do not edit any other file.
Return one line per proposal: `<n>: applied to <section>` or
`<n>: not applied - <reason>`.
```

## Synthesis format

```markdown
### Review synthesis - <plan path>
Reviewers: sonnet, sol, neon (resolved slugs: ...; skipped or failed: ...)

| # | Sev (after promotion) | Category | Plan section | Finding | Agreed by | Decision |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | critical | wrong-assumption | Context | Plan assumes X; `path:line` does Y | sonnet, neon | accepted |

Disagreements: <incompatible proposals and which one was kept>
Contradicts decided (user) items: <finding numbers, turned into questions below>

### Proposals
1. [sonnet, neon] <section> - <what changes>

### Not applied
| # | Reviewers | Classification | Reason |
| --- | --- | --- | --- |
| 4 | sol | rejected | ... |
Omitted: <n> duplicates, <n> unverified, <n> nits noted.

### Questions for you
- ...
```
