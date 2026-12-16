---
name: batch-review-ensemble
description: >-
  Reviews several commits one at a time with /review-ensemble, each checked
  out in its own git worktree. Fixer subagents apply each review's Fix
  items and commit them on a per-commit branch. Those branches are merged
  back into the current branch, and the merged result gets the repo's lint
  and tests (compared with a baseline) plus a lite review-ensemble pass, so
  nothing broke in the merge. "no fix" or "don't fix" in the message means
  review only. Runs only when the user types /batch-review-ensemble.
argument-hint: "[<sha>... | <a>..<b> | last=<n> | pr=<n>] [lite|mid|high] [no fix] [fix=opus] [max=<n>]"
disable-model-invocation: true
model: sonnet
effort: medium
---

# Batch Review Ensemble

Each selected commit gets its own `/review-ensemble` run, which sees that
commit's diff against its parent and the code as it stood at that commit.
Fixes are made in that commit's worktree, so they match the code they were
reviewed against. The branches are then merged back in commit order. The
merge result is checked the way a reviewer would check it: the repo's
lint and tests (only failures that are new since the baseline count), then
a `lite` review of everything the merges added.

This turn coordinates. Reviews run their own seats, fixers are subagents,
and the scripts do the git plumbing. Never push, open a pull request, or
rewrite existing commits. The work ends as commits on the current branch.

## Arguments

`$ARGUMENTS`, plus the rest of the message that called the skill, any order:

- Commit selectors (`SELECTORS`, space-separated):
  - `<sha>` or `<ref>`: one commit. A full SHA missing locally is fetched
    from `origin`. List SHAs oldest first: they are reviewed and merged in
    the order given.
  - `<a>..<b>`: every non-merge commit in the range, oldest first. Missing
    ends are fetched. Three-dot ranges are not supported.
  - `last=<n>`: the last `n` non-merge commits on `HEAD`.
  - `pr=<n>`: the commits of GitHub pull request `n`, fetched with `gh`.
  - None: every non-merge commit on this branch since its merge-base with
    the default branch.
- `no fix`, `don't fix`, `dont fix`, `no-fix`, or `nofix` anywhere in the
  message (any case): review only (`FIX=0`). Otherwise `FIX=1`.
- `lite`, `mid`, or `high`: forces that tier on every commit review
  (`TIER`). Otherwise each review picks its own tier.
- `fix=opus`: fixers run on Opus at medium effort instead of Sonnet at
  high effort (`FIX_MODEL`). Never Fable.
- `max=<n>`: how many commits may run before asking first (`MAX`, default
  8). Every commit is a full review run.

## Files

- `SKILL_DIR`: `${CLAUDE_SKILL_DIR}`. `prompts/fixer.md`, `scripts/run_checks.sh`.
- `RE_DIR`: the installed review-ensemble skill, next to this one. Its
  `checklists/implementer.md` goes to the fixers.
- `BATCH_DIR`: `<git common dir>/batch-review-ensemble/<BATCH_ID>`, inside
  `.git`. It holds `env.sh` (variables for later steps), `commits.tsv`,
  `worktrees.tsv`, `checks.txt`, `baseline.txt`, `final_checks.txt`, one
  `<short>.result` and `<short>.fix.md` per commit, and `state.md`.
- Worktrees: `<REPO>/.claude/worktrees/batch-review-<BATCH_ID>-<short>`,
  with branches `batch-review/<BATCH_ID>/<short>` (detached when
  `FIX=0`). `.claude/worktrees/` goes into `.git/info/exclude`.

Shell variables do not survive between Bash calls. Start every later block
with `. "<BATCH_DIR>/env.sh" && cd "$REPO"`. After each step, append a
line to `state.md` (`step 4: abc1234 reviewed, fixer launched`). If the
conversation is compacted, read `env.sh` and `state.md` and continue from
the first unfinished step.

## Run

### 1. Set up

Set the variables from the arguments, then:

