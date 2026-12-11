let rainAudit=null, rainRequest=0, inspectionCrop=0;
let rainContext=null, rainEntry=0;
let rainSetup=null;
let rainScope=null, rainRows=new Map(), rainPending=null;
let rainTrustedAudit=null, rainRestoreState=null, rainControlTicket=0;

function rainInspectionAudit() {
  if(rainAudit?.control==="id" && rainAudit.diagnostic?.kind==="identity" &&
      rainTrustedAudit?.binding_status==="PASS" &&
      rainTrustedAudit.field_id===rainAudit.field_id && rainTrustedAudit.buffer_sha256===rainAudit.buffer_sha256) {
    return rainTrustedAudit;
  }
  return rainAudit;
}
const rainToken=()=>rainContext?.token || p1p2Token;
const rainFields=["rain-lab-search","rain-lab-filter","rain-lab-hit","rain-lab-layer"];
const rainNum=n=>n==null ? "—" : n.toFixed(3);
const rainPrecise=n=>n==null ? "—" : n.toFixed(7);
const rainVec=v=>v?.map(rainNum).join(", ") ?? "—";

function rainScopeIsCurrent() {
  return !!rainScope && rainScope.token===rainToken() && rainScope.camera===$("p1p2-camera").value;
}

function rainRowsInScope() {
  return rainScopeIsCurrent() ? rainRows : new Map();
}

function resetRainObservation(scope=null) {
  ++rainRequest;
  rainScope=scope;
  rainPending=rainAudit=null;
  if(inspectionSelection?.type==="rain") inspectionSelection=null;
  rainTrustedAudit=rainRestoreState=null;
  ++rainControlTicket;
  rainRows=new Map();
  renderRainFault();
  $("rain-lab-export").hidden=true;
  $("rain-lab-rgb-link").hidden=true;
  $("rain-lab-relations").textContent="";
  renderProofChoices();
  renderProofSelection();
}

function clearRainLab() {
  rainSetup?.abort();
  rainSetup=null;
  ++rainRequest; ++inspectionCrop; ++rainEntry;
  rainContext=null;
  $("rain-lab-mode").textContent="";
  $("rain-lab-return").hidden=true;
  $("rain-lab-rgb-link").hidden=true;
  resetRainObservation();
  $("rain-lab-export").hidden=true;
  $("rain-lab-relations").textContent="";
  $("rain-lab-status").textContent="NOT_VERIFIED";
}

function loadRainLab(control=null,force=false) {
  const camera=$("p1p2-camera").value,token=rainToken();
  if(!rainScopeIsCurrent()) resetRainObservation({token,camera,field:null});
  if(!$("p1p2-proof").open || inspectionMode()!=="rain" || !token || !camera || !p1p2Report?.review_only) return;
  if(control===null) {
    if(rainPending) return rainPending.promise;
    if(rainAudit) return;
    control="correct";
  }
  if(!force && control==="correct" && rainPending?.control==="correct") return rainPending.promise;
  if(!force && control==="correct" && rainAudit?.control==="correct") return;
  const scope=rainScope,ticket=++rainRequest;
  const promise=fetchRainAudit(scope,ticket,control);
  rainPending={control,promise};
  return promise;
}

