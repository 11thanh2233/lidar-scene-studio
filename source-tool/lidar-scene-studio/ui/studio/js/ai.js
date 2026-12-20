/* ai.js: the docked AI panel. A prompt becomes a scene spec (the model writes meaning, the engine finds coordinates);
   the result lands in the document as pending objects the user keeps or discards, and a follow-up prompt patches the
   same spec instead of starting over. Nothing here bypasses the engine's placement rules or the checker. */
import { S, on, emit, api, fail, picks, commit, markLast, rewindTo, gotoFrame, frameOf, newId, wire, pendingAll, sized } from "./store.js";
import { el, clear, btn, icon, t, fmt, field, toast, dialog, enterSubmits } from "./ui.js";
import { ZONES, why } from "./compose.js";
import { comet, tally } from "./fun.js";

const HEAD = { along: t("cùng chiều làn", "along the lane"), against: t("ngược chiều", "against traffic"), across: t("cắt ngang", "across"), random: t("ngẫu nhiên", "random") };
const MOVE = { static: t("đứng yên", "static"), cross: t("băng qua", "crossing"), along: t("chạy dọc làn", "along the lane"), turn: t("rẽ / quay đầu", "turning") };
const WXN = { none: t("trời quang", "clear"), rain: t("mưa", "rain"), fog: t("sương mù", "fog"), snow: t("tuyết", "snow"), naive: t("bỏ điểm đều", "uniform dropout"), sensor: t("lỗi cảm biến", "sensor fault") };
const span = (v, u = "") => Array.isArray(v) ? (v[0] === v[1] ? `${v[0]}${u}` : `${v[0]}–${v[1]}${u}`) : `${v ?? 1}${u}`;
const chat = { spec: null, busy: false, seq: 0 };
/* Everything already placed, by frame: what the AI adds must be valid next to it (no overlap, nothing already there hidden). */
const placed = () => Object.fromEntries(Object.entries(S.doc.frames).filter(([, list]) => list.length).map(([fid, list]) => [fid, list.map(wire)]));
let log, input, send, scope, engine, scenarios = [];

const scroll = () => { log.scrollTop = log.scrollHeight; };
const specLines = (spec) => [
  ...(spec.objects || []).map((o) => `${span(o.count)} × ${o.label} · ${ZONES[o.where?.zone] || o.where?.zone || ZONES.road}` + (o.where?.range ? ` · ${span(o.where.range, " m")}` : "")
    + (typeof o.heading === "string" && o.heading !== "along" ? ` · ${HEAD[o.heading] || o.heading}` : "") + (o.motion?.type && o.motion.type !== "static" ? ` · ${MOVE[o.motion.type]}` + (o.motion.speed ? ` ${o.motion.speed} m/s` : "") : "") + (o.pose ? ` · ${o.pose}` : "")),
  `${t("Thời tiết", "Weather")}: ${WXN[spec.weather?.model || "none"]}` + (spec.weather?.model === "rain" && spec.weather.rate ? ` ${spec.weather.rate} mm/h` : "") + (spec.weather?.model === "fog" && spec.weather.v ? ` ${spec.weather.v} m` : ""),
  t("{s} cảnh × {l} frame", "{s} scenes × {l} frame(s)", { s: spec.frames?.scenes ?? 30, l: spec.frames?.length ?? 1 }) + (Object.keys(spec.frames?.where || {}).length ? ` · ${t("lọc", "filter")}: ${Object.entries(spec.frames.where).map(([k, v]) => `${k}=${[].concat(v).join("|")}`).join(", ")}` : ""),
];

