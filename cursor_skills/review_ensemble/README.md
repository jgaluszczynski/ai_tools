# Review Ensemble

Cursor skill that reviews a diff with four models plus Bugbot and Security
Review in parallel, normalizes and deduplicates their output with a cheap
model, validates every candidate with an independent model, applies the
merge rules with a script, and has a cheap merger write one deduplicated
findings table with numbered fix proposals, a merge verdict, and a
one-line `Fix: ... / Skip: ...` pick list. Second rounds and small diffs
run cheaper modes (see below). See [SKILL.md](SKILL.md) for the panel and
the run steps, [prompts/](prompts/) for the reviewer, normalizer,
validator, and merger prompts, [scripts/](scripts/) for mode selection
(`select_mode.py`), collection (`collect.py`), and the merge rules
(`merge.py`) and run records (`record.py`), and
[checklists/implementer.md](checklists/implementer.md)
for the checks the implementing agent runs before asking for a review.

## Setup

Install the skill symlink (once):

```bash
ln -sfn "$(pwd)" ~/.cursor/skills/review-ensemble
```

Invoke it explicitly with `/review-ensemble`. The skill has
`disable-model-invocation: true`, so the agent loads it only when named.

Add a PR link to review against that PR's description; the run stops if
that PR is not what is checked out. Without a link, the skill
uses the PR of the current branch. A finding that depends on an assumption
the description states is listed under "Assumptions to confirm" and does
not count as an issue.

With a PR link, the run also reads the comments already on the PR. A
finding one of them reports is counted and linked in one "Already flagged
on the PR" line, and is left out of the table, the pick list, and
`/review-comment`. It still counts toward the verdict.

Add `plan=<path>` to review against an [impl-plan](../impl_plan/README.md)
file for this PR (a per-PR file, or the whole plan when it was not split).
Without it, the skill uses the first `Plan: <path>` line in the PR body,
which impl-plan puts in every PR description; a path that does not exist
on this machine is skipped with a note. The plan is appended to the PR
title and body in `intent.md`, and reviewers report acceptance criteria
the code does not meet.

When the run finishes, the skill stamps `report.md` with the reviewed
commit, base, working-tree state, a sha256 digest of the reviewed patches
and untracked files, and completion time, then opens it both
in the current Cursor window (`cursor -r`) and in TextEdit (`open -e`) so
a window always appears and the text can be copied from either. Both
commands run outside the shell sandbox, which blocks them. The Cursor CLI
cannot open a Markdown preview directly, so press `Cmd+Shift+V` in the
opened tab to get the rendered view.

## Modes

| Mode | Picked when | Seats |
| --- | --- | --- |
| `full` | First review, or the change touches CI, auth, security, or certs and keys | Six reviewers, normalizer, validator |
| `delta` | A completed earlier run exists for the branch | Lead and Sol on the commits since that run, validator; each previous finding gets fixed / partial / not fixed |
| `lite` | First review under 150 changed lines, no sensitive paths | Lead, validator |

The skill announces the mode in one line; `/review-ensemble full`,
`delta`, or `lite` overrides it. Runs are kept per branch under
`.git/review-ensemble/<branch>/<timestamp>/` (inside the git directory,
so never committed, and writable from the agent sandbox, unlike
`~/.cursor`). Each run records the reviewed commit in `head_sha`, which
is how the next run knows it is a second round. Delete old runs with
`rm -rf .git/review-ensemble` when they are no longer needed.

Delta mode replaces the "evaluate the fixes I pushed" runs: it reviews
only `git diff <last-reviewed-sha>..HEAD`, passes the previous report in,
and asks each reviewer whether every previous item was fixed and whether
the fix broke anything. The validator re-checks each answer against the
code. It skips the normalizer because two seats rarely duplicate each
other; the validator marks the duplicates they do produce
(`duplicate_of`), and the merge script folds them.

