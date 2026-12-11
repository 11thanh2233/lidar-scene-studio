/* The synchronized preview and CVAT export share a snapshot token. */
let p1p2Token = null;
let p1p2Ready = false;
let p1p2Report = null;
let p1p2Key = null;
let cyclesTicket = 0;
let proofTicket = 0;
let proofData = null;
let inspectionSelection = null;
let weatherLayout = null;
const weatherFieldsForReplay = new Set(["weather", "v", "rate", "p", "wet", "spray", "rings", "sector", "ghosts"]);
const nativeLayoutFields = new Set(["scene", "mode", "labels", "k", "seed", "p2_policy", "p2_mesh_asset"]);

function weatherLayoutKeys() {
  const layout = new URLSearchParams(), weather = new URLSearchParams();
  const native = nativeDataset();
  for (const [key,value] of new FormData($("f-play"))) {
    if (weatherFieldsForReplay.has(key)) weather.append(key,value);
    else if (!native || nativeLayoutFields.has(key)) layout.append(key,value);
  }
  return {layout: current + "|" + layout + "|" + (playMode()==="manual" ? JSON.stringify(myPicks()) : ""),
          weather: weather.toString()};
}
const inspectionMode=()=>$("p1p2-proof-mode").value;

let av2RainLayers = null;

function drawAv2RainLayers(canvas,view) {
  if (av2RainLayers?.token!==rainToken() || !av2RainLayers) return;
  const ctx=canvas.getContext("2d"), project=projector(view,canvas.width);
  const locate=([x,y,z])=>project.to(x,y,view.three?z:0);
  ctx.save();
  ctx.fillStyle="#79d8ff";
  ctx.strokeStyle="#438fba";
  const points=$("av2-rain-particles").checked,trails=$("av2-rain-trails").checked;
  if(points || trails) for(const value of av2RainLayers.particles) {
    const a=locate(value);
    if(!a) continue;
    if(points) ctx.fillRect(a[0],a[1],1.5,1.5);
    if(trails) {
      const b=locate(value.slice(3));
      if(b) {ctx.beginPath();ctx.moveTo(a[0],a[1]);ctx.lineTo(b[0],b[1]);ctx.stroke();}
    }
  }
  ctx.fillStyle=ctx.strokeStyle="#75ff8d";
  for(const row of av2RainLayers.returns) {
    const hit=locate(row.hit);
    if(!hit) continue;
    if($("av2-rain-hits").checked) ctx.fillRect(hit[0]-2,hit[1]-2,4,4);
    if($("av2-rain-rays").checked) {
      const origin=locate(row.origin);
      if(origin) {ctx.beginPath();ctx.moveTo(origin[0],origin[1]);ctx.lineTo(hit[0],hit[1]);ctx.stroke();}
    }
  }
  ctx.restore();
}

async function loadAv2RainLayers(token) {
  $("av2-rain-layer-status").textContent="Đang tải trường mưa của snapshot…";
  try {
    const data=await api("p1p2/rain-layers?"+new URLSearchParams({token}));
    if(rainToken()!==token) return;
    av2RainLayers={...data,token};
    $("av2-rain-layer-status").textContent=`${data.particles.length} hạt từ mô hình · ${data.returns.length} điểm trả về đã xác minh`;
    pv.render();
  } catch(error) {
    if(rainToken()===token) $("av2-rain-layer-status").textContent=error.message;
  }
}

function p1p2DrawLidarProof(canvas, view) {
  drawAv2RainLayers(canvas,view);
  const row=$("p1p2-proof").open ? selectedObservation() : null;
  if(!row?.lidar_xyz) return;
  const rain=inspectionSelection.type==="rain";
  const [x,y,z] = row.lidar_xyz;
  const lidarReturn=rain && row.lidar_status==="PASS" && rainInspectionAudit()===rainAudit ? row.lidar_return_xyz : null;
  const project=projector(view,canvas.width);
  const locate=([a,b,c])=>project.to(a,b,view.three ? c : 0);
  const point = locate([x,y,row.display_z_above_ground_m ?? z]);
  if (!point) return;
  const context = canvas.getContext("2d");
  context.save();
  context.strokeStyle = "#ffe357";
  context.lineWidth = 3;
  context.beginPath();
  context.arc(point[0],point[1],10,0,Math.PI*2);
  context.stroke();
  if (lidarReturn) {
    const origin = locate(row.display_lidar_origin_xyz ?? row.lidar_origin_xyz ?? [0,0,0]);
    const hit = locate(row.display_lidar_return_xyz ?? lidarReturn);
    if (origin && hit) {
      context.strokeStyle="#75ff8d";
      context.beginPath();
      context.moveTo(origin[0],origin[1]);
      context.lineTo(hit[0],hit[1]);
      context.stroke();
      context.strokeRect(hit[0]-4,hit[1]-4,8,8);
    }
  }
  if(Number.isInteger(row.id)) {
    const isolated=rain && inspectionSelection.token!==p1p2Token;
    const label=(rain ? "Rain ID " : "ID ")+row.id+(isolated ? " · ca kiểm thử" : "");
    const fontSize=14*(window.devicePixelRatio || 1);
    context.font="600 "+fontSize+"px system-ui, sans-serif";
    context.textBaseline="middle";
    const offset=fontSize*.8;
    const lx=Math.max(3,Math.min(point[0]+offset,canvas.width-context.measureText(label).width-3));
    const ly=Math.max(fontSize/2,Math.min(point[1]-offset,canvas.height-fontSize/2));
    context.lineWidth=3;
    context.strokeStyle="#101a20";
    context.strokeText(label,lx,ly);
    context.fillStyle="#ffe357";
    context.fillText(label,lx,ly);
  }
  context.restore();
}

