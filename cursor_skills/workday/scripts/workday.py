"""Interactive Workday commands. The agent supplies intent, not evidence."""

import argparse
import hashlib
import json
import re
import secrets
import shlex
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import github
import memos
import notify
import plans
import repo
import review_stats
import store

ERRORS = (
    ValueError,
    RuntimeError,
    sqlite3.Error,
    OSError,
    subprocess.TimeoutExpired,
)


def folder(project):
    if project["owner"]:
        owner = Path(project["owner"])
        repo.verify(owner, project["owner_repo"])
        if (
            str(plans.resolve_source(project["source_ref"]))
            != project["source"]
        ):
            raise ValueError(
                "backlog configuration changed; inspect registration"
            )
        return plans.resolve_link(owner, project["source"], project["item_id"])
    if project["local_folder"]:
        return Path(project["local_folder"])
    raise ValueError("no plan folder registered")


def register(db, args):
    alias, root = args.project, args.root
    if not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]*", alias):
        raise ValueError("use an exact project alias")
    name = repo.verify(root, args.repo)
    if args.command == "register":
        owner = owner_repo = source = local = None
        if args.item:
            owner = str(args.owner or root)
            owner_repo = repo.verify(Path(owner))
            source = str(plans.resolve_source(args.source))
            plans.resolve_link(Path(owner), source, args.item)
        elif args.source or args.owner:
            raise ValueError("--owner/--source require --item")
        elif args.local:
            plans.scope_digest(args.local, [], "")
            local = str(args.local)
    with store.write(db):
        if args.command == "register":
            db.execute(
                """INSERT INTO projects(alias,owner,owner_repo,source,
                   source_ref,item_id,local_folder) VALUES (?,?,?,?,?,?,?)""",
                (
                    alias,
                    owner,
                    owner_repo,
                    source,
                    args.source,
                    args.item,
                    local,
                ),
            )
        db.execute(
            "INSERT INTO checkouts(root,project,repo) VALUES (?,?,?)",
            (str(root), alias, name),
        )
    print(f"{alias}: {root} ({name})")


def rows(db, alias):
    return db.execute(
        "SELECT * FROM slices WHERE project=? ORDER BY updated_at DESC",
        (alias,),
    ).fetchall()


def display(db, args):
    if args.command == "read":
        source = folder(store.project(db, args.project))
        print(plans.read_document(source, args.file))
        return
    if args.command == "show":
        print(json.dumps(dict(store.project(db, args.project))))
        for root in db.execute(
            "SELECT * FROM checkouts WHERE project=?", (args.project,)
        ):
            print(json.dumps(dict(root)))
        for row in rows(db, args.project):
            print(json.dumps({**row, "needs": store.parents(db, row["id"])}))
        return
    projects = (
        [store.project(db, args.project)]
        if args.project
        else db.execute("SELECT * FROM projects ORDER BY alias")
    )
    for project in projects:
        alias = project["alias"]
        items = rows(db, alias)
        line = f"{alias} | activity {project['activity_at'] or '-'}"
        if items:
            row = next(
                (r for r in items if r["phase"] not in ("planned", "merged")),
                items[0],
            )
            ref = f"#{row['pr_number']}" if row["pr_number"] else row["branch"]
            line += (
                f" | {row['id']} {row['label']} {row['repo']}:{ref}"
                f" {row['phase']} (saved {row['updated_at']}, not refreshed)"
                f" | {row['note'] or '-'} → {row['next_action'] or '-'}"
            )
            if row["blocker"]:
                line += f" | blocked: {row['blocker']}"
        print(" ".join(line.split()))
        for claim in db.execute(
            """SELECT slice_id,claimed_at FROM claims JOIN slices
               ON slice_id=slices.id WHERE project=?""",
            (alias,),
        ):
            print(
                f"claimed {claim[0]} since {claim[1]}; inspect before recovery"
            )
    for reason in plans.pending(db, args.project):
        print(reason)
    print(notify.health(db, args.project))


def forget(db, args):
    with store.write(db):
        if args.slice:
            row = store.get(db, args.slice)
            store.guard(db, row)
            db.execute("DELETE FROM slices WHERE id=?", (args.slice,))
        else:
            store.project(db, args.project)
            db.execute("DELETE FROM projects WHERE alias=?", (args.project,))


