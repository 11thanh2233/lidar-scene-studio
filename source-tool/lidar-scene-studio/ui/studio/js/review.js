/* review.js: human review of a generated dataset, in the same viewport as the editor.
   The queue order is the server's fixed shuffle (trap scenes are mixed in), so reviewers cannot tell traps apart.
   Blind is the default: checker codes stay hidden until the reviewer turns it off. A bad scene can be opened in the editor. */
import { S, on, emit, api, fail, decode, bytes } from "./store.js";
import { el, clear, btn, icon, t, fmt, store, toast, say } from "./ui.js";
import { CODE, camStrip } from "./compose.js";
import { stamp, burst, tally } from "./fun.js";

const VERDICT = [["hop_le", t("Hợp lệ", "Valid"), "check"], ["khong_hop_le", t("Không hợp lệ", "Invalid"), "x"], ["khong_chac", t("Không chắc", "Unsure"), "help"]];
const REASONS = [["chong", t("Chồng lên vật khác", "Overlaps another object")], ["ngoai_duong", t("Không nằm trên mặt đường", "Not on the road")], ["lo_lung", t("Lơ lửng hoặc chìm", "Floating or sunk")],
  ["xuyen", t("Xuyên tường, cây, xe khác", "Goes through a wall, tree or vehicle")], ["khong_diem", t("Hộp không có điểm", "Box has no points")], ["khac", t("Lý do khác", "Other")]];
const R = { run: "", scenes: [], sid: "", scene: null, blind: true, compare: false, cams: false, verdict: "", reasons: new Set(), note: "", t0: 0, todo: false };
let view, ctx, left, right, ticket = 0;
const who = () => store.get("studio.reviewer", "").trim();
const runMeta = () => S.runs.find((r) => r.id === R.run);

function objects() {
  return (R.scene?.boxes || []).filter((b) => b.syn).map((b, i) => ({ ...b, id: "r" + i, n: i + 1, points: b.n, locked: true, state: b.codes == null ? "plain" : b.codes.some((c) => c[0] === "E") ? "err" : b.codes.some((c) => c[0] === "W") ? "warn" : "ok" }));
}
function paint() {
  if (S.mode !== "review") return;
  const s = R.scene;
  if (!s) return view.setScene(null);
  const list = objects();
  view.setScene({ points: R.compare ? s.points0 : s.points, objects: R.compare ? [] : list, owner: list.map((_, i) => i), real: R.compare ? s.real_before : s.boxes.filter((b) => !b.syn),
    dropped: R.compare ? [] : (s.dropped || []).filter((b) => !b.syn), zones: s.zonesGrid, marks: s.marks, showZones: false });
  view.setSelection(S.sel);
  const host = document.getElementById("cams"), show = R.cams && s.cams?.length;
  host.hidden = !show;
  if (show && host.dataset.key !== R.run + R.sid) { host.dataset.key = R.run + R.sid; camStrip(host, s.cams, (c) => `/api/runs/${R.run}/camera?sid=${encodeURIComponent(R.sid)}&cam=${encodeURIComponent(c)}&show=box,shape`, { hot: objects().length ? [s.cams[0]] : [] }); }
}

async function openRun(id) {
  R.run = id; R.scenes = []; R.sid = ""; R.scene = null; store.set("studio.review.run", id);
  drawLeft(); drawRight(); paint();
  if (!id) return;
  try {
    const scenes = (await api(`runs/${id}/scenes?reviewer=${encodeURIComponent(who())}`)).scenes;
    if (R.run !== id) return;
    R.scenes = scenes;
    const next = R.scenes.find((s) => !s.review) || R.scenes[0];
    drawLeft();
    if (next) openScene(next.id);
  } catch (e) { fail(e); }
}
async function openScene(sid) {
  const my = ++ticket;
  R.sid = sid; S.sel = null;
  const done = R.scenes.find((s) => s.id === sid)?.review;
  R.verdict = done?.verdict || ""; R.reasons = new Set((done?.reasons || "").split(" ").filter(Boolean)); R.note = done?.note || "";
  drawLeft(); drawRight();
  document.getElementById("busy").hidden = false;
  try {
    const r = await api(`runs/${R.run}/scene?sid=${encodeURIComponent(sid)}&blind=${R.blind ? 1 : 0}`);
    if (my !== ticket) return;
    R.scene = { ...r, points: decode(r.after), points0: decode(r.before), zonesGrid: bytes(r.zones) }; R.t0 = performance.now();
    document.getElementById("cams").dataset.key = "";
    paint(); drawRight(); view.fit(objects());
  } catch (e) { if (my === ticket) fail(e); } finally { if (my === ticket) document.getElementById("busy").hidden = true; }
}
const step = (d) => { const i = R.scenes.findIndex((s) => s.id === R.sid) + d; if (R.scenes[i]) openScene(R.scenes[i].id); };