function observationScope() {
  const camera=$("p1p2-camera").value,type=inspectionMode();
  if(type==="object") return {token:p1p2Token,field:null,camera,type,control:$("p2-backend")?.value || "fast"};
  if(!rainScopeIsCurrent() || !rainScope.field) return null;
  return {token:rainScope.token,field:rainScope.field,camera,type,control:rainAudit.control};
}

function objectRowsInScope() {
  if($("p2-backend")?.value==="cycles") return [];
  return proofData?.token===p1p2Token && proofData.camera===$("p1p2-camera").value ? proofData.rows : [];
}

function selectedObservation() {
  const scope=observationScope(),selected=inspectionSelection;
  if(!selected || !scope || Object.keys(scope).some(key=>selected[key]!==scope[key])) return null;
  return scope.type==="rain" ? rainRowsInScope().get(selected.id) :
    objectRowsInScope().find(row=>String(row.id)===selected.id);
}

function selectObservation(id) {
  const scope=observationScope(), key=id==null ? "" : String(id);
  const exists=scope?.type==="rain" ? rainRowsInScope().has(key) :
    scope?.type==="object" && objectRowsInScope().some(row=>String(row.id)===key);
  inspectionSelection=exists ? {...scope,id:key} : null;
  renderProofChoices();
  renderProofSelection();
}

function renderProofChoices(preferFirst=false) {
  const rain=inspectionMode()==="rain", pick=$("p1p2-proof-pick");
  const rows=rain ? filteredRainRows() : objectRowsInScope();
  if(preferFirst && !selectedObservation() && rows.length) {
    inspectionSelection={...observationScope(),id:String(rows[0].id)};
  }
  pick.replaceChildren(new Option("Ch\u1ecdn quan s\u00e1t",""),...rows.map(row=>new Option(
    (rain ? "Rain ID " : "ID ")+row.id+" \u00b7 "+(row.asset ? row.asset+" \u00b7 " : "")+row.status,row.id)));
  pick.value=selectedObservation() ? inspectionSelection.id : "";
}

function imageMatchesSnapshot(photo,token,camera) {
  if(!photo.complete || !photo.currentSrc || !photo.naturalWidth) return false;
  const query=new URL(photo.currentSrc,location.href).searchParams;
  return query.get("token")===token && query.get("camera")===camera && query.get("backend")!=="cycles";
}

function visibleImageRaster(width,height,camera,token,photo) {
  if(!width || !height || !photo.complete || !photo.currentSrc ||
      photo.naturalWidth!==width || photo.naturalHeight!==height ||
      !imageMatchesSnapshot(photo,token,camera)) return null;
  const frame=$("p1p2-rgb-stage").getBoundingClientRect(), image=photo.getBoundingClientRect();
  const scale=Math.min(image.width/width,image.height/height);
  if(!(scale>0)) return null;
  return {left:image.left-frame.left+(image.width-width*scale)/2,
    top:image.top-frame.top+(image.height-height*scale)/2,width:width*scale,height:height*scale,scale};
}

function uvInRaster(uv,width,height) {
  return uv?.length===2 && uv.every(Number.isFinite) &&
    uv[0]>=-.5 && uv[0]<width-.5 && uv[1]>=-.5 && uv[1]<height-.5;
}

