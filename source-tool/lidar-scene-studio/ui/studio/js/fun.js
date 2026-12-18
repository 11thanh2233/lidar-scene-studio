/* fun.js: playful effects, all off with Settings > Interface or prefers-reduced-motion. Nothing here changes data.
   reach(button): when the pointer comes near, the button grows sketchy strands that end in a glove reaching for it.
   hoop(): a hoop with a counter for the download dialog; a part that finishes downloading is tossed into it, +1.
   pulse / burst / weatherFx / stamp / sweep: point-cloud particles on a canvas over the page or the 3D stage.
   radar(): a full-screen LiDAR sweep that scans a word out of points (logo clicked 5 times, the palette, or idle 5 minutes).
   themeFlip / slider / shine: the theme switch spreads from the click, the mode underline slides, "Saved" glints.
   watchBadges(): the numbered badges over inserted objects pop green when the checks pass, shake red when they fail,
   and an AI proposal beams in from a ring of points. dissolve / rewind / whoosh / comet: delete, undo, frame step, AI prompt.
   Achievements count what the user really did (localStorage); game() is a 30-second catch-the-points mini-game.
   CSS-only effects (error toast glitch, logo radar, the car on the batch progress) key off html[data-fun]. */
import { el, t, store, dialog, btn, toast, LOCALE } from "./ui.js";

const NS = "http://www.w3.org/2000/svg";
const still = matchMedia("(prefers-reduced-motion: reduce)");
export const funOn = () => store.get("studio.fun", "on") !== "off";
export const setFun = (on) => { store.set("studio.fun", on ? "on" : "off"); document.documentElement.toggleAttribute("data-fun", live()); };
const live = () => funOn() && !still.matches;
const svg = (tag, attrs = {}) => { const n = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); return n; };

/* A white cartoon glove pointing along +x, drawn around (0,0) = fingertip. */
const GLOVE = "M-4 -4.5h-7a3.5 3.5 0 0 0-3.5 3.5v6a3.5 3.5 0 0 0 3.5 3.5h7a3 3 0 0 0 3-3v-1.5M-4 -4.5l0-1.5h3.5M-4 -4.5h3.5a2.25 2.25 0 0 1 0 4.5h-1M-4.5 0h4a2.2 2.2 0 0 1 0 4.4h-1.5M-12 -4.5l-3 -1.5M-12 8l-3 1.5";

export function reach(button) {
  const STRANDS = 5, RANGE = 150;
  let full = 0;   // when the glove last reached all the way: a click soon after is a high five
  const layer = svg("svg", { class: "reach", "aria-hidden": "true" });
  const paths = Array.from({ length: STRANDS }, () => layer.appendChild(svg("path", { class: "strand" })));
  const glove = layer.appendChild(svg("g", { class: "glove" }));
  glove.append(svg("path", { d: GLOVE }));
  document.body.append(layer);
  let px = -1e4, py = -1e4, grow = 0, raf = 0, last = 0;

  function frame(now) {
    const dt = Math.min(50, now - (last || now)); last = now;
    const r = button.getBoundingClientRect();
    const ax = Math.max(r.left, Math.min(px, r.right)), ay = Math.max(r.top, Math.min(py, r.bottom));   // nearest point of the button
    const d = Math.hypot(px - ax, py - ay);
    const want = live() && r.width && d > 6 && d < RANGE && !document.querySelector("dialog[open], .menu:popover-open") ? 1 : 0;
    grow += (want - grow) * Math.min(1, dt / 90);
    if (grow < 0.02 && !want) { layer.style.display = "none"; raf = 0; last = 0; return; }
    layer.style.display = "";
    const k = grow * Math.max(0, d - 4) / d || 0, hx = ax + (px - ax) * k, hy = ay + (py - ay) * k, ang = Math.atan2(py - ay, px - ax);
    const nx = -Math.sin(ang), ny = Math.cos(ang), s = now / 1000;
    paths.forEach((p, i) => {
      const off = (i - (STRANDS - 1) / 2) * 3.2, wob = (j) => Math.sin(s * (5 + i) + i * 1.7 + j) * (3 + d * 0.04);
      const x0 = ax + nx * off, y0 = ay + ny * off;
      const c1x = x0 + (hx - x0) * 0.33 + nx * wob(0), c1y = y0 + (hy - y0) * 0.33 + ny * wob(0);
      const c2x = x0 + (hx - x0) * 0.66 + nx * wob(2), c2y = y0 + (hy - y0) * 0.66 + ny * wob(2);
      p.setAttribute("d", `M${x0} ${y0}C${c1x} ${c1y} ${c2x} ${c2y} ${hx - Math.cos(ang) * 12 + nx * off * 0.5} ${hy - Math.sin(ang) * 12 + ny * off * 0.5}`);
    });
    glove.setAttribute("transform", `translate(${hx} ${hy}) rotate(${ang * 180 / Math.PI}) scale(${0.6 + 0.4 * grow})`);
    if (grow > 0.8) full = now;
    raf = requestAnimationFrame(frame);
  }
  button.addEventListener("pointerdown", () => { if (live() && performance.now() - full < 900) { const c = center(button); if (c) burst(c[0], c[1], 90); unlock("highfive"); } });
  addEventListener("pointermove", (e) => { if (e.pointerType !== "mouse") return; px = e.clientX; py = e.clientY; if (!raf && live()) raf = requestAnimationFrame(frame); }, { passive: true });
  document.addEventListener("pointerleave", () => { px = py = -1e4; });
}

/* Hoop for the download dialog. update(n, total, newly): newly = [[key, name]] that became installed since the last poll. */
export function hoop() {
  const art = svg("svg", { viewBox: "0 0 96 64", width: 96, height: 64, "aria-hidden": "true" });
  art.append(svg("rect", { class: "board", x: 22, y: 2, width: 52, height: 30, rx: 2 }), svg("rect", { class: "board", x: 37, y: 13, width: 22, height: 15 }),
    svg("path", { class: "net", d: "M30 32l5 28M38 32l3 28M48 32v28M58 32l-3 28M66 32l-5 28M32 42h32M34 51h28" }), svg("ellipse", { class: "rim", cx: 48, cy: 32, rx: 19, ry: 3.5 }));
  const count = el("b", { class: "num" }), plus = el("span", { class: "plus", text: "+1", "aria-hidden": "true" });
  const box = el("div", { class: "hoop" }, art, plus, el("span", { role: "status" }, t("Đã có ", "Installed: "), count));
  let shown = 0;
  const set = (n, total) => { shown = n; count.textContent = `${n}/${total}`; };
  return Object.assign(box, {
    update(n, total, newly) {
      if (!count.textContent || !newly?.length || !live()) return set(n, total);
      newly.forEach(([k, name], i) => setTimeout(() => toss(k, name, () => { set(Math.min(n, shown + 1), total); plus.animate([{ opacity: 0, transform: "translateY(4px)" }, { opacity: 1, offset: 0.2 }, { opacity: 0, transform: "translateY(-14px)" }], { duration: 900, easing: "ease-out" }); }), i * 500));
    },
  });

  function toss(k, name, landed) {
    const dlg = box.closest("dialog"), row = dlg?.querySelector(`.part[data-k="${k}"]`);
    if (!dlg || !row) return landed();
    const o = dlg.getBoundingClientRect(), a = row.getBoundingClientRect(), rim = art.getBoundingClientRect();
    const x0 = a.left - o.left + 12, y0 = a.top - o.top + a.height / 2, x1 = rim.left - o.left + rim.width / 2, y1 = rim.top - o.top + rim.height * 0.4;
    const peak = Math.min(y0, y1) - 70, at = (u) => [x0 + (x1 - x0) * u, (1 - u) * (1 - u) * y0 + 2 * u * (1 - u) * peak + u * u * y1];   // quadratic arc over the top
    const chip = el("span", { class: "toss", text: name });
    dlg.append(chip);
    const N = 16, frames = Array.from({ length: N + 1 }, (_, i) => { const [x, y] = at(i / N); return { transform: `translate(${x}px, ${y}px) translate(-50%, -50%) rotate(${i * 22}deg) scale(${1 - 0.45 * i / N})` }; });
    for (let i = 1; i < 10; i++) {   // dotted trail, like a thrown ball
      const [x, y] = at(i / 10), dot = el("i", { class: "trail", style: `transform:translate(${x}px,${y}px)` });
      dlg.append(dot);
      dot.animate([{ opacity: 0 }, { opacity: 0.8, offset: 0.1 }, { opacity: 0 }], { duration: 1100, delay: i * 70 }).finished.then(() => dot.remove(), () => dot.remove());
    }
    chip.animate(frames, { duration: 900, easing: "cubic-bezier(.3,.1,.5,1)", fill: "forwards" }).finished.then(() => {
      chip.animate([{ opacity: 1 }, { opacity: 0, transform: frames[N].transform + " translateY(20px)" }], { duration: 250, fill: "forwards" }).finished.then(() => chip.remove());
      art.querySelector(".net").animate([{ transform: "scaleY(1)" }, { transform: "scaleY(1.15)" }, { transform: "scaleY(1)" }], { duration: 300 });
      landed();
    }, () => { chip.remove(); landed(); });
  }
}

