/* sw.js — chuyển mọi yêu cầu /api/... của trang (fetch, <img>, link tải file) sang trang đang mở; trang chuyển tiếp cho engine.js
   (app.py chạy trong Pyodide). Không có máy chủ: thiếu service worker thì giao diện không gọi được phần xử lý. */
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

self.addEventListener("fetch", (e) => {
  const u = new URL(e.request.url);
  if (u.origin === location.origin && u.pathname.startsWith("/api/")) e.respondWith(relay(e, u));
  else if (u.origin === location.origin && u.pathname === "/classic") e.respondWith(fetch("/classic.html").then((r) => new Response(r.body, r)));   // giao diện cũ (build.sh dựng từ app.html, kèm boot.js); bọc lại vì Cloudflare chuyển hướng .html, trang không nhận phản hồi đã chuyển hướng
});

async function relay(e, u) {
  const client = (await self.clients.get(e.clientId)) || (await self.clients.matchAll({ type: "window" }))[0];
  if (!client) return new Response('{"error":"Trang đã đóng."}', { status: 503, headers: { "Content-Type": "application/json" } });
  const body = e.request.method === "POST" ? await e.request.arrayBuffer() : null;
  const ch = new MessageChannel();
  const reply = new Promise((resolve) => { ch.port1.onmessage = (m) => resolve(m.data); });
  client.postMessage({ lss: 1, method: e.request.method, path: u.pathname + u.search, body, lang: e.request.headers.get("X-Lang") || "vi" }, [ch.port2]);
  const r = await reply;
  return new Response(r.body, { status: r.status, headers: [["Content-Type", r.ctype], ["Cache-Control", "no-store"], ...r.headers] });
}