function updateInspectionMarkers() {
  const overlay=$("p1p2-rain-overlay"),note=$("p1p2-rain-rgb-note"),marker=$("p1p2-proof-marker");
  overlay.hidden=note.hidden=marker.hidden=true;
  const row=$("p1p2-proof").open ? selectedObservation() : null;
  const pick=inspectionSelection, rain=pick?.type==="rain";
  const validRain=rain && row && rainAudit?.control==="correct" && rainAudit.binding_status==="PASS" &&
    row.field_id===pick.field && row.camera===pick.camera;
  const isolated=validRain && pick.token!==p1p2Token &&
    rainContext?.token===pick.token && rainContext.source_token===p1p2Token;
  const working=$("p1p2-after"), diagnostic=$("p1p2-diagnostic-rgb");
  let showDiagnostic=false;
  if(isolated) {
    const url="/api/p1p2/rgb?"+new URLSearchParams({token:pick.token,camera:pick.camera,kind:"after"});
    if(diagnostic.getAttribute("src")!==url) diagnostic.src=url;
    showDiagnostic=imageMatchesSnapshot(diagnostic,pick.token,pick.camera);
    note.textContent=showDiagnostic ? "Ảnh từ ca kiểm chứng riêng. Quay lại scene trước kiểm thử để xem ảnh đang làm việc." :
      (diagnostic.complete && !diagnostic.naturalWidth ? "Không tải được ảnh kiểm chứng riêng." : "Đang tải ảnh kiểm chứng riêng…");
    note.hidden=false;
  }
  working.hidden=showDiagnostic;
  diagnostic.hidden=!showDiagnostic;
  $("p1p2-after-caption").hidden=showDiagnostic;
  $("p1p2-diagnostic-caption").hidden=!showDiagnostic;
  if(!row || (rain && (!validRain || (pick.token!==p1p2Token && !showDiagnostic)))) return;
  if(!showDiagnostic && $("p2-backend")?.value==="cycles") return;
  const {width,height}=rain ? rainAudit : proofData;
  const raster=visibleImageRaster(width,height,pick.camera,pick.token,showDiagnostic ? diagnostic : working);
  if(!raster) return;
  if(!rain) {
    if(!uvInRaster(row.observed_uv,width,height)) return;
    marker.style.left=(raster.left+(row.observed_uv[0]+.5)*raster.scale)+"px";
    marker.style.top=(raster.top+(row.observed_uv[1]+.5)*raster.scale)+"px";
    marker.hidden=false;
    return;
  }
  Object.assign(overlay.style,{
    left:raster.left+"px",top:raster.top+"px",width:raster.width+"px",height:raster.height+"px",
  });
  const place=(element,uv)=>{
    element.hidden=!uvInRaster(uv,width,height);
    if(element.hidden) return false;
    // UV is measured at pixel centers; the image rectangle starts at the outer edge.
    element.style.left=(100*(uv[0]+.5)/width)+"%";
    element.style.top=(100*(uv[1]+.5)/height)+"%";
    return true;
  };
  const expected=place($("p1p2-rain-expected"),row.expected_uv);
  const observed=place($("p1p2-rain-observed"),row.observed_uv);
  if(!expected && !observed) return;
  const label=$("p1p2-rain-label"),uv=observed ? row.observed_uv : row.expected_uv;
  place(label,uv);
  label.textContent="Rain ID "+row.id;
  label.classList.toggle("rain-label-left",uv[0]>width*.75);
  Object.assign(overlay.dataset,{token:pick.token,field:pick.field,camera:pick.camera,id:pick.id});
  if(!showDiagnostic) note.textContent="D\u1ea5u ki\u1ec3m ch\u1ee9ng m\u01b0a";
  overlay.hidden=note.hidden=false;
}

const p1p2RgbStage=$("p1p2-rgb-stage");
const p1p2RgbImage=$("p1p2-after");
const p1p2DiagnosticImage=$("p1p2-diagnostic-rgb");
for(const image of [p1p2RgbImage,p1p2DiagnosticImage]) {
  image.addEventListener("load",updateInspectionMarkers);
  image.addEventListener("error",updateInspectionMarkers);
}
const p1p2RgbObserver=new ResizeObserver(updateInspectionMarkers);
p1p2RgbObserver.observe(p1p2RgbStage);
p1p2RgbObserver.observe(p1p2RgbImage);
p1p2RgbObserver.observe(p1p2DiagnosticImage);

function renderProofSelection() {
  const row=$("p1p2-proof").open ? selectedObservation() : null;
  const panel=$("p1p2-mentor");
  if(inspectionMode()==="rain") {
    const audit=rainInspectionAudit();
    renderRainMentor(panel,row,audit,inspectionSelection,audit!==rainAudit);
  } else {
    renderObjectMentor(panel,row,proofData,inspectionSelection);
  }
  updateInspectionMarkers();
  paintInspectionCrop(row);
  pv.render();
}

async function p1p2LoadProof() {
  const ticket=++proofTicket;
  const camera=$("p1p2-camera").value,token=p1p2Token;
  if(!selectedObservation()) inspectionSelection=null;
  renderProofChoices();
  renderProofSelection();
  if(!$("p1p2-proof").open || !token || !camera) return;
  if(inspectionMode()==="rain") {
    await loadRainLab();
    return;
  }
  if($("p2-backend")?.value==="cycles") return;
  if(proofData?.token===token && proofData.camera===camera) {
    renderProofChoices(true);
    renderProofSelection();
    return;
  }
  try {
    const data=await api("p1p2/proof?"+new URLSearchParams({token,camera,objects_only:"1"}));
    if(ticket!==proofTicket || token!==p1p2Token || camera!==$("p1p2-camera").value || inspectionMode()!=="object") return;
    proofData={...data,token,camera};
    renderProofChoices(true);
    renderProofSelection();
  } catch(error) {
    if(ticket===proofTicket) $("p1p2-proof-crop-status").textContent="NOT_VERIFIED \u00b7 "+error.message;
  }
}

