/* help.js: the quick guide (a spotlight walkthrough of the editor) and the keyboard shortcut sheet.
   The keys themselves are run by onKey in main.js; GROUPS below is what the sheet shows. */
import { S } from "./store.js";
import { el, clear, t, store, dialog, plain, MAC } from "./ui.js";

/* ---- shortcut sheet */
const MODE = { compose: t("Dựng cảnh", "Compose"), review: t("Duyệt", "Review") };
/* keys: "Mod+Shift+Z" is one combination; a space separates keys that belong to the same row ("W A S D") */
const GROUPS = [
  { title: t("Chung", "General"), rows: [["Mod+K", t("Bảng lệnh: tìm và chạy mọi lệnh", "Command palette: find and run any command")], ["?", t("Bảng phím tắt này", "This shortcut sheet")], ["F1", t("Hướng dẫn nhanh", "Quick guide")],
    ["Mod+,", t("Cài đặt", "Settings")], ["Mod+S", t("Lưu ngay", "Save now")], ["Mod+Z", t("Hoàn tác", "Undo")], ["Mod+Shift+Z", t("Làm lại", "Redo")]] },
  { title: t("Công cụ", "Tools"), mode: "compose", rows: [["V", t("Chọn và di chuyển", "Select and move")], ["P", t("Đặt vật", "Place object")], ["L", t("Quỹ đạo qua nhiều frame", "Trajectory across frames")],
    ["1–9", t("Chọn lớp vật để đặt", "Pick the class to place")], ["Esc", t("Về công cụ Chọn, bỏ chọn", "Back to Select, clear selection")]] },
  { title: t("Vật đang chọn", "Selected object"), mode: "compose", rows: [["W A S D", t("Dời 0,25 m (thêm Shift: 1 m)", "Move 0.25 m (with Shift: 1 m)")], ["Q E", t("Xoay 5° (thêm Shift: 15°)", "Rotate 5° (with Shift: 15°)")],
    ["Mod+D", t("Nhân bản", "Duplicate")], ["Shift+N", t("Chép sang frame sau", "Copy to the next frame")], ["Del", t("Xoá", "Delete")]] },
  { title: t("Xem", "View"), mode: "compose", rows: [["T", t("3D / nhìn từ trên", "3D / top view")], ["F", t("Về vật đang chọn hoặc toàn cảnh", "Frame the selection or the scene")], ["C", t("Giữ để xem scene gốc", "Hold to see the original scene")],
    ["X", t("Tia quét qua vật đang chọn", "Scan rays through the selected object")], ["Z", t("Tô vùng đặt được", "Show placeable areas")], ["K", t("Ảnh camera", "Camera images")]] },
  { title: t("Di chuyển", "Navigate"), mode: "compose", rows: [["← →", t("Frame trước / sau", "Previous / next frame")], ["[ ]", t("Vật trước / sau", "Previous / next object")], ["/", t("Viết câu lệnh cho AI", "Write a prompt for the AI")],
    ["Mod+Enter", t("Giữ mọi đề xuất của AI", "Keep every AI proposal")]] },
  { title: t("Chấm cảnh", "Verdicts"), mode: "review", rows: [["1 2 3", t("Hợp lệ / Không hợp lệ / Không chắc", "Valid / Invalid / Unsure")], ["↑ ↓", t("Cảnh trước / sau", "Previous / next scene")], ["B", t("Bật tắt duyệt mù", "Toggle blind review")],
    ["C", t("Giữ để xem scene gốc", "Hold to see the original scene")]] },
];
const CAP = { Mod: MAC ? "⌘" : "Ctrl", Shift: MAC ? "⇧" : "Shift" };
const caps = (keys) => el("span", { class: "combo" }, keys.split(" ").map((one) => el("span", {}, one.split("+").map((k) => el("kbd", { text: CAP[k] || k })))));

