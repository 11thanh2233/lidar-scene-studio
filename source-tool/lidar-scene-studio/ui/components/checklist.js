/* Danh sách bắt đầu cho người mới: mỗi việc có dấu xong, lời giải thích ngắn và một nút làm ngay; thanh tiến độ; ẩn được.
   Cấu trúc theo OnboardingChecklist của 21st.dev (https://21st.dev/@aadixc0de/components/onboarding), viết lại bằng JS thuần và token Hallmark.
   checklist(host, { title, tasks: [{ title, hint, done: () => bool, action: [nhãn, hàm] }], key }) → { refresh(), show() } */
window.checklist = (host, { title, tasks, key }) => {
  const hidden = () => { try { return localStorage.getItem(key) !== "shown"; } catch { return true; } };   // mặc định ẩn: chỉ hiện khi bấm "Hiện danh sách bắt đầu" ở Cài đặt
  function refresh() {
    host.hidden = hidden();
    if (host.hidden) return;
    const done = tasks.map((t) => !!t.done());
    const n = done.filter(Boolean).length;
    const bar = Object.assign(document.createElement("progress"), { max: tasks.length, value: n });
    bar.setAttribute("aria-label", "Tiến độ bắt đầu");
    const hide = Object.assign(document.createElement("button"), { type: "button", className: "ghost", textContent: "Ẩn danh sách" });
    hide.addEventListener("click", () => { try { localStorage.setItem(key, "hidden"); } catch { /* bỏ qua */ } refresh(); });
    const head = document.createElement("div"); head.className = "checklist-head";
    const h = document.createElement("div");
    h.append(Object.assign(document.createElement("h3"), { textContent: title }),
      Object.assign(document.createElement("p"), { className: "muted", textContent: n === tasks.length ? t("Xong cả {n} bước. Ẩn danh sách này khi không cần nữa.", { n }) : t("Xong {n}/{total} bước", { n, total: tasks.length }) }));
    head.append(h, hide);
    const ol = document.createElement("ol");
    tasks.forEach((t, i) => {
      const li = document.createElement("li");
      if (done[i]) li.dataset.done = "";
      const mark = document.createElement("span"); mark.className = "mark"; mark.append(icon("check"));
      const txt = document.createElement("div");
      txt.append(Object.assign(document.createElement("span"), { className: "t", textContent: t.title }), Object.assign(document.createElement("span"), { className: "muted", textContent: t.hint }));
      const go = Object.assign(document.createElement("button"), { type: "button", textContent: t.action[0] });
      if (!done[i] && done.indexOf(false) === i) go.className = "primary";   // việc chưa xong đầu tiên là việc nên làm tiếp
      go.addEventListener("click", t.action[1]);
      li.append(mark, txt, go); ol.append(li);
    });
    host.replaceChildren(head, bar, ol);
  }
  return { refresh, show() { try { localStorage.setItem(key, "shown"); } catch { /* bỏ qua */ } refresh(); } };
};
