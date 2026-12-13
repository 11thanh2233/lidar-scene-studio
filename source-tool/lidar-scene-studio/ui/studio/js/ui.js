/* ui.js: small DOM helpers shared by every panel. No framework: native <dialog>, popover, and a roving-tabindex fallback. */
const store = { get: (k, d) => { try { return localStorage.getItem(k) ?? d; } catch { return d; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* storage blocked */ } } };
export { store };

export const LANG = store.get("n3.lang", "vi") === "en" ? "en" : "vi";
export const LOCALE = LANG === "en" ? "en-US" : "vi";
/* Two-language strings sit next to each other in the code: t("Tiếng Việt", "English", { n }). */
export const t = (vi, en, vars) => { const s = LANG === "en" ? en ?? vi : vi; return vars ? s.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? vars[k] : m)) : s; };
export const fmt = (n, d = 0) => Number(n).toLocaleString(LOCALE, { maximumFractionDigits: d });
export const MAC = /Mac|iPhone|iPad/.test(navigator.platform);
/* Search key: lower case, Vietnamese tone marks removed ("duyet" finds "Duyệt"). */
export const plain = (s) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/đ/gi, "d").toLowerCase();
export const keyLabel = (c) => c.replace("Mod", MAC ? "⌘" : "Ctrl").replace("Shift", MAC ? "⇧" : "Shift").replace(/\+/g, MAC ? "" : "+");

const NS = "http://www.w3.org/2000/svg";
export function icon(name) {
  const s = document.createElementNS(NS, "svg"), u = document.createElementNS(NS, "use");
  s.setAttribute("class", "i"); s.setAttribute("aria-hidden", "true");
  u.setAttribute("href", name.startsWith("x-") ? "#" + name : "/ui/brand/icons.svg#i-" + name);
  s.append(u);
  return s;
}

export function el(tag, props = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === "class") n.className = v;
    else if (k === "text") n.textContent = v;
    else if (k === "dataset") Object.assign(n.dataset, v);
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (k in n && !k.startsWith("aria") && k !== "list" && k !== "form") n[k] = v;
    else n.setAttribute(k, v === true ? "" : v);
  }
  n.append(...kids.flat(Infinity).filter((k) => k != null && k !== false));
  return n;
}
export const clear = (n, ...kids) => { n.replaceChildren(...kids.flat(Infinity).filter((k) => k != null && k !== false)); return n; };

/* Button with icon, label, tooltip and optional shortcut hint. opts: { icon, label, title, keys, cls, pressed, onclick } */
export function btn(opts) {
  const b = el("button", { type: "button", class: opts.cls || "", onclick: (e) => { if (b.getAttribute("aria-disabled") === "true") return; opts.onclick?.(e); } },
    opts.icon && icon(opts.icon), opts.label && el("span", { text: opts.label }));
  const tip = opts.title || opts.label;
  if (!opts.label) b.setAttribute("aria-label", tip);
  if (tip) b.title = opts.keys ? `${tip} (${keyLabel(opts.keys)})` : tip;
  if (opts.pressed != null) b.setAttribute("aria-pressed", String(!!opts.pressed));
  return b;
}
export const setDisabled = (b, off) => b.setAttribute("aria-disabled", String(!!off));

/* Arrow-key movement inside a toolbar or tablist. Native focusgroup where the browser has it; otherwise a roving tabindex. */
export function roving(bar, kind = "toolbar") {
  bar.setAttribute("focusgroup", kind === "tablist" ? "tablist nomemory" : "toolbar wrap");
  if ("focusGroup" in HTMLElement.prototype) return;
  const items = () => [...bar.querySelectorAll("button, select, input")].filter((b) => !b.hidden && b.offsetParent);
  const sync = (cur) => items().forEach((b, i) => { b.tabIndex = (cur ? b === cur : i === 0) ? 0 : -1; });
  queueMicrotask(() => sync(bar.querySelector('[aria-selected="true"]')));
  bar.addEventListener("focusin", (e) => { if (items().includes(e.target)) sync(e.target); });
  bar.addEventListener("keydown", (e) => {
    if (e.target.matches("select, input")) return;   // arrows belong to the control itself
    const list = items(), i = list.indexOf(document.activeElement);
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    const to = e.key === "Home" ? 0 : e.key === "End" ? list.length - 1 : step && i >= 0 ? (i + step + list.length) % list.length : -1;
    if (to < 0) return;
    e.preventDefault(); list[to].focus();
  });
}