async function submit(verdict = R.verdict) {
  if (!R.sid || !verdict) return;
  if (!who()) { toast("err", t("Nhập tên người duyệt ở cột trái trước khi chấm.", "Enter the reviewer name in the left column before scoring.")); left.querySelector("input[type=text]")?.focus(); return; }
  R.verdict = verdict;
  if (verdict === "khong_hop_le" && !R.reasons.size) { drawRight(); return say(t("Chọn ít nhất một lý do rồi bấm Enter.", "Pick at least one reason, then press Enter.")); }
  const row = { reviewer: who(), scene: R.sid, verdict, reasons: verdict === "khong_hop_le" ? [...R.reasons] : [], seconds: (performance.now() - R.t0) / 1000, note: R.note };
  try {
    await api(`runs/${R.run}/review`, row);
    tally("review"); tally(verdict === "hop_le" ? "review_ok" : verdict === "khong_hop_le" ? "review_bad" : "review_unsure");
    stamp(verdict === "hop_le" ? "ok" : verdict === "khong_hop_le" ? "bad" : "unsure", VERDICT.find(([v]) => v === verdict)[1]);
    const s = R.scenes.find((x) => x.id === R.sid); s.review = { ...row, reasons: row.reasons.join(" ") };
    const i = R.scenes.indexOf(s), next = R.scenes.slice(i + 1).find((x) => !x.review) || R.scenes.find((x) => !x.review);
    if (next) openScene(next.id); else { setTimeout(() => burst(), 500); drawLeft(); drawRight(); toast("ok", t("Đã duyệt hết {n} cảnh của bộ này.", "All {n} scenes of this dataset are reviewed.", { n: R.scenes.length })); }
  } catch (e) { fail(e); }
}

function drawLeft() {
  const runs = S.runs.filter((r) => r.status === "done"), done = R.scenes.filter((s) => s.review).length;
  const pick = el("select", { "aria-label": t("Bộ dữ liệu cần duyệt", "Dataset to review"), onchange: () => openRun(pick.value) }, !runs.length && el("option", { value: "", text: t("Chưa có bộ nào chạy xong", "No finished dataset yet") }),
    runs.map((r) => el("option", { value: r.id, text: `${r.name} · ${r.created.slice(5)}`, selected: r.id === R.run })));
  const name = el("input", { type: "text", maxlength: 40, value: who(), placeholder: t("Tên người duyệt", "Reviewer name"), "aria-label": t("Tên người duyệt", "Reviewer name"), onchange: () => { store.set("studio.reviewer", name.value.trim()); if (R.run) openRun(R.run); } });
  const todo = el("input", { type: "checkbox", checked: R.todo, onchange: () => { R.todo = todo.checked; drawLeft(); } });
  const rows = R.scenes.map((s, i) => ({ s, i })).filter(({ s }) => !R.todo || !s.review || s.id === R.sid);
  clear(left, el("div", { class: "pane fixed", style: "border:0; max-block-size:none" }, el("h2", { class: "sec", text: t("Duyệt bộ dữ liệu", "Review a dataset") }), pick, name,
    R.scenes.length ? [el("progress", { max: R.scenes.length, value: done, style: "inline-size:100%; block-size:4px; accent-color: var(--color-accent)" }), el("div", { class: "row" }, el("span", { class: "muted num", text: t("{a}/{b} cảnh đã duyệt", "{a}/{b} scenes reviewed", { a: done, b: R.scenes.length }) }), el("span", { class: "grow" }), el("label", { class: "check" }, todo, t("Chỉ cảnh chưa duyệt", "Unreviewed only")))] : null),
    el("div", { class: "pane", style: "padding-block-start:0" }, el("ul", { class: "list" }, rows.map(({ s, i }) => { const v = s.review?.verdict;
      return el("li", {}, el("button", { type: "button", "aria-current": String(s.id === R.sid), onclick: () => openScene(s.id) }, el("span", { class: "st", dataset: { state: v === "hop_le" ? "ok" : v === "khong_hop_le" ? "err" : v ? "warn" : "wait" } }),
        el("span", { class: "name num", text: t("Cảnh {n}", "Scene {n}", { n: i + 1 }) }), el("span", { class: "meta", text: v ? VERDICT.find((x) => x[0] === v)[1] : "" }))); })),
      !R.scenes.length && R.run ? el("p", { class: "empty", text: t("Đang tải…", "Loading…") }) : null, !runs.length ? el("p", { class: "empty", text: t("Chưa có bộ dữ liệu nào.", "No datasets yet.") }) : null));
  left.querySelector('[aria-current="true"]')?.scrollIntoView({ block: "nearest" });
}