/* Put the engine's placements into the document as pending objects: one undo step, restorable from the card. */
function apply(manual, spec, weather, label) {
  const mark = "ai" + (++chat.seq);
  let n = 0, clipped = 0;
  const fids = Object.keys(manual).filter((fid) => frameOf(fid));
  const tracks = {};
  commit("AI: " + label, (d) => {
    for (const fid of fids) {
      const cur = (d.frames[fid] ||= []), room = 12 - cur.length, add = manual[fid].slice(0, Math.max(0, room));
      clipped += manual[fid].length - add.length; n += add.length;
      // one object seen over several frames (same track) must stay the same GLB model, or it changes shape from frame to frame
      const glb = (p) => { const list = S.p1p2 && p.track != null && !p.asset ? S.glb[p.label] : null; return list?.length ? { asset: list[p.track % list.length] } : {}; };
      // and the same size: a 3D-model object gets one size per track (or its own when it has none)
      const size = (p) => { const k = p.track != null ? `${p.label}#${p.track}` : null, q = sized({ ...p, ...(k && k in tracks ? { scale: tracks[k] } : {}) }); if (k && q.scale != null) tracks[k] = q.scale; return q; };
      cur.push(...add.map((p) => ({ ...size(p), ...glb(p), id: newId(), author: "ai", pending: true })));
    }
    if (weather?.model) Object.assign(d.weather, weather);
    if (spec) d.spec = spec;
  });
  markLast(mark);
  if (fids.length && !fids.includes(S.fid)) gotoFrame(fids[0]);
  emit("ai-applied");
  return { mark, n, frames: fids.length, clipped };
}

/* Structured editor for the spec: change numbers and zones directly instead of re-prompting. */
async function editSpec(spec, done) {
  const s = structuredClone(spec), labels = [...S.classes.map((c) => c.label), ...S.meshes];
  const num = (v, set, o = {}) => el("input", { type: "number", value: v, onchange: (e) => set(Number(e.target.value)), ...o });
  const sel = (v, opts, set) => el("select", { onchange: (e) => set(e.target.value) }, Object.entries(opts).map(([k, l]) => el("option", { value: k, text: l, selected: k === v })));
  const rows = (s.objects || []).map((o) => {
    o.count = [].concat(o.count ?? 1); if (o.count.length === 1) o.count = [o.count[0], o.count[0]];
    o.where ||= {}; o.where.zone ||= "road"; o.where.range ||= [6, 40];
    return el("div", { class: "card" }, el("div", { class: "grid2" }, field(t("Lớp", "Class"), sel(o.label, Object.fromEntries(labels.map((l) => [l, l])), (v) => { o.label = v; })), field(t("Vùng", "Zone"), sel(o.where.zone, ZONES, (v) => { o.where.zone = v; }))),
      el("div", { class: "grid2" }, el("div", { class: "grid2" }, field(t("Ít nhất", "Min"), num(o.count[0], (v) => { o.count[0] = v; }, { min: 1, max: 12 })), field(t("Nhiều nhất", "Max"), num(o.count[1], (v) => { o.count[1] = v; }, { min: 1, max: 12 }))),
        el("div", { class: "grid2" }, field(t("Từ (m)", "From (m)"), num(o.where.range[0], (v) => { o.where.range[0] = v; }, { min: 2, max: 58 })), field(t("Đến (m)", "To (m)"), num(o.where.range[1], (v) => { o.where.range[1] = v; }, { min: 4, max: 60 })))),
      typeof o.heading !== "number" && field(t("Hướng", "Heading"), sel(o.heading || "along", HEAD, (v) => { o.heading = v; })));
  });
  s.frames ||= {}; s.weather ||= { model: "none" };
  const ok = await dialog({ title: t("Sửa thông số cảnh", "Edit scene parameters"), body: [
    rows,
    el("div", { class: "grid3" }, field(t("Số cảnh", "Scenes"), num(s.frames.scenes ?? 30, (v) => { s.frames.scenes = v; }, { min: 1, max: 500 })), field(t("Frame mỗi cảnh", "Frames per scene"), num(s.frames.length ?? 1, (v) => { s.frames.length = v; }, { min: 1, max: 40 })),
      field(t("Thời tiết", "Weather"), sel(s.weather.model || "none", WXN, (v) => { s.weather.model = v; }))),
    el("details", {}, el("summary", { text: t("Bản mô tả đầy đủ (JSON)", "Full spec (JSON)") }), el("pre", { class: "code", text: JSON.stringify(spec, null, 1) }))],
    actions: [{ label: t("Huỷ", "Cancel"), run: (d) => { d.close(); return false; } }, { label: t("Thử lại với thông số này", "Preview with these values"), cls: "primary", value: true }] });
  if (!ok) return;
  for (const o of s.objects || []) { o.count = [Math.min(...o.count), Math.max(...o.count)]; o.where.range = [Math.min(...o.where.range), Math.max(...o.where.range)]; }
  done(s);
}

