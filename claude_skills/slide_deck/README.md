# Slide Deck

Claude Code skill that turns a Markdown file or a piece of implementation
into one self-contained HTML slide deck for presenting in a browser. See
[SKILL.md](SKILL.md) for the flow and the house style.

## Setup

Once, from the repo root:

```bash
ln -sfn "$PWD/claude_skills/slide_deck" ~/.claude/skills/slide-deck
```

Invoke it with `/slide-deck <source> [options] [free-text adjustments]`. It
sets `disable-model-invocation: true`, so it runs only when typed.

| Source | Example |
| --- | --- |
| Markdown, already split into slides | `/slide-deck pitch/vaultling-pitch.md` |
| Free Markdown | `/slide-deck docs/design.md slides=12 audience=execs` |
| A pull request | `/slide-deck pr=118` |
| A branch or a range | `/slide-deck branch=feat/radar`, `/slide-deck range=v1.2..HEAD` |
| The uncommitted diff | `/slide-deck diff` |
| A path or a flow | `/slide-deck path=services/router`, `/slide-deck flow="signal capture to delivery"` |

Code sources get an editable outline (`*.slides.md`, the
[prepared format](slides-md.md)) next to the deck. Edit it and run the skill
on it again to rebuild.

## What you get

- One `.html` file (about 500 KB, mostly fonts) that works offline.
- The keys are: → / Space / PageDown next, ← / PageUp back, Home / End,
  N speaker notes, D light/dark (remembered), F fullscreen, ? help. You
  can also click or swipe, and `#n` in the URL jumps to slide n.
- ⌘P prints one slide per page to PDF.

## Files

| File | Role |
| --- | --- |
| `SKILL.md` | the flow, the defaults and the overrides |
| `components.md` | the slide markup catalogue, with the capacity of each layout |
| `slides-md.md` | the prepared Markdown format; also used for outlines from code |
| `template.html` | the theme CSS, navigation and notes; placeholders `{{…}}` |
| `scripts/build_deck.py` | wraps a slides fragment into the template, embeds the fonts, lints (stdlib only) |
| `scripts/check_deck.js` | run in the browser: reports overflow, clipped code, fonts, navigation |
| `assets/fonts/` | Fraunces, Inter and JetBrains Mono (Latin and Latin-ext, woff2), plus `fonts.json` |

## Theme

"Quiet paper": warm off-white, ink, one highlighter colour, and a serif
for headlines. It was chosen for a product whose promise is less noise and
more clarity. It reads well projected and in lit rooms; the dark variant is
for dim rooms. Only light and dark exist. Anything else (another accent,
other fonts) is an override in the call, applied through the CSS variables.

## Fonts licence

Fraunces, Inter and JetBrains Mono are under the SIL Open Font License 1.1
(downloaded from Google Fonts). Embedding them in a document is permitted.
See [assets/fonts/LICENSE.md](assets/fonts/LICENSE.md).

## Tests

```bash
poetry run pytest -p no:cacheprovider claude_skills/slide_deck/tests
```
