/* datasets.js: generated datasets (batches). Start one from the open project, from an AI spec or at random, follow it,
   read what was asked versus what was obtained, export, or reopen it in the editor. */
import { S, on, emit, api, fail, save, wire, pendingAll } from "./store.js";
import { el, clear, btn, icon, t, fmt, LANG, dialog, confirmBox, toast, field } from "./ui.js";
import { CODE, why } from "./compose.js";

let page, ctx, cur = "", detail = null;
const WXN = { none: t("trời quang", "clear"), rain: t("mưa", "rain"), fog: t("sương mù", "fog"), snow: t("tuyết", "snow"), naive: t("bỏ điểm đều", "uniform dropout"), sensor: t("lỗi cảm biến", "sensor fault") };
const STATUS = { done: [t("Xong", "Done"), "ok"], running: [t("Đang chạy", "Running"), "warn"], error: [t("Dừng", "Stopped"), "err"] };
const short = (name) => name.replace(/\.json$/, "");
/* "15/15 = 100% (Wilson 95%: 80–100%)" -> ["100%", "15/15 · Wilson 95%: 80–100%"] */
const pct = (txt) => { const m = /^(\S+) = (\S+)(?: \((.*)\))?$/.exec(txt || ""); return m ? [m[2], [m[1], m[3]].filter(Boolean).join(" · ")] : [txt || "–", ""]; };

export async function refreshRuns() {
  try { S.runs = await api("runs"); } catch (e) { fail(e); }
  emit("runs");
  return S.runs;
}

/* ---- start a batch */
export async function createRun({ spec } = {}) {
  if (S.job.id) return toast("err", t("Đang có một lô chạy dở, chờ xong rồi tạo lô mới.", "A batch is already running; wait for it to finish."));
  const kept = Object.fromEntries(Object.entries(S.doc.frames).map(([fid, list]) => [fid, list.filter((p) => !p.pending).map(wire)]).filter(([, l]) => l.length));
  const nFrames = Object.keys(kept).length, nObj = Object.values(kept).reduce((a, l) => a + l.length, 0), waiting = pendingAll().length;
  const fromAI = !!spec;
  spec ||= S.doc.spec;
  const fs = spec?.frames || {}, radio = (v, label, hint, off) => el("label", { class: "check", style: "align-items:flex-start" }, el("input", { type: "radio", name: "src", value: v, disabled: off }), el("span", { class: "stack", style: "gap:0" }, el("b", { text: label }), el("small", { class: "muted", text: hint })));
  const form = el("form", { class: "stack", onsubmit: (e) => e.preventDefault() },
    radio("manual", t("Đúng những gì đang có trong dự án", "Exactly what is in the project"), nFrames ? t("{f} frame, {o} vật, thời tiết: {w}. Kết quả khớp với những gì bạn thấy trong editor.", "{f} frames, {o} objects, weather: {w}. The result matches what you see in the editor.", { f: nFrames, o: nObj, w: WXN[S.doc.weather.model] })
      + (waiting ? t(" {n} đề xuất AI chưa duyệt sẽ không được đưa vào.", " {n} unreviewed AI proposals are left out.", { n: waiting }) : "") : t("Dự án chưa có vật nào được giữ.", "The project has no kept objects yet."), !nFrames),
    radio("spec", t("Nhân rộng theo bản mô tả của AI", "Scale up from the AI spec"), spec ? t("{s} cảnh × {l} frame: máy tự chọn cảnh khớp và tìm chỗ đặt. Sửa tay trong dự án không được mang theo.", "{s} scenes × {l} frame(s): the engine picks matching scenes and finds spots. Hand edits in the project are not carried over.", { s: fs.scenes ?? 30, l: fs.length ?? 1 }) : t("Chưa có bản mô tả. Viết câu lệnh ở khung AI trước.", "No spec yet. Write a prompt in the AI panel first."), !spec),
    radio("random", t("Ngẫu nhiên: máy tự đặt vật", "Random: the engine places the objects"), t("Máy chọn cảnh và chỗ đặt theo luật. Thời tiết ({w}) và hạt giống ({s}) lấy từ dự án.", "The engine picks the scenes and the spots by rule. Weather ({w}) and seed ({s}) come from the project.", { w: WXN[S.doc.weather.model], s: S.doc.seed })));
  const int = (name, value, max) => el("input", { type: "number", name, min: 1, max, value, required: true, inputmode: "numeric" });
  const k = int("k", 3, 6), targets = int("targets", Math.min(30, S.frames.length), S.frames.length);
  const rnd = el("div", { class: "stack", hidden: true },
    el("div", { class: "grid2" }, field(t("Số vật mỗi cảnh", "Objects per scene"), k, t("1 đến 6", "1 to 6")), field(t("Số cảnh", "Scenes"), targets)),
    el("fieldset", { class: "srcs" }, el("legend", { text: t("Chỉ chèn các lớp sau (không chọn lớp nào = mọi lớp)", "Insert only these classes (none ticked = every class)") }),
      el("div", { class: "row wrap" }, S.classes.map((c) => el("label", { class: "check" }, el("input", { type: "checkbox", name: "labels", value: c.label }), c.label)))));
  form.append(rnd);
  form.addEventListener("change", () => { rnd.hidden = form.elements.src.value !== "random"; });   // hidden fields leave the tab order
  const name = el("input", { type: "text", maxlength: 60, required: true, value: (spec?.name || S.doc.title || "").slice(0, 60) });
  form.append(field(t("Tên bộ dữ liệu", "Dataset name"), name));
  const pick = form.querySelector(`input[value=${spec && (fromAI || !nFrames) ? "spec" : "manual"}]`);
  if (pick && !pick.disabled) pick.checked = true;
  else { form.elements.src.value = "random"; rnd.hidden = false; }   // nothing in the project and no spec: random is the only way left
  const ok = await dialog({ title: t("Tạo bộ dữ liệu", "Generate dataset"), body: [form],
    actions: [{ label: t("Huỷ", "Cancel"), run: (d) => { d.close(); return false; } }, { label: t("Bắt đầu", "Start"), cls: "primary", run: () => { if (!form.elements.src.value || !name.reportValidity() || form.elements.src.value === "random" && !(k.reportValidity() && targets.reportValidity())) return false; } }] });
  if (!ok) return;
  const src = form.elements.src.value, w = S.doc.weather;
  try {
    await save();
    const { model, ...rest } = w;
    const base = { dataset: S.dataset, name: name.value.trim() }, wx = { seed: S.doc.seed, weather: model, ...rest };
    const run = await api("runs", src === "spec" ? { ...base, spec } : src === "random" ? { ...base, ...wx, mode: "p1", k: k.valueAsNumber, targets: targets.valueAsNumber, labels: new FormData(form).getAll("labels") } : { ...base, ...wx, manual: kept });
    cur = run.id; detail = null;
    ctx.setMode("datasets"); ctx.watchJob(); refreshRuns();
  } catch (e) { fail(e); }
}

