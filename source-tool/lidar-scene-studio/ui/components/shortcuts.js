/* Bảng phím tắt: hộp thoại chia nhóm theo màn, có ô tìm (khớp lỏng, bỏ dấu tiếng Việt), mỗi phím là một <kbd>.
   Cấu trúc theo KeyboardShortcuts của 21st.dev (https://21st.dev/@aadixc0de/components/keyboard-shortcuts), viết lại bằng JS thuần và token Hallmark.
   shortcuts(groups) với groups = [{ title, keys: [[mô tả, ["Ctrl", "1"]], …] }], hoặc một hàm trả bảng đó (đọc lại mỗi lần mở,
   để hiện phím người dùng vừa đổi) → { open() }. Việc bắt phím nằm ở keymap.js. */
window.shortcuts = (groups) => {
  const dlg = document.createElement("dialog");
  dlg.id = "keys"; dlg.setAttribute("aria-labelledby", "keys-title"); dlg.setAttribute("closedby", "any");
  dlg.innerHTML = `<div class="dlg-head"><h1 id="keys-title">Phím tắt</h1>
    <form method="dialog"><button class="ghost icon" aria-label="Đóng"></button></form></div>
    <div class="dlg-body"><div class="field"><label class="top-l" for="keys-q">Tìm phím tắt</label>
      <input type="search" id="keys-q" placeholder="ví dụ: duyet, frame, cai dat" autocomplete="off" spellcheck="false"></div>
      <div class="keys-list" id="keys-list"></div><p class="muted" id="keys-none" hidden>Không có phím tắt nào khớp.</p></div>`;
  dlg.querySelector(".icon").append(icon("x"));
  document.body.append(dlg);
  const q = dlg.querySelector("#keys-q"), list = dlg.querySelector("#keys-list"), none = dlg.querySelector("#keys-none");
  const norm = (s) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/đ/gi, "d").toLowerCase().replace(/\s+/g, "");
  const fuzzy = (want, s) => { let i = 0; for (const c of s) if (c === want[i]) i++; return i === want.length; };
  const kbds = (keys) => keys.map((k) => Object.assign(document.createElement("kbd"), { textContent: k }));
  function render() {
    const want = norm(q.value);
    const parts = (typeof groups === "function" ? groups() : groups).map((g) => {
      const rows = g.keys.filter(([label, keys]) => fuzzy(want, norm(t(g.title) + t(label) + keys.join(""))));   // tìm theo chữ đang hiện
      if (!rows.length) return null;
      const sec = document.createElement("section"), ul = document.createElement("ul");
      sec.append(Object.assign(document.createElement("h2"), { textContent: g.title }), ul);
      for (const [label, keys] of rows) {
        const li = document.createElement("li"), k = document.createElement("span");
        k.append(...kbds(keys)); li.append(Object.assign(document.createElement("span"), { textContent: label }), k); ul.append(li);
      }
      return sec;
    }).filter(Boolean);
    list.replaceChildren(...parts); none.hidden = parts.length > 0;
  }
  q.addEventListener("input", render);
  q.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); dlg.close(); } });   // Esc trong ô tìm: đóng luôn, không chỉ xoá chữ
  return { open() { q.value = ""; render(); dlg.showModal(); q.focus(); }, get isOpen() { return dlg.open; } };
};
