#!/usr/bin/env python3
"""Link backlog plan folders into the current repo's .cursor/plans/."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

ARCHIVE_DIRS = ("v-done", "x-cancelled", "withdrawn")
FLAT_DIRS = ("issues", "ideas")
PLANS_DIR = Path(".cursor/plans")
RULE_PATH = Path(".cursor/rules/backlog-links.mdc")
EXCLUDE_BEGIN = "# backlog-link (managed)"
EXCLUDE_END = "# end backlog-link"


class UsageError(Exception):
    pass


@dataclass
class Item:
    id: str
    name: str
    kind: str
    summary: str
    files: int
    archived: bool
    linked: bool = False


# --- config -----------------------------------------------------------------


def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "backlog-link" / "config.json"


def load_config() -> dict:
    path = config_path()
    if not path.exists():
        return {"default": None, "sources": {}}
    return json.loads(path.read_text())


def save_config(config: dict) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, indent=2) + "\n")


def resolve_source(value: str | None) -> Path:
    config = load_config()
    value = value or config.get("default")
    if not value:
        raise UsageError(
            "no backlog source: run `init <path>` or pass --source"
        )
    path = Path(config["sources"].get(value, value)).expanduser()
    if not path.is_dir():
        raise UsageError(f"backlog source not found: {path}")
    return path.resolve()


# --- backlog items ----------------------------------------------------------


def summarize(folder: Path, limit: int = 100) -> str:
    tldr = folder / "__tldr.md"
    if not tldr.is_file():
        return ""
    summary = ""
    for line in tldr.read_text().splitlines():
        line = line.strip()
        if line.startswith("**Goal:**"):
            summary = line.removeprefix("**Goal:**").strip()
            break
        if not summary and line.startswith("# "):
            summary = line[2:].strip()
    if len(summary) > limit:
        summary = summary[: limit - 1].rstrip() + "…"
    return summary


def count_md(folder: Path) -> int:
    return sum(1 for _ in folder.rglob("*.md"))


def make_item(source: Path, folder: Path, kind: str, archived: bool) -> Item:
    return Item(
        id=folder.relative_to(source).as_posix(),
        name=folder.name,
        kind=kind,
        summary=summarize(folder),
        files=count_md(folder),
        archived=archived,
    )


def subdirs(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(
        p for p in folder.iterdir() if p.is_dir() and not p.name.startswith(".")
    )


def backlog_items(source: Path) -> list[Item]:
    items = []
    for folder in subdirs(source / "plans"):
        if folder.name in ARCHIVE_DIRS:
            items += [
                make_item(source, sub, "plan", archived=True)
                for sub in subdirs(folder)
            ]
        else:
            items.append(make_item(source, folder, "plan", archived=False))
    for name in FLAT_DIRS:
        folder = source / name
        if folder.is_dir():
            items.append(make_item(source, folder, name, archived=False))
    return items


def find_item(items: list[Item], key: str) -> Item:
    key = key.strip("/")
    matches = [i for i in items if key in (i.id, i.name)]
    active = [i for i in matches if not i.archived]
    if len(matches) > 1 and len(active) == 1:
        return active[0]
    if len(matches) != 1:
        found = ", ".join(i.id for i in matches) or "none"
        raise UsageError(f"`{key}` matches {found}; use the full id")
    return matches[0]


# --- target repo ------------------------------------------------------------


def git(*args: str, cwd: Path) -> str | None:
    try:
        result = subprocess.run(
            ["git", *args], cwd=cwd, capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return result.stdout.strip()


def repo_root() -> Path:
    root = git("rev-parse", "--show-toplevel", cwd=Path.cwd())
    return Path(root) if root else Path.cwd()


def links(root: Path) -> list[tuple[Path, Path]]:
    plans = root / PLANS_DIR
    if not plans.is_dir():
        return []
    return sorted(
        (p, Path(os.readlink(p))) for p in plans.iterdir() if p.is_symlink()
    )


def write_rule(root: Path, current: list[tuple[Path, Path]]) -> None:
    rule = root / RULE_PATH
    if not current:
        rule.unlink(missing_ok=True)
        return
    rows = "\n".join(
        f"| `{link.relative_to(root).as_posix()}` | `{target}`"
        f"{'' if link.exists() else ' (missing)'} |"
        for link, target in current
    )
    rule.parent.mkdir(parents=True, exist_ok=True)
    rule.write_text(
        f"""---