/* The card that answers a prompt: what the AI understood, what the engine could place, and what to do next. */
function resultCard(host, res, prompt) {
  const spec = res.spec, pv = res.preview, rep = pv?.report, errors = pv?.errors || [];
  chat.spec = spec || chat.spec;
  const card = el("div", { class: "card" });
  if (!spec) return void host.append(el("p", { class: "note", dataset: { kind: "err" }, text: res.problem || t("AI không viết được bản mô tả cho câu lệnh này. Thử nói rõ lớp vật, số lượng và vị trí.", "The AI could not write a spec for this request. Try naming the class, count and position.") }));
  const state = el("div", { class: "stack" });
  const actions = el("div", { class: "row wrap" });
  const rejects = Object.entries(rep?.rejects || {}).sort((a, b) => b[1] - a[1]).slice(0, 4), top = rejects[0]?.[1] || 1;
  card.append(el("h3", { text: spec.name || prompt }), el("ul", { class: "list", style: "gap:2px" }, specLines(spec).map((l) => el("li", { text: l }))));
  if (errors.length) card.append(el("p", { class: "note", dataset: { kind: "err" }, text: errors.join(" ") }));
  else if (rep) {
    const short = rep.scenes < rep.scenes_requested;
    card.append(el("p", { class: "note", dataset: { kind: rep.scenes ? (short ? "warn" : "ok") : "err" }, text:
      t("Thử {r} cảnh: đặt được {s}, tổng {n} vật.", "Previewed {r} scenes: {s} placed, {n} objects in all.", { r: rep.scenes_requested, s: rep.scenes, n: Object.values(rep.objects_placed || {}).reduce((a, b) => a + b, 0) })
      + (short ? " " + t("Thiếu vì: ", "Short because: ") + (rep.dropped?.[0]?.why || rejects.map(([k]) => why(k)).join("; ") || t("dữ liệu không đủ cảnh khớp", "not enough matching scenes")) : "") }));
    if (rejects.length) card.append(el("details", {}, el("summary", { text: t("Vị trí bị loại và lý do", "Rejected spots and reasons") }), el("div", { class: "bars" }, rejects.flatMap(([k, v]) => [el("span", { text: why(k) }), el("i", { style: `inline-size:${Math.max(4, v / top * 100)}%` }), el("span", { class: "num muted", text: fmt(v) })]))));
    for (const n of rep.notes || []) card.append(el("p", { class: "note", text: n }));
  }
  if (res.problem && !res.ok) card.append(el("p", { class: "note", dataset: { kind: "warn" }, text: res.problem }));
  const can = !errors.length && rep?.scenes > 0 && Object.keys(pv.manual || {}).length;
  const total = spec.frames?.scenes ?? 30;
  if (can) actions.append(
    btn({ icon: "scan", label: t("Xem và sửa trong editor", "Review in the editor"), cls: "primary", onclick: () => {
      const r = apply(pv.manual, spec, pv.weather, spec.name || prompt);
      clear(state, el("p", { class: "note", dataset: { kind: "ok" }, text: t("Đã đưa {n} vật vào {f} frame, đang chờ bạn giữ hoặc bỏ.", "Added {n} objects to {f} frames, waiting for you to keep or discard.", { n: r.n, f: r.frames }) + (r.clipped ? t(" Bỏ bớt {c} vật vì frame đã đủ 12.", " Dropped {c}: frame already holds 12.", { c: r.clipped }) : "") }),
        el("button", { type: "button", class: "link", text: t("Khôi phục về trước câu lệnh này", "Restore to before this prompt"), onclick: () => { if (rewindTo(r.mark)) clear(state, el("p", { class: "note", text: t("Đã khôi phục. Làm lại bằng Ctrl+Shift+Z.", "Restored. Redo with Ctrl+Shift+Z.") })); else toast("err", t("Bước này không còn trong lịch sử.", "That step is no longer in the history.")); } }));
    } }),
    btn({ icon: "batch", label: t("Tạo bộ dữ liệu {n} cảnh", "Generate {n} scenes", { n: total }), onclick: () => emit("create-run", { spec }) }));
  actions.append(btn({ icon: "settings", label: t("Sửa thông số", "Edit parameters"), onclick: () => editSpec(spec, async (s2) => {
    const turn = startTurn(t("Thử lại với thông số đã sửa", "Preview with edited values"), true);
    try {
      const pv2 = await api("spec/preview", { dataset: S.dataset, spec: s2, scenes: 3, editor: true, existing: placed() });
      turn.done(); resultCard(turn.body, { spec: s2, preview: pv2, ok: !pv2.errors?.length && pv2.report?.scenes > 0 }, s2.name || prompt);
    } catch (e) { turn.done(); turn.body.append(el("p", { class: "note", dataset: { kind: "err" }, text: e.message })); }
    scroll();
  }) }));
  card.append(actions, state, el("details", {}, el("summary", { text: t("Bản mô tả (JSON)", "Spec (JSON)") }), el("pre", { class: "code", text: JSON.stringify(spec, null, 1) })));
  host.append(card);
}

