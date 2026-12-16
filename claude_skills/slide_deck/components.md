# Slide components

Every slide is one `<section class="slide">` on a fixed 1600×900 canvas.
The usable area is 1376×~700 px: the padding is 84 / 112 / 108 px, and the
footer sits at the bottom. Content below y=800 or right of x=1490 collides
with the footer or the edge. `scripts/check_deck.js` measures this.

Copy the snippets as written. The class names are the theme's API. Do not
add inline colours or fonts; the light/dark toggle only works through the
CSS variables. Inline `style="margin-top:…"` to tune spacing is fine.

## Skeleton of every content slide

```html
<section class="slide">
  <p class="kicker">Section label</p>
  <h2>A claim in a sentence, with <span class="hl">one phrase</span> marked.</h2>
  <p class="lead">Optional one- or two-line lead.</p>          <!-- optional -->
  <div class="body"> … one layout from below … </div>
  <p class="footnote"><b>Label:</b> one closing line.</p>     <!-- optional -->
  <aside class="notes"><p>Talk track paragraph.</p><p>…</p></aside>
</section>
```

- `kicker`: 1–3 words, the section this slide belongs to (The problem,
  Architecture, Risks). It is uppercased by CSS, so write it in sentence case.
- `h2`: a claim, not a topic ("The problem is routing, not storage", not
  "Routing"). At most about 12 words, and it wraps at 24ch.
- `.hl`: at most one per slide (the build warns about more). Leave it out
  when no phrase earns it.
- `.body` takes the remaining height. Add `class="body fit"` when something
  must follow it directly (a `.closing` line, for example).
- `aside.notes`: the talk track. It is hidden on the slide and shown with N.
  Use `<p>`, `<b>` and `<i>` only.

## Cover (always slide 1)

```html
<section class="slide cover">
  <div class="cover-top">
    <span class="brand"><span class="logo"></span><b>Brand</b></span>
    <span>Audience · status · date</span>
  </div>
  <div>
    <p class="kicker">One-line positioning</p>
    <h1>The promise in one sentence, with <span class="hl">one word</span> marked.</h1>
    <p class="lead">What it is, in about 25 words.</p>
  </div>
  <div class="pills"><span>Feature</span><span>Feature</span><span>Feature</span></div>
  <aside class="notes"><p>Goal of the session…</p></aside>
</section>
```

The h1 holds about 10 words in at most 3 lines. The footer brand is hidden
on the cover, because the cover shows it at the top.

## Section divider

```html
<section class="slide divider">
  <p class="kicker">Part two</p>
  <h2>Big statement for the section.</h2>
  <div class="body fit" style="margin-top:50px"><ol class="num"><li><b>A</b>: …</li></ol></div>
</section>
```

## Layouts for `.body`

Pick the layout from the shape of the content. Rough capacity at the
default sizes is given for each one; past that, split the slide.

| Content shape | Layout | Capacity |
| --- | --- | --- |
| 3–5 parallel points | `ul.dots` | 5 bullets of ≤ 2 lines; `.tight` gives 7 |
| Ordered actions or questions | `ol.num` | 7 items of ≤ 2 lines |
| Points plus one visual | `.g2w` (list left, visual right) | 4 bullets + a card or code |
| 2 / 3 / 4 parallel things | `.g2` / `.g3` / `.g4` of `.card` | title + about 30 words each (g3); `.rows` for 3 labelled fields |
| A sequence of steps or principles | `.g4` of `.step` | 4 × (title + 25 words) |
| Comparison or reference data | `table.t` (`.compact` for 7–8 rows) | 6 rows (8 compact), 3–4 columns |
| Term → meaning | `dl.def` | 4–5 rows |
| One concrete example walked through | `.event` (two side by side in `.g2`) | quote + 4 key/values + 3 routes |
| Noise vs signal | `.feed` with one `.feed-row.hit` | 8 rows |
| One number that makes the point | `.stat` in a `.card` | 1 |
| Two numbers compared | `.compare` | 2 |
| Positioning against others | `.matrix` 2×2 | 2 rows × 2 columns |
| Plan, stages, gates | `.timeline` | 3 stages + 2 gates |
| Code, config, API shape | `pre.code` (`.sm` for 20+ lines) | 12 lines at 18px, 22 at `.sm`; ≤ 52 chars per line in a half-width column |
| A notification-like card with a reason | `.callout` | 1 |
| The ask / closing | `.g2.tight-grid` of `.card` + `.closing` | 4 cards + 1 line |

### Bullets

```html
<ul class="dots">
  <li>Plain point, <b>key phrase bold</b>.</li>
</ul>
<ol class="num"><li><b>Read.</b> Explanation.</li></ol>
```

### Cards

