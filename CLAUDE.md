# ai_tools

Personal scripts and AI tooling. `claude_skills/` holds Claude Code skills; `cursor_skills/` holds the Cursor originals they were ported from.

Verify changes with `make test` (runs in seconds) and `make lint`; both are green and should stay green. The test target is the har_recorder parity test plus three separate pytest runs. Keep them separate: claude_skills and cursor_skills reuse the same script and test module names, so one combined pytest run collides.

`make lint` runs flake8, isort and black. flake8 reads `.flake8`, not pyproject.toml. Lint skips `.cursor/` and the eval fixtures under `claude_skills/review_ensemble/evals/*/files/`, which are sample code for the evals.

Each skill in `claude_skills/<name>` is symlinked into `~/.claude/skills/<name-with-dashes>`, so an edit to a SKILL.md is live in the next session with no build step.

`har_recorder/reduce.js` and `har_utils/reduce_har.py` must produce identical output. `har_recorder/test/parity_test.mjs` checks this on a fixture.

The cases in `claude_skills/review_ensemble/evals/` (a `case.yaml` plus `graders/*.md` each) are not run by `make test`.

`cursor_skills/coding_model_preflight/.env` is gitignored and the user's Claude settings block reading it.
