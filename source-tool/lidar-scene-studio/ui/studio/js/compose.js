/* compose.js: the editing workspace around the viewport: toolbar, scene browser, library, object list, inspector, environment,
   camera strip and timeline. Every edit goes through store.commit, so manual work and AI proposals share one history. */
import { S, on, emit, api, fail, forget, preload, loaded, picks, selected, outcome, addPick, patchPick, removePicks, select, gotoFrame, stepFrame, commit, undo, resolvePending, pendingAll, frameOf, wire, newId, scheduleCompute, classOf, sized } from "./store.js";
import { el, clear, btn, icon, t, fmt, tabs, roving, field, toast, say, dialog, setDisabled, store, keyLabel } from "./ui.js";
import { createView } from "./view3d.js";
import { raysThrough } from "./rays.js";
import { renderAI } from "./ai.js";
import { pulse, sweep, weatherFx, dissolve, tally } from "./fun.js";
import { initWorld, toScene, toEditor } from "./world.js";

export const CODE = {
  E1_overlap: t("chồng lên vật khác", "overlaps another object"), E2_off_road: t("không nằm trọn trên vùng lái được", "not fully on the drivable area"), E3_float: t("lơ lửng", "floating"),
  E3_sink: t("chìm dưới mặt đường", "sunk below the road"), E4_occupied: t("chỗ đặt vốn có vật cản", "the spot already holds an obstacle"), E5_empty: t("không còn điểm nhìn thấy", "no visible points left"),
  W5_sparse: t("còn dưới 5 điểm", "fewer than 5 points"), W6_density: t("mật độ điểm khác thường", "unusual point density"), W7_no_shadow: t("thiếu bóng che", "no occlusion shadow"),
  W8_wrong_way: t("ngược chiều làn", "against the lane direction"), I_free: t("đặt tự do: miễn luật vị trí", "free placement: position rules waived"),
};
export const WHY = {
  no_donor: t("kho không có mẫu lớp này ở khoảng cách tương tự", "no donor of this class at a similar range"), no_yaw: t("kho không có mẫu nhìn từ góc đó", "no donor seen from that angle"),
  off_road: t("ngoài vùng đặt được của lớp này", "outside the area this class may stand on"), overlap: t("chồng lên vật khác hoặc xe", "overlaps another object"), occupied: t("chỗ đó có vật cản", "an obstacle is there"),
  donor_unfit: t("mẫu đã chọn không dùng được ở scene này", "the chosen donor cannot be used in this scene"), occluded: t("bị che khuất gần hết", "almost fully occluded"), dz: t("mặt đất chênh quá 0,5 m", "ground differs by over 0.5 m"),
  wrong_way: t("ngược chiều làn", "against the lane direction"), no_cell: t("vùng yêu cầu không còn ô trống", "no free cell in that zone"), path_off_road: t("đường đi ra khỏi mặt đường", "the path leaves the road"),
  ego_path: t("xe mang cảm biến sẽ chạy qua chỗ vật", "the ego vehicle would drive through it"), behind: t("xe chạy tới sẽ vượt qua vật, vật lọt ra sau xe", "the ego vehicle would pass it"), too_many: t("frame đã đủ 12 vật", "the frame already has 12 objects"), out_of_view: t("ngoài tầm ±60 m", "outside ±60 m"),
  LANE_HEADING_UNVERIFIED: t("không xác định được hướng làn ở đó", "lane heading could not be verified there"), WRONG_LANE_HEADING: t("lệch hướng làn", "heading does not follow the lane"),
  OFF_DRIVABLE_FOOTPRINT: t("đáy vật không nằm trọn trên mặt đường", "footprint is not fully on the road"), NO_COMPATIBLE_GLTF_ASSET: t("lớp này chưa có mô hình GLB dùng được", "no usable GLB model for this class"),
  SYNTHETIC_FOOTPRINT_COLLISION: t("chồng lên vật chèn khác", "overlaps another inserted object"), NO_VISIBLE_RGB_IN_SIX_CAMERAS: t("không camera nào nhìn thấy vật", "no camera sees the object"),
  UNSUPPORTED_SCENE_LIGHTING: t("ánh sáng cảnh này chưa hỗ trợ ghép ảnh", "this scene's lighting is not supported for compositing"), GROUND_VALIDATION_FAILED: t("mặt đất ở đó không đỡ được vật", "the ground there cannot support the object"),
  LEGACY_FREE_OR_NON_RIGID_POSE_UNSUPPORTED: t("mô hình GLB không hỗ trợ đặt tự do hay tư thế lật", "GLB models do not support free placement or flipped poses"), ASSET_NOT_REGISTERED_FOR_CLASS: t("mô hình không thuộc lớp này", "the model does not belong to this class"),
};
// P1–P2 names its ground and camera checks in detail (GROUND_TOO_FEW_ROAD_RETURNS, "CAM_BACK UNRESOLVED_..."): give the plain reason, keep the code for the report
const WHY_LIKE = [[/^GROUND_(TOO_FEW|FOOTPRINT_UNSUPPORTED|INSUFFICIENT)/, t("LiDAR thấy quá ít mặt đường ở đó để đặt vật cho chắc (thường do quá xa hoặc bị che)", "the LiDAR sees too little road there to seat the object (usually too far or hidden)")],
  [/^GROUND_/, t("mặt đường ở đó gồ ghề hoặc dốc, không đỡ được vật", "the road there is too uneven or steep to support the object")],
  [/UNRESOLVED_NEARER_LIDAR_FOREGROUND/, t("có vật thật che phía trước trên ảnh camera", "a real object stands in front of it in the camera image")]];
export const why = (k) => WHY[k] || (WHY_LIKE.find(([re]) => re.test(k)) || [0, k])[1];
export const ZONES = { ego_lane: t("Làn xe mình", "Ego lane"), oncoming_lane: t("Làn ngược chiều", "Oncoming lane"), road: t("Mặt đường", "Road"), roadside: t("Lề đường", "Roadside"), crossing: t("Băng ngang phía trước", "Crossing ahead"), anywhere: t("Bất kỳ (tai nạn)", "Anywhere (accident)") };
const WX = { none: t("Trời quang", "Clear"), rain: t("Mưa", "Rain"), fog: t("Sương mù", "Fog"), snow: t("Tuyết", "Snow"), naive: t("Bỏ điểm đều", "Uniform dropout"), sensor: t("Lỗi cảm biến", "Sensor fault") };
const TOOLS = { select: t("Chọn và di chuyển: kéo vật để dời, kéo núm tròn để xoay. Kéo nền để xoay góc nhìn, chuột phải để trượt.", "Select and move: drag an object to move it, drag the knob to rotate. Drag the background to orbit, right-drag to pan."),
  place: t("Bấm để đặt, kéo để chọn hướng. Giữ Alt để xoay góc nhìn. Esc để thôi.", "Click to place, drag to set the heading. Hold Alt to orbit. Esc to stop."),
  path: t("Bấm điểm đầu rồi điểm cuối: vật đi thẳng qua các frame kế tiếp.", "Click the start, then the end: the object moves across the next frames.") };

const fwdYaw = () => (S.flip ? -1 : 1) * Math.PI / 2;
const toDeg = (yaw) => { const d = Math.round((yaw - fwdYaw()) * 180 / Math.PI) % 360; return d > 180 ? d - 360 : d <= -180 ? d + 360 : d; };   // 0° = same way as the ego vehicle, + = turned left
const toYaw = (deg) => fwdYaw() + deg * Math.PI / 180;
const allLabels = () => [...S.classes.map((c) => c.label), ...S.meshes.filter((m) => !S.classes.some((c) => c.label === m))];
/* Shown name of a label: a 3D-model variant reads "dog · zombie_dog", everything else its own name. */
export const nameOf = (l) => (classOf(l) === l ? l : `${classOf(l)} · ${l}`);
/* The Library: one item per class. A class gathers the dataset's real samples and every 3D model of it (dog + zombie_dog,
   pedestrian_child + baby_standing). label: what a plain click places; models: the 3D models of the class. */
export function library() {
  const out = S.classes.map((c) => ({ key: c.label, label: c.label, count: c.count, models: [] }));
  for (const m of S.meshes) {
    const k = classOf(m);
    let g = out.find((x) => x.key === k);
    if (!g) out.push(g = { key: k, label: m, count: null, models: [] });
    g.models.push(m);
    if (m === k && g.count == null) g.label = m;   // the model named after the class is the default one
  }
  return out;
}
const clamp = (v) => Math.max(-59.5, Math.min(59.5, v));
let view, rightTabs, leftTabs, world;

