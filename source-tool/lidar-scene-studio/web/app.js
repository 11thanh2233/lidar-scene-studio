/* app.js — giao diện LiDAR Scene Studio. Tính toán nằm ở worker.js (Python trong trình duyệt); file này lo mở dữ liệu,
   khung nhìn 3D (three.js), đặt vật bằng chuột, bảng thuộc tính, công thức (recipe), hoàn tác và xuất file. */
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { LineSegments2 } from "three/addons/lines/LineSegments2.js";
import { LineSegmentsGeometry } from "three/addons/lines/LineSegmentsGeometry.js";
import { LineMaterial } from "three/addons/lines/LineMaterial.js";
import { raysThrough } from "./rays.js";

const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => {
  const n = Object.assign(document.createElement(tag), props);
  for (const k of kids.flat()) if (k != null && k !== false) n.append(k);
  return n;
};
const store = { get: (k, d) => { try { return localStorage.getItem(k) ?? d; } catch { return d; } }, set: (k, v) => { try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch { /* bỏ qua */ } } };
const r1 = (v) => Math.round(v * 10) / 10;
const r3 = (v) => Math.round(v * 1000) / 1000;
const deg = (yaw) => ((Math.round(yaw * 180 / Math.PI) % 360) + 360) % 360;
const calm = matchMedia("(prefers-reduced-motion: reduce)");
const SVG = "http://www.w3.org/2000/svg";
function ico(name, cls = "ic") {
  const s = document.createElementNS(SVG, "svg"), u = document.createElementNS(SVG, "use");
  s.setAttribute("class", cls); s.setAttribute("aria-hidden", "true"); u.setAttribute("href", "#i-" + name);
  s.append(u);
  return s;
}

/* ---------------------------------------------------------------- hai ngôn ngữ
   Chữ tiếng Việt của phần tĩnh lấy thẳng từ index.html; ở đây chỉ có chữ động và bản tiếng Anh. */
const VI = {
  engineReady: "Python sẵn sàng", engineFail: "Không khởi động được Python", noFiles: "Không có file .zip, .pcd hay .bin nào trong lựa chọn.",
  opening: "Đang đọc dữ liệu…", opened: "Đã mở {n} frame.", restored: "Khôi phục {n} vật từ phiên trước.",
  noData: "Chưa mở dữ liệu", frames: "Frame", labels: "Nhãn", points: "Điểm mỗi frame", images: "Ảnh camera",
  slotData: "{n} mẫu", slotMesh: "mô hình 3D", noClass: "Bộ dữ liệu này chưa có lớp nào để chèn.", noMatch: "Không có lớp nào khớp.",
  realCount: "{n} nhãn có sẵn trong frame.", none: "Chưa chèn vật nào vào frame này.",
  ok: "Hợp lệ · {n} điểm", okWarn: "Hợp lệ, lưu ý: {w} · {n} điểm", bad: "Lỗi: {w}", fail: "Không đặt được: {w}", pending: "Đang tính…",
  placed: "Đã đặt {name}.", moved: "Đã dời {name}.", removed: "Đã xoá {name}.", turned: "Đã xoay {name}.", edited1: "Đã sửa {name}.", duped: "Đã nhân bản {name}.",
  cantPlace: "Không đặt được ở đây: {w}", aim: "Hướng {d}°", looksGood: "Đặt được",
  hudPlace: "Đang đặt: {name} · Bấm để đặt · Giữ và kéo để chọn hướng · Esc để thôi", hudTrajA: "Quỹ đạo của {name}: bấm điểm xuất phát", hudTrajB: "Quỹ đạo của {name}: bấm điểm đến",
  hudCompare: "Đang xem bản gốc: chưa chèn vật, chưa có thời tiết",
  raySpeedV: "{v} m/giây", rayTitle: "Tia quét", rayAfter: "Tia qua hộp {name}: sau khi chèn", rayBefore: "Tia qua hộp {name}: bản gốc",
  trajNoPose: "Bộ dữ liệu này không có vị trí xe theo từng frame nên chưa tạo được quỹ đạo.", trajText: "{name} đi thẳng {d} m, bắt đầu từ frame này.",
  trajDone: "Đã tạo quỹ đạo của {name} qua {n} frame.", suggested: "Đã tự đặt {n} vật.", suggestNone: "Không tìm được vị trí hợp lệ trong frame này.",
  suggestAllRun: "Đang tự đặt: frame {i}/{n}", suggestAllDone: "Đã tự đặt {n} vật trên {f} frame.", copied: "Đã chép {n} vật sang frame sau.", lastFrame: "Đây là frame cuối.",
  undone: "Đã hoàn tác.", redone: "Đã làm lại.", nothing: "Không còn thao tác để hoàn tác.", cleared: "Đã xoá {n} vật khỏi frame này.", weatherSet: "Đã đổi thời tiết.",
  wOff: "tắt", wLevels: ["mưa nhỏ", "mưa vừa", "mưa to", "mưa rất to"], perHour: "mm/giờ", auto: "theo mẫu",
  kvName: "Tên", kvPoints: "Số điểm", kvReal: "Nhãn có sẵn", kvSyn: "Vật đã chèn", kvIssues: "Cần xem lại", kvRange: "Khoảng cách tới xe", kvSize: "Kích thước", kvIn: "Điểm trong hộp", kvTrack: "Quỹ đạo",
  cursor: "x {x} · y {y} · {r} m", npts: "{n} điểm", thSystem: "Theo hệ thống (đang {s})", thLight: "Sáng", thDark: "Tối", sLight: "sáng", sDark: "tối",
  rvFrames: "Frame đã sửa", rvPlaced: "Vật đặt được", rvFailed: "Không đặt được", rvErrors: "Vật có lỗi", rvNone: "Chưa chèn vật nào.", open: "Mở",
  building: "Đang tạo gói xuất…", built: "Đã tạo: {f} frame, {c} cuboid ({s} vật chèn), {i} ảnh camera.", dlBundle: "Tải cả gói (.zip)", dl: "Chỉ {name}", labelsCopied: "Đã chép khai báo nhãn.", copyFail: "Không chép được, hãy chép tay.",
  recipeBad: "File này không phải công thức của LiDAR Scene Studio.", recipeOk: "Đã mở công thức: {n} vật trên {f} frame.", recipeMiss: "Bỏ qua {n} frame không có trong dữ liệu đang mở.",
  delOne: "Xoá vật {name}",
  why: { no_donor: "không có mẫu lớp này ở khoảng cách đó", no_yaw: "không có mẫu lớp này nhìn từ góc đó", off_road: "ngoài vùng lái được",
    overlap: "chồng lên vật khác hoặc xe", occupied: "vị trí có vật cản", occluded: "bị che gần hết", dz: "mặt đất chênh quá nhiều", wrong_way: "ngược chiều làn",
    far: "xa quá 60 m", range: "lớp này chỉ có mẫu từ {a} đến {b} m" },
  code: { E1_overlap: "chồng lên vật khác", E2_off_road: "ngoài vùng lái được", E3_float: "lơ lửng", E3_sink: "chìm dưới mặt đường", E4_occupied: "đè lên vật cản",
    E5_empty: "không còn điểm", W5_sparse: "dưới 5 điểm", W6_density: "mật độ điểm bất thường", W7_no_shadow: "thiếu bóng che", W8_wrong_way: "ngược chiều làn", I_free: "bỏ kiểm tra hợp lệ" },
};
const EN = {
  dataTip: "Dataset details", help: "Shortcuts and log", exportCta: "Export to CVAT", engineLoading: "Loading Python…", engineReady: "Python ready", engineFail: "Python failed to start",
  hero: "Insert objects and simulate weather in LiDAR point clouds",
  heroText: "Open your dataset, place extra vehicles, people and animals in any frame, see the validity check as you place, then export one bundle that imports straight into CVAT. All computation runs in this browser; your data never leaves your machine.",
  dropTitle: "Drop files or a folder here", dropFormats: "CVAT 3D zip · KITTI folder · nuScenes folder · loose .pcd / .bin files", pickFiles: "Choose files", pickDir: "Choose folder", useSample: "Open sample scene",
  f1t: "Precise manual placement", f1: "Pick a class, click to place, drag to set the heading, edit coordinates as numbers. Every action can be undone.",
  f2t: "True to the sensor", f2: "Objects sit on the ground, get occluded and cast a shadow on the scene behind. Each one is checked for overlap, position and point density.",
  f3t: "Export for CVAT", f3: "One bundle with point clouds, camera images and labels. Inserted objects carry their own attribute for filtering in review.",
  editorTitle: "Scene editor", leftPanel: "Library and object list", libTitle: "Object library", libSearch: "Filter classes", libList: "Choose a class to place",
  accMode: "Skip validity checks (accident scene)", poseNext: "Pose of next object", pose: "Pose", poseUp: "Upright", poseSide: "On its side", poseRoof: "On its roof",
  placedTitle: "Inserted objects", suggest: "Auto-place 3", suggestAll: "Auto-place all frames", copyNext: "Copy to next frame", clearFrame: "Clear frame",
  toolbar: "Viewport tools", gTools: "Tools", gView: "View", gCompare: "Compare", gHist: "History",
  tSelect: "Select and move (V)", tPlace: "Place object (P)", tPath: "Path across frames (L)", tSelectS: "Select", tPlaceS: "Place", tPathS: "Path",
  v3d: "3D perspective (T)", vTop: "Top view (T)", home: "Reset view (H)", focusSel: "Go to selected object (F)", compare: "Show original without insertions (C)", compareS: "Original",
  undo: "Undo (Ctrl+Z)", redo: "Redo (Ctrl+Shift+Z)", undoShort: "Undo", canvas: "3D view of the point cloud. Every inserted object is also in the Inserted objects list.",
  timeline: "Timeline", first: "First frame", prev: "Previous frame (,)", play: "Play through frames (Space)", next: "Next frame (.)", last: "Last frame", frameSlider: "Choose frame", frameNo: "Frame",
  rightPanel: "Properties and settings", tabs: "Right panel", tabProps: "Properties", tabEnv: "Environment", tabView: "Display",
  inspEmpty: "Nothing selected. Click an object in the viewport or in the Inserted objects list to view and edit its properties.", frameInfo: "Current frame",
  gPos: "Position", gHead: "Heading", headingDeg: "Angle (°)", rotL: "Rotate left 15° (Q)", rotR: "Rotate right 15° (E)", gCase: "Scenario", sAcc: "Skip validity checks (accident)",
  goTo: "Go to", dup: "Duplicate", del: "Delete",
  weatherTitle: "Weather", weatherNote: "Applies to every frame, in the view and in the export.", wNone: "Clear", wRain: "Rain", wFog: "Fog", wSnow: "Snow", wSnowRate: "Snow, water equivalent (uncalibrated)", wNaive: "Uniform drop",
  wRate: "Rain rate", wSpray: "Tyre spray behind moving vehicles", wWet: "Road wetness", wVis: "Visibility", wDrop: "Share of points dropped",
  wSensor: "Sensor fault", wRings: "Dead laser rings", wSector: "Blocked sector (mud, leaves on the window)", wGhosts: "Crosstalk ghost points",
  rulesTitle: "Placement rules", roadOpt: "Only allow placement on the drivable area (estimated from the point cloud)",
  dispPoints: "Point cloud", colorBy: "Colour by", cHeight: "Height above ground", cInt: "Intensity", cFlat: "Single colour", pointSize: "Point size",
  dispOver: "Overlays", showReal: "Existing label boxes", showRings: "10 m range rings", showMini: "Top-down minimap", uiTitle: "Interface", theme: "Colour mode", progress: "Progress", loading: "Loading",
  dsOpened: "Open dataset", dsClasses: "Labels by class", openOther: "Open other data", close: "Close",
  exportTitle: "Export to CVAT", reviewTitle: "Review each inserted object", thFrame: "Frame", thObj: "Object", thPos: "Position", thState: "Check result", onlyEdited: "Export only frames with inserted objects", build: "Build export bundle",
  howTitle: "How to import into CVAT", how1: "Create a new task. In the labels section open the Raw tab and paste the label spec (the button below copies it).",
  how2: "In the file section upload task.zip, then Submit.", how3: "Open the task, Actions, Upload annotations, format \"Datumaro 3D 1.0\", choose annotations.zip.",
  how4: "In the job, use Filters with origin == synthetic to see only inserted objects.", labelsJson: "Label spec for CVAT", copy: "Copy label spec",
  recipeTitle: "Recipe (share without sending data)", recipeText: "A recipe is a small file with every inserted object, the weather and the seed. Anyone with the same dataset can open it and rebuild this exact scene.",
  recipeSave: "Save recipe", recipeLoad: "Open recipe", trajTitle: "Path across frames", trajN: "Frames", trajMake: "Create path", cancel: "Cancel",
  helpTitle: "Shortcuts and mouse", k1: "Choose a library class to place", kTools: "Select · Place · Path tools", kClickT: "Click", kClick: "Place an object of the active class, or select an inserted one",
  kAimT: "Hold and drag", kAim: "While placing: place the object and set its heading", kDragT: "Drag an object", kDrag: "Move it elsewhere", kOrbitT: "Drag empty space",
  kOrbit: "Orbit the view (right button while placing); wheel zooms; double-click goes to that point", kR: "Rotate the selected object 15° left / right", kDup: "Duplicate · delete the selected object",
  kUndo: "Undo / redo", kEsc: "Stop placing, deselect", kT: "Toggle 3D / top view · reset view · go to selected object", kC: "Toggle the original scene without insertions", kFrame: "Previous / next frame · play", log: "Log",
  noFiles: "No .zip, .pcd or .bin file in the selection.", opening: "Reading data…", opened: "Opened {n} frames.", restored: "Restored {n} objects from the last session.",
  noData: "No data open", frames: "Frames", labels: "Labels", points: "Points per frame", images: "Camera images",
  slotData: "{n} samples", slotMesh: "3D model", noClass: "This dataset has no class to insert yet.", noMatch: "No class matches.", realCount: "{n} existing labels in this frame.", none: "No object inserted in this frame yet.",
  ok: "Valid · {n} points", okWarn: "Valid, note: {w} · {n} points", bad: "Error: {w}", fail: "Could not place: {w}", pending: "Computing…",
  placed: "Placed {name}.", moved: "Moved {name}.", removed: "Deleted {name}.", turned: "Rotated {name}.", edited1: "Edited {name}.", duped: "Duplicated {name}.",
  cantPlace: "Cannot place here: {w}", aim: "Heading {d}°", looksGood: "Can place",
  hudPlace: "Placing: {name} · Click to place · Hold and drag to set heading · Esc to stop", hudTrajA: "Path of {name}: click the start point", hudTrajB: "Path of {name}: click the end point",
  hudCompare: "Showing the original: no inserted objects, no weather",
  rays: "Scan rays through the selected object (X)", raysS: "Rays", kX: "Toggle scan rays through the selected object",
  rayTitle: "Scan rays", rayAfter: "Rays through the {name} box: after insertion", rayBefore: "Rays through the {name} box: original",
  rayHint: "Select an inserted object to see the rays that cross its box.", rayHit: "Stops on the inserted object", rayStop: "Stops before reaching the box",
  rayPass: "Passes through to the background", rayStyle: "Ray style", rayStill: "Still", rayMove: "Moving", raySpeed: "Ray speed", raySpeedV: "{v} m/s",
  trajNoPose: "This dataset has no per-frame vehicle pose, so paths cannot be created.", trajText: "{name} travels {d} m in a straight line, starting at this frame.",
  trajDone: "Created the path of {name} across {n} frames.", suggested: "Auto-placed {n} objects.", suggestNone: "No valid position found in this frame.",
  suggestAllRun: "Auto-placing: frame {i}/{n}", suggestAllDone: "Auto-placed {n} objects on {f} frames.", copied: "Copied {n} objects to the next frame.", lastFrame: "This is the last frame.",
  undone: "Undone.", redone: "Redone.", nothing: "Nothing left to undo.", cleared: "Removed {n} objects from this frame.", weatherSet: "Weather changed.",
  wOff: "off", wLevels: ["light rain", "moderate rain", "heavy rain", "very heavy rain"], perHour: "mm/h", auto: "from sample",
  kvName: "Name", kvPoints: "Points", kvReal: "Existing labels", kvSyn: "Inserted objects", kvIssues: "Need review", kvRange: "Distance to ego", kvSize: "Size", kvIn: "Points in box", kvTrack: "Path",
  cursor: "x {x} · y {y} · {r} m", npts: "{n} points", thSystem: "System (currently {s})", thLight: "Light", thDark: "Dark", sLight: "light", sDark: "dark",
  rvFrames: "Edited frames", rvPlaced: "Objects placed", rvFailed: "Could not place", rvErrors: "Objects with errors", rvNone: "Nothing inserted yet.", open: "Open",
  building: "Building the export bundle…", built: "Built: {f} frames, {c} cuboids ({s} inserted), {i} camera images.", dlBundle: "Download bundle (.zip)", dl: "{name} only", labelsCopied: "Label spec copied.", copyFail: "Copy failed; please copy by hand.",
  recipeBad: "This file is not a LiDAR Scene Studio recipe.", recipeOk: "Recipe opened: {n} objects on {f} frames.", recipeMiss: "Skipped {n} frames that are not in the open dataset.",
  delOne: "Delete object {name}",
  why: { no_donor: "no sample of this class at that distance", no_yaw: "no sample of this class seen from that angle", off_road: "outside the drivable area",
    overlap: "overlaps another object or the vehicle", occupied: "an obstacle is there", occluded: "almost fully occluded", dz: "ground level differs too much", wrong_way: "against the lane direction",
    far: "beyond 60 m", range: "this class only has samples from {a} to {b} m" },
  code: { E1_overlap: "overlaps another object", E2_off_road: "off the drivable area", E3_float: "floating", E3_sink: "sunk into the road", E4_occupied: "on an obstacle",
    E5_empty: "no points left", W5_sparse: "under 5 points", W6_density: "unusual point density", W7_no_shadow: "missing shadow", W8_wrong_way: "against the lane", I_free: "validity checks skipped" },
};
let lang = store.get("lss.lang", "en");   // mặc định tiếng Anh; ai đã chọn tiếng Việt thì giữ
for (const n of document.querySelectorAll("[data-i]")) VI[n.dataset.i] ??= n.textContent;
for (const n of document.querySelectorAll("[data-i-aria]")) VI[n.dataset.iAria] ??= n.getAttribute("aria-label");
for (const n of document.querySelectorAll("[data-i-tip]")) VI[n.dataset.iTip] ??= n.getAttribute("aria-label");
for (const n of document.querySelectorAll("[data-i-ph]")) VI[n.dataset.iPh] ??= n.placeholder;
const dict = () => (lang === "en" ? EN : VI);
const fill = (s, vars) => String(s).replace(/\{(\w+)\}/g, (_, n) => vars?.[n] ?? "");
const t = (k, vars) => fill(dict()[k] ?? VI[k] ?? k, vars);
const why = (k, vars) => fill(dict().why[k] ?? VI.why[k] ?? k, vars);
const code = (c) => dict().code[c] ?? c;
const num = (v) => Number(v).toLocaleString(lang);