async function fetchRainAudit(scope,ticket,control) {
  const {token,camera}=scope;
  $("rain-lab-status").textContent="\u0110ang ki\u1ec3m ch\u1ee9ng\u2026";
  try {
    const result=await api("p1p2/rain-proof?"+new URLSearchParams({token,camera,control}),undefined,AbortSignal.timeout(45000));
    const data={...result,control};
    if(ticket!==rainRequest || scope!==rainScope || !rainScopeIsCurrent() || inspectionMode()!=="rain") return;
    if(control==="replay") {
      $("rain-lab-status").textContent=data.status+" · "+JSON.stringify(data.exact || data.reason);
      return;
    }
    const previousId=inspectionSelection?.id;
    if(control==="correct") {
      rainTrustedAudit=data.binding_status==="PASS" ? data : null;
    } else if(!rainRestoreState) {
      rainRestoreState={id:previousId ?? null,field:scope.field};
    }
    const sameField=scope.field===data.field_id;
    if(!sameField) inspectionSelection=null;
    scope.field=data.binding_status==="PASS" ? data.field_id : null;
    rainAudit=data;
    const inspected=rainInspectionAudit();
    rainRows=new Map((scope.field ? inspected.rows : []).filter(r=>r.field_id===scope.field&&r.camera===camera)
      .map(row=>[String(row.id),row]));
    renderRainFault();
    const metric=data.errors;
    $("rain-lab-status").textContent=metric ?
      (data.controlled ? "Ca kiểm soát · " : "") + camera +
      " · QC ảnh " + data.camera_status + " · " + data.observed + "/" + data.generated +
      " hạt có RGB · " + data.cross_sensor_matches + " cặp LiDAR–RGB đã kiểm chứng" :
      data.status + " · " + (data.reason || "Chưa có quan sát đủ điều kiện");
    if(control!=="correct") {
      $("rain-lab-status").textContent="\u0110\u1ed1i ch\u1ee9ng "+data.status+" \u00b7 "+(data.reason || camera);
    }
    $("rain-lab-export").href="/api/p1p2/rain-export?"+new URLSearchParams({token,camera});
    $("rain-lab-export").hidden=!data.field_id;
    $("rain-lab-rgb-link").href="/api/p1p2/rgb?"+new URLSearchParams({token,camera,kind:"after"});
    $("rain-lab-rgb-link").hidden=!data.field_id;
    const relations=data.mesh_relations;
    $("rain-lab-relations").textContent=relations ?
      "Hạt liên quan mesh · trước "+relations.IN_FRONT+" · sau "+relations.BEHIND
      +" · vùng ngưỡng "+relations.DEPTH_MARGIN+" · gần viền "+relations.NEAR_SILHOUETTE
      +" · tia LiDAR bảo vệ "+data.lidar_protected : "";
    const restore=control==="correct" ? rainRestoreState : null;
    let id=restore ? (restore.field===data.field_id ? restore.id : null) : sameField ? previousId : null;
    if(control==="id" && inspected!==data) id=data.diagnostic.original;
    if(restore) rainRestoreState=null;
    selectObservation(id);
  } catch(error) {
    if(ticket===rainRequest) {
      resetRainObservation(scope);
      $("rain-lab-status").textContent="NOT_VERIFIED \u00b7 "+(error.name==="TimeoutError" ? "Kiểm chứng camera quá 45 giây. Hãy thử lại." : error.message);
    }
  } finally {
    if(ticket===rainRequest) rainPending=null;
  }
}

function filteredRainRows() {
  const search=$("rain-lab-search").value.trim();
  const status=$("rain-lab-filter").value, hit=$("rain-lab-hit").value;
  const selected=selectedObservation();
  return [...rainRowsInScope().values()].filter(r=>
    r===selected || ((!search || String(r.id).includes(search)) &&
      (!status || r.status===status) && (!hit || r.lidar_status===hit)))
    .sort((a,b)=>Number(!!b.observed_uv)-Number(!!a.observed_uv));
}