/* ---- particles: one canvas per host (the page, or the 3D stage), drawn only while something moves */
const TAU = Math.PI * 2, rnd = (a, b) => a + Math.random() * (b - a);
const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const light = () => document.documentElement.dataset.mode === "light";
function system(host) {
  const page = host === document.body, c = el("canvas", { class: page ? "fx fx-page" : "fx", "aria-hidden": "true" }), g = c.getContext("2d");
  let list = [], queue = [], raf = 0, last = 0, w = 0, h = 0;
  function fit() {
    const r = page ? { width: innerWidth, height: innerHeight } : host.getBoundingClientRect(), d = devicePixelRatio || 1;
    if (r.width === w && r.height === h && c.isConnected) return;
    w = r.width; h = r.height; c.width = w * d; c.height = h * d; g.setTransform(d, 0, 0, d, 0, 0);
  }
  function tick(now) {
    const dt = Math.min(0.05, (now - (last || now)) / 1000); last = now;
    g.clearRect(0, 0, w, h);
    list = list.filter((p) => { p.age += dt; if (p.age < 0) return true; if (p.age > p.life) return false; return (p.draw || dot)(g, p, dt, sys) !== false; });
    list.push(...queue); queue = []; g.globalAlpha = 1;
    if (list.length) raf = requestAnimationFrame(tick); else { raf = 0; last = 0; c.remove(); }
  }
  const sys = {
    get w() { return w; }, get h() { return h; },
    add(ps) { if (!c.isConnected) host.append(c); fit(); (raf ? queue : list).push(...ps.map((p) => ({ age: 0, ...p }))); if (!raf) raf = requestAnimationFrame(tick); },
    local(x, y) { const r = page ? { left: 0, top: 0 } : host.getBoundingClientRect(); return [x - r.left, y - r.top]; },
  };
  return sys;
}
function dot(g, p, dt) {
  const k = p.drag ?? 0.98;
  p.vx = (p.vx || 0) * k; p.vy = (p.vy || 0) * k + (p.grav || 0) * dt;
  p.x += p.vx * dt; p.y += p.vy * dt;
  const f = p.age / p.life;
  g.globalAlpha = (p.a ?? 1) * (1 - f * f) * (p.flicker ? 0.55 + 0.45 * Math.sin(p.age * 38 + p.x) : 1);
  g.fillStyle = p.color; g.fillRect(p.x - p.s / 2, p.y - p.s / 2, p.s, p.s);
}
function ring(g, p) {   // a ring of scan points: dotted ellipse that opens out
  const f = p.age / p.life, e = 1 - (1 - f) ** 3, r = p.r0 + (p.r - p.r0) * e;
  g.globalAlpha = (1 - f) * (p.a ?? 1); g.strokeStyle = p.color; g.lineWidth = p.lw ?? 2; g.lineCap = "round";
  g.setLineDash(p.dash || [0.1, 6]); g.beginPath(); g.ellipse(p.x, p.y, r, r * (p.flat ?? 1), 0, 0, TAU); g.stroke(); g.setLineDash([]);
}
let pageFx;
const fx = () => (pageFx ||= system(document.body));
let lastX = innerWidth / 2, lastY = innerHeight / 2;

/* Place an object: three LiDAR rings open on the road under the pointer and a spray of points settles. */
export function pulse(x = lastX, y = lastY) {
  if (!live()) return;
  const acc = css("--color-accent"), hi = css("--point-hi");
  fx().add([
    ...[0, 1, 2].map((i) => ({ draw: ring, x, y, r0: 4, r: 56 + i * 30, flat: 0.42, life: 0.95, age: -i * 0.12, color: i ? hi : acc, lw: i ? 1.8 : 2.6 })),
    ...Array.from({ length: 26 }, (_, i) => { const a = (i / 26) * TAU; return { x, y, vx: Math.cos(a) * rnd(90, 170), vy: Math.sin(a) * rnd(90, 170) * 0.42 - 30, grav: 120, drag: 0.92, s: 2, life: rnd(0.5, 0.8), color: i % 3 ? hi : acc }; }),
  ]);
}

/* Celebration: a cloud of points bursts, falls and twinkles, with two wide scan rings. */
export function burst(x = innerWidth / 2, y = innerHeight / 2, n = 200, cols = [css("--color-accent"), css("--color-accent-hi"), css("--point-hi"), css("--point-mid")]) {
  if (!live()) return;
  fx().add([
    ...[0, 1].map((i) => ({ draw: ring, x, y, r0: 10, r: 170 + i * 110, flat: 0.5, life: 1.1, age: -i * 0.15, color: cols[i * 2], lw: 2.2 })),
    ...Array.from({ length: n }, () => { const a = rnd(0, TAU), v = rnd(120, 520); return { x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v * 0.8 - 190, grav: 560, drag: 0.982, s: rnd(1.6, 3.6), life: rnd(1.1, 2.1), color: cols[(Math.random() * 4) | 0], flicker: Math.random() < 0.4 }; }),
  ]);
}
export function burstFrom(node, n) { const r = node?.getBoundingClientRect(); if (r?.width) burst(r.left + r.width / 2, r.top + r.height / 2, n); else burst(undefined, undefined, n); }

/* Weather changed: the stage shows it for a moment. Rain streaks and splashes, fog banks drift, a sensor fault glitches, dropout fades points. */
const stageFx = new WeakMap();
export function weatherFx(model, stage = document.getElementById("stage")) {
  if (!live() || !stage) return;
  if (model === "none") return sweep(stage);
  const sys = stageFx.get(stage) || stageFx.set(stage, system(stage)).get(stage);
  sys.add([]);   // size the canvas first
  const { w, h } = sys, hi = css("--point-hi"), mid = css("--point-mid"), acc = css("--color-accent"), bad = css("--color-error");
  if (model === "rain") sys.add(Array.from({ length: 190 }, () => ({ x: rnd(0, w * 1.15), y: rnd(-h * 0.7, 0), vx: -170, vy: rnd(1100, 1600), life: 2, age: -rnd(0, 0.9), floor: h * rnd(0.5, 1),
    draw(g, p, dt, s) {
      p.x += p.vx * dt; p.y += p.vy * dt;
      if (p.y > p.floor) { s.add(Array.from({ length: 3 }, () => ({ x: p.x, y: p.floor, vx: rnd(-60, 60), vy: rnd(-120, -40), grav: 500, s: 1.6, life: 0.35, color: hi, a: 0.8 }))); return false; }
      g.globalAlpha = 0.7; g.strokeStyle = hi; g.lineWidth = 1.2; g.beginPath(); g.moveTo(p.x, p.y); g.lineTo(p.x - p.vx * 0.016, p.y - p.vy * 0.016); g.stroke();
    } })));
  else if (model === "fog") { const c = light() ? css("--color-paper") : hi; sys.add(Array.from({ length: 18 }, () => ({ x: rnd(-0.2, 1) * w, y: h * rnd(0.15, 0.95), r: rnd(90, 230), vx: rnd(25, 70), life: 2.6, age: -rnd(0, 0.5),
    draw(g, p, dt) { p.x += p.vx * dt; const gr = g.createRadialGradient(p.x, p.y, 0, p.x, p.y, p.r); gr.addColorStop(0, c); gr.addColorStop(1, "transparent"); g.globalAlpha = Math.sin(Math.PI * p.age / p.life) * 0.3; g.fillStyle = gr; g.fillRect(p.x - p.r, p.y - p.r, p.r * 2, p.r * 2); } }))); }
  else if (model === "sensor") sys.add([
    ...Array.from({ length: 14 }, (_, i) => ({ y: rnd(0, h), hh: rnd(2, 16), life: 0.8, age: -rnd(0, 0.35), color: i % 2 ? bad : acc,
      draw(g, p) { if (Math.random() < 0.45) return; g.globalAlpha = 0.28; g.fillStyle = p.color; g.fillRect(rnd(-30, 30), p.y + rnd(-3, 3), w, p.hh); } })),
    ...[0, 1, 2].map((i) => ({ draw: ring, x: w / 2, y: h / 2, r0: 40 + i * 50, r: 46 + i * 50, flat: 0.45, life: 0.9, age: -i * 0.1, color: bad, lw: 2.4 }))]);
  else if (model === "naive") { const ps = []; for (let y = 12; y < h; y += 18) for (let x = 12; x < w; x += 18) ps.push({ x, y, s: 2, drag: 1, life: rnd(0.15, 1.1), color: mid, a: 0.75 }); sys.add(ps); }
}

/* A bright scan line crosses a block once (keep every AI proposal, clear weather). */
export function sweep(host) {
  if (!live() || !host) return;
  const line = el("i", { class: "fx-sweep", "aria-hidden": "true" });
  host.append(line);
  line.animate([{ transform: "translateX(-30%)", opacity: 0 }, { opacity: 1, offset: 0.15 }, { opacity: 1, offset: 0.8 }, { transform: "translateX(130%)", opacity: 0 }], { duration: 950, easing: "cubic-bezier(.4,0,.2,1)" }).finished.then(() => line.remove(), () => line.remove());
}

