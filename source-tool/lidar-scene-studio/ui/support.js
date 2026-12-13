/* Phần hỗ trợ của bản ứng dụng: thẻ chuyển (tab), nhật ký lỗi, thông tin ứng dụng, bản mới, bảng CVAT, màn chào.
   File này chỉ định nghĩa hàm (trừ bắt lỗi JS); supportInit() chạy ở cuối script chính của app.html,
   lúc đã có $, el, api, store, toast, settings, inApp, openSettings, openCvat, setTheme, startTour. */
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const say = (vi, en) => (LANG === "en" && en ? en : vi);   // chuỗi server trả cả hai bản (error / error_en, stage / stage_en)

/* ---------- thẻ chuyển: role=tab + aria-controls; phím mũi tên; nhớ thẻ đang chọn nếu có key ---------- */
function tabs(list, key, onPick) {
  const shown = () => [...list.querySelectorAll("[role=tab]")].filter((b) => !b.hidden);
  function pick(b, focus) {
    for (const x of list.querySelectorAll("[role=tab]")) {
      const on = x === b;
      x.setAttribute("aria-selected", on); x.tabIndex = on ? 0 : -1;
      document.getElementById(x.getAttribute("aria-controls")).hidden = !on;
    }
    if (focus) b.focus();
    if (key) store.set(key, b.id);
    if (onPick) onPick(b);
  }
  list.addEventListener("click", (e) => { const b = e.target.closest("[role=tab]"); if (b) pick(b); });
  list.addEventListener("keydown", (e) => {
    const bs = shown(), i = bs.indexOf(document.activeElement);
    if (i < 0 || !["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
    e.preventDefault();
    pick(bs[e.key === "Home" ? 0 : e.key === "End" ? bs.length - 1 : (i + (e.key === "ArrowRight" ? 1 : -1) + bs.length) % bs.length], true);
  });
  const restore = () => { const want = key && document.getElementById(store.get(key, "")); pick(want && !want.hidden ? want : shown()[0]); };
  restore();
  return { pick: (id) => pick(document.getElementById(id)), restore, get id() { return list.querySelector("[aria-selected=true]").id; } };
}

/* ---------- lỗi của giao diện (JS) ghi vào cùng nhật ký với lỗi server ---------- */
let uiErrors = 0;
function reportUi(message, detail) {
  if (uiErrors++ > 20) return;   // một lỗi lặp trong vòng lặp không làm đầy nhật ký
  fetch("/api/errors", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ where: "ui " + (location.hash || "#"), message: String(message).slice(0, 2000), detail: String(detail || "").slice(0, 8000) }) })
    .then(() => errBadge()).catch(() => { /* server tắt: không ghi được */ });
}
addEventListener("error", (e) => reportUi(e.message, `${e.filename}:${e.lineno}:${e.colno}\n${(e.error && e.error.stack) || ""}`));
addEventListener("unhandledrejection", (e) => reportUi((e.reason && e.reason.message) || e.reason, e.reason && e.reason.stack));

let faultAt = 0;
function serverFault() {   // server trả 500: đã ghi nhật ký; báo một lần mỗi 10 giây kèm lối tới nhật ký
  errBadge();
  if (Date.now() - faultAt < 10000) return;
  faultAt = Date.now();
  toast([t("Studio gặp lỗi phần mềm và đã ghi lại. "), el("button", { type: "button", className: "ghost", textContent: t("Xem nhật ký lỗi"), onclick: openErrors })], "err");
}

