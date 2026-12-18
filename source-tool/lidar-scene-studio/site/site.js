// Trang giới thiệu LiDAR Scene Studio: point cloud thật (media/lidar.bin, xuất từ out_nusc bằng weather.py của tool), vẽ bằng canvas 2D
const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
const css = (k) => getComputedStyle(document.documentElement).getPropertyValue(k).trim();
const C = { lo: css("--point-lo"), mid: css("--point-mid"), hi: css("--point-hi"), acc: css("--color-accent"), ink: css("--color-ink"), bad: css("--color-error"), rule: css("--color-rule-2"), muted: css("--color-muted") };
const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
const ease = (v) => 1 - Math.pow(1 - clamp(v), 3);
const EN = document.documentElement.lang === "en", t = (vi, en) => (EN ? en : vi);   // trang chính index.html là tiếng Anh, vi.html là tiếng Việt; cả hai dùng file này
const nf = new Intl.NumberFormat(EN ? "en-US" : "vi-VN");

// hộp: 8 đỉnh (m) và 12 cạnh + 2 đường chéo mặt trước
function corners(b) {
  const c = Math.cos(b.yaw), s = Math.sin(b.yaw), hl = b.length / 2, hw = b.width / 2, z0 = b.z - b.height / 2, z1 = b.z + b.height / 2;
  const xy = [[hl, hw], [hl, -hw], [-hl, -hw], [-hl, hw]].map(([l, w]) => [b.x + l * c - w * s, b.y + l * s + w * c]);
  return [...xy.map((q) => [q[0], q[1], z0]), ...xy.map((q) => [q[0], q[1], z1])];
}
const EDGES = [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7],[0,5],[1,4]];
const inBox = (b) => { const c = Math.cos(-b.yaw), s = Math.sin(-b.yaw);
  return (x, y, z) => { const dx = x - b.x, dy = y - b.y, lx = c * dx - s * dy, ly = s * dx + c * dy;
    return Math.abs(lx) < b.length / 2 + 0.05 && Math.abs(ly) < b.width / 2 + 0.05 && z > b.z - b.height / 2 + 0.12 && z < b.z + b.height / 2 + 0.05; }; };

// một khung xem: kéo để xoay, phím mũi tên cũng xoay; chỉ vẽ khi đang trên màn hình
function view(canvas, opt, paint) {
  const g = canvas.getContext("2d"), s = { az: opt.az, el: opt.el, dist: opt.dist, target: opt.target, spin: opt.spin && !reduce, seen: false, t0: performance.now(), busy: 0 };
  let W = 0, H = 0, raf = 0, drag = null;
  const size = () => { const r = canvas.getBoundingClientRect(), d = Math.min(devicePixelRatio || 1, 2); W = r.width; H = r.height; canvas.width = W * d; canvas.height = H * d; g.setTransform(d, 0, 0, d, 0, 0); };
  const cam = () => {
    const ce = Math.cos(s.el), t = s.target, p = [t[0] + s.dist * ce * Math.cos(s.az), t[1] + s.dist * ce * Math.sin(s.az), t[2] + s.dist * Math.sin(s.el)];
    const f = norm([t[0] - p[0], t[1] - p[1], t[2] - p[2]]), r = norm([f[1], -f[0], 0]), u = [r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0]];
    const F = (opt.fov || 1.15) * Math.max(W, H * 1.4) / 2, cx = W / 2 + (opt.shift || 0) * W, cy = H * (opt.cy || 0.55);
    return (x, y, z) => { const dx = x - p[0], dy = y - p[1], dz = z - p[2], d = dx * f[0] + dy * f[1] + dz * f[2];
      return d < 0.5 ? null : [cx + F * (dx * r[0] + dy * r[1] + dz * r[2]) / d, cy - F * (dx * u[0] + dy * u[1] + dz * u[2]) / d, d]; };
  };
  const frame = (now) => {
    raf = 0; if (!W) size();
    if (s.spin && !drag) s.az += 0.0009 * Math.min(now - (s.last || now), 50);
    s.last = now; g.clearRect(0, 0, W, H);
    paint(g, cam(), now, W, H);
    if (s.seen && (s.spin || s.busy > now || drag)) raf = requestAnimationFrame(frame);
  };
  s.draw = (ms = 0) => { s.busy = Math.max(s.busy, performance.now() + ms); if (!raf && s.seen) raf = requestAnimationFrame(frame); };
  new ResizeObserver(() => { size(); s.draw(); }).observe(canvas);
  new IntersectionObserver(([e]) => { s.seen = e.isIntersecting; s.draw(); }).observe(canvas);
  canvas.addEventListener("pointerdown", (e) => { drag = [e.clientX, e.clientY]; canvas.setPointerCapture(e.pointerId); canvas.dataset.drag = ""; s.draw(); });
  canvas.addEventListener("pointermove", (e) => { if (!drag) return; s.az -= (e.clientX - drag[0]) * 0.007; s.el = clamp(s.el + (e.clientY - drag[1]) * 0.005, 0.12, 1.5); drag = [e.clientX, e.clientY]; s.draw(); });
  const up = () => { drag = null; delete canvas.dataset.drag; s.draw(); };
  canvas.addEventListener("pointerup", up); canvas.addEventListener("pointercancel", up);
  canvas.addEventListener("keydown", (e) => { const k = { ArrowLeft: [0.12, 0], ArrowRight: [-0.12, 0], ArrowUp: [0, 0.08], ArrowDown: [0, -0.08] }[e.key];
    if (!k) return; e.preventDefault(); s.az += k[0]; s.el = clamp(s.el + k[1], 0.12, 1.5); s.draw(); });
  return s;
}
const norm = (a) => { const l = Math.hypot(a[0], a[1], a[2]); return [a[0] / l, a[1] / l, a[2] / l]; };

