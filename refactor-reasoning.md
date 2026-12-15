# Model selection for recurring Cursor work

**Decision, 2026-12-15:** use GPT-6.3 Astra Medium for the recurring review
lead and project planning. Keep GPT-6.2 Sol Medium and Gemini 4 Neon High
as the requested review seats. Use fresh comparisons to change unpinned
defaults, not a permanent ranking copied into a prompt.

## What changed in the evidence

The old preflight chose the highest coding score, priced only output
tokens, excluded the runner-up from the cheap pick, and sometimes compared
unrelated scores. Its model list predated the current panel. The old
review instructions also named a validator that was already reviewing
the same diff. Each issue matters more when repeated on every PR.

I checked [CursorBench](https://cursor.com/cursorbench) and
[Artificial Analysis via OpenRouter](https://openrouter.ai/api/v1/benchmarks?source=artificial-analysis&max_results=100).
The public CursorBench table returned 90 effort-specific rows; the chart
alone omitted models such as Sonnet High. All 46 configured effort slugs
matched the table. OpenRouter returned 100 rows, 78 with usable indices,
**zero** populated `coding_index` values. Requesting its coding-only feed
also returned no rows. That makes a silent dependency on `coding_index`
particularly risky. The unreliable third feed was removed from the skills.

- Use **60% CursorBench** because it measures work in the target IDE and
  differentiates effort levels. Use **40% Artificial Analysis** to retain
  an independent signal. Weighted points are a selection heuristic,
  not a calibrated success rate.
- For coding, use the better-covered of `coding_index` and
  `engineering_index` across mapped families, preferring coding on ties.
  Today that means engineering, a broader proxy. Planning uses
  `intelligence_index`. The secondary score is a family prior, often
  measured at maximum effort, not a separate measurement of Medium.
- Never compare a raw single-source score with a blend. If a whole feed
  is unavailable, show the remaining signal and disable automatic swaps.
  A failed refresh cannot reset the other feed's age. Recheck after
  12 hours, discard expired data at 72 hours, and ignore incompatible
  snapshots. CursorBench is a public HTML table, not a promised API:
  malformed rows and empty results must not become zero-cost winners.

## Why Astra Medium replaces Opus Medium

Opus 5.5 Medium: **50.0** CursorBench, **65** engineering, **59**
intelligence, **$2.85** per task. Its weighted scores are **56.00**
coding and **53.60** planning.

Astra 6.3 Medium: **56.5** CursorBench, **68** engineering, **64**
intelligence, **$1.86** per task. That gives `0.6 × 56.5 + 0.4 × 68 =
61.10` coding and **59.50** planning. It saves **34.7%** while gaining
5.10 and 5.90 points. It was the highest-scoring qualifying replacement
for both tasks. Sol Max was cheaper ($1.67; 58.78 coding), but another
Sol effort would duplicate the pinned Sol reviewer. Sol Medium itself
cost only $0.79 but scored 54.70 coding, below Opus.

For a new task without a standing baseline, preflight still shows the
ceiling: Astra Max, **67.82** coding at **$11.36**. The cheapest model
within four points was Astra High (**64.46**, **$4.27**). Within seven
points it was Astra Medium; within twelve, Sol High (**56.20**, **$1.06**).
These configurable margins are spending preferences, not statistically
derived tolerances. They let a user explicitly trade quality for price.

**Standing seats use a different rule.** `--compare` requires no loss in
weighted task score and at least 20% lower cost per task. This avoids
churn for small price changes. Candidates are ordered by score, then
cost, then slug. The caller checks availability, pins, distinct reviewer
models and provider coverage. Missing evidence means keep the base,
not an automatic upgrade to an expensive top model.

## What the panel changes could save

The figures below sum one CursorBench average task per model reviewer
at the old and new defaults. They exclude the chat, exploration, tools,
specialized reviewers, normalization, validation, synthesis and retries.
They are **not** measured PR costs or a forecast of the entire bill.

- **Lite:** $2.85 → $1.86 (34.7% less). The lead is the only reviewer.
- **Delta:** $4.82 → $2.65 (45.0% less). Astra Medium and Sol Medium
  are distinct models but both are OpenAI. An independent Neon validator
  adds a second provider for previous items and new findings.
- **Full:** $16.74 → $10.60 (36.7% less). Sonnet High retains Anthropic
  coverage. Neon High replaces Fable High ($10.51 → $6.54, CursorBench
  56.5 → 63.7). Sol Medium replaces GPT-5.6 Sol Medium ($1.97 → $0.79,
  28.7 → 50.5). Neon High accounts for most remaining reviewer cost;
  keeping it full-only matters more than trimming a formatting call.
- **Project plan review:** $6.23 → $5.54 (11.1% less). Sonnet High,
  Sol High and Neon Medium give three providers outside the default
  planner model. Neon Medium scores 59.42 for planning versus Astra
  Medium's 59.50. Replacing it with the author would defeat independence.
  Small plans and scope amendments start with one Sol High checker.

The normalizer uses Haiku Medium and the report writer uses Sol Medium
because neither decides whether to keep a defect. Validators exclude
all efforts of the actual reviewer models. There is no validator call
when there are no candidates **and** no previous items. A delta with
outstanding items still pays for independent verification.

## Recheck before changing defaults

From the repository root, with `OPENROUTER_API_KEY` exported or in the
preflight skill's `.env`:

```bash
poetry run python cursor_skills/coding_model_preflight/scripts/preflight.py select --refresh --json --compare \
  claude-opus-5-5-medium gpt-6.3-astra-medium claude-sonnet-5-5-high \
  gpt-6.2-sol-high gemini-4-neon-medium
poetry run python cursor_skills/coding_model_preflight/scripts/preflight.py status --unmapped
```

Map new model IDs only after confirming the exact Cursor slug and effort.
Use the cached command without `--refresh` in normal workflows. Compare
actual spend per finished PR, accepted findings, missed defects and
repeat rounds on similar changes. A cheaper pass that causes more rounds
is not necessarily cheaper work. Neither benchmark measures review recall.
