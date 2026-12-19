/* view3d.js: the 3D viewport. It only draws and reports gestures; the document lives in store.js.
   Coordinates are the sensor's: metres, z up. Points arrive as [x, y, height above ground, owner].
   Navigation: left-drag orbits, right-drag pans along the ground, wheel zooms to the cursor. Rendering is on demand, not a loop. */
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { LineSegments2 } from "three/addons/lines/LineSegments2.js";
import { LineSegmentsGeometry } from "three/addons/lines/LineSegmentsGeometry.js";
import { LineMaterial } from "three/addons/lines/LineMaterial.js";

const SIZES = [["bus", [11, 2.9, 3.4]], ["trailer", [10, 2.6, 3.6]], ["truck", [7.5, 2.6, 3]], ["construction", [6, 2.8, 3]], ["car", [4.6, 1.9, 1.6]], ["motor", [2.1, 0.8, 1.5]],
  ["bicycle", [1.8, 0.6, 1.4]], ["cycl", [1.8, 0.6, 1.4]], ["ped", [0.7, 0.7, 1.75]], ["child", [0.5, 0.5, 1.2]], ["buffalo", [2.4, 0.9, 1.5]], ["cow", [2.2, 0.8, 1.4]], ["barrier", [2, 0.5, 1]], ["cone", [0.4, 0.4, 0.7]]];
export const sizeOf = (label) => (SIZES.find(([k]) => String(label).toLowerCase().includes(k)) || [0, [1.4, 0.9, 1.2]])[1];

/* Any CSS colour (tokens are oklch) -> THREE.Color in the renderer's working space. */
const probe = new OffscreenCanvas(1, 1).getContext("2d", { willReadFrequently: true });
function cssColor(name) {
  probe.clearRect(0, 0, 1, 1);
  probe.fillStyle = getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#888";
  probe.fillRect(0, 0, 1, 1);
  const [r, g, b] = probe.getImageData(0, 0, 1, 1).data;
  return new THREE.Color().setRGB(r / 255, g / 255, b / 255, THREE.SRGBColorSpace);
}