function startTurn(prompt, system = false) {
  log.querySelector(".empty-ai")?.remove();
  log.append(el("div", { class: "msg user", text: prompt, dataset: system ? { sys: "" } : {} }));
  const steps = el("ul", { class: "steps" }), body = el("div", { class: "msg" }, steps), spin = el("li", {}, el("span", { class: "spin" }), el("span", { text: t("Đang làm…", "Working…") }));
  steps.append(spin); log.append(body); scroll();
  let shown = 0;
  return { body,
    feed(entries) { for (const e of entries.slice(shown)) { if (typeof e === "string") spin.before(el("li", {}, icon("check"), el("span", { text: e }))); else if (e?.think) spin.before(el("li", { class: "think", text: e.think })); } shown = entries.length; scroll(); },
    done() { spin.remove(); } };
}

async function run(prompt) {
  if (chat.busy || !S.dataset) return;
  chat.busy = true; send.setAttribute("aria-busy", "true"); comet(send); tally("ai");
  const here = scope.value === "frame", turn = startTurn(prompt);
  try {
    let st = await api("prompt", { dataset: S.dataset, prompt, existing: placed(), ...(chat.spec ? { spec: chat.spec } : {}) });
    while (st.busy) { turn.feed(st.log || []); await new Promise((ok) => setTimeout(ok, 450)); st = await api("prompt"); }
    turn.feed(st.log || []); turn.done();
    if (st.error) throw new Error(st.error);
    const res = st.result || {};
    if (here && res.spec) await placeHere(turn.body, res.spec, prompt); else resultCard(turn.body, res, prompt);
  } catch (e) {
    turn.done();
    turn.body.append(el("p", { class: "note", dataset: { kind: "err" }, text: e.message }), /khoá|key/i.test(e.message) ? btn({ icon: "settings", label: t("Mở Cài đặt AI", "Open AI settings"), onclick: () => emit("open-settings") }) : null);
  } finally { chat.busy = false; send.removeAttribute("aria-busy"); scroll(); }
}

/* Scope "this frame": use the spec's objects, but place them on the frame that is open. */
async function placeHere(host, spec, prompt) {
  chat.spec = spec;
  const got = [], miss = [];
  const weather = spec.weather?.model && spec.weather.model !== "none" ? { ...S.doc.weather, ...spec.weather } : S.doc.weather;   // the weather apply() is about to set
  for (const o of spec.objects || []) {
    if (o.motion?.type && o.motion.type !== "static") { miss.push(t("{l}: vật di chuyển cần nhiều frame, dùng phạm vi “Cả bộ dữ liệu”", "{l}: a moving object needs several frames; use the “Whole dataset” scope", { l: o.label })); continue; }
    try {
      const r = await api("place", { dataset: S.dataset, scene: S.fid, seed: S.doc.seed, weather, existing: [...picks().map(wire), ...got], object: { ...o, motion: undefined } });
      got.push(...r.picks);
      if (!r.picks.length) miss.push(`${o.label}: ${Object.keys(r.rejects).map(why).join("; ") || t("không có chỗ hợp lệ", "no valid spot")}`);
    } catch (e) { miss.push(`${o.label}: ${e.message}`); }
  }
  const card = el("div", { class: "card" }, el("h3", { text: spec.name || prompt }), el("ul", { class: "list", style: "gap:2px" }, specLines(spec).slice(0, -1).map((l) => el("li", { text: l }))));
  if (got.length) {
    const r = apply({ [S.fid]: got }, spec, spec.weather?.model && spec.weather.model !== "none" ? spec.weather : null, spec.name || prompt);
    card.append(el("p", { class: "note", dataset: { kind: "ok" }, text: t("Đã đặt {n} vật vào frame đang mở, đang chờ bạn giữ hoặc bỏ.", "Placed {n} objects in the open frame, waiting for you to keep or discard.", { n: r.n }) }),
      el("button", { type: "button", class: "link", text: t("Khôi phục về trước câu lệnh này", "Restore to before this prompt"), onclick: () => rewindTo(r.mark) }));
  }
  for (const m of miss) card.append(el("p", { class: "note", dataset: { kind: "warn" }, text: m }));
  if (!got.length && !miss.length) card.append(el("p", { class: "note", text: t("Bản mô tả không có vật nào để đặt.", "The spec has no objects to place.") }));
  host.append(card);
}