/* ---- objects on screen: placement + what the engine made of it */
export function objects() {
  const out = outcome(), fresh = S.result?.fid === S.fid;
  return picks().map((p, i) => {
    const o = out[p.id], b = o?.box, base = { id: p.id, n: i + 1, label: p.label, pending: !!p.pending, author: p.author, pick: p, why: o?.why || [], asset: o?.asset };
    if (!fresh || !o) return { ...base, state: "wait", x: p.x, y: p.y, yaw: p.yaw };
    if (!b) return { ...base, state: o.stale ? "wait" : "failed", x: p.x, y: p.y, yaw: p.yaw };
    const codes = b.codes || [], state = codes.some((c) => c[0] === "E") ? "err" : codes.some((c) => c[0] === "W") ? "warn" : "ok";
    return { ...base, state, codes, box: b, x: b.x + o.dx, y: b.y + o.dy, yaw: p.yaw != null && o.stale ? p.yaw : b.yaw, length: b.length, width: b.width, height: b.height, base: b.base, points: b.n, dist: b.dist };
  });
}
/* Scan rays through the selected object's box: from the sensor to every point of the cloud on screen (after insertion, or the original while comparing). */
const RAY = [[1, 0.7, 0.16], [0.97, 0.38, 0.35], [0.36, 0.61, 1]], RAY_CSS = ["#ffb329", "#f8625a", "#5b9bff"], MAX_RAYS = 2500;   // by HIT, STOP, PASS of rays.js
let rayUI = null;
function drawRays() {
  const r = S.result, before = S.view.compare, on_ = S.view.rays && S.mode === "compose", o = on_ && r?.fid === S.fid ? objects().find((x) => x.id === S.sel) : null, b = o?.box, Z = r?.z?.[before ? 0 : 1];
  let count = null, d = null;
  if (b && Z && b.z != null) {
    const P = before ? r.points0 : r.points, hit = raysThrough(P, Z, b, before ? -1 : r.boxes.filter((x) => x.syn).indexOf(b) + 1);
    const n = hit.length / 2, step = Math.ceil(n / MAX_RAYS), pos = [], col = [], s = r.sensor_h ?? 1.84;   // too many rays: draw every step-th one, the counts stay complete
    count = [0, 0, 0];
    for (let j = 0; j < n; j++) {
      const i = hit[2 * j] * 4, k = hit[2 * j + 1];
      count[k] += 1;
      if (j % step === 0) { pos.push(0, 0, s, P[i], P[i + 1], P[i + 2]); col.push(...RAY[k], ...RAY[k]); }   // the view draws heights above ground, so the sensor sits s metres up
    }
    if (pos.length) d = { pos, col, move: S.view.rayMove, speed: () => S.view.raySpeed, box: before ? b : null };
  }
  view.setRays(d);
  if (!rayUI) return;
  rayUI.box.hidden = !on_;
  rayUI.title.textContent = count && o ? t(before ? "Tia qua hộp {n} · {l}: scene gốc" : "Tia qua hộp {n} · {l}: sau khi chèn", before ? "Rays through box {n} · {l}: original" : "Rays through box {n} · {l}: after insertion", { n: o.n, l: o.label }) : t("Tia quét", "Scan rays");
  rayUI.hint.hidden = !!count; rayUI.list.hidden = rayUI.style.hidden = !count;
  rayUI.hint.textContent = !o ? t("Chọn một vật đã chèn để xem các tia đi qua hộp của nó.", "Select an inserted object to see the rays that cross its box.")
    : !b ? t("Vật này chưa đặt được nên không có hộp để chiếu tia.", "This object was not placed, so there is no box to cast rays through.")
    : t("Máy chủ đang chạy bản cũ, chưa gửi độ cao điểm. Khởi động lại máy chủ.", "The server runs an older build that does not send point heights. Restart it.");
  if (count) rayUI.nums.forEach((n, k) => { n.textContent = fmt(count[k]); });
  for (const [k, btn2] of rayUI.modes) btn2.setAttribute("aria-pressed", String(S.view.rayMove === k));
  rayUI.speed.hidden = !count || !S.view.rayMove;
}
function initRays(host) {
  const kinds = [t("Dừng ở vật chèn", "Stops on the inserted object"), t("Dừng trước khi tới hộp", "Stops before reaching the box"), t("Đi qua, tới nền phía sau", "Passes through to the background")];
  const nums = kinds.map(() => el("b")), out = el("output", { text: t("{v} m/giây", "{v} m/s", { v: S.view.raySpeed }) });
  const modes = [[false, t("Đứng im", "Still")], [true, t("Chuyển động", "Moving")]].map(([k, label]) => [k, el("button", { type: "button", text: label, onclick: () => { S.view.rayMove = k; drawRays(); } })]);
  rayUI = { box: host, title: el("strong"), hint: el("p", { class: "muted" }), nums, modes,
    list: el("ul", {}, kinds.map((label, k) => el("li", { style: `--c: ${RAY_CSS[k]}` }, el("i"), el("span", { text: label }), nums[k]))),
    style: el("div", { class: "seg", role: "group", "aria-label": t("Kiểu vẽ tia", "Ray style") }, modes.map(([, b]) => b)),
    speed: el("label", { class: "slider" }, el("span", {}, t("Tốc độ tia", "Ray speed"), " ", out),
      el("input", { type: "range", min: 2, max: 60, step: 2, value: S.view.raySpeed, oninput: (e) => { S.view.raySpeed = Number(e.target.value); out.textContent = t("{v} m/giây", "{v} m/s", { v: S.view.raySpeed }); } })) };   // the draw loop reads the speed every frame
  clear(host, rayUI.title, rayUI.hint, rayUI.list, rayUI.style, rayUI.speed);
}

function syncView() {
  const r = S.result, fresh = r?.fid === S.fid, list = objects();
  if (!fresh) { view.setScene(null); return drawRays(); }
  const syn = r.boxes.filter((b) => b.syn), before = S.view.compare;
  view.setScene({ points: before ? r.points0 : r.points, objects: before ? [] : list, owner: syn.map((b) => list.findIndex((o) => o.id === r.ids[b.pick])),
    real: before ? r.real_before : r.boxes.filter((b) => !b.syn), dropped: before ? [] : r.dropped.filter((b) => !b.syn), zones: r.zonesGrid, marks: r.marks, showZones: S.view.zones || S.tool !== "select" });
  view.setSelection(S.sel);
  drawRays();
}

/* ---- actions (also bound to keys and the command palette in main.js) */
export const act = {
  tool(tl) { S.tool = tl; if (tl !== "place") S.place.donor = null; emit("tool"); },
  label(l) { S.label = l; S.place.donor = null; S.tool = "place"; emit("tool"); },
  del() { const p = selected(); if (p) { dissolve([document.querySelector("#badges b[data-sel]")]); removePicks([p.id], t("xoá {l}", "delete {l}", { l: p.label })); tally("delete"); } },
  duplicate() {
    const p = selected(); if (!p) return;
    const { id, pending, ...rest } = p; addPick({ ...rest, x: clamp(p.x + 2), y: clamp(p.y), author: "human" });
  },
  nudge(du, dv) {   // du: along the ego's forward axis, dv: to its left
    const p = selected(); if (!p) return;
    const f = S.flip ? -1 : 1;
    patchPick(p.id, { x: clamp(p.x - dv * f), y: clamp(p.y + du * f) }, t("dời {l}", "move {l}", { l: p.label }));
  },
  rotate(deg) {
    const p = selected(), o = objects().find((x) => x.id === p?.id); if (!p) return;
    patchPick(p.id, { yaw: (p.yaw ?? o?.yaw ?? fwdYaw()) + deg * Math.PI / 180 }, t("xoay {l}", "rotate {l}", { l: p.label }));
  },
  copyNext() {
    const p = selected(), fr = frameOf(S.fid); if (!p || !fr) return;
    const same = S.frames.filter((f) => f.group === fr.group), next = same[same.findIndex((f) => f.id === S.fid) + 1];
    if (!next) return say(t("Đây là frame cuối của cảnh.", "This is the last frame of the scene."));
    const { id, pending, ...rest } = p;
    commit(t("chép {l} sang frame sau", "copy {l} to the next frame", { l: p.label }), (d) => { (d.frames[next.id] ||= []).push({ ...rest, id: newId() }); });
    toast("ok", t("Đã chép sang frame {n}.", "Copied to frame {n}.", { n: next.index }), { action: { label: t("Tới frame đó", "Go there"), run: () => gotoFrame(next.id) } });
  },
  cycle(d) { const list = picks(); if (!list.length) return; const i = list.findIndex((p) => p.id === S.sel); select(list[(i + d + list.length) % list.length].id); },
  focus() { const o = objects().find((x) => x.id === S.sel); if (o) view.focus(o); else view.fit(objects()); },
  top() { view.setTop(!view.top); S.view.top = view.top; emit("viewopts"); },
  compare(on = !S.view.compare) { if (S.view.compare === on) return; S.view.compare = on; emit("viewopts"); syncView(); },
  zones() { S.view.zones = !S.view.zones; emit("viewopts"); syncView(); },
  cams() { S.view.cams = !S.view.cams; store.set("studio.cams", S.view.cams ? "1" : "0"); emit("viewopts"); renderCams(); },
  rays() { S.view.rays = !S.view.rays; emit("viewopts"); drawRays(); },
  world() { world.cycle(); },
  play() { if (S.view.world) world.play(); else playPC(); },
  keepAll: () => { if (pendingAll().length) { sweep(document.getElementById("stage")); tally("keep"); } resolvePending(true); }, dropAll: () => resolvePending(false),
  clearFrame() { const ids = picks().map((p) => p.id); if (ids.length) dissolve([...document.querySelectorAll("#badges b")]); if (ids.length) { removePicks(ids, t("xoá hết vật trong frame", "clear the frame")); tally("delete", ids.length); } },
};

