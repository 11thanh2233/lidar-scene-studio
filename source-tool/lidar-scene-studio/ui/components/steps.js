/* Các bước có trạng thái: xong, đang cần làm, chưa tới, lỗi. Mỗi bước có một dòng giải thích và nút làm ngay; đường nối dọc giữa các bước.
   Cấu trúc theo Steps của 21st.dev (https://21st.dev/@adit-firdaus/components/steps, bản dọc có bước lỗi và nút thử lại),
   viết lại bằng JS thuần và token Hallmark. Dùng cho bảng CVAT.
   steps(host, [{ title, text, state: "done" | "now" | "todo" | "error", actions: [[nhãn, hàm, "primary"?], …] }]) */
function steps(host, items) {
  const mk = (tag, props, ...kids) => { const n = Object.assign(document.createElement(tag), props); n.append(...kids.flat().filter((k) => k != null)); return n; };
  host.replaceChildren(mk("ol", { className: "stepper" }, items.map((s, i) => {
    const mark = mk("span", { className: "mark", ariaHidden: "true" }, s.state === "done" ? icon("check") : s.state === "error" ? "!" : String(i + 1));
    const state = { done: "xong", now: "cần làm", todo: "chưa tới", error: "lỗi" }[s.state];
    const li = mk("li", {}, mark, mk("div", {}, mk("span", { className: "t" }, s.title, mk("span", { className: "visually-hidden", textContent: ` (${t(state)})` })),
      s.text ? mk("span", { className: "muted", textContent: s.text }) : null,
      (s.actions || []).length ? mk("div", { className: "row" }, s.actions.map(([label, fn, kind]) => mk("button", { type: "button", className: kind || "", textContent: label, onclick: fn }))) : null));
    li.dataset.state = s.state;
    if (s.state === "now" || s.state === "error") li.setAttribute("aria-current", "step");
    return li;
  })));
}