```bash
SKILL_DIR="${CLAUDE_SKILL_DIR}"
FIX=1; TIER=; FIX_MODEL=sonnet; MAX=8; SELECTORS=""
REPO=$(cd "$(git rev-parse --show-toplevel)" && pwd -P) && cd "$REPO"
GIT_COMMON=$(cd "$(git rev-parse --git-common-dir)" && pwd -P)
MAIN=$(cd "$(git worktree list --porcelain | sed -n '1s/^worktree //p')" && pwd -P)
DEFAULT_BRANCH=$(git symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null || echo origin/main)
RE_DIR=$(cd "$SKILL_DIR/../review-ensemble" 2>/dev/null && pwd)
BRANCH=$(git symbolic-ref --short -q HEAD)
ERR=
[ "$REPO" = "$MAIN" ] || ERR="run from the main checkout ($MAIN), not a worktree"
[ -n "$RE_DIR" ] || ERR="review-ensemble is not installed next to this skill"
if [ "$FIX" = 1 ]; then
  [ -n "$BRANCH" ] || ERR="detached HEAD: check out the branch the fixes should land on"
  [ -z "$(git status --porcelain --untracked-files=no)" ] || ERR="uncommitted changes to tracked files: commit or stash them first"
fi
if [ -n "$ERR" ]; then echo "batch_error: $ERR"; else
  BATCH_ID=$(date +%Y%m%d-%H%M%S)
  BATCH_DIR="$GIT_COMMON/batch-review-ensemble/$BATCH_ID"
  WT_ROOT="$REPO/.claude/worktrees"
  mkdir -p "$BATCH_DIR" "$WT_ROOT" "$GIT_COMMON/info"
  grep -qxF '.claude/worktrees/' "$GIT_COMMON/info/exclude" 2>/dev/null \
    || echo '.claude/worktrees/' >> "$GIT_COMMON/info/exclude"
  git rev-parse HEAD > "$BATCH_DIR/start_sha"
  { printf 'SKILL_DIR=%q\n' "$SKILL_DIR"; printf 'RE_DIR=%q\n' "$RE_DIR"
    printf 'REPO=%q\n' "$REPO"; printf 'BRANCH=%q\n' "$BRANCH"
    printf 'DEFAULT_BRANCH=%q\n' "$DEFAULT_BRANCH"; printf 'FIX=%q\n' "$FIX"
    printf 'TIER=%q\n' "$TIER"; printf 'FIX_MODEL=%q\n' "$FIX_MODEL"
    printf 'BATCH_ID=%q\n' "$BATCH_ID"; printf 'BATCH_DIR=%q\n' "$BATCH_DIR"
    printf 'WT_ROOT=%q\n' "$WT_ROOT"; printf 'SELECTORS=%q\n' "$SELECTORS"; } > "$BATCH_DIR/env.sh"
  echo "BATCH_DIR=$BATCH_DIR"
fi
```

On `batch_error`, tell the user and stop.

### 2. Pick the commits

