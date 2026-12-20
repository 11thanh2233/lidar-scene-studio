/* store.js: the one document every panel edits, human or AI.
   doc.frames = { frameId: [placement] }; a placement is what the engine calls a "pick":
   { id, x, y, yaw, label, donor?, free?, pose?, size?, track?, contra?, author: "human" | "ai", pending? }.
   Every change goes through commit(), so undo/redo covers manual edits and AI edits alike (one prompt = one step). */
import { LANG, store, t, toast, say } from "./ui.js";
import { arm, rewind, whoosh, tally } from "./fun.js";

const listeners = {};
export const on = (name, fn) => { (listeners[name] ||= []).push(fn); };
export const emit = (name, arg) => { for (const fn of listeners[name] || []) fn(arg); };

export const WEATHER0 = { model: "none", v: 50, rate: 25, p: 0.3, wet: 1, spray: 0, rings: 2, sector: 30, ghosts: 300, snow: 2 };
const blank = (dataset) => ({ name: "", title: "", dataset, frames: {}, weather: { ...WEATHER0 }, seed: 42, spec: null, source_run: "" });

export const S = {
  datasets: [], dataset: "", frames: [], groups: [], flip: false, sequence: false, meshes: [], classes: [],
  mode: "compose", doc: blank(""), fid: "", sel: null, tool: "select", label: "", place: { free: false, pose: "" },
  result: null, computing: false, hist: [], redo: [], dirty: false, saved: "",
  view: { top: false, compare: false, zones: false, cams: store.get("studio.cams", "0") === "1", rays: false, rayMove: false, raySpeed: 14 },
  job: { id: null }, runs: [], settings: {}, p1p2: "", glb: {},   // p1p2: version of the P1–P2 wrapper when the Studio runs under it; glb: { label: [usable GLB asset names] }
};

