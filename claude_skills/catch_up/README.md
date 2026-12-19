# Catch up

Claude Code skill that revisits a thread's work and decides whether it is
still needed. See [SKILL.md](SKILL.md) for the full flow.

## Setup

Install the skill symlink (once, from the repo root):

```bash
ln -sfn "$PWD/claude_skills/catch_up" ~/.claude/skills/catch-up
```

Unlike the other skills here, `catch-up` does **not** set
`disable-model-invocation`: the description is the trigger. Write
"catch up" or "catch me up" in a thread and Claude loads it; `/catch-up`
also works.

## What it does

1. Finds the thread's PR, branch, issue and the processes it started.
2. Fetches origin and checks live GitHub: merged or closed? problem still
   on the default branch? a teammate further along? still important?
3. **Drop** (clear evidence only): closes the PR and obsolete issues with
   a one-line reason, comments on the teammate's PR, stops processes by
   their recorded handles (never by port or name), then settles the thread
   as its very last step.
4. **Continue** (still needed, or borderline): rebases onto the latest
   default branch, leaves the thread open, and prints a 15-second ELI5
   summary: what this is, where it stands, what's left, one next step.

The Drop path closes and comments on your behalf, so it shows the exact
list of actions and waits for one "yes". Say "catch up, drop if clear" to
give that go-ahead up front.

## Models

Runs inline in the current session, with no subagents, so it costs one
short turn plus a few `git`/`gh` calls.