function place(x, y, yaw) {
  if (!S.label) return toast("err", t("Chọn một lớp ở Thư viện trước.", "Pick a class in the Library first."));
  if (picks().length >= 12) return toast("err", t("Mỗi frame tối đa 12 vật.", "A frame holds at most 12 objects."));
  if (Math.max(Math.abs(x), Math.abs(y)) > 60) return say(t("Ngoài tầm ±60 m quanh xe.", "Outside ±60 m around the vehicle."), "err");
  const donor = S.place.donor?.label === S.label ? S.place.donor.id : null;   // a sample chosen in "Choose object" is used for one placement
  S.place.donor = null;
  addPick({ x: +x.toFixed(2), y: +y.toFixed(2), yaw, label: S.label, ...(donor ? { donor } : {}), ...(S.place.free ? { free: true } : {}), ...(S.place.pose ? { pose: S.place.pose } : {}) });
  if (donor) emit("tool");
  pulse(); tally("place"); tally("label", S.label, "set");
}
let pathLast = { how: "ends", span: "whole", n: 6 };   // the dialog opens on the choices made last time
async function path(a, b) {
  if (!S.sequence) return toast("err", t("Bộ dữ liệu này không có vị trí xe theo thời gian nên không dựng được quỹ đạo.", "This dataset has no ego pose over time, so a trajectory cannot be built."));
  const fr = frameOf(S.fid), same = S.frames.filter((f) => f.group === fr.group), left = same.length - same.findIndex((f) => f.id === S.fid);
  const dist = Math.hypot(b[0] - a[0], b[1] - a[1]), still = dist < 0.05;   // the two clicks on one spot: an object that stays put, no direction for a speed
  const how = still ? "ends" : pathLast.how;
  const radio = (name, value, on, label, hint, off) => el("label", { class: "check", style: "align-items:flex-start" }, el("input", { type: "radio", name, value, checked: on === value, disabled: off }),
    el("span", { class: "stack", style: "gap:0" }, el("b", { text: label }), hint && el("small", { class: "muted", text: hint })));
  const n = el("input", { id: "path-n", name: "n", type: "number", min: 2, max: Math.min(40, left), value: Math.min(pathLast.n, left), required: true });
  const v = el("input", { id: "path-v", name: "speed", type: "number", min: 0.1, max: 60, step: 0.1, value: pathLast.speed ?? Math.min(60, Math.max(0.1, +dist.toFixed(1))), required: true, "aria-describedby": "path-v-h" });
  const kmh = el("output", { for: "path-v" });
  const vBox = el("div", { class: "field" }, el("label", { for: "path-v", text: t("Vận tốc (m/giây, từ 0,1 đến 60)", "Speed (m/s, 0.1 to 60)") }), v,
    el("small", { id: "path-v-h" }, pathLast.speed ? t("Đang để sẵn vận tốc bạn nhập lần trước.", "Preset: the speed you entered last time.") : t("Đang để sẵn quãng giữa hai điểm đi trong 1 giây.", "Preset: the distance between the two points covered in 1 second."), " ", kmh));
  const nBox = el("div", { class: "field" }, el("label", { for: "path-n", text: t("Số frame (còn {n} frame trong cảnh)", "Frames ({n} left in this scene)", { n: left }) }), n);
  const form = el("form", { id: "path-form", class: "stack", "aria-labelledby": "dlg-t" },
    el("fieldset", { class: "srcs" }, el("legend", { text: t("Cách đặt", "Motion") }),
      radio("how", "ends", how, t("Điểm đầu và điểm cuối", "Start and end points"), t("Vật ở điểm thứ nhất tại frame đầu và tới điểm thứ hai tại frame cuối của phạm vi chọn bên dưới.", "The object is at the first point in the first frame and reaches the second point in the last frame of the range chosen below.")),
      radio("how", "speed", how, t("Theo vận tốc", "By speed"), still ? t("Cần điểm thứ hai khác điểm đầu để biết hướng đi.", "Needs a second point away from the first to give the direction.")
        : t("Vật ở điểm thứ nhất tại frame đang mở và đi thẳng về phía điểm thứ hai với vận tốc bạn nhập; điểm thứ hai chỉ cho hướng.", "The object is at the first point in the open frame and moves straight towards the second point at the speed you enter; the second point only gives the direction."), still)),
    vBox,
    el("fieldset", { class: "srcs" }, el("legend", { text: t("Phạm vi", "Range") }),
      radio("span", "whole", pathLast.span, t("Cả cảnh ({n} frame)", "Whole scene ({n} frames)", { n: same.length }), t("Mọi frame của cảnh, kể cả các frame trước frame đang mở.", "Every frame of the scene, including those before the open frame.")),
      radio("span", "some", pathLast.span, t("Một số frame kể từ frame đang mở", "Some frames from the open frame on"))),
    nBox);
  // a hidden field is also disabled, so the browser does not validate a number the user cannot see
  const sync = () => { const sp = form.elements.how.value === "speed", some = form.elements.span.value === "some"; vBox.hidden = v.disabled = !sp; nBox.hidden = n.disabled = !some; kmh.textContent = v.value > 0 ? `= ${fmt(v.value * 3.6, 1)} km/h` : ""; };
  form.addEventListener("change", sync); v.addEventListener("input", sync);
  form.addEventListener("submit", (e) => { e.preventDefault(); const d = form.closest("dialog"); d.result = { how: form.elements.how.value, span: form.elements.span.value, n: Number(n.value), speed: Number(v.value) }; d.close(); });
  const pick = await dialog({ title: t("Quỹ đạo qua nhiều frame", "Trajectory across frames"), body: form, onopen: sync,
    actions: [{ label: t("Huỷ", "Cancel"), run: (d) => { d.close(); return false; } }, { label: t("Tạo quỹ đạo", "Create"), cls: "primary", form: "path-form" }] });
  if (!pick) return;
  pathLast = { how: still ? pathLast.how : pick.how, span: pick.span, n: pick.span === "some" ? pick.n : pathLast.n, speed: pick.how === "speed" ? pick.speed : pathLast.speed };
  try {
    const r = await api("trajectory", { dataset: S.dataset, scene: S.fid, label: S.label, a, b, n: pick.n, whole: pick.span === "whole", ...(pick.how === "speed" ? { speed: pick.speed } : {}), free: S.place.free, pose: S.place.pose });
    const scale = sized({ label: S.label }).scale;   // one object across the frames: one size
    commit(t("quỹ đạo {l} qua {n} frame", "{l} trajectory over {n} frames", { l: S.label, n: r.frames }), (d) => { for (const [fid, p] of Object.entries(r.picks)) (d.frames[fid] ||= []).push({ ...p, ...(scale != null ? { scale } : {}), id: newId(), author: "human" }); });
    toast("ok", t("Đã đặt {n} frame", "Placed {n} frames", { n: Object.keys(r.picks).length }) + (r.speed ? ` · ${fmt(r.speed, 1)} m/s` : "") + (r.outside ? t(", {n} frame ra ngoài tầm", ", {n} outside range", { n: r.outside }) : ""));
    act.tool("select");
  } catch (e) { fail(e); }
}

