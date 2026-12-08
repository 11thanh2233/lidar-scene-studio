/* Phím tắt đổi được: mỗi việc có một tổ hợp mặc định, người dùng đổi trong Cài đặt > Phím tắt (lưu ở localStorage n3.keys).
   keymap(actions) với actions = [{ id, group, label, keys: "Ctrl+1", run(), when?() }] → { match(e), combo(id), set(id, c), … }.
   Tổ hợp viết dạng "Ctrl+Alt+Shift+Phím"; trên macOS Ctrl là phím ⌘. Phím không kèm Ctrl/Alt không chạy khi đang gõ chữ. */
window.keymap = (actions) => {
  const KEY = "n3.keys", MAC = /Mac|iPhone|iPad/.test(navigator.platform);
  // dành cho hệ thống và thao tác cơ bản: không cho gán
  const RESERVED = new Set(["Tab", "Shift+Tab", "Enter", "Escape", "Space", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Home", "End",
    "Ctrl+C", "Ctrl+V", "Ctrl+X", "Ctrl+A", "Ctrl+Z", "Ctrl+Y", "Ctrl+Shift+Z", "Ctrl+R", "Ctrl+W", "Ctrl+Q", "Ctrl+F", "Ctrl+P", "F5", "Alt+F4", "F11", "F12"]);
  let over = {};
  try { over = JSON.parse(localStorage.getItem(KEY) || "{}"); } catch { over = {}; }
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(over)); } catch { /* bỏ qua */ } };
  const byId = (id) => actions.find((a) => a.id === id);
  const combo = (id) => over[id] ?? byId(id).keys;

  function fromEvent(e) {   // tổ hợp của một lần bấm, null nếu chỉ bấm phím bổ trợ
    let k = e.key;
    if (["Control", "Shift", "Alt", "Meta", "AltGraph", "CapsLock", "Dead", "Unidentified"].includes(k)) return null;
    if (k === " ") k = "Space";
    const letter = k.length === 1 && /\p{L}/u.test(k);
    if (k.length === 1) k = k.toUpperCase();
    const mods = [(e.ctrlKey || e.metaKey) && "Ctrl", e.altKey && "Alt", e.shiftKey && (letter || k.length > 1) && "Shift"].filter(Boolean);
    return [...mods, k].join("+");   // dấu như ? [ ] đã mang sẵn Shift trong chính ký tự, nên không ghi Shift
  }
  const label = (c) => c.split("+").map((p) => ({ Ctrl: MAC ? "⌘" : "Ctrl", Alt: MAC ? "⌥" : "Alt", Shift: MAC ? "⇧" : "Shift", Escape: "Esc", Space: t("Phím cách") }[p] || p));

  return {
    actions, combo, label, fromEvent,
    isDefault: (id) => !(id in over),
    /* gán c cho id; trùng việc khác thì đổi chỗ cho nhau. Trả { error } hoặc { swapped: việc bị đổi } */
    set(id, c) {
      if (RESERVED.has(c)) return { error: t("Phím {k} dành cho hệ thống hoặc thao tác cơ bản, chọn phím khác.", { k: label(c).join("+") }) };
      // trùng chỉ khi hai việc có thể cùng lúc: một trong hai dùng mọi nơi (không có when) hoặc cùng một màn
      const me = byId(id), clash = (a) => !a.when || !me.when || a.group === me.group;
      const old = combo(id), other = actions.find((a) => a.id !== id && combo(a.id) === c && clash(a));
      over[id] = c;
      if (other) over[other.id] = old;
      for (const a of actions) if (over[a.id] === a.keys) delete over[a.id];
      save();
      return { swapped: other };
    },
    reset() { over = {}; save(); },
    match(e, typing) {
      const c = fromEvent(e);
      if (!c) return null;
      const plain = !/^(Ctrl|Alt)\+/.test(c) && !/^F\d+$/.test(c);
      return (typing && plain) ? null : actions.find((a) => combo(a.id) === c && (!a.when || a.when())) || null;
    },
  };
};