def digest(db, row, parents):
    files = json.loads(row["files"])
    scope = json.dumps(
        [
            row[k]
            for k in ("project", "root", "repo", "branch", "label", "scope")
        ]
        + [parents, files],
        ensure_ascii=False,
    )
    if not files:  # Explicit Quick outline, no plan documents.
        return hashlib.sha256(scope.encode()).hexdigest()
    return plans.scope_digest(
        folder(store.project(db, row["project"])), files, scope
    )


def current(db, row):
    if digest(db, row, store.parents(db, row["id"])) != row["digest"]:
        if row["pr_number"]:
            raise ValueError(
                "plan changed after binding; reconcile the original PR "
                "and approve changed work as a new slice"
            )
        raise ValueError(f"plan changed for {row['id']}; review and reapprove")


def propose(db, args):
    project = store.project(db, args.project)
    roots = [
        r
        for r in db.execute(
            "SELECT * FROM checkouts WHERE project=?", (args.project,)
        )
        if not args.target or r["root"] == str(args.target)
    ]
    if len(roots) != 1:
        raise ValueError("select one registered --target checkout")
    if args.existing:
        # Existing GitHub branches need not follow our fresh-branch convention.
        literal = repo.git(
            Path(roots[0]["root"]), "check-ref-format", "--branch", args.branch
        )
        if literal.decode().rstrip("\n") != args.branch:
            raise ValueError("use the exact existing PR branch name")
    else:
        repo.check_branch(args.branch)
    if not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", args.label):
        raise ValueError("use a short public-safe task label")
    files = args.file or []
    if files and project["owner"] and "__tldr.md" not in files:
        files.append("__tldr.md")
    data = dict(
        roots[0],
        label=args.label,
        branch=args.branch,
        scope=args.scope,
        files=json.dumps(files),
    )
    needs = sorted(set(args.needs))
    for key in needs:
        store.get(db, key)
    approval = digest(db, data, needs)
    if args.command == "propose":
        print(json.dumps({**data, "needs": needs, "digest": approval}))
        return
    if args.digest != approval:
        raise ValueError("approval changed; propose again")
    with store.write(db):
        if args.amend:
            key = args.amend
            old = expected(db, key, args.revision)
            if old["pr_number"] and approval != old["digest"]:
                raise ValueError(
                    "bound PR scope is fixed; approve a new slice and "
                    "branch for changed work and review dependent IDs"
                )
            if old["phase"] == "merged" or any(
                old[k] != data[k] for k in ("project", "branch", "root")
            ):
                raise ValueError("new identity requires a new slice")
            phase = old["phase"]
            if phase == "local_done" and approval != old["digest"]:
                phase = "in_progress"
            store.update(
                db,
                old,
                phase=phase,
                label=args.label,
                scope=args.scope,
                digest=approval,
                files=data["files"],
                checked_fingerprint=None,
            )
            db.execute("DELETE FROM needs WHERE child=?", (key,))
        else:
            key = secrets.token_hex(6)
            db.execute(
                """INSERT INTO slices(id,project,root,repo,label,branch,scope,
                   files,digest,updated_at) VALUES (:id,:project,:root,:repo,
                   :label,:branch,:scope,:files,:digest,:updated_at)""",
                dict(data, id=key, digest=approval, updated_at=store.now()),
            )
        db.executemany(
            "INSERT INTO needs VALUES (?,?)",
            [(key, parent) for parent in needs],
        )
        if db.execute(
            """WITH RECURSIVE deps(id) AS (
               SELECT parent FROM needs WHERE child=?
               UNION SELECT parent FROM needs JOIN deps ON child=deps.id
               ) SELECT 1 FROM deps WHERE id=?""",
            (key, key),
        ).fetchone():
            raise ValueError("dependency cycle")
    print(f"approved {key} revision {store.get(db, key)['revision']}")


def expected(db, key, revision):
    row = store.get(db, key)
    if row["revision"] != revision:
        raise ValueError("stale revision; inspect the slice again")
    return row


def linked(db, row):
    project = store.project(db, row["project"])
    if project["owner"] and json.loads(row["files"]):
        return project


def milestone(db, row, phase):
    project = linked(db, row)
    if project:
        summary = Path(project["source"]) / project["item_id"] / "__tldr.md"
        plans.queue(db, row["id"], phase, summary, row["label"])


def sync(db, project):
    if not project["owner"]:
        return
    try:
        folder(project)
        for msg in plans.sync(db, project):
            print(msg)
    except ERRORS as exc:
        print(f"milestone pending: {exc}")


