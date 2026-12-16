---
name: slide-deck
description: >-
  Turns a Markdown file, or a piece of implementation (a PR, a branch, a
  commit range, the uncommitted diff, a path, or a whole flow through the
  code), into a self-contained HTML slide deck for presenting in a browser:
  arrow keys and Space to move, N for speaker notes, D for the light/dark
  toggle, F for fullscreen, print to PDF. The calm "quiet paper" theme
  (Fraunces / Inter / JetBrains Mono, one highlighter colour) is embedded
  offline. Markdown that already marks its slides is kept 1:1; free
  Markdown and code are divided into slides first, and code gets an
  editable outline. Every slide is checked for overflow in a browser.
  Anything said in the call overrides the defaults. Use when the user types
  /slide-deck or asks for this skill by name.
argument-hint: "<file.md> | pr=<n> | branch=<name> | range=<a>..<b> | diff | path=<p> | flow=<what> [out=<path>] [theme=dark] [audience=<who>] [slides=<n>] [fonts=<serif>,<sans>,<mono>|system] [lang=<code>] [<free-text adjustments>]"
disable-model-invocation: true
---

# Slide deck

Build one HTML file that presents cleanly in a browser. You write the
slides as HTML sections from `components.md`. The build script wraps them
in the theme, the navigation and the embedded fonts. The check script
proves every slide fits.

**Request:** $ARGUMENTS

If the request names no source and the conversation gives none, ask for one
and stop. **Announce at start:** "I'm using the slide-deck skill; the output
is one HTML file you open in a browser."

Skill files (read each when its step needs it, not before):
`components.md` (layouts and markup), `slides-md.md` (the prepared Markdown
format), `scripts/build_deck.py`, `scripts/check_deck.js`.
`SKILL_DIR` below means the directory holding this file (the base
directory shown when the skill loads).

## Must / must not

MUST: treat every adjustment in the call as overriding the defaults below,
and list each in the final report; keep a prepared Markdown file's slide
order, titles and content; put the talk track or the detail cut from a slide
into the notes, never drop it; run the overflow check and fix every slide it
reports; say plainly what was not verified.

MUST NOT: invent numbers, quotes, names or claims the source doesn't hold;
present an inference about code as fact on a slide (it goes in the notes as
`verify:`); use colours or fonts outside the theme variables, unless the
call asks for them; load anything from the network in the built deck;
commit, push or open PRs.

## Defaults (the house style)

These come from the deck this skill was built from. Each one holds unless
the call or the Markdown header says otherwise.

| Topic | Default |
| --- | --- |
| Feel | Calm, editorial, trustworthy: warm paper (`#F4F1EA`), ink text, lots of air. No gradients, glow, emoji or stock icons. |
| Theme | Starts `light`. `D` toggles to `dark` and the choice is remembered. Only these two themes. |
| Fonts | Fraunces (headlines, display optical size), Inter (body), JetBrains Mono (code). Embedded, with Latin and Latin-ext subsets (Polish and other accents work). |
| Accent | One highlighter (`.hl`) on at most one phrase per slide. Teal, blue and amber carry meaning (see `components.md`), never decoration. |
| Canvas | 1600×900, scaled to fit any window. Body text ≥ 19px, bullets 23–27px, h2 60px, h1 92px. |
| Structure | Cover → kicker + claim headline on every slide → section dividers → appendices last. Footer: brand · short label, slide counter, progress bar. |
| Notes | Every content slide has notes: the talk track, or what was cut from the slide. |
| Size | Free Markdown or code: 10–20 slides plus appendices. Prepared Markdown: as many slides as it has, plus splits. |
| Language | The source's language, for slides and notes alike. |
| Output | Next to the input Markdown as `<name>-deck.html`. For code sources: `~/.claude/decks/<repo>-<slug>.html`, with the outline as `<repo>-<slug>.slides.md` beside it, unless the repo has `docs/slides/` (use that) or the call gives `out=`. |

Calling arguments: `theme=dark` (start dark), `fonts=Lora,Source Sans 3,IBM
Plex Mono` or `fonts=system`, `lang=pl`, `audience=…`, `slides=<n>` (a
target count), `brand=…`, `footer=…`, `out=…`. Free text ("more visual",
"for executives", "no appendix", "make the accent purple") counts too. Map
it to the nearest option. If none fits, use a small `--css` override that
sets the variables in both `:root` and `[data-theme="dark"]`.

## Steps

### 1. Resolve the source