export function openShortcuts() {
  const list = el("div", { class: "keys" }), none = el("p", { class: "empty", hidden: true, text: t("Không có phím tắt nào khớp.", "No shortcut matches.") });
  const q = el("input", { type: "search", autofocus: true, autocomplete: "off", spellcheck: false, "aria-label": t("Tìm phím tắt", "Search shortcuts"), placeholder: t("Tìm phím tắt: xoay, frame, hoàn tác…", "Search shortcuts: rotate, frame, undo…"), oninput: draw,
    onkeydown: (e) => { if (e.key === "Escape") { e.preventDefault(); q.closest("dialog").close(); } } });   // Esc closes the sheet, it does not just clear the box
  const here = (g) => !g.mode || g.mode === S.mode;
  function draw() {
    const words = plain(q.value).split(/\s+/).filter(Boolean);
    const parts = GROUPS.toSorted((a, b) => here(b) - here(a)).map((g) => {   // groups that work in the current mode come first
      const rows = g.rows.filter(([keys, label]) => words.every((w) => plain(`${g.title} ${MODE[g.mode] || ""} ${label} ${keys}`).includes(w)));
      return rows.length && el("section", { "data-off": here(g) ? null : "" },
        el("h2", { class: "sec" }, g.title, g.mode && el("span", { class: "tag", text: t("chế độ {m}", "{m} mode", { m: MODE[g.mode] }) })),
        el("ul", {}, rows.map(([keys, label]) => el("li", {}, el("span", { text: label }), caps(keys)))));
    }).filter(Boolean);
    clear(list, parts); none.hidden = parts.length > 0;
  }
  draw();
  return dialog({ title: t("Phím tắt", "Keyboard shortcuts"), wide: true, body: [q, list, none] });
}

/* ---- quick guide: one card per part of the editor. The card is a manual popover tethered (CSS anchor positioning) to a
   ring drawn over the part it explains; the editor behind it is inert until the guide ends. */
const STEPS = [
  { target: "#left", at: "right", title: t("Nguồn dựng cảnh", "Scene sources"),
    text: t("Bảng bên trái có ba tab. AI: viết câu lệnh, AI đề xuất vật và vị trí để bạn giữ hoặc bỏ. Cảnh: chọn cảnh của bộ dữ liệu nguồn. Thư viện: chọn lớp vật để tự đặt.",
      "The left panel has three tabs. AI: write a prompt and the AI proposes objects and positions for you to keep or discard. Scenes: pick a scene of the source dataset. Library: pick the class of object to place by hand.") },
  { target: "#tools", at: "bottom", title: t("Thanh công cụ", "Toolbar"),
    text: t("Chọn (V) để chọn và kéo vật. Đặt (P) rồi bấm lên mặt đường để chèn vật của lớp đang chọn. Quỹ đạo (L) cho một vật đi qua nhiều frame: bấm hai điểm, rồi chọn đặt theo điểm đầu và điểm cuối hoặc theo vận tốc, cho cả cảnh hoặc một số frame. Các nút còn lại đổi góc nhìn, bật ảnh camera, tia quét và hoàn tác.",
      "Select (V) picks and drags objects. Place (P), then click the road to insert an object of the chosen class. Trajectory (L) moves one object across frames: click two points, then choose start and end points or a speed, for the whole scene or some frames. The other buttons change the view, show the camera images and scan rays, and undo.") },
  { target: "#stage", at: "inside", title: t("Point cloud", "Point cloud"),
    text: t("Kéo chuột trái để xoay, chuột phải để dời, cuộn để phóng. Màu khung theo chú giải ở góc dưới phải: vật có sẵn, vật chèn, chèn lỗi. Giữ C để xem scene gốc.",
      "Drag with the left button to orbit, the right button to pan, scroll to zoom. Box colours follow the legend at the bottom right: existing, inserted, failed check. Hold C to see the original scene.") },
  { target: "#right", at: "left", title: t("Vật thể và môi trường", "Objects and environment"),
    text: t("Tab Vật thể liệt kê mọi vật đã chèn kèm kết quả kiểm tra; chọn một vật để sửa vị trí và hướng. Tab Môi trường đặt thời tiết (mưa, sương) cho cả dự án.",
      "The Objects tab lists every inserted object with its check result; select one to edit its position and heading. The Environment tab sets the weather (rain, fog) for the whole project.") },
  { target: "#timeline", at: "top", title: t("Dòng frame", "Frame strip"),
    text: t("Mỗi ô là một frame của cảnh đang mở; ô có vạch là frame đã có vật chèn. Phím ← → chuyển frame.",
      "Each cell is one frame of the open scene; a marked cell already holds inserted objects. The ← → keys change frame.") },
  { target: "#bar", at: "bottom", title: t("Dự án và bộ dữ liệu", "Project and datasets"),
    text: t("Thanh trên cùng: chọn bộ dữ liệu nguồn, mở hoặc đổi tên dự án (tự lưu). Tạo bộ dữ liệu chạy các frame đã dựng thành một lô. Chế độ Duyệt để chấm từng cảnh, chế độ Bộ dữ liệu để xem tỉ lệ hợp lệ và xuất.",
      "The top bar: choose the source dataset, open or rename the project (saved automatically). Generate dataset runs the frames you composed as one batch. Review mode is for judging each scene, Datasets mode for the valid rate and the export.") },
  { at: "center", title: t("Phím tắt và bảng lệnh", "Shortcuts and the command palette"),
    text: t("Bấm ? để xem mọi phím tắt. {k} mở bảng lệnh: tìm và chạy bất kỳ lệnh, cảnh hay lớp vật nào. F1 mở lại hướng dẫn này.",
      "Press ? for every shortcut. {k} opens the command palette: find and run any command, scene or class. F1 opens this guide again.", { k: MAC ? "⌘K" : "Ctrl+K" }) },
];

