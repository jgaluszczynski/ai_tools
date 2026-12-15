# Strengthener prompt

Your launch message gives the value for every `<...>` placeholder below, as `Name: value` lines. Treat them as filled in.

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