// điểm (Int16, cm) theo ba tông độ cao; reveal: chỉ vẽ điểm có góc phương vị < reveal; skip(x,y,z) để bỏ điểm
function dots(g, P, pts, { alpha = 1, color, reveal = 9, dz = 0, skip, size = 1, fade = 55, near = 34, tf } = {}) {
  for (const tone of color ? [0] : [0, 1, 2]) {
    g.fillStyle = color || [C.lo, C.mid, C.hi][tone];
    for (let i = 0; i < pts.length; i += 3) {
      const x = pts[i] / 100, y = pts[i + 1] / 100, z = pts[i + 2] / 100;
      if (!color && (z < -1.45 ? 0 : z < 0.2 ? 1 : 2) !== tone) continue;
      if (reveal < 9 && (Math.atan2(y, x) + 2 * Math.PI) % (2 * Math.PI) > reveal) continue;
      if (skip && skip(x, y, z)) continue;
      const q = tf ? P(...tf(x, y, z + dz)) : P(x, y, z + dz); if (!q) continue;
      g.globalAlpha = alpha * clamp(1.5 - q[2] / fade, 0.2, 1) * (tone === 0 && !color ? 0.6 : 1);
      const r = clamp(near / q[2], 1.1, 2.6) * size; g.fillRect(q[0], q[1], r, r);
    }
  }
  g.globalAlpha = 1;
}
function cuboid(g, P, b, color, prog = 1) {
  const v = corners(b).map((p) => P(...p)), n = prog * EDGES.length;
  g.strokeStyle = color; g.lineWidth = 2;
  EDGES.forEach(([a, c], i) => { if (i >= n || !v[a] || !v[c]) return; const k = clamp(n - i);
    g.beginPath(); g.moveTo(v[a][0], v[a][1]); g.lineTo(v[a][0] + (v[c][0] - v[a][0]) * k, v[a][1] + (v[c][1] - v[a][1]) * k); g.stroke(); });
}

let seed = 7; const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
const drops = Array.from({ length: 700 }, () => [rnd() * 70 - 35, rnd() * 70 - 25, rnd() * 9, 8 + rnd() * 3]);
function rain(g, P, now, a) {
  g.strokeStyle = C.hi; g.lineWidth = 1; g.globalAlpha = 0.3 * a;
  for (const d of drops) { const z = 7 - ((d[2] + d[3] * now / 1000) % 9), p = P(d[0], d[1], z), q = P(d[0], d[1], z + 0.4);
    if (p && q) { g.beginPath(); g.moveTo(p[0], p[1]); g.lineTo(q[0], q[1]); g.stroke(); } }
  g.globalAlpha = 1;
}

async function main() {
  const [meta, buf] = await Promise.all([fetch("media/lidar.json").then((r) => r.json()), fetch("media/lidar.bin").then((r) => r.arrayBuffer())]);
  const L = {};
  for (const [k, v] of Object.entries(meta.layers)) L[k] = { ...v, pts: new Int16Array(buf, v.off, v.n * 3) };
  hero(L); how(L); game(L, meta.games); lab(L);
}

