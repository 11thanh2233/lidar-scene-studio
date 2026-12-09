/* Tour lần đầu: khung sáng bao quanh từng phần của màn hình kèm một ô giải thích "x / N", nút Bỏ qua, Trước, Tiếp.
   Phím: Enter hoặc → sang bước tiếp, ← lùi, Esc bỏ qua. Ô giải thích nhận focus để trình đọc màn hình đọc ngay.
   Cấu trúc theo OnboardingTour của 21st.dev (https://21st.dev/@aadixc0de/components/onboarding), viết lại bằng JS thuần và token Hallmark.
   tour(steps, onEnd) với steps = [{ target: "css selector", title, text, before?: () => void }] */
window.tour = (steps, onEnd) => {
  let i = 0;
  const ring = Object.assign(document.createElement("div"), { className: "tour-ring" });
  const pop = Object.assign(document.createElement("div"), { className: "tour-pop", tabIndex: -1 });
  pop.setAttribute("role", "dialog"); pop.setAttribute("aria-labelledby", "tour-t"); pop.setAttribute("aria-describedby", "tour-d");
  document.body.append(ring, pop);
  const btn = (text, cls, fn) => { const b = Object.assign(document.createElement("button"), { type: "button", textContent: text, className: cls }); b.addEventListener("click", fn); return b; };

  function place() {
    const t = document.querySelector(steps[i].target), pad = 4, gap = 12, vw = innerWidth, vh = innerHeight;
    const pw = pop.offsetWidth, ph = pop.offsetHeight;
    if (!t || !t.getClientRects().length) {   // phần tử không có trên màn: ô giải thích ra giữa, không khung
      ring.hidden = true; pop.style.translate = `${(vw - pw) / 2}px ${(vh - ph) / 2}px`; return;
    }
    const r = t.getBoundingClientRect();
    ring.hidden = false;
    ring.style.inlineSize = r.width + 2 * pad + "px"; ring.style.blockSize = r.height + 2 * pad + "px";
    ring.style.translate = `${r.left - pad}px ${r.top - pad}px`;
    const fits = [   // thử bên phải, dưới, trên, trái: lấy chỗ đầu tiên đủ rộng
      [r.right + gap, r.top, r.right + gap + pw <= vw],
      [r.left, r.bottom + gap, r.bottom + gap + ph <= vh],
      [r.left, r.top - gap - ph, r.top - gap - ph >= 0],
      [r.left - gap - pw, r.top, r.left - gap - pw >= 0],
    ].find((c) => c[2]) || [(vw - pw) / 2, vh - ph - 16];
    const x = Math.min(Math.max(8, fits[0]), vw - pw - 8), y = Math.min(Math.max(8, fits[1]), vh - ph - 8);
    pop.style.translate = `${x}px ${y}px`;
  }
  function show() {
    const s = steps[i];
    if (s.before) s.before();
    const t = document.querySelector(s.target);
    if (t) t.scrollIntoView({ block: "nearest" });
    const dots = Object.assign(document.createElement("div"), { className: "tour-dots" });
    steps.forEach((_, k) => { const d = document.createElement("i"); if (k === i) d.dataset.on = ""; dots.append(d); });
    const count = Object.assign(document.createElement("span"), { className: "muted", textContent: `${i + 1} / ${steps.length}` });
    const left = document.createElement("div"); left.className = "row"; left.append(dots, count);
    const right = document.createElement("div"); right.className = "row";
    if (i < steps.length - 1) right.append(btn("Bỏ qua", "ghost", end));
    if (i > 0) right.append(btn("Trước", "", () => go(-1)));
    right.append(btn(i === steps.length - 1 ? "Xong" : "Tiếp", "primary", () => go(1)));
    const foot = document.createElement("div"); foot.className = "row"; foot.append(left, right);
    pop.replaceChildren(Object.assign(document.createElement("h2"), { id: "tour-t", textContent: s.title }),
      Object.assign(document.createElement("p"), { id: "tour-d", textContent: s.text }), foot);
    requestAnimationFrame(() => { place(); pop.focus(); });
  }
  function go(d) { i += d; if (i >= steps.length) end(); else show(); }
  function key(e) {
    if (e.key === "Escape") { e.preventDefault(); end(); }
    else if (e.key === "ArrowRight" || (e.key === "Enter" && e.target === pop)) { e.preventDefault(); go(1); }
    else if (e.key === "ArrowLeft" && i > 0) { e.preventDefault(); go(-1); }
  }
  function end() {
    ring.remove(); pop.remove();
    removeEventListener("keydown", key, true); removeEventListener("resize", place); removeEventListener("scroll", place, true);
    if (onEnd) onEnd();
  }
  addEventListener("keydown", key, true); addEventListener("resize", place); addEventListener("scroll", place, true);
  show();
  return { end };
};
