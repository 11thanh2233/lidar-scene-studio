/**
 * Scan: một xe mang cảm biến LiDAR trên nóc, quanh nó là các vòng điểm trên mặt đất. Con trỏ
 * xoay hướng quét: điểm trong quạt quét sáng lên; vật đã chèn sáng khi quạt quét trúng nó, và
 * phần đất sau vật (bóng che, tia không tới) luôn tối. Lúc nghỉ, quạt chĩa vào vật.
 * Thanh trượt là độ rộng quạt, tính bằng độ.
 */
const {
  Cam, clamp, facing, fit, prism, proj, rings, rrect, ringAt, run, hull, poly, open, unproj,
  spring, stepS, flatDot, mk, place, pointer, put, register, disposer, solid,
} = HL;

const EXT = 62, CAR = [-18, -6], BOX = [4, -29, 18, -17], BOXH = 15;
const S0 = [CAR[0] - 1, CAR[1]];   // tâm cảm biến, trên nóc cabin
const wrap = (a) => Math.atan2(Math.sin(a), Math.cos(a));

/** Tia từ cảm biến tới điểm (x, y) có cắt hộp vật không: phép thử slab trên mặt đất. */
function shadowed(x, y) {
  let t0 = 0, t1 = 1;
  const d = [x - S0[0], y - S0[1]];
  for (let k = 0; k < 2; k++) {
    if (Math.abs(d[k]) < 1e-9) { if (S0[k] < BOX[k] || S0[k] > BOX[k + 2]) return false; continue; }
    let a = (BOX[k] - S0[k]) / d[k], b = (BOX[k + 2] - S0[k]) / d[k];
    if (a > b) [a, b] = [b, a];
    t0 = Math.max(t0, a); t1 = Math.min(t1, b);
    if (t0 > t1) return false;
  }
  return true;
}

/** Khối thu nhỏ dần lên trên (cabin): hai vòng, đỉnh nhỏ hơn chân. */
function taper(P, front, parent, foot, top, b, z0, z1) {
  const inner = rrect(top.x0 + b, top.y0 + b, top.x1 - b, top.y1 - b, top.r - b, 4);
  const f = rrect(foot.x0, foot.y0, foot.x1, foot.y1, foot.r, 4), t = rrect(top.x0, top.y0, top.x1, top.y1, top.r, 4);
  put(solid(parent), { sil: poly(hull(ringAt(P, f, z0).concat(ringAt(P, t, z1)))), crease: open(ringAt(P, run(inner, front), z1)) });
}