$("p1p2-proof").addEventListener("toggle",p1p2LoadProof);
$("p1p2-proof-pick").addEventListener("change",event=>selectObservation(event.target.value));
$("p1p2-proof-mode").addEventListener("change",()=>{
  ++rainEntry;
  inspectionSelection=null;
  const rain=inspectionMode()==="rain", layer=$("rain-lab-layer");
  $("rain-lab").hidden=!rain;
  for(const option of layer.options) option.hidden=!rain && !["after","original"].includes(option.value);
  if(!rain && !["after","original"].includes(layer.value)) layer.value="after";
  p1p2LoadProof();
});
const meshControls = $("p2-backend") ? document.createElement("div") : null;
if (meshControls) {
  meshControls.hidden = true;
  meshControls.innerHTML = '<label>Xe <select aria-label="ID xe"></select></label> ' +
    '<label>G?c xoay (??) <input type="number" value="2" step="1" aria-label="G?c xoay"></label> ' +
    '<button type="button" data-action="add">Th?m xe</button> ' +
    '<button type="button" data-action="move">Di chuy?n xe</button> ' +
    '<button type="button" data-action="rotate">Xoay xe</button> ' +
    '<button type="button" data-action="delete">X?a xe</button>';
  $("p1p2-object-summary").after(meshControls);
  meshControls.addEventListener("click", event => {
    const action = event.target.dataset.action;
    if (!action || !p1p2Report?.review_only) return;
    $("p2-mesh-delete").value = "0";
    runPlay(false, {p2_mesh_from:p1p2Token,p2_mesh_action:action,
      p2_mesh_id:meshControls.querySelector("select").value,
      p2_mesh_yaw_deg:meshControls.querySelector("input").value});
  });
}

function meshReviewSelected() {
  return $("p2-mesh-delete") && playMode() === "p1" &&
    ($("p2-policy").value === "mesh_review" ||
      [...$("p2-mesh-asset").options].some(option => !option.disabled && option.dataset.label === $("p-label").value));
}

let nativePreviousControls = null;
const nativeDataset = () => datasets.find(d => d.name === current && d.native);

function configureNativeControls() {
  const native = nativeDataset();
  const form = $("f-play");
  const modes = [...form.querySelectorAll('[name="mode"]')];
  const controls = [
    ...["p-x-push", "p-x-zip"].map($)
  ].filter(Boolean);
  if (native) {
    if (!nativePreviousControls) {
      nativePreviousControls = {mode:playMode(), weather:$("p-weather").value,
        countMax:$("p-k").max,count:$("p-k").value,policy:$("p2-policy").value,
        spray:$("p-spray").value,
        controls:controls.map(control=>[control,control.disabled,control.title])};
      modes.find(input=>input.value==="none").checked=true;
      $("p-k").max="10";
      $("p2-policy").value="strict";
    }
    for (const control of controls) {
      control.disabled=true;
      control.title=native.synthetic_capability;
    }
  } else if (nativePreviousControls) {
    for (const [control,disabled,title] of nativePreviousControls.controls) {
      control.disabled=disabled;
      control.title=title;
    }
    modes.find(input=>input.value===nativePreviousControls.mode).checked=true;
    $("p-weather").value=nativePreviousControls.weather;
    $("p-k").max=nativePreviousControls.countMax;
    $("p2-policy").value=nativePreviousControls.policy;
    $("p-k").value=nativePreviousControls.count;
    $("p-spray").value=nativePreviousControls.spray;
    nativePreviousControls=null;
  }
}

window.addEventListener("studio-dataset-change", () => {
  ++playTicket;
  clearTimeout(playTimer);
  configureNativeControls();
  p1p2Reset();
});

function p1p2Expected() {
  if (nativeDataset()) return true;
  if (playMode() === "b0" && $("p2-mesh-asset")?.value) return true;
  if (playMode() === "p1") return true;
  if (playMode() !== "manual") return false;
  if (manualMeshesEnabled()) return true;
  const weather = $("p-weather").value;
  if (weather === "rain") return Boolean($("p2-mesh-delete"));
  if (weather !== "none") return false;
  const objects = myPicks();
  const meshes = new Set([...$("p-label").options].filter(o => o.dataset.mesh === "1").map(o => o.value));
  return objects.length > 0 && objects.every(p =>
    (p1p2PhotoClasses.has(p.label) || meshes.has(p.label)) && !p.free && !p.pose && !p.size && p.track == null);
}

function p1p2FormKey() {
  const positions = playMode() === "manual" ? JSON.stringify(myPicks()) : "";
  return current + "|" + new URLSearchParams(new FormData($("f-play"))).toString() + "|" + positions;
}

