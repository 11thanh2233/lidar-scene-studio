/* boot.js — bản web của Studio: khởi động engine.js (app.py trong Pyodide), nối service worker với engine, rồi mới nạp giao diện
   (script `data-main`). Chạy trước giao diện để mọi yêu cầu /api/... đầu tiên đã có đường đi. */
(() => {
  const me = document.currentScript, main = me.dataset.main;
  const veil = document.createElement("div");
  veil.id = "lss-boot";
  veil.setAttribute("role", "status");
  veil.style.cssText = "position:fixed;inset:0;z-index:9999;display:grid;place-content:center;gap:12px;text-align:center;"
    + "background:var(--color-paper,#0b0f0e);color:var(--color-ink,#e8ece9);font:14px/1.5 var(--font-body,system-ui,sans-serif)";
  veil.innerHTML = '<strong style="font-size:18px">LiDAR Scene Studio</strong><span id="lss-boot-msg">Đang khởi động…</span>'
    + '<small style="opacity:.6">Toàn bộ phép tính chạy ngay trong trình duyệt của bạn.</small>';
  document.documentElement.append(veil);
  const msg = (t) => { document.getElementById("lss-boot-msg").textContent = t; };

  if (!("serviceWorker" in navigator)) return msg("Trình duyệt này không hỗ trợ service worker. Hãy dùng Chrome, Edge hoặc Firefox bản mới.");
  const engine = new Worker("/engine.js");
  const waiting = new Map();
  let seq = 0, up;
  const ready = new Promise((ok, bad) => { up = { ok, bad }; });
  engine.onmessage = ({ data: d }) => {
    if (d.progress) return msg(d.progress + "…");
    if (d.ready) return up.ok();
    if (d.failed) { msg("Không khởi động được: " + d.failed); return up.bad(new Error(d.failed)); }
    waiting.get(d.id)?.(d);
    waiting.delete(d.id);
  };
  navigator.serviceWorker.addEventListener("message", (e) => {
    if (!e.data?.lss) return;
    const port = e.ports[0], id = ++seq;
    waiting.set(id, (r) => port.postMessage(r, [r.body]));
    ready.then(() => engine.postMessage({ id, ...e.data }, e.data.body ? [e.data.body] : []),
      () => port.postMessage({ status: 503, body: new TextEncoder().encode('{"error":"Phần xử lý chưa khởi động được."}').buffer, ctype: "application/json", headers: [] }));
  });

  navigator.serviceWorker.register("/sw.js").then(async () => {
    if (!navigator.serviceWorker.controller)   // lần đầu: chờ service worker nhận trang, nếu không các yêu cầu /api đi thẳng ra mạng
      await new Promise((ok) => navigator.serviceWorker.addEventListener("controllerchange", ok, { once: true }));
    await ready;
    const s = document.createElement("script");
    s.type = "module";
    s.src = main;
    document.body.append(s);
    setTimeout(() => veil.remove(), 300);
  }).catch((e) => msg("Không khởi động được: " + e.message));
})();
