---
name: backlog-link
description: >-
  Link feature plan folders, issues or ideas from a separate backlog repo
  (for example ps-backlog) into the current repo's .cursor/plans/ as
  symlinks, so plans are read and edited in place without pasting. Also
  moves a plan written elsewhere into the backlog (adopt), reports broken
  links and uncommitted backlog changes (status). Use when the user asks to
  link, attach, pull in or open backlog plans, to save a plan to the
  backlog, or names this skill.
---

# Backlog Link

Every step is a deterministic CLI call; do not read plan contents to build
lists or summaries. Run from any directory inside the target repo:

```bash
CLI="$HOME/.cursor/skills/backlog-link/scripts/backlog_link.py"
```

## Link plans

1. `$CLI list --json` (add `--all` only if the user wants done, cancelled
   or withdrawn work). On `no backlog source`, ask the user for the backlog
   path and run `$CLI init <path>`, then retry.
2. If the user already named what to link, match it to `id` or `name`;
   otherwise ask with `AskQuestion` (`allow_multiple: true`), one option
   per item with `linked: false`, labelled `<id> - <summary>`.
3. `$CLI link <id> ...`, then report the links it printed.
4. Read the linked folder's `__tldr.md` only when the user's task needs it.

The command also writes `.cursor/rules/backlog-links.mdc` (always applied:
link table and how to work with linked plans) and adds the links to
`.git/info/exclude`, so nothing is committed in the target repo.

## Other commands

| Request | Command |
| --- | --- |
| Save a plan made elsewhere (e.g. `~/.cursor/plans/x.plan.md`) | `$CLI adopt <file> --into plans/<feature>` (or `issues`, `ideas`); moves the file and links the folder |
| Remove links | `$CLI unlink <name> ...`, or `--broken` for links whose target moved |
| What is linked, what changed in the backlog | `$CLI status` |
| Use another backlog once | add `--source <name or path>` to `list`, `link` or `adopt` |

## After editing linked plans

Run `$CLI status` and tell the user which backlog files changed so they can
commit them in the backlog repo. Do not commit or push the backlog yourself.