/* ---- page */
function drawList(host) {
  const rows = S.runs;
  if (!rows.length) return clear(host, el("p", { class: "empty", text: t("Chưa có bộ dữ liệu nào.", "No datasets yet.") }));
  clear(host, el("table", { class: "grid" }, el("thead", {}, el("tr", {}, [t("Tên", "Name"), t("Nguồn", "Source"), t("Cảnh", "Scenes"), t("Vật chèn", "Inserted"), t("Hợp lệ E1–E3", "Valid E1–E3"), t("Trạng thái", "Status"), t("Tạo lúc", "Created")].map((h, i) => el("th", { class: i >= 2 && i <= 4 ? "r" : "", scope: "col", text: h })))),
    el("tbody", {}, rows.map((r) => { const s = r.summary || {}, [label, kind] = STATUS[r.status] || [r.status, ""];
      return el("tr", { "aria-selected": String(r.id === cur), tabIndex: 0, onclick: () => show(r.id), onkeydown: (e) => { if (e.key === "Enter") show(r.id); } },
        el("td", {}, el("b", { text: r.name }), r.spec ? el("span", { class: "tag", dataset: { kind: "ai" }, style: "margin-inline-start:6px", text: "AI" }) : null), el("td", { class: "muted", text: short(r.dataset) }),
        el("td", { class: "r", text: s.scenes != null ? fmt(s.scenes) : "–" }), el("td", { class: "r", text: s.objects != null ? fmt(s.objects) : "–" }), el("td", { class: "r", title: s.valid_official_txt || "", text: pct(s.valid_official_txt)[0] }),
        el("td", {}, el("span", { class: "tag", dataset: { kind }, text: r.status === "running" && S.job.id === r.id && S.job.total ? `${label} ${Math.round(S.job.done / S.job.total * 100)}%` : label })), el("td", { class: "muted num", text: r.created }));
    }))));
}
function show(id) { cur = id; detail = null; emit("runs"); api("runs/" + id).then((d) => { if (cur === id) { detail = d; emit("run-detail"); } }).catch(fail); }