// hero: scene quét dần, chèn xe (rơi xuống, vẽ hộp, năm phép kiểm tra), bật mưa 10 mm/h
function hero(L) {
  const fig = document.getElementById("hero-stage"), cv = fig.querySelector("canvas"), checks = fig.querySelector(".checks"), cap = fig.querySelector("figcaption");
  const st = { car: false, rain: false, carAt: 0, rainAt: 0, start: performance.now() }, box = L.car.box, carSkip = inBox(box);
  const v = view(cv, { az: -1.95, el: 0.58, dist: 21, target: [0, 4, -1.5], spin: true, fov: 1.0, cy: 0.52 }, (g, P, now) => {
    const scan = reduce ? 9 : ease((now - st.start) / 1800) * 2 * Math.PI, w = reduce ? +st.rain : clamp((now - st.rainAt) / 600), wet = st.rain ? w : 1 - w;
    if (wet < 1) dots(g, P, L.bg.pts, { alpha: 1 - wet, reveal: scan, fade: 90 });
    if (wet > 0) dots(g, P, L.rain10.pts, { alpha: wet, skip: carSkip, fade: 90 });
    if (scan < 2 * Math.PI) { const a = P(0, 0, -1.8), b = P(45 * Math.cos(scan), 45 * Math.sin(scan), -1.8);
      if (a && b) { g.strokeStyle = C.acc; g.globalAlpha = 0.6; g.lineWidth = 1.5; g.beginPath(); g.moveTo(a[0], a[1]); g.lineTo(b[0], b[1]); g.stroke(); g.globalAlpha = 1; } }
    if (st.car) {
      const k = reduce ? 1 : (now - st.carAt) / 700;
      dots(g, P, L.car.pts, { color: C.acc, alpha: clamp(k * 3), dz: (1 - ease(k)) * 5, size: 1.2 });
      cuboid(g, P, box, C.acc, reduce ? 1 : clamp((now - st.carAt - 600) / 600));
    }
    if (wet > 0) rain(g, P, now, wet);
  });
  v.draw(reduce ? 0 : 2000);
  fig.classList.add("live"); fig.querySelector(".controls").hidden = false;
  const say = () => { cap.textContent = st.car
    ? t("Xe chèn từ một scene khác: 612 điểm, cách cảm biến 8 m. Checker cho qua cả năm phép.", "A car taken from another scene: 612 points, 8 m from the sensor. The checker passes all five checks.") + (st.rain ? t(" Mưa 10 mm/h không làm mất điểm nào trên xe.", " 10 mm/h rain removes no points from the car.") : "")
    : st.rain ? t("Mưa 10 mm/h: vài điểm ở xa biến mất, nhiễu xuất hiện gần cảm biến.", "10 mm/h rain: some far points drop out, clutter appears near the sensor.") : t("Scene thật, 34.969 tia một lần quét; trang hiện 42% số điểm.", "A real scene, 34,969 returns in one sweep; the page shows 42% of the points."); };
  fig.querySelector(".controls").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    const on = b.getAttribute("aria-pressed") !== "true"; b.setAttribute("aria-pressed", on);
    if (b.dataset.act === "spin") { v.spin = on && !reduce; b.textContent = on ? t("Dừng xoay", "Stop turning") : t("Xoay tiếp", "Keep turning"); return v.draw(); }
    st[b.dataset.act] = on; st[b.dataset.act + "At"] = performance.now();
    if (b.dataset.act === "car") { checks.hidden = !on; checks.classList.remove("in"); if (on) requestAnimationFrame(() => checks.classList.add("in")); b.textContent = on ? t("Gỡ xe ra", "Remove the car") : t("Chèn một chiếc xe", "Insert a car"); }
    say(); v.draw(1400);
  });
  if (reduce) { v.spin = false; const b = fig.querySelector('[data-act="spin"]'); b.setAttribute("aria-pressed", "false"); b.textContent = t("Xoay tiếp", "Keep turning"); }
}

