/* Ngôn ngữ giao diện. Tiếng Việt là gốc: chữ viết thẳng trong app.html và trong code. Tiếng Anh tra bảng EN (ui/i18n-en.js)
   theo đúng câu tiếng Việt. Câu có biến: t("Đã xong {n} bước", { n }). Câu cố định gán thẳng vào trang thì MutationObserver tự dịch.
   Phần tử có data-en: thay cả nội dung bằng bản tiếng Anh (đoạn có thẻ con như <code>). Đổi ngôn ngữ: setLang("en") rồi trang tải lại. */
const LANG = (() => { try { return localStorage.getItem("n3.lang"); } catch { return null; } })() === "en" ? "en" : "vi";
const LOCALE = LANG === "en" ? "en-US" : "vi";
const ATTRS = ["title", "aria-label", "placeholder", "alt"];

function en(vi) {   // bản tiếng Anh của một câu, hoặc null; EN_RX cho câu có số, tên ghép sẵn (regex có ^…$)
  if (EN[vi] != null) return EN[vi];
  for (const [rx, out] of EN_RX) if (rx.test(vi)) return vi.replace(rx, out);
  return null;
}
function t(vi, vars) {
  const s = (LANG === "en" && en(vi)) || vi;
  return vars ? s.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? vars[k] : m)) : s;
}
function setLang(l) {   // báo cả server: trang chờ lúc mở app (desktop.py) dùng ngôn ngữ này
  try { localStorage.setItem("n3.lang", l); } catch { /* bỏ qua */ }
  fetch("/api/settings", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ lang: l }) }).catch(() => {}).finally(() => location.reload());
}

function translateDom(root) {
  if (LANG !== "en") return;
  const text = (n) => { const k = n.data.trim(), s = k && en(k); if (s && s !== k) n.data = n.data.replace(k, s); };   // chỉ ghi khi chữ đổi: ghi lại y nguyên vẫn sinh mutation, observer chạy mãi
  const attrs = (e) => { for (const a of ATTRS) { const v = e.getAttribute(a), s = v && en(v.trim()); if (s && s !== v.trim()) e.setAttribute(a, s); } };
  const RAW = "textarea, pre, [data-raw], script, style";
  if (root.nodeType === Node.TEXT_NODE) return root.parentElement && !root.parentElement.closest(RAW) && text(root);
  if (root.nodeType !== Node.ELEMENT_NODE || root.closest(RAW)) return;
  for (const e of [root, ...root.querySelectorAll("[data-en]")]) if (e.dataset.en != null) { e.innerHTML = e.dataset.en; delete e.dataset.en; }
  const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, { acceptNode: (n) => n.parentElement.closest(RAW) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT });
  while (walk.nextNode()) text(walk.currentNode);
  for (const e of [root, ...root.querySelectorAll("*")]) attrs(e);
}

if (LANG === "en") {
  document.documentElement.lang = "en";
  translateDom(document.body);
  new MutationObserver((list) => {
    for (const m of list) {
      if (m.type === "attributes") { const v = m.target.getAttribute(m.attributeName), s = v && en(v.trim()); if (s && s !== v.trim()) m.target.setAttribute(m.attributeName, s); }
      else if (m.type === "characterData") translateDom(m.target);
      else for (const n of m.addedNodes) translateDom(n);
    }
  }).observe(document.body, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS });
}
