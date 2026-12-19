/* main.js: boot, top bar, modes, keyboard, command palette, settings. The panels live in compose.js, ai.js, datasets.js, review.js. */
import { S, on, emit, api, fail, openDataset, gotoFrame, stepFrame, loadDoc, newDoc, save, undo, scheduleCompute, frameOf, pendingAll } from "./store.js";
import { el, clear, btn, icon, t, fmt, store, LANG, menu, dialog, lightDismiss, confirmBox, toast, say, field, splitters, keyLabel, plain, MAC } from "./ui.js";
import { initCompose, act, library } from "./compose.js";
import { focusPrompt } from "./ai.js";
import { initDatasets, createRun, refreshRuns } from "./datasets.js";
import { initReview, reviewKey } from "./review.js";
import { openShortcuts, startTour } from "./help.js";
import { reach, hoop, funOn, setFun, initFun, themeFlip, slider, shine, burstFrom, radar, tally, openBadges, game, sweep, arm } from "./fun.js";

const app = document.getElementById("app");
const MODES = [["compose", t("Dựng cảnh", "Compose")], ["review", t("Duyệt", "Review")], ["datasets", t("Bộ dữ liệu", "Datasets")]];
let compose;

export function setMode(m) {
  if (S.mode === m) return;
  S.mode = m; S.sel = null; app.dataset.mode = m; arm(false);
  document.getElementById("page").hidden = m !== "datasets";
  emit("mode"); emit("select");
  if (m === "compose") { compose.syncView(); scheduleCompute(0); }
}

/* ---- dataset + project lifecycle */
async function switchDataset(name, project) {
  await save();
  await openDataset(name);
  let doc = null;
  const want = project ?? store.get("studio.project." + name, "");
  if (want) doc = await api("projects/" + want).catch(() => null);
  if (doc && doc.dataset === name) loadDoc(doc); else newDoc();
  const last = store.get("studio.fid." + name, ""), first = Object.keys(S.doc.frames).find((f) => frameOf(f));
  S.fid = "";
  gotoFrame(frameOf(last) ? last : first || S.frames[0]?.id);
}
async function openProjects() {
  const list = await api("projects").catch((e) => { fail(e); return []; });
  const body = el("ul", { class: "list" });
  const d = dialog({ title: t("Dự án", "Projects"), body: list.length ? body : el("p", { class: "empty", text: t("Chưa có dự án nào.", "No projects yet.") }) });
  for (const p of list) body.append(el("li", { class: "row" },
    el("button", { type: "button", "aria-current": String(p.name === S.doc.name), onclick: async () => { body.closest("dialog").close(); try { await switchDataset(p.dataset, p.name); setMode("compose"); } catch (e) { fail(e); } } },
      icon("folder"), el("span", { class: "name", text: p.title || p.name }), el("span", { class: "meta", text: `${p.dataset.replace(/\.json$/, "")} · ${t("{f} frame, {o} vật", "{f} frames, {o} objects", { f: p.frames, o: p.objects })} · ${p.updated}` })),
    btn({ icon: "trash", cls: "ghost icon sm danger", title: t("Xoá dự án", "Delete project"), onclick: async (e) => {
      const row = e.currentTarget.closest("li");
      if (!await confirmBox(t("Xoá dự án?", "Delete project?"), t("“{n}” sẽ bị xoá khỏi máy. Các bộ dữ liệu đã tạo từ nó vẫn còn.", "“{n}” will be removed from this machine. Datasets generated from it stay.", { n: p.title || p.name }), t("Xoá", "Delete"), true)) return;
      try { await api(`projects/${p.name}/delete`, {}); row.remove(); if (p.name === S.doc.name) newDoc(); } catch (err) { fail(err); }
    } })));
  return d;
}