function paintInspectionCrop(row) {
  const ticket=++inspectionCrop,canvas=$("p1p2-proof-crop"),message=$("p1p2-proof-crop-status");
  const ctx=canvas.getContext("2d");
  canvas.hidden=true;
  ctx.clearRect(0,0,canvas.width,canvas.height);
  const pick=inspectionSelection, rain=inspectionMode()==="rain";
  if(!row || !pick) {
    const reason=rain && rainAudit?.reason==="NO_TIMESTAMPED_RAIN" ?
      "Snapshot n\u00e0y ch\u01b0a c\u00f3 buffer m\u01b0a. Ch\u1ecdn m\u1ed9t ca ki\u1ec3m ch\u1ee9ng m\u01b0a." :
      !rain && $("p2-backend")?.value==="cycles" ?
      "C\u1ea7n Xem nhanh \u0111\u1ec3 \u0111\u1ed1i chi\u1ebfu buffer v\u1eadt th\u1ec3." :
      !rain && proofData && !objectRowsInScope().length ?
      "Kh\u00f4ng c\u00f3 quan s\u00e1t v\u1eadt th\u1ec3 h\u1ee3p l\u1ec7 cho camera n\u00e0y." :
      "Ch\u1ecdn quan s\u00e1t c\u1ee7a camera hi\u1ec7n t\u1ea1i.";
    message.textContent=reason;
    return;
  }
  const dims=rain ? rainInspectionAudit() : proofData;
  const expected=uvInRaster(row.expected_uv,dims.width,dims.height) && (rain || row.depth>0);
  const observed=uvInRaster(row.observed_uv,dims.width,dims.height);
  const layer=$("rain-lab-layer").value,rgb=["after","original"].includes(layer);
  if(!observed && (!expected || !rgb)) {
    message.textContent=expected ?
      "Kh\u00f4ng c\u00f3 pixel ghi nh\u1eadn trong buffer n\u00e0y \u0111\u1ec3 ph\u00f3ng \u0111\u1ea1i." :
      "Quan s\u00e1t n\u1eb1m ngo\u00e0i khung ho\u1eb7c kh\u00f4ng c\u00f3 \u0111i\u1ec3m chi\u1ebfu h\u1ee3p l\u1ec7.";
    return;
  }
  const image=new Image(),center=observed ? row.observed_uv : row.expected_uv;
  const params=new URLSearchParams({token:pick.token,camera:pick.camera,kind:layer});
  message.textContent="\u0110ang t\u1ea3i v\u00f9ng ph\u00f3ng \u0111\u1ea1i\u2026";
  const current=()=>ticket===inspectionCrop && pick===inspectionSelection && selectedObservation()===row;
  image.onload=()=>{
    if(!current()) return;
    if(image.naturalWidth!==dims.width || image.naturalHeight!==dims.height) {
      message.textContent="K\u00edch th\u01b0\u1edbc \u1ea3nh kh\u00f4ng kh\u1edbp buffer quan s\u00e1t.";
      return;
    }
    const left=center[0]+.5-50,top=center[1]+.5-30;
    ctx.drawImage(image,left,top,100,60,0,0,300,180);
    const crop=uv=>[3*(uv[0]+.5-left),3*(uv[1]+.5-top)];
    if(expected) {
      const [u,v]=crop(row.expected_uv);
      ctx.strokeStyle="#51e4f6";ctx.lineWidth=2;ctx.strokeRect(u-5,v-5,10,10);
    }
    if(observed) {
      const [u,v]=crop(row.observed_uv);
      ctx.strokeStyle="#ffe357";ctx.lineWidth=2;
      ctx.beginPath();ctx.arc(u,v,4,0,2*Math.PI);ctx.stroke();
    }
    canvas.hidden=false;
    message.textContent=!observed ?
      "Ch\u1ec9 c\u00f3 v\u1ecb tr\u00ed chi\u1ebfu d\u1ef1 ki\u1ebfn, ch\u01b0a c\u00f3 pixel quan s\u00e1t." :
      rain && rainAudit.control!=="correct" ?
      "\u1ea2nh / buffer g\u1ed1c. B\u1ea3n sao l\u1ed7i hi\u1ec3n th\u1ecb trong v\u00f9ng \u0111\u1ed1i ch\u1ee9ng khi c\u00f3." : "";
  };
  image.onerror=()=>{
    if(current()) message.textContent="Kh\u00f4ng t\u1ea3i \u0111\u01b0\u1ee3c \u1ea3nh ho\u1eb7c buffer c\u1ee7a quan s\u00e1t n\u00e0y.";
  };
  image.src="/api/p1p2/"+(rgb?"rgb?":"rain-buffer?")+params;
}

$("rain-lab-actions").addEventListener("click",event=>{
  if(event.target.dataset.control) runRainControl(event.target.dataset.control);
});
$("rain-lab-search").addEventListener("input",()=>renderProofChoices());
for(const id of ["rain-lab-filter","rain-lab-hit"]) $(id).addEventListener("change",()=>{
  renderProofChoices(true);
  renderProofSelection();
});
$("rain-lab-layer").addEventListener("change",()=>paintInspectionCrop(selectedObservation()));
async function enterRainMode(mode) {
  if (nativeDataset() && mode !== "controlled") {
    if ($("p-weather").value !== "rain") {
      $("p-weather").value = "rain";
      $("p-weather").dispatchEvent(new Event("change", {bubbles:true}));
    } else {
      await loadRainLab("correct", true);
    }
    return;
  }
  const sourceToken=p1p2Token;
  if(!sourceToken || !p1p2Report?.review_only) {
    $("rain-lab-status").textContent="Dựng một snapshot mesh trước khi kiểm chứng.";
    return;
  }
  if(rainSetup) return;
  const setup=rainSetup=new AbortController();
  const cameraAtStart=$("p1p2-camera").value;
  const entry=++rainEntry;
  ++rainRequest;
  ++inspectionCrop;
  const saved=rainContext?.saved || {
    token:sourceToken,camera:$("p1p2-camera").value,
    cuboids:$("p1p2-cuboids").checked,view:{...pv.cam},focus:pv.focus,selection:inspectionSelection,
    control:rainAudit?.control,
    fields:Object.fromEntries(rainFields.map(id=>[id,$(id).value]))
  };
  $("rain-lab-status").textContent="\u0110ang chu\u1ea9n b\u1ecb snapshot ki\u1ec3m ch\u1ee9ng\u2026";
  try {
    const params=new URLSearchParams({token:sourceToken,mode,rate:$("p-rate").value,camera:cameraAtStart});
    const result=await api("p1p2/rain-diagnostic?"+params,undefined,
      AbortSignal.any([setup.signal,AbortSignal.timeout(30000)]));
    if(entry!==rainEntry || sourceToken!==p1p2Token || inspectionMode()!=="rain") return;
    if(cameraAtStart!==$("p1p2-camera").value) {
      $("rain-lab-status").textContent="NOT_VERIFIED · Camera đã thay đổi. Hãy chạy lại ca kiểm soát ở camera đang chọn.";
      return;
    }
    rainContext={...result,saved};
    if(nativeDataset()) {
      $("av2-rain-layers").hidden=false;
      loadAv2RainLayers(result.token);
    }
    $("rain-lab-return").hidden=false;
    $("rain-lab-mode").textContent=mode==="controlled"
      ? "Ca kiểm soát độc lập theo tia ghi sẵn. Ảnh bên phải hiển thị snapshot kiểm chứng khi chọn Rain ID."
      : "Kiểm chứng trên scene hiện tại · giữ ID, hình học và lớp ảnh vật thể. Dấu vàng là hạt 3D, tia xanh là phản hồi LiDAR mô phỏng.";
    for(const id of rainFields.slice(0,3)) $(id).value="";
    if(mode==="controlled") $("rain-lab-hit").value="PASS";
    await loadRainLab("correct",true);
    if(entry===rainEntry) {
      renderProofChoices(mode==="controlled");
      renderProofSelection();
    }
  } catch(error) {
    if(entry===rainEntry) $("rain-lab-status").textContent="NOT_VERIFIED · "+(error.name==="TimeoutError" ? "Chuẩn bị snapshot quá 30 giây. Hãy thử lại." : error.message);
  } finally {
    if(rainSetup===setup) rainSetup=null;
  }
}

