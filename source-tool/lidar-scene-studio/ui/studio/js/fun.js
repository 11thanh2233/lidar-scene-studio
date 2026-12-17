/* fun.js: playful effects, all off with Settings > Interface or prefers-reduced-motion. Nothing here changes data.
   reach(button): when the pointer comes near, the button grows sketchy strands that end in a glove reaching for it.
   hoop(): a hoop with a counter for the download dialog; a part that finishes downloading is tossed into it, +1.
   pulse / burst / weatherFx / stamp / sweep: point-cloud particles on a canvas over the page or the 3D stage.
   radar(): a full-screen LiDAR sweep that scans a word out of points (logo clicked 5 times, the palette, or idle 5 minutes).
   themeFlip / slider / shine: the theme switch spreads from the click, the mode underline slides, "Saved" glints.
   CSS-only effects (error toast glitch, logo radar, the car on the batch progress) key off html[data-fun]. */
import { el, t, store } from "./ui.js";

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
    raf = requestAnimationFrame(frame);
  }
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
export function burst(x = innerWidth / 2, y = innerHeight / 2, n = 200) {
  if (!live()) return;
  const cols = [css("--color-accent"), css("--color-accent-hi"), css("--point-hi"), css("--point-mid")];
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
export function initFun(logo) {
  document.documentElement.toggleAttribute("data-fun", live());
  still.addEventListener?.("change", () => document.documentElement.toggleAttribute("data-fun", live()));
  let idle = performance.now(), taps = [];
  addEventListener("pointerdown", (e) => { lastX = e.clientX; lastY = e.clientY; }, { capture: true, passive: true });
  for (const e of ["pointermove", "pointerdown", "keydown", "wheel"]) addEventListener(e, () => { idle = performance.now(); }, { capture: true, passive: true });
  logo?.addEventListener("click", () => { const now = performance.now(); taps = [...taps.filter((x) => now - x < 1600), now]; if (taps.length >= 5) { taps = []; radar(); } });
  setInterval(() => { if (performance.now() - idle > 5 * 60e3 && document.visibilityState === "visible" && !document.querySelector("dialog[open]")) radar({ loop: true, text: "LiDAR Scene Studio" }); }, 15e3);
}
