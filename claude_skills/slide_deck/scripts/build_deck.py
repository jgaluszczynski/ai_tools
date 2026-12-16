#!/usr/bin/env python3
"""Assemble a self-contained slide deck from a slides fragment.

The fragment is a file of ``<section class="slide">`` elements written with
the components in ``components.md``. This script wraps it in ``template.html``
(theme, navigation, speaker notes, print styles) and embeds the fonts as
base64, so the result is one HTML file that works offline.

Standard library only. Prints a short summary and lint warnings; exits 1 on
errors (no slides, unknown theme, missing font file).
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import re
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
TEMPLATE = SKILL_DIR / "template.html"
DEFAULT_FONTS = SKILL_DIR / "assets" / "fonts"

FALLBACK = {
    "serif": '"Iowan Old Style","Palatino Linotype",Georgia,serif',
    "sans": 'system-ui,-apple-system,"Segoe UI",sans-serif',
    "mono": 'ui-monospace,"SFMono-Regular",Menlo,monospace',
}
DEFAULT_FAMILY = {
    "serif": "Fraunces",
    "sans": "Inter",
    "mono": "JetBrains Mono",
}
PLACEHOLDER = re.compile(r"\{\{([A-Z_]+)\}\}")
SECTION = re.compile(
    r"<section\b[^>]*\bclass=\"([^\"]*\bslide\b[^\"]*)\"[^>]*>(.*?)</section>",
    re.S,
)
MAX_BULLETS = 7


def font_faces(dirs: list[Path]) -> tuple[str, list[str]]:
    """Return @font-face rules for every manifest entry, and errors."""
    rules, errors = [], []
    for d in dirs:
        manifest = d / "fonts.json"
        if not manifest.is_file():
            errors.append(f"no fonts.json in {d}")
            continue
        for entry in json.loads(manifest.read_text()):
            path = d / entry["file"]
            if not path.is_file():
                errors.append(f"font file missing: {path}")
                continue
            data = base64.b64encode(path.read_bytes()).decode()
            weight = entry.get("weight", "100 900")
            rng = (
                f"unicode-range:{entry['unicode_range']};"
                if entry.get("unicode_range")
                else ""
            )
            rules.append(
                f"@font-face{{font-family:'{entry['family']}';"
                f"font-style:{entry.get('style', 'normal')};"
                f"font-weight:{weight};font-display:swap;"
                f"src:url(data:font/woff2;base64,{data}) format('woff2');"
                f"{rng}}}"
            )
    return "\n".join(rules), errors


def family_stack(role: str, name: str | None) -> str:
    name = name or DEFAULT_FAMILY[role]
    if not name or name.lower() == "system":
        return FALLBACK[role]
    return f'"{name}",{FALLBACK[role]}'


def lint(slides: list[tuple[str, str]]) -> list[str]:
    """Cheap structural checks; the browser check catches overflow."""
    warnings = []
    for i, (cls, body) in enumerate(slides, 1):
        if not re.search(r"<h[12]\b", body):
            warnings.append(f"slide {i}: no h1/h2 headline")
        if len(re.findall(r'class="hl"', body)) > 1:
            warnings.append(f"slide {i}: more than one highlighted phrase")
        for ul in re.findall(
            r"<ul class=\"dots[^\"]*\">(.*?)</ul>", body, re.S
        ):
            n = len(re.findall(r"<li\b", ul))
            if n > MAX_BULLETS:
                warnings.append(
                    f"slide {i}: {n} bullets in one list (max {MAX_BULLETS})"
                )
        if "cover" in cls.split() and i != 1:
            warnings.append(
                f"slide {i}: cover class on a slide that is not first"
            )
    return warnings


def build(args: argparse.Namespace) -> int:
    src = Path(args.slides).read_text(encoding="utf-8")
    slides = SECTION.findall(src)
    if not slides:
        print(
            'error: no <section class="slide"> elements found', file=sys.stderr
        )
        return 1
    if args.theme not in ("light", "dark"):
        print("error: --theme must be light or dark", file=sys.stderr)
        return 1

    # the first slide starts visible, so the deck renders before the script
    first = SECTION.search(src)
    if "active" not in first.group(1).split():
        tag_end = src.index(">", first.start())
        opening = src[first.start() : tag_end + 1]
        src = (
            src[: first.start()]
            + opening.replace(first.group(1), first.group(1) + " active", 1)
            + src[tag_end + 1 :]
        )

    errors: list[str] = []
    faces = ""
    if not args.no_embed_fonts:
        dirs = (
            [DEFAULT_FONTS] if not args.fonts else [Path(d) for d in args.fonts]
        )
        if args.fonts and args.keep_default_fonts:
            dirs.insert(0, DEFAULT_FONTS)
        faces, errors = font_faces(dirs)
    if errors:
        for e in errors:
            print(f"error: {e}", file=sys.stderr)
        return 1

    extra_css = Path(args.css).read_text(encoding="utf-8") if args.css else ""
    footer = f"&nbsp;·&nbsp;{html.escape(args.footer)}" if args.footer else ""
    values = {
        "LANG": html.escape(args.lang),
        "THEME": args.theme,
        "TITLE": html.escape(args.title),
        "BRAND": html.escape(args.brand or args.title),
        "FOOTER": footer,
        "FONT_FACES": faces,
        "SERIF": family_stack("serif", args.serif),
        "SANS": family_stack("sans", args.sans),
        "MONO": family_stack("mono", args.mono),
        "EXTRA_CSS": extra_css,
        "STORAGE_KEY": "slide-deck-theme",
        "SLIDES": src.strip(),
    }
    template = TEMPLATE.read_text(encoding="utf-8")
    missing = sorted(set(PLACEHOLDER.findall(template)) - values.keys())
    if missing:
        print(
            f"error: template placeholders without values: {missing}",
            file=sys.stderr,
        )
        return 1
    # one pass, so text inside the slides is never substituted again
    out = PLACEHOLDER.sub(lambda m: values[m.group(1)], template)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(out, encoding="utf-8")

    notes = sum(1 for _, body in slides if 'class="notes"' in body)
    print(
        f"wrote {out_path} ({out_path.stat().st_size // 1024} KB): "
        f"{len(slides)} slides, {notes} with notes"
    )
    for w in lint(slides):
        print(f"warning: {w}")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument(
        "slides", help='HTML fragment of <section class="slide"> elements'
    )
    p.add_argument("--out", required=True, help="output .html path")
    p.add_argument("--title", required=True, help="browser tab title")
    p.add_argument("--brand", help="name in the footer (default: title)")
    p.add_argument(
        "--footer", help="short text after the brand, e.g. 'pitch v0.2'"
    )
    p.add_argument(
        "--lang", default="en", help="html lang attribute (default: en)"
    )
    p.add_argument(
        "--theme",
        default="light",
        help="starting theme: light (default) or dark; D toggles",
    )
    p.add_argument(
        "--fonts",
        action="append",
        help="font dir with fonts.json (repeatable); replaces the defaults",
    )
    p.add_argument(
        "--keep-default-fonts",
        action="store_true",
        help="embed the default fonts as well as --fonts",
    )
    p.add_argument(
        "--no-embed-fonts",
        action="store_true",
        help="embed nothing; use system fonts",
    )
    p.add_argument(
        "--serif", help="headline family name ('system' for the fallback stack)"
    )
    p.add_argument(
        "--sans", help="body family name ('system' for the fallback stack)"
    )
    p.add_argument(
        "--mono", help="code family name ('system' for the fallback stack)"
    )
    p.add_argument("--css", help="extra CSS file appended after the theme")
    return build(p.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