/* ---- toolbar */
function renderTools() {
  const host = document.getElementById("tools");
  const sep = () => el("span", { role: "separator", "aria-orientation": "vertical" });
  const cls = el("select", { "aria-label": t("Lớp vật sẽ đặt", "Class to place"), title: t("Lớp vật sẽ đặt (phím 1–9)", "Class to place (keys 1–9)"), onchange: () => act.label(cls.value) });
  const b = {
    select: btn({ icon: "x-select", title: t("Chọn", "Select"), keys: "V", pressed: true, onclick: () => act.tool("select") }),
    place: btn({ icon: "cube", label: t("Đặt", "Place"), keys: "P", pressed: false, onclick: () => act.tool("place") }),
    path: btn({ icon: "x-path", title: t("Quỹ đạo", "Trajectory"), keys: "L", pressed: false, onclick: () => act.tool("path") }),
    top: btn({ icon: "x-top", title: t("Nhìn từ trên xuống", "Top view"), keys: "T", pressed: false, onclick: act.top }),
    compare: btn({ icon: "x-compare", title: t("Xem scene gốc (giữ C)", "Show the original scene (hold C)"), pressed: false, onclick: () => act.compare() }),
    zones: btn({ icon: "x-zones", title: t("Tô vùng đặt được", "Show placeable areas"), keys: "Z", pressed: false, onclick: act.zones }),
    cams: btn({ icon: "x-camera", title: t("Ảnh camera", "Camera images"), keys: "K", pressed: false, onclick: act.cams }),
    rays: btn({ icon: "x-rays", title: t("Tia quét qua vật đang chọn", "Scan rays through the selected object"), keys: "X", pressed: false, onclick: act.rays }),
    home: btn({ icon: "x-focus", title: t("Về vật đang chọn / toàn cảnh", "Frame selection / whole scene"), keys: "F", onclick: act.focus }),
    pc: btn({ label: "Point cloud", title: t("Chỉ point cloud, để chỉnh sửa. G đổi chế độ", "Point cloud only, for editing. G switches mode"), pressed: true, onclick: () => world.set(false) }),
    world: btn({ icon: "x-persp", label: t("Cảnh 3D", "3D scene"), title: t("Phát lại cả cảnh dựng 3D từ ảnh camera và LiDAR. G đổi chế độ", "Play back the whole scene, rebuilt in 3D from the camera images and LiDAR. G switches mode"), pressed: false, onclick: () => world.set("full") }),
    split: btn({ icon: "x-compare", label: t("Chia đôi", "Split"), title: t("Nửa trái point cloud, nửa phải cảnh 3D, phát cùng nhau. G đổi chế độ", "Point cloud on the left, 3D scene on the right, played together. G switches mode"), pressed: false, onclick: () => world.set("split") }),
    undo: btn({ icon: "x-undo", title: t("Hoàn tác", "Undo"), keys: "Mod+Z", onclick: () => undo() }),
    redo: btn({ icon: "x-redo", title: t("Làm lại", "Redo"), keys: "Mod+Shift+Z", onclick: () => undo(true) }),
  };
  for (const k of ["select", "place", "path", "top", "compare", "zones", "cams", "rays", "home", "undo", "redo"]) b[k].classList.add(k === "place" ? "ghost" : "ghost", ...(k === "place" ? [] : ["icon"]));
  for (const k of ["pc", "world", "split"]) b[k].classList.add("ghost");
  clear(host, el("div", { role: "toolbar", "aria-label": t("Công cụ", "Tools"), class: "row", style: "gap:4px; flex:1" },
    el("div", { role: "group", "aria-label": t("Công cụ", "Tools") }, b.select, b.place, cls, b.path), sep(),
    el("div", { role: "group", "aria-label": t("Kiểu xem", "View") }, b.top, b.compare, b.zones, b.cams, b.rays, b.home), sep(),
    el("div", { role: "group", "aria-label": t("Lịch sử", "History") }, b.undo, b.redo), sep(),
    el("div", { role: "group", "aria-label": t("Chế độ xem", "View mode") }, b.pc, b.world, b.split)));
  roving(host.firstChild);
  const sync = () => {
    for (const k of ["select", "place", "path"]) b[k].setAttribute("aria-pressed", String(S.tool === k));
    b.top.setAttribute("aria-pressed", String(S.view.top)); b.compare.setAttribute("aria-pressed", String(S.view.compare)); b.zones.setAttribute("aria-pressed", String(S.view.zones)); b.cams.setAttribute("aria-pressed", String(S.view.cams)); b.rays.setAttribute("aria-pressed", String(S.view.rays)); b.pc.setAttribute("aria-pressed", String(!S.view.world)); b.world.setAttribute("aria-pressed", String(S.view.world === "full")); b.split.setAttribute("aria-pressed", String(S.view.world === "split"));
    setDisabled(b.undo, !S.hist.length); setDisabled(b.redo, !S.redo.length);
    b.undo.title = t("Hoàn tác", "Undo") + (S.hist.length ? `: ${S.hist.at(-1).label}` : "") + ` (${keyLabel("Mod+Z")})`;
    if (cls.value !== S.label) { clear(cls, allLabels().map((l) => el("option", { value: l, text: nameOf(l) }))); cls.value = S.label; }
  };
  for (const ev of ["tool", "viewopts", "doc", "dataset"]) on(ev, sync);
  sync();
}

/* ---- left: AI, scenes, library */
function renderScenes() {
  const q = el("input", { type: "search", placeholder: t("Lọc cảnh…", "Filter scenes…"), "aria-label": t("Lọc cảnh", "Filter scenes"), oninput: () => draw() });
  const list = el("ul", { class: "list" }), info = el("p", { class: "muted" });
  function draw() {
    const cur = frameOf(S.fid)?.group, edited = {};
    for (const fid of Object.keys(S.doc.frames)) { const g = frameOf(fid)?.group; if (g) edited[g] = (edited[g] || 0) + 1; }
    const rows = S.groups.filter((g) => g.name.toLowerCase().includes(q.value.trim().toLowerCase()));
    info.textContent = t("{a} cảnh · {b} frame · đã sửa {c} frame", "{a} scenes · {b} frames · {c} edited", { a: S.groups.length, b: S.frames.length, c: Object.keys(S.doc.frames).length });
    clear(list, rows.map((g) => el("li", {}, el("button", { type: "button", "aria-current": String(g.name === cur), onclick: () => { const fs = S.frames.filter((f) => f.group === g.name); gotoFrame((fs.find((f) => S.doc.frames[f.id]) || fs[0]).id); } },
      el("span", { class: "name", text: g.name }), edited[g.name] && el("span", { class: "tag", dataset: { kind: "ai" }, text: edited[g.name] }), el("span", { class: "meta", text: t("{n} frame", "{n} frames", { n: g.n }) })))));
    if (!rows.length) list.append(el("li", { class: "empty", text: t("Không có cảnh nào khớp.", "No scene matches.") }));
  }
  for (const ev of ["dataset", "frame", "doc"]) on(ev, draw);
  draw();
  return el("div", { class: "pane" }, q, info, list);
}
function renderLibrary() {
  const list = el("ul", { class: "list" }), free = el("input", { type: "checkbox", onchange: () => { S.place.free = free.checked; } });
  const pose = el("select", { onchange: () => { S.place.pose = pose.value; } }, [["", t("Đứng bình thường", "Upright")], ["side", t("Lật nghiêng", "On its side")], ["roof", t("Lật ngửa", "On its roof")]].map(([v, l]) => el("option", { value: v, text: l })));
  const zone = el("select", {}, Object.entries(ZONES).map(([v, l]) => el("option", { value: v, text: l }))), count = el("input", { type: "number", min: 1, max: 6, value: 2 });
  const r0 = el("input", { type: "number", min: 2, max: 58, value: 8 }), r1 = el("input", { type: "number", min: 4, max: 60, value: 35 });
  const auto = btn({ icon: "spark", label: t("Đặt tự động", "Auto-place"), onclick: async () => {
    auto.setAttribute("aria-busy", "true");
    try {
      const n = Number(count.value);
      const r = await api("place", { dataset: S.dataset, scene: S.fid, seed: S.doc.seed, weather: S.doc.weather, existing: picks().map(wire),   // the document's seed and weather: the engine checks each object exactly as this frame will draw it
        object: { label: S.label, count: [1, n], where: { zone: zone.value, range: [Number(r0.value), Number(r1.value)] }, ...(S.place.pose ? { pose: S.place.pose } : {}) } });
      if (!r.picks.length) return toast("err", t("Không đặt được vật nào: ", "Nothing could be placed: ") + (Object.keys(r.rejects).map(why).join("; ") || t("vùng này không có chỗ trống", "no room in this zone")));
      commit(t("đặt tự động {n} {l}", "auto-place {n} {l}", { n: r.picks.length, l: S.label }), (d) => { (d.frames[S.fid] ||= []).push(...r.picks.map((p) => sized({ ...p, id: newId(), author: "human" }))); });
      tally("place", r.picks.length); tally("label", S.label, "set");
      say(t("Đã đặt {a}/{b} {l}.", "Placed {a}/{b} {l}.", { a: r.picks.length, b: n, l: S.label }), "ok");
    } catch (e) { fail(e); } finally { auto.removeAttribute("aria-busy"); }
  } });
  const bank = el("p", { class: "muted" }), bankBtn = btn({ icon: "data", label: t("Mượn mẫu từ bộ khác…", "Borrow from other datasets…"), onclick: () => bankSources(showBank) });
  const showBank = (v) => { bank.textContent = t("{a} mẫu của bộ này", "{a} samples of its own", { a: fmt(v.own) }) + (v.sources.length ? t(" + {b} mẫu mượn từ {s}", " + {b} borrowed from {s}", { b: fmt(v.total - v.own), s: v.sources.map((x) => x.replace(/\.json$/, "")).join(", ") }) : ""); };
  const loadBank = () => { bank.textContent = ""; if (S.dataset) api("bank/sources?dataset=" + encodeURIComponent(S.dataset), undefined, true).then(showBank, () => {}); };
  on("dataset", loadBank); loadBank();
  // the scan chip counts the samples "Choose object" can offer (the object bank), not the dataset's labels
  let bankN = null;
  const loadCounts = () => { bankN = null; if (S.dataset) api(`bank?dataset=${encodeURIComponent(S.dataset)}&limit=1`, undefined, true).then((r) => { bankN = Object.fromEntries(r.classes); draw(); }, () => {}); };
  on("dataset", loadCounts); loadCounts();
  function draw() {
    clear(list, library().map((g, i) => {
      const n = bankN ? bankN[g.key] ?? 0 : g.count;
      // the counts are buttons: each opens "Choose object" on that kind (samples cut from scans, or 3D models)
      const chip = (kind, text, label) => el("button", { type: "button", class: "chip", text, title: label, "aria-label": label, onclick: () => chooseObject(g, kind) });
      return el("li", { class: "lib", "data-current": String(classOf(S.label) === g.key) },
        el("button", { type: "button", class: "main", "aria-current": String(classOf(S.label) === g.key), onclick: () => act.label(g.label) },
          icon("cube"), el("span", { class: "name", text: g.key })),
        el("span", { class: "chips" },
          n > 0 && chip("scan", t("{n} mẫu", "{n} samples", { n: fmt(n) }), t("Chọn một trong {n} mẫu {l} cắt từ scan", "Choose one of {n} {l} samples cut from scans", { n: fmt(n), l: g.key })),
          g.models.length > 0 && chip("mesh", t("{n} 3D", "{n} 3D", { n: g.models.length }), t("Chọn một trong {n} mô hình 3D {l}", "Choose one of {n} {l} 3D models", { n: g.models.length, l: g.key }))),
        el("kbd", { text: i < 9 ? i + 1 : "", "aria-hidden": i < 9 ? null : "true" }));
    }));
  }
  for (const ev of ["dataset", "tool"]) on(ev, draw);
  draw();
  return el("div", { class: "pane" }, el("h2", { class: "sec", text: t("Lớp vật", "Classes") }),
    list,
    el("h2", { class: "sec", text: t("Tuỳ chọn khi đặt", "Placement options") }), field(t("Tư thế", "Pose"), pose),
    el("label", { class: "check" }, free, el("span", { text: t("Bỏ luật vị trí (cảnh tai nạn)", "Waive position rules (accident scene)") })),
    el("h2", { class: "sec", text: t("Đặt theo vùng", "Place by zone") }),
    field(t("Vùng", "Zone"), zone), el("div", { class: "grid3" }, field(t("Số vật", "Count"), count), field(t("Từ (m)", "From (m)"), r0), field(t("Đến (m)", "To (m)"), r1)), auto,
    el("h2", { class: "sec", text: t("Kho mẫu vật", "Object bank") }), bank, bankBtn);
}