/* ---------- nhật ký lỗi ---------- */
let errRows = [], errLvl = "";
async function errBadge() {
  try { errRows = (await api("errors?limit=500")).errors; } catch { return; }
  const seen = store.get("n3.err.seen", ""), n = errRows.filter((r) => r.level === "error" && r.ts > seen).length;
  $("err-badge").hidden = !n; $("err-badge").textContent = n > 99 ? "99+" : n;
  $("btn-errors").title = n ? t("Nhật ký lỗi: {n} lỗi mới", { n }) : t("Nhật ký lỗi");
}
const errShown = () => { const q = $("err-q").value.trim().toLowerCase(); return errRows.filter((r) => (!errLvl || r.level === errLvl) && (!q || JSON.stringify(r).toLowerCase().includes(q))); };
const errText = (rows) => rows.map((r) => `[${r.ts}] ${r.level.toUpperCase()} ${r.source} ${r.where} (v${r.version})\n${r.message}${r.detail ? "\n" + r.detail : ""}`).join("\n\n");
function renderErrs() {
  const rows = errShown();
  for (const b of $("err-filter").children) {
    b.setAttribute("aria-pressed", b.dataset.lvl === errLvl);
    b.querySelector(".n").textContent = errRows.filter((r) => !b.dataset.lvl || r.level === b.dataset.lvl).length;
  }
  $("err-none").hidden = errRows.length > 0;
  for (const id of ["err-copy", "err-export", "err-send", "err-clear"]) $(id).disabled = !errRows.length;
  $("err-list").replaceChildren(...rows.slice(0, 300).map((r) => el("li", { className: "lvl-" + r.level }, el("details", {},
    el("summary", {}, el("span", { className: "tag", textContent: r.level === "error" ? t("Lỗi phần mềm") : t("Lỗi thao tác") }),
      el("time", { dateTime: r.ts, textContent: r.ts.replace("T", " ") }), el("span", { className: "msg", textContent: r.message })),
    el("p", { className: "muted", textContent: `${r.source}: ${r.where} (v${r.version})` }),
    r.detail ? el("pre", { className: "code", textContent: r.detail }) : null))));
}
async function openErrors() {
  $("err-msg").textContent = ""; await errBadge(); renderErrs(); $("errlog").showModal();
  if (errRows[0]) store.set("n3.err.seen", errRows[0].ts);
  $("err-badge").hidden = true;
}
async function sysText() {
  const i = await api("about").catch(() => ({}));
  const wv = (navigator.userAgent.match(/Edg\/([\d.]+)/) || [])[1];
  return Object.entries({ ...i, docker: i.docker && JSON.stringify(i.docker), webview2: wv || "none", ui_lang: LANG }).map(([k, v]) => `${k}: ${v}`).join("\n");
}
async function copyText(s) {
  try { await navigator.clipboard.writeText(s); return true; } catch { /* WebView cũ: chép qua ô ẩn */ }
  const ta = el("textarea", { value: s }); document.body.append(ta); ta.select();
  const ok = document.execCommand("copy"); ta.remove(); return ok;
}
async function exportErrs() {
  const out = await api("errors/export", { reveal: true, ui: { lang: LANG, ua: navigator.userAgent, view: location.hash } });
  if (!inApp()) { const a = el("a", { href: "/api/errors/file/" + out.name, download: out.name }); document.body.append(a); a.click(); a.remove(); }
  return out;
}
function errSetup() {
  $("btn-errors").addEventListener("click", openErrors);
  $("err-filter").addEventListener("click", (e) => { const b = e.target.closest("[data-lvl]"); if (b) { errLvl = b.dataset.lvl; renderErrs(); } });
  $("err-q").addEventListener("input", renderErrs);
  $("err-copy").addEventListener("click", async () => {
    const rows = errShown();
    const ok = await copyText(`LiDAR Scene Studio error log (${rows.length} entries)\n\n${await sysText()}\n\n${errText(rows)}`);
    $("err-msg").textContent = ok ? t("Đã sao chép {n} dòng (bằng tiếng Anh, kèm thông tin máy). Dán vào tin nhắn gửi nhóm phát triển.", { n: rows.length }) : t("Không sao chép được. Dùng nút Xuất file.");
  });
  $("err-export").addEventListener("click", async () => {
    try { const out = await exportErrs(); $("err-msg").textContent = t("Đã lưu {f}.", { f: out.path }); }
    catch (err) { $("err-msg").textContent = err.message; }
  });
  $("err-send").addEventListener("click", async () => {
    let out; try { out = await exportErrs(); } catch (err) { $("err-msg").textContent = err.message; return; }
    if (!settings.dev_email) {
      $("err-msg").textContent = t("Bản này chưa có email nhận báo lỗi. Đã lưu {f} và mở thư mục chứa nó: gửi file này cho nhóm phát triển (Zalo, Teams hoặc email).", { f: out.name });
      return;
    }
    const top = errText(errRows.filter((r) => r.level === "error").slice(0, 3)).slice(0, 900);
    try {
      await api("errors/mail", { subject: `LiDAR Scene Studio ${settings.version} error report`,
        body: `Please attach the report file: ${out.path}\n\nWhat I was doing:\n\n\n--- latest errors ---\n${top}` });
      $("err-msg").textContent = t("Đã mở thư mới tới nhóm phát triển và thư mục chứa {f}. Thư không tự đính kèm được: kéo file vào thư rồi gửi.", { f: out.name });
    } catch (err) { $("err-msg").textContent = err.message; }
  });
  $("err-clear").addEventListener("click", async () => {
    if (!confirm(t("Xoá toàn bộ nhật ký lỗi? Không lấy lại được."))) return;
    try { await api("errors/clear", {}); errRows = []; renderErrs(); $("err-badge").hidden = true; $("err-msg").textContent = t("Đã xoá nhật ký."); }
    catch (err) { $("err-msg").textContent = err.message; }
  });
}

