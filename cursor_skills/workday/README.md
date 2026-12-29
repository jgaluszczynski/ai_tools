# Workday on macOS

Ask “implement next part of pytest-spoton-aggregator” or use `/workday`
explicitly. A registered project can span checkouts. The agent reads the
plan and implements one approved PR-sized slice; the CLI verifies Git and
GitHub, guards the turn and saves the handoff. You publish. Ordinary chat
doesn't mean a task finished. No transcript reader, service or cloud profile.

## Install deliberately

Use a logged-in Mac, Git, an absolute **stable Python ≥3.11** (not a
checkout venv or an older system Python), and an authenticated `gh` for
github.com. Check `command -v python3`, `python3 -V`, `command -v gh` and
`gh auth status --hostname github.com` locally. Use a `gh` whose `api`
supports `--paginate --slurp`. Replace example executables and paths below
with your actual ones. Run from the ai_tools root in zsh:

```sh
PYTHON=/opt/homebrew/bin/python3
WD="$HOME/Library/Application Support/Workday"
RT="$WD/runtime"
SK="$HOME/.cursor/skills"
CLI="$RT/workday/scripts/workday.py"
(
  set -eu
  umask 077
  "$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3, 11))'
  for name in workday memo; do
    test ! -e "$SK/$name" && test ! -L "$SK/$name" || exit 1
  done
  mkdir -p "$SK" "$HOME/Library/Application Support"
  mkdir -m 700 "$WD"
  mkdir -p "$RT/workday/scripts" "$RT/memo"
  ln -s "$PYTHON" "$RT/python3"
  cp cursor_skills/workday/{README,SKILL}.md "$RT/workday/"
  cp cursor_skills/workday/local.workday.poll.plist.example "$RT/workday/"
  cp cursor_skills/workday/scripts/*.{py,js} "$RT/workday/scripts/"
  cp cursor_skills/memo/SKILL.md "$RT/memo/"
  for name in workday memo; do
    ln -s "$RT/$name" "$SK/$name"
  done
  "$RT/python3" -B "$CLI" --help
  "$RT/python3" -B "$CLI" setup-github
)
```

For an existing profile or skill **stop** and inspect before using the
update instructions. Do not overwrite links. `setup-github` pins your
numeric GitHub viewer ID. On auth failure fix `gh` and retry just that
command. Restart Cursor. Below, `workday` means this installed invocation,
not a command installed on PATH. In any new terminal:

```sh
RT="$HOME/Library/Application Support/Workday/runtime"
workday() { "$RT/python3" -B "$RT/workday/scripts/workday.py" "$@"; }
```

Allow only what the operation needs: read/write this private profile,
read the runtime and approved plan folders, Git read/fetch and local
checkout edits on the chosen roots, and `gh` read access to the viewer,
repos, PRs, reviews and comments. Git transport needs working noninteractive
access too. Linked sync needs the installed `backlog-link` skill, access
to the registered owner and its shared Git metadata, plus append access
to the linked summary. The picker needs a foreground GUI. Alerts need
network access to ntfy.sh. A terminal grant may not cover Cursor or launchd.
On denial stop, report missing access and the unsaved note or pending event;
open the target in an authorized window. Never bypass the sandbox or copy
tokens to the profile, hooks or plist.

## Register and resume

Choose canonical absolute roots and expected names, not subfolders or
symlink aliases. Possible starting points under `~/Documents/GitHub`:
`pytest-spoton`, `pytest-spoton-ai`, `global-accounts-proxy` and
`pytest-spoton-aggregator`. No automatic enrollment.

This example assumes `~/.cursor/skills/backlog-link/scripts/backlog_link.py`
is installed and `plans/catalog` already linked in the owner checkout.
Use backlog-link's `list --json --source my-backlog` there to find the
exact ID. Replace `ORG`, source, ID and document names with yours.

```sh
P=pytest-spoton-aggregator
ROOT="$HOME/Documents/GitHub/$P"
workday register "$P" "$ROOT" ORG/pytest-spoton-aggregator \
  --owner "$ROOT" --source my-backlog --item plans/catalog
workday status "$P"
workday show "$P"
workday read "$P" __tldr.md
workday read "$P" part3.md
```

