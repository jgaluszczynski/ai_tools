# Prepared slides Markdown

A Markdown file is **prepared** when it already says where every slide
starts. The skill then keeps its order, titles and content, and only
chooses layouts. Any of these markers counts:

- `## Slide N: Title` headings (the format below), or
- `## ` headings separated by `---` lines, one heading per slide.

Anything else is **free** Markdown, which the skill divides into slides
itself (SKILL.md, step 3).

The skill also writes this format itself, as the outline for decks built
from code (a PR, a branch, a path, a flow). You can then edit the outline
and rebuild.

## Format

```markdown
# Deck title

Status: draft v0.1 · Audience: dev team · Date: 2026-12-16
Brand: Vaultling            <!-- optional; the footer name -->
Footer: pitch v0.2          <!-- optional; short text after the brand -->
Theme: light                <!-- optional; light (default) or dark at start -->
Language: en                <!-- optional -->

## Slide 1: Cover title

**On the slide**
- What the audience reads. Bullets, tables, code blocks, quotes.

**Talk track**
What the presenter says. Becomes the speaker notes (N key).

**Layout** (optional): g3 cards | table | timeline | event | compare | …

---

## Slide 2: A claim, not a topic
…

## Appendix A: Data model
…
```

Rules:

- The `## Slide N:` title becomes the slide's `h2`, reworded only to fit
  (about 12 words at most). Wrap the one phrase that matters in `==…==`
  to choose the highlight yourself; otherwise the skill picks one or none.
- `**On the slide**` is everything shown. If it doesn't fit, the slide is
  split into "Title (1/2)" and "(2/2)". Content is never dropped silently.
- `**Talk track**` goes to the notes verbatim, apart from light cleanup.
- `**Layout**` is a hint. A hint that cannot hold the content is ignored,
  and the report says so.
- `## Appendix …` slides come after a section divider slide.
- Header lines (`Brand:`, `Footer:`, `Theme:`, `Language:`) set the build
  options. Arguments given when calling the skill override them.

## Outline written from code

When the source is code, the outline follows the same format, with these
extra rules:

- Every statement must be traceable to the code, the diff, the PR or its
  discussion. Put the path or PR reference at the end of its talk track,
  e.g. `(src: api/routes.py:42, PR #118)`.
- Anything inferred rather than read goes into the talk track marked
  `verify:`. It is never stated on the slide as fact.
- Numbers come only from the source (diff stats, test counts, benchmarks
  in the repo). Nothing is estimated.