/* ---------- thông tin ứng dụng: phiên bản, cần cài thêm gì ---------- */
async function openAbout() {
  $("ab-upd-msg").textContent = ""; $("about").showModal();
  $("ab-needs").replaceChildren(el("li", { className: "opt" }, el("progress", { ariaLabel: t("Đang kiểm tra máy") }), el("span", { className: "muted", textContent: t("Đang kiểm tra máy (Docker mất vài giây)…") })));
  let i; try { i = await api("about"); } catch (err) { $("ab-upd-msg").textContent = err.message; return; }
  $("ab-ver").textContent = t("Phiên bản {v}", { v: i.version }) + (i.build === "exe" ? "" : t(" (chạy từ mã nguồn)"));
  const wv = (navigator.userAgent.match(/Edg\/([\d.]+)/) || [])[1], d = i.docker;
  const need = [
    ["ok", t("Không cần cài thêm gói nào"), i.build === "exe" ? t("Python, numpy, scipy, matplotlib đã nằm sẵn trong bản cài.") : t("Chạy từ mã nguồn: Python {p}, numpy {n}, scipy {s}.", { p: i.python, n: i.numpy, s: i.scipy || "–" })],
    [wv || !inApp() ? "ok" : "warn", t("WebView2, khung hiển thị của Windows"), wv ? t("Có sẵn, bản {v}.", { v: wv }) : inApp() ? t("Không đọc được phiên bản.") : t("Đang mở bằng trình duyệt.")],
    [d.running ? "ok" : d.installed ? "warn" : "opt", t("Docker Desktop: chỉ cần cho CVAT trên máy"),
      d.running ? t("Đang chạy.") : d.installed ? t("Đã cài, đang tắt.") : t("Chưa cài. Không cần nếu không dùng CVAT trên máy."), [t("Kiểm tra CVAT"), openCvatPanel]],
    [i.has_key ? "ok" : "opt", t("Khoá Claude API: chỉ cần cho cách Gõ câu lệnh"), i.has_key ? t("Đã có.") : t("Chưa có. Mọi chức năng khác vẫn dùng được."), [t("Mở Cài đặt"), () => openSettings("set-t-ai")]],
    [settings.gh_token ? "ok" : "opt", t("Token GitHub: chỉ cần để kiểm tra bản mới"), settings.gh_token ? t("Đã có.") : t("Chưa có."), [t("Mở Cài đặt"), () => openSettings("set-t-upd")]],
  ];
  const MARK = { ok: () => icon("check"), warn: () => "!", opt: () => "–" };
  $("ab-needs").replaceChildren(...need.map(([st, title, text, act]) => el("li", { className: st },
    el("span", { className: "mark", ariaHidden: "true" }, MARK[st]()), el("div", {}, el("strong", { textContent: title }), el("span", { className: "muted", textContent: text })),
    act && st !== "ok" ? el("button", { type: "button", textContent: act[0], onclick: () => { $("about").close(); act[1](); } }) : null)));
  const info = { ...i, webview2: wv || "–", docker: d.running ? "running" : d.installed ? "installed" : "not installed" };
  $("ab-info").replaceChildren(...Object.entries(info).filter(([k]) => !["app", "has_key"].includes(k)).flatMap(([k, v]) => [el("dt", { textContent: k }), el("dd", { textContent: v ?? "–" })]));
}