/* ---------------------------------------------------------------- hình vẽ nét cho từng lớp vật (một màu, theo màu chữ) */
const ICONS = [
  [/bus/i, '<rect x="3" y="8" width="26" height="15" rx="3"/><path d="M7 12h5v4H7zM14 12h5v4h-5zM21 12h5v4h-5z"/><circle cx="9" cy="24" r="2.5"/><circle cx="23" cy="24" r="2.5"/>'],
  [/truck|trailer|construction/i, '<rect x="3" y="8" width="17" height="15" rx="2"/><path d="M20 13h6l3 5v5h-9z"/><circle cx="9" cy="24" r="2.5"/><circle cx="24" cy="24" r="2.5"/>'],
  [/motor/i, '<circle cx="8" cy="22" r="4.500"/><circle cx="24" cy="22" r="4.500"/><path d="M8 22l6-9h6l4 9M14 13l-2-3h-3M20 13l3-4"/>'],
  [/bicy|cycl|bike/i, '<circle cx="8" cy="21" r="5"/><circle cx="24" cy="21" r="5"/><path d="M8 21l6-9 6 9H8M14 12h-3M20 21l-3-11h4"/>'],
  [/child/i, '<circle cx="16" cy="11" r="3.500"/><path d="M16 15v7M16 17l-5 3M16 17l5 3M16 22l-3 6M16 22l3 6"/>'],
  [/ped|person|human/i, '<circle cx="16" cy="7" r="3.500"/><path d="M16 11v10M16 14l-6 4M16 14l6 4M16 21l-4 8M16 21l4 8"/>'],
  [/cone/i, '<path d="M12 26 16 6l4 20zM13.500 18h5M7 26h18"/>'],
  [/barrier|debris|pushable|tire|branch|cargo_box|cart/i, '<rect x="3" y="11" width="26" height="9" rx="2"/><path d="M9 11l-4 9M16 11l-4 9M23 11l-4 9M8 20v7M24 20v7"/>'],
  [/buffalo/i, '<ellipse cx="14" cy="18" rx="10" ry="6"/><circle cx="25" cy="13" r="4"/><path d="M22 10q-2-6-7-5M27 10q3-5 2-8M7 23v5M12 24v4M17 24v4M21 22v6"/>'],
  [/cow|animal/i, '<ellipse cx="14" cy="18" rx="10" ry="6"/><circle cx="25" cy="13" r="4"/><path d="M23 10l-1-3M27 10l1-3M7 23v5M12 24v4M17 24v4M21 22v6"/>'],
  [/car|van|vehicle/i, '<path d="M8 15l3-7h10l3 7z"/><rect x="3" y="15" width="26" height="8" rx="3"/><circle cx="9" cy="24" r="2.500"/><circle cx="23" cy="24" r="2.500"/>'],
  [/./, '<path d="M16 4 28 10v12l-12 6-12-6V10zM4 10l12 6 12-6M16 16v12"/>'],
];
function icon(label) {
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", "0 0 32 32"); svg.setAttribute("aria-hidden", "true"); svg.setAttribute("class", "cls");
  svg.innerHTML = ICONS.find(([re]) => re.test(label))[1];
  return svg;
}

/* ---------------------------------------------------------------- trạng thái */
let savedDisplay = {};
try { savedDisplay = JSON.parse(store.get("lss.display", "{}")) || {}; } catch { /* thiết lập cũ hỏng thì bỏ */ }
const S = { info: null, order: [], fid: null, palette: [], tool: null, last: null, sel: -1, view: null, before: null, traj: null, top: false, fx: null, compare: false, playing: false, rays: { on: false, move: false, speed: 14, count: null, before: false },
  recipe: { frames: {}, weather: { model: "none" }, seed: 42 }, hist: [], redo: [], defaults: { pose: "", free: false }, engine: "loading",
  display: { color: "height", size: 2, real: true, rings: true, mini: true, ...savedDisplay } };
const picks = (fid = S.fid) => S.recipe.frames[fid] || [];
const cls = (label) => S.palette.find((p) => p.label === label);
const idx = () => S.order.indexOf(S.fid);
const sig = () => S.info ? `lss.recipe.${S.info.format}|${S.order.length}|${S.order[0]}|${S.order[S.order.length - 1]}` : "";
const nameOf = (i, fid = S.fid) => picks(fid)[i] ? picks(fid)[i].label : "";