/* ---- add a source dataset: the server builds data/<name>.json from a nuScenes folder in the background (start_import in app.py) */
const STAGE_EN = { "Đọc bảng nuScenes và dựng danh sách frame (bộ mini mất chừng 1 phút)": "Reading the nuScenes tables and building the frame list (the mini set takes about a minute)", "Ghi file bộ dữ liệu": "Writing the dataset file" };
let importing = null, impView = null;   // one poll loop per page; the dialog only shows it and may close and reopen while it runs
function followImport() {
  return importing ||= (async () => {
    try {
      let st;
      for (;;) {
        st = await api("datasets/import");
        impView?.stage(t(st.stage, STAGE_EN[st.stage]));
        if (!st.busy) break;
        await new Promise((r) => setTimeout(r, 800));
      }
      if (st.error) throw new Error(t("Không nhập được: ", "Import failed: ") + t(st.error, st.error_en));
      S.datasets = await api("datasets"); emit("datasets");
      impView?.close();
      const name = st.done.replace(/\.json$/, "");
      if (S.dataset) toast("ok", t("Đã thêm bộ dữ liệu {n}.", "Dataset {n} added.", { n: name }), { action: { label: t("Mở", "Open"), run: () => switchDataset(st.done).catch(fail) } });
      else { await enter(st.done); toast("ok", t("Đã thêm bộ dữ liệu {n}. Bấm P rồi bấm lên mặt đường để đặt vật.", "Dataset {n} added. Press P, then click the road to place an object.", { n: name })); }
    } catch (e) { if (impView) impView.fail(e.message); else fail(e); }
    finally { importing = null; }
  })();
}
function openImport() {
  if (impView) return;
  const text = (id, props) => { const i = el("input", { type: "text", id, name: id.slice(4), autocomplete: "off", autocapitalize: "none", ...props }); i.spellcheck = false; return i; };
  const label = (id, vi, en, req) => el("label", { for: id }, t(vi, en), req && el("span", { "aria-hidden": "true", text: " *" }));
  const root = text("imp-root", { required: true, placeholder: MAC ? "/Users/…/nuscenes" : "C:\\data\\nuscenes", "aria-describedby": "imp-root-h" });
  const name = text("imp-name", { required: true, pattern: "[a-z0-9_\\-]+", maxlength: 40, value: "nusc", "aria-describedby": "imp-name-h" });
  const seg = text("imp-seg_root", {}), map = text("imp-map_root", {});
  const extra = el("input", { type: "checkbox", name: "extra", onchange: () => { name.value = name.value.replace(/_plus$/, "") + (extra.checked ? "_plus" : ""); } });
  const over = el("input", { type: "checkbox", name: "overwrite" });
  const msg = el("p", { class: "note", dataset: { kind: "err" }, role: "alert", tabindex: -1, hidden: true });
  const stage = el("span"), prog = el("p", { class: "row", hidden: true }, el("span", { class: "spin" }), stage);
  const tell = (m) => { msg.textContent = m; msg.hidden = !m; };
  const pick = (input) => btn({ icon: "folder", label: t("Chọn", "Browse"), onclick: async () => {
    const native = window.pywebview?.api;   // only the desktop window can open a folder picker
    if (!native) { tell(t("Trong trình duyệt không chọn được thư mục: dán đường dẫn thư mục vào ô.", "A browser cannot pick a folder: paste the folder path into the box.")); return input.focus(); }
    const dir = await native.pick_folder(input.value || root.value);
    if (!dir) return;
    input.value = dir;
    if (input === root) form.elements.version.value = /trainval/i.test(dir) ? "v1.0-trainval" : /mini/i.test(dir) ? "v1.0-mini" : form.elements.version.value;
  } });
  const folder = (input, vi, en, req, hint) => el("div", { class: "field" }, label(input.id, vi, en, req), el("div", { class: "row" }, input, pick(input)), hint && el("small", { id: input.id + "-h", text: hint }));
  const fields = el("div", { class: "stack" },
    folder(root, "Thư mục nuScenes", "nuScenes folder", true, t("Thư mục gốc, là thư mục chứa samples/ và v1.0-mini/ (hoặc v1.0-trainval/).", "The root folder, the one that holds samples/ and v1.0-mini/ (or v1.0-trainval/).")),
    el("fieldset", { class: "srcs" }, el("legend", { text: t("Phiên bản", "Version") }),
      [["v1.0-mini", t("v1.0-mini (10 cảnh, để thử)", "v1.0-mini (10 scenes, for a first try)")], ["v1.0-trainval", "v1.0-trainval"]].map(([v, l], i) =>
        el("label", { class: "check" }, el("input", { type: "radio", name: "version", value: v, checked: !i }), l))),
    el("div", { class: "field" }, label("imp-name", "Tên bộ dữ liệu", "Dataset name", true), name, el("small", { id: "imp-name-h", text: t("Chữ thường không dấu, số, gạch dưới hoặc gạch nối.", "Lowercase letters, digits, underscores or hyphens.") })),
    folder(seg, "Thư mục nhãn từng điểm (nuScenes-lidarseg), nếu có", "Per-point label folder (nuScenes-lidarseg), if you have it"),
    folder(map, "Thư mục bản đồ (nuScenes map expansion), nếu có", "Map folder (nuScenes map expansion), if you have it"),
    el("label", { class: "check" }, extra, t("Thêm trẻ em, vật cản, xe đẩy (tên có đuôi _plus)", "Add children, barriers and strollers (name ends in _plus)")),
    el("label", { class: "check" }, over, t("Ghi đè nếu đã có bộ cùng tên", "Overwrite a dataset of the same name")));
  const form = el("form", { id: "imp-form", class: "stack", "aria-labelledby": "dlg-t" }, fields, msg, el("div", { role: "status" }, prog));
  const busy = (on) => { fields.inert = on; prog.hidden = !on; form.closest("dialog").querySelector("button[type=submit]").disabled = on; };   // no second post while one runs
  name.addEventListener("invalid", () => name.setCustomValidity(name.value ? t("Chỉ dùng chữ thường không dấu, số, gạch dưới hoặc gạch nối, ví dụ nusc_mini.", "Use only lowercase letters, digits, underscores or hyphens, e.g. nusc_mini.") : ""));
  name.addEventListener("input", () => name.setCustomValidity(""));
  form.addEventListener("submit", async (e) => {
    e.preventDefault(); tell("");
    try { await api("datasets/import", { root: root.value, version: form.elements.version.value, name: name.value.trim(), seg_root: seg.value, map_root: map.value, extra: extra.checked, overwrite: over.checked }); }
    catch (err) { tell(err.message); return msg.focus(); }
    busy(true); followImport();
  });
  impView = { stage: (s) => { stage.textContent = s; }, fail: (m) => { busy(false); tell(m); msg.focus(); }, close: () => form.closest("dialog").close() };
  dialog({ title: t("Thêm bộ dữ liệu nuScenes", "Add a nuScenes dataset"), body: form,
    actions: [{ label: t("Đóng", "Close"), run: (d) => { d.close(); return false; } }, { label: t("Thêm bộ dữ liệu", "Add dataset"), cls: "primary", form: "imp-form" }],
    onopen: () => { root.focus(); api("datasets/import").then((st) => { if (st.busy) { busy(true); followImport(); } }, () => {}); } }).then(() => { impView = null; });
}