Use `teal`, `blue` or `amber` (a coloured top rule) only when the colours
mean something across the deck, for example personal / team / company or
three inputs. Otherwise leave the card plain.

```html
<div class="body g3">
  <div class="card teal"><span class="tag"><kbd>⌘K</kbd> Label</span><h3>Title</h3><p>Text.</p></div>
  <div class="card"><span class="tag">Level 02</span><h3>Title</h3>
    <ul class="dots tight"><li>…</li></ul></div>
  <div class="card"><span class="tag">Label</span>
    <div class="rows"><div><span>Trigger</span>…</div><div><span>Result</span>…</div></div></div>
</div>
```

`.card.current` marks "this is us / where we are". `<b class="label">` is a
small teal label at the top of a card (used in the ask slide).

### Steps

```html
<div class="body g4" style="margin-top:64px">
  <div class="step"><div class="n">01</div><h3>Title</h3><p>Text, <b>bold</b> allowed.</p></div>
</div>
```

### Table

```html
<table class="t compact">
  <thead><tr><th style="width:30%">Risk</th><th>Mitigation</th></tr></thead>
  <tbody><tr><td>First column is bold</td><td>…</td></tr></tbody>
</table>
```

### Definition rows

```html
<dl class="def"><dt>Job</dt><dd>Sentence with <b>emphasis</b>.</dd></dl>
```

### Event card

```html
<div class="event">
  <div class="src"><span class="pill teal">Human</span> Source · place</div>
  <blockquote>"The quoted text"</blockquote>
  <dl class="kv"><dt>Type</dt><dd><b>ALERT · HIGH</b></dd><dt>Why</dt><dd>reason</dd></dl>
  <div class="routes">
    <div class="route amber"><i>Now</i>who gets it immediately</div>
    <div class="route blue"><i>Digest</i>who gets it later</div>
    <div class="route teal"><i>Agents</i>which systems</div>
  </div>
  <p class="quiet">Nobody else is pinged.</p>
</div>
```

### Feed

```html
<div class="feed">
  <header><span>Your channels today</span><span>213 unread</span></header>
  <div class="feed-row"><span>#random</span><span>noise</span></div>
  <div class="feed-row hit"><span>#qa-status</span><span>the one that mattered</span></div>
</div>
<p class="feed-cap">Caption.</p>
```

### Stat and compare

```html
<div class="card" style="padding:40px"><div class="stat">≈ 1⁄5<small>what the number means</small></div>
  <p class="source">Source, year</p></div>

<div class="body compare">
  <div class="card"><div class="big">$137k</div><p class="per">a year, if …</p><span class="x">≈ 6× the cost</span></div>
  <div class="card">…</div>
</div>
```

Never put a number on a slide that the source doesn't give. Always add
`.source` for outside data.

### Matrix 2×2

```html
<div class="matrix">
  <div class="h"></div><div class="h">Column A</div><div class="h">Column B</div>
  <div class="h">Row 1</div><div>…</div><div>…</div>
  <div class="h">Row 2</div><div>…</div><div class="win">Us</div>
</div>
```

### Timeline

Set the columns inline so stages and gates alternate:

```html
<div class="timeline" style="grid-template-columns:1.2fr .55fr 1.2fr .55fr 1.2fr">
  <div class="stage current"><span>Stage 0 · Name</span><h3>Title</h3><em>~8 weeks</em><p>Text.</p></div>
  <div class="gate"><i></i><b>Gate 1</b><small>when / what decides</small></div>
  <div class="stage">…</div>
</div>
```

### Code

Escape `<`, `>` and `&` in code. Highlight sparingly: `.c` comments, `.k`
keywords and names, `.s` strings, `.o` values that matter.

```html
<pre class="code"><span class="c"># comment</span>
score = <span class="k">relevance</span>(path) × priority</pre>
```

`pre` never wraps or scrolls; a line that is too long gets clipped, and the
check reports it. Shorten the line, or use `.sm`.

### Callout

```html
<div class="callout">
  <div class="head"><span class="dot"></span><b>Headline of the notification</b></div>
  <p>Why you got this: <code>reason</code>.</p>
  <div class="acts"><span>✓ Primary</span><span>Secondary</span></div>
</div>
```

### Ask and closing

```html
<div class="body fit g2 tight-grid">
  <div class="card"><b class="label">Ask one</b><p>Detail.</p></div>
</div>
<p class="closing">One sentence the audience should leave with.</p>
```

## Colour meaning

- Highlighter (`.hl`, `.feed-row.hit`, `.matrix .win`, the quote rules):
  "this is what matters". Use it once per slide.
- Teal: the brand, "us", personal, safe, current.
- Blue: team, digest, later.
- Amber: alert, now, gates, risk. Never use it for decoration.