/* Tabs: [{ id, label, render() -> node }]. Selection follows focus; panels are built on first show. */
export function tabs(host, defs, opts = {}) {
  const key = opts.remember && "studio.tab." + opts.remember;
  let cur = (key && defs.find((d) => d.id === store.get(key, ""))?.id) || defs[0].id;
  const list = el("div", { class: "tabs", "aria-label": opts.label || "" }), panels = {};
  const buttons = defs.map((d) => el("button", { type: "button", id: `tab-${opts.remember || "x"}-${d.id}`, onclick: () => show(d.id), onfocus: () => show(d.id) }, d.icon && icon(d.icon), el("span", { text: d.label }), d.count && el("b", { class: "count", hidden: true })));
  list.append(...buttons);
  const body = el("div", { class: "tabbody" });
  function show(id) {
    cur = id;
    if (key) store.set(key, id);
    defs.forEach((d, i) => {
      buttons[i].setAttribute("aria-selected", String(d.id === id));
      buttons[i].toggleAttribute("focusgroupstart", d.id === id);
      if (d.id === id && !panels[d.id]) { panels[d.id] = el("div", { class: "tabpanel", role: "tabpanel", "aria-labelledby": buttons[i].id }, d.render()); body.append(panels[d.id]); }
      if (panels[d.id]) panels[d.id].hidden = d.id !== id;
    });
    opts.onchange?.(id);
  }
  roving(list, "tablist");
  if (!("focusGroup" in HTMLElement.prototype)) { list.setAttribute("role", "tablist"); buttons.forEach((b) => b.setAttribute("role", "tab")); }
  clear(host, list, body);
  show(cur);
  return { show, get current() { return cur; }, count(id, n) { const b = buttons[defs.findIndex((d) => d.id === id)]?.querySelector(".count"); if (b) { b.hidden = !n; b.textContent = n; } } };
}

/* Toasts: a manual popover so they sit above dialogs; errors stay until closed. The same text goes to the status bar. */
export function toast(kind, msg, opts = {}) {
  const box = document.getElementById("toasts");
  const close = () => { n.remove(); if (!box.children.length && box.matches(":popover-open")) box.hidePopover(); };
  const n = el("div", { class: "toast", dataset: { kind }, role: kind === "err" ? "alert" : "status" }, icon(kind === "err" ? "alert" : kind === "ok" ? "check" : "info"), el("span", { text: msg }),
    opts.action && el("button", { type: "button", class: "link", text: opts.action.label, onclick: () => { close(); opts.action.run(); } }),
    el("button", { type: "button", class: "ghost icon sm", "aria-label": t("Đóng", "Close"), onclick: close }, icon("x")));
  box.append(n);
  if (!box.matches(":popover-open")) box.showPopover?.();
  if (kind !== "err") setTimeout(close, opts.action ? 9000 : 5000);
  const st = document.getElementById("st-msg");
  if (st) { st.textContent = msg; st.dataset.kind = kind; }
  return close;
}
export const say = (msg, kind = "info") => { const st = document.getElementById("st-msg"); st.textContent = msg; st.dataset.kind = kind; };

/* Modal dialog. actions: [{ label, value, cls }] -> resolves with the chosen value, or null when dismissed.
   An action with { form: id } is the submit button of that form in the body: Enter in a field and the button both submit it. */
export function dialog({ title, body, actions = [], wide = false, onopen }) {
  return new Promise((done) => {
    const d = el("dialog", { class: wide ? "wide" : "", closedby: "any", "aria-labelledby": "dlg-t" },
      el("div", { class: "dlg-head" }, el("h1", { id: "dlg-t", text: title }), el("button", { type: "button", class: "ghost icon", "aria-label": t("Đóng", "Close"), onclick: () => d.close() }, icon("x"))),
      el("div", { class: "dlg-body" }, body),
      actions.length ? el("div", { class: "dlg-foot" }, actions.map((a) => a.form ? el("button", { type: "submit", form: a.form, class: a.cls || "", text: a.label }) : el("button", { type: "button", class: a.cls || "", text: a.label, onclick: async () => {
        const v = a.run ? await a.run(d) : a.value;
        if (v !== false) { d.returnValue = "ok"; d.result = v ?? true; d.close(); }
      } }))) : null);
    d.addEventListener("close", () => { d.remove(); done(d.result ?? null); });
    document.body.append(d);
    lightDismiss(d);
    d.showModal();
    onopen?.(d);
  });
}
export const confirmBox = (title, text, ok, danger = false) => dialog({ title, body: el("p", { text }), actions: [{ label: t("Huỷ", "Cancel"), value: null, run: (d) => { d.close(); return false; } }, { label: ok, cls: danger ? "danger" : "primary", value: true }] });