/* thông báo ở thanh trạng thái: nằm yên tới thông báo sau, kèm nút Hoàn tác; mọi thông báo đều vào Nhật ký */
let said = { text: "", bad: false, undo: false };
function paintMsg(temp) {
  $("msg").textContent = temp ?? said.text;
  $("msg").classList.toggle("bad", temp == null && said.bad);
  $("msg-undo").hidden = temp != null || !said.undo || !S.hist.length;
}
function say(text, opt = {}) {
  said = { text, bad: !!opt.bad, undo: !!opt.undo };
  paintMsg();
  $("logs").prepend(el("li", { textContent: `${new Date().toLocaleTimeString(lang)} · ${text}` }));
  while ($("logs").children.length > 40) $("logs").lastChild.remove();
}

/* ---------------------------------------------------------------- luồng nền Python */
const worker = new Worker("worker.js");
// tin tiến độ từ worker.js và webapi.py viết bằng tiếng Việt; bản tiếng Anh tra theo đúng câu
const PROGRESS_EN = {
  "Đang tải Python cho trình duyệt (lần đầu khoảng 20 MB, các lần sau lấy từ bộ nhớ đệm)": "Loading Python for the browser (about 20 MB the first time, cached after that)",
  "Đang tải thư viện tính toán numpy": "Loading the numpy library",
  "Đang nạp pipeline": "Loading the pipeline",
  "Dựng kho vật nguồn từ dữ liệu của bạn": "Building the object bank from your data",
  "Đóng gói từng frame": "Packing each frame",
};
const fmtName = (f) => (lang === "en" && f === "Cảnh mẫu dựng sẵn" ? "Built-in sample scene" : f);   // tên định dạng từ webapi.py
const waiting = new Map();
let seq = 0, busy = 0;
worker.onmessage = ({ data: m }) => {
  if (m.type === "progress") {
    paintMsg((lang === "en" ? PROGRESS_EN[m.text] ?? m.text : m.text) + (m.total ? ` (${m.done}/${m.total})` : "…"));
    $("bar").hidden = false;
    if (m.total) { $("bar").max = m.total; $("bar").value = m.done; } else $("bar").removeAttribute("value");
    return;
  }
  if (m.type === "ready") { S.engine = "ready"; engineChip(); $("bar").hidden = busy === 0; paintMsg(); return boot(); }
  if (m.type === "fatal") { S.engine = "fail"; engineChip(); return say(m.error, { bad: true }); }
  const p = waiting.get(m.id);
  waiting.delete(m.id);
  if (--busy === 0) { $("bar").hidden = true; paintMsg(); }
  setBusy();
  m.ok ? p.ok(m.result) : p.no(new Error(m.error));
};
const setBusy = () => { for (const e of [$("drop"), $("viewport")]) e.setAttribute("aria-busy", busy > 0); };   // hiện vòng xoay ở vùng mở dữ liệu và khung 3D
const call = (op, args) => new Promise((ok, no) => { const id = ++seq; busy += 1; setBusy(); waiting.set(id, { ok, no }); worker.postMessage({ id, op, args }); });
function engineChip() {
  $("engine").textContent = t(S.engine === "ready" ? "engineReady" : S.engine === "fail" ? "engineFail" : "engineLoading");
  $("engine-dot").dataset.state = S.engine;
}

/* ---------------------------------------------------------------- mở dữ liệu */
async function readEntry(entry, path, out) {   // thư mục kéo thả: đi hết cây, giữ đường dẫn tương đối
  if (entry.isFile) return new Promise((ok) => entry.file((f) => { out.push({ name: path + f.name, file: f }); ok(); }, ok));
  const reader = entry.createReader();
  for (;;) {
    const batch = await new Promise((ok) => reader.readEntries(ok, () => ok([])));
    if (!batch.length) break;
    for (const e of batch) await readEntry(e, path + entry.name + "/", out);
  }
}
async function openFiles(files) {
  files = files.filter((f) => /\.(zip|pcd|bin|json|jpe?g|png|txt)$/i.test(f.name));
  if (!files.some((f) => /\.(zip|pcd|bin)$/i.test(f.name))) return say(t("noFiles"), { bad: true });
  say(t("opening"));
  try { await loaded(await call("open", { files })); } catch (e) { say(e.message, { bad: true }); }
}
function setMode(mode) {
  document.body.dataset.mode = mode;
  $("landing").hidden = mode !== "landing"; $("editor").hidden = mode !== "editor";
  $("b-data").hidden = !S.info; $("b-export").hidden = mode !== "editor";
  if (mode === "editor") Scene.resize();
}
async function loaded(info) {
  S.info = info; S.order = info.frames.map((f) => f.id); S.fid = S.order[0]; S.sel = -1; S.tool = null; S.last = null; S.view = null; S.before = null; S.traj = null; S.playing = false;
  S.recipe = { frames: {}, weather: { model: "none" }, seed: 42 }; S.hist = []; S.redo = [];
  let restored = 0;
  try {
    const old = JSON.parse(store.get(sig(), "null"));
    if (old && old.frames) { for (const k of Object.keys(old.frames)) if (!S.order.includes(k)) delete old.frames[k]; S.recipe = old; restored = Object.values(old.frames).flat().length; }
  } catch { /* phiên cũ hỏng thì bỏ */ }
  $("ds-name").textContent = `${fmtName(info.format)} · ${info.frames.length} frame${lang === "en" && info.frames.length !== 1 ? "s" : ""}`;
  renderDataset();
  say(t("opened", { n: S.order.length }) + (restored ? " " + t("restored", { n: restored }) : ""));
  S.palette = await call("palette");
  setMode("editor");
  renderLibrary(); paintTools(); renderTimeline();
  await refresh();
  Scene.home(true);
}
function renderDataset() {
  const i = S.info;
  $("ds-format").textContent = fmtName(i.format);
  const fact = (k, v) => el("div", { className: "fact" }, el("b", { textContent: num(v) }), el("span", { textContent: t(k) }));
  $("ds-facts").replaceChildren(fact("frames", i.frames.length), fact("labels", i.labels), fact("points", i.points), fact("images", i.images));
  const max = Math.max(1, ...i.classes.map((c) => c[1]));
  $("ds-classes-wrap").hidden = !i.classes.length;
  $("ds-classes").replaceChildren(...i.classes.map(([c, n]) => el("div", { className: "barrow" }, el("span", { textContent: c }),
    el("span", {}, Object.assign(el("i"), { style: `--v:${n / max}` })), el("span", { textContent: num(n) }))));
  $("ds-notes").replaceChildren(...i.notes.map((n) => el("li", { textContent: n })));
}

/* ---------------------------------------------------------------- công thức, hoàn tác */
function change(fn, note, fx) {
  S.hist.push(JSON.stringify(S.recipe));
  if (S.hist.length > 100) S.hist.shift();
  S.redo = [];
  fn();
  for (const k of Object.keys(S.recipe.frames)) if (!S.recipe.frames[k].length) delete S.recipe.frames[k];
  store.set(sig(), JSON.stringify(S.recipe));
  S.fx = fx || null;
  if (note) say(note, { undo: true });
  renderTimeline();
  return refresh();
}
function undo(redo = false) {
  const from = redo ? S.redo : S.hist, to = redo ? S.hist : S.redo;
  if (!from.length) return say(t("nothing"));
  to.push(JSON.stringify(S.recipe));
  S.recipe = JSON.parse(from.pop());
  S.sel = -1;
  store.set(sig(), JSON.stringify(S.recipe));
  say(t(redo ? "redone" : "undone"));
  renderTimeline(); refresh();
}

/* ---------------------------------------------------------------- tính lại frame đang xem */
let computing = false, dirty = false;
function unpack(res) {   // bytes từ worker -> mảng số: điểm (x, y, z, cường độ, chỉ số vật chèn) và lưới độ cao mặt đất
  const u = res.points, g = res.ground;
  res.pts = new Float32Array(u.buffer.slice(u.byteOffset, u.byteOffset + res.count * 20));
  res.g = new Float32Array(g.buffer.slice(g.byteOffset, g.byteOffset + g.byteLength));
  return res;
}
async function refresh() {
  if (!S.info) return;
  if (computing) { dirty = true; return; }
  computing = true;
  renderObjects(); renderInspector();
  do {
    dirty = false;
    const fid = S.fid;
    try {
      const res = unpack(await call("frame", { fid, picks: picks(fid), weather: S.recipe.weather, seed: S.recipe.seed }));
      if (fid !== S.fid) { dirty = true; continue; }
      S.view = res;
      if (S.compare && !S.before) {   // bản gốc: cùng frame, không vật chèn, không thời tiết
        const before = unpack(await call("frame", { fid, picks: [], weather: { model: "none" }, seed: S.recipe.seed }));
        if (fid === S.fid) S.before = before;
      }
      Scene.draw();
    } catch (e) { say(e.message, { bad: true }); }
  } while (dirty);
  computing = false;
  renderObjects(); renderInspector(); renderWeather(); afterDrop();
  $("npts").textContent = S.view ? t("npts", { n: num(S.view.count) }) : "";
}
function afterDrop() {   // vừa đặt một vật mà pipeline từ chối: báo ngay lý do
  const fx = S.fx;
  S.fx = null;
  if (!fx || fx.fid !== S.fid || boxOfPick(fx.index)) return;
  say(`${nameOf(fx.index)}: ${describe(fx.index).text}`, { bad: true, undo: true });
}
function groundZ(x, y) {   // nội suy song tuyến tính trên lưới mặt đất của frame
  const v = S.view;
  if (!v) return -1.8;
  const n = v.ground_shape[0], c = v.ground_cell, r = n * c / 2;
  const fx = Math.min(Math.max((x + r) / c - 0.5, 0), n - 1), fy = Math.min(Math.max((y + r) / c - 0.5, 0), n - 1);
  const i = Math.floor(fx), j = Math.floor(fy), i1 = Math.min(i + 1, n - 1), j1 = Math.min(j + 1, n - 1), a = fx - i, b = fy - j;
  return v.g[i * n + j] * (1 - a) * (1 - b) + v.g[i1 * n + j] * a * (1 - b) + v.g[i * n + j1] * (1 - a) * b + v.g[i1 * n + j1] * a * b;
}
const synBoxes = () => (S.view ? S.view.boxes.filter((b) => b.syn) : []);
const boxOfPick = (i) => synBoxes().find((b) => b.pick === i);
const isBad = (b) => (b.codes || []).some((c) => c.startsWith("E"));
function describe(i, view = S.view) {   // kết quả kiểm tra của vật thứ i: chữ + loại (ok | warn | bad | pending)
  const b = view && view.boxes.find((x) => x.syn && x.pick === i), lg = view && view.log[i];
  if ((view === S.view && computing) || !lg) return { text: t("pending"), kind: "pending" };
  if (!b) { const keys = Object.entries(lg.why).sort((x, y) => y[1] - x[1]).map(([k]) => why(k)); return { text: t("fail", { w: keys.join("; ") || why("occluded") }), kind: "bad", failed: true }; }
  const errs = (b.codes || []).filter((c) => c.startsWith("E")).map(code), warn = (b.codes || []).filter((c) => !c.startsWith("E")).map(code);
  if (errs.length) return { text: t("bad", { w: errs.join(", ") }), kind: "bad" };
  return warn.length ? { text: t("okWarn", { n: b.n, w: warn.join(", ") }), kind: "warn" } : { text: t("ok", { n: b.n }), kind: "ok" };
}
const stIcon = (d) => ico({ ok: "check", warn: "warn", bad: "x", pending: "dots" }[d.kind], "ic st " + d.kind);
const stNode = (d) => el("span", { className: "state " + d.kind }, ico({ ok: "check", warn: "warn", bad: "x", pending: "dots" }[d.kind]), el("span", { textContent: d.text }));

