---
name: catch-up
description: >-
  Re-checks whether the work in this thread is still needed, then either
  drops it or brings it up to date. Fetches origin and checks live GitHub:
  was the PR merged or closed, does the problem still exist on the default
  branch, is a teammate further along, is it still worth attention. Drop
  path (clear evidence only): closes the PR and obsolete issues with a
  one-line reason, comments on the teammate's PR, stops processes this
  session started by their recorded handles, and settles the thread last.
  Continue path: rebases the PR onto the latest default branch, keeps the
  thread open, and prints a 15-second ELI5 summary (what this is, where it
  stands, what's left, one next step). Use whenever the user writes
  "catch up", "catch me up", "catch-up", or asks where this thread's work
  stands and whether it still matters.
---

# Catch up

Decide, from fresh evidence, whether this thread's work still deserves
attention. Then take exactly one path: **Drop** or **Continue**. When in
doubt, Continue.

**Announce at start:** "Catching up: checking whether this work is still needed."

## 0. Find what this thread is about

Work out the subject before checking anything:

1. The conversation: PR numbers, issue numbers, branch names, files, the
   problem being fixed.
2. The checkout: `git branch --show-current`, `git status --short`,
   `gh pr view --json number,url,state,headRefName,baseRefName,author 2>/dev/null`.
3. Linked issues: `gh pr view <n> --json closingIssuesReferences,body`.

Note any **recorded handles** this session holds: background Bash task ids,
`preview_start` server ids, terminal tabs or sessions this session opened,
PID files the work wrote. Those are the only processes this skill may stop.

If nothing names a PR, branch or problem, ask the user what to catch up on
and stop.

## 1. Gather evidence (read-only)

Run these in parallel where possible. Nothing in this step changes state.

```bash
git fetch origin --prune
DEFAULT=$(gh repo view --json defaultBranchRef -q .defaultBranchRef.name)
gh pr view <n> --json state,mergedAt,closedAt,mergeable,reviewDecision,statusCheckRollup,updatedAt,commits
git log --oneline HEAD..origin/$DEFAULT | head -50     # what landed since we branched
git log --oneline origin/$DEFAULT..HEAD                # our commits not on default
```

Answer the four questions, each with a cited fact (a PR state, a commit
sha, a file and line, a search result):

1. **Merged or closed?** The PR's `state`. If merged, the work is done. If
   closed by someone else, find out why (last comments).
2. **Does the problem still exist on the default branch?** Look at the
   code on `origin/$DEFAULT` (`git show origin/$DEFAULT:<path>`, `git grep`
   against that ref), re-run the reproducer or failing test there if one is
   cheap (under ~2 minutes), and check whether the linked issue was closed.
   Commits since branching that touch the same files are the usual suspects:
   `git log origin/$DEFAULT --since=<branch point date> -- <paths>`.
3. **Is a teammate further along?** Search open and recently merged PRs
   touching the same files or issue:
   `gh pr list --state all --search "<issue #> OR <key terms>" --json number,title,author,state,updatedAt,url --limit 20`,
   and `gh pr list --state open --json number,title,author,files` filtered
   to our paths. "Further along" means it covers the same fix and is merged,
   approved, or clearly more complete than ours.
4. **Still important?** Issue labels and priority, whether the issue is
   closed or marked won't-fix, how long both have been idle, and whether
   anything still depends on it. A stale but valid fix is still needed.

## 2. Decide

**Drop** only when at least one of these holds and the evidence is clear:

- The PR is already merged (nothing left but cleanup).
- The problem no longer exists on the default branch, shown by code or a
  passing reproducer, not by a guess.
- A teammate's PR covers the same fix and is merged, or approved and
  passing.
- The linked issue was closed as won't-fix or not planned by its owner.

Everything else, including "probably fixed", "a teammate might cover it",
and "seems less important now", is **Continue**. Say in the summary why it
was borderline.

## 3a. Drop path

First print the verdict with the evidence and the exact list of actions
below (PR and issue numbers, the comment text, the handles to stop). These
close, comment and post on the user's behalf, so wait for one "yes" that
covers the whole list. If the user typed "catch up, drop if clear" or gave
the same go-ahead for this run, that counts as the yes.

Then, in this order:

1. **Close the PR** (skip if already merged or closed), with a one-line reason:
   `gh pr close <n> --comment "Closing: <reason, e.g. fixed on main by abc1234 / superseded by #456>."`
   Leave the branch alone unless the user asks to delete it.
2. **Close obsolete issues** this work owned and that are now resolved or
   moot, each with a one-line reason: `gh issue close <n> --comment "<reason>"`.
   Never close an issue someone else is still working on.
3. **Tell the teammate**, if the drop was in their favor:
   `gh pr comment <their n> --body "Closed #<ours> in favor of this one. <one line on anything ours had that theirs might want>"`.
4. **Stop processes this session started**, using the recorded handles only:
   stop background tasks by task id, preview servers with `preview_stop`
   and their server id, terminal tabs this session opened by tab id, a PID
   the work wrote to a file by that PID. Never kill by port, process name,
   or pattern (`lsof -i`, `pkill`, `killall`): those can hit the user's own
   processes. If a process has no recorded handle, list it for the user
   instead.
5. **Settle the thread, last.** Print a two-line close-out (what was
   dropped, why). Then, if this app offers a way to archive or mark this
   session completed (for example `mcp__ccd_session_mgmt__archive_session`
   or `mcp__ccd_sidebar__mark_completed`, loaded via ToolSearch), use it on
   the current session. Otherwise tell the user the thread is safe to
   archive. Do nothing after this step.

If any step fails, stop there, report what was done and what wasn't, and
do not settle the thread.

## 3b. Continue path

1. **Rebase onto the latest default branch.** Only if the working tree is
   clean (otherwise stash nothing; report the dirty files and skip the
   rebase):
   ```bash
   git rebase origin/$DEFAULT
   ```
   On conflicts: `git rebase --abort`, list the conflicting files, and make
   resolving them the recommended next step. If the rebase is clean and the
   PR branch is the user's own, push with `git push --force-with-lease`;
   never force-push a branch someone else authored. Run the project's fast
   checks (lint or the tests touching changed files) if they take under ~2
   minutes, and report the result.
2. **Leave the thread open.**
3. **Print the ELI5 summary**, readable in 15 seconds. Plain words, no
   jargon, no more than about 80 words in total:

   ```
   **What this is:** <one sentence, as if to someone new to the repo>
   **Where it stands:** <PR state, CI, reviews, rebased onto main: yes/no>
   **What's left:** <one to three short bullets, or "nothing but review">
   **Next step:** <exactly one recommended action>
   ```

   If the call was borderline, add one line under it: `**Why not dropped:** <reason>`.

## Rules

- Evidence first: every verdict cites what it rests on. Never drop on a
  hunch.
- Read before you write: all of step 1 is read-only; outward actions
  happen only in 3a and 3b, in the order given.
- One path per run. Do not rebase on the Drop path or close anything on
  the Continue path.
- Keep it fast: no subagents, no long test suites. The point is a quick
  decision, not a full review.