export function createView(canvas, badges, cb) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
  const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(50, 1, 0.5, 800);
  camera.up.set(0, 0, 1);
  const controls = new OrbitControls(camera, canvas);
  Object.assign(controls, { screenSpacePanning: false, maxPolarAngle: 1.52, minDistance: 3, maxDistance: 260, zoomToCursor: true, zoomSpeed: 1.4 });
  controls.mouseButtons = { LEFT: THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.DOLLY, RIGHT: THREE.MOUSE.PAN };

  let C = {}, forward = 1, top = false, tool = "select", ghostLabel = "", data = null, sel = null, dirty = true, drag = null, pathA = null, hoverId = null;
  const world = new THREE.Group(), fixed = new THREE.Group(), boxes = new THREE.Group(), objs = new THREE.Group(), overlay = new THREE.Group(), rays = new THREE.Group();
  scene.add(fixed, world, boxes, objs, overlay, rays);
  let proxies = [];

  const mat = (color, o = {}) => new THREE.LineBasicMaterial({ color, transparent: o.opacity != null, opacity: o.opacity ?? 1, depthTest: o.depthTest ?? true });
  const lineSegs = (verts, material) => new THREE.LineSegments(new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute(verts, 3)), material);
  const dispose = (g) => { g.traverse((o) => { o.geometry?.dispose(); if (o.material?.map) o.material.map.dispose(); o.material?.dispose?.(); }); g.clear(); };

  const DASH = 1.2, GAP = 2.3;   // bright dash and dark gap of a moving ray, metres
  let dashes = null, raySpeed = () => 14, phase = 0, last = 0;
  function flow(now) {
    const m = dashes && dashes.material;
    if (!m || m.userData.at === now) return;   // a redraw mid-flight ends the old loop: never two loops at once
    m.userData.at = now;
    phase = (phase + Math.min(now - last, 100) / 1000 * raySpeed()) % (DASH + GAP);   // accumulated per frame, so changing the speed does not make the dashes jump
    last = now; m.dashOffset = -phase; m.resolution.set(canvas.clientWidth, canvas.clientHeight);
    renderer.render(scene, camera);
    requestAnimationFrame(flow);
  }

  /* 12 edges of a yawed box, as a flat vertex list. */
  function boxVerts(b, out = []) {
    const c = Math.cos(b.yaw), s = Math.sin(b.yaw), hl = b.length / 2, hw = b.width / 2, z0 = b.base ?? 0, z1 = z0 + (b.height ?? 1.5);
    const k = [[hl, hw], [hl, -hw], [-hl, -hw], [-hl, hw]].map(([u, v]) => [b.x + u * c - v * s, b.y + u * s + v * c]);
    for (let i = 0; i < 4; i++) {
      const [ax, ay] = k[i], [bx, by] = k[(i + 1) % 4];
      out.push(ax, ay, z0, bx, by, z0, ax, ay, z1, bx, by, z1, ax, ay, z0, ax, ay, z1);
    }
    return out;
  }
  const footprint = (b, color, opacity) => {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(b.length, b.width), new THREE.MeshBasicMaterial({ color, transparent: true, opacity, depthWrite: false, side: THREE.DoubleSide }));
    m.position.set(b.x, b.y, (b.base ?? 0) + 0.03); m.rotation.z = b.yaw;
    return m;
  };

  function theme() {
    C = { bg: cssColor("--color-paper"), lo: cssColor("--point-lo"), mid: cssColor("--point-mid"), hi: cssColor("--point-hi"), ok: cssColor("--ok"), bad: cssColor("--color-error"),
      real: cssColor("--color-real"), rule: cssColor("--color-rule-2"), ink: cssColor("--color-ink"), muted: cssColor("--color-muted") };
    scene.background = C.bg;
    dispose(fixed);
    const ring = [];
    for (let r = 10; r <= 60; r += 10) for (let i = 0; i < 96; i++) { const a = i / 96 * 2 * Math.PI, b = (i + 1) / 96 * 2 * Math.PI; ring.push(r * Math.cos(a), r * Math.sin(a), 0, r * Math.cos(b), r * Math.sin(b), 0); }
    fixed.add(lineSegs(ring, mat(C.rule, { opacity: 0.55 })));
    const ego = boxVerts({ x: 0, y: 0, yaw: Math.PI / 2, length: 4.1, width: 1.85, base: 0, height: 1.5 });
    ego.push(0, forward * 2.05, 0.75, 0, forward * 4.2, 0.75);   // nose line: which way the car drives
    fixed.add(lineSegs(ego, mat(C.ink)));
    rebuild();
  }

  /* ---- scene content */
  function setScene(d) {   // { points, objects, real, dropped, zones, marks, showZones }
    data = d;
    rebuild();
  }
  function rebuild() {
    dispose(world); dispose(boxes); dispose(objs); proxies = [];
    clearBadges();
    if (!data) return draw();
    const p = data.points, n = p.length / 4, pos = new Float32Array(n * 3), col = new Float32Array(n * 3);
    const lut = Array.from({ length: 64 }, (_, i) => { const k = i / 63; return k < 0.5 ? C.lo.clone().lerp(C.mid, k * 2) : C.mid.clone().lerp(C.hi, k * 2 - 2 + 1); });
    const tint = (data.objects || []).map((o) => (o.state === "err" ? C.bad : C.ok));
    for (let i = 0; i < n; i++) {
      const h = p[i * 4 + 2], own = p[i * 4 + 3];
      pos[i * 3] = p[i * 4]; pos[i * 3 + 1] = p[i * 4 + 1]; pos[i * 3 + 2] = h;
      const c = own > 0 ? (tint[data.owner?.[own - 1] ?? -1] || C.ok) : lut[Math.max(0, Math.min(63, Math.round((h + 0.1) / 3.2 * 63)))];
      col[i * 3] = c.r; col[i * 3 + 1] = c.g; col[i * 3 + 2] = c.b;
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(pos, 3)); g.setAttribute("color", new THREE.BufferAttribute(col, 3));
    world.add(new THREE.Points(g, new THREE.PointsMaterial({ size: 2, sizeAttenuation: false, vertexColors: true })));

    if (data.zones && data.showZones) {   // where a vehicle (1) or only a pedestrian (2) can be placed, 1 m cells
      const px = new Uint8Array(120 * 120 * 4), a = C.ok, w = C.mid;
      for (let xi = 0; xi < 120; xi++) for (let yi = 0; yi < 120; yi++) {
        const z = data.zones[xi * 120 + yi], o = (yi * 120 + xi) * 4, c = z === 1 ? a : w;
        if (z) { px[o] = c.r * 255; px[o + 1] = c.g * 255; px[o + 2] = c.b * 255; px[o + 3] = z === 1 ? 34 : 26; }
      }
      const tex = new THREE.DataTexture(px, 120, 120); tex.magFilter = THREE.NearestFilter; tex.needsUpdate = true;
      const plane = new THREE.Mesh(new THREE.PlaneGeometry(120, 120), new THREE.MeshBasicMaterial({ map: tex, transparent: true, depthWrite: false }));
      plane.position.z = 0.01; world.add(plane);
    }
    const marks = [];
    for (const kind of ["lane_divider", "road_divider", "crossing"]) for (const line of data.marks?.[kind] || []) for (let i = 0; i + 1 < line.length; i++) marks.push(line[i][0], line[i][1], 0.02, line[i + 1][0], line[i + 1][1], 0.02);
    if (marks.length) world.add(lineSegs(marks, mat(C.muted, { opacity: 0.5 })));

    const real = []; for (const b of data.real || []) boxVerts(b, real);
    if (real.length) boxes.add(lineSegs(real, mat(C.real, { opacity: 0.75 })));
    const gone = []; for (const b of data.dropped || []) boxVerts(b, gone);
    if (gone.length) { const l = lineSegs(gone, new THREE.LineDashedMaterial({ color: C.real, dashSize: 0.4, gapSize: 0.3, transparent: true, opacity: 0.6 })); l.computeLineDistances(); boxes.add(l); }
    for (const o of data.objects || []) objs.add(buildObject(o));
    draw();
  }

  /* One inserted object: wire box (or a marker when the engine could not place it), heading line, hit proxy, rotate handle. */
  function buildObject(o) {
    const g = new THREE.Group(), isSel = o.id === sel, color = o.state === "err" || o.state === "failed" ? C.bad : C.ok;
    g.userData = o;
    if (o.state === "failed" || o.state === "wait") {
      const [l, w, h] = sizeOf(o.label), b = { ...o, length: l, width: w, height: h, base: 0, yaw: o.yaw ?? forward * Math.PI / 2 };
      const line = lineSegs(boxVerts(b), new THREE.LineDashedMaterial({ color: isSel ? C.ink : o.state === "failed" ? C.bad : C.muted, dashSize: 0.35, gapSize: 0.25 }));
      line.computeLineDistances(); g.add(line);
      if (o.state === "failed") g.add(lineSegs([o.x - 0.6, o.y - 0.6, 0.05, o.x + 0.6, o.y + 0.6, 0.05, o.x - 0.6, o.y + 0.6, 0.05, o.x + 0.6, o.y - 0.6, 0.05], mat(C.bad)));
      Object.assign(o, { length: l, width: w, height: h, base: 0, drawYaw: b.yaw });
    } else {
      const m = o.pending ? new THREE.LineDashedMaterial({ color: isSel ? C.ink : color, dashSize: 0.5, gapSize: 0.3 }) : mat(isSel ? C.ink : color);
      const line = lineSegs(boxVerts(o), m); if (o.pending) line.computeLineDistances();
      g.add(line, footprint(o, color, isSel ? 0.34 : 0.14));
      o.drawYaw = o.yaw;
    }
    const yaw = o.drawYaw, hl = o.length / 2, z = (o.base ?? 0) + Math.min(o.height ?? 1.5, 1.2) / 2, tip = hl + Math.max(0.9, hl * 0.5);
    g.add(lineSegs([o.x, o.y, z, o.x + Math.cos(yaw) * tip, o.y + Math.sin(yaw) * tip, z], mat(isSel ? C.ink : color)));
    if (o.id != null) {
      const proxy = new THREE.Mesh(new THREE.BoxGeometry(Math.max(o.length, 0.9), Math.max(o.width, 0.9), Math.max(o.height ?? 1.5, 1)), new THREE.MeshBasicMaterial({ visible: false }));
      proxy.position.set(o.x, o.y, (o.base ?? 0) + (o.height ?? 1.5) / 2); proxy.rotation.z = yaw; proxy.userData = { id: o.id };
      g.add(proxy); proxies.push(proxy);
      if (isSel && cb.onRotate) {
        const knob = new THREE.Mesh(new THREE.SphereGeometry(0.28, 12, 8), new THREE.MeshBasicMaterial({ color: C.ink }));
        knob.position.set(o.x + Math.cos(yaw) * tip, o.y + Math.sin(yaw) * tip, z); knob.userData = { id: o.id, handle: true };
        g.add(knob); proxies.push(knob);
      }
    }
    return g;
  }
  const objectGroup = (id) => objs.children.find((g) => g.userData.id === id);
  function redrawObject(o) { const old = objectGroup(o.id); if (old) { proxies = proxies.filter((p) => p.parent !== old); dispose(old); objs.remove(old); } objs.add(buildObject(o)); draw(); }

  /* ---- badges: the number of each inserted object, as HTML over the canvas */
  function clearBadges() { badges.replaceChildren(); }
  function placeBadges() {
    const list = data?.objects || [], w = canvas.clientWidth, h = canvas.clientHeight, v = new THREE.Vector3();
    while (badges.children.length < list.length) badges.append(document.createElement("b"));
    while (badges.children.length > list.length) badges.lastChild.remove();
    list.forEach((o, i) => {
      const n = badges.children[i], g = objectGroup(o.id), off = g ? g.position : { x: 0, y: 0 };
      v.set(o.x + off.x, o.y + off.y, (o.base ?? 0) + (o.height ?? 1.5) + 0.3).project(camera);
      n.hidden = v.z > 1 || Math.abs(v.x) > 1.05 || Math.abs(v.y) > 1.05;
      n.textContent = o.n; n.dataset.state = o.state; n.toggleAttribute("data-sel", o.id === sel); n.toggleAttribute("data-pending", !!o.pending);
      n.style.transform = `translate(${(v.x + 1) / 2 * w}px, ${(1 - v.y) / 2 * h}px) translate(-50%, -100%)`;
    });
  }

  /* ---- render on demand */
  function draw() { if (!dirty) { dirty = true; requestAnimationFrame(() => { dirty = false; renderer.render(scene, camera); placeBadges(); }); } }
  dirty = false;
  controls.addEventListener("change", () => { draw(); cb.onCamera?.(); });
  new ResizeObserver(() => {
    const w = canvas.clientWidth, h = canvas.clientHeight; if (!w || !h) return;   // the canvas, not the stage: in split view each takes half
    renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix(); draw();
  }).observe(canvas);

  /* ---- camera */
  function home() {
    controls.target.set(0, forward * 10, 0);
    if (top) camera.position.set(0, forward * 10 - forward * 0.01, 95); else camera.position.set(0, -forward * 38, 30);
    controls.update(); draw();
  }
  function setTop(on) {
    top = on;
    const t = controls.target, d = camera.position.distanceTo(t);
    controls.enableRotate = !on;
    controls.mouseButtons.LEFT = on ? THREE.MOUSE.PAN : THREE.MOUSE.ROTATE;
    if (on) camera.position.set(t.x, t.y - forward * 0.01, Math.max(40, d)); else camera.position.set(t.x, t.y - forward * d * 0.78, d * 0.62);
    controls.update(); draw();
  }
  function focus(o, dist = 24) {
    const d = Math.min(camera.position.distanceTo(controls.target), dist), dir = camera.position.clone().sub(controls.target).normalize();
    controls.target.set(o.x, o.y, 0); camera.position.copy(controls.target).addScaledVector(dir, Math.max(d, 12));
    controls.update(); draw();
  }

  /* Frame a set of objects together with the ego vehicle, keeping the viewing direction. */
  function fit(list) {
    if (!list.length) return home();
    const xs = [0, ...list.map((o) => o.x)], ys = [0, ...list.map((o) => o.y)];
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const dir = camera.position.clone().sub(controls.target).normalize();
    controls.target.set((x0 + x1) / 2, (y0 + y1) / 2, 0);
    camera.position.copy(controls.target).addScaledVector(dir, Math.max(36, Math.max(x1 - x0, y1 - y0) * 1.25 + 24));
    controls.update(); draw();
  }

  /* ---- gestures */
  const ray = new THREE.Raycaster(), groundPlane = new THREE.Plane(new THREE.Vector3(0, 0, 1), 0), ndc = new THREE.Vector2();
  const aim = (e) => { const r = canvas.getBoundingClientRect(); ndc.set((e.clientX - r.left) / r.width * 2 - 1, -(e.clientY - r.top) / r.height * 2 + 1); ray.setFromCamera(ndc, camera); };
  const groundAt = (e) => { aim(e); const p = new THREE.Vector3(); return ray.ray.intersectPlane(groundPlane, p) && Math.max(Math.abs(p.x), Math.abs(p.y)) < 400 ? p : null; };
  const hit = (e) => { aim(e); const hits = ray.intersectObjects(proxies, false); return (hits.find((h) => h.object.userData.handle) || hits[0])?.object.userData || null; };
  const far = (e) => Math.hypot(e.clientX - drag.cx, e.clientY - drag.cy) > 6;

  function setGhost(p, yaw, label = ghostLabel) {
    dispose(overlay);
    if (p) {
      const [l, w, h] = sizeOf(label), b = { x: p.x, y: p.y, yaw: yaw ?? forward * Math.PI / 2, length: l, width: w, height: h, base: 0 };
      const line = lineSegs(boxVerts(b), new THREE.LineDashedMaterial({ color: C.ink, dashSize: 0.3, gapSize: 0.2 })); line.computeLineDistances();
      overlay.add(line, lineSegs([b.x, b.y, 0.5, b.x + Math.cos(b.yaw) * (l / 2 + 1.2), b.y + Math.sin(b.yaw) * (l / 2 + 1.2), 0.5], mat(C.ink)));
    }
    if (pathA) overlay.add(lineSegs([pathA.x, pathA.y, 0.1, pathA.x, pathA.y, 2.2, ...(p ? [pathA.x, pathA.y, 0.1, p.x, p.y, 0.1] : [])], mat(C.ok)));
    draw();
  }

  canvas.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    canvas.focus({ preventScroll: true });
    drag = { cx: e.clientX, cy: e.clientY, moved: false, kind: "orbit" };
    if (e.altKey) return;   // Alt-drag always moves the camera, whatever the tool
    if (tool === "place" || tool === "path") {
      const p = groundAt(e); if (!p) return;
      Object.assign(drag, { kind: tool, p, yaw: null }); controls.enabled = false; canvas.setPointerCapture(e.pointerId);
      return;
    }
    const h = hit(e);
    if (h && cb.onMove) {
      const o = data.objects.find((x) => x.id === h.id), p = groundAt(e);
      if (h.id !== sel) cb.onSelect?.(h.id);
      if (!o || !p || o.locked) return void (drag.kind = "hit");
      Object.assign(drag, { kind: h.handle ? "rotate" : "move", id: h.id, o, p, dx: 0, dy: 0, yaw: null });
      controls.enabled = false; canvas.setPointerCapture(e.pointerId);
    } else if (h) { drag.kind = "hit"; cb.onSelect?.(h.id); }
  });
  canvas.addEventListener("pointermove", (e) => {
    const p = groundAt(e);
    if (p) cb.onHover?.(p.x, p.y);
    if (!drag) {
      if (tool === "place" || tool === "path") setGhost(p, null);
      else { const h = hit(e)?.id ?? null; if (h !== hoverId) { hoverId = h; canvas.style.cursor = h ? "grab" : ""; } }
      return;
    }
    drag.moved = drag.moved || far(e);
    if (!drag.moved || !p) return;
    if (drag.kind === "place") { drag.yaw = Math.atan2(p.y - drag.p.y, p.x - drag.p.x); setGhost(drag.p, drag.yaw); }
    else if (drag.kind === "move") { drag.dx = p.x - drag.p.x; drag.dy = p.y - drag.p.y; objectGroup(drag.id)?.position.set(drag.dx, drag.dy, 0); canvas.style.cursor = "grabbing"; draw(); }
    else if (drag.kind === "rotate") { drag.yaw = Math.atan2(p.y - drag.o.y, p.x - drag.o.x); redrawObject({ ...drag.o, yaw: drag.yaw, state: drag.o.state === "failed" ? "wait" : drag.o.state }); }
  });
  const end = (e) => {
    const d = drag; drag = null; controls.enabled = true; canvas.style.cursor = "";
    if (!d || e.type === "pointercancel") return;
    if (d.kind === "place") { setGhost(null); cb.onPlace?.(d.p.x, d.p.y, d.moved ? d.yaw : null); }
    else if (d.kind === "path") {
      // after this pointerup: a closedby="any" dialog opened inside it is closed at once, the browser counts this release as a press outside
      if (!pathA) { pathA = d.p; setGhost(d.p, null); } else { const a = pathA; pathA = null; setGhost(null); setTimeout(() => cb.onPath?.([a.x, a.y], [d.p.x, d.p.y])); }
    } else if (d.kind === "move" && d.moved) cb.onMove(d.id, d.dx, d.dy);
    else if (d.kind === "rotate" && d.yaw != null) cb.onRotate(d.id, d.yaw);
    else if (d.kind === "orbit" && !d.moved && tool === "select") cb.onSelect?.(null);
  };
  canvas.addEventListener("pointerup", end); canvas.addEventListener("pointercancel", end);
  canvas.addEventListener("pointerleave", () => { if (!drag && (tool === "place" || tool === "path")) setGhost(null); });
  canvas.addEventListener("dblclick", (e) => { const h = hit(e); const o = h && data.objects.find((x) => x.id === h.id); if (o) focus(o); });
  canvas.addEventListener("contextmenu", (e) => e.preventDefault());

  theme(); home();
  return {
    setScene, home, focus, fit, setTop, retheme: theme, draw,
    /* camera as plain arrays, for the split view that keeps the two sides looking from the same place */
    getCam() { return { p: camera.position.toArray(), t: controls.target.toArray() }; },
    setCam(p, t) { camera.position.fromArray(p); controls.target.fromArray(t); controls.update(); draw(); },
    /* Scan rays: { pos, col } are flat line-segment vertices and colours; move adds bright dashes that run from the sensor to where each ray
       stops, at speed() metres per second; box is drawn as a wireframe (the original scene has no inserted object to show where it is). */
    setRays(d) {
      dispose(rays); dashes = null;
      if (d) {
        if (d.box) rays.add(lineSegs(boxVerts(d.box), mat(C.ink)));
        const geo = new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute(d.pos, 3)).setAttribute("color", new THREE.Float32BufferAttribute(d.col, 3));
        rays.add(new THREE.LineSegments(geo, new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: d.move ? 0.16 : 0.5, depthWrite: false })));
        if (d.move) {
          dashes = new LineSegments2(new LineSegmentsGeometry().setPositions(d.pos).setColors(d.col),
            new LineMaterial({ vertexColors: true, linewidth: 2.5, dashed: true, dashSize: DASH, gapSize: GAP, transparent: true, depthWrite: false }));
          dashes.computeLineDistances();
          dashes.material.resolution.set(canvas.clientWidth, canvas.clientHeight);
          rays.add(dashes);
          raySpeed = d.speed;
          requestAnimationFrame(flow);   // runs only while the tab is visible; the browser pauses it otherwise
        }
      }
      draw();
    },
    setForward(f) { if (f !== forward) { forward = f; theme(); home(); } },
    setSelection(id) { if (id === sel) return; sel = id; if (data) { dispose(objs); proxies = []; for (const o of data.objects || []) objs.add(buildObject(o)); draw(); } },
    setTool(tl, label) { tool = tl; ghostLabel = label; pathA = null; setGhost(null); canvas.dataset.tool = tl; },
    get top() { return top; },
  };
}
