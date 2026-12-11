/* main.js: boot, top bar, modes, keyboard, command palette, settings. The panels live in compose.js, ai.js, datasets.js, review.js. */
import { S, on, emit, api, fail, openDataset, gotoFrame, stepFrame, loadDoc, newDoc, save, undo, scheduleCompute, frameOf, pendingAll } from "./store.js";
import { el, clear, btn, icon, t, fmt, store, LANG, menu, dialog, lightDismiss, confirmBox, toast, say, field, splitters, keyLabel } from "./ui.js";
import { initCompose, act } from "./compose.js";
import { focusPrompt } from "./ai.js";
import { initDatasets, createRun, refreshRuns } from "./datasets.js";
import { initReview, reviewKey } from "./review.js";

const app = document.getElementById("app");
const MODES = [["compose", t("Dựng cảnh", "Compose")], ["review", t("Duyệt", "Review")], ["datasets", t("Bộ dữ liệu", "Datasets")]];
let compose;

export function setMode(m) {
  if (S.mode === m) return;
  S.mode = m; S.sel = null; app.dataset.mode = m;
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

/* ---- top bar */
function renderBar() {
  const bar = document.getElementById("bar");
  const ds = el("select", { "aria-label": t("Bộ dữ liệu nguồn", "Source dataset"), title: t("Bộ dữ liệu nguồn", "Source dataset"), onchange: () => switchDataset(ds.value).catch(fail) },
    S.datasets.map((d) => el("option", { value: d.name, text: `${d.name.replace(/\.json$/, "")} · ${fmt(d.frames)} frame` })));
  const title = el("input", { type: "text", class: "title", maxlength: 80, "aria-label": t("Tên dự án", "Project name"), placeholder: t("Dự án chưa đặt tên", "Untitled project"),
    onchange: () => { S.doc.title = title.value.trim(); S.dirty = true; save(); } });
  const proj = btn({ icon: "folder", cls: "ghost icon", title: t("Dự án", "Projects"), onclick: () => menu(proj, [
    { label: t("Dự án mới", "New project"), icon: "plus", run: async () => { await save(); newDoc(); setMode("compose"); } },
    { label: t("Mở dự án…", "Open project…"), icon: "folder", run: openProjects }]) });
  const saved = el("span", { class: "saved", role: "status" });
  const nav = el("nav", { class: "seg", "aria-label": t("Chế độ", "Mode") }, MODES.map(([m, label]) => el("button", { type: "button", dataset: { mode: m }, text: label, onclick: () => setMode(m) })));
  const job = el("div", { class: "job", hidden: true });
  const make = btn({ icon: "batch", label: t("Tạo bộ dữ liệu", "Generate dataset"), cls: "primary", onclick: () => createRun({}) });
  const cvat = el("button", { type: "button", class: "ghost", title: "CVAT", onclick: openSettings }, el("span", { class: "dot" }), el("span", { text: "CVAT" }));
  const more = btn({ icon: "x-more", cls: "ghost icon", title: t("Thêm", "More"), onclick: () => menu(more, [
    { label: t("Cài đặt", "Settings"), icon: "settings", keys: "Mod+,", run: openSettings },
    { label: t("Phím tắt", "Keyboard shortcuts"), icon: "keyboard", keys: "?", run: openShortcuts },
    { label: document.documentElement.dataset.mode === "light" ? t("Giao diện tối", "Dark theme") : t("Giao diện sáng", "Light theme"), icon: document.documentElement.dataset.mode === "light" ? "moon" : "sun", run: toggleTheme },
    { label: LANG === "en" ? "Tiếng Việt" : "English", icon: "globe", run: () => { const l = LANG === "en" ? "vi" : "en"; store.set("n3.lang", l); api("settings", { lang: l }).catch(() => {}).finally(() => location.reload()); } },
    "-",
    { label: t("Mở thư mục dữ liệu", "Open data folder"), icon: "folder", run: () => api("open-folder", { what: "data" }).catch(fail) },
    { label: t("Giao diện cũ (nhập dữ liệu, kho vật, nhật ký lỗi)", "Classic UI (import, object bank, error log)"), icon: "external", run: () => { location.href = "/"; } }]) });
  clear(bar, el("span", { class: "brand" }, el("img", { src: "/ui/brand/logo-small.svg", alt: "", width: 18, height: 18 }), "Scene Studio"), ds, proj, title, saved, el("span", { class: "grow" }), nav, el("span", { class: "grow" }), job, make, cvat,
    btn({ icon: "search", cls: "ghost icon", title: t("Bảng lệnh", "Command palette"), keys: "Mod+K", onclick: openPalette }), more);

  on("dataset", () => { ds.value = S.dataset; });
  on("doc", () => { if (document.activeElement !== title) title.value = S.doc.title || ""; });
  on("saved", () => { saved.textContent = S.dirty ? t("Đang lưu…", "Saving…") : S.saved ? t("Đã lưu {t}", "Saved {t}", { t: S.saved }) : ""; });
  on("mode", () => { for (const b of nav.children) { if (b.dataset.mode === S.mode) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current"); } });
  on("job", () => {
    const j = S.job; job.hidden = !j.id;
    if (j.id) clear(job, el("span", { class: "spin" }), el("span", { text: `${j.stage || ""}${j.total ? ` ${j.done}/${j.total}` : ""}` }), j.total ? el("progress", { max: j.total, value: j.done }) : null,
      btn({ icon: "stop", cls: "ghost icon sm", title: t("Huỷ lô đang chạy", "Cancel the running batch"), onclick: async () => { if (await confirmBox(t("Huỷ lô đang chạy?", "Cancel the running batch?"), t("Lô dừng ở cảnh kế tiếp và được ghi là đã huỷ.", "The batch stops at the next scene and is marked cancelled."), t("Huỷ lô", "Cancel batch"), true)) api("job/cancel", {}).catch(fail); } }));
  });
  on("cvat", (c) => { const m = c.mode === "online" ? c.online : c.local, ok = c.mode === "online" ? !!m.user : m.reachable; cvat.firstChild.dataset.on = String(ok);
    cvat.title = `CVAT ${c.mode === "online" ? "online" : t("trên máy", "local")}: ` + (ok ? (m.user ? t("đã đăng nhập {u}", "signed in as {u}", { u: m.user }) : t("đang chạy, chưa đăng nhập", "running, not signed in")) : t("chưa kết nối", "not connected")); });
}
function toggleTheme() {
  const m = document.documentElement.dataset.mode === "light" ? "dark" : "light";
  document.documentElement.dataset.mode = m; store.set("n3.theme", m); emit("theme");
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
    if (r?.status === "done") toast("ok", t("Xong “{n}”: {s} cảnh, {o} vật chèn.", "“{n}” is done: {s} scenes, {o} inserted objects.", { n: r.name, s: r.summary?.scenes ?? "?", o: r.summary?.objects ?? "?" }), { action: { label: t("Xem", "Open"), run: () => { setMode("datasets"); emit("show-run", before); } } });
    else if (r) toast("err", t("Lô “{n}” dừng: ", "Batch “{n}” stopped: ", { n: r.name }) + ((LANG === "en" && r.error_en) || r.error || ""));
  }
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
  await dialog({ title: t("Cài đặt", "Settings"), body: [
    el("h2", { class: "sec", text: t("AI đọc câu lệnh", "AI that reads prompts") }),
    field(t("Nhà cung cấp", "Provider"), provider), fModel, load, fEffort, fBase, fKey,
    el("h2", { class: "sec", text: "CVAT" }), field(t("Đẩy task lên", "Push tasks to"), mode),
    el("p", { class: "note", dataset: { kind: (cv.mode === "online" ? cur.user : cur.reachable) ? "ok" : "warn" }, text: cv.mode === "online" ? (cur.user ? t("Đã đăng nhập {u}.", "Signed in as {u}.", { u: cur.user }) : t("Chưa đăng nhập CVAT online. Đăng nhập ở Giao diện cũ, mục CVAT.", "Not signed in to CVAT online. Sign in from the Classic UI, CVAT section."))
      : cur.reachable ? t("CVAT {v} đang chạy", "CVAT {v} is running", { v: cur.version }) + (cur.user ? t(", đã đăng nhập {u}.", ", signed in as {u}.", { u: cur.user }) : t(". Mở CVAT trong cùng trình duyệt và đăng nhập để đẩy task.", ". Open CVAT in this browser and sign in to push tasks."))
        : t("Không thấy CVAT ở {u}. Cài hoặc khởi động ở Giao diện cũ, mục CVAT.", "No CVAT at {u}. Install or start it from the Classic UI, CVAT section.", { u: cur.url }) }),
    el("h2", { class: "sec", text: t("Duyệt", "Review") }), field(t("Tên người duyệt", "Reviewer name"), who),
    el("h2", { class: "sec", text: t("Máy này", "This machine") }), el("dl", { class: "kv" }, el("dt", { text: t("Phiên bản", "Version") }), el("dd", { text: s.version }), el("dt", { text: t("Thư mục dữ liệu", "Data folder") }), el("dd", { text: s.data }))],
    actions: [{ label: t("Đóng", "Close"), run: (d) => { d.close(); return false; } }, { label: t("Lưu", "Save"), cls: "primary", run: async () => {
      try {
        const p = provider.value, body = { ai: { provider: p, model: model.value.trim(), effort: effort.value, base: base.value.trim() } };
        if (KEYNAME[p] && key.value.trim()) body[KEYNAME[p]] = key.value.trim();
        await api("settings", body);
        if (mode.value !== cv.mode) emit("cvat", await api("cvat/settings", { mode: mode.value }));
        store.set("studio.reviewer", who.value.trim());
        S.settings = await api("settings"); emit("settings");
        toast("ok", t("Đã lưu cài đặt.", "Settings saved."));
      } catch (e) { fail(e); return false; }
    } }] });
}

/* ---- keyboard */
const KEYS = [
  [t("Công cụ", "Tools"), [["V", t("Chọn và di chuyển", "Select and move")], ["P", t("Đặt vật", "Place object")], ["L", t("Quỹ đạo qua nhiều frame", "Trajectory across frames")], ["1–9", t("Chọn lớp vật để đặt", "Pick the class to place")], ["Esc", t("Về công cụ Chọn, bỏ chọn", "Back to Select, clear selection")]]],
  [t("Vật đang chọn", "Selected object"), [["W A S D", t("Dời 0,25 m (Shift: 1 m)", "Move 0.25 m (Shift: 1 m)")], ["Q / E", t("Xoay 5° (Shift: 15°)", "Rotate 5° (Shift: 15°)")], ["Mod+D", t("Nhân bản", "Duplicate")], ["Shift+N", t("Chép sang frame sau", "Copy to the next frame")], ["Del", t("Xoá", "Delete")]]],
  [t("Xem", "View"), [["T", t("3D / nhìn từ trên", "3D / top view")], ["F", t("Về vật đang chọn hoặc toàn cảnh", "Frame the selection or the scene")], ["C", t("Giữ để xem scene gốc", "Hold to see the original scene")], ["X", t("Tia quét qua vật đang chọn", "Scan rays through the selected object")], ["Z", t("Tô vùng đặt được", "Show placeable areas")], ["K", t("Ảnh camera", "Camera images")]]],
  [t("Di chuyển", "Navigate"), [["← →", t("Frame trước / sau", "Previous / next frame")], ["[ ]", t("Vật trước / sau", "Previous / next object")], ["/", t("Viết câu lệnh cho AI", "Write a prompt")], ["Mod+K", t("Bảng lệnh", "Command palette")], ["?", t("Bảng phím tắt này", "This shortcut sheet")]]],
  [t("Lịch sử và AI", "History and AI"), [["Mod+Z", t("Hoàn tác", "Undo")], ["Mod+Shift+Z", t("Làm lại", "Redo")], ["Mod+Enter", t("Giữ mọi đề xuất của AI", "Keep every AI proposal")], ["Mod+S", t("Lưu ngay", "Save now")]]],
  [t("Duyệt", "Review"), [["1 2 3", t("Hợp lệ / Không hợp lệ / Không chắc", "Valid / Invalid / Unsure")], ["↑ ↓", t("Cảnh trước / sau", "Previous / next scene")], ["B", t("Bật tắt duyệt mù", "Toggle blind review")], ["C", t("Giữ để xem scene gốc", "Hold to see the original scene")]]],
];
const openShortcuts = () => dialog({ title: t("Phím tắt", "Keyboard shortcuts"), wide: true, body: el("div", { class: "grid3", style: "align-items:start; gap: var(--space-md)" }, KEYS.map(([head, rows]) => el("div", { class: "stack" }, el("h2", { class: "sec", text: head }),
  el("dl", { class: "kv" }, rows.flatMap(([k, label]) => [el("dt", {}, el("kbd", { text: keyLabel(k) })), el("dd", { style: "text-align:start", text: label })]))))) });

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
  if (k === "?") return openShortcuts();
  if (S.mode === "review") { if (reviewKey(e, k)) e.preventDefault(); return; }
  if (S.mode !== "compose") return;
  if (mod && k === "d") { e.preventDefault(); return act.duplicate(); }
  if (mod && k === "Enter") { e.preventDefault(); return pendingAll().length && act.keepAll(); }
  if (mod || e.altKey) return;
  const step = e.shiftKey ? 1 : 0.25, turn = e.shiftKey ? 15 : 5;
  const map = { v: () => act.tool("select"), p: () => act.tool("place"), l: () => act.tool("path"), t: act.top, z: act.zones, k: act.cams, x: act.rays, f: act.focus, c: () => { if (!e.repeat) act.compare(true); },
    w: () => act.nudge(step, 0), s: () => act.nudge(-step, 0), a: () => act.nudge(0, step), d: () => act.nudge(0, -step), q: () => act.rotate(turn), e: () => act.rotate(-turn),
    n: () => e.shiftKey && act.copyNext(), Delete: act.del, Backspace: act.del, ArrowLeft: () => stepFrame(-1), ArrowRight: () => stepFrame(1), "[": () => act.cycle(-1), "]": () => act.cycle(1),
    "/": () => { compose.leftTabs.show("ai"); focusPrompt(); }, Escape: () => { if (S.tool !== "select") act.tool("select"); else if (S.sel) emitSelect(null); } };
  if (/^[1-9]$/.test(k)) { const l = [...S.classes.map((c) => c.label), ...S.meshes][Number(k) - 1]; if (l) act.label(l); return; }
  if (k.startsWith("Arrow") && e.target.closest?.("[focusgroup], [role=toolbar], [role=tablist], .ticks")) return;   // arrows move inside the toolbar or tab list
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
    [t("Xem: 3D / từ trên", "View: 3D / top"), "T", act.top], [t("Xem: tô vùng đặt được", "View: placeable areas"), "Z", act.zones], [t("Xem: ảnh camera", "View: camera images"), "K", act.cams], [t("Xem: tia quét qua vật đang chọn", "View: scan rays through the selected object"), "X", act.rays], [t("Xem: về toàn cảnh", "View: frame all"), "F", act.focus],
    [t("Dự án mới", "New project"), "", async () => { await save(); newDoc(); setMode("compose"); }], [t("Mở dự án…", "Open project…"), "", openProjects],
    [t("Cài đặt", "Settings"), "Mod+,", openSettings], [t("Phím tắt", "Keyboard shortcuts"), "?", openShortcuts], [t("Đổi giao diện sáng / tối", "Toggle light / dark theme"), "", toggleTheme],
    ...S.datasets.filter((d) => d.name !== S.dataset).map((d) => [t("Bộ dữ liệu: ", "Dataset: ") + d.name.replace(/\.json$/, ""), "", () => switchDataset(d.name).catch(fail)]),
    ...S.classes.map((cl) => [t("Đặt: ", "Place: ") + cl.label, "", () => { setMode("compose"); act.label(cl.label); }]),
    ...S.groups.map((g) => [t("Cảnh: ", "Scene: ") + g.name, "", () => { setMode("compose"); gotoFrame(S.frames.find((f) => f.group === g.name).id); }]),
  ];
  return c.map(([label, keys, run]) => ({ label, keys, run }));
}
const plain = (s) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/đ/gi, "d").toLowerCase();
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
  window.addEventListener("error", (e) => api("errors", { where: "studio", message: String(e.message), detail: `${e.filename}:${e.lineno}` }).catch(() => {}));
  window.addEventListener("unhandledrejection", (e) => api("errors", { where: "studio", message: String(e.reason?.message || e.reason), detail: String(e.reason?.stack || "").slice(0, 1500) }).catch(() => {}));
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
  document.addEventListener("keydown", onKey);
  document.addEventListener("keyup", (e) => { if (e.key.toLowerCase() === "c") { if (S.mode === "compose") act.compare(false); else if (S.mode === "review") reviewKey(e, "c-up"); } });
  on("create-run", (arg) => createRun(arg));
  on("open-settings", openSettings);
  emit("settings"); emit("mode");
  if (!S.datasets.length) { say(t("Chưa có bộ dữ liệu nào. Nhập dữ liệu ở Giao diện cũ (menu ⋯).", "No dataset yet. Import one from the Classic UI (⋯ menu)."), "err"); return; }
  const want = store.get("n3.dataset", "");
  await switchDataset(S.datasets.some((d) => d.name === want) ? want : S.datasets[0].name).catch(fail);
  watchJob(); refreshRuns();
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
