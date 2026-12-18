/* gate.js — Cloudflare Worker đứng trước bản web của Studio (webstudio/dist).
   - Mật khẩu chung (secret STUDIO_PASSWORD): chưa đăng nhập thì không tải được file nào, kể cả dữ liệu nuScenes (CC BY-NC-SA:
     chỉ nhóm và người chấm). Chưa đặt secret thì đóng hẳn.
   - /ai/v1/...: API kiểu OpenAI chạy bằng Workers AI, để ô AI dùng được mà không cần khoá riêng.
   - PUBLIC=1 (wrangler.public.jsonc): bỏ mật khẩu và /ai, dùng cho đường dẫn công khai.
   - /proxy?u=...: chuyển tiếp yêu cầu tới vài máy chủ cố định (API AI, CVAT online) vì trình duyệt chặn gọi thẳng (CORS). */
const COOKIE = "lss";
const DAYS = 30;
const PROXY_HOSTS = new Set(["api.anthropic.com", "api.openai.com", "generativelanguage.googleapis.com", "app.cvat.ai"]);
const AI_MODELS = ["@cf/meta/llama-3.3-70b-instruct-fp8-fast", "@cf/qwen/qwen2.5-coder-32b-instruct"];

async function token(secret) {
  const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode("lidar-scene-studio"));
  return [...new Uint8Array(sig)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function same(a, b) {   // so sánh không lộ độ dài khớp qua thời gian
  if (a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}

const page = (msg = "") => new Response(`<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>LiDAR Scene Studio</title><style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0b0f0e;color:#e8ece9;font:15px/1.5 system-ui,sans-serif}
form{display:grid;gap:12px;width:min(340px,90vw)}input,button{font:inherit;padding:10px 12px;border-radius:8px;border:1px solid #2c3833;background:#121816;color:inherit}
button{background:#c8f03c;color:#0b0f0e;border:0;font-weight:600;cursor:pointer}small{opacity:.65}.err{color:#ff8a7a}</style>
<form method="post" action="/login"><strong style="font-size:20px">LiDAR Scene Studio</strong>
<small>Bản web dành cho nhóm Labelking và ban giám khảo. Nhập mật khẩu được cung cấp.</small>
<input type="password" name="password" autocomplete="current-password" placeholder="Mật khẩu" required autofocus aria-label="Mật khẩu">
${msg ? `<span class="err" role="alert">${msg}</span>` : ""}<button>Vào Studio</button>
<small>Dữ liệu nuScenes: CC BY-NC-SA 4.0, chỉ dùng phi thương mại.</small></form></html>`,
  { status: msg ? 401 : 200, headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" } });

async function ai(req, env, path) {
  if (path === "/ai/v1/models") return Response.json({ object: "list", data: AI_MODELS.map((id) => ({ id, object: "model" })) });
  if (path !== "/ai/v1/chat/completions" || req.method !== "POST") return new Response("not found", { status: 404 });
  const b = await req.json();
  const model = AI_MODELS.includes(b.model) ? b.model : AI_MODELS[0];
  const r = await env.AI.run(model, { messages: b.messages, max_tokens: Math.min(b.max_tokens || b.max_completion_tokens || 4096, 4096) });
  const text = typeof r.response === "string" ? r.response : JSON.stringify(r.response ?? "");
  return Response.json({ id: "lss", object: "chat.completion", model, choices: [{ index: 0, finish_reason: "stop", message: { role: "assistant", content: text } }] });
}

async function proxy(req, url) {
  let to;
  try { to = new URL(url.searchParams.get("u") || ""); } catch { return new Response("bad url", { status: 400 }); }
  if (to.protocol !== "https:" || !PROXY_HOSTS.has(to.hostname)) return new Response("host not allowed", { status: 403 });
  const headers = new Headers(req.headers);
  for (const h of ["cookie", "host", "origin", "referer"]) headers.delete(h);
  for (const h of [...headers.keys()]) if (h.startsWith("cf-") || h.startsWith("x-forwarded")) headers.delete(h);
  const r = await fetch(to, { method: req.method, headers, body: ["GET", "HEAD"].includes(req.method) ? undefined : await req.arrayBuffer() });
  return new Response(r.body, { status: r.status, headers: { "Content-Type": r.headers.get("Content-Type") || "application/octet-stream" } });
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    if (env.PUBLIC) {   // bản công khai (wrangler.public.jsonc): không mật khẩu, không Workers AI (khỏi tốn hạn mức), vẫn có /proxy cho khoá riêng
      if (url.pathname === "/proxy") return proxy(req, url);
      return url.pathname.startsWith("/ai/") ? new Response("not found", { status: 404 }) : env.ASSETS.fetch(req);
    }
    if (!env.STUDIO_PASSWORD) return new Response("Studio chưa đặt mật khẩu (secret STUDIO_PASSWORD).", { status: 503 });
    const good = await token(env.STUDIO_PASSWORD);
    if (url.pathname === "/login" && req.method === "POST") {
      const pw = String((await req.formData()).get("password") || "");
      if (!same(await token(pw), good)) return page("Sai mật khẩu.");
      return new Response(null, { status: 303, headers: { Location: "/", "Set-Cookie": `${COOKIE}=${good}; Path=/; Max-Age=${DAYS * 86400}; HttpOnly; Secure; SameSite=Lax` } });
    }
    const have = (req.headers.get("Cookie") || "").split(/;\s*/).find((c) => c.startsWith(COOKIE + "="))?.slice(COOKIE.length + 1) || "";
    if (!same(have, good)) return url.pathname === "/" || url.pathname.endsWith(".html") ? page() : new Response("Cần đăng nhập.", { status: 401 });
    if (url.pathname.startsWith("/ai/")) return ai(req, env, url.pathname);
    if (url.pathname === "/proxy") return proxy(req, url);
    return env.ASSETS.fetch(req);
  },
};