def verify_pull(row, viewer, number, sha, *, adopting=False):
    name = row["repo"]
    pr = github.pull(name, number)
    started = pr["created_at"] if adopting else row["started_at"]
    github.verify_pr(pr, name, row["branch"], viewer, started, head_sha=sha)
    default = github.default_branch(name)
    if pr["base"] != default:
        raise ValueError("wrong PR base; expected the live default")
    return pr, default


def merged(row, pr, default, preview):
    root = Path(row["root"])
    repo.verify(root, row["repo"])
    sha = repo.default_sha(root, default, preview=preview)
    github.verify_merge(pr, row["repo"], default, root, sha)
    repo.check_published_tip(root, row["branch"], pr["head_sha"])
    print(f"{row['id']}: merge verified at {default}@{sha}")
    return sha


def prerequisites(db, row, viewer, preview, base):
    parents = []
    for key in store.parents(db, row["id"]):
        parent = store.get(db, key)
        if not parent["pr_number"] or parent["phase"] in (
            "local_done",
            "in_progress",
        ):
            raise ValueError(f"{key}: publication not confirmed")
        pr, default = verify_pull(
            parent, viewer, parent["pr_number"], parent["published_sha"]
        )
        if pr["state"] != "merged":
            raise ValueError(f"{key}: {pr['state']}, dependency not merged")
        merged(parent, pr, default, preview)
        if parent["repo"] == row["repo"]:
            github.verify_merge(
                pr, row["repo"], default, Path(row["root"]), base
            )
        parents.append(parent)
    return parents


def save_publication(db, row, pr, phase, changes, parents=()):
    with store.write(db):
        for parent in parents:
            store.guard(db, parent)
        if row["phase"] == "planned" and phase == "in_review":
            if db.execute(
                """SELECT 1 FROM slices LEFT JOIN claims ON slice_id=id
                   WHERE project=? AND (slice_id IS NOT NULL OR
                   phase NOT IN ('planned','merged'))""",
                (row["project"],),
            ).fetchone():
                raise ValueError("reconcile the active slice with next first")
        store.update(
            db,
            row,
            phase=phase,
            pr_number=pr["number"],
            published_sha=pr["head_sha"],
            pr_state=pr["state"],
            **changes,
        )
        if not row["pr_number"]:
            notify.track(db, row["id"])
        if phase in ("in_review", "merged"):
            milestone(db, row, "in_review")
        if phase == "merged":
            milestone(db, row, phase)
    sync(db, store.project(db, row["project"]))


def adopt(db, args):
    """Anchor an unstarted slice to a pre-existing authored PR."""
    row = expected(db, args.slice, args.revision)
    if row["phase"] != "planned" or row["started_at"] or row["pr_number"]:
        raise ValueError("only a never-started approved slice can be adopted")
    store.guard(db, row)
    current(db, row)
    root = Path(row["root"])
    repo.verify(root, row["repo"])
    viewer = github.verify_viewer(db)
    number = args.number
    pr, default = verify_pull(row, viewer, number, args.sha, adopting=True)
    if pr["state"] == "closed":
        raise ValueError("cannot adopt a PR closed without merge")
    changes = dict(started_at=pr["created_at"], head_sha=pr["head_sha"])
    if pr["state"] == "merged":
        phase = "merged"
        base = merged(row, pr, default, args.preview)
    else:
        phase = "in_review"
        state = repo.snapshot(root)
        if (
            state.dirty
            or state.branch != row["branch"]
            or state.head != args.sha
        ):
            raise ValueError(
                f"open PR needs clean {row['branch']} at {args.sha} in {root}"
            )
        changes["fingerprint"] = state.fingerprint
        base = repo.default_sha(root, default, preview=args.preview)
    parents = prerequisites(db, row, viewer, args.preview, base)
    print(f"{args.slice}: {row['repo']}#{number} {pr['state']} {args.sha}")
    if args.preview:
        return
    current(db, row)
    if phase == "merged":
        repo.check_published_tip(root, row["branch"], args.sha)
    elif repo.snapshot(root) != state:
        raise ValueError("checkout changed during adoption; inspect and retry")
    changes["base_sha"] = base
    save_publication(db, row, pr, phase, changes, parents)