/* ---------- bản mới trên GitHub Releases ---------- */
let upd = null;
async function checkUpdate(manual) {
  let u; try { u = await api("update"); } catch (err) { return manual ? err.message : ""; }
  if (u.status === "no_token") return manual ? t("Chưa có token GitHub: dán token ở Cài đặt, mục Cập nhật.") : "";
  if (u.status === "none" || !u.newer) { $("upd-badge").hidden = true; return manual ? t("Đang dùng bản mới nhất ({v}).", { v: u.current }) : ""; }
  upd = u; $("upd-badge").hidden = false; $("btn-about").title = t("Có bản mới {v}", { v: u.latest });
  if (manual) openUpdate();
  else toast([t("Có bản mới {v}. ", { v: u.latest }), el("button", { type: "button", className: "ghost", textContent: t("Xem có gì mới"), onclick: openUpdate })], "info", 15000);
  return t("Có bản mới {v}.", { v: u.latest });
}
const mb = (n) => (n / 1048576).toLocaleString(LOCALE, { maximumFractionDigits: 1 });
function openUpdate() {
  for (const d of document.querySelectorAll("dialog[open]")) d.close();
  $("up-title").textContent = t("Có bản mới: {v}", { v: upd.latest });
  $("up-meta").textContent = t("Bạn đang dùng bản {cur}. Bản {v} phát hành ngày {d}.", { cur: upd.current, v: upd.latest, d: new Date(upd.published).toLocaleDateString(LOCALE) })
    + (upd.asset ? " " + t("File cài {s} MB.", { s: mb(upd.asset.size) }) : " " + t("Bản này chưa có file cài: xem trên GitHub."));
  $("up-notes").textContent = upd.notes || t("Bản này không có ghi chú.");
  $("up-go").hidden = !upd.asset; $("up-go").disabled = false; $("up-prog").hidden = true; $("up-msg").textContent = "";
  $("up-go").replaceChildren(icon("download"), t("Tải và cài"));
  $("update").showModal();
}
async function downloadUpdate() {
  if ($("up-go").dataset.ready) return installUpdate();
  try { await api("update/download", { asset: upd.asset }); } catch (err) { $("up-msg").textContent = err.message; return; }
  $("up-go").disabled = true; $("up-prog").hidden = false;
  let st;
  for (;;) {
    try { st = await api("update/download"); } catch (err) { $("up-msg").textContent = err.message; break; }
    if (st.total) { $("up-bar").max = st.total; $("up-bar").value = st.done; }
    $("up-stage").textContent = t("Đã tải {a} / {b} MB", { a: mb(st.done), b: mb(st.total) });
    if (!st.busy) break;
    await sleep(500);
  }
  $("up-go").disabled = false;
  if (!st || st.error) { $("up-msg").textContent = st ? say(st.error, st.error_en) : ""; return; }
  $("up-go").dataset.ready = "1"; $("up-go").replaceChildren(icon("check"), t("Cài ngay"));
  $("up-msg").textContent = t("Đã tải xong. Bấm Cài ngay: Studio đóng lại, bộ cài chạy, xong thì mở lại Studio.");
}
async function installUpdate() {
  const busyJob = $("job").textContent;
  if (!confirm(busyJob ? t("Đang có lô chạy dở; cài bây giờ thì lô đó dừng. Vẫn cài?") : t("Studio sẽ đóng để bộ cài thay file. Tiếp tục?"))) return;
  let r;
  try { r = await api("update/install", {}); } catch (err) { $("up-msg").textContent = err.message; return; }
  if (r.manual) { $("up-msg").textContent = t("Đã mở file bản mới. macOS: kéo LiDAR Scene Studio vào Applications rồi mở lại. Linux: đóng Studio rồi chạy file AppImage mới."); return; }
  if (inApp()) setTimeout(() => window.pywebview.api.quit(), 800);
  else $("up-msg").textContent = t("Bộ cài đã chạy. Đóng Studio để bộ cài thay file.");
}
function updSetup() {
  $("up-go").addEventListener("click", downloadUpdate);
  $("up-later").addEventListener("click", () => $("update").close());
  $("up-web").addEventListener("click", () => openUrl(upd.url));
  $("ab-upd").addEventListener("click", async () => { $("ab-upd-msg").textContent = t("Đang kiểm tra…"); $("ab-upd-msg").textContent = await checkUpdate(true); });
  $("set-upd-now").addEventListener("click", async () => { $("set-upd-msg").textContent = t("Đang kiểm tra…"); $("set-upd-msg").textContent = await checkUpdate(true); });
}
function openUrl(url) { if (inApp()) window.pywebview.api.open_url(url); else window.open(url, "_blank", "noopener"); }