function drawRight() {
  if (!R.sid) return clear(right, el("div", { class: "pane" }, el("p", { class: "empty", text: t("Chọn một bộ dữ liệu ở cột trái.", "Pick a dataset in the left column.") })));
  const list = objects(), sel = list.find((o) => o.id === S.sel), meta = runMeta();
  const blind = el("input", { type: "checkbox", checked: R.blind, onchange: () => { R.blind = blind.checked; openScene(R.sid); } });
  const cams = el("input", { type: "checkbox", checked: R.cams, onchange: () => { R.cams = cams.checked; paint(); } });
  const note = el("input", { type: "text", maxlength: 300, value: R.note, placeholder: t("Ghi chú (không bắt buộc)", "Note (optional)"), "aria-label": t("Ghi chú", "Note"), oninput: () => { R.note = note.value; } });
  clear(right, el("div", { class: "pane" },
    el("h2", { class: "sec" }, t("Cảnh {a}/{b}", "Scene {a}/{b}", { a: R.scenes.findIndex((s) => s.id === R.sid) + 1, b: R.scenes.length }), el("span", { class: "grow" }), R.scene?.weather?.model && R.scene.weather.model !== "none" ? el("span", { class: "tag", text: R.scene.weather.model }) : null),
    el("div", { class: "verdicts" }, VERDICT.map(([v, label, ic], i) => el("button", { type: "button", "aria-pressed": String(R.verdict === v), dataset: { v }, onclick: () => submit(v) }, icon(ic), el("span", { text: label }), el("kbd", { text: i + 1 })))),
    R.verdict === "khong_hop_le" ? [el("h2", { class: "sec", text: t("Vì sao không hợp lệ", "Why it is invalid") }), REASONS.map(([k, label]) => el("label", { class: "check" }, el("input", { type: "checkbox", checked: R.reasons.has(k), onchange: (e) => { if (e.target.checked) R.reasons.add(k); else R.reasons.delete(k); } }), label)),
      note, btn({ icon: "check", label: t("Lưu và sang cảnh sau", "Save and go to the next scene"), cls: "primary", keys: "Enter", onclick: () => submit() })] : note,
    el("h2", { class: "sec" }, t("Vật chèn trong cảnh", "Inserted objects"), el("b", { text: list.length })),
    el("ul", { class: "list" }, list.map((o) => el("li", { "aria-selected": String(o.id === S.sel) }, el("button", { type: "button", onclick: () => { S.sel = o.id; emit("select"); view.focus(o); } }, el("span", { class: "st", dataset: { state: o.state === "plain" ? "wait" : o.state } }),
      el("span", { class: "name", text: `${o.n} · ${o.label}` }), el("span", { class: "meta", text: `${fmt(o.dist, 1)} m · ${fmt(o.points)} ${t("điểm", "pts")}` }))))),
    sel && !R.blind ? (sel.codes.length ? sel.codes.map((c) => el("p", { class: "note", dataset: { kind: c[0] === "E" ? "err" : c[0] === "W" ? "warn" : "ok" }, text: `${c.split("_")[0]} · ${CODE[c] || c}` })) : el("p", { class: "note", dataset: { kind: "ok" }, text: t("Máy chấm: qua mọi phép kiểm.", "Checker: passes every check.") })) : null,
    el("h2", { class: "sec", text: t("Tuỳ chọn", "Options") }),
    el("label", { class: "check", title: t("Ẩn kết quả máy chấm để không bị dẫn dắt", "Hide the checker's result so it does not lead you") }, blind, el("span", {}, t("Duyệt mù (ẩn kết quả máy chấm) ", "Blind review (hide checker results) "), el("kbd", { text: "B" }))),
    el("label", { class: "check" }, cams, t("Ảnh camera", "Camera images")),
    meta?.params?.manual ? btn({ icon: "scan", label: t("Sửa cảnh này trong editor", "Fix this scene in the editor"), onclick: () => ctx.edit(meta, R.sid) }) : null));
}

/* Keys in review mode; returns true when the key was used. */
export function reviewKey(e, k) {
  if (k === "c-up") { if (R.compare) { R.compare = false; paint(); } return true; }
  if (k === "c") { if (!R.compare) { R.compare = true; paint(); } return true; }
  if (k === "1" || k === "2" || k === "3") { submit(VERDICT[Number(k) - 1][0]); return true; }
  if (k === "Enter" && R.verdict === "khong_hop_le" && !e.target.closest?.("button")) { submit(); return true; }
  if (k === "ArrowDown" || k === "ArrowRight") { step(1); return true; }
  if (k === "ArrowUp" || k === "ArrowLeft") { step(-1); return true; }
  if (k === "b") { R.blind = !R.blind; openScene(R.sid); return true; }
  if (k === "t") { view.setTop(!view.top); return true; }
  if (k === "f") { const o = objects().find((x) => x.id === S.sel); if (o) view.focus(o); else view.fit(objects()); return true; }
  return false;
}

export function initReview(v, context) {
  view = v; ctx = context;
  const app = document.getElementById("app");
  left = el("aside", { class: "left rv", "aria-label": t("Hàng chờ duyệt", "Review queue") }); right = el("aside", { class: "right rv", "aria-label": t("Chấm cảnh", "Score the scene") });
  app.append(left, right);
  on("mode", () => {
    if (S.mode !== "review") return;
    const runs = S.runs.filter((r) => r.status === "done"), want = R.run || store.get("studio.review.run", "");
    if (R.run && R.scene) { drawLeft(); drawRight(); paint(); } else openRun(runs.some((r) => r.id === want) ? want : runs[0]?.id || "");
  });
  on("runs", () => { if (S.mode === "review") drawLeft(); });
  on("select", () => { if (S.mode === "review") { drawRight(); } });
  on("review-run", (id) => openRun(id));
}