/* Review verdict: a rubber stamp lands on the stage, with a puff of points where it hits. */
export function stamp(kind, label, host = document.getElementById("stage")) {
  if (!live() || !host) return;
  const s = el("div", { class: "stamp", dataset: { kind }, text: label, "aria-hidden": "true" });
  host.append(s);
  const rot = kind === "ok" ? -9 : kind === "bad" ? 7 : -3;
  s.animate([{ transform: `translate(-50%,-50%) rotate(${rot}deg) scale(2.4)`, opacity: 0 }, { transform: `translate(-50%,-50%) rotate(${rot}deg) scale(.94)`, opacity: 1, offset: 0.28 },
    { transform: `translate(-50%,-50%) rotate(${rot}deg) scale(1)`, opacity: 1, offset: 0.38 }, { opacity: 1, offset: 0.78 }, { transform: `translate(-50%,-50%) rotate(${rot}deg) scale(1.04)`, opacity: 0 }],
  { duration: 1250, easing: "cubic-bezier(.2,.8,.2,1)" }).finished.then(() => s.remove(), () => s.remove());
  setTimeout(() => {
    const r = s.getBoundingClientRect(), c = css(kind === "bad" ? "--color-error" : kind === "ok" ? "--color-accent" : "--point-hi");
    fx().add(Array.from({ length: 34 }, () => { const a = rnd(0, TAU); return { x: r.left + r.width / 2 + Math.cos(a) * r.width * 0.45, y: r.top + r.height / 2 + Math.sin(a) * r.height * 0.6, vx: Math.cos(a) * rnd(60, 200), vy: Math.sin(a) * rnd(40, 140), drag: 0.9, s: 2, life: rnd(0.4, 0.7), color: c }; }));
  }, 330);
}

/* The light/dark switch spreads as a circle from the last click (View Transitions where the browser has them). */
export function themeFlip(apply) {
  if (!live() || !document.startViewTransition) return apply();
  const x = lastX, y = lastY, r = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
  document.startViewTransition(apply).ready.then(() => document.documentElement.animate({ clipPath: [`circle(0px at ${x}px ${y}px)`, `circle(${r}px at ${x}px ${y}px)`] },
    { duration: 700, easing: "cubic-bezier(.65,0,.25,1)", pseudoElement: "::view-transition-new(root)" }), () => {});
}

/* Mode switch: the accent underline slides to the chosen mode instead of jumping. Returns the function to call on each change. */
export function slider(nav) {
  const ink = el("i", { class: "seg-ink", "aria-hidden": "true" });
  nav.classList.add("has-ink"); nav.append(ink);
  return () => { const b = nav.querySelector("[aria-current=page]"); ink.style.opacity = b ? 1 : 0; if (b) { ink.style.translate = `${b.offsetLeft}px 0`; ink.style.width = `${b.offsetWidth}px`; } };
}

/* "Saved": a glint runs across the word. */
export function shine(node) { if (!live()) return; node.classList.remove("fx-shine"); void node.offsetWidth; node.classList.add("fx-shine"); }

/* Full-screen LiDAR sweep: a beam turns around the sensor, ground rings and the hidden word light up as it passes,
   then the word breaks into points. loop: keeps turning until the user moves (the idle screen). */
export function radar({ text = "LABELKING", loop = false } = {}) {
  if (!live() || document.querySelector("canvas.radar")) return;
  if (!loop) unlock("radar");
  const W = innerWidth, H = innerHeight, X = W / 2, Y = H / 2, R = Math.hypot(W, H) / 2, d = devicePixelRatio || 1;
  const c = el("canvas", { class: "radar", "aria-hidden": "true" }), g = c.getContext("2d");
  c.width = W * d; c.height = H * d; g.scale(d, d); document.body.append(c);
  const acc = css("--color-accent"), hi = css("--point-hi"), paper = css("--color-paper");
  const P = (x, y, word) => ({ x, y, word, a: (Math.atan2(y - Y, x - X) + TAU) % TAU, lit: 0 });
  const o = new OffscreenCanvas(W, H).getContext("2d"), fs = Math.min(W / (text.length * 0.82), 170);
  o.font = `800 ${fs}px ${getComputedStyle(document.body).fontFamily}`; o.textAlign = "center"; o.textBaseline = "middle"; o.fillText(text, X, Y);
  const img = o.getImageData(0, 0, W, H).data, word = [], ground = [];
  for (let y = 0; y < H; y += 4) for (let x = (y / 4) % 2 ? 2 : 0; x < W; x += 4) if (img[(y * W + x) * 4 + 3] > 120) word.push(P(x, y, true));
  for (let r = 60; r < R * 1.4; r *= 1.2) for (let i = 0, n = Math.floor(r / 3); i < n; i++) { const a = (i / n) * TAU; ground.push(P(X + Math.cos(a) * r + rnd(-1, 1), Y + Math.sin(a) * r * 0.5, false)); }
  for (let k = 0; k < 9; k++) { const cx = rnd(0.1, 0.9) * W, cy = rnd(0.15, 0.85) * H; if (Math.abs(cy - Y) < fs * 0.7) continue; for (let i = 0; i < 60; i++) ground.push(P(cx + rnd(-26, 26), cy + rnd(-10, 10), false)); }   // a few "objects" on the road
  const TURN = 1.6, END = loop ? Infinity : TURN * 2.4;
  let t0 = 0, last = 0, prev = null, raf = 0, done = false;
  function frame(now) {
    t0 ||= now; const t = (now - t0) / 1000, dt = Math.min(0.05, t - last); last = t;
    if (t > END) return finish();
    const ang = (t / TURN) * TAU - Math.PI / 2, from = prev ?? ang, swept = ang - from; prev = ang;
    const fade = Math.min(1, t / 0.35), a0 = ((from % TAU) + TAU) % TAU;
    g.clearRect(0, 0, W, H);
    g.globalAlpha = 0.92 * fade; g.fillStyle = paper; g.fillRect(0, 0, W, H);
    const cg = g.createConicGradient(ang - 1.1, X, Y); cg.addColorStop(0, "transparent"); cg.addColorStop(1.1 / TAU, acc); cg.addColorStop(1.1 / TAU + 0.001, "transparent");
    g.globalAlpha = 0.22 * fade; g.fillStyle = cg; g.fillRect(0, 0, W, H);
    g.globalAlpha = 0.85 * fade; g.strokeStyle = acc; g.lineWidth = 1.5; g.beginPath(); g.moveTo(X, Y); g.lineTo(X + Math.cos(ang) * R * 1.5, Y + Math.sin(ang) * R * 1.5); g.stroke();
    for (const [list, col, size, decay] of [[ground, hi, 1.7, 1.4], [word, acc, 2.4, loop ? 0.45 : 0.12]]) {
      g.fillStyle = col;
      for (const p of list) {
        if (swept > 0 && (p.a - a0 + TAU) % TAU <= swept) p.lit = 1;
        p.lit *= Math.exp(-dt * decay);
        if (p.lit < 0.03) continue;
        g.globalAlpha = p.lit * fade; g.fillRect(p.x - size / 2, p.y - size / 2, size, size);
      }
    }
    g.globalAlpha = fade; g.fillStyle = acc; g.beginPath(); g.arc(X, Y, 4 + Math.sin(t * 8), 0, TAU); g.fill();   // the sensor
    raf = requestAnimationFrame(frame);
  }
  function finish() {
    if (done) return; done = true; cancelAnimationFrame(raf);
    ["pointermove", "pointerdown", "keydown", "wheel"].forEach((e) => removeEventListener(e, finish, true));
    fx().add(word.filter((p) => p.lit > 0.1 && Math.random() < 0.6).map((p) => ({ x: p.x, y: p.y, vx: (p.x - X) * rnd(0.6, 1.8), vy: (p.y - Y) * rnd(0.6, 1.8) - rnd(40, 160), grav: 420, drag: 0.97, s: 2.2, life: rnd(0.7, 1.3), color: acc })));
    c.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 380 }).finished.then(() => c.remove());
  }
  setTimeout(() => ["pointermove", "pointerdown", "keydown", "wheel"].forEach((e) => addEventListener(e, finish, { capture: true, once: true })), 600);   // the click that started it does not end it
  raf = requestAnimationFrame(frame);
}

/* Once at boot: html[data-fun] for the CSS effects, the last click for pulse and themeFlip, 5 clicks on the logo, the idle screen. */
/* The tool's own pointer, drawn as an element: the desktop window (WebView2) does not show CSS url() cursors, and the
   system arrow differs per machine (size, scaling) and turns into a hand over buttons, so the glove of reach() missed it.
   It takes over only where the page would show the plain arrow or the hand; text fields, the 3D tools (crosshair, grab)
   and resize handles keep the system cursor. It sits in the top layer (a manual popover), raised above any dialog the
   pointer enters. Fast moves leave a short trail of points; shaking the mouse makes it big for a moment. */