function emptyState() {
  const chips = [...scenarios.slice(0, 6).map((s) => s.spec.prompt || s.spec.name), ...S.classes.slice(0, 2).map((c) => t("5 cảnh có thêm 2 {l} ở lề đường", "5 scenes with 2 extra {l} at the roadside", { l: c.label }))].filter(Boolean);
  return el("div", { class: "empty-ai stack" }, el("h2", { class: "sec", text: t("Mô tả cảnh cần dựng", "Describe the scene you need") }),
    el("div", { class: "chips" }, chips.map((c) => el("button", { type: "button", text: c, onclick: () => { input.value = c; input.focus(); } }))));
}

export function renderAI() {
  log = el("div", { class: "chat", "aria-live": "polite" });
  input = el("textarea", { id: "ai-input", rows: 2, maxlength: 2000, placeholder: t("Ví dụ: 20 cảnh trâu bò băng qua đường trong mưa to", "e.g. 20 scenes of buffalo crossing the road in heavy rain") });
  scope = el("select", { "aria-label": t("Phạm vi", "Scope"), title: t("AI dựng trên nhiều cảnh của bộ dữ liệu, hay chỉ đặt vào frame đang mở", "Build across scenes of the dataset, or only place into the open frame") },
    el("option", { value: "dataset", text: t("Cả bộ dữ liệu", "Whole dataset") }), el("option", { value: "frame", text: t("Frame đang mở", "Open frame") }));
  engine = el("button", { type: "button", class: "ghost", style: "font-size:.75rem; min-block-size:1.5rem", title: t("Model đọc câu lệnh: đổi ở Cài đặt", "Model that reads the prompt: change it in Settings"), onclick: () => emit("open-settings") });
  const fresh = btn({ icon: "plus", cls: "ghost icon sm", title: t("Cuộc trò chuyện mới (quên bản mô tả đang sửa)", "New conversation (forget the current spec)"), onclick: () => { chat.spec = null; clear(log, emptyState()); } });
  send = btn({ icon: "x-send", cls: "primary icon", title: t("Gửi (Enter)", "Send (Enter)"), onclick: submit });
  function submit() { const v = input.value.trim(); if (v.length < 3 || chat.busy) return; input.value = ""; run(v); }
  enterSubmits(input, submit);
  const form = el("form", { class: "composer", onsubmit: (e) => { e.preventDefault(); submit(); } }, el("label", { class: "visually-hidden", for: "ai-input", text: t("Câu lệnh", "Prompt") }), input, el("div", { class: "row" }, scope, engine, el("span", { class: "grow" }), fresh, send));
  send.type = "submit";
  const names = { offline: t("Không dùng AI", "No AI (offline)"), ollama: "Ollama", "claude-cli": "Claude Code", "codex-cli": "Codex CLI" };
  const sync = () => { const a = S.settings.ai || {}; clear(engine, el("span", { text: names[a.provider] || a.model || a.provider || "AI" }), icon("chevron")); };
  on("settings", sync); sync();
  on("dataset", async () => { chat.spec = null; clear(log, emptyState()); });
  api("spec/reference").then((r) => { scenarios = r.scenarios || []; if (log.querySelector(".empty-ai")) clear(log, emptyState()); }).catch(() => {});
  clear(log, emptyState());
  return [log, form];
}
export const focusPrompt = () => input?.focus();
