/* engine.js — Web Worker chạy app.py của bản desktop trong Pyodide (webhost.py). Một yêu cầu một lần, theo thứ tự đến.
   Dữ liệu người dùng (dự án, lô, cài đặt, bộ dữ liệu) nằm ở /home/pyodide/studio, lưu bền vào IndexedDB sau mỗi yêu cầu ghi. */
const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.27.7/full/";
importScripts(PYODIDE + "pyodide.js");
const HOME = "/home/pyodide/studio";
const say = (text) => self.postMessage({ progress: text });
let py, handle;

const sync = (populate) => new Promise((ok, bad) => py.FS.syncfs(populate, (e) => (e ? bad(e) : ok())));

const ready = (async () => {
  say("Đang tải Python cho trình duyệt");
  py = await loadPyodide({ indexURL: PYODIDE });
  say("Đang tải numpy, scipy, matplotlib (lần đầu khoảng 40 MB, các lần sau lấy từ bộ nhớ đệm)");
  await py.loadPackage(["numpy", "scipy", "matplotlib"]);
  say("Đang nạp Studio");
  const files = await (await fetch("/app/files.json")).json();
  await Promise.all(files.map(async (f) => {
    const r = await fetch("/app/" + f);
    if (!r.ok) throw new Error("Không tải được /app/" + f);
    py.FS.mkdirTree("/app/" + f.split("/").slice(0, -1).join("/"));
    py.FS.writeFile("/app/" + f, new Uint8Array(await r.arrayBuffer()));
  }));
  py.FS.mkdirTree(HOME);
  py.FS.mount(py.FS.filesystems.IDBFS, {}, HOME);
  await sync(true);
  const m = await fetch("/data/manifest.json");
  if (m.ok) {   // bộ dữ liệu có sẵn trên trang (pack_data.py): file "lười", chỉ tải khi app.py mở tới
    say("Đang nạp danh sách bộ dữ liệu");
    const man = await m.json();
    for (const [rel] of man.files) {
      const at = man.mount + "/" + rel, cut = at.lastIndexOf("/");
      py.FS.mkdirTree(at.slice(0, cut));
      py.FS.createLazyFile(at.slice(0, cut), at.slice(cut + 1), "/data/nusc/" + rel, true, false);
    }
    py.FS.mkdirTree(HOME + "/data");
    for (const name of [...man.datasets, ...(man.cache || [])]) {   // ghi lại chỉ khi khác: thời điểm sửa file là một phần khoá của kho vật đã dựng
      const at = HOME + "/data/" + name, buf = new Uint8Array(await (await fetch("/data/" + name)).arrayBuffer());
      let old = null;
      try { old = py.FS.readFile(at); } catch { /* chưa có */ }
      if (!old || old.length !== buf.length || old.some((b, i) => b !== buf[i])) { py.FS.mkdirTree(at.slice(0, at.lastIndexOf("/"))); py.FS.writeFile(at, buf); }
      py.FS.utime(at, 1e12, 1e12);   // cố định để khoá kho vật khớp với bản dựng sẵn (pack_data.py)
    }
  }
  say("Đang khởi động Studio");
  py.runPython(`import os, sys; os.environ["STUDIO_HOME"] = "${HOME}"; os.chdir("/app"); sys.path.insert(0, "/app")\nimport webhost\nwebhost.boot()`);
  handle = py.globals.get("webhost").handle;
  await sync(false);
  self.postMessage({ ready: true });
})().catch((e) => self.postMessage({ failed: String(e && e.message || e) }));

let queue = Promise.resolve();
self.onmessage = ({ data: q }) => {
  queue = queue.then(async () => {
    let out;
    try {
      await ready;
      const r = handle(q.method, q.path, q.body ? new Uint8Array(q.body) : new Uint8Array(0), q.lang);
      const [status, body, ctype, headers] = r.toJs({ create_proxies: false });
      r.destroy();
      out = { id: q.id, status, body: body.buffer.slice(body.byteOffset, body.byteOffset + body.byteLength), ctype, headers };
      if (q.method === "POST") await sync(false);
    } catch (e) {
      out = { id: q.id, status: 500, body: new TextEncoder().encode(JSON.stringify({ error: "Lỗi phần xử lý trong trình duyệt: " + (e && e.message || e) })).buffer, ctype: "application/json", headers: [] };
    }
    self.postMessage(out, [out.body]);
  });
};