export function startTour(setMode) {
  if (document.querySelector(".tour, dialog[open]")) return;
  setMode("compose");
  const app = document.getElementById("app"), ring = el("div", { class: "tour-ring" });
  const card = el("dialog", { class: "tour", popover: "manual", "aria-labelledby": "tour-t", "aria-describedby": "tour-d" });
  let i = 0;
  function place() {   // the ring is the anchor of the card; a step without a visible target gets a point in the middle
    const r = STEPS[i].target && document.querySelector(STEPS[i].target)?.getBoundingClientRect(), seen = !!r && r.width > 0 && r.height > 0;
    const box = seen ? r : { left: innerWidth / 2, top: innerHeight / 2, width: 0, height: 0 };
    Object.assign(ring.style, { left: box.left + "px", top: box.top + "px", width: box.width + "px", height: box.height + "px" });
    ring.toggleAttribute("data-none", !seen); card.dataset.at = seen ? STEPS[i].at : "center";
  }
  function show(n) {
    i = n;
    const s = STEPS[i], last = i === STEPS.length - 1;
    const next = el("button", { type: "button", class: "primary", text: last ? t("Xong", "Done") : t("Tiếp", "Next"), onclick: () => (last ? end() : show(i + 1)) });
    clear(card, el("p", { class: "tour-n num", text: t("Bước {i} / {n}", "Step {i} of {n}", { i: i + 1, n: STEPS.length }) }), el("h2", { id: "tour-t", text: s.title }), el("p", { id: "tour-d", text: s.text }),
      el("div", { class: "row" }, !last && el("button", { type: "button", class: "ghost", text: t("Bỏ qua", "Skip"), onclick: end }),
        last && el("button", { type: "button", text: t("Xem phím tắt", "Show shortcuts"), onclick: () => { end(); openShortcuts(); } }),
        el("span", { class: "grow" }), i > 0 && el("button", { type: "button", text: t("Trước", "Back"), onclick: () => show(i - 1) }), next));
    place(); next.focus();
  }
  function key(e) {   // capture phase: while the guide is open no editor shortcut runs
    e.stopPropagation();
    if (e.key === "Escape") { e.preventDefault(); end(); }
    else if (e.key === "ArrowRight" && i < STEPS.length - 1) { e.preventDefault(); show(i + 1); }
    else if (e.key === "ArrowLeft" && i > 0) { e.preventDefault(); show(i - 1); }
  }
  function end() {
    document.removeEventListener("keydown", key, true); removeEventListener("resize", place);
    ring.remove(); card.remove(); app.inert = false;
    store.set("studio.tour", "done");
    document.getElementById("btn-help")?.focus();
  }
  document.body.append(ring, card);
  app.inert = true;
  document.addEventListener("keydown", key, true); addEventListener("resize", place);
  card.showPopover();
  show(0);
}