function p1p2Reset() {
  ++cyclesTicket;
  ++proofTicket;
  proofData = inspectionSelection = null;
  av2RainLayers=null;
  $("av2-rain-layers").hidden=$("av2-rgb-layers").hidden=true;
  $("p1p2-cuboids").parentElement.hidden=false;
  clearRainLab();
  $("p1p2-proof-marker").hidden = true;
  $("p1p2-proof-pick").replaceChildren();
  $("p1p2-proof-crop-status").textContent = "";
  if (meshControls) meshControls.hidden = true;
  if ($("p2-mesh-delete")) {
    const visibility = meshReviewSelected() ? "hidden" : "";
    $("p-c1").style.visibility = $("p-list").style.visibility = visibility;
  }
  if ($("p2-backend")) {
    $("p2-backend").value = "fast";
    $("p2-backend-field").hidden = true;
    $("p2-backend-status").hidden = true;
  }
  p1p2Token = null;
  p1p2Ready = false;
  p1p2Report = null;
  p1p2Key = null;
  $("p1p2-panel").hidden = !p1p2Expected();
  $("p1p2-after-caption").textContent = "RGB sau P1 + P2";
  $("p1p2-after").alt = "Ảnh camera sau chèn";
  $("p1p2-insertion-legend").hidden = false;
  $("p1p2-native-legend").hidden = true;
  $("p1p2-images").hidden = true;
  $("p1p2-approve").disabled = true;
  $("p1p2-reject").disabled = false;
  $("p1p2-visual-status").textContent = "Chưa duyệt ảnh.";
  for (const id of ["p1p2-before", "p1p2-after"]) $(id).removeAttribute("src");
  for (const id of ["p1p2-camera", "p1p2-details", "p1p2-object-summary", "p-x-links"]) $(id).replaceChildren();
  $("p1p2-camera-status").textContent = "";
  $("p1p2-status").textContent = "Đang chờ kết quả P1–P2.";
  $("p-x-msg").textContent = "";
}

async function p1p2ShowCamera() {
  const ticket = ++cyclesTicket;
  const camera = $("p1p2-camera").value;
  if (weatherLayout?.token === p1p2Token && camera) weatherLayout.camera = camera;
  const report = p1p2Report;
  if (!p1p2Token || !report?.cameras[camera]) {
    $("p1p2-images").hidden = true;
    return;
  }
  const params = new URLSearchParams({ token: p1p2Token, camera });
  const url = "/api/p1p2/rgb?" + params + "&kind=";
  const kind = $("p1p2-cuboids").checked ? "overlay" : "after";
  if (report.cameras[camera].unavailable) {
    $("p1p2-camera-status").textContent = report.cameras[camera].unavailable;
    $("p1p2-images").hidden = true;
    p1p2LoadProof();
    return;
  }
  $("p1p2-before").src = url + "original";
  $("p1p2-after").src = url + kind;
  updateInspectionMarkers();
  $("p1p2-images").hidden = false;
  p1p2LoadProof();
  const counts = report.per_camera[camera];
  $("p1p2-camera-status").textContent =
    camera + " có RGB cho " + (counts.visible + counts.partial) + "/" + report.synthetic_count +
    " vật thể đã chèn · Hiện rõ " + counts.visible + " · Che một phần " + counts.partial +
    " · Che hoàn toàn " + counts.fully_occluded + " · Ngoài khung " + counts.out_of_view +
    " · Lỗi " + counts.failed;
  const rows = report.records.filter(row => row.camera === camera).sort((a, b) => a.object_id - b.object_id);
  $("p1p2-details").replaceChildren(...rows.map((row, index) => {
    const line = document.createElement("p");
    const box = row.box;
    const pose = [box.x, box.y, box.z].map(n => n.toFixed(2)).join(", ");
    const status = {
      OUT_OF_VIEW: "Ngoài khung hình",
      NO_OCCLUSION_DETECTED: "Hiện rõ",
      PARTIALLY_OCCLUDED_ESTIMATED: "Che một phần",
      FULLY_OCCLUDED_ESTIMATED: "Che hoàn toàn",
      UNCERTAIN_FOREGROUND: "Hiện rõ, biên tiền cảnh chưa chắc chắn",
      NOT_RENDERED: "Chưa ghép RGB"
    }[row.visibility_status || row.status];
    line.textContent = "Vật chèn #" + (index + 1) + " · " + (row.asset || row.class) + " · ID " + row.object_id +
      " · (" + pose + ") m · " + (row.reason || status || row.status);
    if (row.occluded) line.textContent += " · Che " + Math.round(row.occlusion_fraction * 100) + "%";
    if (row.visible_pixels != null) line.textContent += " · " + row.visible_pixels + " pixel RGB có mask";
    if (row.rgb_changed_pixels != null) line.textContent += " · " + row.rgb_changed_pixels + " pixel đổi màu";
    if (row.truncated) line.textContent += " · Bị cắt bởi khung hoặc mặt phẳng gần";
    if (row.uncertain_foreground_pixels) line.textContent += " · Giữ RGB gốc ở " + row.uncertain_foreground_pixels + " pixel biên chưa chắc chắn";
    return line;
  }));
  if (!report.native_dataset && report.review_only && $("p2-backend")) {
    const status = $("p2-backend-status");
    status.hidden = $("p2-backend").value !== "cycles";
    if (status.hidden) return;
    if (!report.cameras[camera].changed) {
      status.textContent = "Camera này chưa có vùng RGB hợp lệ để chạy Cycles.";
      return;
    }
    status.textContent = "Đang render Cycles CPU. Ảnh xem nhanh vẫn hiển thị.";
    try {
      const result = await api("p1p2/cycles?" + params);
      if (ticket !== cyclesTicket) return;
      if (result.status !== "READY") {
        status.textContent = "Cycles bỏ qua camera. " + result.reason;
        return;
      }
      $("p1p2-after").src = url + kind + "&backend=cycles";
      status.textContent = "Cycles CPU · " + (result.cached ? "dùng bộ nhớ đệm" :
        result.wall_seconds.toFixed(1) + " s · " + Math.round(result.sampled_peak_rss_mib) + " MiB");
    } catch (error) {
      if (ticket === cyclesTicket) status.textContent = "Cycles gặp lỗi. " + error.message;
    }
  }
}