const ARROW = "M2 2v17l4.6-4.2 3.1 6.8 3.1-1.4-3-6.7 6.3-.3z";
const TYPED = "input:not([type=button],[type=checkbox],[type=radio],[type=range],[type=submit],[type=color],[type=file]), textarea, [contenteditable]:not([contenteditable=false])";
function pointer() {
  const root = document.documentElement, natural = new WeakMap();
  const cur = el("div", { class: "cursor", popover: "manual", "aria-hidden": "true" });
  const art = svg("svg", { viewBox: "0 0 24 24", width: 24, height: 24 }); art.append(svg("path", { d: ARROW })); cur.append(art);
  document.body.append(cur); cur.showPopover?.();
  let layer = null, px = 0, py = 0, pt = 0, flips = [], dir = 0, big = 0;
  const off = () => { cur.dataset.on = "false"; };
  addEventListener("pointermove", (e) => {
    if (e.pointerType !== "mouse") return off();
    if (!funOn()) { root.removeAttribute("data-cur"); return off(); }
    root.setAttribute("data-cur", "");
    const el0 = e.target, top = el0.closest?.("dialog[open], :popover-open:not(.cursor)") || null;
    if (top !== layer) { layer = top; cur.hidePopover?.(); cur.showPopover?.(); }   // back on top of whatever the pointer is over
    if (el0.closest?.(".game")) return off();   // the game hides the pointer on purpose
    const c = getComputedStyle(el0).cursor;
    let kind;
    if ((c === "auto" || c === "default" || c === "pointer") && !el0.closest?.(TYPED)) {
      const mark = el0.tagName === "CANVAS" ? el0.parentElement : el0;   // a canvas keeps its own crosshair / grab: mark its box instead
      natural.set(mark, c); mark.setAttribute("data-nc", ""); kind = c;
    } else if (c === "none") {   // marked here, or inherited from a marked box (text inside a button, a heading in a panel)
      const m = el0.closest?.("[data-nc]"); if (!m) return off(); kind = natural.get(m);
    } else return off();
    cur.dataset.on = "true"; cur.dataset.kind = kind === "pointer" ? "pt" : "";
    cur.style.translate = `${e.clientX - 2}px ${e.clientY - 2}px`;
    const now = performance.now(), dt = Math.max(1, now - pt), dx = e.clientX - px, v = Math.hypot(dx, e.clientY - py) / dt;
    if (Math.abs(dx) > 6 && Math.sign(dx) !== dir) { dir = Math.sign(dx); flips = [...flips.filter((x) => now - x < 700), now]; }
    if (flips.length >= 6 && now > big) { flips = []; big = now + 1400; cur.dataset.big = "true"; setTimeout(() => delete cur.dataset.big, 1400); unlock("shake"); }
    if (live() && v > 1.6 && pt) fx().add([{ x: e.clientX + 2, y: e.clientY + 2, vx: -dx * 2, vy: rnd(-20, 20), drag: 0.9, s: rnd(1.4, 2.4), life: rnd(0.25, 0.45), color: css(v > 3 ? "--color-accent" : "--point-mid") }]);
    px = e.clientX; py = e.clientY; pt = now;
  }, { passive: true });
  addEventListener("pointerdown", (e) => { if (e.pointerType === "mouse") cur.dataset.down = "true"; }, { capture: true, passive: true });
  addEventListener("pointerup", () => delete cur.dataset.down, { capture: true, passive: true });
  document.addEventListener("pointerout", (e) => { if (!e.relatedTarget) off(); });
  addEventListener("blur", off);
}

/* Full-screen rain of points that bounce on the bottom edge (the secret code, a diamond badge). */
export function downpour(cols = [css("--color-accent"), css("--point-hi"), css("--point-mid")]) {
  if (!live()) return;
  const H = innerHeight;
  fx().add(Array.from({ length: 520 }, () => ({ draw: bounce, x: rnd(0, innerWidth), y: rnd(-H, -10), vx: rnd(-30, 30), vy: rnd(150, 380), floor: H - rnd(2, 46), s: rnd(1.6, 3.4), life: rnd(3, 4.4), color: cols[(Math.random() * cols.length) | 0] })));
}
function bounce(g, p, dt) {
  p.vy += 900 * dt; p.x += p.vx * dt; p.y += p.vy * dt;
  if (p.y > p.floor) { p.y = p.floor; p.vy *= -0.42; p.vx *= 0.7; }
  const f = p.age / p.life; g.globalAlpha = f > 0.75 ? (1 - f) / 0.25 : 1;
  g.fillStyle = p.color; g.fillRect(p.x - p.s / 2, p.y - p.s / 2, p.s, p.s);
}

/* Habits: distinct days, the longest run of days in a row, active minutes, night owl, early bird, weekend. */
function habits() {
  const now = new Date(), day = now.toLocaleDateString("sv"), s = stats();
  if (s.lastDay !== day) { s.run = s.lastDay === new Date(now - 864e5).toLocaleDateString("sv") ? (s.run || 1) + 1 : 1; s.lastDay = day; keep(s); }
  setTimeout(() => {
    tally("day", day, "set"); tally("streak", s.run, "max");
    const h = now.getHours(); if (h >= 23 || h < 4) unlock("night"); if (h >= 4 && h < 6) unlock("early"); if (now.getDay() % 6 === 0) unlock("weekend");
  }, 4000);
  let active = performance.now();
  for (const e of ["pointermove", "keydown", "wheel"]) addEventListener(e, () => { active = performance.now(); }, { capture: true, passive: true });
  setInterval(() => { if (document.visibilityState === "visible" && performance.now() - active < 120e3) tally("minutes"); }, 60e3);
}

/* Keys typed outside a text box: the secret code rains points; typing the team name runs the radar. */
function secrets() {
  const CODE = ["ArrowUp", "ArrowUp", "ArrowDown", "ArrowDown", "ArrowLeft", "ArrowRight", "ArrowLeft", "ArrowRight", "b", "a"];
  let keys = [], word = "";
  addEventListener("keydown", (e) => {
    if (e.target.closest?.(TYPED) || e.ctrlKey || e.metaKey || e.altKey) return;
    keys = [...keys, e.key.length === 1 ? e.key.toLowerCase() : e.key].slice(-CODE.length);
    if (keys.join() === CODE.join()) { keys = []; downpour(); unlock("konami"); }
    word = (word + (e.key.length === 1 ? e.key.toLowerCase() : " ")).slice(-9);
    if (word === "labelking") { word = ""; radar(); unlock("word"); }
  }, { capture: true });
}

export function initFun(logo) {
  document.documentElement.toggleAttribute("data-fun", live());
  pointer(); habits(); secrets();
  still.addEventListener?.("change", () => document.documentElement.toggleAttribute("data-fun", live()));
  let idle = performance.now(), taps = [];
  addEventListener("pointerdown", (e) => { lastX = e.clientX; lastY = e.clientY; }, { capture: true, passive: true });
  for (const e of ["pointermove", "pointerdown", "keydown", "wheel"]) addEventListener(e, () => { idle = performance.now(); }, { capture: true, passive: true });
  watchBadges(document.getElementById("badges"));
  addEventListener("pointerdown", (e) => { const b = e.target.closest?.("button.primary"); if (b && live() && e.button === 0) ripple(b, e.clientX, e.clientY); }, { capture: true, passive: true });
  logo?.addEventListener("click", () => { const now = performance.now(); taps = [...taps.filter((x) => now - x < 1600), now]; if (taps.length >= 5) { taps = []; radar(); } });
  setInterval(() => { if (performance.now() - idle > 5 * 60e3 && document.visibilityState === "visible" && !document.querySelector("dialog[open]")) radar({ loop: true, text: "LiDAR Scene Studio" }); }, 15e3);
}

