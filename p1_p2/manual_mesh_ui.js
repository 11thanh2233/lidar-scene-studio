/* Exact positions, selected assets and edit history for GLB manual placement. */
const manualHistories = new Map();
let manualRegistry = null;
let manualRegistryDataset = null;
let manualMoveIndex = null;

function manualMeshesEnabled() {
  return Boolean($("p2-mesh-delete"));
}

function manualHistory() {
  const key = current + "/" + $("p-scene").value;
  if (!manualHistories.has(key)) manualHistories.set(key, {undo: [], redo: []});
  return manualHistories.get(key);
}

function manualPickIds(list) {
  const reserved = new Set(list.map(p => p.id).filter(Number.isInteger));
  return list.map(p => {
    if (Number.isInteger(p.id)) return {...p};
    let id = 1;
    while (reserved.has(id)) ++id;
    reserved.add(id);
    return {...p, id};
  });
}

function manualTrackHistory(list, record) {
  if (!manualMeshesEnabled() || playMode() !== "manual") return list;
  manualMoveIndex = null;
  const history = manualHistory();
  const before = manualPickIds(myPicks());
  const next = manualPickIds(list);
  if (record && JSON.stringify(before) !== JSON.stringify(next)) {
    history.undo.push(before);
    if (history.undo.length > 30) history.undo.shift();
    history.redo.length = 0;
  }
  $("manual-undo").disabled = !history.undo.length;
  $("manual-redo").disabled = !history.redo.length;
  return next;
}

function manualHistoryStep(from, to) {
  const history = manualHistory();
  if (!history[from].length) return;
  history[to].push(manualPickIds(myPicks()));
  manualMoveIndex = null;
  setPicks(history[from].pop(), false);
}

function rememberManualAssets(logs) {
  const sid = $("p-scene").value;
  if (!picks[sid]?.length) return;
  picks[sid] = manualPickIds(picks[sid]).map((p,i) =>
    p.asset || !logs[i]?.placed ? p : {...p,asset:logs[i].asset});
  store.set("n3.picks." + current, JSON.stringify(picks));
}

function manualAssetOptions(label, pick = "") {
  const options = [new Option("Tự chọn mẫu tương thích", "")];
  const assets = manualRegistry?.[label] || {};
  for (const [name,details] of Object.entries(assets)) {
    const blocked = details.status === "BLOCKED";
    const option = new Option(name + (blocked ? " · bị khóa" : ""), name);
    option.disabled = blocked;
    option.title = details.reasons?.join(", ") || "";
    options.push(option);
  }
  if (pick && !(pick in assets)) {
    const option = new Option(pick + " · không thuộc lớp", pick);
    option.disabled = true;
    options.push(option);
  }
  return options;
}

function updateManualMenus() {
  const labels = $("manual-object-class");
  const value = labels.value;
  labels.replaceChildren(new Option("Chọn lớp cho vật tiếp theo", ""),
    ...Object.keys(manualRegistry || {}).map(label => new Option(label,label)));
  labels.value = value in (manualRegistry || {}) ? value : "";
  const filter = $("p-label").value;
  labels.parentElement.hidden = Boolean(filter);
  const label = filter || labels.value;
  const chooser = $("manual-object-asset");
  const asset = chooser.value;
  chooser.replaceChildren(...manualAssetOptions(label));
  chooser.value = [...chooser.options].some(option => option.value === asset && !option.disabled) ? asset : "";
  const choices = Object.values(manualRegistry?.[label] || {});
  $("manual-placement-msg").textContent = label && manualRegistry && choices.every(a => a.status === "BLOCKED")
    ? "Lớp " + label + " chưa có GLB tương thích."
    : "Chọn vị trí trên LiDAR. Hướng chưa nhập của xe sẽ theo làn tại điểm đã chọn.";
  $("manual-undo").disabled = !manualHistory().undo.length;
  $("manual-redo").disabled = !manualHistory().redo.length;
}