function p1p2ShowCoverage(report) {
  const objects = new Map();
  for (const row of report.records) {
    if (!objects.has(row.object_id)) objects.set(row.object_id, { label: row.asset || row.class, cameras: [], reasons: new Set() });
    const item = objects.get(row.object_id);
    if (row.asset) item.label = row.asset;
    if (row.status === "RENDERED_REVIEW_ONLY" || row.visible_pixels > 0) item.cameras.push(row.camera);
    const reason = row.reason || "";
    if (reason.includes("NO_VERIFIED_SAVED_MASK")) item.reasons.add("thiếu mask donor đã kiểm tra");
    if (/GEOMETRY|VIEW_ANGLE|CROSSES_NEAR_PLANE/.test(reason)) item.reasons.add("góc chiếu không tương thích");
    if (/GROUND|WHEEL/.test(reason)) item.reasons.add("chưa xác minh được tiếp xúc mặt đường");
    if (reason.includes("WEATHER_OR_DARK")) item.reasons.add("thời tiết hoặc ánh sáng chưa được hỗ trợ");
    if (row.status === "FULLY_OCCLUDED_ESTIMATED") item.reasons.add("bị che khuất");
    if (row.reason && report.native_dataset) item.reasons.add(row.reason);
    if (row.status === "NOT_RENDERED" && !item.reasons.size) item.reasons.add("chưa đạt kiểm tra RGB");
  }
  const summary = $("p1p2-object-summary");
  summary.replaceChildren();
  if (!objects.size) return;
  const list = document.createElement("ul");
  for (const [index, item] of [...objects].sort((a, b) => a[0] - b[0])) {
    const line = document.createElement("li");
    line.textContent = "#" + index + " " + item.label + " · " + (item.cameras.length
      ? "RGB " + item.cameras.join(", ")
      : "Chỉ có LiDAR (" + ([...item.reasons].join(", ") || "ngoài khung camera") + ")");
    list.append(line);
  }
  summary.append(list);
}