$("rain-lab-controlled").addEventListener("click",()=>enterRainMode("controlled"));
$("rain-lab-current").addEventListener("click",()=>enterRainMode("current"));
$("rain-lab-return").addEventListener("click",async()=>{
  const saved=rainContext?.saved;
  if(!saved || saved.token!==p1p2Token) return;
  clearRainLab();
  if(nativeDataset()) {
    av2RainLayers=null;
    $("av2-rain-layers").hidden=p1p2Report?.weather?.model!=="rain";
    if(!$("av2-rain-layers").hidden) loadAv2RainLayers(p1p2Token);
  }
  Object.assign(pv.cam,saved.view);
  pv.focus=saved.focus;
  pv.render();
  for(const id of rainFields) {
    $(id).value=saved.fields[id];
  }
  const camera=$("p1p2-camera");
  const cuboids=$("p1p2-cuboids");
  if(camera.value!==saved.camera || cuboids.checked!==saved.cuboids) {
    camera.value=saved.camera;
    cuboids.checked=saved.cuboids;
    await p1p2ShowCamera();
  }
  await loadRainLab();
  if(saved.token!==p1p2Token || rainContext || inspectionMode()!=="rain") return;
  if(saved.control && saved.control!=="correct" && saved.control!=="replay") {
    await loadRainLab(saved.control,true);
  }
  const scope=observationScope();
  if(saved.selection && scope && Object.keys(scope).every(key=>scope[key]===saved.selection[key])) {
    selectObservation(saved.selection.id);
  }
});

const rainControlExplanations={
  intrinsics:["Sai nội chuẩn camera","Dời tâm chiếu ngang cx thêm 35 px trong phép kiểm. Pixel và Rain ID trong buffer gốc vẫn giữ nguyên. Chênh lệch này là lỗi chiếu hình học."],
  extrinsics:["Sai ngoại chuẩn camera","Quay phép đổi hệ camera thêm 4° quanh trục Y. Pose gốc và buffer RGB giữ nguyên. Chênh lệch này là lỗi đổi hệ tọa độ."],
  timestamp:["Sai thời điểm","Cộng 150 ms vào vị trí hạt dùng để chiếu. Buffer vẫn ứng với thời điểm ghi gốc. Chênh lệch này là lỗi đồng bộ thời điểm."],
  depth:["Sai độ sâu","Cộng 3 m vào các mẫu mưa trong bản sao buffer độ sâu. Rain ID và pixel không đổi. Màu đỏ đánh dấu các mẫu thực sự đổi giá trị trong vùng phóng đại."],
  id:["Rain ID ngoài trường","Đổi Rain ID của một pixel trong bản sao. Đây là lỗi định danh, được chặn trước bước đối chiếu hình học. Không tính sai số chiếu cho buffer lỗi. Bảng hạt hiển thị dữ liệu gốc để đối chiếu."],
  lidar_xyz:["Sai tọa độ LiDAR","Cộng 3 m theo X vào các điểm mưa trả về trong bản sao cloud. Vị trí hạt từ mô hình và buffer RGB giữ nguyên. Chênh lệch này là lỗi kiểm tra điểm trả về LiDAR."],
};

