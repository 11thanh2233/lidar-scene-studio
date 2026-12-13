// prebake.mjs — dựng sẵn kho vật (bankcache) và lưới bản đồ (mapcache) của bộ dữ liệu web bằng chính Pyodide, để người dùng không phải
// tải vài trăm MB rồi chờ dựng trong trình duyệt. Chạy sau build.sh và pack_data.py (từ thư mục tool):
//   npm i --no-save pyodide@0.27.7 && node webstudio/prebake.mjs
import { loadPyodide } from "pyodide";
import fs from "node:fs";
import path from "node:path";

const DIST = path.resolve(path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1")), "dist");
const HOME = "/home/pyodide/studio";
const man = JSON.parse(fs.readFileSync(path.join(DIST, "data", "manifest.json"), "utf8"));
const py = await loadPyodide({ packageBaseUrl: "https://cdn.jsdelivr.net/pyodide/v0.27.7/full/" });
await py.loadPackage(["numpy", "scipy", "matplotlib"]);
for (const [dir, at] of [[path.join(DIST, "app"), "/app"], [path.join(DIST, "data", "nusc"), man.mount]]) {
  py.FS.mkdirTree(at);
  py.FS.mount(py.FS.filesystems.NODEFS, { root: dir }, at);
}
py.FS.mkdirTree(HOME + "/data");
for (const name of man.datasets) {   // như engine.js: cùng nội dung, cùng thời điểm sửa
  py.FS.writeFile(`${HOME}/data/${name}`, fs.readFileSync(path.join(DIST, "data", name)));
  py.FS.utime(`${HOME}/data/${name}`, 1e12, 1e12);
}
py.runPython(`import os, sys; os.environ["STUDIO_HOME"] = "${HOME}"; os.chdir("/app"); sys.path.insert(0, "/app")\nimport webhost, app, time`);
for (const name of man.datasets) {
  const t = Date.now();
  py.runPython(`
app.own_bank(${JSON.stringify(name)})
seen = set()
for fid, fr in app.get_ds(${JSON.stringify(name)})["frames"].items():   # một frame mỗi nơi: dựng lưới bản đồ của nơi đó
    if fr.get("location") not in seen:
        seen.add(fr.get("location"))
        webhost.handle("GET", "/api/play?dataset=${encodeURIComponent(name)}&scene=" + fid + "&mode=none&seed=42&weather=none")
`);
  console.log(name, "dựng xong", (Date.now() - t) / 1000, "s");
}
const cache = [];
for (const sub of ["bankcache", "mapcache"]) {
  const dir = `${HOME}/data/${sub}`;
  let names = [];
  try { names = py.FS.readdir(dir).filter((n) => !n.startsWith(".")); } catch { continue; }
  fs.mkdirSync(path.join(DIST, "data", sub), { recursive: true });
  for (const n of names) {
    fs.writeFileSync(path.join(DIST, "data", sub, n), py.FS.readFile(`${dir}/${n}`));
    cache.push(`${sub}/${n}`);
  }
}
man.cache = cache;
fs.writeFileSync(path.join(DIST, "data", "manifest.json"), JSON.stringify(man));
console.log("cache:", cache.join(", "));