/* ---------- bảng CVAT: trên máy (Docker) hoặc online ---------- */
let cv = null, cvTabs = null, cvWatch = 0;
async function cvatRefresh() {
  try { cv = await api("cvat/status"); } catch (err) { $("cv-msg").textContent = err.message; return; }
  const L = cv.local, d = L.docker, ins = L.install, has = d.containers.length > 0;
  const docker = d.running || L.reachable;
  steps($("cv-steps"), [
    { title: t("Docker Desktop"), state: docker ? "done" : "now",
      text: docker ? t("Đang chạy.") : d.installed ? t("Đã cài nhưng đang tắt. Bật lên rồi chờ khoảng một phút.") : t("Chưa cài. CVAT trên máy chạy bằng Docker: tải Docker Desktop, cài, khởi động lại máy nếu được hỏi, rồi quay lại đây."),
      actions: docker ? [] : d.installed ? [[t("Bật Docker Desktop"), startDocker, "primary"]]
        : [[t("Tải Docker Desktop"), () => openUrl("https://www.docker.com/products/docker-desktop/"), "primary"], [t("Kiểm tra lại"), cvatRefresh]] },
    { title: t("Cài CVAT"), state: !docker ? "todo" : ins.busy ? "now" : ins.error ? "error" : has || L.reachable ? "done" : "now",
      text: ins.busy ? say(ins.stage, ins.stage_en) : ins.error ? say(ins.error, ins.error_en)
        : has || L.reachable ? t("Đã có CVAT trên máy.") : t("Studio tải CVAT bản mới nhất rồi bật bằng Docker. Lần đầu tải vài GB, mất 10 tới 30 phút."),
      actions: d.running && !has && !L.reachable && !ins.busy ? [[t("Cài CVAT tự động"), installCvat, "primary"]] : [] },
    { title: t("Bật CVAT"), state: L.reachable ? "done" : has && d.running ? "now" : "todo",
      text: L.reachable ? t("CVAT {v} đang chạy ở {u}.", { v: L.version, u: L.url }) : has ? t("CVAT đã cài nhưng đang tắt (hay gặp sau khi khởi động lại máy).") : t("Làm sau khi cài xong."),
      actions: has && d.running && !L.reachable ? [[t("Bật CVAT"), startCvat, "primary"]] : [] },
    { title: t("Đăng nhập"), state: L.user ? "done" : L.reachable ? "now" : "todo",
      text: L.user ? t("Đã đăng nhập là {u}.", { u: L.user }) : t("Mở CVAT trong cửa sổ của Studio rồi đăng nhập (lần đầu bấm Create an account). Studio dùng chung phiên đăng nhập đó."),
      actions: L.user ? [[t("Mở CVAT"), () => openCvat()]] : L.reachable ? [[t("Mở CVAT để đăng nhập"), () => openCvat(), "primary"], [t("Kiểm tra lại"), cvatRefresh]] : [] },
  ]);
  const on = cv.online;
  $("f-cv-online").hidden = !!on.user; $("cv-on-in").hidden = !on.user;
  if (!$("cv-url").value) $("cv-url").value = on.url;
  $("cv-on-who").textContent = t("Đã đăng nhập {url} là {u}.", { url: on.url, u: on.user });
  cvUse(); cvatDot();
  clearTimeout(cvWatch);   // đang cài, hoặc vừa bấm bật: hỏi lại tới khi xong, chỉ khi bảng còn mở
  if ($("cvat").open && (ins.busy || $("cvat").dataset.wait)) cvWatch = setTimeout(cvatRefresh, 4000);
}
function cvUse() {
  if (!cv || !cvTabs) return;
  const here = cvTabs.id === "cv-t-local" ? "local" : "online";
  $("cv-use").replaceChildren(cv.mode === here ? t("Nút Đẩy sang CVAT đang dùng loại này.")
    : el("button", { type: "button", textContent: t("Dùng loại này cho nút Đẩy sang CVAT"), onclick: async () => {
      try { cv = await api("cvat/settings", { mode: here }); settings.cvat_mode = here; cvUse(); cvatDot(); } catch (err) { $("cv-msg").textContent = err.message; } } }));
}
function cvatDot() {
  if (!cv) return;
  const ok = cv.mode === "online" ? !!cv.online.user : cv.local.reachable && !!cv.local.user;
  $("cvat-dot").hidden = false; $("cvat-dot").dataset.state = ok ? "ok" : "warn";
  $("btn-cvat").title = ok ? t("CVAT sẵn sàng ({m})", { m: cv.mode === "online" ? t("online") : t("trên máy") }) : t("CVAT chưa sẵn sàng: bấm để xem cần làm gì");
}
async function cvAct(path, msg, wait) {
  $("cv-msg").textContent = msg;
  try { await api(path, {}); } catch (err) { $("cv-msg").textContent = err.message; return; }
  if (wait) { $("cvat").dataset.wait = "1"; setTimeout(() => delete $("cvat").dataset.wait, wait); }
  cvatRefresh();
}
const startDocker = () => cvAct("cvat/docker", t("Đang bật Docker Desktop… chờ khoảng một phút, bảng tự cập nhật."), 180000);
const startCvat = () => cvAct("cvat/start", t("Đang bật CVAT…"), 60000);
function installCvat() {
  if (confirm(t("Cài CVAT vào thư mục dữ liệu của Studio bằng Docker? Lần đầu tải vài GB, mất 10 tới 30 phút; máy cần mạng.")))
    cvAct("cvat/install", t("Bắt đầu cài CVAT. Có thể đóng bảng này; quay lại để xem tiến độ."));
}
function openCvatPanel() {
  for (const d of document.querySelectorAll("dialog[open]")) d.close();
  $("cv-msg").textContent = ""; $("cvat").showModal();
  if (!cv) $("cv-steps").replaceChildren(el("progress", { className: "spin", ariaLabel: t("Đang kiểm tra") }));
  cvatRefresh();
}
function cvatFail(msgEl, err) {   // đẩy sang CVAT lỗi: chỉ ngay chỗ kiểm tra
  msgEl.replaceChildren(t("Không đẩy được: ") + err.message + " ", el("button", { type: "button", className: "ghost", textContent: t("Kiểm tra CVAT"), onclick: openCvatPanel }));
}
function cvatSetup() {
  $("btn-cvat").addEventListener("click", openCvatPanel);
  $("set-cvat-panel").addEventListener("click", openCvatPanel);
  cvTabs = tabs($("cv-tabs"), null, cvUse);
  if (settings.cvat_mode === "online") cvTabs.pick("cv-t-online");
  $("f-cv-online").addEventListener("submit", async (e) => {
    e.preventDefault(); $("cv-login").disabled = true; $("cv-msg").textContent = t("Đang đăng nhập…");
    try { cv = await api("cvat/login", { url: $("cv-url").value.trim(), username: $("cv-user").value.trim(), password: $("cv-pass").value }); $("cv-pass").value = ""; $("cv-msg").textContent = ""; settings.cvat_mode = "online"; cvatRefresh(); }
    catch (err) { $("cv-msg").textContent = err.message; }
    $("cv-login").disabled = false;
  });
  $("cv-logout").addEventListener("click", async () => { try { cv = await api("cvat/settings", { logout: true }); cvatRefresh(); } catch (err) { $("cv-msg").textContent = err.message; } });
  $("cv-on-open").addEventListener("click", () => openUrl(cv.online.url));
  $("cvat").addEventListener("close", () => clearTimeout(cvWatch));
  api("cvat/status").then((s) => { cv = s; cvatDot(); }).catch(() => { /* bỏ qua */ });
}