// cách làm: scene đi theo bước đang đọc (cuộn tới, hoặc bấm số trên scene); mỗi giá trị trượt dần về đích nên cuộn ngược thì chạy ngược
const STEP_CAP = EN
  ? ["A car taken from another scene, its label box intact. The faint box marks where it will go.", "Set down in the lane: turned to the lane heading, its bottom on the ground.", "10 mm/h rain: far points thin out, clutter near the sensor grows.", "The checker passes all five checks; the scene is ready to export to CVAT."]
  : ["Xe lấy từ một scene khác, còn nguyên hộp nhãn. Khung mờ là chỗ sẽ đặt.", "Đặt xuống làn đường: xoay theo hướng làn, đáy chạm mặt đất.", "Mưa 10 mm/h: điểm ở xa rơi bớt, nhiễu gần cảm biến tăng.", "Checker cho qua cả năm phép; scene sẵn sàng xuất sang CVAT."];
function how(L) {
  const fig = document.getElementById("how-stage"), cv = fig.querySelector("canvas"), checks = fig.querySelector(".checks"), cap = fig.querySelector("figcaption");
  const pick = fig.querySelector(".step-pick"), items = [...document.querySelectorAll(".steps [data-step]")], box = L.car.box, carSkip = inBox(box);
  const cur = { place: 0, wet: 0 }, goal = { place: 0, wet: 0 };
  let step = -1, last = 0;
  const narrow = matchMedia("(max-width: 60rem)").matches;   // điện thoại: scene dính trên đầu, bước đọc ở nửa dưới
  const v = view(cv, { az: -2.3, el: 0.55, dist: 22, target: [0, 5, -1.2], fov: 1.0, cy: 0.52 }, (g, P, now) => {
    const dt = Math.min(now - (last || now), 50); last = now;
    for (const k in cur) cur[k] = reduce ? goal[k] : cur[k] + (goal[k] - cur[k]) * Math.min(1, dt / 220);
    const out = 1 - ease(cur.place), wet = cur.wet, bg = 0.35 + 0.65 * (1 - out);
    const dx = 5 * out, dy = -3 * out, dz = 4.5 * out, rot = 1.4 * out, c = Math.cos(rot), sn = Math.sin(rot);
    const tf = (x, y, z) => { const ux = x - box.x, uy = y - box.y; return [box.x + c * ux - sn * uy + dx, box.y + sn * ux + c * uy + dy, z + dz]; };
    if (wet < 1) dots(g, P, L.bg.pts, { alpha: bg * (1 - wet), fade: 90 });
    if (wet > 0) dots(g, P, L.rain10.pts, { alpha: bg * wet, skip: carSkip, fade: 90 });
    if (out > 0.02) { g.setLineDash([4, 4]); g.globalAlpha = out; cuboid(g, P, box, C.muted); g.setLineDash([]); g.globalAlpha = 1; }
    dots(g, P, L.car.pts, { color: C.acc, tf, size: 1.2 });
    cuboid(g, P, { ...box, x: box.x + dx, y: box.y + dy, z: box.z + dz, yaw: box.yaw + rot }, C.acc);
    if (wet > 0.01) rain(g, P, now, wet);
  });
  const go = (k) => {
    if (k === step) return; step = k;
    goal.place = +(k >= 1); goal.wet = +(k >= 2);
    checks.hidden = k < 3; checks.classList.remove("in"); if (k >= 3) requestAnimationFrame(() => checks.classList.add("in"));
    items.forEach((li, i) => li.classList.toggle("on", i === k));
    pick.querySelectorAll("button").forEach((b, i) => b.setAttribute("aria-pressed", i === k));
    cap.textContent = STEP_CAP[k]; v.draw(1600);
  };
  const io = new IntersectionObserver((es) => es.forEach((e) => e.isIntersecting && go(+e.target.dataset.step)), { rootMargin: narrow ? "-72% 0px -18% 0px" : "-40% 0px -50% 0px" });
  items.forEach((li) => io.observe(li));
  pick.hidden = false; fig.classList.add("live");
  pick.addEventListener("click", (e) => { const b = e.target.closest("button"); if (!b) return; const k = +b.dataset.step;
    go(k); items[k].scrollIntoView({ block: narrow ? "end" : "center", behavior: reduce ? "auto" : "smooth" }); });
  go(0);
}

