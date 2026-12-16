# Batch Review Ensemble (Claude Code)

Claude Code skill that runs [review_ensemble](../review_ensemble/README.md)
on several commits, each one separately, then fixes and merges what the
reviews found:

1. Each selected commit is checked out in its own git worktree under
   `.claude/worktrees/` and reviewed against its parent, so seats see the
   code as it was at that commit.
2. When a review's pick list has `Fix:` items, a fixer subagent applies
   them in that worktree and commits them on `batch-review/<id>/<sha>`.
   Fixers run while the next commits are being reviewed.
3. The fix branches are merged back into the current branch in commit
   order (`--no-ff`). Small conflicts are resolved by re-applying the fix
   to the later code. Anything else is aborted, and the branch is kept.
4. The worktrees are removed. The repo's lint and tests run on the merge
   result and are compared with a baseline taken at the start. Then a
   `lite` review-ensemble covers everything the merges added, and its
   fixes are applied.

Say `no fix` or `don't fix` in the message to only review: no branches,
no merges, and one report per commit. Nothing is ever pushed.

## Setup

From the repository root, once (review-ensemble must be installed next to
it under the name `review-ensemble`):

```bash
mkdir -p ~/.claude/skills
ln -sfn "$PWD/claude_skills/review_ensemble" ~/.claude/skills/review-ensemble
ln -sfn "$PWD/claude_skills/batch_review_ensemble" ~/.claude/skills/batch-review-ensemble
```

## Usage

```text
/batch-review-ensemble                       # every commit on this branch since the default branch
/batch-review-ensemble last=3
/batch-review-ensemble a1b2c3d..HEAD lite
/batch-review-ensemble 4f5e6d7 9a8b7c6 no fix
/batch-review-ensemble pr=42 don't fix
/batch-review-ensemble fix=opus max=12
```

Above `max` commits (default 8), it lists them and asks before starting.

## How review-ensemble gets called

review-ensemble used to set `disable-model-invocation: true`, which stops
the Skill tool from calling it at all. It now lets an agent call it, but
only under a strict rule (its SKILL.md, "Who may start a run"). All of
these must hold:

- the call comes from a `/batch-review-ensemble` run that the user typed,
  in the coordinating turn itself, never from a subagent;
- the arguments carry `caller=batch-review-ensemble`, `base=`, `repo=`,
  and a `result=` file inside that batch's directory;
- `repo=` is one of that batch's worktrees, or the main checkout for the
  final `lite` integration review.

In that agent mode, review-ensemble never asks the user anything, uses
the commit messages as the intent, skips its own tools pass (the batch
runs checks once on the merged result), writes a result file, and hands
control back without waiting for a pick list.

The coordinating turn calls review-ensemble once per commit. Seats are
subagents, and Claude Code subagents cannot start subagents of their own,
so a review cannot be handed to a subagent.

`base=<rev>` is also available on plain `/review-ensemble` runs. Such a
run is marked `pinned_base`, so a later plain run never takes a `delta`
from a review that covered only part of the branch.

## Cost

Each commit is a full review-ensemble run at the tier its diff calls for
(see that README: a `lite` run costs about 1.5 to 2 Sonnet-medium reviews),
plus one Sonnet-high fixer for each commit that has something to fix,
plus one final `lite` review. The coordinating turn runs on Sonnet at
medium effort. `fix=opus` moves the fixers to Opus at medium effort.

## Files

- [SKILL.md](SKILL.md): the run steps.
- [prompts/fixer.md](prompts/fixer.md): what each fixer subagent is told.
- [scripts/run_checks.sh](scripts/run_checks.sh): runs the check commands
  and records each command's exit code, for the baseline and final runs.
- Batch state lives in `<git common dir>/batch-review-ensemble/<id>/`;
  review runs stay in review-ensemble's own run directories.