function mount({ stage, svg, read }, value) {
  const bag = disposer();
  const C = Cam(45, 0.5, 1.86);
  fit(C, [[-EXT, -EXT, -5], [EXT, EXT, -5], [EXT, -EXT, -5], [-EXT, EXT, -5], [CAR[0], CAR[1], 22]], 200, 166);
  const P = proj(C), front = facing(C);
  let W = (value * Math.PI) / 180;

  const g = mk("g", {}, svg);
  const [pr, pi] = rings(-EXT, -EXT, EXT, EXT, 14, 2.2);
  put(solid(g), prism(P, front, pr, pi, -5, 0));

  // Các vòng điểm: nằm trên đất nên vẽ trước mọi khối; bỏ chỗ dưới xe và dưới vật.
  const dots = [];
  for (const r of [16, 25, 34, 43, 52]) {
    const n = Math.round((2 * Math.PI * r) / 6.2);
    for (let k = 0; k < n; k++) {
      const th = (k / n) * 2 * Math.PI + r * 0.07, x = S0[0] + r * Math.cos(th), y = S0[1] + r * Math.sin(th);
      if (Math.abs(x) > EXT - 5 || Math.abs(y) > EXT - 5) continue;
      if (x > BOX[0] - 2 && x < BOX[2] + 2 && y > BOX[1] - 2 && y < BOX[3] + 2) continue;
      const el = flatDot(g, C, 0.85, "dot off");
      place(el, P(x, y, 0));
      dots.push({ el, th, dark: shadowed(x, y), cls: "dot off" });
    }
  }

  // Xe: bốn bánh nằm dưới gầm (chỉ lộ phần dưới thân), thân, cabin thu nhỏ, cảm biến tròn trên nóc.
  const [cx, cy] = CAR;
  const wheel = (x, y) => { const [a, b] = rings(x - 3.6, y - 1.8, x + 3.6, y + 1.8, 1.8, 0.6); put(solid(g), prism(P, front, a, b, 0, 4)); };
  for (const [dx, dy] of [[-10, -6], [10, -6], [-10, 6], [10, 6]]) wheel(cx + dx, cy + dy);
  const [br, bi] = rings(cx - 17, cy - 8.5, cx + 17, cy + 8.5, 5, 1.3);
  put(solid(g), prism(P, front, br, bi, 3, 11));
  taper(P, front, g, { x0: cx - 9, y0: cy - 7, x1: cx + 7, y1: cy + 7, r: 4 }, { x0: cx - 7, y0: cy - 5.5, x1: cx + 4, y1: cy + 5.5, r: 3 }, 1, 11, 17.5);
  const [sr, si] = rings(S0[0] - 2.6, S0[1] - 2.6, S0[0] + 2.6, S0[1] + 2.6, 2.6, 0.8);
  put(solid(g), prism(P, front, sr, si, 17.5, 21));

  // Vật đã chèn: một khối bo góc, sáng khi quạt quét trúng.
  const [or, oi] = rings(BOX[0], BOX[1], BOX[2], BOX[3], 2.4, 1.1);
  const obj = solid(g);
  put(obj, prism(P, front, or, oi, 0, BOXH));

  const toBox = Math.atan2((BOX[1] + BOX[3]) / 2 - S0[1], (BOX[0] + BOX[2]) / 2 - S0[0]);
  const boxHalf = Math.atan2(Math.hypot(BOX[2] - BOX[0], BOX[3] - BOX[1]) / 2, Math.hypot((BOX[0] + BOX[2]) / 2 - S0[0], (BOX[1] + BOX[3]) / 2 - S0[1]));
  const az = spring(toBox, { eps: 0.002 });
  let drawn = NaN, over = null;

  function draw() {
    const a = az.x;
    if (a === drawn) return;
    drawn = a;
    for (const d of dots) {
      const off = Math.abs(wrap(d.th - a));
      const cls = d.dark ? "dot off" : off < W / 2 ? "dot" : off < W ? "dot m" : "dot off";
      if (cls !== d.cls) { d.cls = cls; d.el.setAttribute("class", cls); }
    }
    obj.sil.classList.toggle("hi", Math.abs(wrap(toBox - a)) < W / 2 + boxHalf * 0.5);
  }

  const B = register(stage, (dt) => { const m = stepS(az, dt); draw(); return m; });
  bag.add(B.unregister);

  function retarget() {
    const want = over ? Math.atan2(over[1] - S0[1], over[0] - S0[0]) : toBox;
    az.t = az.x + wrap(want - az.x);   // đi đường ngắn nhất quanh vòng
    const deg = Math.round((((want * 180) / Math.PI) + 360) % 360);
    read.textContent = !over ? "rest" : Math.abs(wrap(toBox - want)) < W / 2 + boxHalf * 0.5 ? `vật ${deg}°` : `${deg}°`;
    B.wake();
  }

  bag.add(pointer(stage, {
    move: (p) => { const q = unproj(C, p[0], p[1], 0); over = [clamp(q[0], -EXT, EXT), clamp(q[1], -EXT, EXT)]; retarget(); },
    leave: () => { over = null; retarget(); },
  }));
  bag.add(() => svg.replaceChildren());

  return {
    set: (v) => { W = (v * Math.PI) / 180; drawn = NaN; draw(); },
    destroy: bag.dispose,
  };
}

hairline({
  name: "scan",
  means: "Cảm biến trên nóc xe quét theo con trỏ; vật chèn sáng khi bị quét trúng, đất sau vật là bóng che.",
  rules: [1, 4, 5, 6],
  range: [24, 44, 80],
  tour: [[300, 150], [110, 150], [200, 250], null],
  mount,
});
