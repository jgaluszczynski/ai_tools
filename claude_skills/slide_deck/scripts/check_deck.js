// Run in the built deck's page (browser javascript tool) at a 1600x900 viewport.
// Returns JSON: font status, navigation result, and every slide whose content
// leaves the safe area (bottom > 800, right > 1490 in canvas pixels) or
// whose code block is clipped. An empty "bad" list means every slide fits.
(async () => {
  await document.fonts.ready;
  const deck = document.getElementById("deck");
  const dr = deck.getBoundingClientRect();
  const sc = dr.width / 1600;
  const slides = [...deck.querySelectorAll(".slide")];
  const bad = [];
  slides.forEach((s, k) => {
    const wasActive = s.classList.contains("active");
    s.classList.add("active");
    s.style.transition = "none";
    let maxB = 0, maxR = 0, worst = "";
    const w = document.createTreeWalker(s, NodeFilter.SHOW_TEXT);
    let t;
    while ((t = w.nextNode())) {
      if (!t.textContent.trim() || t.parentElement.closest(".notes")) continue;
      const rg = document.createRange();
      rg.selectNodeContents(t);
      for (const r of rg.getClientRects()) {
        const b = (r.bottom - dr.top) / sc, rr = (r.right - dr.left) / sc;
        if (b > maxB) { maxB = b; worst = t.textContent.trim().slice(0, 50); }
        maxR = Math.max(maxR, rr);
      }
    }
    s.querySelectorAll(".card,.event,.feed,pre,table,.callout,.stage,.matrix,.compare").forEach(el => {
      const r = el.getBoundingClientRect();
      const b = (r.bottom - dr.top) / sc;
      if (b > maxB) { maxB = b; worst = "box: " + el.className; }
      maxR = Math.max(maxR, (r.right - dr.left) / sc);
    });
    const clippedCode = [...s.querySelectorAll("pre")].some(p => p.scrollWidth > p.clientWidth + 1);
    if (maxB > 800 || maxR > 1490 || clippedCode)
      bad.push({ slide: k + 1, bottom: Math.round(maxB), right: Math.round(maxR), worst, clippedCode });
    if (!wasActive) s.classList.remove("active");
    s.style.transition = "";
  });
  const key = k => dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true }));
  const cur = () => document.getElementById("counter").textContent;
  key("Home"); const a = cur(); key("ArrowRight"); const b = cur(); key(" "); const c = cur();
  key("ArrowLeft"); const d = cur(); key("End"); const e = cur(); key("Home");
  const fonts = [...new Set([...document.fonts].map(f => f.family + ":" + f.status))];
  return JSON.stringify({ slides: slides.length, scale: sc, fonts, nav: [a, b, c, d, e], bad });
})();