/* ---- reactions to what the engine says about each object (the badges view3d.js keeps over the canvas) */
let armedUntil = 0;
export const arm = (on = true) => { armedUntil = on ? performance.now() + 60e3 : 0; };   // an edit just happened: the next check results are news. arm(false) on a frame or mode change
const center = (n) => { const r = n.getBoundingClientRect(); return r.width ? [r.left + r.width / 2, r.top + r.height / 2] : null; };
function watchBadges(host) {
  if (!host) return;
  const seen = new WeakMap();
  new MutationObserver((muts) => {
    if (!live() || performance.now() > armedUntil) { for (const n of host.children) seen.set(n, [n.dataset.state, n.hasAttribute("data-pending")]); return; }
    for (const n of host.children) {
      const [was, wasPending] = seen.get(n) || ["", false], now = n.dataset.state, pending = n.hasAttribute("data-pending");
      seen.set(n, [now, pending]);
      if (n.hidden) continue;
      if (pending && !wasPending) beamIn(n);
      else if (["wait", "err", "failed"].includes(was) && (now === "ok" || now === "warn")) passed(n, now);
      else if (was !== now && (now === "err" || now === "failed")) failed(n);
    }
  }).observe(host, { subtree: true, childList: true, attributes: true, attributeFilter: ["data-state", "data-pending"] });
}
function passed(n, state) {
  const c = center(n); if (!c) return;
  const col = css(state === "ok" ? "--color-accent" : "--point-hi");
  n.animate([{ scale: 1 }, { scale: 1.45 }, { scale: 1 }], { duration: 420, easing: "cubic-bezier(.3,1.6,.5,1)", composite: "add" });
  fx().add([{ draw: ring, x: c[0], y: c[1], r0: 6, r: 30, life: 0.55, color: col, lw: 2.4 },
    ...Array.from({ length: 10 }, (_, i) => { const a = -Math.PI / 2 + (i - 4.5) * 0.22; return { x: c[0], y: c[1] - 8, vx: Math.cos(a) * rnd(120, 220), vy: Math.sin(a) * rnd(220, 340), grav: 520, drag: 0.97, s: 2.4, life: 0.75, color: col }; })]);
}
function failed(n) {
  const c = center(n); if (!c) return;
  const bad = css("--color-error");
  n.animate([{ translate: "0 0" }, { translate: "-5px 0" }, { translate: "5px 0" }, { translate: "-3px 0" }, { translate: "2px 0" }, { translate: "0 0" }], { duration: 380, composite: "add" });
  fx().add([{ draw: ring, x: c[0], y: c[1] + 10, r0: 30, r: 8, flat: 0.5, life: 0.5, color: bad, lw: 2.2 },
    ...Array.from({ length: 14 }, () => { const a = rnd(0, TAU); return { x: c[0], y: c[1], vx: Math.cos(a) * rnd(40, 160), vy: Math.sin(a) * rnd(40, 120) + 40, grav: 300, drag: 0.92, s: 2, life: rnd(0.35, 0.6), color: bad, flicker: true }; })]);
}
/* An AI proposal arrives: points fall in from a wide ring and condense where the object stands. */
function beamIn(n) {
  const c = center(n); if (!c) return;
  const acc = css("--color-accent"), hi = css("--point-hi"), [x, y] = [c[0], c[1] + 14];
  fx().add([...Array.from({ length: 46 }, (_, i) => {
    const a = rnd(0, TAU), r = rnd(70, 130), sx = x + Math.cos(a) * r, sy = y + Math.sin(a) * r * 0.55 - rnd(0, 60), life = rnd(0.45, 0.7);
    return { sx, sy, x: sx, y: sy, life, s: 2, color: i % 3 ? hi : acc, draw(g, p) { const k = p.age / p.life, e = k * k * (3 - 2 * k); p.x = p.sx + (x - p.sx) * e; p.y = p.sy + (y - p.sy) * e; g.globalAlpha = Math.min(1, k * 3); g.fillStyle = p.color; g.fillRect(p.x - 1, p.y - 1, p.s, p.s); } };
  }), { draw: ring, x, y, r0: 2, r: 26, flat: 0.45, life: 0.5, age: -0.55, color: acc, lw: 2.5 }]);
}

/* Delete: the object comes apart into points that drift up and fade. nodes: badges of the objects going away. */
export function dissolve(nodes) {
  if (!live()) return;
  const cols = [css("--point-hi"), css("--point-mid"), css("--color-accent")];
  for (const n of nodes) {
    const c = n && !n.hidden && center(n); if (!c) continue;
    fx().add(Array.from({ length: 70 }, () => ({ x: c[0] + rnd(-22, 22), y: c[1] + rnd(6, 40), vx: rnd(-25, 25), vy: rnd(-90, -20), grav: -40, drag: 0.97, s: rnd(1.5, 2.6), life: rnd(0.6, 1.2), age: -rnd(0, 0.25), color: cols[(Math.random() * 3) | 0], flicker: Math.random() < 0.3 })));
  }
}

/* Undo / redo: a comet of points runs once round the stage, anticlockwise for undo, clockwise for redo. */
export function rewind(redo = false, stage = document.getElementById("stage")) {
  if (!live() || !stage) return;
  const r = stage.getBoundingClientRect(); if (!r.width) return;
  const x = r.left + r.width / 2, y = r.top + r.height / 2, R = Math.min(r.width, r.height) * 0.22, dir = redo ? 1 : -1, acc = css("--color-accent");
  fx().add(Array.from({ length: 36 }, (_, i) => ({ life: 0.8, age: -i * 0.01, s: 4 - i * 0.09, color: i % 4 ? acc : css("--point-hi"),
    draw(g, p) { const k = p.age / p.life, e = 1 - (1 - k) ** 2, a = -Math.PI / 2 + dir * e * TAU * 0.92; g.globalAlpha = (1 - i / 36) * Math.sin(Math.PI * k); g.fillStyle = p.color; g.beginPath(); g.arc(x + Math.cos(a) * R, y + Math.sin(a) * R * 0.6, p.s, 0, TAU); g.fill(); } })));
  const head = el("span", { class: "fx-undo", text: redo ? "↻" : "↺", "aria-hidden": "true", style: `left:${x}px;top:${y}px` });
  document.body.append(head);
  head.animate([{ opacity: 0, scale: 0.6, rotate: "0deg" }, { opacity: 0.9, scale: 1, offset: 0.3 }, { opacity: 0, scale: 1.2, rotate: `${dir * 90}deg` }], { duration: 650, easing: "ease-out" }).finished.then(() => head.remove(), () => head.remove());
}

/* Next / previous frame: speed lines stream across the stage the way the frames move. */
export function whoosh(d, stage = document.getElementById("stage")) {
  if (!live() || !stage) return;
  const sys = stageFx.get(stage) || stageFx.set(stage, system(stage)).get(stage);
  sys.add([]);
  const { w, h } = sys, hi = css("--point-hi");
  sys.add(Array.from({ length: 26 }, () => ({ x: d > 0 ? rnd(w * 0.6, w * 1.1) : rnd(-w * 0.1, w * 0.4), y: rnd(0, h), vx: -d * rnd(1600, 2600), len: rnd(40, 140), life: 0.32, age: -rnd(0, 0.1),
    draw(g, p, dt) { p.x += p.vx * dt; g.globalAlpha = 0.75 * Math.sin(Math.PI * p.age / p.life); g.strokeStyle = hi; g.lineWidth = 1.5; g.beginPath(); g.moveTo(p.x, p.y); g.lineTo(p.x + d * p.len, p.y); g.stroke(); } })));
}

/* AI prompt sent: a comet flies from the send button into the scene. */
export function comet(from, stage = document.getElementById("stage")) {
  if (!live() || !from || !stage) return;
  const a = from.getBoundingClientRect(), b = stage.getBoundingClientRect(); if (!a.width || !b.width) return;
  const x0 = a.left + a.width / 2, y0 = a.top + a.height / 2, x1 = b.left + b.width / 2, y1 = b.top + b.height * 0.55, mx = (x0 + x1) / 2, my = Math.min(y0, y1) - 120, acc = css("--color-accent");
  const at = (k) => [(1 - k) ** 2 * x0 + 2 * k * (1 - k) * mx + k * k * x1, (1 - k) ** 2 * y0 + 2 * k * (1 - k) * my + k * k * y1];
  fx().add([{ life: 0.7, draw(g, p, dt, sys) {
    const k = p.age / p.life, e = k * k * (3 - 2 * k), [x, y] = at(e);
    sys.add(Array.from({ length: 3 }, () => ({ x: x + rnd(-3, 3), y: y + rnd(-3, 3), vx: rnd(-20, 20), vy: rnd(-20, 20), s: rnd(1.5, 3), life: rnd(0.25, 0.5), color: acc })));
    g.globalAlpha = 1; g.fillStyle = acc; g.beginPath(); g.arc(x, y, 4, 0, TAU); g.fill();
    if (p.age + dt >= p.life) pulse(x1, y1);
  } }]);
}

/* A press on a primary button: a ring of dots opens from the finger. */
function ripple(b, x, y) {
  const r = b.getBoundingClientRect(), col = css("--color-accent-ink");
  const dotRing = el("i", { class: "fx-ripple", "aria-hidden": "true", style: `left:${x - r.left}px;top:${y - r.top}px;--c:${col}` });
  b.append(dotRing);
  dotRing.animate([{ scale: 0.2, opacity: 0.9 }, { scale: 2.2, opacity: 0 }], { duration: 520, easing: "cubic-bezier(.2,.7,.3,1)" }).finished.then(() => dotRing.remove(), () => dotRing.remove());
}