def publication(db, row, viewer, *, preview=False, bind=None):
    """A changed tip requires consent, even on a bound PR."""
    name, number = row["repo"], row["pr_number"]
    if bind:
        if number and number != bind.number:
            raise ValueError("cannot replace an existing PR binding")
        number, sha = bind.number, bind.sha
    elif number:
        sha = row["published_sha"]
    else:
        candidates = github.candidates(
            name, row["branch"], viewer, row["started_at"]
        )
        for pr in candidates:
            print(f"unbound candidate #{pr['number']} {pr['head_sha']}")
        if not candidates:
            return row["phase"]
        if (
            len(candidates) != 1
            or candidates[0]["head_sha"] != row["head_sha"]
            or row["phase"] != "local_done"
        ):
            raise ValueError("inspect local publication and explicitly bind")
        number, sha = candidates[0]["number"], row["head_sha"]
    pr, default = verify_pull(row, viewer, number, sha)
    phase = {"open": "in_review", "closed": "closed", "merged": "merged"}[
        pr["state"]
    ]
    changes = {}
    if bind or not row["pr_number"]:
        if sha == row["base_sha"] or (
            row["phase"] in ("local_done", "in_progress")
            and sha == row["published_sha"]
        ):
            raise ValueError("no new publication to bind")
        root = Path(row["root"])
        repo.verify(root, name)
        state = repo.snapshot(root)
        if state.dirty or state.branch != row["branch"] or state.head != sha:
            raise ValueError(
                "publication requires exact clean local branch/HEAD"
            )
        repo.git(root, "merge-base", "--is-ancestor", row["head_sha"], sha)
        if not bind and state.fingerprint != row["fingerprint"]:
            raise ValueError("local snapshot changed; inspect before binding")
        changes.update(head_sha=sha, fingerprint=state.fingerprint)
        if state.fingerprint != row["checked_fingerprint"]:
            changes["checked_fingerprint"] = None
    elif row["phase"] in ("local_done", "in_progress"):
        if phase != "in_review":
            raise ValueError(
                "unpublished local fixes; reconcile before advancing"
            )
        phase = row["phase"]
    print(f"{name}#{number}: {pr['state']} {sha}")
    if phase == "merged":
        merged(row, pr, default, preview)
    if pr["state"] == "open":
        for event in github.feedback(name, number, viewer):
            print(event["kind"], event["url"])
    if not preview and (changes or phase != row["phase"]):
        if changes and repo.snapshot(root) != state:
            raise ValueError("checkout changed during PR verification")
        save_publication(db, row, pr, phase, changes)
    return phase


def select(db, alias, viewer, preview):
    items = rows(db, alias)
    done = {r["id"] for r in items if r["phase"] == "merged"}
    active = [r for r in items if r["phase"] not in ("planned", "merged")]
    if len(active) > 1:
        raise ValueError("multiple active slices; resolve ambiguity first")
    if active:
        row = active[0]
        phase = publication(db, row, viewer, preview=preview)
        if phase == "merged":
            done.add(row["id"])
        elif phase != "in_progress" or row["pr_number"]:
            print(f"{row['id']}: {phase}; wait for explicit action")
            return
        else:
            return row
    planned = [r for r in items if r["phase"] == "planned"]
    if not planned:
        print("no remaining approved slices")
        return
    pending = {r["id"] for r in items} - done
    ready = [
        r
        for r in planned
        if not pending.intersection(store.parents(db, r["id"]))
    ]
    if len(ready) != 1:
        raise ValueError("no unique next slice; inspect dependencies")
    return ready[0]


def preflight(db, row, viewer, preview):
    root = Path(row["root"])
    repo.verify(root, row["repo"])
    current(db, row)
    before = repo.snapshot(root)
    base = row["base_sha"]
    if row["phase"] == "planned":
        if before.dirty:
            raise ValueError("dirty checkout; cannot start")
        repo.fresh(root, row["branch"])
        default = github.default_branch(row["repo"])
        base = repo.default_sha(root, default, preview=preview)
    elif before.fingerprint != row["fingerprint"]:
        raise ValueError("branch, HEAD or files changed; inspect first")
    parents = prerequisites(db, row, viewer, preview, base)
    return before, base, parents


def route(db, args):
    store.project(db, args.project)
    viewer = github.verify_viewer(db)
    preview = args.command == "preview"
    row = select(db, args.project, viewer, preview)
    if row:
        print(
            f"{row['id']} revision {row['revision']} | {row['root']} "
            f"{row['repo']}:{row['branch']} | {row['scope']}"
        )
        store.guard(db, row)
        _, base, _ = preflight(db, row, viewer, preview)
        print(f"base {base}; read target rules before start; claim required")