/* Menu: popover list under a button. items: [{ label, icon, keys, run, danger }] or "-" for a separator.
   focusgroup gives the roles and arrow keys where the browser has it; elsewhere they are added by hand. */
export function menu(anchor, items) {
  document.getElementById("menu")?.remove();
  const m = el("div", { id: "menu", class: "menu", popover: "auto", focusgroup: "menu nomemory" }, items.map((it) => it === "-" ? el("hr") :
    el("button", { type: "button", class: it.danger ? "danger" : "", onclick: () => { m.hidePopover(); it.run(); } },
      it.icon ? icon(it.icon) : el("span", { class: "i" }), el("span", { text: it.label }), it.keys && el("kbd", { text: keyLabel(it.keys) }))));
  const list = [...m.querySelectorAll("button")];
  if (!("focusGroup" in HTMLElement.prototype)) {
    m.setAttribute("role", "menu"); list.forEach((b) => b.setAttribute("role", "menuitem"));
    m.addEventListener("keydown", (e) => {
      const i = list.indexOf(document.activeElement), to = { ArrowDown: i + 1, ArrowUp: i - 1, Home: 0, End: list.length - 1 }[e.key];
      if (to != null) { e.preventDefault(); list[(to + list.length) % list.length].focus(); }
    });
  }
  document.body.append(m);
  try { m.showPopover({ source: anchor }); } catch { m.showPopover(); }   // source = implicit anchor for CSS anchor positioning
  if (!CSS.supports("position-area", "block-end")) {   // engines without anchor positioning (older WebKit): place it by hand
    const r = anchor.getBoundingClientRect(), w = m.offsetWidth, h = m.offsetHeight;
    m.style.left = Math.max(8, Math.min(r.left, innerWidth - w - 8)) + "px";
    m.style.top = (r.bottom + h + 8 > innerHeight ? Math.max(8, r.top - h - 4) : r.bottom + 4) + "px";
  }
  m.addEventListener("toggle", (e) => { if (e.newState === "closed") { m.remove(); anchor.focus(); } });
  list[0]?.focus();
}

/* closedby="any" is missing in Safari/WKWebView: close on a press and release outside the dialog box. */
export function lightDismiss(d) {
  if ("closedBy" in HTMLDialogElement.prototype) return;
  const outside = (e) => { const r = d.getBoundingClientRect(); return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom; };
  let pressed = false;
  d.addEventListener("pointerdown", (e) => { pressed = outside(e); });
  d.addEventListener("pointerup", (e) => { if (pressed && outside(e)) d.close(); });
}

/* Labelled form row. */
export const field = (label, control, hint) => el("label", { class: "field" }, el("span", { text: label }), control, hint && el("small", { text: hint }));

/* Enter submits, Shift+Enter breaks the line; an IME composition (Vietnamese Telex, CJK) never submits half a word. */
export function enterSubmits(area, submit) {
  area.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || e.shiftKey) return;
    e.preventDefault();
    if (e.isComposing || e.keyCode === 229) return;
    submit();
  });
}

/* Draggable column splitters: width kept in a CSS variable and in localStorage. */
export function splitters(app) {
  for (const s of app.querySelectorAll(".split")) {
    const side = s.dataset.split, prop = `--w-${side}`, key = "studio.w." + side;
    const set = (w) => { const v = Math.max(200, Math.min(560, w)); app.style.setProperty(prop, v + "px"); store.set(key, v); window.dispatchEvent(new Event("resize")); };
    const saved = Number(store.get(key, 0)); if (saved) app.style.setProperty(prop, saved + "px");
    s.addEventListener("pointerdown", (e) => {
      s.setPointerCapture(e.pointerId);
      const x0 = e.clientX, w0 = parseFloat(getComputedStyle(app).getPropertyValue(prop)) || 300;
      const move = (ev) => set(w0 + (side === "left" ? ev.clientX - x0 : x0 - ev.clientX));
      s.addEventListener("pointermove", move);
      s.addEventListener("pointerup", () => s.removeEventListener("pointermove", move), { once: true });
    });
    s.addEventListener("keydown", (e) => {
      const d = { ArrowLeft: -16, ArrowRight: 16 }[e.key]; if (!d) return;
      e.preventDefault(); set((parseFloat(getComputedStyle(app).getPropertyValue(prop)) || 300) + (side === "left" ? d : -d));
    });
  }
}
