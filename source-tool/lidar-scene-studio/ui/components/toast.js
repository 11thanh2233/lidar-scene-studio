/* toast: thông báo ngắn ở góc dưới phải. Thường tự tắt sau 5 giây (dừng khi rê chuột vào); lỗi ở lại tới khi bấm đóng.
   Tự viết: component toast của 21st.dev bị khoá ở gói miễn phí. Cũng định nghĩa icon(tên) dùng chung cho các component khác. */
(() => {
  const NS = "http://www.w3.org/2000/svg";
  window.icon = (name) => {
    const s = document.createElementNS(NS, "svg"), u = document.createElementNS(NS, "use");
    s.setAttribute("class", "i"); s.setAttribute("aria-hidden", "true");
    u.setAttribute("href", "ui/brand/icons.svg#i-" + name); s.append(u);
    return s;
  };
  let box = null;
  /* kind: "info" | "ok" | "err" | "thanks" (dấu của logo); msg: chuỗi, node, hoặc mảng các thứ đó */
  window.toast = (msg, kind = "info", ms) => {
    if (!box) {
      box = Object.assign(document.createElement("div"), { className: "toasts" });
      box.setAttribute("role", "status"); box.setAttribute("aria-live", "polite");
      document.body.append(box);
    }
    const t = Object.assign(document.createElement("div"), { className: "toast" });
    t.dataset.kind = kind;
    const p = document.createElement("p"); p.append(...[].concat(msg));
    const x = Object.assign(document.createElement("button"), { type: "button" });
    x.setAttribute("aria-label", "Đóng thông báo"); x.append(icon("x"));
    t.append(icon({ ok: "check", err: "alert", thanks: "mark" }[kind] || "info"), p, x);
    const close = () => { t.dataset.leaving = ""; setTimeout(() => t.remove(), 230); };
    x.addEventListener("click", close);
    box.append(t);
    while (box.children.length > 4) box.firstElementChild.remove();
    const wait = ms ?? (kind === "err" ? 0 : 5000);
    if (wait) {
      let timer = setTimeout(close, wait);
      t.addEventListener("mouseenter", () => clearTimeout(timer));
      t.addEventListener("mouseleave", () => { timer = setTimeout(close, 2000); });
    }
  };
})();