/* ---------------------------------------------------------------- khung nhìn 3D */
const Scene = (() => {
  const canvas = $("gl"), mini = $("mini");
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setClearColor(0x0a0c10);
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(55, 1, 0.5, 800);
  camera.up.set(0, 0, 1);
  const controls = new OrbitControls(camera, canvas);
  controls.maxPolarAngle = Math.PI / 2 - 0.03; controls.minDistance = 4; controls.maxDistance = 220; controls.zoomToCursor = true;
  const C = { ok: 0x3fb950, bad: 0xf8625a, sel: 0x5b9bff, real: 0x6f7a8c, accent: 0x5b9bff, ring: 0x20242d };
  const points = new THREE.Points(new THREE.BufferGeometry(), new THREE.PointsMaterial({ size: 2, sizeAttenuation: false, vertexColors: true }));
  const real = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color: C.real }));
  const rings = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color: C.ring }));
  const objects = new THREE.Group(), ghost = new THREE.Group(), marks = new THREE.Group();
  const rays = new THREE.Group();
  scene.add(rings, points, real, objects, marks, ghost, rays);
  ghost.visible = false;
  let pickables = [], queued = false, dashes = null;

  function render() { queued = false; renderer.render(scene, camera); drawMini(); }
  function invalidate() {   // vẽ khi có thay đổi; setTimeout là đường dự phòng khi tab đang ẩn (requestAnimationFrame không chạy)
    if (queued) return;
    queued = true;
    requestAnimationFrame(render);
    setTimeout(() => { if (queued) render(); }, 80);
  }
  function animate(ms, step) {   // chạy step(k) với k từ 0 tới 1; tôn trọng lựa chọn giảm chuyển động
    if (calm.matches) { step(1); return invalidate(); }
    const t0 = performance.now();
    const tick = () => { const k = Math.min((performance.now() - t0) / ms, 1); step(k); invalidate(); if (k < 1) setTimeout(tick, 16); };
    tick();
  }
  controls.addEventListener("change", invalidate);
  function setHolding(on) {   // đang đặt vật: chuột trái để đặt và chọn hướng, chuột phải xoay góc nhìn
    controls.mouseButtons = on ? { LEFT: null, MIDDLE: THREE.MOUSE.DOLLY, RIGHT: THREE.MOUSE.ROTATE } : { LEFT: THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.DOLLY, RIGHT: THREE.MOUSE.PAN };
    controls.touches = { ONE: on ? null : THREE.TOUCH.ROTATE, TWO: THREE.TOUCH.DOLLY_PAN };
  }
  setHolding(false);
  function resize() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    if (dashes) dashes.material.resolution.set(w, h);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    invalidate();
  }
  new ResizeObserver(resize).observe(canvas.parentElement);
  function flyTo(target, position, instant) {
    const t0 = controls.target.clone(), p0 = camera.position.clone();
    const go = (k) => { const e = 1 - (1 - k) ** 3; controls.target.lerpVectors(t0, target, e); camera.position.lerpVectors(p0, position, e); controls.update(); };
    instant ? (go(1), invalidate()) : animate(320, go);
  }
  function home(instant) {
    const fx = S.info && S.info.forward === "x", z = groundZ(fx ? 10 : 0, fx ? 0 : 10);   // camera đứng sau xe, nhìn theo hướng xe tiến
    const target = new THREE.Vector3(fx ? 10 : 0, fx ? 0 : 10, z);
    const pos = S.top ? new THREE.Vector3(target.x - (fx ? 0.1 : 0), target.y - (fx ? 0 : 0.1), z + 95) : new THREE.Vector3(fx ? -32 : 0, fx ? 0 : -32, z + 30);
    flyTo(target, pos, instant);
  }
  function focus(x, y) {   // đưa một điểm vào giữa khung nhìn, giữ nguyên hướng nhìn
    const target = new THREE.Vector3(x, y, groundZ(x, y)), off = camera.position.clone().sub(controls.target);
    if (off.length() > 45) off.setLength(45);
    flyTo(target, target.clone().add(off));
  }

  function corners(b) {
    const c = Math.cos(b.yaw), s = Math.sin(b.yaw), out = [];
    for (const [u, v] of [[1, 1], [-1, 1], [-1, -1], [1, -1]]) for (const w of [-1, 1])
      out.push([b.x + u * b.length / 2 * c - v * b.width / 2 * s, b.y + u * b.length / 2 * s + v * b.width / 2 * c, b.z + w * b.height / 2]);
    return out;   // chỉ số = 2 * góc + (0 đáy | 1 nóc)
  }
  function wire(b, arrow) {
    const k = corners(b), seg = [];
    for (let i = 0; i < 4; i++) { const j = (i + 1) % 4; seg.push(k[2 * i], k[2 * j], k[2 * i + 1], k[2 * j + 1], k[2 * i], k[2 * i + 1]); }
    if (arrow) {   // mũi tên chỉ hướng đầu vật, nằm trên nóc hộp
      const c = Math.cos(b.yaw), s = Math.sin(b.yaw), z = b.z + b.height / 2, L = b.length / 2 + 1.1, f = [b.x + L * c, b.y + L * s, z];
      seg.push([b.x, b.y, z], f, f, [f[0] - 0.7 * (c - s), f[1] - 0.7 * (s + c), z], f, [f[0] - 0.7 * (c + s), f[1] - 0.7 * (s - c), z]);
    }
    return new Float32Array(seg.flat());
  }
  const lines = (arr, color, opacity = 1) => new THREE.LineSegments(new THREE.BufferGeometry().setAttribute("position", new THREE.BufferAttribute(arr, 3)),
    new THREE.LineBasicMaterial({ color, transparent: opacity < 1, opacity }));
  function clear(group) { for (const o of [...group.children]) { group.remove(o); o.geometry?.dispose(); o.material?.dispose(); } }
  const shown = () => (S.compare && S.before) || S.view;   // dữ liệu đang vẽ: bản gốc khi bật so sánh

  function draw() {
    const v = shown();
    if (!v) return;
    const before = v !== S.view, mode = S.display.color;
    const n = v.count, P = v.pts, pos = new Float32Array(n * 3), col = new Float32Array(n * 3), syn = before ? [] : synBoxes();
    for (let i = 0; i < n; i++) {
      const x = P[i * 5], y = P[i * 5 + 1], z = P[i * 5 + 2], o = P[i * 5 + 4];
      pos[i * 3] = x; pos[i * 3 + 1] = y; pos[i * 3 + 2] = z;
      let r, g, b;
      if (o && !before) { [r, g, b] = isBad(syn[o - 1] || {}) ? [0.97, 0.38, 0.35] : [1, 0.7, 0.16]; }   // điểm của vật chèn: hổ phách; vật có lỗi: đỏ
      else if (mode === "intensity") { const k = 0.22 + 0.78 * P[i * 5 + 3]; r = 0.82 * k; g = 0.9 * k; b = k; }
      else if (mode === "flat") { r = 0.6; g = 0.68; b = 0.78; }
      else {
        const it = 0.65 + 0.35 * P[i * 5 + 3], h = z - groundZ(x, y);
        if (h < 0.2) { r = 0.25 * it; g = 0.28 * it; b = 0.35 * it; }                       // mặt đất: xám xanh tối
        else {                                                                              // thấp -> cao: xanh dương, xanh ngọc, vàng
          const k = Math.min(h / 4.5, 1), a = k < 0.5 ? k * 2 : k * 2 - 1;
          if (k < 0.5) { r = (0.24 - 0.04 * a) * it; g = (0.5 + 0.24 * a) * it; b = (0.86 - 0.2 * a) * it; }
          else { r = (0.2 + 0.74 * a) * it; g = (0.74 + 0.1 * a) * it; b = (0.66 - 0.36 * a) * it; }
        }
      }
      col[i * 3] = r; col[i * 3 + 1] = g; col[i * 3 + 2] = b;
    }
    points.geometry.dispose();
    points.geometry = new THREE.BufferGeometry().setAttribute("position", new THREE.BufferAttribute(pos, 3)).setAttribute("color", new THREE.BufferAttribute(col, 3));
    points.material.size = S.display.size;
    const rs = v.boxes.filter((b) => !b.syn).map((b) => wire(b, false)), all = new Float32Array(rs.reduce((a, b) => a + b.length, 0));
    let off = 0; for (const a of rs) { all.set(a, off); off += a.length; }
    real.geometry.dispose(); real.geometry = new THREE.BufferGeometry().setAttribute("position", new THREE.BufferAttribute(all, 3));
    real.visible = S.display.real; rings.visible = S.display.rings;
    const z0 = groundZ(0, 0), ring = [];
    for (let r = 10; r <= 60; r += 10) for (let k = 0; k < 72; k++) { const a = k * Math.PI / 36, b = (k + 1) * Math.PI / 36; ring.push(r * Math.cos(a), r * Math.sin(a), z0, r * Math.cos(b), r * Math.sin(b), z0); }
    rings.geometry.dispose(); rings.geometry = new THREE.BufferGeometry().setAttribute("position", new THREE.BufferAttribute(new Float32Array(ring), 3));
    clear(objects); clear(marks); pickables = [];
    if (!before) picks().forEach((p, i) => {
      const b = boxOfPick(i), selected = i === S.sel;
      let shape = b;
      if (b) objects.add(lines(wire(b, true), selected ? C.sel : isBad(b) ? C.bad : C.ok));
      else {   // chỗ chưa đặt được: dấu chéo trên mặt đất, vẫn chọn và kéo được
        const z = groundZ(p.x, p.y) + 0.05, d = 1.1;
        marks.add(lines(new Float32Array([p.x - d, p.y - d, z, p.x + d, p.y + d, z, p.x - d, p.y + d, z, p.x + d, p.y - d, z]), selected ? C.sel : C.bad));
        shape = { x: p.x, y: p.y, z: z + 0.8, length: 2.4, width: 2.4, height: 1.6, yaw: 0 };
      }
      const m = new THREE.Mesh(new THREE.BoxGeometry(shape.length, shape.width, shape.height),
        new THREE.MeshBasicMaterial({ color: C.sel, transparent: true, opacity: selected ? 0.18 : 0, depthWrite: false }));
      m.position.set(shape.x, shape.y, shape.z); m.rotation.z = shape.yaw; m.userData.pick = i;
      objects.add(m); pickables.push(m);
    });
    if (S.traj && S.traj.a) { const a = S.traj.a, z = groundZ(a.x, a.y) + 0.05; marks.add(lines(new Float32Array([a.x - 1, a.y, z, a.x + 1, a.y, z, a.x, a.y - 1, z, a.x, a.y + 1, z]), C.accent)); }
    drawRays();
  }

  /* tia quét qua hộp của vật đang chọn: từ cảm biến tới từng điểm của cảnh đang vẽ (bản gốc hoặc sau khi chèn) */
  const RAY = [[1, 0.7, 0.16], [0.97, 0.38, 0.35], [0.36, 0.61, 1]];   // theo HIT, STOP, PASS của rays.js
  const MAX_RAYS = 2500, DASH = 1.2, GAP = 2.3;   // đoạn sáng và khoảng tối (m); tốc độ chạy lấy từ S.rays.speed (m/giây)
  let phase = 0, last = 0;
  function drawRays() {
    clear(rays); dashes = null;
    const v = shown(), r = S.rays, b = r.on && v && S.sel >= 0 ? boxOfPick(S.sel) : null;
    r.count = null; r.before = !!v && v !== S.view;
    if (b) {
      const P = v.pts, hit = raysThrough(P, v.count, b, r.before ? -1 : synBoxes().indexOf(b) + 1);
      const n = hit.length / 2, step = Math.ceil(n / MAX_RAYS), pos = [], col = [];   // quá nhiều tia thì vẽ cách đều; số đếm vẫn tính đủ
      r.count = [0, 0, 0];
      for (let j = 0; j < n; j++) {
        const i = hit[2 * j] * 5, k = hit[2 * j + 1];
        r.count[k] += 1;
        if (j % step === 0) { pos.push(0, 0, 0, P[i], P[i + 1], P[i + 2]); col.push(...RAY[k], ...RAY[k]); }
      }
      if (r.before) rays.add(lines(wire(b, true), C.sel));   // bản gốc không vẽ vật chèn: vẫn cho thấy hộp nằm ở đâu
      if (pos.length) {
        const still = new THREE.LineSegments(new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)).setAttribute("color", new THREE.Float32BufferAttribute(col, 3)),
          new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: r.move ? 0.16 : 0.5, depthWrite: false }));
        rays.add(still);
        if (r.move) {   // đoạn sáng dày chạy từ cảm biến ra tới chỗ tia dừng
          dashes = new LineSegments2(new LineSegmentsGeometry().setPositions(pos).setColors(col),
            new LineMaterial({ vertexColors: true, linewidth: 2.5, dashed: true, dashSize: DASH, gapSize: GAP, transparent: true, depthWrite: false }));
          dashes.computeLineDistances();
          dashes.material.resolution.set(canvas.clientWidth, canvas.clientHeight);
          rays.add(dashes);
          requestAnimationFrame(flow);   // chỉ chạy khi tab đang hiện; tab ẩn thì trình duyệt tự dừng
        }
      }
    }
    paintRays(); invalidate();
  }
  function flow(now) {
    const mat = dashes && dashes.material;
    if (!mat || mat.userData.at === now) return;   // vẽ lại tia giữa chừng thì vòng cũ tự dừng, không chạy hai vòng cùng lúc
    mat.userData.at = now;
    phase = (phase + Math.min(now - last, 100) / 1000 * S.rays.speed) % (DASH + GAP);   // cộng dồn theo từng khung hình: đổi tốc độ giữa chừng không làm tia giật
    last = now; mat.dashOffset = -phase;
    render();
    requestAnimationFrame(flow);
  }

  /* hộp mờ của vật sắp đặt hoặc đang kéo */
  function setGhost(p, size, yaw, ok) {
    clear(ghost);
    if (!p) { ghost.visible = false; return invalidate(); }
    const b = { x: p.x, y: p.y, z: groundZ(p.x, p.y) + size[2] / 2, length: size[0], width: size[1], height: size[2], yaw: yaw ?? Math.atan2(p.y, p.x) + Math.PI / 2 };
    const color = ok ? C.ok : C.bad;
    const m = new THREE.Mesh(new THREE.BoxGeometry(b.length, b.width, b.height), new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.22, depthWrite: false }));
    m.position.set(b.x, b.y, b.z); m.rotation.z = b.yaw;
    ghost.add(m, lines(wire(b, yaw != null), color));
    ghost.visible = true; invalidate();
  }

  /* bản đồ nhỏ nhìn từ trên: hướng xe tiến quay lên trên; bấm để đưa khung nhìn tới đó */
  const MR = 64;   // nửa cạnh bản đồ, tính bằng mét
  const fwdX = () => S.info && S.info.forward === "x";
  function drawMini() {
    const v = shown();
    if (mini.hidden || !v || !mini.clientWidth) return;
    const W = Math.round(mini.clientWidth * Math.min(window.devicePixelRatio || 1, 2));
    if (mini.width !== W) mini.width = mini.height = W;
    const g = mini.getContext("2d"), s = W / (2 * MR), fx = fwdX();
    const at = (x, y) => (fx ? [W / 2 - y * s, W / 2 - x * s] : [W / 2 + x * s, W / 2 - y * s]);
    const poly = (b) => { const k = corners(b); g.beginPath(); for (let i = 0; i < 4; i++) { const [px, py] = at(k[2 * i][0], k[2 * i][1]); i ? g.lineTo(px, py) : g.moveTo(px, py); } g.closePath(); };
    g.clearRect(0, 0, W, W); g.lineWidth = Math.max(1, W / 170);
    g.strokeStyle = "#262b35";
    for (let r = 20; r <= 60; r += 20) { g.beginPath(); g.arc(W / 2, W / 2, r * s, 0, Math.PI * 2); g.stroke(); }
    g.strokeStyle = "#6f7a8c";
    if (S.display.real) for (const b of v.boxes) if (!b.syn) { poly(b); g.stroke(); }
    if (v === S.view) picks().forEach((p, i) => {
      const b = boxOfPick(i), color = i === S.sel ? "#5b9bff" : !b || isBad(b) ? "#f8625a" : "#3fb950";
      g.fillStyle = g.strokeStyle = color;
      if (b) { poly(b); g.fill(); } else { const [px, py] = at(p.x, p.y), d = W / 40; g.beginPath(); g.moveTo(px - d, py - d); g.lineTo(px + d, py + d); g.moveTo(px - d, py + d); g.lineTo(px + d, py - d); g.stroke(); }
    });
    g.fillStyle = "#e3e6eb"; poly({ x: 0, y: 0, z: 0, length: 5, width: 2.2, height: 0, yaw: fx ? 0 : Math.PI / 2 }); g.fill();
    const [tx, ty] = at(controls.target.x, controls.target.y), [cx, cy] = at(camera.position.x, camera.position.y);   // vị trí camera và điểm đang nhìn
    g.strokeStyle = "#e3e6eb"; g.globalAlpha = 0.7; g.beginPath(); g.moveTo(cx, cy); g.lineTo(tx, ty); g.stroke(); g.beginPath(); g.arc(tx, ty, W / 60, 0, Math.PI * 2); g.stroke(); g.globalAlpha = 1;
  }
  mini.addEventListener("click", (e) => {
    const r = mini.getBoundingClientRect(), u = ((e.clientX - r.left) / r.width - 0.5) * 2 * MR, w = (0.5 - (e.clientY - r.top) / r.height) * 2 * MR;
    fwdX() ? focus(w, -u) : focus(u, w);
  });

  const caster = new THREE.Raycaster();
  function setRay(e) {
    const r = canvas.getBoundingClientRect();
    caster.setFromCamera(new THREE.Vector2((e.clientX - r.left) / r.width * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), camera);
    return caster.ray;
  }
  function groundHit(e) {   // giao của tia chuột với mặt đất (lưới độ cao): lặp vài lần cho hội tụ
    const { origin: o, direction: d } = setRay(e);
    if (d.z > -1e-3) return null;
    let g = groundZ(0, 0), x = 0, y = 0;
    for (let k = 0; k < 4; k++) { const s = (g - o.z) / d.z; x = o.x + s * d.x; y = o.y + s * d.y; g = groundZ(x, y); }
    return Math.hypot(x, y) > 200 ? null : { x, y };
  }
  function hitPick(e) { setRay(e); const h = caster.intersectObjects(pickables, false)[0]; return h ? h.object.userData.pick : -1; }
  return { canvas, controls, camera, draw, drawRays, home, focus, resize, setGhost, groundHit, hitPick, invalidate, setHolding };
})();