// trò chơi: bẫy thật của checker (out_nusc/traps) và vật sạch của P1
const WHY = EN ? { E1_overlap: "overlaps another box", E2_off_road: "leaves the road surface", E3_float: "floating: its bottom is more than 0.45 m above the ground", E3_sink: "sinking: its bottom is more than 0.25 m below the ground", E4_occupied: "the spot already holds an object", E5_empty: "no visible points left" } : { E1_overlap: "chồng lên hộp khác", E2_off_road: "ra ngoài mặt đường", E3_float: "lơ lửng: đáy cao hơn mặt đất quá 0,45 m", E3_sink: "chìm: đáy thấp hơn mặt đất quá 0,25 m", E4_occupied: "chỗ đặt vốn có vật cản", E5_empty: "không còn điểm nào nhìn thấy" };
const LABEL = EN ? {} : { car: "ô tô", pedestrian: "người đi bộ", truck: "xe tải" };
function game(L, games) {
  const root = document.getElementById("thu-bat-loi"), cv = root.querySelector("canvas"), $ = (k) => root.querySelector(`[data-g="${k}"]`);
  const order = [4, 0, 5, 3, 1, 6, 2].filter((i) => games[i]).map((i) => games[i]);
  let i = 0, you = 0, done = false, answered = null;
  const v = view(cv, { az: 0, el: 0.32, dist: 12, target: [0, 0, 0], fov: 1.3, cy: 0.58 }, (g, P) => {
    const r = order[i], hit = inBox({ ...r.box, z: r.box.z, height: r.box.height + 0.24 });
    dots(g, P, L[r.layer].pts, { size: 1.3, skip: answered === null ? undefined : hit });
    if (answered !== null) dots(g, P, L[r.layer].pts, { size: 1.5, color: r.codes.length ? C.bad : C.acc, skip: (x, y, z) => !hit(x, y, z) });
    cuboid(g, P, r.box, answered === null ? C.ink : r.codes.length ? C.bad : C.acc);
  });
  const show = () => {
    const r = order[i]; answered = null;
    v.target = [r.box.x, r.box.y, r.box.z]; v.az = Math.atan2(-r.box.y, -r.box.x) + 0.7; v.el = 0.3; v.dist = Math.max(9, r.box.length * 2.4);
    $("round").textContent = t(`Vòng ${i + 1}/${order.length}`, `Round ${i + 1}/${order.length}`);
    $("q").textContent = t(`Một ${LABEL[r.label] || r.label} cách cảm biến ${nf.format(r.dist_m)} m, ${nf.format(r.n_pts)} điểm. Hộp này hợp lệ không?`, `A ${r.label} ${nf.format(r.dist_m)} m from the sensor, ${nf.format(r.n_pts)} points. Is this box valid?`);
    $("a").textContent = ""; $("next").hidden = true; root.querySelectorAll("[data-ans]").forEach((b) => (b.disabled = false));
    v.draw(300);
  };
  root.addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.ans && answered === null) {
      const r = order[i], bad = r.codes.length > 0; answered = b.dataset.ans;
      const right = (answered === "bad") === bad; you += right;
      $("score").textContent = t(`Bạn ${you}, checker ${i + 1}`, `You ${you}, checker ${i + 1}`);
      $("a").textContent = (right ? t("Đúng. ", "Right. ") : t("Chưa đúng. ", "Not quite. ")) + (bad ? t("Checker chặn: ", "The checker blocks it: ") + r.codes.map((c) => WHY[c]).join("; ") + "." : t(`Checker cho qua: đáy cách mặt đất ${nf.format(r.gap_m)} m, không chạm hộp nào.`, `The checker passes it: its bottom is ${nf.format(r.gap_m)} m from the ground and it touches no other box.`));
      root.querySelectorAll("[data-ans]").forEach((x) => (x.disabled = true));
      $("next").hidden = false; $("next").textContent = i + 1 < order.length ? t("Vòng tiếp", "Next round") : t("Chơi lại", "Play again"); $("next").focus();
      v.draw(300);
    } else if (b.dataset.g === "next") {
      if (i + 1 < order.length) { i++; show(); return; }
      $("a").textContent = t(`Bạn đúng ${you}/${order.length}. Trên toàn bộ bộ thử, checker bắt 235/236 lỗi cài sẵn.`, `You got ${you}/${order.length}. Across the full test set, the checker catches 235 of 236 planted errors.`);
      i = 0; you = 0; $("score").textContent = t("Bạn 0, checker 0", "You 0, checker 0"); setTimeout(show, 2500);
    }
  });
  show();
}