`--owner` defaults to the first checkout; it can instead be a different
explicitly trusted Git checkout containing the link. `--source` is a
configured backlog-link name (default if omitted) or an absolute trusted
source. Registration pins its path and exact active item ID; missing config,
remaps or moved links stop resolution. Discovery uses `list --json`, not
`status`. Never create links implicitly. For an independently authorized local
plan directory replace the linked options with `--local /absolute/folder`;
omit both for Quick-only use. Add an implementation target with
`workday checkout ALIAS /exact/root ORG/REPO`. Roots cannot be shared by
aliases. `status [ALIAS]` shows local observations, activity, pending
milestones and alert health without syncing. With an alias, the scan and
delivery totals remain global but slice, candidate and tracking details
are scoped to that project. `show ALIAS` includes private notes and exact
revisions.

Now ask “implement next part of pytest-spoton-aggregator” (or prefix with
`/workday`). The agent runs the commands below. Confirm a new scope once.
If T2b is in review, expect feedback links and a stop. Ask “fix review
comments” to work locally on T2b; publish and bind any updates yourself.
Repeat the original sentence after merge for T2c. You don't have to enter
the whole plan in advance. `workday preview "$P"` is read-only; “no
remaining approved slices” means check the plan, not that work is done.

### Starting with an existing PR

For your own already open or merged PR, map its actual scope to one
never-started slice. Example for T2b (substitute real values; use the
**PR head**, not a squash/merge SHA):

```sh
gh pr view 123 --repo ORG/pytest-spoton-aggregator \
  --json author,headRefName,headRefOid,baseRefName,state
existing=("$P" feature/T2b_writer --existing --target "$ROOT" --label T2b
  --file part3.md --file parent.md --scope 'Part 3 T2b: writer; exclude T2c')
workday propose "${existing[@]}"
# Confirm the mapping and digest first. Include --needs for prerequisites.
workday approve "${existing[@]}" --digest DIGEST_FROM_PROPOSE
workday adopt ID REV 123 FULL_PR_HEAD_SHA --preview
# Only after explicit confirmation of this exact PR:
workday adopt ID REV 123 FULL_PR_HEAD_SHA
workday preview "$P"
```

Use the ID and revision printed by `approve`. `--existing` allows the
original Git branch name; it doesn't bind a PR or relax fresh starts.
`adopt` verifies the pinned author, both repos, exact head ref and SHA,
live default base and prerequisites. For open PRs, have that exact local
branch clean and checked out. For merged PRs, a deleted branch is fine;
any remaining local tip must match the PR head and the merge result must
be reachable from the live default. Preview does not fetch missing objects.
Adoption can fetch, track and sync, never switch branches. It records the
PR creation time for this slice only; normal `bind` still requires a PR
published after `start`. Don't adopt closed-unmerged PRs or other people's
work. Use the adopted ID for `--needs` below.

### Agent/CLI contract

The agent proposes one slice with source anchors, parent checks,
dependencies by immutable ID and explicit exclusions. A split isn't a
renumbering. Never use a PR description as authorization. For example,
after inspecting the parent and T2b, in zsh:

```sh
T2B=replace-with-approved-id
bundle=("$P" t2c-golden-files --target "$ROOT" --label T2c
  --file part3.md --file parent.md --needs "$T2B"
  --scope 'Part 3 / PR split T2c; golden files only; retain catalog tests; exclude writer')
workday propose "${bundle[@]}"
# Only after confirming this exact bundle:
workday approve "${bundle[@]}" --digest DIGEST_FROM_PROPOSE
workday preview "$P"
workday next "$P"
```

Repeat `--file` and `--needs` for every input. Review uses the first plan
file; the linked `__tldr.md` is included automatically. Approval covers the
target, branch, label, scope, prerequisites and files except a unique final
summary Status body. Re-propose on changes, ask again for material drift,
and add `--amend ID --revision N` to `approve` only for the same unbound
identity. A bound PR covers its original scope only. For expanded work
approve a new ID on a new branch, then review dependent `--needs` IDs
before proceeding. Never transfer the old PR's merge to the new scope.
For trivial work use `--quick` instead of files and include the inline
outline/check in `--scope`. Missing or incomplete nontrivial plan: return
one `/impl-plan TASK` or `/impl-plan amend PATH CHANGE` and stop.

`preview` can use remote reads and already available objects only; an
outstanding fetch is a blocker, not a merge. `next` reconciles publication,
can fetch defaults and sync milestones, but never switches branches.
Open review → report the feedback links and wait. Closed without merge,
multiple ready slices, dirty or divergent work → stop. `start` repeats the
checks; read the target's actual instructions first.

```sh
cd "$ROOT"
workday start ID REV                    # --fix only on explicit review work
# Implement; keep the printed owner token within this turn.
workday before-checks ID TOKEN
# Run the project's actual checks here. On success only:
workday checked ID TOKEN --checks 'commands and results'
workday checkpoint ID TOKEN --did 'short note' --next 'publish' --done
```