/* ---------------------------------------------------------------- kiểm nhanh vị trí sắp đặt (hộp mờ xanh / đỏ) */
function rectsOverlap(a, b, gap) {   // hai hộp xoay trên mặt phẳng: phép tách trục
  for (const th of [a.yaw, a.yaw + Math.PI / 2, b.yaw, b.yaw + Math.PI / 2]) {
    const ux = Math.cos(th), uy = Math.sin(th);
    const ext = (r) => Math.abs(Math.cos(r.yaw - th)) * r.length / 2 + Math.abs(Math.sin(r.yaw - th)) * r.width / 2;
    if (Math.abs((b.x - a.x) * ux + (b.y - a.y) * uy) > ext(a) + ext(b) + gap) return false;
  }
  return true;
}
function precheck(p, entry, yaw, free, skip = -1) {
  if (Math.max(Math.abs(p.x), Math.abs(p.y)) > 60) return why("far");
  const me = { x: p.x, y: p.y, length: entry.size[0], width: entry.size[1], yaw: yaw ?? 0 };
  const ego = { x: 0, y: 0, length: 5, width: 2.2, yaw: S.info.forward === "x" ? 0 : Math.PI / 2 };   // vùng cấm quanh xe mang cảm biến
  const others = free ? [ego] : [ego, ...(S.view ? S.view.boxes.filter((b) => !(b.syn && b.pick === skip)) : [])];
  if (others.some((o) => rectsOverlap(me, o, 0.3))) return why("overlap");
  if (entry.kind === "data" && entry.ranges.length) {
    const r = Math.hypot(p.x, p.y), tol = Math.max(1, 0.1 * r);
    if (!entry.ranges.some((d) => Math.abs(d - r) <= tol || (d < r && d >= r / 3))) return why("range", { a: entry.ranges[0], b: Math.round(entry.ranges[entry.ranges.length - 1] * 3) });
  }
  return "";
}
function tip(text, kind, e) {
  const n = $("tip");
  n.hidden = !text;
  if (!text) return;
  const r = Scene.canvas.getBoundingClientRect();
  n.textContent = text; n.className = "tip" + (kind ? " " + kind : "");
  n.style.left = Math.max(0, Math.min(e.clientX - r.left, r.width - n.offsetWidth - 20)) + "px"; n.style.top = Math.min(e.clientY - r.top, r.height - 40) + "px";
}
function hud() {   // dòng nhắc ở góc khung nhìn: đang ở chế độ nào, làm gì tiếp
  const text = S.compare ? t("hudCompare") : S.traj ? t(S.traj.a ? "hudTrajB" : "hudTrajA", { name: S.tool }) : S.tool ? t("hudPlace", { name: S.tool }) : "";
  $("hud").hidden = !text; $("hud").textContent = text;
}

/* ---------------------------------------------------------------- chuột trong khung nhìn
   Công cụ Chọn: kéo chỗ trống xoay góc nhìn, bấm vật để chọn, kéo vật để dời, bấm đúp để tới điểm đó.
   Công cụ Đặt vật: bấm để đặt, giữ và kéo để đặt kèm hướng; chuột phải xoay góc nhìn. */
