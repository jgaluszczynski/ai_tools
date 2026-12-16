# Backlog Link

Links plan folders from a separate backlog repo (such as `ps-backlog`) into
the current repo's `.cursor/plans/` as symlinks. Agents read and edit the
plans in place, the edits land in the backlog's working tree, and you commit
them there. See [SKILL.md](SKILL.md) for how the agent uses it.

## Setup

Install the skill symlink and store the backlog path (once):

```bash
cd backlog_link && ln -sfn "$(pwd)" ~/.cursor/skills/backlog-link
python3 scripts/backlog_link.py init ~/Documents/GitHub/ps-backlog --name ps
```

The config lives in `~/.config/backlog-link/config.json`. The first source
becomes the default; `init <path> --default` switches it. `--source <name or
path>` overrides it for one call. Standard library only, Python 3.11+.

Optional alias: `alias bl=~/.cursor/skills/backlog-link/scripts/backlog_link.py`.

## Commands

Run inside the target repo:

| Command | Effect |
| --- | --- |
| `list [--all] [--json]` | Active plan folders, `issues/`, `ideas/` with the `__tldr.md` Goal line; `*` marks linked. `--all` adds `v-done/`, `x-cancelled/`, `withdrawn/` folders. |
| `link [names...]` | Symlinks `.cursor/plans/<name>` to the backlog folder; numbered menu when no names are given. |
| `unlink <names...>` / `unlink --broken` | Removes links (never regular files). |
| `status` | Links, broken ones, and uncommitted backlog changes under each. |
| `adopt <file> --into plans/<feature>` | Moves a plan into the backlog (`issues` and `ideas` also work) and links its folder. |

Each change regenerates `.cursor/rules/backlog-links.mdc`, an always-applied
rule that lists the links with their backlog paths, and a managed block in
`.git/info/exclude`, so the target repo never commits the links.

## Why folders, not files

Some editors save by writing a temp file and renaming it, which turns a file
symlink into a regular copy. Inside a linked folder the rename happens in the
real folder, and new plan files show up without relinking. Cursor's agent
edit tool keeps both kinds intact.

File search tools skip symlinks and `.cursor/`, so the rule tells the agent
to search the backlog path instead.

## Tests

```bash
poetry run pytest cursor_skills/backlog_link/tests
```