/* ---- ready-made data: the team's input datasets and the add-ons the installer leaves out (components.py) */
const PARTS = [
  ["datasets", t("Bộ dữ liệu đầu vào", "Input datasets"), t("7 bộ nuScenes (mini và trainval06) kèm file lidar, ảnh camera của bộ mini và bản đồ", "7 nuScenes datasets (mini and trainval06) with lidar files, the mini set's camera images and maps")],
  ["assets", t("Asset 3D", "3D assets"), t("137 mô hình GLB của 22 lớp vật, để ghép vật vào ảnh camera", "137 GLB models of 22 classes, for compositing objects into the camera images")],
  ["worldmodels", t("Model Cảnh 3D", "3D scene models"), t("62 model GLB nhẹ (xe, người, vật cản, xe mình) cho nút Cảnh 3D; thiếu thì vật thể hiện thành hộp", "62 light GLB models (vehicles, people, obstacles, the ego car) for the 3D scene view; without them objects are drawn as boxes")],
  ["worldcache", t("Cảnh 3D dựng sẵn", "Ready-made 3D scenes"), t("11 cảnh nuScenes mini đã dựng cho nút Cảnh 3D (10 cảnh của bộ nusc_plus, 1 cảnh của bộ nusc); không có thì máy phải có thư mục nuScenes đầy đủ để tự dựng", "11 nuScenes mini scenes already built for the 3D scene view (the 10 scenes of nusc_plus, 1 scene of nusc); without it the computer needs the full nuScenes folder to build them")],
  ["blender", "Blender 5.3.1", t("Dựng mô hình 3D lên ảnh camera", "Renders the 3D models into the camera images")],
  ["bank", t("Kho ảnh mẫu", "Photo bank"), t("Mask xe cắt từ ảnh nuScenes để ghép ảnh thật", "Vehicle masks cut from nuScenes photos for photo compositing")],
];
let parts = null, partsPoll = null, partsSeen = false, hoopView = null;   // one poll loop per page; the dialog only draws it
const gb = (n) => n < 1e9 ? fmt(n / 1e6) + " MB" : fmt(n / 1e9, 1) + " GB";
function drawParts() {
  const rows = document.getElementById("data-rows");
  if (!rows || !parts) return;
  const jobs = Object.values(parts.jobs), busy = jobs.some((j) => j.busy), missing = PARTS.filter(([k]) => !parts[k].ok && parts[k].auto && (k !== "bank" || parts.token)).map(([k]) => k);
  clear(rows, PARTS.map(([k, name, what]) => {
    const c = parts[k], j = parts.jobs[k];
    const state = j?.busy ? [el("progress", { max: j.total || 1, value: j.done, "aria-label": t("Đang tải {n}", "Downloading {n}", { n: name }) }), el("small", { text: j.done < j.total ? `${gb(j.done)} / ${gb(j.total)}` : t(j.stage, j.stage_en) })]
      : j?.error ? el("small", { class: "err", text: t(j.error, j.error_en) })
      : c.web ? el("small", { text: t(c.web, c.web_en) })
      : c.ok ? el("small", { text: t("Đã có", "Installed") })
      : k === "datasets" && c.have?.length ? [el("small", { text: t("Có {n}/{of} bộ", "{n} of {of} here", { n: c.have.length, of: c.of }), title: c.have.join(", ") }), btn({ label: t("Tải phần còn thiếu", "Download the rest"), onclick: () => startParts([k]) })]
      : !c.auto ? el("small", { text: t("Tự cài từ blender.org", "Install it from blender.org") })
      : k === "bank" && !parts.token ? el("small", { text: t("Cần token GitHub của nhóm: dán ở Giao diện cũ, Cài đặt > Cập nhật", "Needs the team's GitHub token: paste it in the Classic UI, Settings > Updates") })
      : btn({ label: t("Tải", "Download"), onclick: () => startParts([k]) });
    return el("div", { class: "part", dataset: { k } }, el("div", {}, el("b", { text: name }), el("small", { text: `${what} · ${gb(c.size)}` })), el("div", { class: "part-state" }, state));
  }));
  const all = document.getElementById("data-all"), note = document.getElementById("data-note"), kept = parts.jobs.datasets?.kept || [];
  all.disabled = busy || !missing.length; all.onclick = () => startParts(missing);
  const restart = !busy && ["assets", "blender", "bank"].some((k) => parts.jobs[k]?.ok);
  note.hidden = !(restart || kept.length);
  clear(note, kept.length ? el("span", { text: t("Giữ nguyên bộ đã có trên máy: {n}. ", "Kept the datasets already on this machine: {n}. ", { n: kept.join(", ") }) }) : null,
    restart ? el("span", { text: t("Mở lại app để dùng thành phần vừa tải. ", "Restart the app to use what was just downloaded. ") }) : null,
    restart && window.pywebview?.api ? btn({ label: t("Mở lại app", "Restart"), onclick: () => window.pywebview.api.restart() }) : null);
}
function followParts() {
  return partsPoll ||= (async () => {
    try {
      for (;;) {
        const before = parts;
        parts = await api("components");
        drawParts();
        hoopView?.update(PARTS.filter(([k]) => parts[k].ok).length, PARTS.length, before && PARTS.filter(([k]) => parts[k].ok && !before[k].ok).map(([k, n]) => [k, n]));
        if (parts.jobs.datasets?.ok && !partsSeen) {   // new datasets arrived: list them, and open one when nothing is open yet
          partsSeen = true;
          S.datasets = await api("datasets"); emit("datasets");
          if (!S.dataset && S.datasets.length) await enter(store.get("n3.dataset", "") || "nusc_plus.json");
          toast("ok", t("Đã tải xong bộ dữ liệu đầu vào.", "The input datasets are ready."));
        }
        if (!Object.values(parts.jobs).some((j) => j.busy)) break;
        await new Promise((r) => setTimeout(r, 700));
      }
    } catch (e) { fail(e); }
    finally { partsPoll = null; }
  })();
}
async function startParts(keys) {
  for (const k of keys) { try { if (k === "datasets") partsSeen = false; await api("components/" + k, {}); } catch (e) { fail(e); break; } }
  followParts();
}
function openData() {
  if (document.getElementById("data-rows")) return;
  dialog({ title: t("Tải dữ liệu có sẵn", "Download ready-made data"), wide: true,
    body: [hoopView = hoop(), el("p", { text: t("Tải về máy này các bộ dữ liệu đầu vào và thành phần bổ sung của nhóm, để máy sẵn sàng như máy gốc. Dữ liệu nuScenes chỉ dùng trong nhóm, phi thương mại (CC BY-NC-SA 4.0).", "Downloads the team's input datasets and add-ons to this machine, so it is set up like the reference machine. nuScenes data is for use inside the team only, non-commercial (CC BY-NC-SA 4.0).") }),
      el("div", { id: "data-rows", class: "parts" }, el("p", { class: "empty", text: t("Đang kiểm máy…", "Checking this machine…") })), el("p", { id: "data-note", class: "note", role: "status", hidden: true })],
    actions: [{ label: t("Đóng", "Close"), run: (d) => { d.close(); return false; } }, { label: t("Tải mọi thứ còn thiếu", "Download everything missing"), cls: "primary", run: () => false }],
    onopen: (d) => { const b = d.querySelector(".dlg-foot .primary"); b.id = "data-all"; b.disabled = true; parts = null; followParts(); } }).then(() => { hoopView = null; });
}