let down = null, dragTo = null, dragBad = "";
Scene.canvas.addEventListener("pointerdown", (e) => {
  if (e.button !== 0 || !S.view || S.compare) return;
  const obj = S.traj ? -1 : Scene.hitPick(e);
  down = { x: e.clientX, y: e.clientY, obj, moved: false, at: Scene.groundHit(e), yaw: null };
  if (obj >= 0) Scene.controls.enabled = false;
  if (obj >= 0 || S.tool) Scene.canvas.setPointerCapture(e.pointerId);
});
Scene.canvas.addEventListener("pointermove", (e) => {
  if (!S.view) return;
  const p = Scene.groundHit(e);
  $("cursor").textContent = p ? t("cursor", { x: p.x.toFixed(1), y: p.y.toFixed(1), r: Math.hypot(p.x, p.y).toFixed(1) }) : "";
  if (S.compare) return;
  if (down) {
    if (Math.hypot(e.clientX - down.x, e.clientY - down.y) > 6) down.moved = true;
    if (!down.moved) return;
    if (down.obj >= 0) {   // kéo một vật đã chèn
      const pk = picks()[down.obj], entry = cls(pk.label);
      if (p && entry) { const bad = precheck(p, entry, pk.yaw, pk.free, down.obj); dragTo = bad ? null : p; dragBad = bad; Scene.setGhost(p, entry.size, pk.yaw, !bad); tip(bad ? t("cantPlace", { w: bad }) : "", "bad", e); }
    } else if (S.tool && !S.traj && down.at && p) {   // giữ và kéo: chọn hướng đầu vật
      const entry = cls(S.tool);
      down.yaw = Math.atan2(p.y - down.at.y, p.x - down.at.x);
      const bad = precheck(down.at, entry, down.yaw, S.defaults.free);
      Scene.setGhost(down.at, entry.size, down.yaw, !bad); tip(bad ? t("cantPlace", { w: bad }) : t("aim", { d: deg(down.yaw) }), bad ? "bad" : "ok", e);
    }
    return;
  }
  if (S.traj) return;
  if (!S.tool) { Scene.canvas.style.cursor = Scene.hitPick(e) >= 0 ? "pointer" : ""; return; }
  const entry = cls(S.tool);
  if (!p || !entry) { tip(""); return Scene.setGhost(null); }
  const bad = precheck(p, entry, null, S.defaults.free);
  Scene.setGhost(p, entry.size, null, !bad);
  tip(bad ? t("cantPlace", { w: bad }) : t("looksGood"), bad ? "bad" : "ok", e);
});
Scene.canvas.addEventListener("pointerleave", () => { $("cursor").textContent = ""; if (!down) { Scene.setGhost(null); tip(""); } });
Scene.canvas.addEventListener("pointerup", (e) => {
  const d = down;
  down = null; Scene.controls.enabled = true; tip("");
  if (!d || !S.view) return;
  if (d.obj >= 0 && d.moved) {
    Scene.setGhost(null);
    const to = dragTo; dragTo = null;
    if (to) { S.sel = d.obj; change(() => Object.assign(picks()[d.obj], { x: r1(to.x), y: r1(to.y) }), t("moved", { name: nameOf(d.obj) }), { fid: S.fid, index: d.obj }); }
    else { select(d.obj); if (dragBad) say(t("cantPlace", { w: dragBad }), { bad: true }); }   // thả ở chỗ không hợp lệ: vật ở nguyên chỗ cũ, nói rõ lý do
    return;
  }
  if (d.obj >= 0) return select(d.obj);
  if (S.traj) return void (d.at && !d.moved && trajClick(d.at));
  if (S.tool) return void (d.at && placeAt(d.at, d.moved ? d.yaw : null));
  if (!d.moved) select(-1);
});
Scene.canvas.addEventListener("dblclick", (e) => { if (S.tool || S.traj) return; const p = Scene.groundHit(e); if (p) Scene.focus(p.x, p.y); });
function placeAt(p, yaw) {
  const entry = cls(S.tool), bad = precheck(p, entry, yaw, S.defaults.free);
  if (bad) return say(t("cantPlace", { w: bad }), { bad: true });
  const pk = { x: r1(p.x), y: r1(p.y), label: S.tool, yaw: yaw == null ? null : r3(yaw) };
  if (S.defaults.free) pk.free = true;
  if (S.defaults.pose) pk.pose = S.defaults.pose;
  const index = picks().length;
  S.sel = index;   // vật vừa đặt được chọn luôn: bảng Thuộc tính hiện kết quả kiểm tra, Q/E xoay được ngay
  change(() => { (S.recipe.frames[S.fid] ||= []).push(pk); }, t("placed", { name: pk.label }), { fid: S.fid, index });
}
function select(i, viaUser = true) {
  S.sel = i;
  if (i >= 0 && viaUser) selectTab($("tab-props"));
  Scene.draw(); renderObjects(); renderInspector();
}
function paintTools() {   // đồng bộ nút công cụ, thư viện và dòng nhắc với trạng thái hiện tại
  $("b-select").setAttribute("aria-pressed", String(!S.tool && !S.traj));
  $("b-place").setAttribute("aria-pressed", String(!!S.tool && !S.traj));
  $("b-traj").setAttribute("aria-pressed", String(!!S.traj));
  $("b-v3d").setAttribute("aria-pressed", String(!S.top)); $("b-vtop").setAttribute("aria-pressed", String(S.top));
  $("b-compare").setAttribute("aria-pressed", String(S.compare));
  $("b-rays").setAttribute("aria-pressed", String(S.rays.on));
  for (const b of $("lib").querySelectorAll("button")) b.setAttribute("aria-pressed", String(b.dataset.label === S.tool));
  Scene.canvas.classList.toggle("placing", !!S.tool && !S.compare);
  hud();
}
function setTool(label) {   // null = công cụ Chọn; bấm lại lớp đang chọn cũng trả về công cụ Chọn
  S.tool = !label || S.tool === label ? null : label;
  S.traj = null;
  if (S.tool) S.last = S.tool;
  Scene.setHolding(!!S.tool);
  if (!S.tool) { Scene.setGhost(null); tip(""); }
  paintTools(); Scene.draw();
}
function removePick(i) { const name = nameOf(i); S.sel = -1; change(() => { S.recipe.frames[S.fid].splice(i, 1); }, t("removed", { name })); }
function rotate(step) {
  if (S.sel < 0) return;
  const b = boxOfPick(S.sel), i = S.sel;
  change(() => { const p = picks()[i]; p.yaw = r3(((p.yaw ?? (b ? b.yaw : 0)) + step * Math.PI / 180) % (2 * Math.PI)); }, t("turned", { name: nameOf(i) }));
}
function duplicate() {
  if (S.sel < 0) return;
  const p = picks()[S.sel], index = picks().length, copy = { ...p, x: r1(p.x + 3) };
  delete copy.track; delete copy.size;
  S.sel = index;
  change(() => { S.recipe.frames[S.fid].push(copy); }, t("duped", { name: p.label }), { fid: S.fid, index });
}
const focusSel = () => { const p = picks()[S.sel]; if (p) Scene.focus(p.x, p.y); };

/* ---------------------------------------------------------------- bảng Thuộc tính */
const kv = (node, rows) => node.replaceChildren(...rows.filter(Boolean).flatMap(([k, v]) => [el("dt", { textContent: k }), el("dd", { textContent: v })]));
function renderInspector() {
  const p = S.sel >= 0 ? picks()[S.sel] : null;
  $("insp-empty").hidden = !!p; $("s-form").hidden = !p;
  $("b-focus").setAttribute("aria-disabled", String(!p));
  if (!p) {
    if (!S.info) return;
    const v = S.view, list = picks(), issues = list.filter((_, i) => describe(i).kind === "bad").length;
    return kv($("frame-kv"), [[t("kvName"), S.info.frames[idx()].name.split("/").pop()], v && [t("kvPoints"), num(v.count)], v && [t("kvReal"), num(v.boxes.filter((b) => !b.syn).length)],
      [t("kvSyn"), num(list.length)], [t("kvIssues"), num(issues)]]);
  }
  const b = boxOfPick(S.sel), d = describe(S.sel);
  $("s-name").textContent = `${S.sel + 1} · ${p.label}`;
  $("s-state").replaceChildren(stNode(d));
  const set = (id, v) => { const n = $(id); if (document.activeElement !== n) n.value = v; };   // không ghi đè ô đang gõ
  set("s-x", p.x); set("s-y", p.y); set("s-yaw", p.yaw == null ? "" : deg(p.yaw)); set("s-pose", p.pose || "");
  $("s-acc").checked = !!p.free;
  $("s-yaw").placeholder = b ? `${deg(b.yaw)} (${t("auto")})` : t("auto");
  kv($("s-kv"), [[t("kvRange"), `${Math.hypot(p.x, p.y).toFixed(1)} m`], b && [t("kvSize"), `${b.length.toFixed(1)} × ${b.width.toFixed(1)} × ${b.height.toFixed(1)} m`],
    b && [t("kvIn"), num(b.n)], p.track != null && [t("kvTrack"), `#${p.track}`]]);
}
$("s-form").addEventListener("submit", (e) => e.preventDefault());
$("s-form").addEventListener("change", () => {   // mọi ô của bảng Thuộc tính: ghi lại cả vật, một bước hoàn tác
  const i = S.sel;
  if (i < 0) return;
  const lim = (v, old) => (Number.isFinite(v) ? Math.max(-60, Math.min(60, r1(v))) : old);
  change(() => {
    const p = picks()[i], yaw = $("s-yaw").value, pose = $("s-pose").value;
    p.x = lim($("s-x").valueAsNumber, p.x); p.y = lim($("s-y").valueAsNumber, p.y);
    p.yaw = yaw === "" || !Number.isFinite(Number(yaw)) ? null : r3(Number(yaw) * Math.PI / 180);
    pose ? (p.pose = pose) : delete p.pose;
    $("s-acc").checked ? (p.free = true) : delete p.free;
  }, t("edited1", { name: nameOf(i) }));
});
$("s-left").addEventListener("click", () => rotate(15));
$("s-right").addEventListener("click", () => rotate(-15));
$("s-del").addEventListener("click", () => S.sel >= 0 && removePick(S.sel));
$("s-dup").addEventListener("click", duplicate);
$("s-focus").addEventListener("click", focusSel);

/* ---------------------------------------------------------------- quỹ đạo */
function trajClick(p) {
  if (!S.traj.a) { S.traj.a = p; hud(); return Scene.draw(); }
  S.traj.b = p;
  $("dt-text").textContent = t("trajText", { name: S.tool, d: Math.hypot(p.x - S.traj.a.x, p.y - S.traj.a.y).toFixed(1) });
  $("t-n").max = Math.min(40, S.order.length - idx());
  $("t-n").value = Math.min(6, $("t-n").max);
  $("d-traj").showModal();
}
$("d-traj").addEventListener("close", async () => {
  const tr = S.traj, ok = $("d-traj").returnValue === "ok";
  S.traj = null; paintTools(); Scene.draw();
  if (!ok || !tr || !tr.b) return;
  try {
    const extra = { ...(S.defaults.free ? { free: true } : {}), ...(S.defaults.pose ? { pose: S.defaults.pose } : {}) };
    const out = await call("trajectory", { fid: S.fid, a: [tr.a.x, tr.a.y], b: [tr.b.x, tr.b.y], n: Number($("t-n").value), label: S.tool, extra });
    change(() => { for (const [fid, pk] of Object.entries(out)) (S.recipe.frames[fid] ||= []).push(pk); }, t("trajDone", { name: S.tool, n: Object.keys(out).length }));
  } catch (e) { say(e.message, { bad: true }); }
});
function toggleTraj() {
  if (S.traj) S.traj = null;
  else {
    if (!S.info.poses) return say(t("trajNoPose"), { bad: true });
    if (!S.tool && !startPlacing()) return;
    S.traj = { a: null }; Scene.setGhost(null);
  }
  paintTools(); Scene.draw();
}
function startPlacing() {   // bật công cụ Đặt vật với lớp dùng gần nhất (hoặc lớp đầu tiên)
  const label = S.last ?? S.palette[0]?.label;
  if (!label) { say(t("noClass"), { bad: true }); return false; }
  if (S.tool !== label) setTool(label);
  return true;
}