Lite and delta collect every `findings.<seat>.json` in the run directory
in seat-name order. Full normalization uses the same discovery rule plus
the specialist Markdown and tool inputs. A new model seat needs no script
change: use a unique short name matching `[A-Za-z0-9_-]+` (except `bugbot`,
`security`, `tools`). Coverage compares files received with the expected
seats in `SEATS`, so a missing reviewer stays visible even after a swap.

## Repo rules, skills, and exclusions

Every reviewer reads the repo rule files in full and an index of every
`SKILL.md` in the repository (including `.cursor/skills/` when git ignores
it), and checks the change against the ones that
apply (findings with category `compliance`), so no separate compliance
pass is needed.

Standing exclusions go in `.cursor/review-ignore.md` (per repo) or
`~/.cursor/review-ignore.md` (every repo), one item per line, for
example:

```markdown
- TestRail tc_id values are out of scope.
```

Reviewers do not report them and the validator drops any candidate that
falls under one. When you answer a pick list with a Skip reason that is a
standing rule, the skill offers to append it there.

## Why a panel

GitHub's [ReviewBench](https://review-bench.ai/) leaderboard (2026-10 capture)
shows every reviewer with precision in a narrow 84-90% band while grounded
recall ranges from 26% down to under 10%. The gap between reviewers is what
they miss. GitHub reported that a multi-model ensemble raised recall 13.6%
and addressed rate 8% in production while comment volume rose 61%. The merge
step in this skill keeps the recall and removes the volume: one instruction
per issue, duplicates and single-reviewer nits dropped.

## Panel choice

The lead is Claude Opus 5.6 Low across all modes. GPT-6.2 Sol Medium
joins for delta and full; GPT-6.3 Astra Extra High and Gemini 4 Neon
Medium join for full. All but the lead are pinned. The lead checks
[preflight](../coding_model_preflight/README.md) once per run, using
fresh weighted **coding** comparisons. No lower score is allowed and a
replacement must save at least 20% per benchmark task, preserve provider
diversity and avoid duplicate efforts of a seated model. Missing or
degraded preflight, or no row for the base, leaves it alone. The lead can
fall back to Opus 5.5 Medium if unavailable. Coverage reports the actual
model slugs.

Scores and prices are a snapshot from **2026-12-29**:

| Seat | Model | full | delta | lite | CursorBench | AA engineering | Coding score | Cost/task |
| --- | --- | :-: | :-: | :-: | --: | --: | --: | --: |
| `lead` | Claude Opus 5.6 Low | ✓ | ✓ | ✓ | 58.9 | 70 | 63.3 | $2.27 |
| `sol` | GPT-6.2 Sol Medium | ✓ | ✓ | – | 50.5 | 57 | 53.1 | $0.79 |
| `astra` | GPT-6.3 Astra Extra High | ✓ | – | – | 64.4 | 65 | 64.6 | $6.49 |
| `neon` | Gemini 4 Neon Medium | ✓ | – | – | 57.7 | 64 | 60.2 | $3.07 |
| `bugbot` | Bugbot | ✓ | – | – | n/a | n/a | n/a | n/a |
| `security` | Security Review | ✓ | – | – | n/a | n/a | n/a | n/a |

Coding score is 60% CursorBench and 40% Artificial Analysis engineering
index (via OpenRouter). Cost/task is CursorBench's benchmark figure, not
the price of one review. The model seats add up to $12.62 in `full`, $3.06
in `delta` and $2.27 in `lite`, without Bugbot, Security Review, the
normalizer, validator or merger.