// phòng thử thời tiết: nhìn từ trên xuống, kéo thanh trượt đổi lớp đã tính sẵn bằng weather.py
function lab(L) {
  const root = document.getElementById("thoi-tiet"), cv = root.querySelector("canvas"), range = root.querySelector("input[type=range]");
  const dry = t("Trời khô", "Dry"), rn = t("Mưa", "Rain"), fg = t("Sương, tầm nhìn", "Fog, visibility");
  const STEPS = { rain: [["dry", dry], ["rain5", `${rn} 5 mm/h`], ["rain10", `${rn} 10 mm/h`], ["rain25", `${rn} 25 mm/h`], ["rain50", `${rn} 50 mm/h`]],
                  fog: [["dry", dry], ["fog150", `${fg} 150 m`], ["fog60", `${fg} 60 m`], ["fog30", `${fg} 30 m`]] };
  let mode = "rain", cur = "dry", prev = "dry", at = 0;
  const layer = (k) => (k === "dry" ? L.bg : L[k]);
  const v = view(cv, { az: -Math.PI / 2, el: 1.5, dist: 60, target: [0, 0, -1], fov: 0.82, cy: 0.5 }, (g, P, now) => {
    for (const r of [10, 25, 45]) { g.strokeStyle = r === 25 ? C.muted : C.rule; g.lineWidth = 1; g.beginPath();
      for (let a = 0; a <= 64; a++) { const q = P(r * Math.cos(a / 10.18), r * Math.sin(a / 10.18), -1.8); if (q) a ? g.lineTo(q[0], q[1]) : g.moveTo(q[0], q[1]); } g.stroke(); }
    const k = reduce ? 1 : clamp((now - at) / 500);
    const o = { fade: 400, near: 110 };
    if (k < 1) dots(g, P, layer(prev).pts, { ...o, alpha: 1 - k });
    dots(g, P, layer(cur).pts, { ...o, alpha: k });
    const ca = (prev === "dry" ? 1 - k : 0) + (cur === "dry" ? k : 0);   // lớp "dry" là nền không có xe; các lớp thời tiết đã gồm xe
    if (ca > 0) dots(g, P, L.car.pts, { ...o, alpha: ca });
  });
  const set = () => {
    const [k, label] = STEPS[mode][range.value]; prev = cur; cur = k; at = performance.now();
    const m = L[k]; root.querySelector('[data-w="label"]').textContent = label;
    root.querySelector('[data-w="far"]').textContent = nf.format(m.far); root.querySelector('[data-w="near"]').textContent = nf.format(m.near);
    v.draw(600);
  };
  range.addEventListener("input", set);
  root.querySelectorAll("input[name=wx]").forEach((r) => r.addEventListener("change", () => { mode = r.value; range.max = STEPS[mode].length - 1; range.value = 0; set(); }));
  v.draw();
}

// số đếm lên khi cuộn tới (bài toán)
function counters() {
  if (reduce) return;
  const io = new IntersectionObserver((es) => es.forEach((e) => {
    if (!e.isIntersecting) return; io.unobserve(e.target);
    const el = e.target, end = +el.textContent, t0 = performance.now();
    const step = (now) => { const k = ease((now - t0) / 900); el.textContent = Math.round(end * k); if (k < 1) requestAnimationFrame(step); };
    requestAnimationFrame(step);
  }), { threshold: 0.6 });
  document.querySelectorAll("[data-count]").forEach((el) => io.observe(el));
}

// thanh trên đầu: ô của phần đang đọc được khoanh như ô đang chọn trong bảng tính; mục lục bấm xong thì đóng
function nav() {
  const links = [...document.querySelectorAll(".nav nav a, .toc a")], toc = document.getElementById("toc");
  const io = new IntersectionObserver((es) => es.forEach((e) => {
    if (!e.isIntersecting) return;
    links.forEach((a) => a.hash === "#" + e.target.id ? a.setAttribute("aria-current", "location") : a.removeAttribute("aria-current"));
  }), { rootMargin: "-45% 0px -50% 0px" });
  document.querySelectorAll("main section[id]").forEach((el) => io.observe(el));
  toc.addEventListener("click", (e) => { if (e.target.closest("a")) toc.hidePopover(); });
  document.querySelector(".lang a")?.addEventListener("click", (e) => { e.currentTarget.hash = location.hash; });   // đổi ngôn ngữ mà vẫn ở phần đang đọc
}

counters(); nav();
main().catch((e) => { console.error(e); document.documentElement.classList.add("no-data"); });