```bash
. "<BATCH_DIR>/env.sh" && cd "$REPO"
get() { git rev-parse -q --verify "$1^{commit}" >/dev/null && return
        case "$1" in *[!0-9a-f]*) ;; *) [ ${#1} -eq 40 ] && git fetch -q origin "$1" ;; esac; }
[ -n "$SELECTORS" ] || SELECTORS="$(git merge-base HEAD "$DEFAULT_BRANCH")..HEAD"
echo "$SELECTORS" | tr ' ' '\n' | while read -r sel; do
  [ -n "$sel" ] || continue
  case "$sel" in
    last=*) git rev-list --no-merges --topo-order --reverse -n "${sel#last=}" HEAD ;;
    pr=*)   git fetch -q origin "pull/${sel#pr=}/head" \
              && gh pr view "${sel#pr=}" --json commits --jq '.commits[].oid' ;;
    *..*)   a=${sel%%..*}; b=${sel#*..}; b=${b:-HEAD}; get "$a"; get "$b"
            git rev-list --no-merges --topo-order --reverse "$a..$b" ;;
    *)      get "$sel"; git rev-parse -q --verify "$sel^{commit}" || echo "batch_missing: $sel" >&2 ;;
  esac
done | awk 'NF && !seen[$0]++' > "$BATCH_DIR/commits.raw"
: > "$BATCH_DIR/commits.tsv"
while read -r sha; do
  if [ "$(git rev-list --no-walk --count --min-parents=2 "$sha")" != 0 ]; then
    echo "skipped merge commit $(git rev-parse --short "$sha")"; continue; fi
  if git merge-base --is-ancestor "$sha" HEAD; then anc=1; else anc=0; fi
  printf '%s\t%s\t%s\t%s\n' "$sha" "$(git rev-parse --short "$sha")" "$anc" \
    "$(git log -1 --format=%s "$sha")" >> "$BATCH_DIR/commits.tsv"
done < "$BATCH_DIR/commits.raw"
awk -F '\t' '{ print $2, ($3 == "1" ? "" : "[not on this branch]"), $4 }' "$BATCH_DIR/commits.tsv"
echo "count=$(grep -c . "$BATCH_DIR/commits.tsv")"
```

- On `batch_missing`, ask for the right commit and stop.
- If `count` is 0, say so and stop.
- If `count` is over `MAX`, show the list and ask before going on. Each
  commit is one review (about 1.5 to 2 Sonnet-medium reviews for a `lite`
  commit, 3.5 for `mid`) plus a fixer when there is something to fix.
- When `FIX=1`, a commit marked `[not on this branch]` still gets reviewed
  and fixed, but its fix branch is kept, not merged. Merging it would also
  bring in the commit itself. Say so once.

Print the list to the user before the reviews start.

### 3. Baseline checks (`FIX=1` only)

Find the repo's read-only lint and test commands in `CLAUDE.md`,
`AGENTS.md`, `README*`, `CONTRIBUTING*`, `Makefile`, `package.json`,
`pyproject.toml`, `tox.ini`, or CI config: for example `make lint`,
`make test`, `npm test`, `npm run lint`, `pytest`, `ruff check .`,
`black --check .`, `tsc --noEmit`. Never anything that writes to the tree
(`make format`, `black .`, `--fix`). Write one command per line to
`$BATCH_DIR/checks.txt`. If none are found, leave it empty and say so:
then only the final review checks the merge.

Run the baseline in its own worktree at the starting commit, so it never
scans the commit worktrees, in the background (`run_in_background: true`):

```bash
. "<BATCH_DIR>/env.sh" && cd "$REPO"
BASE_WT="$WT_ROOT/batch-review-$BATCH_ID-base"
git worktree add -q --detach "$BASE_WT" "$(cat "$BATCH_DIR/start_sha")"
for d in node_modules .venv venv vendor; do
  [ -e "$REPO/$d" ] && [ ! -e "$BASE_WT/$d" ] && git check-ignore -q "$d" && ln -s "$REPO/$d" "$BASE_WT/$d"
done
cd "$BASE_WT" && bash "$SKILL_DIR/scripts/run_checks.sh" "$BATCH_DIR/checks.txt" "$BATCH_DIR/baseline.txt"
```

Do not wait for it here. Step 6 needs it.

### 4. Worktrees

```bash
. "<BATCH_DIR>/env.sh" && cd "$REPO"
EMPTY_TREE=$(git hash-object -t tree /dev/null)
: > "$BATCH_DIR/worktrees.tsv"
while IFS="$(printf '\t')" read -r sha short anc subject; do
  wt="$WT_ROOT/batch-review-$BATCH_ID-$short"
  if [ "$FIX" = 1 ]; then git worktree add -q -b "batch-review/$BATCH_ID/$short" "$wt" "$sha"
  else git worktree add -q --detach "$wt" "$sha"; fi || { echo "batch_error: worktree for $short"; continue; }
  parent=$(git rev-parse -q --verify "$sha^") || parent=$EMPTY_TREE
  printf '%s\t%s\t%s\t%s\t%s\n' "$sha" "$short" "$anc" "$wt" "$parent" >> "$BATCH_DIR/worktrees.tsv"
done < "$BATCH_DIR/commits.tsv"
cat "$BATCH_DIR/worktrees.tsv"
```

