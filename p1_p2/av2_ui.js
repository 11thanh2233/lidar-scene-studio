(() => {
  const get = id => document.getElementById(id);
  const selector = get("dataset");
  const section = get("av2-section");
  let logs, frame, generation = 0, parameters;
  const options = (id, values) => get(id).replaceChildren(...values.map(([label, value]) => new Option(label, value)));
  function append() {
    if (![...selector.options].some(o => o.value === "av2-native")) {
      selector.add(new Option("Argoverse 2 Sensor", "av2-native"));
    }
  }
  append();
  new MutationObserver(() => {
    append();
    if (!section.hidden) selector.value = "av2-native";
  }).observe(selector, {childList:true});
  async function request(route, query = "") {
    const reply = await fetch("/api/av2/" + route + query);
    const data = await reply.json();
    if (!reply.ok) throw Error(data.error || reply.status);
    return data;
  }
  function draw(data) {
    const c = get("av2-bev"), ctx = c.getContext("2d"), scale = 6;
    const xy = (x,y) => [c.width/2-y*scale,c.height/2-x*scale];
    ctx.fillStyle = "#121a21"; ctx.fillRect(0,0,c.width,c.height);
    function line(points,color) {
      ctx.beginPath();
      points.forEach(([x,y],i) => i ? ctx.lineTo(...xy(x,y)) : ctx.moveTo(...xy(x,y)));
      ctx.closePath(); ctx.strokeStyle = color; ctx.stroke();
    }
    data.map.forEach(p => line(p,"#537087"));
    ctx.fillStyle = "#b0c5ce";
    for (const [x,y] of data.points) ctx.fillRect(...xy(x,y),1,1);
    for (const box of data.boxes) {
      const [l,w] = box.dimensions_m.map(v=>v/2), m=box.ego_from_box;
      line([[l,w],[-l,w],[-l,-w],[l,-w]].map(([x,y]) =>
        [m[0][0]*x+m[0][1]*y+m[0][3],m[1][0]*x+m[1][1]*y+m[1][3]]),"#ffc071");
    }
  }
  function image() {
    if (parameters) get("av2-image").src = "/api/av2/image?" + parameters + "&kind=" + get("av2-view").value;
  }
  function observation() {
    const row = frame?.qc.rows?.find(r => r.id === Number(get("av2-rain-id").value));
    get("av2-observation").textContent = row
      ? `Rain ID ${row.id} · ảnh ${row.status} · UV dự kiến (${row.expected_uv?.map(x=>x.toFixed(3)).join(", ")}) · pixel quan sát (${row.observed_uv?.join(", ")}) · sai lệch ${row.error_px?.toFixed(4)} px · LiDAR–RGB ${row.cross_sensor}`
      : "Chọn một hạt có pixel trong camera.";
  }
  async function load() {
    const ticket = ++generation;
    const values = new URLSearchParams({log:get("av2-log").value,sweep:get("av2-sweep").value,
      camera:get("av2-camera").value,seed:get("av2-seed").value,rate:get("av2-rate").value});
    get("av2-status").textContent = "Đang đọc sweep và dựng ảnh…";
    get("av2-image").removeAttribute("src");
    frame = null;
    parameters = null;
    get("av2-meta").textContent = "";
    options("av2-rain-id", []);
    observation();
    try {
      const data = await request("frame","?"+values);
      if (ticket!==generation) return;
      frame=data; parameters=values;
      get("av2-meta").textContent = `Sweep ${data.sweep_ns} ns · Camera ${data.camera_ns} ns · Δt ${data.delta_ns/1e6} ms · ${data.width} × ${data.height} · ${data.boxes.length} cuboid gốc`;
      get("av2-status").textContent = `QC camera ${data.qc.camera_status || data.qc.status} · LiDAR–RGB ${data.qc.cross_sensor_status} · ${data.qc.observed ?? 0} hạt có pixel · Chưa xác minh ánh xạ laser_number sang cảm biến LiDAR vật lý.`;
      draw(data); image();
      options("av2-rain-id",(data.qc.rows||[]).map(r=>[`Rain ID ${r.id}`,r.id]));
      observation();
    } catch (e) {
      if (ticket===generation) get("av2-status").textContent = e.message;
    }
  }
  function switchLog() {
    const log=logs.find(x=>x.log===get("av2-log").value);
    if (!log) return;
    options("av2-sweep",log.sweeps.map((s,i)=>[`${i+1} · ${s}`,s]));
    get("av2-sweep").selectedIndex=Math.floor(log.sweeps.length/2);
    options("av2-camera",log.cameras.map(c=>[c,c]));
    load();
  }
  selector.addEventListener("change", async event => {
    if (selector.value!=="av2-native") {
      ++generation;
      section.hidden=true;
      document.body.classList.remove("av2-active");
      return;
    }
    event.stopImmediatePropagation();
    document.body.classList.add("av2-active");
    section.hidden=false;
    try {
      logs=await request("logs");
      if (section.hidden) return;
      options("av2-log",logs.map(l=>[l.log,l.log]));
      switchLog();
    } catch(e) { get("av2-status").textContent=e.message; }
  }, true);
  get("av2-log").addEventListener("change",switchLog);
  for (const id of ["av2-sweep","av2-camera","av2-seed","av2-rate"]) get(id).addEventListener("change",load);
  get("av2-view").addEventListener("change",image);
  get("av2-rain-id").addEventListener("change",observation);
})();