function manualPlacementFields(manual) {
  if (!manualMeshesEnabled()) return;
  $("manual-mesh-controls").hidden = !manual;
  for (const id of ["pk-free","pk-pose","tr-drag"]) $(id).disabled = manual;
  $("pk-free").closest("fieldset").hidden = manual;
  $("f-traj").hidden = manual;
  if (!manual) {
    manualMoveIndex = null;
    return;
  }
  if (current !== manualRegistryDataset) {
    const dataset = current;
    manualRegistryDataset = dataset;
    manualRegistry = null;
    api("p1p2/manual-catalog?" + new URLSearchParams({dataset})).then(registry => {
      if (dataset !== current || dataset !== manualRegistryDataset) return;
      manualRegistry = registry;
      updateManualMenus();
      if (pv.data && playMode() === "manual") renderPicks(pv.data.picks || [], pv.data.boxes);
    }).catch(error => {
      if (dataset !== manualRegistryDataset) return;
      manualRegistryDataset = null;
      $("manual-placement-msg").textContent = error.message;
    });
  }
  updateManualMenus();
}

function addManualMeshPick(x, y, yaw) {
  if (!manualMeshesEnabled()) return false;
  if (!Number.isFinite(x) || !Number.isFinite(y) || Math.max(Math.abs(x),Math.abs(y)) > 60) {
    $("manual-placement-msg").textContent = "Chọn điểm trong ô ±60 m quanh LiDAR.";
    return true;
  }
  const list = manualPickIds(myPicks());
  if (manualMoveIndex?.scene === $("p-scene").value) {
    const id = manualMoveIndex.id;
    manualMoveIndex = null;
    if (list.some(p=>p.id===id)) setPicks(list.map(p=>p.id===id ? {...p,x,y} : p));
    return true;
  }
  if (list.length >= 12) {
    $("manual-placement-msg").textContent = "Tối đa 12 vị trí trong một khung.";
    return true;
  }
  const label = $("p-label").value || $("manual-object-class").value;
  if (!label) {
    $("manual-placement-msg").textContent = "Trong Mọi lớp, hãy chọn lớp của vật tiếp theo.";
    $("manual-object-class").focus();
    return true;
  }
  setPicks([...list,{x,y,yaw,label,asset:$("manual-object-asset").value}]);
  return true;
}

function manualEditControls(pick, index) {
  if (!manualMeshesEnabled()) return null;
  const asset = el("select");
  asset.replaceChildren(...manualAssetOptions(pick.label,pick.asset));
  asset.value = pick.asset || "";
  asset.setAttribute("aria-label","Mẫu GLB cho " + LETTER(index));
  asset.addEventListener("change",()=>setPicks(myPicks().map((p,i)=>i === index ? {...p,asset:asset.value} : p)));
  const move = el("button",{type:"button",textContent:"Dời "+LETTER(index),onclick:()=>{
    manualMoveIndex = {scene:$("p-scene").value,id:manualPickIds(myPicks())[index].id};
    $("manual-placement-msg").textContent = "Chọn vị trí mới cho "+LETTER(index)+" trên LiDAR.";
  }});
  const inspect = el("button",{type:"button",textContent:"Kiểm chứng "+LETTER(index),onclick:async()=>{
    const placed = p1p2Report?.poses?.find(p => p.index === index);
    if (!placed) return;
    $("p1p2-proof").open = true;
    $("p1p2-proof-mode").value = "object";
    $("p1p2-proof-mode").dispatchEvent(new Event("change"));
    const camera = p1p2Report.records.find(r=>r.object_id===placed.object_id && r.status==="RENDERED_REVIEW_ONLY")?.camera;
    if (camera) {
      $("p1p2-camera").value = camera;
      await p1p2ShowCamera();
    }
    await p1p2LoadProof();
    selectObservation(placed.object_id);
    $("p1p2-proof").scrollIntoView({block:"start"});
  }});
  return el("span",{className:"row"},asset,move,inspect);
}

const manualControls = el("div",{id:"manual-mesh-controls",className:"row",hidden:true},
  el("label",{},"Lớp cho vật tiếp theo",el("select",{id:"manual-object-class",onchange:updateManualMenus})),
  el("label",{},"Mẫu GLB cho vật tiếp theo",el("select",{id:"manual-object-asset"})),
  el("button",{type:"button",id:"manual-undo",textContent:"Hoàn tác",onclick:()=>manualHistoryStep("undo","redo")}),
  el("button",{type:"button",id:"manual-redo",textContent:"Làm lại",onclick:()=>manualHistoryStep("redo","undo")}),
  el("p",{id:"manual-placement-msg",className:"muted",role:"status"}));
$("p-picks-card").prepend(manualControls);