A root commit is reviewed against the empty tree.

### 5. Review each commit, start its fixer

For each line of `worktrees.tsv`, in order:

1. Invoke the `review-ensemble` skill with the Skill tool, with these
   arguments (add `TIER` when set):

   ```text
   caller=batch-review-ensemble base=<parent> repo=<wt> result=<BATCH_DIR>/<short>.result
   ```

   This is the agent call that review-ensemble allows under "Who may start
   a run", and only from this turn. Never hand it to a subagent. It runs
   the whole review, writes the result file, prints one `batch_result:`
   line, and hands control back here. Continue with these steps; do not
   stop for a pick list.
2. Read `<short>.result`. `error:` or `mode=none`: record it and move on.
3. If `FIX=1` and the `pick=` line has a `Fix:` part other than `none`,
   launch that commit's fixer and go straight to the next commit's
   review. Do not wait. Use `subagent_type: "general-purpose"`, `model:
   "sonnet"` and `effort: "high"` (with `fix=opus`: `model: "opus"`,
   `effort: "medium"`), `description: "Fixer <short>"`, and this prompt:

   ```text
   Read and follow <SKILL_DIR>/prompts/fixer.md.
   WORKTREE=<wt>  MAIN=<REPO>  RUN_DIR=<run_dir from the result>  PICK=default  SHORT=<short>
   CHECKS=<BATCH_DIR>/checks.txt  CHECKLIST=<RE_DIR>/checklists/implementer.md  OUT=<BATCH_DIR>/<short>.fix.md
   Reply with the one line that file asks for.
   ```

Each review starts its seats in parallel. Reviews run one after another,
and the fixers work alongside the later reviews.

When `FIX=0`, go to step 8 after the last review.

### 6. Merge the fixes back

Wait for every fixer and for the baseline. A fixer that returns without
its `.fix.md` gets one retry. Then check each worktree:

```bash
. "<BATCH_DIR>/env.sh" && cd "$REPO"
while IFS="$(printf '\t')" read -r sha short anc wt parent; do
  n=$(git -C "$wt" rev-list --count "$sha..HEAD")
  dirty=$(git -C "$wt" status --porcelain --untracked-files=no | head -1)
  echo "$short anc=$anc fix_commits=$n ${dirty:+DIRTY} $(sed -n 's/^status: //p' "$BATCH_DIR/$short.fix.md" 2>/dev/null)"
done < "$BATCH_DIR/worktrees.tsv"
[ "$(git symbolic-ref --short -q HEAD)" = "$BRANCH" ] && [ -z "$(git status --porcelain --untracked-files=no)" ] \
  && git rev-parse HEAD > "$BATCH_DIR/pre_merge_sha" || echo "batch_error: $BRANCH is not checked out clean in $REPO"
```

On `batch_error`, stop and tell the user. Nothing has been merged yet.

Merge a commit's branch only when `anc=1`, `fix_commits` is 1, and the
worktree is not `DIRTY`. Go in `worktrees.tsv` order:

```bash
git merge --no-ff --no-edit -m "Merge batch-review fixes for <short> (<subject>)" "batch-review/$BATCH_ID/<short>"
```

On a conflict (`git diff --name-only --diff-filter=U`):

- Resolve it here when every conflicted hunk is small and the intent is
  plain. The current branch (later commits) is the base, and the review
  fix is re-applied to that code. If later commits already removed or
  rewrote the code the fix was for, keep the branch side for that hunk
  and record `fix superseded`.
- Never resolve a whole merge with `-X ours`, `-X theirs`, or
  `checkout --ours/--theirs` on a file.
- Anything else (more than 3 files, or intent unclear): `git merge
  --abort`, keep the branch, record `conflict, branch kept`.
- After resolving, `git add` the resolved files by name and `git commit
  --no-edit`.