description: Backlog plans linked into this repo by backlog-link
alwaysApply: true
---

# Linked backlog plans

These entries in `.cursor/plans/` are symlinks into a separate backlog repo.
Edits through them change the backlog's working tree directly.

| Link | Backlog path |
| --- | --- |
{rows}

- Before working on a linked feature, read its `__tldr.md`, then the plan
  files it names.
- Edit plans in place through the link; put new plan files for the feature
  inside its linked folder.
- File search skips symlinks and `.cursor/`: search the backlog path instead.
- When progress or decisions change, add a dated line to the Status section
  of `__tldr.md`, and tell the user which backlog files changed so they can
  commit them in the backlog repo.
"""
    )


def write_exclude(root: Path, current: list[tuple[Path, Path]]) -> None:
    rel = git("rev-parse", "--git-path", "info/exclude", cwd=root)
    if rel is None:
        return
    exclude = root / rel
    lines = exclude.read_text().splitlines() if exclude.exists() else []
    if EXCLUDE_BEGIN in lines and EXCLUDE_END in lines:
        start, end = lines.index(EXCLUDE_BEGIN), lines.index(EXCLUDE_END)
        lines = lines[:start] + lines[end + 1 :]
    if current:
        lines += [
            EXCLUDE_BEGIN,
            *(f"/{link.relative_to(root).as_posix()}" for link, _ in current),
            f"/{RULE_PATH.as_posix()}",
            EXCLUDE_END,
        ]
    exclude.parent.mkdir(parents=True, exist_ok=True)
    exclude.write_text("\n".join(lines) + "\n" if lines else "")


def refresh(root: Path) -> None:
    current = links(root)
    write_rule(root, current)
    write_exclude(root, current)


def mark_linked(items: list[Item], source: Path, root: Path) -> None:
    targets = {target for _, target in links(root)}
    for item in items:
        item.linked = source / item.id in targets


def link_item(root: Path, source: Path, item: Item) -> str:
    target = source / item.id
    link = root / PLANS_DIR / item.name
    if link.is_symlink() and Path(os.readlink(link)) == target:
        return f"already linked: {item.id}"
    if link.exists() or link.is_symlink():
        raise UsageError(f"{link.relative_to(root)} already exists")
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(target, target_is_directory=True)
    return f"linked: {link.relative_to(root)} -> {target}"


# --- commands ---------------------------------------------------------------


def cmd_init(args: argparse.Namespace) -> None:
    path = Path(args.path).expanduser().resolve()
    if not path.is_dir():
        raise UsageError(f"not a directory: {path}")
    config = load_config()
    name = args.name or path.name
    config["sources"][name] = str(path)
    if args.default or not config.get("default"):
        config["default"] = name
    save_config(config)
    print(f"source `{name}` -> {path} (default: {config['default']})")


def cmd_list(args: argparse.Namespace) -> None:
    source = resolve_source(args.source)
    items = backlog_items(source)
    if not args.all:
        items = [i for i in items if not i.archived]
    mark_linked(items, source, repo_root())
    if args.json:
        print(json.dumps([asdict(i) for i in items], indent=2))
        return
    if not items:
        print(f"nothing to link in {source}")
    for n, item in enumerate(items, 1):
        mark = "*" if item.linked else " "
        summary = f" - {item.summary}" if item.summary else ""
        print(f"{n:>3} {mark} {item.id} ({item.files} md){summary}")


def pick(items: list[Item]) -> list[Item]:
    if not sys.stdin.isatty():
        raise UsageError("name the items to link, or run in a terminal")
    choices = [i for i in items if not i.archived and not i.linked]
    for n, item in enumerate(choices, 1):
        print(f"{n:>3} {item.id} - {item.summary or '(no __tldr.md)'}")
    answer = input("link which (numbers, space-separated): ").split()
    try:
        return [choices[int(n) - 1] for n in answer]
    except (ValueError, IndexError):
        raise UsageError(f"invalid choice: {' '.join(answer)}")


def cmd_link(args: argparse.Namespace) -> None:
    source = resolve_source(args.source)
    root = repo_root()
    items = backlog_items(source)
    mark_linked(items, source, root)
    chosen = (
        [find_item(items, key) for key in args.names]
        if args.names
        else pick(items)
    )
    try:
        for item in chosen:
            print(link_item(root, source, item))
    finally:
        refresh(root)


def cmd_unlink(args: argparse.Namespace) -> None:
    root = repo_root()
    if not args.names and not args.broken:
        raise UsageError("name the links to remove, or pass --broken")
    targets = [root / PLANS_DIR / name.strip("/") for name in args.names]
    if args.broken:
        targets += [link for link, _ in links(root) if not link.exists()]
    for link in targets:
        if not link.is_symlink():
            raise UsageError(f"not a backlog link: {link.relative_to(root)}")
    for link in targets:
        link.unlink()
        print(f"unlinked: {link.relative_to(root)}")
    refresh(root)


def cmd_status(args: argparse.Namespace) -> None:
    root = repo_root()
    current = links(root)
    if not current:
        print(f"no backlog links in {root / PLANS_DIR}")
    for link, target in current:
        if not link.exists():
            print(f"BROKEN {link.relative_to(root)} -> {target}")
            continue
        print(f"{link.relative_to(root)} -> {target}")
        changes = git(
            "status", "--short", "--untracked-files=all", "--", ".", cwd=target
        )
        for line in (changes or "").splitlines():
            print(f"    {line}")
    refresh(root)


def cmd_adopt(args: argparse.Namespace) -> None:
    source = resolve_source(args.source)
    file = Path(args.file).expanduser().resolve()
    if not file.is_file():
        raise UsageError(f"not a file: {file}")
    parts = Path(args.into.strip("/")).parts
    is_feature = (
        len(parts) == 2
        and parts[0] == "plans"
        and parts[1] not in ARCHIVE_DIRS
        and not parts[1].startswith(".")
    )
    if not is_feature and not (len(parts) == 1 and parts[0] in FLAT_DIRS):
        raise UsageError("--into must be plans/<feature>, issues or ideas")
    dest_dir = source.joinpath(*parts)
    dest = dest_dir / file.name
    if dest.exists():
        raise UsageError(f"already exists: {dest}")
    dest_dir.mkdir(parents=True, exist_ok=True)
    shutil.move(file, dest)
    print(f"moved: {file} -> {dest}")
    root = repo_root()
    try:
        kind = "plan" if is_feature else parts[0]
        item = make_item(source, dest_dir, kind, archived=False)
        print(link_item(root, source, item))
    finally:
        refresh(root)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def with_source(p: argparse.ArgumentParser) -> argparse.ArgumentParser:
        p.add_argument("--source", help="source name or backlog path")
        return p

    p = sub.add_parser("init", help="store a backlog source")
    p.add_argument("path")
    p.add_argument("--name", help="source name (default: folder name)")
    p.add_argument("--default", action="store_true", help="make it default")
    p.set_defaults(func=cmd_init)

    p = with_source(sub.add_parser("list", help="list linkable items"))
    p.add_argument("--all", action="store_true", help="include archived")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_list)

    p = with_source(sub.add_parser("link", help="link items"))
    p.add_argument("names", nargs="*", help="item ids or names")
    p.set_defaults(func=cmd_link)

    p = sub.add_parser("unlink", help="remove links")
    p.add_argument("names", nargs="*", help="link names")
    p.add_argument("--broken", action="store_true", help="remove dead links")
    p.set_defaults(func=cmd_unlink)

    p = sub.add_parser("status", help="show links and backlog changes")
    p.set_defaults(func=cmd_status)

    p = with_source(sub.add_parser("adopt", help="move a plan into backlog"))
    p.add_argument("file")
    p.add_argument(
        "--into", required=True, help="plans/<feature>, issues or ideas"
    )
    p.set_defaults(func=cmd_adopt)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        args.func(args)
    except UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