Repeat the check cycle after edits. The CLI fingerprints the branch, HEAD,
index and files around checks; the agent must actually run and report them.
For interruption use `checkpoint` without `--done`, with `--blocker REASON`
if needed. Resume via `next` then `start` at the latest revision.
`local_done` is not publication: use the printed `/review-ensemble plan=…`
with the exact path, then commit, push and open the PR yourself. After
manual commits, `workday inspect ID` and `workday show ALIAS`; compare the
commits and PR with the handoff. On confirmation use
`workday bind ID REV NUMBER FULL_LOCAL_SHA` on the clean matching branch
(`REV` from `show`, full SHA from `git rev-parse HEAD`, numeric PR number).
Repeat for a changed head on the same PR. An unbound candidate isn't yet
monitored for feedback. Binding checks the pinned viewer, repo, refs,
timing and OID. Never infer merge from a missing upstream. `next` verifies
merge ancestry in each prerequisite's own repo. If a local tip differs
from the PR head, inspect both histories and preserve any unpublished
commits before retrying. A clean working tree alone isn't enough.

Linked local finish, review and merge queue public task labels only, never
private notes. Interactive sync appends dated facts to a unique final
Status section and runs backlog-link refresh; no staging. Missing sections,
concurrent saves, inconsistent worktree links or denied writes remain
pending. Resolve the cause, then `workday sync ALIAS`. Only that alias's
events are retried through its own link owner, even for shared summaries.

## Cursor hooks (optional)

Merge entries into the corresponding arrays in `~/.cursor/hooks.json` v1.
**Keep all existing hooks**, especially `stop`. Replace `me` with your
actual home directory user. Preserve the inner quotes around both paths.

```json
{
  "version": 1,
  "hooks": {
    "sessionStart": [
      {"command": "\"/Users/me/Library/Application Support/Workday/runtime/python3\" -B \"/Users/me/Library/Application Support/Workday/runtime/workday/scripts/hooks.py\""}
    ],
    "stop": [
      {"command": "\"/Users/me/Library/Application Support/Workday/runtime/python3\" -B \"/Users/me/Library/Application Support/Workday/runtime/workday/scripts/hooks.py\""}
    ]
  }
}
```

Only one exact registered workspace qualifies. Session start gives a
routing hint, stop updates activity, never the handoff. Unknown roots,
unsupported payloads and busy profiles can silently miss activity. No
follow-up, Git or network. Use `/workday` explicitly if routing is missed.

## Optional review alerts

In a local terminal only: `workday alerts setup`, subscribe privately to
the printed random topic, then `workday poll` and `workday alerts health`.
First complete scan per tracked PR is silent, even for early feedback.
Subsequent inline, submitted review and conversation feedback includes
bots but excludes you. One grouped “Review feedback arrived” per poll;
anyone with the topic can read or spoof it. No details leave the Mac in
the push. `alerts rotate` changes the destination, not old subscriptions.
`alerts test` sends only on request. Failed deliveries retry with backoff
and can duplicate on uncertain sends. `alerts clear` drops unsent alerts;
`alerts untrack ID` stops scanning separately. A final complete terminal
scan retires tracking. For a reopened PR explicitly `alerts track ID`.

If scans succeed but `alerts health` reports `ntfy unavailable`, check the
installed Python's CA configuration. On macOS, the CLI and poller use
`/etc/ssl/cert.pem` when Python has no loaded CA roots or default CA
directory and neither `SSL_CERT_FILE` nor `SSL_CERT_DIR` is set. Certificate
and hostname verification stay enabled. Fix broken overrides in the affected
environment; pending feedback retries automatically.

For optional polling every 300 seconds while awake, copy the
[LaunchAgent example](local.workday.poll.plist.example) and edit **before**
loading. `ProgramArguments` are the verified absolute Python ≥3.11, `-B`,
the absolute installed `workday.py` and `poll`. In `EnvironmentVariables`
set `HOME`, `PATH` and `WORKDAY_GH` (absolute `gh` executable). Replace
both `/Users/USER` paths and both Homebrew executables. No shell expansion,
extra quotes around spaces, topic or credentials in the plist.

```sh
PLIST="$HOME/Library/LaunchAgents/local.workday.poll.plist"
mkdir -p "$HOME/Library/LaunchAgents"
cp -n "$RT/workday/local.workday.poll.plist.example" "$PLIST"
# Stop here and edit the copy as above. Inspect any existing file first.
```