Record every outcome in `state.md`: `merged`, `merged (conflict
resolved)`, `fix superseded`, `conflict, branch kept`, `not on branch,
branch kept`, `fixer failed`, or `nothing to fix`.

### 7. Remove the worktrees

Before any check runs in the main checkout, so no check scans them:

```bash
. "<BATCH_DIR>/env.sh" && cd "$REPO"
git worktree list --porcelain | sed -n 's/^worktree //p' | grep -F "/batch-review-$BATCH_ID-" \
| while IFS= read -r wt; do
  [ -z "$(git -C "$wt" status --porcelain --untracked-files=no)" ] && git worktree remove --force "$wt" \
    || echo "kept worktree (uncommitted changes): $wt"
done
git worktree prune
git for-each-ref --format='%(refname:short)' "refs/heads/batch-review/$BATCH_ID/" \
  | while read -r b; do git branch -q -d "$b" 2>/dev/null || echo "kept branch: $b"; done
```

`--force` only removes untracked files here, such as dependency symlinks.
Tracked changes were checked first. `git branch -d` deletes only merged
branches.

### 8. Check the merge result (`FIX=1`, when anything was merged)

Skip this step if `HEAD` still equals `pre_merge_sha`.

1. **Checks.** Run them in the main checkout:

   ```bash
   . "<BATCH_DIR>/env.sh" && cd "$REPO"
   bash "$SKILL_DIR/scripts/run_checks.sh" "$BATCH_DIR/checks.txt" "$BATCH_DIR/final_checks.txt"
   ```

   Compare with `baseline.txt`. A regression is a command that now fails
   but passed before, or a new error line in files that
   `git diff --name-only "$(cat "$BATCH_DIR/pre_merge_sha")"..HEAD` lists.
   Failures that were already in the baseline do not count. For a
   regression, fix it here if it is small. Otherwise give it to a
   `general-purpose` subagent (`model: "sonnet"`, `effort: "high"`) with
   the failing output, working in `REPO`. Commit it as `fix: repair checks
   after merging batch-review fixes`, with any trailer your session's
   instructions require, then rerun the checks. Stop after two repair
   rounds and report what still fails.
2. **Lite review.** Invoke `review-ensemble` again with the Skill tool:

   ```text
   lite caller=batch-review-ensemble base=<pre_merge_sha> repo=<REPO> result=<BATCH_DIR>/integration.result
   ```

   If its pick line has `Fix:` items, launch one fixer with `WORKTREE=<REPO>
   MAIN=<REPO> SHORT=integration OUT=<BATCH_DIR>/integration.fix.md` and
   the rest as in step 5. When it commits, run the checks from step 8.1
   once more. Do not run a second review.

## Output

Print, and nothing more:

1. `Batch <BATCH_ID>: <N> commits on <BRANCH> (fixes merged | review only)`.
2. One table row per commit: short SHA, subject, tier, pick line, fix
   result (`fixed <sha7>`, `partial`, `none`, `failed`), merge outcome
   from step 6, and `[report](<run_dir>/report.md)`.
3. When `FIX=1`: `Checks: <same as baseline | N regressions repaired |
   still failing: ...>`, and `Integration review: <pick line>
   [report](...)`, plus whether its fixes were committed.
4. Kept branches and worktrees, each with its reason, or `No branches
   kept.`
5. `Nothing was pushed. Batch files: <BATCH_DIR>`.

When `FIX=0`, end with: `Reply "fix <short>: <pick line>" (one line per
commit, or "fix all") to apply fixes.`

## Applying fixes after a review-only batch

When the user replies to a `FIX=0` batch with pick lines or `fix all`:
run the step 1 checks for `FIX=1` (branch checked out, tree clean), set
`FIX=1` in `env.sh`, and redo step 4 for the chosen commits with branches.
Run step 3, then one fixer per commit with `PICK=<their line>` (or
`default`), all launched in one message. Then do steps 6 to 8 and the
output. The reviews are not rerun.