/* ---- achievements: counted from what the user really did on this machine. Four tiers: bronze = easy, silver, gold = hard, diamond = very hard. */
const TIERS = [["bronze", "Đồng", "Bronze"], ["silver", "Bạc", "Silver"], ["gold", "Vàng", "Gold"], ["diamond", "Kim cương", "Diamond"]];
const CATS = [["build", "Dựng cảnh", "Building"], ["data", "Dữ liệu", "Data"], ["review", "Duyệt", "Review"], ["ai", "AI", "AI"], ["habit", "Thói quen", "Habits"], ["play", "Giải trí", "Play"], ["secret", "Bí mật", "Secrets"]];
const L = (s, n) => { const [vi, en] = s.split("|"); return t(vi, en, { n: Number(n).toLocaleString(LOCALE) }); };
/* A ladder: one counter, four thresholds (one per tier), what it asks ("vi|en" with {n}), then the four names. */
const LADDERS = [
  ["build", "place", [1, 50, 500, 3000], "Đặt {n} vật vào cảnh|Place {n} objects", "Viên gạch đầu tiên|First brick", "Kiến trúc sư đường phố|Street architect", "Thành phố của tôi|My city", "Đấng kiến tạo|World builder"],
  ["build", "label", [2, 5, 10, 18], "Đặt {n} lớp vật khác nhau|Place {n} different classes", "Thêm chút gia vị|A pinch of variety", "Sở thú mini|Mini zoo", "Bách khoa vật thể|Object encyclopedia", "Con thuyền Noah|Noah's ark"],
  ["build", "delete", [5, 50, 300, 1500], "Xoá {n} vật|Delete {n} objects", "Cục tẩy|Eraser", "Thợ dọn dẹp|Tidy-up crew", "Máy hút bụi|Vacuum cleaner", "Hố đen|Black hole"],
  ["build", "undo", [5, 50, 300, 1500], "Hoàn tác {n} lần|Undo {n} times", "Khoan đã|Hold on", "Cỗ máy thời gian|Time machine", "Nhà du hành thời gian|Time traveller", "Chúa tể thời gian|Time lord"],
  ["build", "weather", [1, 2, 3, 4], "Thử {n} kiểu thời tiết|Try {n} weather types", "Dự báo viên|Forecaster", "Mây kéo đến|Clouds gather", "Thần mưa gió|Storm caller", "Chủ nhân bầu trời|Master of the sky"],
  ["build", "frame", [20, 300, 2000, 10000], "Chuyển frame {n} lần|Step frames {n} times", "Lật trang|Page turner", "Mọt phim|Film buff", "Chạy marathon frame|Frame marathon", "Cỗ máy thời gian thực|Real-time machine"],
  ["data", "batch", [1, 10, 50, 200], "Tạo xong {n} bộ dữ liệu|Finish {n} datasets", "Lô đầu tiên|First batch", "Xưởng dữ liệu|Data workshop", "Nhà máy dữ liệu|Data factory", "Tập đoàn dữ liệu|Data empire"],
  ["data", "scenes", [10, 500, 5000, 50000], "Tạo tổng cộng {n} cảnh|Generate {n} scenes in total", "Mười cảnh đầu|First ten", "Album cảnh|Scene album", "Thư viện cảnh|Scene library", "Vũ trụ song song|Parallel universe"],
  ["data", "perfect", [1, 5, 20, 100], "{n} lô hợp lệ 100% (E1–E3)|{n} batches 100% valid (E1–E3)", "Không tì vết|Flawless", "Tay nghề vững|Steady hands", "Bậc thầy kiểm định|Validation master", "Hoàn hảo tuyệt đối|Absolute perfection"],
  ["data", "dataset", [2, 3, 5, 7], "Mở {n} bộ dữ liệu nguồn khác nhau|Open {n} different source datasets", "Khách du lịch|Tourist", "Người khám phá|Explorer", "Nhà thám hiểm|Adventurer", "Công dân toàn cầu|Citizen of the world"],
  ["data", "save", [10, 200, 2000, 10000], "Dự án được lưu {n} lần|The project saves {n} times", "Cẩn thận|Careful", "Ghi chép đều|Note taker", "Thủ thư|Archivist", "Ổ cứng biết đi|Walking hard drive"],
  ["review", "review", [1, 100, 1000, 5000], "Chấm {n} cảnh|Score {n} scenes", "Giám khảo tập sự|Junior judge", "Giám khảo|Judge", "Mắt diều hâu|Hawk eye", "Thẩm phán tối cao|Supreme judge"],
  ["review", "review_ok", [10, 200, 1500, 5000], "Chấm {n} cảnh hợp lệ|Mark {n} scenes valid", "Gật gù|Nod", "Duyệt nhanh tay|Quick approver", "Dấu son|Seal of approval", "Cánh cổng vàng|Golden gate"],
  ["review", "review_bad", [5, 50, 300, 1500], "Bắt {n} cảnh không hợp lệ|Catch {n} invalid scenes", "Soi lỗi|Bug spotter", "Thám tử|Detective", "Thanh tra|Inspector", "Không lọt một ai|Nothing gets past"],
  ["review", "review_unsure", [3, 30, 150, 600], "Đánh dấu {n} cảnh không chắc|Mark {n} scenes unsure", "Hừm…|Hmm…", "Để xem lại đã|Let me check", "Triết gia|Philosopher", "Hoài nghi vĩ đại|Great doubter"],
  ["ai", "ai", [1, 20, 200, 1000], "Gửi {n} câu lệnh AI|Send {n} AI prompts", "Trò chuyện với máy|Talking to the machine", "Bạn của bot|Bot buddy", "Người thì thầm với AI|AI whisperer", "Đạo diễn AI|AI director"],
  ["ai", "keep", [1, 20, 150, 800], "Giữ đề xuất của AI {n} lần|Keep AI proposals {n} times", "Đồng ý|Deal", "Cộng sự|Partner", "Ăn ý|In sync", "Song kiếm hợp bích|Perfect duo"],
  ["habit", "day", [2, 7, 30, 100], "Dùng Studio vào {n} ngày khác nhau|Use the Studio on {n} different days", "Quay lại rồi|Back again", "Tròn một tuần|One week", "Khách quen|Regular", "Cư dân|Resident"],
  ["habit", "streak", [2, 5, 14, 30], "Dùng Studio {n} ngày liền|Use the Studio {n} days in a row", "Hai ngày liền|Two in a row", "Vào guồng|On a roll", "Kỷ luật thép|Iron discipline", "Không ngày nghỉ|No days off"],
  ["habit", "minutes", [30, 600, 3000, 12000], "Làm việc {n} phút trong Studio|Spend {n} minutes in the Studio", "Khởi động|Warm-up", "Trọn ca|Full shift", "Người của xưởng|Studio regular", "Một với Studio|One with the Studio"],
  ["habit", "theme", [1, 10, 50, 200], "Đổi sáng/tối {n} lần|Switch light/dark {n} times", "Bật đèn|Lights on", "Ngày và đêm|Day and night", "Tắc kè hoa|Chameleon", "Công tắc vĩnh cửu|Eternal switch"],
  ["play", "game", [10, 30, 60, 100], "Đạt {n} điểm trong Hứng điểm|Score {n} in Catch the points", "Tay mơ|Rookie", "Tay hứng điêu luyện|Safe hands", "Huyền thoại LiDAR|LiDAR legend", "Bất khả chiến bại|Untouchable"],
  ["play", "plays", [1, 10, 50, 200], "Chơi {n} ván Hứng điểm|Play {n} rounds of Catch the points", "Chơi thử một ván|Just one round", "Ghiền rồi|Hooked", "Game thủ|Gamer", "Không dừng được|Can't stop"],
  ["play", "clean", [1, 5, 20, 50], "{n} ván Hứng điểm không chạm cụm đỏ|{n} rounds without touching red", "Sạch sẽ|Clean", "Né giỏi|Dodger", "Bóng ma|Ghost", "Bất khả xâm phạm|Untouched"],
];
/* One-offs: id, category, counter, tier, need, name, what, secret (hidden until earned). */
const SINGLES = [
  ["night", "habit", "night", 0, 1, "Cú đêm|Night owl", "Mở Studio sau 23 giờ|Open the Studio after 11 pm"],
  ["weekend", "habit", "weekend", 0, 1, "Cuối tuần vẫn làm|Weekend warrior", "Dùng Studio vào thứ Bảy hoặc Chủ nhật|Use the Studio on a weekend"],
  ["cabinet", "habit", "cabinet", 0, 1, "Nhà sưu tầm|Collector", "Mở tủ huy hiệu|Open the badge cabinet"],
  ["medals25", "habit", "medals", 2, 25, "Bộ sưu tập|Collection", "Có {n} huy hiệu|Earn {n} badges"],
  ["medals75", "habit", "medals", 3, 75, "Viện bảo tàng|Museum", "Có {n} huy hiệu|Earn {n} badges"],
  ["shake", "secret", "shake", 0, 1, "Chuột đâu rồi?|Where's my pointer?", "Lắc chuột thật nhanh|Shake the mouse hard", true],
  ["early", "secret", "early", 1, 1, "Chim sớm|Early bird", "Mở Studio trước 6 giờ sáng|Open the Studio before 6 am", true],
  ["radar", "secret", "radar", 1, 1, "Thợ săn trứng|Egg hunter", "Tìm ra màn quét radar|Find the radar sweep", true],
  ["highfive", "secret", "highfive", 1, 1, "Đập tay|High five", "Bấm Tạo bộ dữ liệu khi bàn tay đang vươn ra|Click Generate while the glove reaches out", true],
  ["word", "secret", "word", 2, 1, "Gọi đúng tên|Say the name", "Gõ chữ labelking ở chỗ không phải ô nhập|Type labelking outside a text box", true],
  ["konami", "secret", "konami", 3, 1, "Mã bí mật|Secret code", "↑ ↑ ↓ ↓ ← → ← → B A|↑ ↑ ↓ ↓ ← → ← → B A", true],
];
const ACH = [
  ...LADDERS.flatMap(([cat, key, needs, what, ...names]) => needs.map((need, tier) => ({ id: key + tier, cat, key, need, tier, name: names[tier], what }))),
  ...SINGLES.map(([id, cat, key, tier, need, name, what, secret]) => ({ id, cat, key, need, tier, name, what, secret })),
];
const stats = () => { try { return JSON.parse(store.get("studio.ach", "{}")); } catch { return {}; } };
const keep = (s) => store.set("studio.ach", JSON.stringify(s));
/* count: add n to a counter; max: keep the best (game, streak); set: distinct values (weather, label, dataset, day). */
export function tally(key, n = 1, how = "count") {
  const s = stats();
  if (how === "max") s[key] = Math.max(s[key] || 0, n);
  else if (how === "set") { const v = new Set(s[key + "_set"] || []); v.add(n); s[key + "_set"] = [...v]; s[key] = v.size; }
  else s[key] = (s[key] || 0) + n;
  keep(s); check(s);
}
export const unlock = (key) => tally(key, 1, "max");
function check(s) {
  const got = new Set(s.got || []), fresh = [];
  for (let again = true; again;) {   // "medals" counts badges, so a new badge can earn another
    s.medals = ACH.filter((a) => got.has(a.id)).length; again = false;
    for (const a of ACH) if (!got.has(a.id) && (s[a.key] || 0) >= a.need) { got.add(a.id); fresh.push(a); again = true; }
  }
  if (!fresh.length) return;
  s.got = [...got]; s.medals = ACH.filter((a) => got.has(a.id)).length; keep(s);
  fresh.sort((a, b) => b.tier - a.tier).slice(0, 4).forEach((a, i) => setTimeout(() => medalToast(a), i * 1400));
  if (fresh.length > 4) setTimeout(() => toast("ok", t("Và thêm {n} huy hiệu khác: mở tủ huy hiệu để xem.", "And {n} more badges: open the badge cabinet.", { n: fresh.length - 4 })), 5600);
}
const GLYPH = {
  build: "M24 15.5l7.5 4.2v8.6L24 32.5l-7.5-4.2v-8.6zM16.5 19.7l7.5 4.2 7.5-4.2M24 23.9v8.6",
  data: "M15.5 20.5l8.5-4.5 8.5 4.5-8.5 4.5zM15.5 24.5l8.5 4.5 8.5-4.5M15.5 28.5l8.5 4.5 8.5-4.5",
  review: "M17 24.5l4.5 4.5 9.5-10",
  ai: "M16 17.5h16v10.5h-8.5l-5 4v-4H16z",
  habit: "M24 16.5a7.5 7.5 0 1 0 .01 0M24 19.5V24l3.2 2.2",
  play: "M15.5 23.5a12 12 0 0 1 17 0M19 27a7 7 0 0 1 10 0",
  secret: "M20.5 20.5a3.5 3.5 0 1 1 5 3.2c-1 .5-1.5 1.3-1.5 2.3v.8",
};
const GLYPH_DOT = { play: [24, 30.5], secret: [24, 30.8] };
const star = (n, r1, r2, rot = -Math.PI / 2) => Array.from({ length: n * 2 }, (_, i) => { const r = i % 2 ? r2 : r1, a = rot + (i * Math.PI) / n; return `${(24 + r * Math.cos(a)).toFixed(2)},${(24 + r * Math.sin(a)).toFixed(2)}`; }).join(" ");
/* Bronze: a dotted ring. Silver: plus a rim. Gold: a ray crown. Diamond: a cut hexagon. */
function medal(a, on = true, size = 44) {
  const m = svg("svg", { viewBox: "0 0 48 48", width: size, height: size, class: "medal" + (on ? "" : " off"), "data-tier": TIERS[a.tier][0], "aria-hidden": "true" });
  if (a.tier === 2) m.append(svg("polygon", { class: "rays", points: star(16, 23, 18.5) }));
  m.append(svg("circle", { class: "dots", cx: 24, cy: 24, r: 21 }));
  if (a.tier === 1) m.append(svg("circle", { class: "rim", cx: 24, cy: 24, r: 18 }));
  if (a.tier === 3) m.append(svg("polygon", { class: "disc", points: star(3, 17, 17) }), svg("polygon", { class: "facet", points: star(3, 12.5, 12.5) }));
  else m.append(svg("circle", { class: "disc", cx: 24, cy: 24, r: 15 }));
  const cat = !on && a.secret ? "secret" : a.cat, d = GLYPH_DOT[cat];
  m.append(svg("path", { class: "glyph", d: GLYPH[cat] }));
  if (d) m.append(svg("circle", { class: "glyph-dot", cx: d[0], cy: d[1], r: 2.1 }));
  return m;
}
const tierName = (a) => t(TIERS[a.tier][1], TIERS[a.tier][2]);
const waiting = [];   // at most three cards at a time; the rest wait their turn
function medalToast(a) {
  let box = document.getElementById("medals");
  if (!box) { box = el("div", { id: "medals", class: "medals", popover: "manual" }); document.body.append(box); }
  if (box.children.length >= 3) return waiting.push(a);
  const card = el("div", { class: "medal-card", role: "status", dataset: { tier: TIERS[a.tier][0] } }, medal(a),
    el("div", {}, el("small", { text: t("Huy hiệu {t} mới", "New {t} badge", { t: tierName(a) }) }), el("b", { text: L(a.name) }), el("span", { text: L(a.what, a.need) })));
  box.append(card); if (box.matches(":popover-open")) box.hidePopover(); box.showPopover?.();   // re-shown so it sits above an open dialog
  const close = () => card.animate([{ opacity: 1 }, { opacity: 0, translate: "0 -12px" }], { duration: 260, fill: "forwards" }).finished.then(() => { card.remove(); if (waiting.length) medalToast(waiting.shift()); else if (!box.children.length) box.hidePopover?.(); });
  if (live()) {
    card.animate([{ translate: "0 -40px", opacity: 0, scale: 0.9 }, { translate: "0 4px", opacity: 1, scale: 1.02, offset: 0.6 }, { translate: "0 0", scale: 1 }], { duration: 520 + a.tier * 120, easing: "cubic-bezier(.2,.9,.3,1.2)" });
    const metal = css(`--medal-${TIERS[a.tier][0]}`), cols = [metal, metal, css("--point-hi"), css("--color-accent")];
    setTimeout(() => { const c = center(card.querySelector(".medal")); if (c) burst(c[0], c[1], [60, 110, 180, 300][a.tier], cols); }, 300);
    if (a.tier === 3) setTimeout(() => downpour(cols), 700);   // diamond: the whole screen rains points
  }
  let shut = false; const once = () => { if (!shut) { shut = true; close(); } };
  card.addEventListener("click", () => { once(); if (!document.querySelector("dialog[open] .cabinet")) openBadges(); }); setTimeout(once, 5200 + a.tier * 900);
}
/* The badge cabinet: totals per tier, then each category, earned first and the rest with how far along they are. */
export function openBadges() {
  unlock("cabinet");
  const s = stats(), got = new Set(s.got || []);
  const sum = el("ul", { class: "tier-sum" }, TIERS.map(([k, vi, en], i) => { const all = ACH.filter((a) => a.tier === i); return el("li", { dataset: { tier: k } }, medal({ tier: i, cat: "habit" }, true, 22), el("span", { text: `${t(vi, en)} ${all.filter((a) => got.has(a.id)).length}/${all.length}` })); }));
  const groups = CATS.map(([cat, vi, en]) => {
    const list = ACH.filter((a) => a.cat === cat).sort((a, b) => got.has(b.id) - got.has(a.id) || a.tier - b.tier);
    return el("section", { class: "cabinet-group" }, el("h3", { text: `${t(vi, en)} (${list.filter((a) => got.has(a.id)).length}/${list.length})` }),
      el("ul", { class: "cabinet" }, list.map((a) => {
        const on = got.has(a.id), have = Math.min(a.need, s[a.key] || 0), hide = a.secret && !on;
        return el("li", { dataset: { on: String(on), tier: TIERS[a.tier][0] } }, medal(a, on),
          el("b", { text: hide ? "???" : L(a.name) }), el("small", { text: hide ? t("Bí mật: cứ dùng Studio rồi sẽ gặp", "Secret: keep using the Studio") : L(a.what, a.need) }),
          el("small", { class: "tier", text: tierName(a) }),
          !on && !hide && a.need > 1 ? el("progress", { max: a.need, value: have, "aria-label": `${have}/${a.need}` }) : null);
      })));
  });
  dialog({ title: t("Huy hiệu ({n}/{m})", "Badges ({n}/{m})", { n: ACH.filter((a) => got.has(a.id)).length, m: ACH.length }), wide: true, body: [sum, ...groups,
    el("p", { class: "meta", text: t("Đếm trên máy này, từ những việc bạn đã làm trong Studio. Không gửi đi đâu.", "Counted on this machine from what you did in the Studio. Nothing is sent anywhere.") })],
  actions: [{ label: t("Chơi Hứng điểm", "Play Catch the points"), run: (d) => { d.close(); game(); return false; } }, { label: t("Đóng", "Close"), cls: "primary", value: true }] });
}

