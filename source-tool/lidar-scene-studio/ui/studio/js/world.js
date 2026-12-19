/* world.js: the panel of the "3D scene" view: asks the server for the baked scene (building it on first use), then the play bar and
   the camera strip. The drawing itself is world3d.js, loaded on first use so the editor does not pay for it at start-up. */
import { S, on, emit, api, fail, frameOf, gotoFrame, picks, outcome, classOf } from "./store.js";
import { el, clear, btn, t, fmt, say, LANG } from "./ui.js";

const CAMS = ["CAM_FRONT_LEFT", "CAM_FRONT", "CAM_FRONT_RIGHT", "CAM_BACK_LEFT", "CAM_BACK", "CAM_BACK_RIGHT"];
const MODES = [false, "full", "split"];
/* frame.pose (worldbake) takes a keyframe's LiDAR coordinates to scene coordinates; the editor draws z as height above the ground, and the
   sensor sits pose[11] above the scene's ground. */
export const toScene = (M, [x, y, z]) => { z -= M[11]; return [M[0] * x + M[1] * y + M[2] * z + M[9], M[3] * x + M[4] * y + M[5] * z + M[10], M[6] * x + M[7] * y + M[8] * z + M[11]]; };
export const toEditor = (M, [x, y, z]) => { x -= M[9]; y -= M[10]; z -= M[11]; return [M[0] * x + M[3] * y + M[6] * z, M[1] * x + M[4] * y + M[7] * z, M[2] * x + M[5] * y + M[8] * z + M[11]]; };
const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}.${Math.floor(s * 10 % 10)}`;

export function initWorld({ onPlace, view }) {
  const app = document.getElementById("app"), canvas = document.getElementById("world"), ui = document.getElementById("world-ui");
  let world = null, meta = null, key = "", base = "", poll = 0, index = null, showCams = true, following = false;
  const note = el("p", { class: "world-note", role: "status" });
  const strip = el("div", { class: "world-cams" }), imgs = {};
  for (const c of CAMS) { imgs[c] = el("img", { alt: c.replace("CAM_", "").replace("_", " ").toLowerCase(), decoding: "async" }); strip.append(el("figure", {}, imgs[c], el("figcaption", { text: imgs[c].alt }))); }
  const playB = btn({ icon: "x-play", cls: "ghost icon", title: t("Phát", "Play"), keys: "Space", onclick: () => toggle() });
  const seekI = el("input", { type: "range", id: "world-seek", min: 0, max: 20, step: 0.01, value: 0, "aria-label": t("Thời điểm trong cảnh", "Time in the scene"),
    oninput: () => { const s = Number(seekI.value); world.pause(); world.seek(s); } });   // read first: pausing writes the play time back into the slider
  const timeO = el("output", { class: "num", for: "world-seek" });
  const rateS = el("select", { "aria-label": t("Tốc độ phát", "Playback speed"), onchange: () => world.setRate(Number(rateS.value)) }, [0.25, 0.5, 1, 2].map((r) => el("option", { value: r, text: r + "×", selected: r === 1 })));
  const flag = (label, title, on_, set) => { const b = btn({ label, title, pressed: on_, cls: "ghost", onclick: () => { const v = b.getAttribute("aria-pressed") !== "true"; b.setAttribute("aria-pressed", String(v)); set(v); } }); return b; };
  const bar = el("div", { class: "world-bar", role: "group", "aria-label": t("Phát lại cảnh", "Scene playback") }, playB, seekI, timeO, rateS,
    flag(t("Bám xe", "Follow"), t("Camera đi theo xe mình", "Camera follows the ego vehicle"), true, (v) => world.setFollow(v)),
    flag(t("Điểm", "Points"), t("Hiện điểm công trình và cây", "Show building and tree points"), true, (v) => world.setPoints(v)),
    flag(t("Làn đường", "Lanes"), t("Hiện vạch làn, mép đường và vạch sang đường lấy từ bản đồ HD của nuScenes", "Show lane lines, road edges and crossings from the nuScenes HD map"), true, (v) => world.setLanes(v)),
    flag(t("Camera", "Cameras"), t("Hiện 6 ảnh camera cùng lúc", "Show the six camera images in sync"), true, (v) => { showCams = v; strip.hidden = !v; if (v) tick(world.time, world.playing); }),
    btn({ icon: "x-focus", cls: "ghost icon", title: t("Về sau xe mình", "Back behind the ego vehicle"), onclick: () => world.home() }));
  clear(ui, note, strip, bar);

  /* Latest camera frame at or before time s; the list is sorted, so walk from where we were. */
  const at = {};
  function tick(s, playing) {
    seekI.value = s; seekI.style.setProperty("--control-value", s);
    const text = `${clock(s)} / ${clock(meta.duration)}`;
    timeO.textContent = text; seekI.setAttribute("aria-valuetext", text);
    if (playB.dataset.on !== String(playing)) {   // a play button that becomes a pause button: the name says what a press does, so no aria-pressed
      playB.dataset.on = String(playing); playB.querySelector("use").setAttribute("href", playing ? "#x-pause" : "#x-play");
      playB.title = `${playing ? t("Dừng", "Pause") : t("Phát", "Play")} (Space)`; playB.setAttribute("aria-label", playing ? t("Dừng", "Pause") : t("Phát", "Play"));
    }
    if (S.view.world === "split") {   // the point cloud beside follows to the nearest keyframe, playing or scrubbing
      const f = meta.frames.reduce((a, b) => (Math.abs(b.t - s) < Math.abs(a.t - s) ? b : a));
      if (f.id !== S.fid) { following = true; gotoFrame(f.id); following = false; link("world"); }   // a new keyframe, a new pose: place the editor camera again
    }
    if (!showCams) return;
    for (const c of CAMS) {
      const list = meta.cams[c]; if (!list?.length) continue;
      let i = at[c] ?? 0;
      while (i > 0 && list[i][0] > s) i--;
      while (i < list.length - 1 && list[i + 1][0] <= s) i++;
      if (at[c] !== i || !imgs[c].src) { at[c] = i; imgs[c].src = base + encodeURIComponent(list[i][1]); }
    }
  }
  /* ---- objects inserted in the project, shown in the scene
     A pick is stored in its frame's LiDAR coordinates; frame.pose (worldbake) takes it to scene coordinates. Once the engine has
     answered for a frame, its box (where the object really landed, its heading and size) and the GLB it chose replace the raw pick. */
  const landed = new Map();   // pick id -> { sig, box, asset }: engine answers seen this session, for frames other than the open one
  const sig = (p) => `${p.x},${p.y},${p.yaw},${p.label}`;
  function sync() {
    if (!S.view.world || !world?.loaded || !meta) return;
    for (const p of picks()) { const o = outcome()[p.id]; if (o?.box && !o.stale) landed.set(p.id, { sig: sig(p), box: o.box, asset: o.asset }); }
    const list = [];
    for (const f of meta.frames) for (const p of picks(f.id)) {
      const got = landed.get(p.id), o = got?.sig === sig(p) ? got : null, b = o?.box, M = f.pose;
      const x = b ? b.x : p.x, y = b ? b.y : p.y, z = b ? b.z : -M[11], yaw = b ? b.yaw : p.yaw ?? Math.PI / 2, c = Math.cos(yaw), s = Math.sin(yaw);
      list.push({ id: p.id, t: f.t, label: classOf(p.label), asset: o?.asset || p.asset || p.label, scale: p.scale, sel: p.id === S.sel && f.id === S.fid,
        x: M[0] * x + M[1] * y + M[2] * z + M[9], y: M[3] * x + M[4] * y + M[5] * z + M[10], yaw: Math.atan2(M[3] * c + M[4] * s, M[0] * c + M[1] * s),
        size: b ? [b.length, b.width, b.height] : null });
    }
    world.setInserted(list);
  }
  for (const ev of ["doc", "result", "select"]) on(ev, sync);
  on("doc", () => world?.setWeather(S.doc.weather));   // the weather of the Environment tab shows in the scene as it changes

  /* ---- placing in the scene: a click on the road (not a drag, which turns the camera) puts the chosen class into the nearest keyframe */
  let down = null;
  const hint = () => {
    const placing = S.view.world && world?.loaded && S.tool === "place";
    canvas.style.cursor = placing ? "crosshair" : "";
    if (!world?.loaded) return;
    note.hidden = !placing; delete note.dataset.kind;
    if (placing) note.textContent = t("Bấm lên mặt đường để đặt {l} vào frame gần nhất. Kéo để xoay góc nhìn.", "Click the road to place {l} in the nearest frame. Drag to orbit.", { l: S.label });
  };
  on("tool", hint);
  canvas.addEventListener("pointerdown", (e) => { down = e.button === 0 ? [e.clientX, e.clientY] : null; });
  canvas.addEventListener("pointerup", (e) => {
    const was = down; down = null;
    if (!was || S.tool !== "place" || !world?.loaded || Math.hypot(e.clientX - was[0], e.clientY - was[1]) > 4) return;
    const hit = world.pick(e.clientX, e.clientY);
    if (!hit) return say(t("Bấm lên mặt đường để đặt vật.", "Click on the road to place the object."), "err");
    world.pause();
    const f = meta.frames.reduce((a, b) => (Math.abs(b.t - world.time) < Math.abs(a.t - world.time) ? b : a)), M = f.pose;
    const dx = hit.x - M[9], dy = hit.y - M[10], dz = hit.z - M[11];   // scene -> that frame's LiDAR: the inverse of a rotation is its transpose
    if (f.id !== S.fid) gotoFrame(f.id); else world.seek(f.t);
    onPlace(M[0] * dx + M[3] * dy + M[6] * dz, M[1] * dx + M[4] * dy + M[7] * dz, null);
  });

  /* ---- split view: one camera for both sides, through the open keyframe's pose; whichever side moved is copied to the other */
  let echo = false;
  function link(from) {
    if (echo || S.view.world !== "split" || !world?.loaded || !meta) return;
    const M = meta.frames.find((f) => f.id === S.fid)?.pose; if (!M) return;
    echo = true;   // setting one camera fires its change event, which must not come back
    const [src, dst, map] = from === "pc" ? [view, world, toScene] : [world, view, toEditor], c = src.getCam();
    dst.setCam(map(M, c.p), map(M, c.t));
    echo = false;
  }

  function toggle() { if (!world?.loaded) return; if (world.playing) world.pause(); else world.play(); }

  async function open() {
    const fr = frameOf(S.fid); if (!fr) return;
    const want = `${S.dataset}/${fr.group}`, q = `dataset=${encodeURIComponent(S.dataset)}&scene=${encodeURIComponent(fr.group)}`;
    if (want === key && meta) { world.seek(meta.frames.find((f) => f.id === S.fid)?.t ?? world.time); hint(); link("world"); return sync(); }
    key = want; meta = null; world?.unload(); bar.inert = true; strip.hidden = true;
    clearTimeout(poll);
    const ask = async () => {
      if (key !== want || !S.view.world) return;
      let r;
      try { r = await api("world?" + q); } catch (e) { note.hidden = false; note.textContent = e.message; note.dataset.kind = "err"; key = ""; return; }
      if (key !== want) return;
      if (!r.ready) {
        note.hidden = false; delete note.dataset.kind;
        note.textContent = r.waiting ? t("Đang chờ cảnh khác dựng xong…", "Waiting for another scene to finish…") : t("Đang dựng cảnh 3D từ ảnh camera và LiDAR, khoảng nửa phút. ", "Building the 3D scene from camera images and LiDAR, about half a minute. ") + (LANG === "vi" ? r.stage : "");
        poll = setTimeout(ask, 900); return;
      }
      note.textContent = t("Đang tải cảnh…", "Loading the scene…");
      meta = r.meta; base = `/api/world/file?${q}&v=${r.v}&name=`;
      index ||= await api("world/models").catch(() => ({}));
      world ||= (await import("./world3d.js")).createWorld(canvas, tick, () => link("world"));
      world.setWeather(S.doc.weather);
      for (const c of CAMS) { delete at[c]; imgs[c].removeAttribute("src"); }
      seekI.max = meta.duration; seekI.style.setProperty("--attr-max", meta.duration);
      try { await world.load(meta, (n) => base + encodeURIComponent(n), index, (f) => `/api/world/model?v=1&file=${encodeURIComponent(f)}`); } catch (e) { fail(e); key = ""; return; }
      if (key !== want) return;
      world.seek(meta.frames.find((f) => f.id === S.fid)?.t ?? 0);
      note.hidden = true; bar.inert = false; strip.hidden = !showCams;
      hint(); sync(); link("world");
      const n = meta.tracks.length;
      document.getElementById("st-info").textContent = `${meta.scene}  ·  ${fmt(meta.points)} ${t("điểm", "pts")}  ·  ${n} ${t("vật thể", "objects")}`;
    };
    ask();
  }

  /* mode: false = point cloud only, "full" = 3D scene only, "split" = point cloud on the left, 3D scene on the right */
  function set(mode) {
    const was = S.view.world || false; if (was === mode) return;
    S.view.world = mode; canvas.hidden = ui.hidden = !mode;
    if (mode) app.dataset.world = mode; else delete app.dataset.world;
    if (mode && !was) open();
    else if (mode === "split") link("world");   // from the 3D scene alone: the editor takes its view
    else if (!mode) {
      clearTimeout(poll);
      if (world?.loaded) {   // leave the editor on the keyframe nearest to where playback stopped
        world.pause();
        const near = meta.frames.reduce((a, b) => (Math.abs(b.t - world.time) < Math.abs(a.t - world.time) ? b : a));
        gotoFrame(near.id);
      }
    }
    emit("viewopts");
  }
  on("frame", () => { if (S.view.world && !world?.playing && !following) open(); });
  on("mode", () => { if (S.mode !== "compose") set(false); });
  on("dataset", () => { key = ""; set(false); });
  return {
    set, link, cycle: () => set(MODES[(MODES.indexOf(S.view.world || false) + 1) % MODES.length]), play: toggle,
    /* Keys while the 3D scene fills the stage. true = handled here, so the editing keys never reach the hidden editor. */
    key(k) { if (k === " ") toggle(); else if (k === "Escape") set(false); else if (k === "g") this.cycle(); return true; },
  };
}