async function p1p2Start(token, ticket) {
  if (ticket !== playTicket || !p1p2Expected()) return;
  if (!token) {
    $("p1p2-status").textContent = "Không có snapshot RGB đồng bộ cho lần đặt này.";
    return;
  }
  p1p2Token = token;
  p1p2Key = p1p2FormKey();
  try {
    const report = await api("p1p2/render?token=" + encodeURIComponent(token));
    if (ticket !== playTicket || token !== p1p2Token || p1p2Key !== p1p2FormKey()) return;
    p1p2Report = report;
    if (report.native_dataset && report.weather.model === "rain") {
      $("av2-rain-layers").hidden = false;
      loadAv2RainLayers(token);
    }
    const keys = weatherLayoutKeys();
    const retainedCamera = weatherLayout?.layout === keys.layout && weatherLayout.weather !== keys.weather
      ? weatherLayout.camera : (report.native_dataset ? $("p1p2-panel").dataset.av2Camera : null);
    weatherLayout = (token.startsWith("mesh-review-") || report.native_dataset) && !report.diagnostic_mode
      && (!report.native_dataset || report.synthetic_count || playMode() === "none")
      ? {...keys,token} : null;
    $("p1p2-panel").hidden = false;
    if (!report.native_dataset && report.review_only && !report.manual_mesh) {
      $("p2-mesh-delete").disabled = false;
      meshControls.hidden = false;
      meshControls.querySelector("select").replaceChildren(...report.poses.map(p =>
        new Option("#" + p.object_id + " " + p.asset,p.object_id)));
      for (const button of meshControls.querySelectorAll("button")) {
        button.disabled = button.dataset.action === "add" ? report.synthetic_count >= 6 : !report.synthetic_count;
      }
      $("p2-backend-field").hidden = !report.synthetic_count || ["fog","rain"].includes(report.weather?.model);
      $("p1p2-reject").disabled = !report.synthetic_count;
    }
    if (report.manual_mesh || report.native_dataset) $("p1p2-reject").disabled = true;
    p1p2ShowCoverage(report);
    p1p2Ready = report.export_review_allowed === true && report.visual_qc === "APPROVED_FOR_REVIEW";
    $("p1p2-approve").disabled = !report.export_review_allowed || report.visual_qc === "REJECTED";
    if (report.review_only) {
      $("p1p2-visual-status").textContent = report.export_block_reason ||
        (p1p2Ready ? "Đã duyệt ảnh Fast Preview. Có thể xuất CVAT để kiểm duyệt." :
          "CVAT dùng ảnh Fast Preview. Hãy kiểm tra sáu camera rồi bấm Duyệt tất cả camera.");
      $("p-x-msg").textContent = report.export_block_reason ||
        (p1p2Ready ? "Lượt này đã sẵn sàng để xuất CVAT." :
          "Hãy bấm Duyệt tất cả camera ở mục Camera 2D trước khi xuất.");
    }
    if (report.manual_mesh) {
      $("p1p2-visual-status").append(" ",el("a",{
        href:"/api/p1p2/manual-evidence?" + new URLSearchParams({token}),
        textContent:"Tải bằng chứng LiDAR, RGB, mask và depth"
      }));
    }
    const cam = Object.entries(report.cameras);
    const requested = report.requested_objects ?? report.requested_count;
    const pairs = Object.values(report.per_camera || {});
    const classes = Object.entries(report.committed_by_class || {})
      .map(([name, count]) => name + " " + count).join(", ");
    const shortfall = report.shortfall ?? Math.max(0, requested - report.synthetic_count);
    const reasons = {
      p2_wrong_lane_heading: "lệch hướng làn",
      p2_lane_unverified: "chưa xác định được hướng làn",
      p2_ground_contact: "tiếp xúc mặt đường",
      p2_early_geometry: "góc chụp hoặc chiếu bánh trên RGB",
      p2_rgb_precommit: "kiểm tra RGB đa camera",
      p2_target_surface: "bề mặt đường",
      overlap: "chồng lấn",
      off_road: "ngoài vùng chạy xe",
      dz: "lệch cao độ"
    };
    const rejected = Object.entries(report.placement_rejections || {})
      .sort((a, b) => b[1] - a[1]).slice(0, 3)
      .map(([key, count]) => (reasons[key] || key) + " (" + count.toLocaleString("vi") + ")");
    $("p1p2-status").textContent =
      "Yêu cầu " + report.requested_objects + " vật thể · " +
      "Đã chèn vào LiDAR " + report.synthetic_count + " vật thể · " +
      "RGB tổng 6 camera " + (report.rendered_unique_objects ?? 0) + "/" +
      report.requested_objects + " vật thể khác nhau. " +
      (["fog","rain"].includes(report.weather?.model) ? "Ảnh mưa/sương mô phỏng bằng Fast Preview. " : "") +
      (report.asset_counts ? Object.entries(report.asset_counts)
        .map(([name,n])=>name+" × "+n).join(", ") + (report.synthetic_count ? ". " : "") :
        (classes ? "Theo lớp " + classes + ". " : "")) +
      (shortfall ? "Còn thiếu " + shortfall + " vật thể sau khi tìm vị trí đạt kiểm tra." : "") +
      (report.prefer_variety && report.eligible_poses_by_asset
        ? " Tự chọn ưu tiên đa dạng. Có vị trí qua kiểm tra mặt đường và va chạm cho " +
          Object.values(report.eligible_poses_by_asset).filter(n => n > 0).length + "/" +
          Object.keys(report.eligible_poses_by_asset).length + " mẫu trước khi kiểm tra RGB." : "") +
      (rejected.length ? " Các lý do loại vị trí nhiều nhất: " + rejected.join(", ") + "." : "") +
      (report.p2_preflight?.pool_error ? " " + report.p2_preflight.pool_error + "." : "") +
      " Che hoàn toàn " + report.fully_occluded_object_camera_pairs +
      " cặp vật thể–camera. Chưa ghép " + pairs.reduce((n, c) => n + c.failed, 0) + " cặp." +
      (report.status === "P2_ERROR" || (!report.fixed_preview && report.errors.length)
        ? " " + report.errors.slice(0, 3).join(" | ") : "");
    $("p1p2-camera").replaceChildren(...cam.map(([name]) => {
      const option = document.createElement("option");
      option.value = name;
      const counts = report.per_camera?.[name];
      const count = (counts?.visible || 0) + (counts?.partial || 0);
      option.textContent = counts ? name + " · " + count + " RGB" : name;
      return option;
    }));
    const available = cam.filter(([, camera]) => !camera.unavailable);
    if (available.length) {
      const cameraCount = name => (report.per_camera?.[name]?.visible || 0) + (report.per_camera?.[name]?.partial || 0);
      const visible = available.filter(([, c]) => c.changed).sort(([a], [b]) => cameraCount(b) - cameraCount(a))[0] ||
        available.find(([, c]) => c.overlay !== c.after) || available[0];
      $("p1p2-camera").value = retainedCamera && available.some(([name]) => name === retainedCamera) ? retainedCamera : visible[0];
    }
    if (available.length) p1p2ShowCamera();
    else $("p1p2-camera-status").textContent = "Khung n?y kh?ng c? ?nh camera ??t gi?i h?n ??ng b?.";
  } catch (error) {
    if (ticket === playTicket && token === p1p2Token) $("p1p2-status").textContent = error.message;
  }
}