def start(db, args):
    row = expected(db, args.slice, args.revision)
    root = Path(row["root"])
    if Path.cwd() != root:
        raise ValueError(f"run from the registered target: {root}")
    viewer = github.verify_viewer(db)
    if args.fix:
        if (
            not row["pr_number"]
            or row["phase"] not in ("in_review", "in_progress")
            or publication(db, row, viewer, preview=True) != row["phase"]
        ):
            raise ValueError("fix requires a verified open review")
    else:
        choice = select(db, row["project"], viewer, True)
        if not choice or choice["id"] != row["id"]:
            raise ValueError("not the unique next slice; run next first")
    store.guard(db, row)
    before, base, parents = preflight(db, row, viewer, False)
    token = store.claim(db, row, before, base)
    print(f"owner {token}", flush=True)
    try:
        current(db, row)
        repo.verify(root, row["repo"])
        for parent in parents:
            store.guard(db, parent)
        if repo.snapshot(root) != before:
            raise ValueError("checkout changed during preflight")
    except ERRORS:
        with store.write(db):
            store.release(db, args.slice, token)
        raise
    state = before
    if row["phase"] == "planned":
        state = repo.create(root, before, row["branch"], base)
    with store.write(db):
        store.update(
            db,
            row,
            token,
            phase="in_progress",
            base_sha=base,
            started_at=row["started_at"] or store.now(),
            head_sha=state.head,
            fingerprint=state.fingerprint,
            checked_fingerprint=None,
        )
    print(f"{state.branch}@{state.head}; checkpoint with this owner token")


def inspect(db, args):
    row = store.get(db, args.slice)
    root = Path(row["root"])
    repo.verify(root, row["repo"])
    state = repo.snapshot(root)
    print(state)
    print(
        "saved checks match current files:"
        f" {row['checked_fingerprint'] == state.fingerprint}"
    )
    claim = db.execute(
        "SELECT * FROM claims WHERE slice_id=?", (row["id"],)
    ).fetchone()
    if claim:
        print(json.dumps(dict(claim)))
    if args.command == "inspect":
        return
    if Path.cwd() != root or not claim:
        raise ValueError("recovery requires an active claim in this checkout")
    if args.fingerprint != state.fingerprint:
        raise ValueError("inspect the claim and current checkout first")
    with store.write(db):
        store.guard(db, row, args.token)
        if state.fingerprint not in (
            claim["old_fingerprint"],
            row["fingerprint"],
        ):
            if (
                row["phase"] != "planned"
                or state.dirty
                or state.branch != claim["intended_branch"]
                or state.head != claim["intended_base"]
            ):
                raise ValueError(
                    "unexpected edits; preserve and inspect manually"
                )
            store.update(
                db,
                row,
                args.token,
                phase="in_progress",
                started_at=claim["claimed_at"],
                head_sha=state.head,
                base_sha=state.head,
                fingerprint=state.fingerprint,
            )
        store.release(db, args.slice, args.token)


def turn(db, args):
    row = store.get(db, args.slice)
    store.guard(db, row, args.token)
    root = Path(row["root"])
    if Path.cwd() != root or row["phase"] != "in_progress":
        raise ValueError("not in the active target")
    repo.verify(root, row["repo"])
    state = repo.snapshot(root)
    if state.branch != row["branch"] or state.head != row["head_sha"]:
        raise ValueError("branch or HEAD changed during implementation")
    fp = state.fingerprint
    if args.command != "checkpoint" or args.done:
        current(db, row)
    with store.write(db):
        store.guard(db, row, args.token)
        if args.command == "before-checks":
            db.execute(
                "UPDATE claims SET before_checks=? WHERE token=?",
                (fp, args.token),
            )
            store.update(db, row, args.token, checked_fingerprint=None)
            return
        if args.command == "checked":
            before = store.one(
                db,
                "SELECT before_checks FROM claims WHERE token=?",
                args.token,
            )[0]
            if before != fp:
                raise ValueError(
                    "missing baseline or edits during checks; rerun"
                )
            store.update(
                db, row, args.token, checked_fingerprint=fp, checks=args.checks
            )
            return
        if args.done and row["checked_fingerprint"] != fp:
            raise ValueError("missing or stale checks; rerun before handoff")
        phase = "local_done" if args.done else "in_progress"
        store.update(
            db,
            row,
            args.token,
            note=args.did,
            next_action=args.next,
            blocker=args.blocker,
            phase=phase,
            fingerprint=fp,
            checked_fingerprint=fp
            if row["checked_fingerprint"] == fp
            else None,
        )
        if args.done:
            milestone(db, row, phase)
        store.release(db, args.slice, args.token)
    print(f"{phase}; claim released")
    project = store.project(db, row["project"])
    if args.done:
        files = json.loads(row["files"])
        if files:
            path = project["local_folder"] or (
                Path(project["source"]) / project["item_id"]
            )
            plan = shlex.quote(str(Path(path) / files[0]))
            print(f"/review-ensemble plan={plan}")
        print("Publish manually; inspect and bind the PR after publication.")
        sync(db, project)