/* ---------------------------------------------------------------- thư viện, dòng thời gian, danh sách vật */
function renderLibrary() {
  const q = $("lib-q").value.trim().toLowerCase(), rows = S.palette.map((p, i) => [p, i]).filter(([p]) => p.label.toLowerCase().includes(q));
  if (!rows.length) return $("lib").replaceChildren(el("p", { textContent: t(S.palette.length ? "noMatch" : "noClass") }));
  $("lib").replaceChildren(...rows.map(([p, i]) => {
    const b = el("button", { type: "button", className: "item" }, icon(p.label), el("span", { className: "nm", textContent: p.label }),
      el("small", { textContent: p.kind === "mesh" ? t("slotMesh") : t("slotData", { n: num(p.count) }) }), i < 9 && el("kbd", { textContent: String(i + 1) }));
    b.dataset.label = p.label;
    b.setAttribute("aria-pressed", String(S.tool === p.label));
    b.addEventListener("click", () => setTool(p.label));
    return b;
  }));
}
$("lib-q").addEventListener("input", renderLibrary);
function renderTimeline() {
  const i = idx(), n = S.order.length, name = S.info.frames[i].name.split("/").pop();
  $("frame").max = n - 1; $("frame").value = i; $("frame").setAttribute("aria-valuetext", `${i + 1} / ${n} · ${name}`);
  $("frame-n").max = n; $("frame-n").value = i + 1; $("frame-total").textContent = `/ ${n}`;
  $("frame-name").textContent = name;
  $("ticks").replaceChildren(...Object.keys(S.recipe.frames).map((fid) => Object.assign(el("i"), { style: `left:${n > 1 ? S.order.indexOf(fid) / (n - 1) * 100 : 0}%` })));
  for (const id of ["b-first", "b-prev"]) $(id).setAttribute("aria-disabled", String(i === 0));
  for (const id of ["b-next", "b-last"]) $(id).setAttribute("aria-disabled", String(i === n - 1));
}
function gotoFrame(i) {
  i = Math.max(0, Math.min(S.order.length - 1, i));
  if (!Number.isInteger(i) || S.order[i] === S.fid) return renderTimeline();
  S.fid = S.order[i]; S.sel = -1; S.traj = null; S.fx = null; S.before = null;
  renderTimeline(); paintTools(); return refresh();
}
let playRun = 0;
async function play() {   // phát lần lượt: mỗi frame tính xong mới sang frame sau
  S.playing = !S.playing;
  const run = ++playRun;   // bấm nhanh nhiều lần: chỉ vòng lặp mới nhất được chạy tiếp
  const paint = () => { $("b-play").setAttribute("aria-pressed", String(S.playing)); $("play-ico").setAttribute("href", S.playing ? "#i-pause" : "#i-play"); };
  paint();
  while (S.playing && run === playRun && idx() < S.order.length - 1) { await gotoFrame(idx() + 1); await new Promise((ok) => setTimeout(ok, 250)); }
  if (run === playRun) { S.playing = false; paint(); }
}
function renderObjects() {
  const list = picks(), box = $("objs");
  const fi = [...box.children].findIndex((li) => li.contains(document.activeElement)), onRm = document.activeElement?.classList.contains("rm");   // giữ tiêu điểm bàn phím qua lần vẽ lại
  $("objs-count").textContent = list.length;
  box.replaceChildren(...list.map((p, i) => {
    const d = describe(i);
    const main = el("button", { type: "button", className: "item", title: d.text }, stIcon(d), el("span", { className: "nm", textContent: `${i + 1} · ${p.label}` }), el("small", { textContent: d.text }));
    main.setAttribute("aria-pressed", String(i === S.sel));
    main.addEventListener("click", () => { select(i === S.sel ? -1 : i); focusSel(); });
    const rm = el("button", { type: "button", className: "rm sq" }, ico("x"));
    rm.setAttribute("aria-label", t("delOne", { name: `${i + 1} · ${p.label}` })); rm.title = rm.getAttribute("aria-label");
    rm.addEventListener("click", () => removePick(i));
    return el("li", {}, main, rm);
  }));
  if (!list.length) box.append(el("li", { className: "empty", textContent: t("none") }));
  if (fi >= 0) (box.children[Math.min(fi, list.length - 1)]?.querySelector(onRm ? ".rm" : ".item") ?? $("b-suggest")).focus();
  $("objs-real").textContent = S.view ? t("realCount", { n: num(S.view.boxes.filter((b) => !b.syn).length) }) : "";
  $("b-clear").disabled = !list.length; $("b-copy-next").disabled = !list.length || idx() === S.order.length - 1;
  $("b-undo").setAttribute("aria-disabled", String(!S.hist.length)); $("b-redo").setAttribute("aria-disabled", String(!S.redo.length));
}
$("b-clear").addEventListener("click", () => { const n = picks().length; S.sel = -1; change(() => { delete S.recipe.frames[S.fid]; }, t("cleared", { n })); });
$("b-copy-next").addEventListener("click", () => {
  const i = idx();
  if (i === S.order.length - 1) return say(t("lastFrame"));
  const next = S.order[i + 1], copy = picks().map((p) => { const q = { ...p }; delete q.track; delete q.size; return q; });
  S.fid = next; S.sel = -1; S.before = null;
  change(() => { (S.recipe.frames[next] ||= []).push(...copy); }, t("copied", { n: copy.length }));
});
$("b-suggest").addEventListener("click", async () => {
  try {
    const out = await call("suggest", { fid: S.fid, k: 3, labels: S.tool ? [S.tool] : [], seed: Math.floor(Math.random() * 1e6), existing: picks() });
    if (!out.length) return say(t("suggestNone"), { bad: true });
    change(() => { (S.recipe.frames[S.fid] ||= []).push(...out); }, t("suggested", { n: out.length }));
  } catch (e) { say(e.message, { bad: true }); }
});
$("b-suggest-all").addEventListener("click", async () => {
  const add = {}, btn = $("b-suggest-all");
  let total = 0;
  btn.disabled = true;
  try {
    for (let i = 0; i < S.order.length; i++) {
      const fid = S.order[i];
      paintMsg(t("suggestAllRun", { i: i + 1, n: S.order.length }));
      const out = await call("suggest", { fid, k: 3, labels: S.tool ? [S.tool] : [], seed: Math.floor(Math.random() * 1e6), existing: picks(fid) });
      if (out.length) { add[fid] = out; total += out.length; }
    }
    if (!total) say(t("suggestNone"), { bad: true });
    else change(() => { for (const [fid, out] of Object.entries(add)) (S.recipe.frames[fid] ||= []).push(...out); }, t("suggestAllDone", { n: total, f: Object.keys(add).length }));
  } catch (e) { say(e.message, { bad: true }); }
  btn.disabled = false;
});
$("m-acc").addEventListener("change", (e) => { S.defaults.free = e.target.checked; });
$("m-pose").addEventListener("change", (e) => { S.defaults.pose = e.target.value; });

/* ---------------------------------------------------------------- thanh công cụ, dòng thời gian: gắn nút */
const live = (id, fn) => $(id).addEventListener("click", (e) => { if (e.currentTarget.getAttribute("aria-disabled") !== "true") fn(); });   // aria-disabled: vẫn nhận tiêu điểm, bỏ qua bấm
live("b-select", () => setTool(null));
live("b-place", () => (S.tool && !S.traj ? setTool(null) : (S.traj = null, startPlacing(), paintTools())));
live("b-traj", toggleTraj);
function setTop(top) { S.top = top; paintTools(); Scene.home(); }
live("b-v3d", () => setTop(false)); live("b-vtop", () => setTop(true));
live("b-home", () => Scene.home()); live("b-focus", focusSel);
function toggleCompare() {
  S.compare = !S.compare; S.before = null;
  Scene.setGhost(null); tip(""); paintTools();
  Scene.setHolding(!!S.tool && !S.compare);   // khi xem bản gốc, chuột trái luôn xoay góc nhìn
  S.compare ? refresh() : Scene.draw();
}
live("b-compare", toggleCompare);
function paintRays() {   // bảng chú giải tia quét: mỗi loại bao nhiêu tia
  const r = S.rays, p = picks()[S.sel];
  $("rays").hidden = !r.on;
  $("rays-hint").hidden = !!r.count; $("rays-n").hidden = !r.count;
  $("r-speed-box").hidden = !r.move; $("r-speed").value = r.speed; $("r-o-speed").textContent = t("raySpeedV", { v: num(r.speed) });
  $("rays-t").textContent = r.count && p ? t(r.before ? "rayBefore" : "rayAfter", { name: p.label }) : t("rayTitle");
  if (r.count) [...$("rays-n").querySelectorAll("b")].forEach((n, k) => { n.textContent = num(r.count[k]); });
}
function toggleRays() { S.rays.on = !S.rays.on; paintTools(); Scene.drawRays(); }
live("b-rays", toggleRays);
$("r-seg").addEventListener("change", (e) => { S.rays.move = e.target.value === "move"; Scene.drawRays(); });
$("r-speed").addEventListener("input", (e) => { S.rays.speed = Number(e.target.value); paintRays(); });   // vòng vẽ đọc S.rays.speed ở mỗi khung hình
live("b-undo", () => undo()); live("b-redo", () => undo(true));
$("msg-undo").addEventListener("click", () => undo());
live("b-first", () => gotoFrame(0)); live("b-prev", () => gotoFrame(idx() - 1));
live("b-next", () => gotoFrame(idx() + 1)); live("b-last", () => gotoFrame(S.order.length - 1));
$("b-play").addEventListener("click", play);
$("frame").addEventListener("change", (e) => gotoFrame(Number(e.target.value)));
$("frame-n").addEventListener("change", (e) => gotoFrame(Math.round(e.target.valueAsNumber) - 1));
$("b-help").addEventListener("click", () => $("d-help").showModal());
$("b-data").addEventListener("click", () => (document.body.dataset.mode === "landing" ? setMode("editor") : $("d-data").showModal()));
$("d-other").addEventListener("click", () => { $("d-data").close(); S.playing = false; setMode("landing"); });

/* focusgroup lo việc đi lại bằng phím mũi tên; trình duyệt chưa có thì tự làm: một điểm dừng Tab, mũi tên trái/phải, Home/End */
const nativeFocusgroup = "focusGroup" in HTMLElement.prototype;
function roving(bar, start) {
  if (nativeFocusgroup) return;
  const items = () => [...bar.querySelectorAll("button")];
  items().forEach((b) => (b.tabIndex = b === start ? 0 : -1));
  bar.addEventListener("focusin", ({ target }) => { if (target.matches("button")) items().forEach((b) => (b.tabIndex = b === target ? 0 : -1)); });
  bar.addEventListener("keydown", (e) => {
    const it = items(), i = it.indexOf(document.activeElement), step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    const j = i < 0 ? -1 : e.key === "Home" ? 0 : e.key === "End" ? it.length - 1 : step ? (i + step + it.length) % it.length : -1;
    if (j < 0) return;
    e.preventDefault(); it[j].focus();
  });
}
roving($("tools"), $("b-select"));

/* ---------------------------------------------------------------- tab của bảng phải: chọn theo tiêu điểm */
const tabs = [...$("rtabs").querySelectorAll("button")];
function selectTab(tab) {
  for (const b of tabs) {
    const on = b === tab;
    b.setAttribute("aria-selected", String(on)); b.toggleAttribute("focusgroupstart", on);
    if (!nativeFocusgroup) b.tabIndex = on ? 0 : -1;
    $(b.dataset.panel).hidden = !on;
  }
}
if (!nativeFocusgroup) { $("rtabs").setAttribute("role", "tablist"); for (const b of tabs) b.setAttribute("role", "tab"); }
roving($("rtabs"), $("tab-props"));
for (const b of tabs) { b.addEventListener("click", () => selectTab(b)); b.addEventListener("focus", () => selectTab(b)); }

/* ---------------------------------------------------------------- tab Môi trường: thời tiết áp ngay khi thả thanh trượt, hoàn tác được */
const wModel = () => document.querySelector("#w-seg input:checked").value;
function weatherFields() {
  const m = wModel(), show = { rate: m === "rain", spray: m === "rain", wet: m === "rain", v: m === "fog", snow: m === "snow", p: m === "naive",
    rings: m === "sensor", sector: m === "sensor", ghosts: m === "sensor" };
  for (const [k, on] of Object.entries(show)) $("w-f-" + k).hidden = !on;
  const set = (id, text) => { $("w-o-" + id).textContent = text; $("w-" + id).setAttribute("aria-valuetext", text); };
  const rate = Number($("w-rate").value), sp = Number($("w-spray").value);
  set("rate", `${rate} ${t("perHour")} (${dict().wLevels[rate < 10 ? 0 : rate < 30 ? 1 : rate < 60 ? 2 : 3]})`);
  set("spray", sp ? Math.round(sp * 100) + "%" : t("wOff")); set("wet", Math.round($("w-wet").value * 100) + "%");
  set("snow", $("w-snow").value + " mm/h"); set("v", $("w-v").value + " m"); set("p", Math.round($("w-p").value * 100) + "%");
  set("rings", $("w-rings").value); set("sector", $("w-sector").value + "°"); set("ghosts", num($("w-ghosts").value));
}
function renderWeather() {   // đưa thiết lập trong công thức lên các ô (sau hoàn tác, mở công thức, mở dữ liệu)
  const w = S.recipe.weather || {};
  document.querySelector(`#w-seg input[value="${w.model || "none"}"]`).checked = true;
  for (const [id, d] of [["rate", 25], ["spray", 0], ["wet", 1], ["v", 50], ["p", 0.3], ["rings", 2], ["sector", 30], ["ghosts", 300], ["snow", 2]]) if (document.activeElement !== $("w-" + id)) $("w-" + id).value = w[id] ?? d;
  weatherFields();
}
// kéo cường độ mưa thì độ ướt mặt đường đi theo (giống weather.road_wetness, WET_RSAT = 4 mm/h); vẫn chỉnh tay được sau đó
$("w-rate").addEventListener("input", () => { const rate = Number($("w-rate").value); $("w-wet").value = Math.round(10 * (1 - Math.exp(-rate / 4))) / 10; });
$("w-box").addEventListener("input", weatherFields);
$("w-box").addEventListener("change", () => {
  const w = { model: wModel() };
  for (const id of ["rate", "spray", "wet", "v", "p", "rings", "sector", "ghosts", "snow"]) w[id] = Number($("w-" + id).value);
  S.before = null;
  change(() => { S.recipe.weather = w; }, t("weatherSet"));
});
$("o-road").addEventListener("change", async (e) => { await call("options", { road: e.target.checked }); refresh(); });