$("p1p2-camera").addEventListener("change", () => {
  if (p1p2Report?.native_dataset) $("p1p2-panel").dataset.av2Camera = $("p1p2-camera").value;
  p1p2ShowCamera();
});
$("p1p2-cuboids").addEventListener("change", p1p2ShowCamera);
for(const id of ["av2-native-boxes","av2-synthetic-boxes","av2-instance-boxes"])
  $(id).addEventListener("change",p1p2ShowCamera);
for(const id of ["av2-rain-particles","av2-rain-trails","av2-rain-hits","av2-rain-rays"])
  $(id).addEventListener("change",()=>pv.render());
$("p2-backend")?.addEventListener("change", p1p2ShowCamera);

if ($("p2-mesh-delete")) {
  $("f-play").addEventListener("change", (event) => {
    const flag = $("p2-mesh-delete");
    const asset = $("p2-mesh-asset");
    if (event.target === asset && ["Fuel_Truck","French_Delivery_Van","Fabienne_Percy_001"].includes(asset.value)) {
      $("p2-policy").value = "mesh_review";
    }
    flag.disabled = !meshReviewSelected();
    if (event.target.id === "p2-policy" && meshReviewSelected()) {
      if (!$("p-label").value) $("p-label").value = "truck";
      flag.value = "0";
    }
    updateSyntheticAssetMenu();
    $("p2-find-frame").disabled = !meshReviewSelected() || Boolean(nativeDataset());
  });
  $("p-reroll").addEventListener("click", () => { $("p2-mesh-delete").value = "0"; });
}

$("p1p2-approve").addEventListener("click", async () => {
  const token = p1p2Token, key = p1p2Key;
  if (!token || !p1p2Report?.export_review_allowed) return;
  if (p1p2Report.review_only && $("p2-backend").value !== "fast") {
    $("p2-backend").value = "fast";
    p1p2ShowCamera();
    $("p1p2-visual-status").textContent = "Đã chuyển sang ảnh Fast Preview dùng để xuất CVAT. Kiểm tra ảnh rồi bấm duyệt.";
    return;
  }
  if (!confirm("Bạn đã kiểm tra hình dáng, che khuất và tiếp xúc mặt đường của xe chèn trên tất cả camera?")) return;
  try {
    await api("p1p2/review", { token, decision: "approve" });
    if (token !== p1p2Token || key !== p1p2FormKey()) return;
    p1p2Ready = true;
    if (p1p2Report?.native_dataset) {
      $("p1p2-visual-status").replaceChildren(el("a",{textContent:"Tải gói CVAT kiểm duyệt (AV2)",
        href:"/api/p1p2/av2-cvat?"+new URLSearchParams({token})}));
      return;
    }
    $("p1p2-visual-status").textContent = "Đã duyệt ảnh xem trước. Có thể xuất CVAT để kiểm duyệt.";
    $("p-x-msg").textContent = "Lượt này đã sẵn sàng để xuất CVAT.";
  } catch (error) {
    if (token === p1p2Token && key === p1p2FormKey()) $("p1p2-visual-status").textContent = error.message;
  }
});

$("p1p2-reject").addEventListener("click", async () => {
  if (meshReviewSelected() && p1p2Report?.review_only) {
    $("p2-mesh-delete").value = "1";
    schedulePlay();
    return;
  }
  const token = p1p2Token;
  $("p1p2-reject").disabled = true;
  $("p1p2-approve").disabled = true;
  p1p2Ready = false;
  if (token && p1p2Report) {
    try {
      await api("p1p2/review", { token, decision: "reject" });
    } catch (error) {
      if (token === p1p2Token) {
        $("p1p2-visual-status").textContent = error.message;
        $("p1p2-reject").disabled = false;
      }
      return;
    }
  }
  if (token !== p1p2Token) return;
  $("p-none").checked = true;
  $("p-weather").value = "none";
  $("p-none").dispatchEvent(new Event("change", { bubbles: true }));
});


$("p1p2-random-scene").addEventListener("click", async () => {
  const button = $("p1p2-random-scene");
  if (nativeDataset()) {
    await runPlay(true);
    return;
  }
  const label = $("p-label").value;
  const mixedMesh = !label && manualMeshesEnabled();
  if (playMode() !== "p1" || (!mixedMesh && !meshReviewSelected() &&
      ($("p-weather").value !== "none" || (label && !p1p2PhotoClasses.has(label))))) {
    $("p-status").textContent = "Chọn P1 ngẫu nhiên, trời quang và lớp hỗ trợ RGB để thử scene ngẫu nhiên.";
    return;
  }
  if (!$("p-scene").value) return;
  button.disabled = true;
  try {
    await runPlay(true);
  } finally {
    button.disabled = false;
  }
});