def bind(db, args):
    row = expected(db, args.slice, args.revision)
    if not row["started_at"] or row["phase"] == "merged":
        raise ValueError("no active publication")
    store.guard(db, row)
    publication(db, row, github.verify_viewer(db), bind=args)


def setup(db, args):
    with db:
        print(f"GitHub viewer: {github.pin_viewer(db)}")


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)

    def command(name, handler, *fields):
        p = commands.add_parser(name)
        p.set_defaults(handler=handler)
        for field in fields:
            p.add_argument(field, type=int if field == "revision" else str)
        return p

    for name in ("register", "checkout"):
        p = command(name, register, "project")
        p.add_argument("root", type=Path)
        p.add_argument("repo", help="expected github.com owner/name")
        if name == "register":
            source = p.add_mutually_exclusive_group()
            source.add_argument("--local", type=Path)
            source.add_argument("--item")
            p.add_argument("--source")
            p.add_argument("--owner", type=Path)
    command("setup-github", setup)
    command("status", display).add_argument("project", nargs="?")
    command("show", display, "project")
    command("read", display, "project", "file")
    choice = command("forget", forget).add_mutually_exclusive_group(
        required=True
    )
    choice.add_argument("--project")
    choice.add_argument("--slice")
    for name in ("propose", "approve"):
        p = command(name, propose, "project", "branch")
        p.add_argument("--target", type=Path)
        p.add_argument(
            "--existing",
            action="store_true",
            help="allow an existing PR's Git branch name",
        )
        p.add_argument("--label", required=True)
        p.add_argument("--scope", required=True)
        p.add_argument("--needs", action="append", default=[])
        mode = p.add_mutually_exclusive_group(required=True)
        mode.add_argument("--quick", action="store_true")
        mode.add_argument("--file", action="append")
        if name == "approve":
            p.add_argument("--digest", required=True)
            p.add_argument("--amend")
            p.add_argument("--revision", type=int)
    command("preview", route, "project")
    command("next", route, "project")
    command("start", start, "slice", "revision").add_argument(
        "--fix", action="store_true"
    )
    command("inspect", inspect, "slice")
    command("recover", inspect, "slice", "token", "fingerprint")
    command("before-checks", turn, "slice", "token")
    command("checked", turn, "slice", "token").add_argument(
        "--checks", required=True
    )
    p = command("checkpoint", turn, "slice", "token")
    p.add_argument("--did", required=True)
    p.add_argument("--next", required=True)
    p.add_argument("--blocker")
    p.add_argument("--done", action="store_true")
    p = command("bind", bind, "slice", "revision")
    p.add_argument("number", type=int)
    p.add_argument("sha")
    p = command("adopt", adopt, "slice", "revision")
    p.add_argument("number", type=int)
    p.add_argument("sha")
    p.add_argument("--preview", action="store_true")
    command(
        "sync", lambda db, a: sync(db, store.project(db, a.project)), "project"
    )
    memos.add_commands(commands)
    notify.add_commands(commands)
    review_stats.add_commands(commands)
    return cli


def main(argv=None):
    args = parser().parse_args(argv)
    readonly = (args.command == "adopt" and args.preview) or args.command in (
        "status",
        "show",
        "read",
        "propose",
        "preview",
        "inspect",
        "pins",
        "due",
    )
    try:
        if args.command == "review-stats":  # Needs no profile database.
            return review_stats.report(args) or 0
        with closing(store.connect(readonly=readonly)) as db:
            if not readonly:
                with store.write(db):
                    for module in (plans, notify, memos):
                        module.init_db(db)
            return args.handler(db, args) or 0
    except ERRORS as exc:
        print(f"Workday stopped: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