/* ---------------------------------------------------------------- tab Hiển thị */
function paintDisplay() {
  const d = S.display;
  $("o-color").value = d.color; $("o-size").value = d.size; $("o-o-size").textContent = `${d.size} px`;
  $("o-real").checked = d.real; $("o-rings").checked = d.rings; $("o-mini").checked = d.mini; $("mini").hidden = !d.mini;
}
$("p-view").addEventListener("input", (e) => {
  if (e.target.id === "o-theme") return;
  S.display = { color: $("o-color").value, size: Number($("o-size").value), real: $("o-real").checked, rings: $("o-rings").checked, mini: $("o-mini").checked };
  store.set("lss.display", JSON.stringify(S.display));
  paintDisplay(); Scene.draw();
});
/* chế độ màu: mặc định theo hệ thống; lựa chọn ghi vào <meta name="color-scheme">, CSS đọc từ đó */
const scheme = document.querySelector('meta[name="color-scheme"]'), sysDark = matchMedia("(prefers-color-scheme: dark)");
function paintTheme() {
  const [sys, light, dark] = $("o-theme").options;
  sys.textContent = t("thSystem", { s: t(sysDark.matches ? "sDark" : "sLight") }); light.textContent = t("thLight"); dark.textContent = t("thDark");
  $("o-theme").value = scheme.content === "light dark" ? "system" : scheme.content;
}
$("o-theme").addEventListener("change", (e) => { const v = e.target.value; store.set("color-scheme", v === "system" ? null : v); scheme.content = v === "system" ? "light dark" : v; });
sysDark.addEventListener("change", paintTheme);
addEventListener("storage", (e) => { if (e.key === "color-scheme") { scheme.content = e.newValue ?? "light dark"; paintTheme(); } });

/* ---------------------------------------------------------------- phím tắt */
document.addEventListener("keydown", (e) => {
  if (document.body.dataset.mode !== "editor" || !S.view || document.querySelector("dialog[open]")) return;
  if (e.target instanceof Element && e.target.matches("input, select, textarea")) return;
  const k = e.key.toLowerCase();
  if ((e.ctrlKey || e.metaKey) && (k === "z" || k === "y")) { e.preventDefault(); return undo(e.shiftKey || k === "y"); }
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (k === " " && !(e.target instanceof Element && e.target.closest("button, a, summary"))) { e.preventDefault(); return play(); }
  if (k === "c") return toggleCompare();
  if (k === "x") return toggleRays();
  if (k === "t") return setTop(!S.top);
  if (k === "h") return Scene.home();
  if (k === ",") return gotoFrame(idx() - 1);
  if (k === ".") return gotoFrame(idx() + 1);
  if (k === "f") return focusSel();
  if (S.compare) return;
  if (/^[1-9]$/.test(k) && S.palette[k - 1]) return setTool(S.palette[k - 1].label);
  if (k === "v") return setTool(null);
  if (k === "p") return $("b-place").click();
  if (k === "l") return toggleTraj();
  if (k === "q" || k === "r") return rotate(15);
  if (k === "e") return rotate(-15);
  if (k === "d") return duplicate();
  if (k === "delete" || k === "backspace") { if (S.sel >= 0) { e.preventDefault(); removePick(S.sel); } return; }
  if (k === "escape") { if (S.traj) return toggleTraj(); if (S.tool) return setTool(null); return select(-1); }
});

/* ---------------------------------------------------------------- rà soát và xuất */
async function renderReview() {
  const ids = S.order.filter((k) => picks(k).length), rows = [];
  let placed = 0, failed = 0, errors = 0;
  for (const fid of ids) {
    const res = fid === S.fid && S.view ? S.view : await call("frame", { fid, picks: picks(fid), weather: S.recipe.weather, seed: S.recipe.seed });
    picks(fid).forEach((p, i) => {
      const d = describe(i, res);
      d.failed ? (failed += 1) : (placed += 1, d.kind === "bad" && (errors += 1));
      const go = el("button", { type: "button", textContent: t("open") });
      go.addEventListener("click", async () => { $("d-export").close(); await gotoFrame(S.order.indexOf(fid)); select(i); focusSel(); });
      rows.push(el("tr", {}, el("td", { textContent: S.order.indexOf(fid) + 1 }), el("td", { textContent: p.label }), el("td", { className: "mono", textContent: `${p.x}; ${p.y}` }), el("td", {}, stNode(d)), el("td", {}, go)));
    });
  }
  const fact = (k, v) => el("div", { className: "fact" }, el("b", { textContent: v }), el("span", { textContent: t(k) }));
  $("rv-facts").replaceChildren(fact("rvFrames", ids.length), fact("rvPlaced", placed), fact("rvFailed", failed), fact("rvErrors", errors));
  $("rv-rows").replaceChildren(...(rows.length ? rows : [el("tr", {}, el("td", { colSpan: 5, className: "muted", textContent: t("rvNone") }))]));
}
let urls = [];
$("b-export").addEventListener("click", () => { $("x-links").replaceChildren(); $("x-info").textContent = ""; $("x-how").hidden = true; $("d-export").showModal(); renderReview(); });
$("x-build").addEventListener("click", async () => {
  $("x-build").disabled = true; $("x-info").textContent = t("building");
  try {
    const out = await call("export", { recipe: S.recipe, onlyEdited: $("x-only").checked });
    urls.forEach(URL.revokeObjectURL);
    const files = [["lidar-scene-studio.zip", out.bundle, t("dlBundle"), "primary"], ["task.zip", out.task, t("dl", { name: "task.zip" }), ""], ["annotations.zip", out.annotations, t("dl", { name: "annotations.zip" }), ""]];
    urls = files.map(([, bytes]) => URL.createObjectURL(new Blob([bytes], { type: "application/zip" })));
    $("x-links").replaceChildren(...files.map(([name, , text, kind], i) => el("a", { className: "dl " + kind, href: urls[i], download: name }, ico("export"), text)));
    const msg = t("built", { f: out.frames, c: out.cuboids, s: out.synthetic, i: out.images });
    $("x-info").textContent = msg; $("x-labels").value = out.labels; $("x-how").hidden = false;
    say(msg);
  } catch (e) { $("x-info").textContent = e.message; say(e.message, { bad: true }); }
  $("x-build").disabled = false;
});
$("x-copy").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText($("x-labels").value); $("x-info").textContent = t("labelsCopied"); }
  catch { $("x-labels").select(); $("x-info").textContent = t("copyFail"); }
});
$("r-save").addEventListener("click", () => {
  const body = { app: "lidar-scene-studio", version: 1, dataset: { frames: S.order.length, first: S.order[0] }, ...S.recipe };
  const a = el("a", { href: URL.createObjectURL(new Blob([JSON.stringify(body, null, 1)], { type: "application/json" })), download: "recipe.json" });
  a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
});
$("r-load").addEventListener("click", () => $("in-recipe").click());
$("in-recipe").addEventListener("change", async (e) => {
  const f = e.target.files[0]; e.target.value = "";
  if (!f) return;
  try {
    const doc = JSON.parse(await f.text());
    if (doc.app !== "lidar-scene-studio" || typeof doc.frames !== "object") throw new Error(t("recipeBad"));
    const frames = {}; let miss = 0;
    for (const [k, v] of Object.entries(doc.frames)) (S.order.includes(k) && Array.isArray(v)) ? (frames[k] = v) : (miss += 1);
    S.before = null;
    await change(() => { S.recipe = { frames, weather: doc.weather || { model: "none" }, seed: Number(doc.seed) || 42 }; },
      t("recipeOk", { n: Object.values(frames).flat().length, f: Object.keys(frames).length }) + (miss ? " " + t("recipeMiss", { n: miss }) : ""));
    renderReview();
  } catch (err) { say(err instanceof SyntaxError ? t("recipeBad") : err.message, { bad: true }); }
});

/* ---------------------------------------------------------------- ngôn ngữ, kéo thả, khởi động */
function applyLang() {
  document.documentElement.lang = lang;
  for (const n of document.querySelectorAll("[data-i]")) n.textContent = t(n.dataset.i);
  for (const n of document.querySelectorAll("[data-i-aria]")) n.setAttribute("aria-label", t(n.dataset.iAria));
  for (const n of document.querySelectorAll("[data-i-tip]")) { n.setAttribute("aria-label", t(n.dataset.iTip)); n.title = t(n.dataset.iTip); }
  for (const n of document.querySelectorAll("[data-i-ph]")) n.placeholder = t(n.dataset.iPh);
  $("lang").textContent = lang === "vi" ? "EN" : "VI";
  $("lang").setAttribute("aria-label", lang === "vi" ? "Switch to English" : "Chuyển sang tiếng Việt");
  engineChip(); paintTheme(); paintDisplay(); weatherFields();
  if (!S.info) { $("ds-name").textContent = t("noData"); return; }
  renderDataset(); renderLibrary(); renderTimeline(); renderObjects(); renderInspector(); hud(); paintRays();
  $("npts").textContent = S.view ? t("npts", { n: num(S.view.count) }) : "";
}
$("lang").addEventListener("click", () => { lang = lang === "vi" ? "en" : "vi"; store.set("lss.lang", lang); applyLang(); });

const drop = $("drop");
for (const ev of ["dragenter", "dragover"]) drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); });
for (const ev of ["dragleave", "drop"]) drop.addEventListener(ev, () => drop.classList.remove("over"));
drop.addEventListener("drop", async (e) => {
  e.preventDefault();
  const out = [], entries = [...e.dataTransfer.items].map((i) => i.webkitGetAsEntry && i.webkitGetAsEntry()).filter(Boolean);
  for (const en of entries) await readEntry(en, "", out);
  openFiles(out.length ? out : [...e.dataTransfer.files].map((f) => ({ name: f.name, file: f })));
});
$("pick-files").addEventListener("click", () => $("in-files").click());
$("pick-dir").addEventListener("click", () => $("in-dir").click());
for (const id of ["in-files", "in-dir"]) $(id).addEventListener("change", (e) => { openFiles([...e.target.files].map((f) => ({ name: f.webkitRelativePath || f.name, file: f }))); e.target.value = ""; });
$("use-sample").addEventListener("click", async () => { say(t("opening")); try { await loaded(await call("sample")); } catch (e) { say(e.message, { bad: true }); } });

async function boot() {   // gọi khi Python sẵn sàng. ?open=a.zip,b.zip mở file theo địa chỉ; ?sample mở cảnh mẫu
  const q = new URLSearchParams(location.search);
  if (q.has("sample")) return $("use-sample").click();
  if (!q.get("open")) return;
  try {
    const files = [];
    for (const u of q.get("open").split(",")) { const r = await fetch(u); if (!r.ok) throw new Error(`${u}: HTTP ${r.status}`); files.push({ name: u.split("/").pop(), file: new File([await r.blob()], u.split("/").pop()) }); }
    await openFiles(files);
  } catch (e) { say(e.message, { bad: true }); }
}
applyLang(); setMode("landing");
window.LSS = { S, call, Scene, select, setTool, placeAt, gotoFrame, refresh, picks, describe };   // để tự kiểm trong trình duyệt