| Source | Read |
| --- | --- |
| `<file>.md` | the file; links to sibling `.md` files only when the user says so |
| `pr=<n>` | `gh pr view <n> --json title,body,commits,files,comments`, `gh pr diff <n>` |
| `branch=<name>` | `git log --oneline <base>..<name>`, `git diff --stat <base>...<name>`, then the key hunks (base: the default branch) |
| `range=<a>..<b>` | same as a branch, over the range |
| `diff` | `git diff HEAD --stat` and its hunks |
| `path=<p>` | the files under it: entry points, public interfaces, tests, README |
| `flow=<what>` | trace the flow from its entry point (route, CLI command, job) through the calls to storage and outputs |
| nothing, inside a repo | ask which of the above |

For code sources larger than about 30 changed files or 3k lines, send up to
3 `Explore` subagents (`model: haiku`) in parallel, each with one area and
the question "what does this do, what changed, why, and with what risk;
cite file:line". Read the key files yourself before stating anything about
them.

### 2. Write the outline (code and free Markdown only)

For code, write the outline in the `slides-md.md` format to the output
location, following its "Outline written from code" rules. The narrative for
code:

1. Cover: what this change or flow does, in one sentence.
2. Why: the problem or ticket, and who feels it.
3. Before / after, or the flow at a glance (a `.timeline` or a `.g4` of `.step`).
4. How it works: 2–5 slides, one component or step each, with a short
   `pre.code` for the interface that matters (never a whole function).
5. Data and contracts: schema, API or config changes (`table.t`).
6. Verification: tests added, how it was checked, what wasn't covered.
7. Risks and rollout: `table.t` of risk → mitigation, then flags and migration steps.
8. Next steps or the ask.
9. Appendix: file map (`table.t` of path → role), open questions.

For free Markdown, divide by meaning, not by heading: one idea per slide,
with the headline as a claim. Turn sections into slides in source order,
merge thin ones, split dense ones, and put tables and code blocks on their
own slides. You may keep the plan in your head, or write it next to the
output as `<name>.slides.md` when it is large.

### 3. Plan the layouts

For each slide, pick one layout from the `components.md` table by the
content's shape, and stay inside its capacity. Vary layouts: no three
bullet slides in a row when a table, cards or a visual would carry the
point. Choose the one highlighted phrase per slide (or none). Keep `.teal`,
`.blue` and `.amber` meaning the same thing across the whole deck.

### 4. Write the slides fragment

Write the `<section class="slide">` elements to a scratch file (the
session's scratchpad directory) using the `components.md` markup. Escape
`&`, `<` and `>` in text and code. The first slide is the cover.

### 5. Build

```bash
python3 -I "$SKILL_DIR/scripts/build_deck.py" <fragment.html> \
  --out <deck.html> --title "<title>" --brand "<brand>" --footer "<label>" \
  [--theme dark] [--lang pl] [--serif … --sans … --mono … | --no-embed-fonts] [--css extra.css]
```

Fix every `warning:` line (missing headline, more than one highlight, more
than 7 bullets) and rebuild.

Other fonts: download the `.woff2` files (Latin and Latin-ext) into a
scratch directory, write a `fonts.json` like `assets/fonts/fonts.json`, and
pass `--fonts <dir> --serif "<family>" …`. `fonts=system` means
`--no-embed-fonts --serif system --sans system --mono system`. If a
download fails, keep the defaults and say so.

### 6. Check in a browser

Open the deck in the built-in browser pane (or Claude in Chrome when the
user asks for it). Set the viewport to 1600×900 and run the contents of
`scripts/check_deck.js` with the JavaScript tool (it is an async expression
that returns JSON). Note that the browser
pane may open file pages in a new tab; use the tab id it returns.

- `bad` must be empty. For each entry: cut words, move detail to the notes,
  switch to `.tight` / `.compact` / `.sm`, or split the slide. Then rebuild
  and check again.
- `nav` must read `1 / N, 2 / N, 3 / N, 2 / N, N / N`.
- `fonts` must list each embedded family at least once as `loaded`.
  An `unloaded` entry is a subset (Latin-ext or italic) that no text has
  needed yet, which is fine.
- Take screenshots of the cover, the two densest slides and one slide in
  dark mode (press `D`). Fix anything that looks crowded, misaligned or
  unreadable.
- Reset the viewport to the desktop preset when done.

If no browser tool is available, say that the deck was built but not
checked visually.

### 7. Report

Give the deck path as a link, plus the outline path when one was written.
Then give:

- the slide count;
- the controls (→ / Space next, ← back, N notes, D dark, F fullscreen,
  ⌘P for a PDF with one slide per page, `#n` in the URL to jump);
- the defaults taken and the adjustments applied from the call;
- the splits made and the layout hints ignored;
- anything not verified.

To change the deck later, edit the outline or the source Markdown and run
`/slide-deck` on it again. Small fixes can go straight into the HTML.