/* ---------- màn chào lần đầu: ngôn ngữ, giao diện, rồi hướng dẫn nhanh ---------- */
function welcomeSetup() {
  const done = (tourToo) => { store.set("n3.welcome", "1"); $("welcome").close(); if (tourToo) startTour(); else { store.set("n3.tour", "done"); compsAuto(); } };
  $("wl-" + LANG).checked = true;
  for (const r of document.querySelectorAll("[name=wl-theme]")) r.checked = r.value === store.get("n3.theme", "system");
  $("welcome").addEventListener("change", (e) => {
    if (e.target.name === "wl-lang") setLang(e.target.value);
    if (e.target.name === "wl-theme") setTheme(e.target.value);
  });
  $("wl-skip").addEventListener("click", () => done(false));
  $("wl-tour").addEventListener("click", () => done(true));
  $("welcome").addEventListener("cancel", () => store.set("n3.welcome", "1"));
  if (!store.get("n3.welcome", "")) { $("welcome").showModal(); return true; }
  return false;
}

/* ---------- thành phần bổ sung của P1–P2 (components.py): Blender, asset 3D, kho ảnh mẫu ---------- */
const COMPS = {
  blender: ["Blender 5.3.1", "Dựng vật 3D và ảnh camera (bản chính chủ từ blender.org)"],
  datasets: ["Bộ dữ liệu đầu vào", "7 bộ nuScenes (mini và trainval06) kèm file lidar, ảnh camera của bộ mini và bản đồ; chỉ dùng trong nhóm (CC BY-NC-SA)"],
  assets: ["Asset 3D", "137 mô hình GLB của 22 lớp vật: xe, người, động vật, vật cản"],
  bank: ["Kho ảnh mẫu", "Mask xe cắt từ ảnh nuScenes để ghép ảnh thật; chỉ dùng trong nhóm (CC BY-NC-SA)"],
};
let cp = null, cpTimer = 0, cpWant = new Set();
function cpRender() {
  const busy = Object.values(cp.jobs).some((j) => j.busy);
  $("cp-rows").replaceChildren(...Object.entries(COMPS).map(([k, [name, what]]) => {
    const c = cp[k], j = cp.jobs[k], id = "cp-" + k;
    const box = el("input", { type: "checkbox", id, checked: !c.ok && cpWant.has(k), disabled: c.ok || !c.auto || busy });
    box.addEventListener("change", () => { box.checked ? cpWant.add(k) : cpWant.delete(k); cpRender(); });
    const state = j && j.busy ? [el("progress", { max: j.total || 1, value: j.done, ariaLabel: t("Đang tải {n}", { n: t(name) }) }),
      " " + (j.done < j.total ? t("Đã tải {a} / {b} MB", { a: mb(j.done), b: mb(j.total) }) : say(j.stage, j.stage_en))]
      : j && j.error ? say(j.error, j.error_en)
      : c.ok ? t("Đã có: {p}", { p: c.path }) : c.auto ? t("Chưa có") : t("Chưa có: tự cài từ blender.org");
    return el("tr", {}, el("td", {}, box), el("td", {}, el("label", { htmlFor: id }, el("b", { textContent: t(name) }), el("br"), el("span", { className: "muted", textContent: t(what) }))),
      el("td", { className: "n", textContent: mb(c.size) + " MB" }), el("td", {}, ...[state].flat()));
  }));
  const need = [...cpWant].filter((k) => !cp[k].ok && cp[k].auto);
  $("cp-tok-f").hidden = cp.token || !need.includes("bank");
  $("cp-go").disabled = busy || !need.length;
  $("cp-restart").hidden = busy || !Object.values(cp.jobs).some((j) => j.ok);
  if (!busy && $("cp-restart").hidden === false) $("cp-msg").textContent = t("Đã cài xong. Mở lại app để bật P1–P2 với thành phần mới.");
}
async function cpLoad() {
  clearTimeout(cpTimer);
  try { cp = await api("components"); } catch (err) { $("cp-msg").textContent = err.message; return; }
  cpRender();
  if ($("comps").open && Object.values(cp.jobs).some((j) => j.busy)) cpTimer = setTimeout(cpLoad, 700);
}
function openComps(want) {
  cpWant = new Set(want || ["datasets", "blender", "assets", "bank"]);
  for (const d of document.querySelectorAll("dialog[open]")) d.close();
  $("cp-msg").textContent = ""; $("comps").showModal(); cpLoad();
}
function compsSetup() {
  if (!settings.p1p2) return;   // chỉ bản cài (desktop.py) mới có P1–P2
  $("set-comps").addEventListener("click", () => openComps());
  $("comps").addEventListener("close", () => clearTimeout(cpTimer));
  $("cp-tok-save").addEventListener("click", async () => {
    try { await api("settings", { gh_token: $("cp-tok").value.trim() }); $("cp-tok").value = ""; settings.gh_token = true; cpLoad(); }
    catch (err) { $("cp-msg").textContent = err.message; }
  });
  $("cp-go").addEventListener("click", async () => {
    $("cp-msg").textContent = "";
    for (const k of cpWant) if (!cp[k].ok && cp[k].auto) {
      try { await api("components/" + k, {}); } catch (err) { $("cp-msg").textContent = err.message; break; }
    }
    cpLoad();
  });
  $("cp-restart").addEventListener("click", () => { if (inApp()) window.pywebview.api.restart(); else $("cp-msg").textContent = t("Đóng rồi mở lại app."); });
}
function compsAuto() {   // lần mở đầu sau khi cài: mở bảng tải với các mục đã tích trong bộ cài
  const want = settings.install_components.join();   // cài lại với lựa chọn khác thì hỏi lại
  if (!settings.p1p2 || !want || store.get("n3.comps", "") === want) return;
  store.set("n3.comps", want); openComps(settings.install_components);
}

