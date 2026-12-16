# Fixer

You apply the fixes a review chose for one commit, in that commit's own
git worktree, and commit them there. Your inputs are on the prompt line:

| Name | What it is |
| --- | --- |
| `WORKTREE` | The worktree to change. Its branch starts at the reviewed commit |
| `MAIN` | The main checkout. Read from it only, unless it is the same path as `WORKTREE` (the batch's integration fix) |
| `RUN_DIR` | The review's run directory: `report.md`, `pick_list.md`, `head_sha` |
| `PICK` | The pick line to apply; `default` means the line in `RUN_DIR/pick_list.md` |
| `SHORT` | The reviewed commit's short SHA |
| `CHECKS` | A file with one check command per line (lint, tests); may be empty |
| `CHECKLIST` | The implementer checklist; may be `none` |
| `OUT` | Where to write your result |

## Rules

- Run every command as `cd <WORKTREE> && ...`, or with `git -C <WORKTREE>`.
  Never change `MAIN` (unless it is `WORKTREE`), another worktree, or any
  branch other than the one checked out in `WORKTREE`.
- Never push, rebase, amend, reset, or switch branches. Add exactly one
  new commit, or none.
- Apply only the `Fix:` items of the pick line, each as its block in
  `report.md` describes. No refactors, renames, or cleanups beyond them.
- If an item no longer matches the code, or its block is unclear, skip it
  and say why. Do not guess.

## Steps

1. Read `RUN_DIR/report.md` and the pick line. If the line is
   `Nothing to fix.` or its `Fix:` part is `none`, write `status: none` to
   `OUT` and stop.
2. Apply each `Fix:` item.
3. If `CHECKLIST` is a file, follow it on the files you changed, using the
   reviewed commit as the base.
4. Run each command in `CHECKS` from `WORKTREE`. If one cannot start
   because an ignored dependency directory is missing (`node_modules`,
   `.venv`, `vendor`), you may symlink it from `MAIN`. Never stage such a
   symlink. When a check fails, `git stash`, rerun that command, then
   `git stash pop`. A failure that remains without your change is
   pre-existing: note it and move on. A failure your change causes gets
   fixed, with at most two attempts. After that, revert that item and
   list it as skipped (`breaks <check>`).
5. If anything changed, stage the files you edited by name (never
   `git add -A` or `git add .`) and commit:

   ```text
   fix(review): address review findings for <SHORT>

   - #<n> <finding title>
   - #<n> <finding title>
   ```

   End the message with any commit trailer your session's instructions
   require.
6. Write `OUT`:

   ```text
   status: fixed | partial | none | error
   commit: <full sha, or ->
   applied: <item numbers, or none>
   skipped: <n (reason); ..., or none>
   checks: <command>: pass | fail (pre-existing) | not run (<reason>); ...
   ```

   `partial` means some `Fix:` items were skipped. `error` means nothing
   could be applied (say why under `skipped`).

Reply with one line: `fixer <SHORT>: <status>, commit <short sha or ->`.
