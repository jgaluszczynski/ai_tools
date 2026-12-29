---
name: review-ensemble
description: >-
  Run a multi-model code review in one of three modes chosen automatically
  from the diff (override with /review-ensemble full, delta, or lite):
  full launches a preflight-checked lead (Opus 5.6 Low), GPT-6.2 Sol
  Medium, GPT-6.3 Astra Extra High, Gemini 4 Neon Medium, Bugbot and
  Security Review in parallel
  and normalizes their output with a cheap model; delta re-reviews only the
  commits since the last review with two seats and checks whether each
  previous finding was fixed; lite runs one strong seat for small diffs.
  Every mode reads the repo rules, skills, and standing exclusions,
  validates every candidate with an independent model, merges with a
  script, and ends the report with a one-line Fix / Skip pick list. Use
  when the user asks for an ensemble review, a multi-model review, or names
  this skill.
disable-model-invocation: true
---

# Review Ensemble

Several reviewers find more real issues than one. An independent validator
checks every candidate against the code and corrects what the code
disproves. A script applies the merge rules, and a cheap merger turns the
surviving findings into one fix per issue, so the author does not face a
second round of duplicates and nits on GitHub.

Every stage reads its inputs from a run directory on disk and writes its
output there. The parent chat (this chat) only launches subagents, runs
shell commands, and prints the short summary at the end; it never pastes
file contents into a prompt. It writes the report only as the last
[merger fallback](#merger). Do not
edit code, post GitHub comments, or open a pull request unless the user
asks for that next.

## Paths

- `SKILL_DIR`: the directory holding this file (`~/.cursor/skills/review-ensemble`
  after the symlink in the README). Prompt templates are in
  `SKILL_DIR/prompts/`, scripts in `SKILL_DIR/scripts/`, the implementer
  checklist in `SKILL_DIR/checklists/implementer.md`.
- `REPO`: `git rev-parse --show-toplevel`.
- `RUNS_DIR`: `<git common dir>/review-ensemble/<branch>`, one directory
  per branch inside `.git`, so it persists across sessions, is never
  committed, and is writable from the sandbox.
- `RUN_DIR`: `RUNS_DIR/<YYYYmmdd-HHMMSS>`, one per run. Its `head_sha` is
  the reviewed commit; a later run on the same branch finds it there and
  knows it is a second round.

## Modes

| Mode | When | Reviewers | Normalizer | Validator |
| --- | --- | --- | --- | --- |
| `full` | First large review, or sensitive paths | lead, sol, astra, neon, bugbot, security | yes | yes |
| `delta` | A completed earlier run exists for this branch and its commit is an ancestor of HEAD | lead, sol | no (`collect.py`) | yes, plus a fixed / partial / not fixed status for every previous item |
| `lite` | First review with fewer than 150 changed lines, no sensitive paths | lead | no (`collect.py`) | yes |

`scripts/select_mode.py` picks the mode from the diff size (lockfiles
excluded), whether this branch has a completed earlier run, and the paths
touched. Its rules, in order:

1. An override word in the invocation wins: `/review-ensemble full`,
   `delta`, or `lite`. `delta` without a usable earlier run falls back to
   `full` and says so.
2. A sensitive path in the range under review forces `full`: CI
   (`.github/workflows`, `.github/actions`, GitLab, CircleCI, Jenkins,
   Azure pipelines), any path containing auth, oauth, login, security,
   crypto, secret, credential, permission, or rbac, `certs/`, `keys/`,
   `ssl/`, `tls/`, and key or certificate files (`.pem`, `.key`, `.crt`,
   `.p12`, ...). On a second round the range is only the delta.
3. A completed earlier run whose commit is an ancestor of HEAD selects
   `delta`. If nothing changed since it, the mode is `none`: stop and say
   so (`full` re-reviews anyway).
4. Fewer than 150 changed lines selects `lite`.
5. Otherwise `full`. A rewritten branch (earlier commit not an ancestor)
   also gets `full`.

`uncommitted` mode (working tree only) never selects `delta`, because the
earlier working tree was not snapshotted. Announce the choice in one line
before launching anything, for example
`Mode: delta (second round, changes since the review at 3f2a91c). Say /review-ensemble full to override.`

## Reviewers

Resolve once after step 1, never for `none`. Use only exact
`available_subagent_models` slugs. Each row is a `generalPurpose`
subagent. Keep short names stable in filenames even when a slug changes.
Use unique seat names matching `[A-Za-z0-9_-]+`; reserve `bugbot`,
`security` and `tools` for non-model inputs. Include every expected seat
in `SEATS`, even if skipped or failed.

| Seat | Base slug | Modes | Policy |
| --- | --- | --- | --- |
| `sol` | `gpt-6.2-sol-medium` | full, delta | pinned |
| `astra` | `gpt-6.3-astra-xhigh` | full | pinned |
| `neon` | `gemini-4-neon-medium` | full | pinned |
| `lead` | `claude-opus-5-6-low` | all | strongest qualifying savings over this base |

Run once, reusing the preflight cache:

```bash
python3 ~/.cursor/skills/coding-model-preflight/scripts/preflight.py select --json \
  --compare claude-opus-5-6-low
```

Reserve pinned and user-selected models first. For `lead`, try
`tasks.coding.comparisons[base].upgrades` in
order. Require an available slug, no duplicate model family (same base
at a different effort counts as a duplicate), and no loss of provider
diversity in the mode. Reserve the other seats' bases while resolving.
Upgrades already require a fresh weighted score at least as high and
at least 20% lower cost/task. Record the score and cost comparison in
`SEATS` for any change.

Missing script, bad JSON, stale/single-source data or no qualifying
upgrade: keep the base. If `lead` is unavailable, try
`claude-opus-5-5-medium` as an availability fallback, not a savings
claim. Never replace a user pin. Skip and name unavailable seats; if
no model reviewer remains, stop and offer `full` or a new selection.

Complementary reviewers (`full` mode only), each with its own subagent
type:

| Short name | Subagent type | Description |
| --- | --- | --- |
| `bugbot` | `bugbot` | `Bugbot` |
| `security` | `security-review` | `Security Review` |

If `bugbot` or `security-review` is not an available subagent type, skip it
and say so. Do not review in place for it; the model panel covers that.

## Rules, skills, and exclusions

`scripts/collect.py context` writes two inputs every reviewer and the
validator read, in every mode:

- `instructions.md`: every repo rule file in full
  (`.github/copilot-instructions.md`, `.github/instructions/`, `AGENTS.md`,
  `CLAUDE.md`, `.cursor/rules/`, `.cursor/BUGBOT.md`), then an index of
  every `SKILL.md` in the repository with its name and description,
  including `.cursor/skills/` when git ignores it. The
  reviewer prompt makes checking the change against the applicable rules
  and the relevant skills part of the review, with category `compliance`,
  so no separate compliance pass is needed.
- `ignore.md`: standing exclusions from `.cursor/review-ignore.md` in the
  repo and `~/.cursor/review-ignore.md` for every repo, for example
  `- TestRail tc_id values are out of scope.` Reviewers do not report them
  and the validator drops any candidate that falls under one.

## Support model fallbacks

For each stage below, take the first eligible slug in
`available_subagent_models`. If launch rejects it as unavailable, advance
in order without retrying that slug. These are availability fallbacks,
not benchmark upgrades. Respect explicit user pins and record the actual
slug or terminal fallback in `SEATS`. Never rerun completed stages.

## Normalizer

`full` mode only. One `generalPurpose` subagent turns the raw reviewer
files into `normalized.json` and `candidates.json` before validation. It
reads and writes only inside `RUN_DIR` (about 12 tool calls), never opens
the repository, and never runs a command. Try in order:

1. `claude-haiku-5-5-thinking-medium`
2. `deepseek-v41-flash-1017-high`
3. `gemini-3.8-flash-high`
4. `composer-2.5-fast`
5. If exhausted, use the first available [merger](#merger) model or
   the parent to run the normalizer prompt **before** validation.
   Record who normalized. Do not write the report until after step 7.

It maps Bugbot, Security Review, and tools rows into the model schema,
matches duplicates by underlying issue, numbers the candidates, records
which reviewers reported each one and at what severity, unions the
`checked` sentences, and keeps the `declined` items two or more reviewers
shared. `candidates.json` carries no reviewer names; `normalized.json`
carries them under `agreement`.

In `lite` and `delta` mode, `scripts/collect.py findings` discovers
`findings.<seat>.json` in the current run directory in seat-name order
and writes the same two files without a model: one candidate per finding,
no matching. The validator marks duplicates with `duplicate_of` and the
merge script folds them.

## Validator

One `generalPurpose` subagent checks every candidate in `candidates.json`
against the code and writes `verdicts.json`. A model favors findings it
produced, so the validator is a non-Anthropic model that is not seated in
the current mode. Start at the mode's entry below and continue down the
list. At **every** step exclude all efforts of each resolved reviewer
model, including substitutions. For example, a seated Neon Medium rules
out both Neon Low and Neon High.

1. `lite`: `gpt-6.2-sol-medium`
2. `delta`: `gemini-4-neon-low`, then `gemini-4-neon-medium`
3. `full`: `gpt-6.2-astra-medium`, then `gemini-3.8-flash-high`

If exhausted, run the merge with `--no-validator` (every candidate counts
as unchecked: single-reviewer rows drop, rows with two or more reviewers
keep their reviewers' severity; previous items take the reviewers' status
when they agree, else `disputed`) and say so in Coverage.

It returns a boolean verdict per candidate, drops candidates that fall
under `ignore.md`, and marks duplicates. When the code confirms a defect
but disproves a statement in its `issue` text, it returns a corrected
`issue` instead of dropping the candidate. In `delta` mode it also writes
`previous_verdicts.json`, its own fixed / partial / not fixed status for
every previous item, which overrides the reviewers'. Above 20 candidates,
launch two validators in parallel with the same model, each with an `IDS`
range and its own `OUT` file (`verdicts.1.json`, `verdicts.2.json`); the
merge script reads every `verdicts*.json`, and only the first validator
writes `previous_verdicts.json`.

## Merge script

`python3 SKILL_DIR/scripts/merge.py RUN_DIR` applies the merge rules
deterministically and costs no tokens. It reads `normalized.json`,
`verdicts*.json`, `changed_files.txt`, and in `delta` mode
`previous.json` and `previous_verdicts.json`; writes `merged.json`,
`coverage.json`, `issues.json` (every issue with who reported it and what
happened to it), `summary.md` (Verdict, Previous findings in `delta` mode,
Findings table, `Deferred:` line, Coverage counts), and `pick_list.md`;
and prints `summary.md` and the pick list. The rules:

- One row per candidate; its fix becomes one proposal. A candidate the
  validator marks `duplicate_of` another is folded into it: its reviewers
  join that row's `agreed_by`, and it counts as a duplicate.
- Drop any row the validator returns `drop`, regardless of agreement.
- A row that would be listed, but that the validator matched to an existing
  PR comment (`on_pr`), is left out of the table, the Assumptions table, and
  the pick list. One `Already flagged on the PR:` line counts them and links
  the comments. They still count toward the verdict status.
- Keep a row when two or more reviewers agree, or when exactly one
  reviewer reports it at `medium` or `high` and the validator returns a
  checked `keep`. Bugbot, Security Review, and `tools` count as reviewers.
- A verdict whose reason starts with `unchecked` is not a validated keep:
  a single-reviewer row drops; a row with two or more reviewers keeps its
  reviewers' severity.
- Drop single-reviewer `low` findings and anything whose file is not in
  `changed_files.txt`.
- When the validator's severity differs from the reviewers', use the
  validator's and append `(reviewers: <severity>)` to the Finding.
- When `corrected_issue` is not null, use it as the Finding.
- A kept row that depends on an assumption the PR title or body states
  (`assumption` is not null; the validator's answer wins) goes to the
  `### Assumptions to confirm` table as `A1`, `A2`, ... instead of the
  Findings table, even when a single reviewer raised it at `low`. The
  Verdict sentence names these rows, but they never change the verdict
  status or enter the pick list.
- Order: `high` correctness, security, and reliability first, then other
  `high`, then `medium`, then `low`; ties by agreement count, then id.
- At most 10 rows; the rest go on one `Deferred:` line.
- Verdict: `not ready` when any `high` row remains, `ready` when the
  table is empty, else `ready with fixes`. In `delta` mode the sentence
  also names the previous items that are not `fixed`.
- Pick list: `Fix:` every `high` and `medium` row plus previous items that
  are `partial`, `disputed`, or `unchecked`; `Skip:` every `low` row
  (`low, deferrable`) and previous items still `not_fixed` (`left unfixed
  last round`, usually a deliberate skip). For example
  `Fix: 1, 3, P2 / Skip: 4 (low, deferrable)`.

It exits 2 with `merge_error: <reason>` on malformed input (a candidate
without a verdict, an unknown severity or verdict, a duplicate verdict
id, a `duplicate_of` cycle). Fix the input (usually by retrying the stage
that wrote it) rather than merging by hand.

## Merger

One `generalPurpose` subagent reads `summary.md`, `merged.json`,
`coverage.json`, and `pick_list.md`, opens the cited lines, and writes
`RUN_DIR/report.md` with Fixes, Verify all, the full Coverage section, and
the Pick list as the last section. It may not add, drop, reorder, re-grade,
or reword a row. Synthesis against a fixed table does not need the most
expensive model. Try in order:

1. `gpt-6.2-sol-medium`
2. `claude-haiku-5-5-thinking-xhigh`
3. `claude-haiku-5-5-thinking-high`
4. `gemini-3.8-flash-high`
5. `glm-5p3-high`
6. If none is available, the parent writes `report.md` itself following
   `SKILL_DIR/prompts/merger.md` and says so in Coverage.

The chat model is never asked to switch for this skill; whatever runs the
chat only orchestrates.

## Run

1. Pick the mode and create the run directory, writing every input with
   shell redirects. Set `DIFF_MODE=uncommitted` only when the user asks
   for uncommitted changes only; the default is `branch` (base..HEAD plus
   the working tree). Set `OVERRIDE` to `full`, `delta`, or `lite` when
   the invocation contains that word, else leave it empty. Set `PLAN` to
   the absolute path when the invocation contains `plan=<path>` (an
   impl-plan per-PR file, or a whole plan that was not split), else leave
   it empty. When it is empty, the block takes the first `Plan: <path>`
   line in the PR body, which impl-plan writes into each PR description.
   The plan's content joins `intent.md`, so reviewers check the code
   against what that PR was supposed to do. Set `PR` to the PR link or
   number when the invocation contains one, else leave it empty (the block
   then looks up the PR of the current branch).

   ```bash
   SKILL_DIR=~/.cursor/skills/review-ensemble
   REPO=$(git rev-parse --show-toplevel) && cd "$REPO"
   DIFF_MODE=branch
   OVERRIDE=
   PLAN=
   PR=
   DEFAULT_BRANCH=$(git symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null || echo origin/main)
   BRANCH=$(git branch --show-current); BRANCH=${BRANCH:-detached-$(git rev-parse --short HEAD)}
   RUNS_DIR="$(cd "$(git rev-parse --git-common-dir)" && pwd)/review-ensemble/$(printf %s "$BRANCH" | tr '/' '_')"
   BASE=$(git merge-base HEAD "$DEFAULT_BRANCH")
   MODE=
   PR_ERROR=
   if [ -n "$PR" ]; then
     PR_HEAD=$(gh pr view "$PR" --json headRefOid --jq .headRefOid)
     PR_BRANCH=$(gh pr view "$PR" --json headRefName --jq .headRefName)
     # A branch stacked on the PR also contains its head, so check the name.
     if [ -z "$PR_HEAD" ]; then PR_ERROR="cannot read $PR"
     elif [ "$PR_HEAD" != "$(git rev-parse HEAD)" ] && ! { [ "$PR_BRANCH" = "$BRANCH" ] \
       && git merge-base --is-ancestor "$PR_HEAD" HEAD 2>/dev/null; }; then
       PR_ERROR="$BRANCH is not an up-to-date checkout of $PR (branch $PR_BRANCH at $PR_HEAD)"
     fi
   fi
   if [ -n "$PR_ERROR" ]; then echo "pr_error: $PR_ERROR"
   else
     eval "$(python3 "$SKILL_DIR/scripts/select_mode.py" --runs-dir "$RUNS_DIR" \
       --base "$BASE" --diff-mode "$DIFF_MODE" ${OVERRIDE:+--override "$OVERRIDE"})"
     echo "Mode: ${MODE:-unknown} ($MODE_REASON)"
   fi
   if [ -n "$MODE" ] && [ "$MODE" != none ]; then
     [ "$MODE" = delta ] && BASE=$PREV_SHA
     RUN_DIR="$RUNS_DIR/$(date +%Y%m%d-%H%M%S)" && mkdir -p "$RUN_DIR"
     echo "$MODE" > "$RUN_DIR/mode"
     echo "$MODE_REASON" > "$RUN_DIR/mode_reason"
     echo "$BASE" > "$RUN_DIR/base_sha"
     git rev-parse HEAD > "$RUN_DIR/head_sha"
     echo "$DIFF_MODE" > "$RUN_DIR/diff_mode"
     echo "$PR" > "$RUN_DIR/pr_link"
     gh pr view ${PR:+"$PR"} --json title,body,url \
       --jq '"# " + .title + "\n\n" + .url + "\n\n" + (.body // "")' \
       > "$RUN_DIR/intent.md" 2>/dev/null \
       || git branch --show-current > "$RUN_DIR/intent.md"
     if grep -q '^# ' "$RUN_DIR/intent.md"; then
       echo "Intent: PR description of $(sed -n 3p "$RUN_DIR/intent.md")"
     else echo "Intent: no PR description, branch name only"; fi
     PLAN_SOURCE=invocation
     if [ -z "$PLAN" ]; then
       PLAN_SOURCE="PR body"
       PLAN=$(sed -n 's/^Plan: *`\{0,1\}\([^` |]*\).*/\1/p' "$RUN_DIR/intent.md" | head -1)
     fi
     PLAN=${PLAN/#\~/$HOME}
     if [ -n "$PLAN" ]; then
       if [ -f "$PLAN" ]; then
         { printf '\n# Plan for this PR (%s)\n\n' "$PLAN"; cat "$PLAN"; } >> "$RUN_DIR/intent.md"
         echo "Plan: $PLAN (from $PLAN_SOURCE)"
       elif [ "$PLAN_SOURCE" = invocation ]; then echo "plan_error: $PLAN not found"
       else echo "Plan: $PLAN (from PR body) not found, reviewing without it"; fi
     fi
     python3 "$SKILL_DIR/scripts/collect.py" context "$RUN_DIR"
     [ -z "$PR" ] || python3 "$SKILL_DIR/scripts/collect.py" comments "$RUN_DIR" "$PR"
     if [ "$DIFF_MODE" = branch ]; then git diff "$BASE"..HEAD; fi > "$RUN_DIR/diff.patch"
     git diff HEAD > "$RUN_DIR/worktree.patch"
     git ls-files --others --exclude-standard > "$RUN_DIR/untracked.txt"
     { [ "$DIFF_MODE" = branch ] && git diff --name-only "$BASE"..HEAD
       git diff --name-only HEAD
       cat "$RUN_DIR/untracked.txt"; } | sort -u > "$RUN_DIR/changed_files.txt"
     if [ "$MODE" = delta ]; then
       cp "$PREV_RUN/report.md" "$RUN_DIR/previous_report.md"
       python3 "$SKILL_DIR/scripts/collect.py" previous "$RUN_DIR" "$PREV_RUN"
     fi
     echo "$RUN_DIR"
   fi
   ```

   Print the `Mode:` line to the user with the override hint (see Modes)
   and the `Intent:` line. With a PR link, the block also saves the PR's
   comments to `pr_comments.json`. Only the validator reads them, so the
   reviewers stay independent. On `collect_error` from that command,
   continue and say that findings were not compared with PR comments.
   On `pr_error`, stop and tell the user: a review
   without the description they linked, or of a different checkout, is not
   what they asked for. Do not check out the PR unless they ask.
   If `MODE` is `none`, stop there. If it is `unknown` (`select_mode.py`
   printed `select_error`, usually because `refs/remotes/origin/HEAD` is
   unset and `origin/main` does not exist), ask the user for the base
   branch and rerun the block with it. If `gh pr view` fell back to the branch name and the user
   described the change, append that description to `intent.md` in one
   short `echo`. Print the `Plan:` line when the block printed one. On
   `plan_error`, ask the user for the right path and append it with the
   same block; do not review without the plan they asked for. A plan
   named in the PR body that is not on this machine (another author's
   path) does not stop the review.
2. Optional tools pass. If the repository documents a test or lint command
   that only reads the tree (for example `make test`, `pytest`, `ruff
   check`, `black --check`, `tsc --noEmit`) and it finishes in a few
   minutes, run it once, redirected:

   ```bash
   { echo "command: make test"; make test; } > "$RUN_DIR/tools.txt" 2>&1
   ```

   Never run a formatter, an autofix target, or anything that writes to
   the tree (`make lint/all`, `make format`, `ruff --fix`, `black .`
   without `--check`). If no such command exists or it is slow, write
   `echo "skipped: <reason>" > "$RUN_DIR/tools.txt"` instead. In `full`
   mode the normalizer turns failures inside the diff into `tools` rows;
   in `lite` and `delta` mode the reviewers report them.
3. Write the resolved model of each model reviewer, one `name=slug` line
   each, so the run's stats name models and not only seats:

   ```bash
   printf '%s\n' "<short name>=<slug>" ... > "$RUN_DIR/seats"
   ```

   Then, in one turn, launch every reviewer of the mode in parallel:
   - The resolved model reviewers from the Modes table, `description` set to
     `Reviewer <short name>`, each with this prompt and nothing else:

     ```text
     Read and follow <SKILL_DIR>/prompts/reviewer.md.
     RUN_DIR=<RUN_DIR>  SEAT=<short name>  REPO=<REPO>
     Write your JSON to RUN_DIR/findings.<short name>.json and reply with the one line that file asks for.
     ```

   - `full` mode only: `bugbot` with `description: "Bugbot"` and
     `security-review` with `description: "Security Review"`. They cannot
     read `RUN_DIR`, so they take the fixed inline form; keep the intent
     to the PR title or one sentence (with `PLAN` set, the first sentence
     of the plan's Intent), and add the exclusions sentence only
     when `.cursor/review-ignore.md` exists in the repo:

     ```text
     Full Repository Path: <REPO>
     Diff: <"branch changes" | "uncommitted changes">
     Custom Instructions: Intent of the change: <one line>. Treat it as a claim to verify. Do not report anything listed in .cursor/review-ignore.md.
     ```

   In Multitask mode set `run_in_background: true` on all of them. The
   prompts carry tool-call budgets (60 for reviewers, 40 for the
   validator, 30 for the merger, 12 for the normalizer); the `Task` tool
   has no turn parameter, so the budgets are advisory and each subagent
   reports its own.
4. When Bugbot and Security Review return, write each table verbatim to
   `RUN_DIR/findings.bugbot.md` and `RUN_DIR/findings.security.md` with
   the Write tool. These two writes are the only reviewer output the
   parent re-emits. If a model reviewer fails before writing its file,
   retry that one reviewer once with the same prompt. If Bugbot reports it
   could not compute the diff, retry it once with `Diff: natural language`
   and a `Change Description` listing each changed file. Then continue with
   whoever returned.
5. Build the candidate list.
   - `full`: launch the normalizer, `description: "Normalizer"`:

     ```text
     Read and follow <SKILL_DIR>/prompts/normalizer.md.
     RUN_DIR=<RUN_DIR>
     Write normalized.json and candidates.json there and reply with the one line that file asks for.
     ```

     Retry a failed run once; if it still fails, use the terminal
     [normalizer fallback](#normalizer) with the same prompt.
   - `lite` and `delta`: run the collector:

     ```bash
     python3 "$SKILL_DIR/scripts/collect.py" findings "$RUN_DIR"
     ```

     On `collect_error: findings.<seat>.json ...`, retry that reviewer
     once, then rerun the collector.
6. If `normalized.json` has an empty `candidates` array and `previous.json`
   is absent or an empty array, skip validation: there is nothing to
   check. Go to step 7 with `validator=not needed`. Never skip a delta
   recheck just because there are no new findings. Otherwise launch the
   validator, `description: "Validator"`:

   ```text
   Read and follow <SKILL_DIR>/prompts/validator.md.
   RUN_DIR=<RUN_DIR>  REPO=<REPO>  OUT=verdicts.json
   Write your verdicts there and reply with the one line that file asks for.
   ```

   Above 20 candidates (from the normalizer's or collector's reply),
   launch two in parallel with `IDS=1-<N/2>  OUT=verdicts.1.json` and
   `IDS=<N/2+1>-<N>  OUT=verdicts.2.json`. Retry a failed validator once;
   if it still fails, run the merge with `--no-validator` and say so.
7. Run the merge and keep its output for the final message:

   ```bash
   python3 "$SKILL_DIR/scripts/merge.py" "$RUN_DIR"
   ```

   On `merge_error`, fix the stage it names (rerun the validator for a
   missing verdict or a bad `duplicate_of`, the normalizer or collector
   for a malformed candidate) and run it again.
8. Launch the merger, `description: "Merger"`:

   ```text
   Read and follow <SKILL_DIR>/prompts/merger.md.
   RUN_DIR=<RUN_DIR>  REPO=<REPO>
   SEATS: mode=<mode>, reviewers=<each short name=slug, type, skipped or failed>, normalizer=<slug | collect.py | parent>, validator=<slug | not needed | none>, merger=<slug | parent>
   Write report.md there and reply with the one line that file asks for.
   ```

9. Stamp the report. Prepend a fingerprint of what was reviewed and when
   the review finished, so a pasted report can be matched to its commit:

   ```bash
   cd "$REPO"
   HEAD_SHA=$(cat "$RUN_DIR/head_sha")
   MODIFIED=$(grep -c '^diff --git' "$RUN_DIR/worktree.patch")
   UNTRACKED=$(grep -c . "$RUN_DIR/untracked.txt")
   DIGEST=$({ cat "$RUN_DIR/diff.patch" "$RUN_DIR/worktree.patch"
              while IFS= read -r f; do printf '%s\0' "$f"; shasum -a 256 < "$f"; done < "$RUN_DIR/untracked.txt"; } 2>/dev/null \
            | shasum -a 256 | cut -c1-16)
   {
     printf '# Review of %s @ %s\n\n' "$(basename "$REPO")" "$(git rev-parse --short "$HEAD_SHA")"
     printf -- '- Commit: `%s` %s (%s)\n' "$HEAD_SHA" "$(git log -1 --format=%s "$HEAD_SHA")" "$(git branch --show-current)"
     printf -- '- Base: `%s` (diff mode: %s)\n' "$(cat "$RUN_DIR/base_sha")" "$(cat "$RUN_DIR/diff_mode")"
     printf -- '- Review mode: %s (%s)\n' "$(cat "$RUN_DIR/mode")" "$(cat "$RUN_DIR/mode_reason")"
     printf -- '- Working tree included: %s modified, %s untracked file(s)\n' "$MODIFIED" "$UNTRACKED"
     printf -- '- Diff digest: `sha256:%s` (diff.patch + worktree.patch + untracked contents)\n' "$DIGEST"
     printf -- '- Review completed: %s\n\n' "$(date '+%Y-%m-%d %H:%M:%S %Z')"
     cat "$RUN_DIR/report.md"
   } > "$RUN_DIR/report.tmp" && mv "$RUN_DIR/report.tmp" "$RUN_DIR/report.md"
   head -8 "$RUN_DIR/report.md"
   ```

10. Open the report twice: in the current IDE window and in TextEdit, so a
    window always pops up when the review is ready and the text can be
    copied from either. Run this one command with `required_permissions:
    ["all"]` on the first attempt, not as a retry: inside the sandbox
    `open` cannot reach LaunchServices and the Cursor CLI fails its
    codesign check, which is why the report used to open only sometimes.
    The `cursor` binary is not on the agent shell's `PATH`, so use the
    absolute path. The CLI cannot open a Markdown preview; the user can
    press `Cmd+Shift+V` in the opened tab.

    ```bash
    REPORT="$RUN_DIR/report.md"
    /Applications/Cursor.app/Contents/Resources/app/bin/cursor -r "$REPORT"; echo "cursor exit=$?"
    open -e "$REPORT"; echo "textedit exit=$?"
    python3 ~/.cursor/skills/review-ensemble/scripts/record.py "$RUN_DIR"; echo "record exit=$?"
    ```

    The last line saves who found what to
    `~/.local/share/review-ensemble/runs/`, outside every repository, for
    `/workday` review stats. It needs the same permissions.

    If any exit code is non-zero, say so in the Output instead of
    ignoring it.
11. Print the Output.

## Output

Print exactly this and nothing more:

1. The `Mode:` and `Intent:` lines from step 1, and the `Plan:` line when
   there was one.
2. The `Commit:` and `Review completed:` lines from the stamp in step 9.
3. The `summary.md` content from step 7 (Verdict, Previous findings in
   `delta` mode, Findings table, `Deferred:` line and Assumptions to
   confirm table when present, the two Coverage count lines).
4. One line naming any reviewer of the mode that was skipped or failed, or
   `All <N> reviewers for <mode> mode reported.`
5. `Report: <RUN_DIR>/report.md`, plus `(did not open in <cursor|textedit>)`
   when step 10 reported a non-zero exit for either, and `(run stats not
   saved)` when `record` did.
6. `Pick list: <the line from pick_list.md>`, then
   `Reply with this line, edited as you like, to apply the fixes.`

The Fixes, Verify all, and full Coverage sections live in `report.md`.
Do not apply fixes until the user replies.

Never claim the panel is the best set of reviewers for this repository.

## Applying the fixes

When the user replies with a pick list (`Fix: 1, 3 / Skip: 2 (why)`) or
asks to apply the fixes:

1. Apply only the `Fix:` items, following their blocks in `report.md`.
   Leave `Skip:` items alone.
2. Before calling the work done, follow
   `SKILL_DIR/checklists/implementer.md` (file modes, path handling,
   secret-like test values) on the changed files, then run the repo's own
   checks.
3. If a Skip reason is a standing scope rule rather than a judgment about
   this change (for example `tc_id is out of scope`), offer to append it
   to `.cursor/review-ignore.md` so later reviews stop raising it.
4. Do not commit, push, or post comments unless asked. A later
   `/review-ensemble` on this branch picks `delta` mode and checks each
   fixed item.