function drawDetail(host) {
  const r = detail?.id === cur ? detail : S.runs.find((x) => x.id === cur);
  if (!r) return clear(host, el("p", { class: "empty", text: t("Chọn một bộ dữ liệu để xem báo cáo.", "Select a dataset to see its report.") }));
  const s = r.summary || {}, rep = r.spec_report, p = r.params || {}, out = el("div", { class: "stack" });
  const kids = [el("h2", { text: r.name }), el("p", { class: "muted", text: `${short(r.dataset)} · ${r.created}` + (r.seconds ? ` · ${fmt(r.seconds)} s` : "") + ` · ${t("thời tiết", "weather")}: ${WXN[p.weather?.model] || "–"}` })];
  if (r.prompt) kids.push(el("p", { class: "note", text: "“" + r.prompt + "”" }));
  if (r.status === "running") kids.push(el("p", { class: "note", dataset: { kind: "warn" }, text: S.job.id === r.id ? `${S.job.stage}${S.job.total ? ` · ${S.job.done}/${S.job.total}` : ""}` : t("Đang chạy…", "Running…") }),
    S.job.id === r.id && S.job.total ? el("progress", { max: S.job.total, value: S.job.done, style: "inline-size:100%" }) : null);
  if (r.status === "error") kids.push(el("p", { class: "note", dataset: { kind: "err" }, text: (LANG === "en" && r.error_en) || r.error || "" }));
  if (r.status === "done") {
    kids.push(el("div", { class: "stats" }, [[fmt(s.scenes), t("cảnh", "scenes")], [fmt(s.objects), t("vật chèn", "inserted")], [...pct(s.valid_official_txt), t("hợp lệ E1–E3", "valid E1–E3")], [...pct(s.valid_extended_txt), t("hợp lệ E1–E5", "valid E1–E5")]].map((x) => el("div", {}, el("b", { text: x[0] ?? "–" }), el("span", { text: x.at(-1) }), x.length === 3 && x[1] ? el("span", { text: x[1] }) : null))));
    const codes = Object.entries(s.codes || {}).sort((a, b) => b[1] - a[1]);
    if (codes.length) kids.push(el("h2", { class: "sec", text: t("Lỗi máy chấm bắt được", "Checker findings") }), el("div", { class: "bars" }, codes.flatMap(([k, v]) => [el("span", { text: `${k.split("_")[0]} · ${CODE[k] || k}` }), el("i", { style: `inline-size:${Math.max(4, v / codes[0][1] * 100)}%` }), el("span", { class: "num muted", text: fmt(v) })])));
    else kids.push(el("p", { class: "note", dataset: { kind: "ok" }, text: t("Máy chấm không bắt được lỗi nào.", "The checker found nothing.") }));
  }
  if (rep) {
    const rej = Object.entries(rep.rejects || {}).sort((a, b) => b[1] - a[1]).slice(0, 5);
    kids.push(el("h2", { class: "sec", text: t("Yêu cầu so với kết quả", "Requested versus obtained") }),
      el("p", { class: "note", dataset: { kind: rep.short ? "warn" : "ok" }, text: t("Xin {a} cảnh, được {b} ({f} frame).", "Asked for {a} scenes, got {b} ({f} frames).", { a: rep.scenes_requested, b: rep.scenes, f: rep.frames }) + " " + Object.entries(rep.per_scene || {}).map(([k, v]) => `${k}: ${fmt(v, 2)}/${t("cảnh", "scene")}`).join(", ") }));
    if (rep.short && rep.dropped?.length) kids.push(el("details", {}, el("summary", { class: "muted", text: t("{n} cảnh bị bỏ và lý do", "{n} dropped scenes and why", { n: rep.dropped.length }) }), el("ul", { class: "list", style: "gap:2px; font-size:.75rem" }, rep.dropped.slice(0, 12).map((d) => el("li", { text: `${String(d.frame).slice(0, 8)}… ${d.why}` })))));
    if (rej.length) kids.push(el("div", { class: "bars" }, rej.flatMap(([k, v]) => [el("span", { text: why(k) }), el("i", { style: `inline-size:${Math.max(4, v / rej[0][1] * 100)}%` }), el("span", { class: "num muted", text: fmt(v) })])));
    for (const n of rep.notes || []) kids.push(el("p", { class: "note", text: n }));
  }
  for (const h of detail?.human || []) kids.push(el("p", { class: "note", text: `${t("Người duyệt", "Reviewer")} ${h.reviewer}: ${Object.entries(h).filter(([k, v]) => k !== "reviewer" && typeof v !== "object").map(([k, v]) => `${k} ${v}`).join(" · ")}` }));
  const busy = async (b, fn) => { b.setAttribute("aria-busy", "true"); try { await fn(); } catch (e) { fail(e); } finally { b.removeAttribute("aria-busy"); } };
  const files = (list) => clear(out, list.map((f) => el("a", { href: `/api/runs/${r.id}/file/${f}`, download: "", class: "row" }, icon("download"), f)));
  if (r.status === "done") kids.push(el("div", { class: "row wrap" },
    btn({ icon: "review", label: t("Duyệt", "Review"), cls: "primary", onclick: () => { ctx.setMode("review"); emit("review-run", r.id); } }),
    p.manual && btn({ icon: "scan", label: t("Mở trong editor để sửa", "Open in the editor"), onclick: () => ctx.edit(detail || r) }),
    btn({ icon: "download", label: t("Xuất gói CVAT", "Export CVAT package"), onclick: (e) => busy(e.currentTarget, async () => { const x = await api(`runs/${r.id}/export`, { kind: "cvat" }); toast("ok", x.message); files(x.files); }) }),
    btn({ icon: "download", label: t("Xuất bộ train", "Export training set"), title: t("Định dạng OpenPCDet, bỏ frame máy chấm báo lỗi", "OpenPCDet format, frames the checker rejects are left out"), onclick: (e) => busy(e.currentTarget, async () => { const x = await api(`runs/${r.id}/export`, { kind: "train" }); toast("ok", x.message); files(x.files); }) }),
    btn({ icon: "upload", label: t("Đẩy lên CVAT", "Push to CVAT"), onclick: (e) => busy(e.currentTarget, async () => { const x = await api(`runs/${r.id}/export`, { kind: "cvat_push" }); toast("ok", x.message, x.url ? { action: { label: t("Mở task", "Open task"), run: () => window.open(x.url, "_blank", "noopener") } } : {}); refreshRuns(); }) }),
    btn({ icon: "copy", label: t("Báo cáo", "Report"), onclick: (e) => busy(e.currentTarget, async () => { const x = await api(`runs/${r.id}/export`, { kind: "report" }); if (x.message) toast("ok", x.message); files(x.files || ["REPORT.md"]); }) })));
  if (r.cvat?.url) kids.push(el("a", { href: r.cvat.url, target: "_blank", rel: "noopener", class: "row" }, icon("external"), t("Task CVAT #{n}", "CVAT task #{n}", { n: r.cvat.task })));
  if (detail?.files?.length && r.status === "done") files(detail.files.filter((f) => !f.endsWith(".png")));
  kids.push(out);
  if (r.status !== "running") kids.push(el("div", { class: "row" }, el("span", { class: "grow" }), btn({ icon: "trash", label: t("Xoá bộ này", "Delete"), cls: "danger", onclick: async () => {
    if (!await confirmBox(t("Xoá bộ dữ liệu?", "Delete dataset?"), t("“{n}” cùng point cloud, nhãn, phiếu duyệt và gói xuất của nó sẽ bị xoá khỏi máy. Không hoàn tác được.", "“{n}” with its point clouds, labels, reviews and exports will be removed from this machine. This cannot be undone.", { n: r.name }), t("Xoá", "Delete"), true)) return;
    try { await api(`runs/${r.id}/delete`, {}); cur = ""; detail = null; refreshRuns(); } catch (e) { fail(e); }
  } })));
  clear(host, kids);
}

export function initDatasets(host, context) {
  page = host; ctx = context;
  const list = el("section", {}), side = el("aside", { class: "detail", "aria-live": "polite" });
  clear(page, el("div", { class: "two" }, el("section", { class: "stack" }, el("div", { class: "row" }, el("h1", { style: "font: 600 1.125rem var(--font-display); max-width:none", text: t("Bộ dữ liệu đã tạo", "Generated datasets") }), el("span", { class: "grow" }),
    btn({ icon: "refresh", cls: "ghost icon", title: t("Tải lại", "Refresh"), onclick: refreshRuns }), btn({ icon: "batch", label: t("Tạo bộ dữ liệu", "Generate dataset"), cls: "primary", onclick: () => createRun({}) })), list), side));
  const draw = () => { if (S.mode !== "datasets") return; if (!cur && S.runs[0]) return show(S.runs[0].id); drawList(list); drawDetail(side); };
  for (const ev of ["runs", "run-detail", "job"]) on(ev, draw);
  on("mode", () => { if (S.mode === "datasets") { refreshRuns(); } });
  on("show-run", (id) => show(id));
}