/* "Choose object": every object of a class as a point cloud — its 3D models, then the real samples cut from scans, densest first.
   Choosing one arms the Place tool with it for the next click. */
const decode = (b64) => new Float32Array(Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)).buffer);
function drawCloud(canvas, d) {
  const dpr = devicePixelRatio || 1, w = Math.round(canvas.clientWidth * dpr);
  if (!w) return;
  canvas.width = canvas.height = w;
  const ctx = canvas.getContext("2d"), p = (d.data ??= decode(d.pts)), [L, W, H] = d.size;
  const az = -0.65, pitch = 0.35, ca = Math.cos(az), sa = Math.sin(az), cp = Math.cos(pitch), sp = Math.sin(pitch);   // three-quarter view from the front left
  const s = w / (1.5 * Math.max(Math.hypot(L, W), H, 0.5)), zc = H / 2;
  const to = (x, y, z) => { const u = x * ca - y * sa, v = x * sa + y * ca; return [w / 2 + s * u, w / 2 - s * ((z - zc) * cp + v * sp), v * cp - (z - zc) * sp]; };
  const n = p.length / 4, q = Array.from({ length: n }, (_, i) => to(p[4 * i], p[4 * i + 1], p[4 * i + 2]).concat(p[4 * i + 2] / Math.max(H, 1e-3)));
  q.sort((a, b) => b[2] - a[2]);   // far first
  const r = Math.max(1.5 * dpr, Math.min(3 * dpr, s * 0.04));
  ctx.clearRect(0, 0, w, w);
  for (const [x, y, , h] of q) { ctx.fillStyle = `oklch(${62 + 26 * h}% 0.15 ${250 - 190 * h})`; ctx.fillRect(x - r / 2, y - r / 2, r, r); }   // coloured by height
  ctx.strokeStyle = "oklch(70% 0 0 / .45)"; ctx.lineWidth = dpr; ctx.beginPath();
  const c = [[1, 1], [-1, 1], [-1, -1], [1, -1]].map(([u, v]) => [u * L / 2, v * W / 2]);
  for (const z of [0, H]) c.concat([c[0]]).forEach(([x, y], i) => { const [a, b] = to(x, y, z); i ? ctx.lineTo(a, b) : ctx.moveTo(a, b); });
  for (const [x, y] of c) { const [a, b] = to(x, y, 0), [e, f] = to(x, y, H); ctx.moveTo(a, b); ctx.lineTo(e, f); }
  ctx.stroke();
}
async function chooseObject(g, kind) {   // kind: "scan" | "mesh"
  const grid = el("ul", { class: "thumbs" }), more = el("button", { type: "button", hidden: true }), note = el("p", { class: "muted", role: "status" });
  let dlg, off = 0;
  const choose = (d) => {
    S.label = d.mesh || g.key; S.place.donor = d.mesh ? null : { id: d.id, label: g.key }; S.tool = "place";
    dlg?.close(); emit("tool");
  };
  const card = (d) => {
    const cv = el("canvas", { role: "img", "aria-label": t("Point cloud của {l}", "Point cloud of {l}", { l: d.mesh || d.label }) });
    requestAnimationFrame(() => drawCloud(cv, d));
    const what = d.mesh ? [d.mesh.replaceAll("_", " "), t("mô hình 3D", "3D model")] : [t("{n} điểm", "{n} pts", { n: fmt(d.n) }), t("cách xe {d} m", "{d} m away", { d: fmt(d.dist, 1) })];
    return el("li", {}, el("button", { type: "button", onclick: () => choose(d) }, cv, el("span", { class: "name", text: what[0] }),
      el("span", { class: "meta", text: `${what[1]} · ${d.size.map((v) => fmt(v, 1)).join(" × ")} m` })));
  };
  const page = async () => {
    more.setAttribute("aria-busy", "true");
    try {
      const r = await api(`bank?dataset=${encodeURIComponent(S.dataset)}&label=${encodeURIComponent(g.key)}&sort=pts&offset=${off}&limit=24`);
      grid.append(...r.items.filter((d) => !d.excluded).map(card));
      off += r.items.length;
      more.hidden = off >= r.total;
      more.textContent = t("Xem thêm ({n} mẫu còn lại)", "Show more ({n} left)", { n: fmt(r.total - off) });
      note.textContent = t("{n} mẫu cắt từ scan, nhiều điểm nhất trước.", "{n} samples cut from scans, densest first.", { n: fmt(r.total) });
    } catch (e) { note.textContent = e.message; } finally { more.removeAttribute("aria-busy"); }
  };
  more.onclick = page;
  if (kind === "mesh") {
    const models = await Promise.all(g.models.map((m) => api("meshes/points?name=" + encodeURIComponent(m)).catch(() => null)));
    grid.append(...models.filter(Boolean).map(card));
    note.textContent = t("{m} mô hình 3D, LiDAR quét lại theo chùm tia của cảnh.", "{m} 3D models, re-scanned with the scene's own beams.", { m: g.models.length });
  } else page();
  dialog({ title: kind === "mesh" ? t("Mô hình 3D: {l}", "3D models: {l}", { l: g.key }) : t("Mẫu từ scan: {l}", "Scan samples: {l}", { l: g.key }), wide: true, body: [note, grid, more], onopen: (d) => { dlg = d; } });
}

/* The bank of real objects cut from scans can borrow samples from other datasets recorded with the same kind of sensor. */
async function bankSources(after) {
  let v;
  try { v = await api("bank/sources?dataset=" + encodeURIComponent(S.dataset)); } catch (e) { return fail(e); }
  const boxes = v.options.map((o) => [o, el("input", { type: "checkbox", id: "src-" + o.name, checked: o.on, disabled: !!o.why })]);
  const msg = el("p", { class: "note", role: "status", hidden: true });
  // a change is applied only by the Save button, never by ticking a box
  await dialog({ title: t("Mượn mẫu từ bộ dữ liệu khác", "Borrow samples from other datasets"), body: [
    el("fieldset", { class: "srcs" }, el("legend", { text: t("Bộ nguồn cho {d}", "Sources for {d}", { d: S.dataset.replace(/\.json$/, "") }) }),
      boxes.map(([o, box]) => el("div", { class: "check" }, box, el("label", { for: box.id }, el("span", { class: "name", text: o.name.replace(/\.json$/, "") }),
        el("small", { class: "muted", text: " · " + (o.why || t("{f} frame · {l}", "{f} frames · {l}", { f: fmt(o.frames), l: o.labels.map(([l, n]) => `${l} ${fmt(n)}`).join(", ") })) }))))),
    msg],
    actions: [{ label: t("Huỷ", "Cancel"), run: (d) => { d.close(); return false; } }, { label: t("Lưu", "Save"), cls: "primary", run: async () => {
      try {
        v = await api("bank/sources", { dataset: S.dataset, sources: boxes.filter(([, b]) => b.checked).map(([o]) => o.name) });
        say(t("Kho mẫu của bộ này giờ có {n} mẫu.", "This dataset's bank now holds {n} samples.", { n: fmt(v.total) }), "ok");
      } catch (e) { msg.hidden = false; msg.dataset.kind = "err"; msg.textContent = e.message; return false; }
    } }] });
  after(v);
}