/* ---- Catch the points: 30 seconds; steer the sensor car, catch labelled clusters, dodge rain noise. */
export function game() {
  if (document.querySelector(".game")) return;
  const wrap = el("div", { class: "game", role: "dialog", "aria-modal": "true", "aria-label": t("Trò chơi Hứng điểm", "Catch the points game") });
  const c = el("canvas", {}), hud = el("div", { class: "game-hud", "aria-live": "polite" });
  wrap.append(c, hud); document.body.append(wrap);
  const g = c.getContext("2d"), d = devicePixelRatio || 1, W = innerWidth, H = innerHeight;
  c.width = W * d; c.height = H * d; g.scale(d, d);
  const sys = system(wrap), acc = css("--color-accent"), hi = css("--point-hi"), mid = css("--point-mid"), bad = css("--color-error"), ink = css("--color-ink"), paper = css("--color-paper");
  const font = getComputedStyle(document.body).fontFamily, CAR_W = 70, CAR_Y = H - 64, TIME = 30;
  let hitRed = false, carX = W / 2, target = W / 2, keys = 0, items = [], score = 0, combo = 1, t0 = 0, last = 0, spawnIn = 0, shake = 0, raf = 0, over = false, floats = [];
  const shape = (good) => { const n = good ? 26 : 18, bw = rnd(22, 40), bh = rnd(14, 26); return Array.from({ length: n }, () => good ? [rnd(-bw / 2, bw / 2), rnd(-bh / 2, bh / 2) * (Math.random() < 0.7 ? 1 : 0.3)] : [rnd(-24, 24), rnd(-24, 24)]); };
  function spawn(sec) { const good = Math.random() < 0.72; items.push({ x: rnd(40, W - 40), y: -30, v: rnd(150, 240) + sec * 7, good, pts: shape(good), spin: rnd(-1, 1) }); }
  const say = (text, x, y, col) => floats.push({ text, x, y, col, age: 0 });
  function frame(now) {
    t0 ||= now; const sec = (now - t0) / 1000, dt = Math.min(0.05, sec - last); last = sec;
    const left = Math.max(0, TIME - sec);
    if (!over && left <= 0) end();
    if (keys) target = Math.max(CAR_W / 2, Math.min(W - CAR_W / 2, target + keys * 620 * dt));
    carX += (target - carX) * Math.min(1, dt * 14);
    if (!over && (spawnIn -= dt) <= 0) { spawn(sec); spawnIn = Math.max(0.22, 0.6 - sec * 0.012); }
    const sx = shake > 0 ? rnd(-6, 6) * shake : 0; shake = Math.max(0, shake - dt * 3);
    g.setTransform(d, 0, 0, d, sx * d, 0);
    g.globalAlpha = 0.95; g.fillStyle = paper; g.fillRect(-10, 0, W + 20, H);
    g.globalAlpha = 0.25; g.fillStyle = mid; for (let y = (sec * 120) % 28; y < H; y += 28) for (let x = 14; x < W; x += 28) g.fillRect(x, y, 1.5, 1.5);   // the road scrolling under the car
    const cone = g.createLinearGradient(0, CAR_Y, 0, CAR_Y - 260); cone.addColorStop(0, acc); cone.addColorStop(1, "transparent");
    g.globalAlpha = 0.16; g.fillStyle = cone; g.beginPath(); g.moveTo(carX, CAR_Y - 14); g.lineTo(carX - 90, CAR_Y - 270); g.lineTo(carX + 90, CAR_Y - 270); g.fill();
    for (const it of items) {
      it.y += it.v * dt;
      const lit = it.y > CAR_Y - 270 && it.y < CAR_Y - 14 && Math.abs(it.x - carX) < 8 + 90 * (CAR_Y - 14 - it.y) / 256;   // inside the drawn scan cone: the cluster shows its true colour
      g.fillStyle = it.good ? (lit ? acc : hi) : (lit ? bad : hi);
      for (const [px, py] of it.pts) { g.globalAlpha = lit ? 1 : 0.6; g.fillRect(it.x + px + (it.good ? 0 : rnd(-1, 1)), it.y + py, 2.2, 2.2); }
      if (it.good && lit) { g.globalAlpha = 0.9; g.strokeStyle = acc; g.lineWidth = 1; g.setLineDash([4, 3]); g.strokeRect(it.x - 24, it.y - 16, 48, 32); g.setLineDash([]); }
      if (!over && it.y > CAR_Y - 18 && it.y < CAR_Y + 14 && Math.abs(it.x - carX) < CAR_W / 2 + 14) {
        it.dead = true;
        if (it.good) { score += combo; say(`+${combo}`, it.x, it.y - 20, acc); combo = Math.min(5, combo + 1); sys.add(Array.from({ length: 30 }, () => { const a = rnd(Math.PI, TAU); return { x: it.x, y: it.y, vx: Math.cos(a) * rnd(80, 260), vy: Math.sin(a) * rnd(80, 260), grav: 500, s: 2.4, life: rnd(0.5, 0.9), color: Math.random() < 0.5 ? acc : hi }; })); }
        else { score = Math.max(0, score - 3); combo = 1; hitRed = true; shake = 1; say("−3", it.x, it.y - 20, bad); sys.add(Array.from({ length: 24 }, () => { const a = rnd(0, TAU); return { x: it.x, y: it.y, vx: Math.cos(a) * rnd(60, 220), vy: Math.sin(a) * rnd(60, 220), s: 2.2, life: rnd(0.3, 0.6), color: bad, flicker: true }; })); }
      } else if (it.y > H + 30) { it.dead = true; if (it.good && !over) combo = 1; }
    }
    items = items.filter((x) => !x.dead);
    // the car: body, roof sensor, wheels
    g.globalAlpha = 1; g.fillStyle = ink; g.beginPath(); g.roundRect(carX - CAR_W / 2, CAR_Y - 12, CAR_W, 24, 7); g.fill();
    g.beginPath(); g.roundRect(carX - 20, CAR_Y - 22, 40, 12, 5); g.fill();
    g.fillStyle = acc; g.beginPath(); g.arc(carX, CAR_Y - 26, 4 + Math.sin(sec * 10), 0, TAU); g.fill();
    g.fillStyle = paper; for (const wx of [-22, 22]) { g.beginPath(); g.arc(carX + wx, CAR_Y + 12, 6, 0, TAU); g.fill(); }
    for (const f of floats) { f.age += dt; f.y -= 50 * dt; g.globalAlpha = Math.max(0, 1 - f.age / 0.8); g.fillStyle = f.col; g.font = `700 20px ${font}`; g.textAlign = "center"; g.fillText(f.text, f.x, f.y); }
    floats = floats.filter((f) => f.age < 0.8);
    if (sec < 2.2 && !over) { g.globalAlpha = Math.min(1, (2.2 - sec) * 2); g.fillStyle = ink; g.textAlign = "center"; g.font = `600 18px ${font}`;
      g.fillText(t("Di chuột hoặc phím ← → để lái xe. Hứng cụm điểm có nhãn, né nhiễu mưa.", "Move the mouse or use ← → to steer. Catch labelled clusters, dodge rain noise."), W / 2, H * 0.4);
      g.font = `400 14px ${font}`; g.fillText(t("Trong vùng quét, vật thật hiện xanh, nhiễu hiện đỏ. Esc để thoát.", "Inside the scan cone, real objects turn green and noise turns red. Esc to quit."), W / 2, H * 0.4 + 28); }
    hud.textContent = `${t("Điểm", "Score")} ${score}   ×${combo}   ${Math.ceil(left)}s`;
    raf = requestAnimationFrame(frame);
  }
  function end() {
    over = true;
    const best = Math.max(score, stats().game || 0), first = score > (stats().game || 0);
    tally("game", score, "max"); tally("plays"); if (score && !hitRed) tally("clean");
    const card = el("div", { class: "game-end" }, el("b", { text: t("Hết giờ!", "Time!") }), el("p", { text: t("Bạn hứng được {n} điểm.", "You caught {n} points.", { n: score }) }),
      el("p", { class: "meta", text: first && score ? t("Kỷ lục mới trên máy này.", "New best on this machine.") : t("Kỷ lục: {b}", "Best: {b}", { b: best }) }),
      el("div", { class: "row" }, btn({ label: t("Chơi lại", "Play again"), cls: "primary", onclick: () => { quit(); game(); } }), btn({ label: t("Đóng", "Close"), onclick: quit })));
    wrap.append(card); card.querySelector("button").focus();
    if (first && score) burst(W / 2, H * 0.35, 220);
  }
  function quit() { cancelAnimationFrame(raf); removeEventListener("keydown", key, true); removeEventListener("keyup", key, true); wrap.remove(); }
  function key(e) {
    if (e.key === "Escape") { e.preventDefault(); quit(); }
    else if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); keys = e.type === "keydown" ? (e.key === "ArrowLeft" ? -1 : 1) : 0; }
    else if (over && e.key === "Enter" && e.target.tagName !== "BUTTON") { quit(); game(); }
    if (!e.target.closest?.(".game-end")) e.stopPropagation();   // the Studio's own shortcuts stay quiet while playing
  }
  wrap.addEventListener("pointermove", (e) => { target = Math.max(CAR_W / 2, Math.min(W - CAR_W / 2, e.clientX)); });
  addEventListener("keydown", key, true); addEventListener("keyup", key, true);
  raf = requestAnimationFrame(frame);
}
