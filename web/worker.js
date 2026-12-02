/* worker.js — chạy pipeline Python trong trình duyệt bằng Pyodide, ở luồng nền để giao diện không bị đứng.
   Giao thức: trang gửi {id, op, args}; worker trả {id, ok, result} hoặc {id, ok: false, error}; trong lúc chạy có thể
   gửi {type: "progress", text, done, total}. File người dùng chọn được gắn chỉ-đọc vào /in (WORKERFS): không chép vào bộ nhớ. */
importScripts("https://cdn.jsdelivr.net/pyodide/v0.26.4/full/pyodide.js");

const MODULES = ["nd.py", "core.py", "adapters.py", "mesh.py", "insert.py", "validate.py", "weather.py", "webapi.py"];
let py = null, api = null;
const tick = (text, done, total) => self.postMessage({ type: "progress", text, done, total });

async function boot() {
  tick("Đang tải Python cho trình duyệt (lần đầu khoảng 20 MB, các lần sau lấy từ bộ nhớ đệm)");
  py = await loadPyodide();
  tick("Đang tải thư viện tính toán numpy");
  await py.loadPackage(["numpy"]);   // không tải scipy (thêm khoảng 14 MB): core.py dùng nd.py thay thế
  tick("Đang nạp pipeline");
  for (const name of MODULES) {
    const r = await fetch("py/" + name, { cache: "no-cache" });
    if (!r.ok) throw new Error("Không tải được py/" + name);
    py.FS.writeFile("/home/pyodide/" + name, await r.text());
  }
  api = py.pyimport("webapi");
}

/* dict/list của Python -> đối tượng thường của JS; bytes -> Uint8Array. */
function toJs(obj) {
  if (obj === undefined || obj === null || typeof obj !== "object" || !obj.toJs) return obj;
  const out = obj.toJs({ dict_converter: Object.fromEntries, create_proxies: false });
  obj.destroy();
  return out;
}
const P = (v) => py.toPy(v);

const OPS = {
  async open({ files }) {
    try { py.FS.unmount("/in"); } catch { /* chưa gắn */ }
    py.FS.mkdirTree("/in");
    const blobs = files.map((f, i) => ({ name: "f" + i, data: f.file }));
    py.FS.mount(py.FS.filesystems.WORKERFS, { blobs }, "/in");
    return toJs(api.open_dataset(P(files.map((f, i) => [f.name, "/in/f" + i]))));
  },
  async sample() { return toJs(api.sample()); },
  async palette() { return toJs(api.palette(tick)); },
  async frame({ fid, picks, weather, seed }) { return toJs(api.frame(fid, P(picks || []), P(weather || null), seed ?? 42, tick)); },
  async suggest({ fid, k, labels, seed, existing }) { return toJs(api.suggest(fid, k, P(labels || []), seed ?? 42, P(existing || []), tick)); },
  async trajectory({ fid, a, b, n, label, extra }) { return toJs(api.trajectory(fid, P(a), P(b), n, label, P(extra || {}))); },
  async options({ road }) { api.set_options(!!road); return true; },
  async export({ recipe, onlyEdited }) { return toJs(api.export(P(recipe), !!onlyEdited, tick)); },
};

/* Lỗi Python: lấy dòng cuối của traceback, bỏ tên lớp lỗi, để người dùng đọc được. */
function message(err) {
  const lines = String(err && err.message || err).trim().split("\n");
  return lines[lines.length - 1].replace(/^[A-Za-z_.]*(Error|Exception): /, "");
}

const ready = boot().then(() => self.postMessage({ type: "ready" }), (e) => self.postMessage({ type: "fatal", error: message(e) }));

self.onmessage = async (e) => {
  const { id, op, args } = e.data;
  try {
    await ready;
    if (!api) throw new Error("Python chưa sẵn sàng.");
    const result = await OPS[op](args || {});
    const transfer = [];
    if (result && typeof result === "object") for (const v of Object.values(result)) if (v instanceof Uint8Array) transfer.push(v.buffer);
    self.postMessage({ id, ok: true, result }, transfer);
  } catch (err) {
    self.postMessage({ id, ok: false, error: message(err) });
  }
};