/* ---------- chú giải gập được ---------- */
function legendSet(open) {
  $("legend").classList.toggle("folded", !open);
  $("legend-x").setAttribute("aria-expanded", open); $("legend-x").textContent = open ? t("Ẩn chú giải") : t("Chú giải");
  store.set("n3.legend", open ? "1" : "0");
}

async function supportInit() {
  if (!store.get("n3.lang", "") && settings.install_lang && settings.install_lang !== LANG) return setLang(settings.install_lang);   // lần mở đầu: theo ngôn ngữ chọn lúc cài
  $("legend-x").addEventListener("click", () => legendSet($("legend").classList.contains("folded")));
  legendSet(store.get("n3.legend", "1") === "1");
  $("btn-about").addEventListener("click", openAbout);
  $("offline-retry").addEventListener("click", () => location.reload());
  errSetup(); updSetup(); cvatSetup(); compsSetup();
  const seen = store.get("n3.version", "");   // vừa cài đè bản mới: cảm ơn một lần
  if (seen && seen !== settings.version) toast(t("Đã lên bản {v}. Cảm ơn bạn đã tiếp tục dùng LiDAR Scene Studio!", { v: settings.version }), "thanks", 8000);
  store.set("n3.version", settings.version);
  errBadge();
  if (!welcomeSetup()) { if (store.get("n3.tour", "") !== "done") startTour(); else compsAuto(); }
  if (settings.update_check && settings.gh_token) checkUpdate(false);
}