/* ---- right: objects + inspector, environment */
function renderObjects() {
  const list = el("ul", { class: "list" }), head = el("h2", { class: "sec" }), insp = el("div", { class: "pane fixed" });
  function draw() {
    const rows = objects();
    clear(head, t("Vật đã chèn", "Inserted objects"), el("b", { text: `${rows.length}/12` }), el("span", { class: "grow" }), rows.length ? el("button", { type: "button", class: "link", text: t("Xoá hết", "Clear"), onclick: act.clearFrame }) : null);
    clear(list, rows.map((o) => el("li", { class: "row", "aria-selected": String(o.id === S.sel) },
      el("button", { type: "button", onclick: () => select(o.id), ondblclick: () => view.focus(o) }, el("span", { class: "st", dataset: { state: o.state } }), el("span", { class: "name", text: `${o.n} · ${nameOf(o.label)}` }),
        o.author === "ai" && el("span", { class: "tag", dataset: { kind: "ai" }, title: t("AI đặt", "Placed by AI") + (o.pick.edited ? t(", người đã sửa", ", edited by hand") : ""), text: o.pick.edited ? "AI✎" : "AI" }),
        el("span", { class: "meta", text: o.state === "failed" ? t("không đặt được", "not placed") : o.state === "wait" ? "…" : `${fmt(o.dist, 1)} m · ${fmt(o.points)} ${t("điểm", "pts")}` })),
      o.pending && btn({ icon: "check", cls: "ghost icon sm", title: t("Giữ", "Keep"), onclick: () => resolvePending(true, [o.id]) }),
      o.pending && btn({ icon: "x", cls: "ghost icon sm", title: t("Bỏ", "Discard"), onclick: () => resolvePending(false, [o.id]) }))));
    if (!rows.length) list.append(el("li", { class: "empty", text: t("Frame này chưa có vật chèn. Nhờ AI ở khung bên trái, hoặc bấm P rồi bấm vào cảnh để đặt tay.", "No inserted objects in this frame. Ask the AI on the left, or press P and click in the scene to place by hand.") }));
    rightTabs?.count("objects", pendingAll().length);
    drawInspector();
  }
  function drawInspector() {
    const o = objects().find((x) => x.id === S.sel);
    insp.hidden = !o;
    if (!o) return;
    const p = o.pick, num = (v, step, fn, extra = {}) => el("input", { type: "number", step, value: v, onchange: (e) => { if (e.target.value !== "" && e.target.checkValidity()) fn(Number(e.target.value)); }, ...extra });
    const cls = el("select", { onchange: () => patchPick(p.id, { label: cls.value, donor: undefined, asset: undefined }, t("đổi lớp", "change class")) }, allLabels().map((l) => el("option", { value: l, text: nameOf(l), selected: l === p.label })));
    const auto = el("input", { type: "checkbox", checked: p.yaw == null, onchange: () => patchPick(p.id, { yaw: auto.checked ? null : o.yaw ?? fwdYaw() }, t("đổi hướng", "change heading")) });
    const pose = el("select", { onchange: () => patchPick(p.id, { pose: pose.value || undefined }, t("đổi tư thế", "change pose")) }, [["", t("Đứng", "Upright")], ["side", t("Lật nghiêng", "On its side")], ["roof", t("Lật ngửa", "On its roof")]].map(([v, l]) => el("option", { value: v, text: l, selected: (p.pose || "") === v })));
    const free = el("input", { type: "checkbox", checked: !!p.free, onchange: () => patchPick(p.id, { free: free.checked || undefined }, t("đổi luật vị trí", "change position rules")) });
    const notes = [];
    if (o.state === "failed") notes.push(el("p", { class: "note", dataset: { kind: "err" }, text: t("Máy không đặt được ở đây: ", "The engine could not place it here: ") + (o.why.map(why).join("; ") || t("không rõ lý do", "no reason given")) + t(". Dời sang chỗ khác hoặc đổi hướng.", ". Move it or change the heading.") }));
    for (const c of o.codes || []) notes.push(el("p", { class: "note", dataset: { kind: c[0] === "E" ? "err" : c[0] === "W" ? "warn" : "ok" }, text: `${c.split("_")[0]} · ${CODE[c] || c}` }));
    if (o.state === "ok") notes.push(el("p", { class: "note", dataset: { kind: "ok" }, text: t("Qua mọi phép kiểm.", "Passes every check.") }));
    if (o.box && (Math.abs(o.box.x - p.x) > 0.05 || Math.abs(o.box.y - p.y) > 0.05)) notes.push(el("p", { class: "note", text: t("Máy chỉnh vị trí {d} m để khớp mẫu nguồn.", "The engine shifted it {d} m to fit the donor.", { d: fmt(Math.hypot(o.box.x - p.x, o.box.y - p.y), 2) }) }));
    clear(insp, el("h2", { class: "sec" }, `${o.n} · ${o.label}`, el("span", { class: "grow" }), o.author === "ai" && el("span", { class: "tag", dataset: { kind: "ai" }, text: p.pending ? t("AI · chờ duyệt", "AI · pending") : "AI" })),
      field(t("Lớp", "Class"), cls),
      (S.glb[p.label]?.length > 1) && field(t("Mô hình GLB", "GLB model"), el("select", { onchange: (e) => patchPick(p.id, { asset: e.target.value || undefined }, t("đổi mô hình", "change model")) },
        el("option", { value: "", text: t("Tự chọn", "Automatic") }), S.glb[p.label].map((n) => el("option", { value: n, text: n.replaceAll("_", " "), selected: n === p.asset })))),
      el("div", { class: "grid3" }, field("X (m)", num(+p.x.toFixed(2), 0.1, (v) => patchPick(p.id, { x: clamp(v) }, t("dời vật", "move object")), { min: -60, max: 60 })),
        field("Y (m)", num(+p.y.toFixed(2), 0.1, (v) => patchPick(p.id, { y: clamp(v) }, t("dời vật", "move object")), { min: -60, max: 60 })),
        field(t("Hướng (°)", "Heading (°)"), num(o.yaw != null ? toDeg(o.yaw) : 0, 1, (v) => patchPick(p.id, { yaw: toYaw(v) }, t("xoay vật", "rotate object")), { min: -180, max: 180, disabled: p.yaw == null }))),
      el("label", { class: "check" }, auto, el("span", { text: t("Hướng tự động theo làn", "Heading follows the lane") })),
      el("div", { class: "grid2" }, field(t("Tư thế", "Pose"), pose), el("label", { class: "check", style: "align-self:end; min-block-size:1.75rem" }, free, el("span", { text: t("Bỏ luật vị trí", "Waive rules") }))),
      o.box && el("dl", { class: "kv" }, el("dt", { text: t("Kích thước", "Size") }), el("dd", { text: `${fmt(o.length, 2)} × ${fmt(o.width, 2)} × ${fmt(o.height, 2)} m` }),
        el("dt", { text: t("Điểm nhìn thấy", "Visible points") }), el("dd", { text: fmt(o.points) }), el("dt", { text: t("Cách xe", "Range") }), el("dd", { text: `${fmt(o.dist, 1)} m` }),
        (o.asset || o.box.donor) && el("dt", { text: t("Mẫu nguồn", "Donor") }), (o.asset || o.box.donor) && el("dd", { text: o.asset || o.box.donor }),
        p.track != null && el("dt", { text: t("Quỹ đạo", "Track") }), p.track != null && el("dd", { text: `#${p.track}` })),
      notes,
      el("div", { class: "row wrap" }, btn({ icon: "copy", label: t("Nhân bản", "Duplicate"), keys: "Mod+D", onclick: act.duplicate }), btn({ icon: "x-next", label: t("Chép sang frame sau", "Copy to next frame"), keys: "Shift+N", onclick: act.copyNext }),
        btn({ icon: "trash", label: t("Xoá", "Delete"), cls: "danger", keys: "Del", onclick: act.del })));
  }
  for (const ev of ["doc", "result", "frame", "select", "computing"]) on(ev, draw);
  draw();
  return [el("div", { class: "pane" }, head, list), insp];
}
function renderEnv() {
  const host = el("div", { class: "pane" });
  const set = (patch, label) => commit(label || t("đổi thời tiết", "change weather"), (d) => { Object.assign(d.weather, patch); });
  const slider = (key, label, min, max, step, unit) => {
    const out = el("output", { class: "num", text: `${S.doc.weather[key]} ${unit}` });
    return el("label", { class: "field" }, el("span", { class: "row" }, label, el("span", { class: "grow" }), out),
      el("input", { type: "range", min, max, step, value: S.doc.weather[key], oninput: (e) => { out.textContent = `${e.target.value} ${unit}`; }, onchange: (e) => set({ [key]: Number(e.target.value) }) }));
  };
  function draw() {
    const w = S.doc.weather, model = el("select", { onchange: () => { set({ model: model.value }, t("thời tiết: {m}", "weather: {m}", { m: WX[model.value] })); weatherFx(model.value); if (model.value !== "none") tally("weather", model.value, "set"); } }, Object.entries(WX).map(([v, l]) => el("option", { value: v, text: l, selected: v === w.model })));
    const p = S.result?.fid === S.fid ? S.result.stats : null;
    clear(host, el("h2", { class: "sec", text: t("Thời tiết (áp cho mọi frame của dự án)", "Weather (applies to every frame of the project)") }), field(t("Mô hình", "Model"), model),
      w.model === "fog" && slider("v", t("Tầm nhìn", "Visibility"), 20, 600, 10, "m"),
      w.model === "rain" && [slider("rate", t("Lượng mưa", "Rain rate"), 1, 200, 1, "mm/h"), slider("wet", t("Mặt đường ướt", "Wet road"), 0, 1, 0.1, ""), slider("spray", t("Bụi nước sau xe", "Tyre spray"), 0, 1, 0.1, "")],
      w.model === "snow" && [slider("snow", t("Tuyết, quy ra nước", "Snow, water equivalent"), 0.5, 10, 0.5, "mm/h"),
        el("p", { class: "note", dataset: { kind: "warn" }, text: t("Tuyết chưa hiệu chỉnh: nuScenes không có tuyết, các hằng số là ước đoán.", "Snow is uncalibrated: nuScenes has no snow, so its constants are guesses.") })],
      w.model === "naive" && slider("p", t("Tỉ lệ bỏ điểm", "Drop fraction"), 0.05, 0.9, 0.05, ""),
      w.model === "sensor" && [slider("rings", t("Số vòng laser chết", "Dead laser rings"), 0, 16, 1, ""), slider("sector", t("Góc bị che", "Blocked sector"), 0, 180, 5, "°"), slider("ghosts", t("Điểm ma", "Ghost points"), 0, 5000, 100, "")],
      w.model === "sensor" && el("p", { class: "note", dataset: { kind: "warn" }, text: t("Lỗi cảm biến là mô phỏng, chưa đối chiếu với dữ liệu lỗi thật.", "Sensor faults are simulated and not validated against real faulty data.") }),
      p && w.model !== "none" && el("dl", { class: "kv" }, el("dt", { text: t("Điểm trước", "Points before") }), el("dd", { text: fmt(p.points_before) }), el("dt", { text: t("Điểm sau", "Points after") }), el("dd", { text: `${fmt(p.points_after)} (${fmt((p.points_after / p.points_before - 1) * 100, 1)}%)` })),
      el("h2", { class: "sec", text: t("Ngẫu nhiên", "Randomness") }),
      field(t("Hạt giống", "Seed"), el("input", { type: "number", min: 0, max: 999999, value: S.doc.seed, onchange: (e) => commit(t("đổi hạt giống", "change seed"), (d) => { d.seed = Number(e.target.value) || 0; }) })),
      p?.desc && [el("h2", { class: "sec", text: t("Mô tả cảnh gốc", "Source scene") }), el("p", { class: "muted", text: p.desc })]);
  }
  for (const ev of ["doc", "result", "frame"]) on(ev, draw);
  draw();
  return host;
}