/* ---- server */
export class ApiError extends Error { constructor(msg, status = 0) { super(msg); this.status = status; } }
export async function api(path, body, low = false) {   // low: a background request that must not compete with what the user is waiting for
  let r;
  try {
    r = await fetch("/api/" + path, { ...(low ? { priority: "low" } : {}), method: body === undefined ? "GET" : "POST", headers: { "X-Lang": LANG, ...(body === undefined ? {} : { "Content-Type": "application/json" }) }, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new ApiError(t("Mất kết nối tới phần xử lý của Studio.", "Lost connection to the Studio engine."));
  }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new ApiError(data.error || `HTTP ${r.status}`, r.status);
  return data;
}
/* A 500 is a bug the server already logged: the toast leads to the error log (main.js listens for "open-errors"). */
export const fail = (e) => {
  if (!(e instanceof ApiError)) console.error(e);
  toast("err", e.message || String(e), e.status >= 500 ? { action: { label: t("Xem nhật ký lỗi", "Open the error log"), run: () => emit("open-errors") } } : {});
  if (e.status >= 500) emit("errors-changed");
};

/* ---- document */
let seq = 0;
export const newId = () => `p${Date.now().toString(36)}${(seq++).toString(36)}`;
export const picks = (fid = S.fid) => S.doc.frames[fid] || [];
export const selected = () => picks().find((p) => p.id === S.sel) || null;
export const frameOf = (fid) => S.frames.find((f) => f.id === fid);
const snap = () => JSON.stringify({ frames: S.doc.frames, weather: S.doc.weather, seed: S.doc.seed, spec: S.doc.spec });

/* Change the document. label is what Undo will say; fn mutates S.doc. */
export function commit(label, fn) {
  const before = snap(); arm();
  fn(S.doc);
  for (const [fid, list] of Object.entries(S.doc.frames)) if (!list.length) delete S.doc.frames[fid];
  if (snap() === before) return;
  S.hist.push({ label, state: before });
  if (S.hist.length > 200) S.hist.shift();
  S.redo = [];
  changed();
}
function restore(state) {
  const s = JSON.parse(state);
  Object.assign(S.doc, { frames: s.frames, weather: s.weather, seed: s.seed, spec: s.spec });
  if (S.sel && !picks().some((p) => p.id === S.sel)) S.sel = null;
  changed();
}
export function undo(redo = false) {
  const from = redo ? S.redo : S.hist, to = redo ? S.hist : S.redo, step = from.pop();
  if (!step) return say(redo ? t("Không còn gì để làm lại.", "Nothing to redo.") : t("Không còn gì để hoàn tác.", "Nothing to undo."));
  to.push({ label: step.label, state: snap() });
  restore(step.state); arm(); rewind(redo); if (!redo) tally("undo");
  say((redo ? t("Làm lại: ", "Redo: ") : t("Hoàn tác: ", "Undo: ")) + step.label);
}
/* Roll the document back to just before a given history entry (used by "restore to before this prompt"). */
export function rewindTo(mark) {
  const i = S.hist.findIndex((h) => h.mark === mark);
  if (i < 0) return false;
  const cut = S.hist.splice(i);
  S.redo.push({ label: cut[0].label, state: snap() });
  restore(cut[0].state);
  return true;
}
export const markLast = (mark) => { if (S.hist.length) S.hist[S.hist.length - 1].mark = mark; };

function changed() {
  S.dirty = true;
  emit("doc");
  scheduleCompute();
  scheduleSave();
}

/* ---- placements */
/* A 3D model that is a variant of a class (zombie_dog of dog) shows under that class; the box is labelled with it too. */
export const classOf = (l) => S.meshClass?.[l] || l;
/* Each 3D-model object gets its own size (±15 %), kept in the document so it stays the same when moved or undone. */
export const sized = (p) => (S.meshes.includes(p.label) && p.scale == null ? { ...p, scale: Math.round((0.85 + Math.random() * 0.3) * 100) / 100 } : p);
export function addPick(p, fid = S.fid) {
  const pick = sized({ id: newId(), yaw: null, author: "human", ...p });
  commit(t("đặt {l}", "place {l}", { l: pick.label }), (d) => { (d.frames[fid] ||= []).push(pick); });
  if (fid === S.fid) select(pick.id);
  return pick;
}
export function patchPick(id, patch, label) {
  commit(label || t("sửa vật", "edit object"), () => { const p = picks().find((q) => q.id === id); if (p) Object.assign(p, patch, p.author === "ai" && !("pending" in patch) ? { edited: true } : {}); });
}
export function removePicks(ids, label) {
  const set = new Set(ids);
  commit(label || t("xoá {n} vật", "delete {n} object(s)", { n: set.size }), (d) => { for (const fid of Object.keys(d.frames)) d.frames[fid] = d.frames[fid].filter((p) => !set.has(p.id)); });
  if (set.has(S.sel)) select(null);
}
export const pendingAll = () => Object.entries(S.doc.frames).flatMap(([fid, list]) => list.filter((p) => p.pending).map((p) => ({ fid, p })));
export function resolvePending(keep, ids = null) {
  const hit = (p) => p.pending && (!ids || ids.includes(p.id));
  commit(keep ? t("giữ đề xuất của AI", "keep AI proposal") : t("bỏ đề xuất của AI", "discard AI proposal"), (d) => {
    for (const fid of Object.keys(d.frames)) d.frames[fid] = keep ? d.frames[fid].map((p) => { if (hit(p)) delete p.pending; return p; }) : d.frames[fid].filter((p) => !hit(p));
  });
}
export function select(id) {
  if (S.sel === id) return;
  S.sel = id;
  emit("select");
}

/* ---- compute: the engine decides where each object really lands, so every change asks it again */
let computeT = 0, ticket = 0;
export const scheduleCompute = (ms = 140) => { clearTimeout(computeT); computeT = setTimeout(compute, ms); };
const wxQuery = (w) => Object.entries(w).map(([k, v]) => `${k === "model" ? "weather" : k}=${encodeURIComponent(v)}`).join("&");
/* The exact query of the frame on screen: the camera images ask for the same scene. */
export function playQuery(fid = S.fid, list = picks(fid)) {   // list = []: the frame alone, which the engine answers in a fraction of the time
  const wx = S.doc.weather;
  return `dataset=${encodeURIComponent(S.dataset)}&scene=${encodeURIComponent(fid)}&mode=${list.length ? "manual" : "none"}`
    + (list.length ? `&picks=${encodeURIComponent(JSON.stringify(list.map(wire)))}` : "") + `&seed=${S.doc.seed}&${wxQuery(wx)}`
    + (S.p1p2 ? "&p2_lidar=studio" : "");   // under P1–P2 too, the point cloud comes from the Studio engine (what a batch exports); P1–P2 only composites the photos
}
export const wire = (p) => {
  const { id, author, pending, edited, ...rest } = p;
  return rest;
};
/* Results by query. A query names the frame, its placements, the seed and the weather, and the engine gives the same answer for the same
   query, so going back to a frame (or undo, redo) shows at once instead of asking the server again. Each entry is { p: promise, v: value once loaded }. */
const cache = new Map(), CACHE_MAX = 64;   // about 1 MB each; more than the longest scene (41 frames), or a looping playback evicts each frame just before it comes round again
const ask = (query, low) => api("play?" + query, undefined, low).then((r) => {
  const mm = (b64) => Float32Array.from(new Int16Array(bytes(b64).buffer), (v) => v / 1000);   // true z of each point, sent in millimetres
  const { after, before, zones, z, ...rest } = r;
  return { ...rest, points: decode(after), points0: decode(before), zonesGrid: bytes(zones), z: z ? z.map(mm) : null };
});
function load(query, low = false, first = null) {   // first: an answer already in hand for this query
  let e = cache.get(query);
  if (e) { cache.delete(query); cache.set(query, e); return e.p; }   // most recently used last
  e = { v: first };
  e.p = first ? Promise.resolve(first) : ask(query, low).then((v) => (e.v = v));
  e.p.catch(() => { if (cache.get(query) === e) cache.delete(query); });   // a failed request must be asked again
  cache.set(query, e);
  if (cache.size > CACHE_MAX) cache.delete(cache.keys().next().value);
  return e.p;
}
/* Playback: fill the cache with these frames in order, one request at a time (the server computes one at a time); a new call drops the old list. */
let filling = 0;
export async function preload(fids) { const my = ++filling; for (const fid of fids) { if (my !== filling) return; await load(playQuery(fid), true).catch(() => {}); } }
export const loaded = (fid) => !!cache.get(playQuery(fid))?.v;
export const forget = (query) => cache.delete(query);   // the server no longer has what this result points to (P1–P2 keeps only a few camera snapshots)

/* Load the next frame in the direction of travel while the user looks at this one.
   ponytail: the server computes one request at a time, so an edit made during a prefetch waits for it (up to about 5 s with GLB models); cancel support on the server would remove that. */
let ahead = 0, travel = 1;
function prefetch() {
  clearTimeout(ahead);
  ahead = setTimeout(() => {
    const fr = frameOf(S.fid); if (!fr || S.computing || S.mode !== "compose") return;
    const same = S.frames.filter((f) => f.group === fr.group), next = same[same.findIndex((f) => f.id === S.fid) + travel];
    if (next) load(playQuery(next.id, []), true).then(() => load(playQuery(next.id), true)).catch(() => {});   // the bare frame first, so arriving early still shows something
  }, 300);
}

export async function compute() {
  if (!S.fid || S.mode !== "compose") return;
  const my = ++ticket, fid = S.fid, list = picks(fid), query = playQuery(fid);
  const ids = list.map((p) => p.id), sent = Object.fromEntries(list.map((p) => [p.id, { x: p.x, y: p.y, yaw: p.yaw, label: p.label }]));
  const show = (r) => { S.result = { fid, ids, sent, query, ...r }; emit("result"); prefetch(); };
  const hit = cache.get(query)?.v;
  if (hit) {   // no await on this path: the new scene replaces the old one in the same task, with no blank frame in between
    load(query);
    if (S.computing) { S.computing = false; emit("computing"); }
    return show(hit);
  }
  S.computing = true; emit("computing");
  try {
    if (list.length && S.result?.fid !== fid) {   // arriving at a frame with placements: show the frame itself now, the objects land when the engine is done
      const q0 = playQuery(fid, []), raw = cache.get(q0)?.v || await load(q0);   // no await when cached: on screen in the same task
      if (my !== ticket) return;
      S.result = { fid, ids: [], sent: {}, query: q0, partial: true, ...raw }; emit("result");
    }
    const r = await load(query);
    if (my === ticket) show(r);
  } catch (e) {
    if (my === ticket) fail(e);
  } finally {
    if (my === ticket) { S.computing = false; emit("computing"); }
  }
}
export const bytes = (b64) => Uint8Array.from(atob(b64 || ""), (c) => c.charCodeAt(0));
export const decode = (b64) => new Float32Array(bytes(b64).buffer);   // [x, y, height above ground, owner]

/* Per placement: what the engine did with it, keyed by placement id: { box, why, asset, dx, dy, stale }.
   The result on screen may be one edit behind; dx/dy say how far the placement has moved since, so the box can follow at once. */
export function outcome(fid = S.fid) {
  const out = {}, r = S.result;
  if (!r || r.fid !== fid) return out;
  for (const p of picks(fid)) {
    const i = r.ids.indexOf(p.id);
    if (i < 0) continue;
    const log = (r.picks || [])[i] || {}, s = r.sent[p.id];
    out[p.id] = { box: r.boxes.find((b) => b.syn && b.pick === i) || null, why: Object.keys(log.why || {}), asset: log.asset,
      dx: p.x - s.x, dy: p.y - s.y, stale: p.x !== s.x || p.y !== s.y || p.yaw !== s.yaw || p.label !== s.label };
  }
  return out;
}

/* ---- navigation */
export async function openDataset(name) {
  S.dataset = name; store.set("n3.dataset", name); cache.clear();
  const r = await api("frames?dataset=" + encodeURIComponent(name));
  S.flip = r.flip; S.sequence = r.sequence; S.meshes = r.meshes; S.meshClass = r.mesh_class || {};
  const seen = {};
  S.frames = r.frames.map((f) => {
    const parts = f.name.split(" · "), group = parts[0];
    seen[group] = (seen[group] || 0) + 1;
    return { id: f.id, group, index: seen[group], labels: parseInt(parts[2]) || 0 };
  });
  S.groups = Object.entries(seen).map(([name, n]) => ({ name, n }));
  S.classes = (S.datasets.find((d) => d.name === name)?.classes || []).map(([label, count]) => ({ label, count }));
  S.glb = {};
  if (S.p1p2) {   // the GLB models P1–P2 can composite into the photos, by class
    const cat = await api("p1p2/manual-catalog?dataset=" + encodeURIComponent(name)).catch(() => ({}));
    for (const [label, assets] of Object.entries(cat)) {
      const ok = Object.entries(assets).filter(([, a]) => a.status === "SYNC_REVIEW_AVAILABLE" || a.status === "REVIEW_ONLY").map(([n]) => n);
      if (ok.length) S.glb[label] = ok;
    }
  }
  if (!S.label || ![...S.classes.map((c) => c.label), ...S.meshes].includes(S.label)) S.label = S.classes.find((c) => c.label === "car")?.label || S.classes[0]?.label || S.meshes[0] || "";
  emit("dataset"); tally("dataset", name, "set");
}
export function gotoFrame(fid) {
  if (!frameOf(fid) || fid === S.fid) return;
  arm(false);
  travel = S.frames.findIndex((f) => f.id === fid) < S.frames.findIndex((f) => f.id === S.fid) ? -1 : 1;
  S.fid = fid; S.sel = null; store.set("studio.fid." + S.dataset, fid);
  emit("frame"); emit("select");
  clearTimeout(computeT); compute();   // at once, not on a timer: a cached frame is on screen before the next paint
}
export function stepFrame(d) {
  const fr = frameOf(S.fid); if (!fr) return;
  const same = S.frames.filter((f) => f.group === fr.group), i = same.findIndex((f) => f.id === S.fid) + d;
  if (same[i]) { gotoFrame(same[i].id); whoosh(d); tally("frame"); }
}

/* ---- projects: the document on disk, saved a moment after every change */
let saveT = 0;
const slug = (s) => (s.normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/đ/gi, "d").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40)) || "du-an";
function scheduleSave() { clearTimeout(saveT); saveT = setTimeout(save, 900); emit("saved"); }
export async function save() {
  clearTimeout(saveT);
  if (!S.dirty || !S.dataset) return;
  if (!Object.keys(S.doc.frames).length && !S.doc.name) { S.dirty = false; return emit("saved"); }   // nothing placed yet: no file
  if (!S.doc.name) { S.doc.title ||= t("Dự án ", "Project ") + new Date().toLocaleString(LANG === "en" ? "en-GB" : "vi", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }); S.doc.name = slug(S.doc.title) + "-" + Date.now().toString(36).slice(-4); }
  try {
    const r = await api("projects", { ...S.doc, dataset: S.dataset, frames: S.doc.frames });
    S.dirty = false; S.saved = r.saved; store.set("studio.project." + S.dataset, S.doc.name);
  } catch (e) { S.saved = ""; say(e.message, "err"); }
  emit("saved");
}
export function loadDoc(doc) {
  S.doc = { ...blank(S.dataset), ...doc, weather: { ...WEATHER0, ...(doc.weather || {}) }, frames: {} };
  for (const [fid, list] of Object.entries(doc.frames || {})) if (frameOf(fid)) S.doc.frames[fid] = list.map((p) => ({ author: "human", ...p, id: p.id || newId() }));
  S.hist = []; S.redo = []; S.sel = null; S.dirty = false; S.saved = "";
  if (S.doc.name) store.set("studio.project." + S.dataset, S.doc.name);
  emit("doc"); emit("saved"); emit("select");
}
export const newDoc = () => { store.set("studio.project." + S.dataset, ""); loadDoc(blank(S.dataset)); };
window.addEventListener("pagehide", () => { if (S.dirty && S.doc.name) navigator.sendBeacon?.("/api/projects", new Blob([JSON.stringify({ ...S.doc, dataset: S.dataset })], { type: "application/json" })); });