Each run records which models reported each finding and what happened to
it, outside the repository (`scripts/record.py`). Compare the seats with
[`/workday` review stats](../workday/README.md#review-ensemble-stats).

Bugbot and Security Review run alongside the panel because they use their
own harnesses and prompts, which adds coverage the model panel does not
duplicate. Their rows are normalized into the same schema and count toward
agreement in the merge.

Greptile's [model inversion](https://www.greptile.com/blog/model-inversion)
result (1,000 PRs: a reviewer model different from the authoring model finds
roughly 10% more P0/P1 bugs, because a model tends to miss the bug classes it
introduces) is context for future seat decisions. It argues for keeping at
least one non-Anthropic seat when most code in a repository is written with
Claude; it did not change the panel.

## Why a validator

Every production reviewer studied has a verification stage between
generation and output: Copilot code review runs an `Autovalidate` job after
its agent stage ([example Actions run](https://github.com/keithah/multi-provider-code-review/actions/runs/21332184745)),
Claude Code Review has a Find, Verify, Rank, Post pipeline with voting
verifiers ([docs](https://code.claude.com/docs/en/code-review)), Bugbot's
launch pipeline ended in a validator model
([Building a better Bugbot](https://cursor.com/blog/building-bugbot)), and
Uber's uReview chains generation, filtering, validation, and deduplication
([blog](https://www.uber.com/us/en/blog/ureview/)).

Two details shaped the validator prompt. Sourcery found that a generic "is
this useful?" judge did nothing (43% vs 42% useful) while decomposed yes/no
criteria (valid to the code, actionable, specific, valuable to the author)
took usefulness from the low 40s to about 60%
([post](https://www.sourcery.ai/blog/improving-llm-responses)); Greptile
found a 1-10 severity judge "nearly random"
([post](https://www.greptile.com/blog/make-llms-shut-up)). So the validator
returns booleans with quoted evidence, not a score. Trail of Bits notes that
a model "favors findings it produced when asked to check them"
([spec-to-code-compliance](https://github.com/trailofbits/skills/blob/main/plugins/spec-to-code-compliance/skills/spec-to-code-compliance/SKILL.md)),
so the validator is a non-Anthropic model outside the seated model families
and never sees reviewer names or agreement counts. Skip this call only
when both new candidates and previous items are empty. The merge script
reports `not needed` in that case, distinct from a failed validator.

Lite starts with Sol Medium, delta with Neon Low then Neon Medium, and
full with GPT-6.2 Astra Medium. Each mode can continue down the chain
to Gemini Flash. Every fallback must be outside the actual reviewer
families. If none qualifies, `--no-validator` drops unverified solo
findings and Coverage records the loss of validation.

With a validator in place, the merge keeps single-reviewer `medium` and
`high` findings that survive it instead of dropping them. ReviewBench shows
precision in a narrow band for every product and rank decided by recall, and
GitHub's ensemble gained its +13.6% recall by keeping findings that one run
surfaced and another confirmed.

The validator also corrects a finding instead of dropping it when the code
confirms the defect but disproves a statement in its text (the impact, a
name, a location). SpotOn's `ai-pr-review` verifier does the same, on the
reasoning that a posted finding should not carry a claim the code refutes.
Full normalization tries Haiku Medium, DeepSeek Flash, Gemini Flash,
then Composer. If none is available, the merger fills in before validation.
The merge script applies the decision rules. Each subagent prompt also
carries a tool-call budget; the `Task`
tool has no turn cap, so the budgets are advisory and any `budget reached`
is reported in Coverage.

## Why files and a script

An earlier version of this skill had the parent chat carry every byte
between stages: it pasted the repo instruction files into four reviewer
prompts and the validator prompt, pasted all six raw reviewer outputs into
the normalizer prompt, pasted the candidate list into the validator
prompt, applied the merge rules in its head, and wrote the whole report.
Each of those is parent output, and output tokens cost roughly five times
input tokens; the parent is also usually the most expensive model in the
session. That added up to an estimated 20-30k output tokens per run on
top of the reviewers' own work.

Now every stage reads from and writes to a run directory. The parent
writes the inputs with shell redirects (zero tokens), launches each
subagent with a five-line prompt that points at a template in
`prompts/`, runs `scripts/merge.py` to apply the merge rules (zero
tokens, deterministic, covered by `tests/test_merge.py` through
`make test`), and prints the script's summary plus the report path. The
only reviewer output the parent re-emits is the two small Bugbot and
Security Review tables, because those subagents cannot read files.
Expected parent output per run is now 2-3k tokens.

SpotOn's `ai-pr-review` CI pipeline moves data the same way (artifacts and
files, JS for the deterministic steps, a model only where judgment is
needed), which is where the pattern was borrowed from.

### Merger seat

The merger writes Fixes against a table it may not change, so it needs
synthesis and precise edit instructions, not the panel's strongest
reviewer. Sol Medium is the first choice, then Haiku Extra High, Haiku
High, Gemini Flash or GLM. The parent is the last resort.
Unlike validation, this stage cannot change any decision, so it can
reuse a reviewer model. See [support model fallbacks](SKILL.md#support-model-fallbacks)
for exact slugs and launch failures. These are availability choices,
not claims of measured savings.

## Why Copilot-style inputs

GitHub documents what its review agent reads and does, and most of it is
reproducible with shell tools:

- Whole changed files rather than hunks
  ([changelog 2025-04-23](https://github.blog/changelog/2025-04-23-github-copilot-code-review-now-supports-c-c-kotlin-and-swift/)).
- Agentic exploration that starts from the diff, narrows with `grep` and
  `glob`, and reads exact ranges
  ([blog](https://github.blog/ai-and-ml/github-copilot/better-tools-made-copilot-code-review-worse-heres-how-we-actually-improved-it/)).
- PR title and body plus linked issues as intent, and repository
  instruction files: `.github/copilot-instructions.md`,
  `.github/instructions/*.instructions.md` with `applyTo`, and `AGENTS.md`
  ([docs](https://docs.github.com/en/copilot/concepts/agent-capabilities/agent-powered-workflows-and-operations/code-review)).
- Lockfiles, manifests, logs, and SVGs excluded from review (same docs).
- Build, test, and linter output folded in, which "surfaced more high
  severity findings and fewer nits"
  ([changelog 2026-09-11](https://github.blog/changelog/2026-09-11-auto-resolution-and-analysis-updates-in-copilot-code-review/)).
- Severity on every comment, about five comments per review, and silence
  when nothing clears the bar
  ([60M reviews](https://github.blog/ai-and-ml/github-copilot/60-million-copilot-code-reviews-and-counting/)).
- Suggested-change blocks, the strongest predictor that a comment is acted
  on (odds ratio 1.62 across 54,791 agent comments,
  [arXiv 2607.21997](https://arxiv.org/html/2607.21997v2)).

The reviewer prompt's precision guards come from the same corpus: the
"provably affected" and "would the author fix it" tests from Codex's
[review rubric](https://github.com/openai/codex/blob/main/codex-rs/prompts/templates/review/rubric.md),
the copy-paste genericity test and "Do not guess. Verify." from the
ReviewBench [judge prompt](https://github.com/review-bench/ReviewBench/blob/main/scripts/classifier/prompts.ts),
and the `declined` list from
[obra/superpowers](https://github.com/obra/superpowers/blob/main/skills/requesting-code-review/code-reviewer.md).

Not adopted: free-form reviewer debate (lowest F1 in
[SWR-Bench](https://arxiv.org/abs/2509.01494)), numeric confidence as the
filter, and feedback-driven suppression of comment clusters (the largest
measured production gain, but it needs stored feedback across runs).

## Why ReviewBench scores stay out of coding-model-preflight

[coding_model_preflight](../coding_model_preflight/README.md) maps Cursor
slugs to per-model benchmark indices. ReviewBench scores complete review
products (harness, prompts, tools, and model together), so a row such as
"Cursor" or "Codex GPT-5.6 Sol Max" describes one product configuration and
has no clean mapping to a Cursor slug. The leaderboard has no rows for most
slugs in the panel, the site renders it client-side, and the initial entries
were run by the ReviewBench team on vendor products that may have changed
since. A `tasks.review` entry in the preflight would be guesswork, so it is
deliberately absent.