/* ---- camera strip: the server projects the same scene onto each camera image */
const CAM = { CAM_FRONT: t("Trước", "Front"), CAM_FRONT_LEFT: t("Trước trái", "Front left"), CAM_FRONT_RIGHT: t("Trước phải", "Front right"), CAM_BACK: t("Sau", "Back"), CAM_BACK_LEFT: t("Sau trái", "Back left"), CAM_BACK_RIGHT: t("Sau phải", "Back right") };
const CAM_ORDER = ["CAM_FRONT_LEFT", "CAM_FRONT", "CAM_FRONT_RIGHT", "CAM_BACK_LEFT", "CAM_BACK", "CAM_BACK_RIGHT"];
/* opts: { hot: [cameras that show an inserted object], note(c) -> caption suffix, open(c) -> own enlarged view } */
export function camStrip(host, names, url, opts = {}) {
  const list = CAM_ORDER.filter((c) => names.includes(c)).concat(names.filter((c) => !CAM_ORDER.includes(c))), hot = new Set(opts.hot || []);
  host.style.gridTemplateColumns = list.map((c) => (hot.has(c) ? "minmax(0, 2fr)" : "minmax(0, 1fr)")).join(" ");   // the cameras that matter get twice the width
  host.toggleAttribute("data-hot", hot.size > 0);
  clear(host, list.map((c) => {
    const name = CAM[c] || c, note = opts.note?.(c), open = () => (opts.open ? opts.open(c) : dialog({ title: name, wide: true, body: el("img", { class: "bigimg", src: url(c), alt: name }) }));
    return el("figure", { "data-hot": hot.has(c) ? "" : null, role: "button", tabIndex: 0, title: t("Bấm để phóng to", "Click to enlarge"), onclick: open, onkeydown: (e) => { if (e.key === "Enter") open(); } },
      el("img", { src: url(c), alt: name, loading: "lazy", decoding: "async" }), el("figcaption", { text: note ? `${name} · ${note}` : name }));
  }));
}

/* P1–P2: the inserted GLB models composited into the camera photos. One snapshot token per computed frame. */
const SEEN = { NO_OCCLUSION_DETECTED: t("hiện rõ", "fully visible"), PARTIALLY_OCCLUDED_ESTIMATED: t("bị che một phần", "partly occluded"), FULLY_OCCLUDED_ESTIMATED: t("bị che hoàn toàn", "fully occluded"),
  UNCERTAIN_FOREGROUND: t("hiện rõ, biên tiền cảnh chưa chắc", "visible, foreground edge uncertain"), OUT_OF_VIEW: t("ngoài khung hình", "out of view"), NOT_RENDERED: t("chưa ghép", "not rendered"), RENDER_FAILED: t("ghép lỗi", "render failed") };
function glbView(token, report, c) {
  // P1–P2 refuses its Cycles render for hand placements ("Đặt tay dùng Fast Preview"), so only the fast composite is offered here
  const url = (kind) => `/api/p1p2/rgb?token=${token}&camera=${c}&kind=${kind}`, img = el("img", { class: "bigimg", src: url("after"), alt: CAM[c] || c });
  const kinds = [["after", t("Đã ghép", "Composited")], ["overlay", t("Có khung hộp", "With cuboids")], ["original", t("Ảnh gốc", "Original")]];
  const seg = el("div", { class: "seg", role: "group", "aria-label": t("Kiểu ảnh", "Image kind") }, kinds.map(([k, label]) => el("button", { type: "button", text: label, "aria-pressed": String(k === "after"), onclick: (e) => {
    for (const b of seg.children) b.setAttribute("aria-pressed", String(b === e.currentTarget)); img.src = url(k); } })));
  const rows = (report.records || []).filter((r) => r.camera === c).sort((x, y) => x.object_id - y.object_id);
  dialog({ title: `${CAM[c] || c} · ${t("vật chèn ghép lên ảnh", "inserted objects composited")}`, wide: true, body: [seg, img,
    el("ul", { class: "list", style: "font-size:.75rem" }, rows.map((r) => el("li", { class: "item" }, el("span", { class: "st", dataset: { state: /OUT_OF_VIEW|NOT_RENDERED|FULLY/.test(r.visibility_status || r.status) ? "wait" : /FAILED/.test(r.status) ? "err" : "ok" } }),
      el("span", { class: "name", text: `${r.class} · ${(r.asset || "").replace(/@\d+$/, "")}` }), el("span", { class: "meta", text: (r.reason || SEEN[r.visibility_status || r.status] || r.status) + (r.occluded ? ` · ${Math.round(r.occlusion_fraction * 100)}%` : "") + (r.visible_pixels != null ? ` · ${fmt(r.visible_pixels)} px` : "") }))))] });
}
let camKey = "";
async function renderCams() {
  const host = document.getElementById("cams"), r = S.result, on = S.view.cams && S.mode === "compose" && r?.fid === S.fid && r.cams?.length;
  host.hidden = !on;
  if (!on) { camKey = ""; if (S.view.cams && S.mode === "compose" && r?.fid === S.fid && !r.cams?.length) say(t("Frame này không có ảnh camera trên máy.", "This frame has no camera images on this machine.")); return; }
  const token = r.p1p2_token || "", key = r.query + token;
  if (camKey === key) return;
  camKey = key;
  if (!token) {
    // without P1–P2 the server can only draw boxes and LiDAR points on the photo: say so once, or the missing GLB render looks like a bug
    if (!S.p1p2 && picks().length && !renderCams.told) { renderCams.told = true; say(t("Máy chủ này không có P1–P2: camera chỉ vẽ hộp và điểm LiDAR. Muốn ảnh ghép mô hình GLB, mở Studio ở cổng chạy P1–P2.", "This server runs without P1–P2: cameras only show boxes and LiDAR points. For GLB composites open the Studio on the port that runs P1–P2.")); }
    return camStrip(host, r.cams, (c) => `/api/play/camera?${r.query}&cam=${encodeURIComponent(c)}&show=box,shape`, { hot: picks().length && !r.partial ? [r.cams[0]] : [], note: r.partial ? () => t("đang ghép…", "compositing…") : null });
  }
  const rgb = (kind) => (c) => `/api/p1p2/rgb?token=${token}&camera=${c}&kind=${kind}`;
  camStrip(host, r.cams, rgb("original"), { note: () => t("đang ghép…", "compositing…") });
  try {
    const rep = await api("p1p2/render?token=" + token);
    if (camKey !== key) return;
    const seen = (c) => { const n = rep.per_camera?.[c]; return n ? n.visible + n.partial : 0; };
    camStrip(host, r.cams, rgb("after"), { hot: r.cams.filter((c) => rep.cameras?.[c]?.changed), note: (c) => (seen(c) ? t("{n} vật", "{n} objects", { n: seen(c) }) : ""), open: (c) => glbView(token, rep, c) });
    const blind = (rep.synthetic_count || 0) - (rep.rendered_unique_objects ?? rep.synthetic_count ?? 0);
    if (blind > 0) say(t("{n} vật chỉ có trên LiDAR, không camera nào thấy.", "{n} objects are LiDAR-only; no camera sees them.", { n: blind }));
  } catch (e) {
    if (camKey !== key) return;
    camKey = "";
    if (/hết hạn|expired/i.test(e.message)) { forget(r.query); scheduleCompute(0); } else say(e.message, "err");   // the server keeps only a few snapshots: ask for a fresh one
  }
}

/* ---- timeline */
/* Point cloud playback, looping. The scene's keyframes (2 Hz in nuScenes) are loaded ahead into the cache, and a frame not loaded yet holds
   the clock. When the scene has been baked for the 3D view, the camera also glides with the ego vehicle between two keyframes, along their
   poses, as the 3D view does: the picture moves at the screen's rate instead of in half-second jumps. Without it the frames just step. */
