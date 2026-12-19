/* Home hero (.qaechi-hero): the same stage as the org site home (qaechi.github.io,
   docs/javascripts/qaechi-hero.js); keep the two in step. This copy re-runs on every page load
   of Material's instant navigation (document$), and starts once per hero element.
   It draws the mark in pieces for the CSS intro, and a canvas behind it.
   The canvas is a field of document lines drifting upward in three depths. Every so often the
   highlighter catches one line: a yellow stroke is pulled across it and the line turns ink, the
   way the mark itself looks. It does not react to the pointer. Paused off screen and in hidden tabs; reduced motion
   draws one still frame. Pages without the hero are left alone. */
(() => {
const start = () => {
  const hero = document.querySelector(".qaechi-hero");
  if (!hero || hero.dataset.qaechiHero) return;
  hero.dataset.qaechiHero = "1";

  const root = document.documentElement;
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const INK = "#101418", SLATE = "74, 85, 98", HL = "255, 216, 77";

  // Full-bleed width without the scrollbar (100vw includes it on Windows).
  const setVw = () => root.style.setProperty("--qaechi-vw", root.clientWidth + "px");
  setVw();

  // ---- The mark, drawn in pieces (same shapes as assets/brand/qaechi-mark-dark.svg): three lines of
  // text, the highlighter (only it tilts), and Kkachi the magpie landing on its right end ----
  const img = hero.querySelector("img.qaechi-mark");
  if (img) {
    const wrap = document.createElement("div");
    wrap.className = "qaechi-mark-wrap";
    wrap.innerHTML =
      '<span class="qaechi-flare" aria-hidden="true"></span>' +
      '<svg viewBox="74 80 396 284" role="img" aria-label="qaechi">' +
      "<defs>" +
      '<clipPath id="qm-clip"><rect x="88" y="212" width="324" height="76" rx="14" transform="rotate(-2 250 250)"/></clipPath>' +
      '<linearGradient id="qm-shine-g" x1="0" x2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/>' +
      '<stop offset=".5" stop-color="#fff" stop-opacity=".65"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>' +
      '<linearGradient id="qm-kk" x1="1" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#2B4C7E"/><stop offset="1" stop-color="#2F8A86"/></linearGradient>' +
      '<filter id="qm-blur" x="-40%" y="-120%" width="180%" height="340%"><feGaussianBlur stdDeviation="14"/></filter>' +
      "</defs>" +
      '<rect class="qm-b1" x="110" y="152" width="140" height="36" rx="18" fill="#4A5562"/>' +
      '<g class="qm-bird"><g transform="translate(222 52) scale(0.62)"><path d="M176,182 L52,268 C38,278 48,298 64,290 L192,222 Z" fill="url(#qm-kk)"/></g></g>' +
      '<g class="qm-hl">' +
      '<rect class="qm-glow" x="88" y="212" width="324" height="76" rx="14" fill="#FFD84D" filter="url(#qm-blur)" transform="rotate(-2 250 250)"/>' +
      '<rect x="88" y="212" width="324" height="76" rx="14" fill="#FFD84D" transform="rotate(-2 250 250)"/>' +
      "</g>" +
      '<rect class="qm-b2" x="110" y="232" width="230" height="36" rx="18" fill="#101418"/>' +
      '<g clip-path="url(#qm-clip)"><rect class="qm-shine" x="-60" y="190" width="110" height="120" fill="url(#qm-shine-g)" transform="skewX(-20)"/></g>' +
      '<rect class="qm-b3" x="110" y="312" width="180" height="36" rx="18" fill="#4A5562"/>' +
      '<g class="qm-bird"><g transform="translate(222 52) scale(0.62)"><g stroke="#F3F0EA" stroke-width="8" stroke-linecap="round"><path d="M226,232 L222,252"/><path d="M252,230 L250,252"/></g><path d="M262,80 C292,60 332,72 338,102 L378,117 L336,130 C338,192 300,234 236,238 C202,240 172,226 158,204 C148,186 160,166 182,148 C204,128 232,104 248,90 C252,86 256,83 262,80 Z" fill="#F3F0EA"/><path d="M337,138 C336,200 298,236 236,238 C206,238 184,230 170,218 C232,216 300,194 337,138 Z" fill="#101418"/><path d="M200,148 C222,126 252,116 272,122 C262,144 236,160 196,168 C192,160 194,154 200,148 Z" fill="#101418"/><circle cx="314" cy="102" r="7" fill="#101418"/></g></g>' +
      "</svg>";
    img.replaceWith(wrap);
  }
  const markY = () => {
    const m = hero.querySelector(".qaechi-mark-wrap, .qaechi-mark");
    if (!m) return;
    const h = hero.getBoundingClientRect(), r = m.getBoundingClientRect();
    hero.style.setProperty("--qaechi-mark-y", ((r.top + r.height / 2 - h.top) / h.height) * 100 + "%");
  };
  markY();
  hero.classList.add("is-live");

  // ---- Canvas field ----
  const cv = document.createElement("canvas");
  cv.className = "qaechi-hero__field";
  cv.setAttribute("aria-hidden", "true");
  hero.prepend(cv);
  const ctx = cv.getContext("2d");
  if (!ctx) return;

  const TILT = -0.035;           // the field leans like the highlighter in the mark (-2 deg)
  const DEPTHS = [0.42, 0.68, 1]; // far, middle, near
  const FILL = 0.55, HOLD = 1.6, FADE = 1.0; // a catch: stroke drawn, held, faded (seconds)
  let W = 0, H = 0, dpr = 1, lines = [], span = 0, pad = 0;

  const rand = (a, b) => a + Math.random() * (b - a);
  const smooth = (a, b, x) => { const t = Math.min(1, Math.max(0, (x - a) / (b - a))); return t * t * (3 - 2 * t); };

  function build() {
    const r = hero.getBoundingClientRect();
    W = r.width; H = r.height;
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
    pad = Math.max(W, H) * 0.12;
    span = H + pad * 2;
    const scale = Math.min(1, Math.max(0.6, W / 1200));
    lines = [];
    for (const z of DEPTHS) {
      const gap = (26 + 22 * z) * scale;
      const slot = (300 + 260 * z) * scale;
      for (let y = 0; y < span; y += gap) {
        for (let x = -pad; x < W + pad; x += slot) {
          if (Math.random() > 0.46) continue;
          lines.push({ x: x + rand(0, slot * 0.45), y, w: rand(70, 330) * z * scale, h: Math.max(3, 11 * z * scale), z, c: -1 });
        }
      }
    }
    lines.sort((a, b) => a.z - b.z);
    markY();
  }

  // Lines fade out around the text so it stays readable.
  const clear = (x, y) => {
    const dx = (x - W / 2) / Math.min(W * 0.36, 470), dy = (y - H * 0.48) / (H * 0.4);
    return 0.12 + 0.88 * smooth(0.6, 1.25, Math.hypot(dx, dy));
  };

  let t = 0, nextCatch = 0.9, scrollOff = 0;
  const posY = (l) => {
    const raw = l.y - (t * 9 + scrollOff * 0.35) * l.z;
    return (((raw % span) + span) % span) - pad;
  };
  const catchLine = (l) => { if (l.c < 0 || t - l.c > FILL + HOLD + FADE) l.c = t; };

  function frame() {
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    ctx.save();
    ctx.translate(W / 2, H / 2); ctx.rotate(TILT); ctx.translate(-W / 2, -H / 2);

    const show = reduce ? 1 : smooth(0, 1.8, t);

    const visible = [];
    for (const l of lines) {
      const y = posY(l);
      if (y < -40 || y > H + 40) continue;
      const x = l.x, a = (0.1 + 0.3 * l.z) * clear(x + l.w / 2, y) * show;
      if (l.z > 0.6 && clear(x + l.w / 2, y) > 0.75 && y > 20 && y < H - 20) visible.push(l);

      // highlighter catch
      let ink = 0;
      if (l.c >= 0) {
        const age = t - l.c;
        if (age > FILL + HOLD + FADE) l.c = -1;
        else {
          const grow = reduce ? 1 : Math.min(1, age / FILL);
          const ease = 1 - Math.pow(1 - grow, 3);
          const fade = age > FILL + HOLD ? 1 - (age - FILL - HOLD) / FADE : 1;
          ink = fade * smooth(0.25, 0.9, grow);
          const ph = l.h * 1.25, pw = l.h * 0.9;
          ctx.save();
          ctx.globalAlpha = fade * 0.95 * show;
          ctx.shadowColor = `rgba(${HL}, .75)`;
          ctx.shadowBlur = 22 * l.z;
          ctx.fillStyle = `rgb(${HL})`;
          roundRect(x - pw, y - ph, (l.w + pw * 2) * ease, l.h + ph * 2, l.h * 0.55);
          ctx.restore();
        }
      }
      ctx.globalAlpha = 1;
      ctx.fillStyle = ink > 0 ? mix(a, ink) : `rgba(${SLATE}, ${a})`;
      roundRect(x, y, l.w, l.h, l.h / 2);
    }

    ctx.restore();

    // the highlighter's own rhythm
    if (!reduce && t > nextCatch && visible.length) {
      catchLine(visible[(Math.random() * visible.length) | 0]);
      nextCatch = t + rand(0.45, 1.1);
    }
    return visible;
  }

  // slate -> ink as the stroke covers the line
  function mix(a, k) {
    const s = [74, 85, 98], i = [16, 20, 24];
    const c = s.map((v, n) => Math.round(v + (i[n] - v) * k));
    return `rgba(${c.join(",")}, ${a + (1 - a) * k})`;
  }
  function roundRect(x, y, w, h, r) {
    if (w <= 0) return;
    r = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
    ctx.fill();
  }

  build();

  if (reduce) { // one still frame with a few lines already caught
    t = 0;
    const v = frame();
    for (let n = 0; n < 4 && v.length; n++) v.splice((Math.random() * v.length) | 0, 1)[0].c = -FILL - 0.2;
    t = 0.0001; frame();
    new ResizeObserver(() => { setVw(); build(); frame(); }).observe(hero);
    return;
  }

  let running = false, onScreen = true, last = 0, raf = 0;
  const loop = (now) => {
    const dt = Math.min(0.05, (now - last) / 1000 || 0);
    last = now; t += dt;
    scrollOff = window.scrollY;
    frame();
    raf = requestAnimationFrame(loop);
  };
  const sync = () => {
    const go = onScreen && !document.hidden;
    if (go && !running) { running = true; last = performance.now(); raf = requestAnimationFrame(loop); }
    else if (!go && running) { running = false; cancelAnimationFrame(raf); }
  };
  new IntersectionObserver(([e]) => { onScreen = e.isIntersecting; sync(); }).observe(hero);
  document.addEventListener("visibilitychange", sync);

  // Rebuild on width changes (and big height changes); a phone toolbar folding should not reshuffle.
  let lw = 0, lh = 0, timer = 0;
  new ResizeObserver(() => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      setVw();
      const r = hero.getBoundingClientRect();
      if (r.width !== lw || Math.abs(r.height - lh) > 120) { lw = r.width; lh = r.height; build(); }
      markY();
    }, 120);
  }).observe(hero);
  sync();
};
if (typeof document$ !== "undefined") document$.subscribe(start);
else start();
})();
