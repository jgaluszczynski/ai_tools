---
name: impl-plan
description: >-
  Produces a review-hardened implementation plan before any code is written.
  Sizes the task first and picks the review depth: quick tasks get no plan,
  small ones a short plan checked by one Sonnet subagent, projects the full
  flow (code exploration with Haiku subagents, change areas, coding and
  product assumptions, risks and decisions from dev, QA and PM/PO
  perspectives, a two-seat Sonnet + Opus panel review, milestones, PR-grouped
  tasks, one plan file per PR for large plans, execution handoff).
  `/impl-plan amend <plan> <change>` updates part of an existing plan without
  re-exploring. Use when the user asks to plan a task, feature, refactor or
  migration, wants a plan challenged before coding, wants an existing plan
  regrouped or rescoped, or names this skill.
argument-hint: "<task> | amend <plan> <change>"
disable-model-invocation: true
---

# Impl Plan

Size the work, then run the flow that size needs. Every flow ends in a gate.
The output is a plan file, not code.

**Request:** $ARGUMENTS

If the request is empty, ask for the task and stop. If it starts with
`amend`, run the [Amend flow](#amend-flow).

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

## Models

The planner (orchestrator) is this session's model; never ask the user to
switch chats or models. Every subagent is launched with the Agent tool with
an explicit `model` and, where listed, `effort`; this skill is the
instruction that permits setting `effort`.

| Role | `subagent_type` | `model` | `effort` | Used by |
| --- | --- | --- | --- | --- |
| Explorer | `Explore` | `haiku` | - | Phase 1, Small, Amend |
| Plan checker | `general-purpose` | `sonnet` | `medium` | Small, Amend (rescope) |
| Reviewer `dev-qa` | `general-purpose` | `sonnet` | `high` | Phase 2 |
| Reviewer `arch-product` | `general-purpose` | `opus` | `medium` (`high` only per the [Panel](#panel) rule) | Phase 2 |
| Strengthener | `general-purpose` | `sonnet` | `medium` | Phase 3 |

Never use Fable unless the user names it. A model or effort the user names
in the request (for example `opus=high`) is pinned: use it and say so.

### Files

Templates and subagent prompts live next to this file, so they cost
context only in the phase that uses them:

| File | Read by | When |
| --- | --- | --- |
| `${CLAUDE_SKILL_DIR}/templates/plan.md` | you | writing a plan (Phase 1 step 7, Small step 2) |
| `${CLAUDE_SKILL_DIR}/templates/per-pr.md` | you | splitting a plan |
| `${CLAUDE_SKILL_DIR}/templates/synthesis.md` | you | presenting the panel synthesis |
| `${CLAUDE_SKILL_DIR}/prompts/explore.md` | Explore subagents | Phase 1, Small, Amend |
| `${CLAUDE_SKILL_DIR}/prompts/reviewer.md` | plan reviewers and the plan checker | Phase 2, Small, Amend |
| `${CLAUDE_SKILL_DIR}/prompts/strengthener.md` | the strengthener | Phase 3 |

Launch a subagent with a short prompt that points at its file and gives
the values, never the file's text:

```text
Read and follow ${CLAUDE_SKILL_DIR}/prompts/<file>.md.
Repository: <absolute repo path>
Code state: <HEAD sha>, <clean | uncommitted changes present>
<one `Name: value` line per placeholder that prompt lists>
```

## Size and route

Size the work from the request before Phase 1, say the size in plain words,
and let the user override it. If it grows mid-way, stop, say so, and step up
a size; never step down silently.

| Size | When | Flow |
| --- | --- | --- |
| Quick | One obvious edit, nothing to decide | No plan. Say this skill is overkill and offer to do it directly. Stop. |
| Small | One or two change areas, no decision that needs a record (architecture, public contract, data shape, migration) | [Small flow](#small-flow): one-model check, plan of about 150 lines at most |
| Project | Anything else | Phases 1-3 below |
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

Stop and ask (with `AskUserQuestion` when available, otherwise inline)
whenever a step produces a decision the user must own:

- architecture or public-contract choice, data model or migration shape
- conflicting or mutually exclusive requirements
- scope that can be read two ways leading to materially different work
- a security, backward-compatibility or performance trade-off
- a product assumption (ask whether it is confirmed, and by whom)
- a task too large for one plan (see Phase 1 step 6)

Batch all pending questions into one `AskUserQuestion` call per gate (it
takes up to 4 questions; with more, make consecutive calls in the same
gate), then apply the question lifecycle to every answer. Never block on a
question that has a safe default. Routine details are not questions: pick a
default and record it under **Assumptions**.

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
2. **Explore the code.** In one message, launch at most 5 Agent subagents
   with `subagent_type: "Explore"` and `model: "haiku"`, one per distinct
   area (entry points, data and storage, config, tests, CI, external
   contracts, docs), each pointed at `prompts/explore.md` (see [Files](#files)). Use
   direct search for narrow questions. Record `git rev-parse HEAD` and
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
7. **Write the draft plan** from `${CLAUDE_SKILL_DIR}/templates/plan.md` (read it now) to
   `~/.claude/plans/<kebab-slug>.plan.md`, unless the user names a path or
   the repo has a `plans/` or `docs/plans/` directory. If the file exists
   and the user did not name it, add a numeric suffix; never overwrite. Read
   the file back once, then tell the user the path.

## Phase 2 - Two-seat plan review

### Panel

| Seat | `model` | `effort` | Lens |
| --- | --- | --- | --- |
| `dev-qa` | `sonnet` | `high` | code assumptions, sequencing, verification gaps, regressions |
| `arch-product` | `opus` | `medium` | architecture, contracts, data and migration, scope, product assumptions |

Both seats get the identical reviewer prompt (`prompts/reviewer.md`);
diversity comes from the model and from the seat's lens, which the prompt
file holds and the launch message picks with a `Lens:` line.

**Opus effort.** `arch-product` runs at `high` only when the draft has more
than 8 change areas, includes a data migration, spans more than one
repository, or the user says `opus=high`; otherwise `medium`. When it runs
at `high`, tell the user which condition triggered it before launching.

If the Agent tool rejects a seat's model or effort at launch, ask once
whether to drop the seat or run its lens on the other seat's model and
effort, then relaunch that reviewer only. Never substitute Fable.

### Severity

| Severity | Meaning for a plan | Required action |
| --- | --- | --- |
| `critical` | Executing the plan as written would break current behavior, lose data, open a security hole, or build the wrong thing | Must be resolved in the plan before handoff |
| `warning` | Likely rework, edge-case bugs, hard-to-review PRs, or a gap a reviewer would block on | Resolve, or reject with a one-line reason that lands in the Review log's Not applied table |
| `nit` | Wording, ordering, small omissions | Orchestrator's discretion |

### Launch

In one message, launch both seats as Agent subagents with
`subagent_type: "general-purpose"`, `model` and `effort` from the
[Panel](#panel), `description` set to `Plan reviewer <seat>`, and the
launch prompt from [Files](#files) for `prompts/reviewer.md` with
`Plan:`, `Intent:`, `Files named in the plan:`, `Plan stage:`,
`Review scope:` and `Lens: <seat>` lines. The
subagents run in the background and you are notified as each completes; do
not poll them.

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
6. Present the synthesis to the user in the format of
   `${CLAUDE_SKILL_DIR}/templates/synthesis.md`. Ask the kept
   questions and any proposal that touches a user-owned decision; apply the
   question lifecycle to the answers. If there are none, continue to
   Phase 3 without waiting.

## Phase 3 - Strengthen the plan

1. Apply the proposals yourself when there are 5 or fewer and none needs new
   code exploration. Otherwise delegate to one Agent subagent
   (`subagent_type: "general-purpose"`, `model: "sonnet"`,
   `effort: "medium"`, `description: "Plan strengthener"`) with the
   launch prompt for `prompts/strengthener.md` (see [Files](#files)),
   giving `Plan:`, the numbered accepted proposals, the Not applied table
   and the user decisions as values. The strengthener receives
   accepted proposals, the Not applied table and user decisions; never
   delegate a decision the user or the orchestrator has not made.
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
   (`/review-ensemble plan=<file>` before the PR exists). Then ask the user
   to review the plan and choose how it will be
   executed, with one recommendation and a one-sentence reason (how much
   the tasks depend on each other's interfaces, how many there are, what a
   shipped mistake would cost): **subagent-driven** (a fresh implementer
   per task, a fresh reviewer after each, a whole-branch review at the end;
   most thorough, costs a fresh context per task) or **native** (this
   session implements every task, one reviewer on the whole branch at the
   end; cheapest). Stop. Implementation is a separate request.

## Small flow

No panel, no Decisions, Perspectives, Milestones or PR descriptions. The
planner is this session's model. Without a PR description there is no
`Plan:` line, so review with `/review-ensemble plan=<plan path>`, or add
`Plan: <plan path>` to the PR body yourself.

1. Phase 1 steps 1-5 with direct search and at most 2 Explore subagents
   (`model: "haiku"`). User-owned answers become Assumptions marked
   `(user)`. Ask the open questions and product assumptions in one batch.
2. Write tasks (all in one PR unless the user asks otherwise) and the plan
   from `${CLAUDE_SKILL_DIR}/templates/plan.md`, keeping only the sections
   marked `small`. About 150 lines at most; if it does not fit, step up to
   Project.
3. **One-model check.** Launch one Agent subagent with
   `subagent_type: "general-purpose"`, `model: "sonnet"`,
   `effort: "medium"`, `description: "Plan checker"` and the
   launch prompt for `prompts/reviewer.md` with `Lens: none`. Do not poll it or launch
   a panel for this check. Retry once on failure or invalid JSON; if it
   still fails, say so and write `Check: failed` in the Review log.
4. Verify each finding against the code, then apply the Phase 2
   classification without promotion. Apply accepted findings yourself and
   ask any resulting questions in one batch. The Review log is one line:
   `Check: sonnet/medium | applied: <n, ...> | rejected: <n> (<reason>),
   ... | noted: <n>`.
5. Self-review (Phase 3 step 3, skipping the PRs and strengthener items),
   then hand off: plan path, task titles, product assumptions still marked
   `confirm with owner`, `/review-ensemble plan=<plan path>`, and
   recommend native execution unless the tasks say otherwise. Stop.

## Amend flow

`/impl-plan amend <plan path> <change>` updates part of an existing plan
(regroup PRs, reorder tasks, change scope) without exploring from scratch.
No panel; the planner is this session's model.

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
   changed areas (direct search, at most 2 Explore subagents with
   `model: "haiku"`), update the affected sections, run the
   product-assumptions gate on new behaviour, then run the Small flow's
   one-model check (`sonnet`, `effort: "medium"`) with `Review scope` set
   to the changed sections. Apply findings as in the Small flow.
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
  per-PR template (`${CLAUDE_SKILL_DIR}/templates/per-pr.md`). It must be usable alone: it copies,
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