let playing = false, raf = 0;
const lerpPose = (A, B, u) => {   // translation straight, rotation rows blended then made orthonormal again
  const m = A.map((v, j) => v + (B[j] - v) * u), n = (o) => { const l = Math.hypot(m[o], m[o + 1], m[o + 2]); m[o] /= l; m[o + 1] /= l; m[o + 2] /= l; };
  n(0); const d = m[0] * m[3] + m[1] * m[4] + m[2] * m[5]; m[3] -= d * m[0]; m[4] -= d * m[1]; m[5] -= d * m[2]; n(3);
  m[6] = m[1] * m[5] - m[2] * m[4]; m[7] = m[2] * m[3] - m[0] * m[5]; m[8] = m[0] * m[4] - m[1] * m[3];
  return m;
};
async function playPC(on = !playing) {
  cancelAnimationFrame(raf); playing = on; emit("pcplay");
  const fr = frameOf(S.fid); if (!on || !fr) return;
  const same = S.frames.filter((f) => f.group === fr.group), i0 = same.findIndex((f) => f.id === S.fid);
  preload([...same.slice(i0 + 1), ...same.slice(0, i0)].map((f) => f.id));
  const w = await api(`world?dataset=${encodeURIComponent(S.dataset)}&scene=${encodeURIComponent(fr.group)}`).catch(() => null);
  if (!playing || frameOf(S.fid)?.group !== fr.group) return;
  const keys = w?.ready ? w.meta.frames : same.map((f, i) => ({ id: f.id, t: i / 2 }));
  const end = keys.at(-1).t + 0.5, at = (fid) => keys.find((f) => f.id === fid);
  let s = at(S.fid)?.t ?? 0, mine = S.fid, last = performance.now(), prev = null;
  const step = (now) => {
    if (!playing) return;
    const dt = Math.min((now - last) / 1000, 0.1); last = now;
    if (S.fid !== mine) { s = at(S.fid)?.t ?? s; mine = S.fid; prev = null; }   // the user picked a frame: play on from there
    const k = keys.reduce((a, b) => (Math.abs(b.t - s) < Math.abs(a.t - s) ? b : a));
    if (k.id !== S.fid && loaded(k.id)) { gotoFrame(k.id); mine = S.fid; }
    if (k.id === S.fid) s = (s + dt) % end;
    const M = at(S.fid)?.pose;
    if (M) {   // keep the camera where it was relative to the ego vehicle, which has moved on along the interpolated pose
      const a = keys.findLast((f) => f.t <= s) || keys[0], b = keys[keys.indexOf(a) + 1] || a, P = lerpPose(a.pose, b.pose, b === a ? 0 : Math.min(1, (s - a.t) / (b.t - a.t)));
      if (prev) { const c = view.getCam(), move = (q) => toEditor(M, toScene(P, toEditor(prev.P, toScene(prev.M, q)))); view.setCam(move(c.p), move(c.t)); }
      prev = { P, M };
    }
    raf = requestAnimationFrame(step);
  };
  raf = requestAnimationFrame(step);
}
function renderTimeline() {
  const host = document.getElementById("timeline"), ticks = el("div", { class: "ticks", role: "group", "aria-label": t("Các frame của cảnh", "Frames of the scene") }), label = el("span", { class: "num muted" });
  const playB = btn({ icon: "x-play", cls: "ghost icon", title: t("Phát", "Play"), keys: "Space", onclick: () => playPC() });
  on("pcplay", () => {   // a play button that becomes a pause button: the name says what a press does, so no aria-pressed
    const name = playing ? t("Dừng", "Pause") : t("Phát", "Play");
    playB.querySelector("use").setAttribute("href", playing ? "#x-pause" : "#x-play"); playB.title = `${name} (Space)`; playB.setAttribute("aria-label", name);
  });
  for (const ev of ["mode", "dataset", "viewopts"]) on(ev, () => { if (playing && (S.mode !== "compose" || ev === "dataset" || S.view.world)) playPC(false); });
  clear(host, btn({ icon: "x-prev", cls: "ghost icon", title: t("Frame trước", "Previous frame"), keys: "←", onclick: () => stepFrame(-1) }), playB, btn({ icon: "x-next", cls: "ghost icon", title: t("Frame sau", "Next frame"), keys: "→", onclick: () => stepFrame(1) }), ticks, label);
  function draw() {
    const fr = frameOf(S.fid); if (!fr) return clear(ticks);
    const same = S.frames.filter((f) => f.group === fr.group);
    clear(ticks, same.map((f) => { const list = S.doc.frames[f.id]; return el("button", { type: "button", "aria-current": String(f.id === S.fid), "data-has": list?.length ? "" : null, "data-pending": list?.some((p) => p.pending) ? "" : null,
      title: t("Frame {n}", "Frame {n}", { n: f.index }) + (list?.length ? ` · ${list.length} ${t("vật", "objects")}` : ""), "aria-label": t("Frame {n}", "Frame {n}", { n: f.index }), onclick: () => gotoFrame(f.id) }); }));
    label.textContent = `${fr.group} · ${fr.index}/${same.length}`;
  }
  for (const ev of ["frame", "doc", "dataset"]) on(ev, draw);
  draw();
}

/* ---- overlays on the stage */
function renderStage() {
  const pend = document.getElementById("pending"), hint = document.getElementById("hint"), busy = document.getElementById("busy");
  clear(busy, el("span", { class: "spin" }), el("span", { text: t("Đang tính…", "Computing…") }));
  const draw = () => {
    const all = pendingAll(), here = all.filter((x) => x.fid === S.fid).length, frames = new Set(all.map((x) => x.fid)).size;
    pend.hidden = !all.length || S.mode !== "compose";
    if (all.length) clear(pend, icon("spark"), el("span", { text: t("AI đề xuất {n} vật trên {f} frame", "AI proposes {n} objects on {f} frames", { n: all.length, f: frames }) + (here !== all.length ? t(" ({h} ở frame này)", " ({h} in this frame)", { h: here }) : "") }),
      btn({ label: t("Giữ tất cả", "Keep all"), cls: "primary", keys: "Mod+Enter", onclick: act.keepAll }), btn({ label: t("Bỏ tất cả", "Discard all"), onclick: act.dropAll }));
    hint.hidden = S.mode !== "compose"; hint.textContent = S.view.compare ? t("Đang xem scene gốc, chưa chèn gì.", "Showing the original scene, before any insertion.")
      : S.tool === "place" && S.place.donor ? t("Bấm vào cảnh để đặt mẫu {l} đã chọn (một lần). Esc để thôi.", "Click in the scene to place the chosen {l} sample (once). Esc to stop.", { l: S.place.donor.label }) : TOOLS[S.tool];
    busy.hidden = !S.computing;
  };
  for (const ev of ["doc", "frame", "tool", "viewopts", "computing", "mode", "result"]) on(ev, draw);
  draw();
}

export function initCompose() {
  view = createView(document.getElementById("view"), document.getElementById("badges"), {
    onSelect: (id) => { select(id); },
    onPlace: place, onPath: path, onCamera: () => world?.link("pc"),
    onMove: (id, dx, dy) => { const p = picks().find((q) => q.id === id); if (p) patchPick(id, { x: clamp(p.x + dx), y: clamp(p.y + dy) }, t("dời {l}", "move {l}", { l: p.label })); },
    onRotate: (id, yaw) => patchPick(id, { yaw }, t("xoay vật", "rotate object")),
    onHover: (x, y) => { document.getElementById("st-info").textContent = `x ${x.toFixed(1)}  y ${y.toFixed(1)}  ·  ${Math.hypot(x, y).toFixed(1)} m` + (S.result?.fid === S.fid ? `  ·  ${fmt(S.result.stats.points_after)} ${t("điểm", "pts")}  ·  ${S.result.stats.ms} ms` : ""); },
  });
  document.getElementById("view-help").textContent = t("Khung nhìn 3D của point cloud. Mọi vật chèn đều có trong danh sách Vật đã chèn bên phải, sửa được bằng bàn phím.", "3D view of the point cloud. Every inserted object is also in the Inserted objects list on the right and can be edited from the keyboard.");
  renderTools(); renderTimeline(); renderStage();
  leftTabs = tabs(document.getElementById("left"), [{ id: "ai", label: "AI", icon: "spark", render: renderAI }, { id: "scenes", label: t("Cảnh", "Scenes"), icon: "data", render: renderScenes }, { id: "library", label: t("Thư viện", "Library"), icon: "cube", render: renderLibrary }], { remember: "left", label: t("Nguồn", "Sources") });
  rightTabs = tabs(document.getElementById("right"), [{ id: "objects", label: t("Vật thể", "Objects"), render: renderObjects, count: true }, { id: "env", label: t("Môi trường", "Environment"), render: renderEnv }], { remember: "right", label: t("Chi tiết", "Details") });
  let showProposal = false;   // after an AI proposal lands, bring its first object into view once
  on("ai-applied", () => { showProposal = true; });
  on("result", () => {
    syncView(); renderCams();
    const o = showProposal && objects().find((x) => x.pending && x.state !== "wait");
    if (o) { showProposal = false; select(o.id); view.focus(o, 40); }
  });
  on("doc", syncView);
  on("frame", () => { if (S.result?.fid !== S.fid) view.setScene(null); });
  on("select", () => { view.setSelection(S.sel); drawRays(); });
  on("frame", drawRays); on("mode", drawRays);
  initRays(document.getElementById("rays"));
  world = initWorld({ onPlace: place, view });
  on("tool", () => { view.setTool(S.tool, S.label); syncView(); });
  on("dataset", () => view.setForward(S.flip ? -1 : 1));
  on("theme", () => view.retheme());
  return { view, leftTabs, rightTabs, syncView, world };
}
export const getView = () => view;