async function runRainControl(control) {
  const ticket=++rainControlTicket,token=rainToken(),camera=$("p1p2-camera").value;
  if(control==="id" && !rainTrustedAudit) await loadRainLab("correct");
  if(ticket===rainControlTicket && token===rainToken() && camera===$("p1p2-camera").value) {
    await loadRainLab(control,true);
  }
}

function renderRainFault() {
  const panel=$("rain-lab-fault");
  panel.replaceChildren();
  const data=rainAudit, copy=data?.diagnostic;
  const explanation=rainControlExplanations[data?.control];
  panel.hidden=!explanation;
  if(!explanation) return;
  panel.dataset.status=data.status;
  const rejectedRow=data.control==="lidar_xyz" && data.rows?.find(row=>row.lidar_status==="FAIL"&&row.lidar_reasons?.length);
  const gateReason=data.reason || (rejectedRow ? rejectedRow.lidar_reasons.join(" \u00b7 ") :
    data.status==="FAIL" ? "QC \u0111\u1ed1i ch\u1ee9ng kh\u00f4ng \u0111\u1ea1t" : "Ch\u01b0a \u0111\u1ee7 b\u1eb1ng ch\u1ee9ng \u0111\u1ec3 \u0111\u00e1nh gi\u00e1");
  const reason=gateReason==="NO_LIDAR_RETURN_TO_SHIFT" ?
    "Kh\u00f4ng c\u00f3 \u0111i\u1ec3m tr\u1ea3 v\u1ec1 LiDAR \u0111\u1ec3 d\u1ecbch. ("+gateReason+")" : gateReason;
  panel.append(mentorNode("h4",explanation[0]+" · "+data.status,
    data.status==="FAIL" ? "rain-tone-fail" : "rain-tone-not_verified"),
    mentorNode("p",explanation[1]));
  if(!copy) {
    panel.append(mentorNode("p","Kết quả kiểm tra · "+reason));
    return;
  }
  const identity=copy.kind==="identity";
  const label=identity ? "Rain ID" : "Độ sâu";
  const value=v=>identity ? String(v) : mentorUnit(v,"m");
  const figures=mentorNode("div",null,"rain-fault-buffers");
  for(const [caption,png,alt] of [
    ["Buffer "+label+" gốc",copy.original_png,"Pixel gốc tại vùng kiểm chứng"],
    ["Bản sao đối chứng",copy.corrupted_png,"Pixel đổi giá trị được đánh dấu đỏ"]
  ]) {
    const figure=mentorNode("figure"),img=mentorNode("img");
    img.src="data:image/png;base64,"+png;
    img.alt=alt;
    figure.append(img,mentorNode("figcaption",caption));
    figures.append(figure);
  }
  panel.append(figures,mentorNode("p","Đỏ · Pixel thực sự đổi giá trị. Ảnh là vùng phóng đại của buffer, không phải ảnh RGB.","rain-fault-pixel"));
  const rows=[
    ["Pixel (U, V)","Chỉ số cột, hàng bắt đầu từ 0.",copy.pixel.join(", ")],
    [label+" gốc","Giá trị đọc từ buffer trước đối chứng.",value(copy.original)],
    [label+" bị sửa","Giá trị trong bản sao sau đối chứng.",mentorCell(value(copy.corrupted),"FAIL","corrupted-pixel")],
  ];
  if(identity) rows.push(["Khoảng Rain ID hợp lệ","0 dành cho nền.",copy.valid_range.join("–")+"; nền = 0"]);
  else rows.push(["Rain ID tại pixel","Định danh của hạt giữ nguyên khi thử sai độ sâu.",String(copy.rain_id)]);
  rows.push(["Số pixel đổi giá trị","Đếm trên toàn bộ buffer.",String(copy.changed_pixels)],
    ["Lý do từ chối","Mã lỗi của cổng kiểm chứng.",reason]);
  panel.append(mentorTable("Mẫu buffer tại vị trí đối chứng",[
    ["Thông tin","Cùng một pixel trong hai bản dữ liệu."],["Giá trị","Thông tin trực tiếp từ lần kiểm chứng hiện tại."],
  ],rows));
}