/* ---- top bar */
function renderBar() {
  const bar = document.getElementById("bar");
  const ds = el("select", { "aria-label": t("Bộ dữ liệu nguồn", "Source dataset"), title: t("Bộ dữ liệu nguồn", "Source dataset"), onchange: () => { const v = ds.value; if (v !== "+" && v !== "++") return switchDataset(v).catch(fail); ds.value = S.dataset; (v === "+" ? openImport : openData)(); } });
  const fill = () => { clear(ds, !S.datasets.length && el("option", { value: "", text: t("Chưa có bộ dữ liệu", "No dataset yet") }),
    S.datasets.map((d) => el("option", { value: d.name, text: `${d.name.replace(/\.json$/, "")} · ${fmt(d.frames)} frame` })), el("hr"), el("option", { value: "+", text: t("Thêm bộ dữ liệu…", "Add dataset…") }), el("option", { value: "++", text: t("Tải dữ liệu có sẵn…", "Download ready-made data…") })); ds.value = S.dataset; };
  fill(); on("datasets", fill);
  const title = el("input", { type: "text", class: "title", maxlength: 80, "aria-label": t("Tên dự án", "Project name"), placeholder: t("Dự án chưa đặt tên", "Untitled project"),
    onchange: () => { S.doc.title = title.value.trim(); S.dirty = true; save(); } });
  const proj = btn({ icon: "folder", cls: "ghost icon", title: t("Dự án", "Projects"), onclick: () => menu(proj, [
    { label: t("Dự án mới", "New project"), icon: "plus", run: async () => { await save(); newDoc(); setMode("compose"); } },
    { label: t("Mở dự án…", "Open project…"), icon: "folder", run: openProjects }]) });
  const saved = el("span", { class: "saved", role: "status" });
  const nav = el("nav", { class: "seg", "aria-label": t("Chế độ", "Mode") }, MODES.map(([m, label]) => el("button", { type: "button", dataset: { mode: m }, text: label, onclick: () => setMode(m) })));
  const job = el("div", { class: "job", hidden: true });
  const make = btn({ icon: "batch", label: t("Tạo bộ dữ liệu", "Generate dataset"), cls: "primary", onclick: () => createRun({}) });
  reach(make);
  const cvat = el("button", { type: "button", class: "ghost", title: "CVAT", onclick: openSettings }, el("span", { class: "dot" }), el("span", { text: "CVAT" }));
  const more = btn({ icon: "x-more", cls: "ghost icon", title: t("Thêm", "More"), onclick: () => menu(more, [
    { label: t("Cài đặt", "Settings"), icon: "settings", keys: "Mod+,", run: openSettings },
    { label: document.documentElement.dataset.mode === "light" ? t("Giao diện tối", "Dark theme") : t("Giao diện sáng", "Light theme"), icon: document.documentElement.dataset.mode === "light" ? "moon" : "sun", run: toggleTheme },
    { label: LANG === "en" ? "Tiếng Việt" : "English", icon: "globe", run: () => { const l = LANG === "en" ? "vi" : "en"; store.set("n3.lang", l); api("settings", { lang: l }).catch(() => {}).finally(() => location.reload()); } },
    "-",
    { label: t("Thêm bộ dữ liệu…", "Add dataset…"), icon: "plus", run: openImport },
    { label: t("Tải dữ liệu có sẵn…", "Download ready-made data…"), icon: "download", run: openData },
    { label: t("Mở thư mục dữ liệu", "Open data folder"), icon: "folder", run: () => api("open-folder", { what: "data" }).catch(fail) },
    "-",
    { label: t("Huy hiệu và trò chơi", "Badges and game"), icon: "check", run: openBadges },
    { label: errNew ? t("Nhật ký lỗi ({n} lỗi mới)", "Error log ({n} new)", { n: errNew }) : t("Nhật ký lỗi", "Error log"), icon: "bug", run: openErrors },
    { label: t("Giao diện cũ (kho vật, CVAT)", "Classic UI (object bank, CVAT)"), icon: "external", run: () => { location.href = "/classic"; } }]) });
  more.id = "btn-more";
  const help = btn({ icon: "help", cls: "ghost icon", title: t("Trợ giúp", "Help"), onclick: () => menu(help, [
    { label: t("Hướng dẫn nhanh", "Quick guide"), icon: "help", keys: "F1", run: tour },
    { label: t("Phím tắt", "Keyboard shortcuts"), icon: "keyboard", keys: "?", run: openShortcuts }]) });
  help.id = "btn-help";
  const brand = el("span", { class: "brand", title: "LiDAR Scene Studio" }, el("img", { src: "/ui/brand/logo-small.svg", alt: "", width: 18, height: 18 }), "Scene Studio");
  initFun(brand);
  clear(bar, brand, ds, proj, title, saved, el("span", { class: "grow" }), nav, el("span", { class: "grow" }), job, make, cvat,
    btn({ icon: "search", cls: "ghost icon", title: t("Bảng lệnh", "Command palette"), keys: "Mod+K", onclick: openPalette }), help, more);

  on("dataset", () => { ds.value = S.dataset; });
  on("doc", () => { if (document.activeElement !== title) title.value = S.doc.title || ""; });
  const slide = slider(nav); addEventListener("resize", slide);
  on("saved", () => { if (!S.dirty && S.saved && saved.textContent.startsWith(t("Đang lưu", "Saving"))) requestAnimationFrame(() => shine(saved)), tally("save"); saved.textContent = S.dirty ? t("Đang lưu…", "Saving…") : S.saved ? t("Đã lưu {t}", "Saved {t}", { t: S.saved }) : ""; });
  on("mode", () => { for (const b of nav.children) { if (b.dataset.mode === S.mode) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current"); } if (slide.done) sweep(document.getElementById("centre")); slide.done = true; slide(); });
  on("job", () => {
    const j = S.job; job.hidden = !j.id;
    if (j.id) clear(job, el("span", { class: "spin" }), el("span", { text: `${j.stage || ""}${j.total ? ` ${j.done}/${j.total}` : ""}` }), j.total ? el("span", { class: "track", style: `--p:${Math.min(1, j.done / j.total)}` }, el("progress", { max: j.total, value: j.done }), el("i", { class: "car", "aria-hidden": "true" })) : null,
      btn({ icon: "stop", cls: "ghost icon sm", title: t("Huỷ lô đang chạy", "Cancel the running batch"), onclick: async () => { if (await confirmBox(t("Huỷ lô đang chạy?", "Cancel the running batch?"), t("Lô dừng ở cảnh kế tiếp và được ghi là đã huỷ.", "The batch stops at the next scene and is marked cancelled."), t("Huỷ lô", "Cancel batch"), true)) api("job/cancel", {}).catch(fail); } }));
  });
  on("cvat", (c) => { const m = c.mode === "online" ? c.online : c.local, ok = c.mode === "online" ? !!m.user : m.reachable; cvat.firstChild.dataset.on = String(ok);
    cvat.title = `CVAT ${c.mode === "online" ? "online" : t("trên máy", "local")}: ` + (ok ? (m.user ? t("đã đăng nhập {u}", "signed in as {u}", { u: m.user }) : t("đang chạy, chưa đăng nhập", "running, not signed in")) : t("chưa kết nối", "not connected")); });
}
const tour = () => startTour(setMode);
function toggleTheme() {
  const m = document.documentElement.dataset.mode === "light" ? "dark" : "light";
  tally("theme"); themeFlip(() => { document.documentElement.dataset.mode = m; store.set("n3.theme", m); emit("theme"); });
}

/* ---- background job: poll only while one runs */
let jobT = 0;
export async function watchJob() {
  clearTimeout(jobT);
  const before = S.job.id;
  try { S.job = await api("job"); } catch { S.job = { id: null }; }
  emit("job");
  if (S.job.id) jobT = setTimeout(watchJob, 1000);
  else if (before) {
    const runs = await refreshRuns(), r = runs.find((x) => x.id === before);
    if (r?.status === "done") { burstFrom(document.querySelector(".bar .primary"), 240); tally("batch"); tally("scenes", r.summary?.scenes || 0); if (r.summary?.scenes && r.summary.valid_official === r.summary.scenes) { setTimeout(() => burstFrom(document.querySelector(".bar .primary"), 300), 600); tally("perfect"); } }
    if (r?.status === "done") toast("ok", t("Xong “{n}”: {s} cảnh, {o} vật chèn.", "“{n}” is done: {s} scenes, {o} inserted objects.", { n: r.name, s: r.summary?.scenes ?? "?", o: r.summary?.objects ?? "?" }), { action: { label: t("Xem", "Open"), run: () => { setMode("datasets"); emit("show-run", before); } } });
    else if (r) toast("err", t("Lô “{n}” dừng: ", "Batch “{n}” stopped: ", { n: r.name }) + ((LANG === "en" && r.error_en) || r.error || ""));
  }
}

/* ---- error log: what support.log_error wrote (server, engine and this page). New = newer than the last time the log was opened. */
let errNew = 0;
async function errCount() {
  try {
    const rows = (await api("errors?limit=200")).errors, seen = store.get("studio.errSeen", "");
    errNew = rows.filter((r) => r.level !== "user" && r.ts > seen).length;
  } catch { return; }
  document.getElementById("btn-more")?.toggleAttribute("data-dot", errNew > 0);
}
async function openErrors() {
  let rows, file;
  try { ({ errors: rows, file } = await api("errors?limit=200")); } catch (e) { return fail(e); }
  store.set("studio.errSeen", rows[0]?.ts || store.get("studio.errSeen", "")); errCount();
  const text = (r) => `${r.ts} [${r.level}] ${r.source}/${r.where} v${r.version}\n${r.message}${r.detail ? "\n" + r.detail : ""}`;
  const list = el("ul", { class: "errs" }, rows.map((r) => el("li", { dataset: { level: r.level } },
    el("details", {}, el("summary", {}, el("span", { class: "num", text: r.ts.replace("T", " ") }), el("b", { text: r.level === "user" ? t("thao tác", "usage") : t("lỗi", "error") }), el("span", { text: r.message })),
      el("p", { class: "meta", text: `${r.source} · ${r.where} · v${r.version}` }), r.detail && el("pre", { text: r.detail })))));
  await dialog({ title: t("Nhật ký lỗi", "Error log"), wide: true, body: [
    el("p", { text: t("Lỗi của Studio được ghi tự động ở đây. Khi báo lỗi cho nhóm, bấm Xuất file báo lỗi rồi gửi file zip đó kèm việc bạn đang làm.", "Studio records its errors here automatically. To report one to the team, export the report and send the zip file with what you were doing.") }),
    rows.length ? list : el("p", { class: "empty", text: t("Chưa có lỗi nào.", "No errors recorded.") }), el("p", { class: "meta", text: file })],
    actions: [
      { label: t("Xoá nhật ký", "Clear log"), cls: "ghost danger", run: async (d) => { if (!rows.length || !await confirmBox(t("Xoá nhật ký lỗi?", "Clear the error log?"), t("Không lấy lại được.", "This cannot be undone."), t("Xoá", "Clear"), true)) return false; await api("errors/clear", {}).catch(fail); errCount(); d.close(); return false; } },
      { label: t("Sao chép 20 lỗi gần nhất", "Copy the latest 20"), run: async () => { try { await navigator.clipboard.writeText(rows.slice(0, 20).map(text).join("\n\n")); toast("ok", t("Đã chép.", "Copied.")); } catch (e) { fail(e); } return false; } },
      { label: t("Xuất file báo lỗi", "Export error report"), cls: "primary", run: async () => {
        try {
          const out = await api("errors/export", { reveal: !!window.pywebview?.api, ui: { lang: LANG, ua: navigator.userAgent, view: "studio/" + S.mode } });
          if (!window.pywebview?.api) { const a = el("a", { href: "/api/errors/file/" + out.name, download: out.name }); document.body.append(a); a.click(); a.remove(); }
          toast("ok", t("Đã lưu {p}", "Saved {p}", { p: out.path }));
        } catch (e) { fail(e); }
        return false;
      } }] });
}

/* ---- settings */
const KEYNAME = { anthropic: "anthropic_key", openai: "openai_key", gemini: "gemini_key", custom: "custom_key" };
const PROVIDERS = { offline: t("Không dùng AI (luật có sẵn)", "No AI (built-in rules)"), "claude-cli": "Claude Code (CLI)", "codex-cli": "Codex (CLI)", anthropic: "Claude API", openai: "OpenAI API", gemini: "Gemini API", ollama: "Ollama", custom: t("Máy chủ tương thích OpenAI", "OpenAI-compatible server") };
async function openSettings() {
  let s, cv;
  try { [s, cv] = await Promise.all([api("settings"), api("cvat/status")]); } catch (e) { return fail(e); }
  S.settings = s; emit("cvat", cv);
  const a = s.ai || {};
  const provider = el("select", { onchange: sync }, Object.entries(PROVIDERS).map(([v, l]) => el("option", { value: v, text: l + (v.endsWith("-cli") && !s.clis?.[v] ? t(" (chưa cài)", " (not installed)") : ""), selected: v === a.provider })));
  const models = el("datalist", { id: "ai-models" }), model = el("input", { type: "text", value: a.model || "", placeholder: t("mặc định của nhà cung cấp", "provider default"), list: "ai-models", autocomplete: "off", spellcheck: false });
  const effort = el("select", {}, ["", "low", "medium", "high", "xhigh", "max"].map((v) => el("option", { value: v, text: v || t("mặc định", "default"), selected: v === (a.effort || "") })));
  const base = el("input", { type: "url", value: a.base || "", placeholder: "http://localhost:11434/v1", spellcheck: false });
  const key = el("input", { type: "password", autocomplete: "off", spellcheck: false });
  const load = el("button", { type: "button", class: "link", text: t("Tải danh sách model", "Load model list"), onclick: async () => {
    try { const r = await api(`ai/models?provider=${provider.value}&base=${encodeURIComponent(base.value.trim())}`); clear(models, r.models.map((m) => el("option", { value: m.id || m }))); say(t("{n} model.", "{n} models.", { n: r.models.length })); model.focus(); } catch (e) { fail(e); }
  } });
  const fKey = field(t("Khoá API", "API key"), key), fBase = field(t("Địa chỉ API", "API base URL"), base), fModel = field("Model", [model, models], null), fEffort = field(t("Mức suy luận", "Reasoning effort"), effort);
  function sync() {
    const p = provider.value;
    fKey.hidden = !KEYNAME[p]; fBase.hidden = !["ollama", "custom"].includes(p); fModel.hidden = p === "offline"; fEffort.hidden = ["offline", "ollama"].includes(p); load.hidden = p === "offline" || p.endsWith("-cli");
    key.value = ""; key.placeholder = KEYNAME[p] && s.ai_saved?.[p] ? t("đã lưu, để trống là giữ nguyên", "saved; leave empty to keep") : s.ai_keys?.[p] ? t("đang dùng biến môi trường", "using the environment variable") : "";
  }
  sync();
  const who = el("input", { type: "text", maxlength: 40, value: store.get("studio.reviewer", ""), placeholder: t("ví dụ: nam", "e.g. nam") });
  const mode = el("select", {}, [["local", t("CVAT trên máy ({u})", "Local CVAT ({u})", { u: cv.local.url })], ["online", `CVAT online (${cv.online.url})`]].map(([v, l]) => el("option", { value: v, text: l, selected: v === cv.mode })));
  const cur = cv.mode === "online" ? cv.online : cv.local;
  const scanRows = el("dl", { class: "kv" }), scanAt = el("small", { role: "status" });
  const scan = async () => {
    scanAt.textContent = t("Đang quét…", "Scanning…");
    try { parts = await api("components"); } catch (e) { scanAt.textContent = e.message; return; }
    clear(scanRows, PARTS.map(([k, name]) => { const c = parts[k]; return [el("dt", { text: name }), el("dd", { title: c.path, text: c.web ? t(c.web, c.web_en) : c.ok ? t("Đã có", "Installed") : k === "datasets" && c.have?.length ? t("Có {n}/{of} bộ", "{n} of {of} here", { n: c.have.length, of: c.of }) : t("Chưa có", "Missing") })]; }));
    scanAt.textContent = t("Quét lúc {t}", "Scanned at {t}", { t: new Date().toLocaleTimeString(LANG === "en" ? "en-US" : "vi") });
  };
  const fun = el("input", { type: "checkbox", checked: funOn() });
  scan(); errCount();
  await dialog({ title: t("Cài đặt", "Settings"), body: [
    el("h2", { class: "sec", text: t("AI đọc câu lệnh", "AI that reads prompts") }),
    field(t("Nhà cung cấp", "Provider"), provider), fModel, load, fEffort, fBase, fKey,
    el("h2", { class: "sec", text: "CVAT" }), field(t("Đẩy task lên", "Push tasks to"), mode),
    el("p", { class: "note", dataset: { kind: (cv.mode === "online" ? cur.user : cur.reachable) ? "ok" : "warn" }, text: cv.mode === "online" ? (cur.user ? t("Đã đăng nhập {u}.", "Signed in as {u}.", { u: cur.user }) : t("Chưa đăng nhập CVAT online. Đăng nhập ở Giao diện cũ, mục CVAT.", "Not signed in to CVAT online. Sign in from the Classic UI, CVAT section."))
      : cur.reachable ? t("CVAT {v} đang chạy", "CVAT {v} is running", { v: cur.version }) + (cur.user ? t(", đã đăng nhập {u}.", ", signed in as {u}.", { u: cur.user }) : t(". Mở CVAT trong cùng trình duyệt và đăng nhập để đẩy task.", ". Open CVAT in this browser and sign in to push tasks."))
        : t("Không thấy CVAT ở {u}. Cài hoặc khởi động ở Giao diện cũ, mục CVAT.", "No CVAT at {u}. Install or start it from the Classic UI, CVAT section.", { u: cur.url }) }),
    el("h2", { class: "sec", text: t("Duyệt", "Review") }), field(t("Tên người duyệt", "Reviewer name"), who),
    el("h2", { class: "sec", text: t("Dữ liệu và thành phần trên máy", "Data and add-ons on this machine") }), scanRows,
    el("div", { class: "row" }, btn({ icon: "refresh", label: t("Quét lại", "Scan again"), onclick: scan }), btn({ icon: "download", label: t("Tải phần còn thiếu…", "Download what is missing…"), onclick: openData }), scanAt),
    el("h2", { class: "sec", text: t("Lỗi", "Errors") }),
    el("div", { class: "row" }, btn({ icon: "bug", label: t("Mở nhật ký lỗi", "Open the error log"), onclick: openErrors }), el("small", { text: errNew ? t("{n} lỗi mới", "{n} new", { n: errNew }) : "" })),
    el("h2", { class: "sec", text: t("Giao diện", "Interface") }),
    el("label", { class: "check" }, fun, t("Hiệu ứng vui (vòng quét khi đặt vật, thời tiết hiện lên cảnh, con dấu khi duyệt, pháo điểm khi lô xong, màn radar…)", "Playful effects (scan rings when placing, weather on the stage, review stamps, point fireworks when a batch is done, radar screen…)")),
    el("h2", { class: "sec", text: t("Máy này", "This machine") }), el("dl", { class: "kv" }, el("dt", { text: t("Phiên bản", "Version") }), el("dd", { text: s.version }), el("dt", { text: t("Thư mục dữ liệu", "Data folder") }), el("dd", { text: s.data }))],
    actions: [{ label: t("Đóng", "Close"), run: (d) => { d.close(); return false; } }, { label: t("Lưu", "Save"), cls: "primary", run: async () => {
      try {
        const p = provider.value, body = { ai: { provider: p, model: model.value.trim(), effort: effort.value, base: base.value.trim() } };
        if (KEYNAME[p] && key.value.trim()) body[KEYNAME[p]] = key.value.trim();
        await api("settings", body);
        if (mode.value !== cv.mode) emit("cvat", await api("cvat/settings", { mode: mode.value }));
        store.set("studio.reviewer", who.value.trim()); setFun(fun.checked);
        S.settings = await api("settings"); emit("settings");
        toast("ok", t("Đã lưu cài đặt.", "Settings saved."));
      } catch (e) { fail(e); return false; }
    } }] });
}

/* ---- keyboard (the sheet that lists these keys is in help.js) */
function onKey(e) {
  const mod = e.metaKey || e.ctrlKey, k = e.key.length === 1 ? e.key.toLowerCase() : e.key, typing = e.target.closest?.("input, textarea, select, [contenteditable]");
  if (e.isComposing) return;
  if (mod && k === "k") { e.preventDefault(); return openPalette(); }
  if (document.querySelector("dialog[open]")) return;
  if (mod && k === "s") { e.preventDefault(); S.dirty = true; return save().then(() => say(t("Đã lưu.", "Saved."), "ok")); }
  if (mod && k === ",") { e.preventDefault(); return openSettings(); }
  if (typing) { if (k === "Escape") e.target.blur(); return; }
  if (mod && k === "z") { e.preventDefault(); return undo(e.shiftKey); }
  if (mod && k === "y") { e.preventDefault(); return undo(true); }
  if (k === "?") { e.preventDefault(); return openShortcuts(); }   // or the "?" lands in the sheet's search box
  if (k === "F1") { e.preventDefault(); return tour(); }
  if (S.mode === "review") { if (reviewKey(e, k)) e.preventDefault(); return; }
  if (S.mode !== "compose") return;
  if (S.view.world === "full" && !k.startsWith("Arrow") && !(/^[pv1-9]$/.test(k) && !mod && !e.altKey)) {   // 3D scene alone: G switches mode, Space plays, Esc leaves; arrows step frames; P, V and 1–9 still choose what a click places; nothing else edits the hidden editor
    if (!mod && !e.altKey && !(k === " " && e.target.closest?.("button, a, summary")) && compose.world.key(k)) e.preventDefault();
    return;
  }
  if (mod && k === "d") { e.preventDefault(); return act.duplicate(); }
  if (mod && k === "Enter") { e.preventDefault(); return pendingAll().length && act.keepAll(); }
  if (mod || e.altKey) return;
  const step = e.shiftKey ? 1 : 0.25, turn = e.shiftKey ? 15 : 5;
  const map = { v: () => act.tool("select"), p: () => act.tool("place"), l: () => act.tool("path"), t: act.top, z: act.zones, k: act.cams, x: act.rays, f: act.focus, g: act.world, " ": act.play, c: () => { if (!e.repeat) act.compare(true); },
    w: () => act.nudge(step, 0), s: () => act.nudge(-step, 0), a: () => act.nudge(0, step), d: () => act.nudge(0, -step), q: () => act.rotate(turn), e: () => act.rotate(-turn),
    n: () => e.shiftKey && act.copyNext(), Delete: act.del, Backspace: act.del, ArrowLeft: () => stepFrame(-1), ArrowRight: () => stepFrame(1), "[": () => act.cycle(-1), "]": () => act.cycle(1),
    "/": () => { compose.leftTabs.show("ai"); focusPrompt(); }, Escape: () => { if (S.tool !== "select") act.tool("select"); else if (S.sel) emitSelect(null); } };
  if (/^[1-9]$/.test(k)) { const g = library()[Number(k) - 1]; if (g) act.label(g.label); return; }   // same order as the Library
  if (k.startsWith("Arrow") && e.target.closest?.("[focusgroup], [role=toolbar], [role=tablist], .ticks")) return;   // arrows move inside the toolbar or tab list
  if (k === " " && e.target.closest?.("button, a, summary, input, select")) return;   // Space presses the focused control; elsewhere it plays
  if (Object.hasOwn(map, k)) { e.preventDefault(); map[k](); }
}
const emitSelect = (id) => { S.sel = id; emit("select"); };

/* ---- command palette: every action, searchable */
function commands() {
  const c = [
    [t("Viết câu lệnh cho AI", "Write a prompt for the AI"), "/", () => { setMode("compose"); compose.leftTabs.show("ai"); focusPrompt(); }],
    [t("Tạo bộ dữ liệu…", "Generate dataset…"), "", () => createRun({})],
    ...MODES.map(([m, label]) => [t("Chuyển sang: ", "Go to: ") + label, "", () => setMode(m)]),
    [t("Công cụ: Chọn", "Tool: Select"), "V", () => act.tool("select")], [t("Công cụ: Đặt vật", "Tool: Place"), "P", () => act.tool("place")], [t("Công cụ: Quỹ đạo", "Tool: Trajectory"), "L", () => act.tool("path")],
    [t("Hoàn tác", "Undo"), "Mod+Z", () => undo()], [t("Làm lại", "Redo"), "Mod+Shift+Z", () => undo(true)],
    [t("Nhân bản vật đang chọn", "Duplicate selection"), "Mod+D", act.duplicate], [t("Chép vật sang frame sau", "Copy object to the next frame"), "Shift+N", act.copyNext], [t("Xoá vật đang chọn", "Delete selection"), "Del", act.del],
    [t("Xoá hết vật trong frame", "Clear the frame"), "", act.clearFrame], [t("Giữ mọi đề xuất của AI", "Keep every AI proposal"), "Mod+Enter", act.keepAll], [t("Bỏ mọi đề xuất của AI", "Discard every AI proposal"), "", act.dropAll],
    [t("Xem: 3D / từ trên", "View: 3D / top"), "T", act.top], [t("Xem: tô vùng đặt được", "View: placeable areas"), "Z", act.zones], [t("Xem: ảnh camera", "View: camera images"), "K", act.cams], [t("Xem: tia quét qua vật đang chọn", "View: scan rays through the selected object"), "X", act.rays], [t("Xem: về toàn cảnh", "View: frame all"), "F", act.focus], [t("Xem: đổi point cloud / cảnh 3D / chia đôi", "View: switch point cloud / 3D scene / split"), "G", act.world], [t("Phát / dừng", "Play / pause"), "Space", act.play],
    [t("Dự án mới", "New project"), "", async () => { await save(); newDoc(); setMode("compose"); }], [t("Mở dự án…", "Open project…"), "", openProjects], [t("Thêm bộ dữ liệu…", "Add dataset…"), "", openImport], [t("Tải dữ liệu có sẵn…", "Download ready-made data…"), "", openData],
    [t("Cài đặt", "Settings"), "Mod+,", openSettings], [t("Nhật ký lỗi", "Error log"), "", openErrors], [t("Màn quét radar (hiệu ứng vui)", "Radar sweep (playful effect)"), "", () => radar()], [t("Huy hiệu", "Badges"), "", openBadges], [t("Trò chơi: Hứng điểm", "Game: Catch the points"), "", game], [t("Phím tắt", "Keyboard shortcuts"), "?", openShortcuts], [t("Hướng dẫn nhanh", "Quick guide"), "F1", tour], [t("Đổi giao diện sáng / tối", "Toggle light / dark theme"), "", toggleTheme],
    ...S.datasets.filter((d) => d.name !== S.dataset).map((d) => [t("Bộ dữ liệu: ", "Dataset: ") + d.name.replace(/\.json$/, ""), "", () => switchDataset(d.name).catch(fail)]),
    ...S.classes.map((cl) => [t("Đặt: ", "Place: ") + cl.label, "", () => { setMode("compose"); act.label(cl.label); }]),
    ...S.groups.map((g) => [t("Cảnh: ", "Scene: ") + g.name, "", () => { setMode("compose"); gotoFrame(S.frames.find((f) => f.group === g.name).id); }]),
  ];
  return c.map(([label, keys, run]) => ({ label, keys, run }));
}
function openPalette() {
  if (document.querySelector("dialog.palette")) return;
  const all = commands(), list = el("ul", { class: "list", role: "listbox", id: "pal-list" });
  const q = el("input", { type: "text", role: "combobox", "aria-expanded": "true", "aria-controls": "pal-list", "aria-label": t("Tìm lệnh", "Search commands"), placeholder: t("Gõ tên lệnh, cảnh, lớp vật…", "Type a command, scene or class…"), autocomplete: "off", spellcheck: false });
  const d = el("dialog", { class: "palette", closedby: "any", "aria-label": t("Bảng lệnh", "Command palette") }, q, list);
  let rows = [], cur = 0;
  const draw = () => {
    const words = plain(q.value).split(/\s+/).filter(Boolean);
    rows = all.filter((c) => words.every((w) => plain(c.label).includes(w))).slice(0, 40); cur = 0;
    clear(list, rows.map((c, i) => el("li", { role: "option", id: "pal-" + i, "aria-selected": String(i === 0) }, el("button", { type: "button", tabIndex: -1, onclick: () => go(i) }, el("span", { class: "name", text: c.label }), c.keys && el("kbd", { style: "margin-inline-start:auto", text: keyLabel(c.keys) })))));
    if (!rows.length) list.append(el("li", { class: "empty", text: t("Không có lệnh nào khớp.", "No command matches.") }));
    q.setAttribute("aria-activedescendant", rows.length ? "pal-0" : "");
  };
  const mark = (i) => { if (!rows.length) return; list.children[cur]?.setAttribute("aria-selected", "false"); cur = (i + rows.length) % rows.length; const li = list.children[cur]; li.setAttribute("aria-selected", "true"); li.scrollIntoView({ block: "nearest" }); q.setAttribute("aria-activedescendant", li.id); };
  const go = (i) => { const c = rows[i]; d.close(); if (c) Promise.resolve(c.run()).catch(fail); };
  q.addEventListener("input", draw);
  q.addEventListener("keydown", (e) => {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === "ArrowDown") { e.preventDefault(); mark(cur + 1); } else if (e.key === "ArrowUp") { e.preventDefault(); mark(cur - 1); } else if (e.key === "Enter") { e.preventDefault(); go(cur); }
  });
  d.addEventListener("close", () => d.remove());
  document.body.append(d); lightDismiss(d); draw(); d.showModal(); q.focus();
}

/* ---- boot */
async function boot() {
  window.addEventListener("error", (e) => api("errors", { where: "studio", message: String(e.message), detail: `${e.filename}:${e.lineno}` }).then(errCount, () => {}));
  window.addEventListener("unhandledrejection", (e) => api("errors", { where: "studio", message: String(e.reason?.message || e.reason), detail: String(e.reason?.stack || "").slice(0, 1500) }).then(errCount, () => {}));
  try {
    [S.datasets, S.settings, S.p1p2] = await Promise.all([api("datasets"), api("settings"), api("p1p2/version").then((v) => v.version || "", () => "")]);
    if (S.p1p2 && store.get("studio.cams", "") === "") S.view.cams = true;   // P1–P2 exists to show the composited photos
  } catch (e) { document.getElementById("st-msg").textContent = e.message; return; }
  splitters(app);
  renderBar();
  compose = initCompose();
  initDatasets(document.getElementById("page"), { setMode, watchJob, edit: editRun });
  initReview(compose.view, { setMode, edit: editRun });
  document.getElementById("stage").append(el("div", { class: "legend" }, [["--color-real", t("vật có sẵn", "existing")], ["--ok", t("vật chèn", "inserted")], ["--color-error", t("chèn lỗi", "failed check")]].map(([c, l]) => el("span", {}, el("i", { style: `background:var(${c})` }), l))));
  const none = el("div", { class: "stage-empty", hidden: S.datasets.length > 0 }, el("p", { text: t("Chưa có bộ dữ liệu nào. Tải các bộ có sẵn của nhóm, hoặc thêm thư mục nuScenes trên máy này.", "No dataset yet. Download the team's ready-made datasets, or add a nuScenes folder from this machine.") }),
    el("div", { class: "row" }, btn({ icon: "download", label: t("Tải dữ liệu có sẵn", "Download ready-made data"), cls: "primary", onclick: openData }), btn({ icon: "plus", label: t("Thêm thư mục nuScenes", "Add a nuScenes folder"), onclick: openImport })));
  document.getElementById("stage").append(none);
  on("dataset", () => { none.hidden = true; });
  document.addEventListener("keydown", onKey);
  document.addEventListener("keyup", (e) => { if (e.key.toLowerCase() === "c") { if (S.mode === "compose") act.compare(false); else if (S.mode === "review") reviewKey(e, "c-up"); } });
  on("create-run", (arg) => createRun(arg));
  on("open-settings", openSettings);
  on("open-errors", openErrors); on("errors-changed", errCount); errCount();
  emit("settings"); emit("mode");
  if (!S.datasets.length && !store.get("n3.welcome", "")) return location.replace("/classic");   // fresh install: the welcome, the installer's language and its add-ons live in the classic UI
  if (!S.datasets.length) return;   // nothing to edit yet: the stage shows the two ways to get a dataset
  await enter(store.get("n3.dataset", ""));
}
async function enter(name) {
  await switchDataset(S.datasets.some((d) => d.name === name) ? name : S.datasets[0].name).catch(fail);
  watchJob(); refreshRuns();
  if (!store.get("studio.tour", "")) {   // first visit: offer the guide, never open it unasked
    store.set("studio.tour", "offered");
    toast("info", t("Lần đầu dùng Scene Studio? Hướng dẫn nhanh có 7 bước.", "New to Scene Studio? The quick guide has 7 steps."), { action: { label: t("Xem hướng dẫn", "Start the guide"), run: tour } });
  }
  api("cvat/status").then((c) => emit("cvat", c)).catch(() => {});
}

/* Open a generated dataset's placements as an editable project (from the Datasets page or from Review). */
async function editRun(run, sid) {
  const manual = run.params?.manual;
  if (!manual || !Object.keys(manual).length) return toast("err", t("Bộ này không lưu vị trí đặt nên không mở lại để sửa được.", "This dataset did not store its placements, so it cannot be reopened for editing."));
  try {
    await save();
    if (run.dataset !== S.dataset) await openDataset(run.dataset);
    const author = run.spec ? "ai" : "human";
    loadDoc({ title: t("Sửa: ", "Edit: ") + run.name, dataset: run.dataset, seed: run.params.seed, weather: run.params.weather, spec: run.spec || null, source_run: run.id,
      frames: Object.fromEntries(Object.entries(manual).map(([fid, list]) => [fid, list.map((p) => ({ ...p, author }))])) });
    S.dirty = true; save();
    const fid = sid ? sid.split("__")[0] : Object.keys(S.doc.frames)[0];
    S.fid = ""; setMode("compose"); gotoFrame(frameOf(fid) ? fid : S.frames[0].id);
    toast("ok", t("Đã mở {n} frame của “{r}” thành dự án. Sửa xong bấm Tạo bộ dữ liệu để xuất bản mới.", "Opened {n} frames of “{r}” as a project. When done, Generate dataset makes a new version.", { n: Object.keys(S.doc.frames).length, r: run.name }));
  } catch (e) { fail(e); }
}
boot();