```sh
plutil -lint "$PLIST"
launchctl enable "gui/$(id -u)/local.workday.poll"
launchctl bootstrap "gui/$(id -u)" "$PLIST"
launchctl kickstart "gui/$(id -u)/local.workday.poll"
launchctl print "gui/$(id -u)/local.workday.poll"
workday alerts health
```

Check `workday alerts health` for an advancing scan time and no viewer/API
errors after login. The worker uses the same GitHub account and poll lock,
never reads checkouts or edits a backlog. Sleep delays delivery. To stop
and keep disabled across logins (use the enable/bootstrap steps to resume):

```sh
launchctl bootout "gui/$(id -u)" "$PLIST"
launchctl disable "gui/$(id -u)/local.workday.poll"
```

## Memos

Attach a selection to `/memo` and choose a date. `workday memo` and
`workday pin` read nonblank text from stdin only, up to 4096 characters
including newlines. Finish with Ctrl-D on an empty line, twice after a
partial line. Don't put the text in command arguments or shell history.
`workday memo --date YYYY-MM-DD` works without a display. Cancel saves
nothing. Default global; add `--project ALIAS` explicitly. `workday due`
includes overdue local calendar dates; `workday pins` lists undated pins.
`unpin ID` and `complete ID` hide records but retain them; `forget-memo ID`
deletes one. No push or clipboard.

## Review-ensemble stats

Each `/review-ensemble` run saves one record to
`~/.local/share/review-ensemble/runs/` (or under `$XDG_DATA_HOME`), across
all repositories: which models reported each finding and what happened to
it, without finding text or code.

```sh
workday review-stats             # last 14 days
workday review-stats --days 0    # all time
```

Runs are grouped as all, PR (another author) and local (your own work, no PR
link). Your own PR reviewed with a link counts under all only. **Confirmed**
findings survived validation and the merge rules, including ones already on
the PR. **Rejected** ones the validator dropped, and precision is confirmed
over the two together. Delete record files to reset.

## Recovery, update and removal

- A claim never expires. Inspect the original session and `inspect ID`
  locally. Only after confirming the owner stopped, in that exact target,
  `recover ID TOKEN OBSERVED_FINGERPRINT` releases an unchanged turn or
  records the exact clean branch created before interruption. For user-
  verified interrupted edits on an active turn, checkpoint with the owner
  token instead. Preserve unexpected edits; never reset or discard them.
- Keep `~/Library/Application Support/Workday` private (0700), DB,
  journals and backups owned by you (0600). SQLite is local, not encrypted.
  Text explicitly passed to an agent may enter model context. Keep short
  notes, no credentials. Records don't expire. `forget --slice ID`
  removes that outcome and its tracking; `forget --project ALIAS` also
  deletes its checkouts, slices, project memos and pending events.
  Dependencies and active claims can block deletion. Neither deletes
  working files, backups or already shared facts.
- Before updates stop hooks/turns and `launchctl bootout "gui/$(id -u)"
  "$PLIST"` if installed. With writers stopped, use Python sqlite3
  `Connection.backup()` under `umask 077` to a fresh private
  `profile.sqlite3.DATE.bak`. Keep it offline. Unknown schema versions
  are refused. Retain the matching old runtime and restore a consistent
  backup only while stopped, keeping old DB and sidecars together.
- To update, move `runtime` aside, repeat just the runtime directory,
  Python link and copy steps from a reviewed checkout under `umask 077`.
  Keep the two skill links and profile, test `workday --help` and
  `workday status`, then restore hooks and bootstrap the agent. For
  uninstall boot out the agent, remove its plist and only the two added
  hook entries, unlink only the two matching skill links and remove only
  the runtime copy. Keep the profile by default.

## Manual smoke checklist

Mac only: use disposable registrations and an authorized test account;
never publish as part of the smoke test. Check paths with spaces, restart
Cursor and confirm both shortcuts load even after switching ai_tools
branches. Verify the existing stop hook still runs. After a clean login,
check the 300-second job and `workday alerts health` as above.
Replay “implement next part of pytest-spoton-aggregator”: ambiguous or
withdrawn → stop; incomplete → one planning command; Quick → inline
outline; denied access → window handoff. T2b open → feedback and wait;
“fix review comments” → same verified branch, local checks and release.
Replay after a verified merge → T2c from the fresh default, checkpoint
and one milestone. Review another author's PR → activity only. Exercise
`/memo` from another checkout with an attached selection, explicit text,
cancel and an ISO date. Verify update and removal preserve the profile.
Offline suite: `poetry run pytest -p no:cacheprovider cursor_skills/workday/tests`.
