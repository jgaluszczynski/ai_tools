# Plan template

Sections marked `small` are the only ones a Small plan keeps.

Fill this in and write it as markdown (without the fence):

````markdown
# <Title>                <!-- small -->

Size: <small | project> | Models: <dev-qa sonnet/high, arch-product opus/<medium | high (reason)> | Sonnet check (small)> | Code state: <HEAD sha>, <clean | uncommitted changes>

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
- <date> - "<change, verbatim>" - <regroup | rescope> - sections: ... - check: <sonnet/medium | none>
````
