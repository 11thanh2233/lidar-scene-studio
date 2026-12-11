"""One-click P1 -> P2 camera preview and existing CVAT export. Local only.
Launcher overlays UI/API without modifying the original group source files.
"""
from __future__ import annotations
import argparse, copy, hashlib, io, json, math, os, re, secrets, subprocess, sys, tempfile, threading, time, traceback, zipfile, zlib
from collections import OrderedDict, Counter
from pathlib import Path
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs,urlparse
from p2_classes import DEMO_MESH_CLASSES, EXTRA_MESH_CLASSES, LANE_VEHICLES, PHOTO_CLASSES, canonical_class
from mesh_cvat_annotations import object_occlusion, write_cvat
import numpy as np
from PIL import Image

HERE=Path(__file__).resolve().parent
CAMERAS=('CAM_FRONT_LEFT','CAM_FRONT','CAM_FRONT_RIGHT','CAM_BACK_LEFT','CAM_BACK','CAM_BACK_RIGHT')
GEOM=('x','y','z','yaw','length','width','height')
TOKEN_RE=re.compile(r'[0-9a-f]{32}')
def require(ok,msg):
    if not ok:raise ValueError(msg)
def clean(x):
    return json.loads(json.dumps(x,ensure_ascii=False,allow_nan=False,default=lambda o:o.item() if isinstance(o,np.generic) else o.tolist()))
def read(path):return json.loads(path.read_text(encoding='utf-8'))
def write(path,x):path.write_text(json.dumps(clean(x),ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def array_hash(a):return hashlib.sha256(np.ascontiguousarray(a).tobytes()).hexdigest()

def patch_page(page, mesh_review=False):
    def rep(old,new):
        nonlocal page
        require(page.count(old)==1,'P1 app.html version mismatch at: '+old[:80]);page=page.replace(old,new,1)
    rep('for="p-k">Số vật chèn</label>', 'for="p-k">Số vật thể yêu cầu</label>')
    rep('<button type="button" id="p-next">Frame sau</button>',
        '<button type="button" id="p-next">Frame sau</button> '
        '<button type="button" id="p1p2-random-scene">Thử scene ngẫu nhiên</button>')
    rep('    <div class="row"><button type="button" id="p-reroll">Thử vị trí khác</button><button type="button" id="p-bank">Kho mẫu vật</button></div>',
        '    <div class="row"><button type="button" id="p-reroll">Thử vị trí khác</button><button type="button" id="p-bank">Kho mẫu vật</button></div>'
        '<div id="p2-policy-field"><label class="top-l" for="p2-policy">Chế độ LiDAR và RGB</label>'
        '<select id="p2-policy" name="p2_policy"><option value="preserve">Giữ vị trí LiDAR P1</option>'
        '<option value="optimize">Tối ưu RGB trong cùng scene</option>'
        '<option value="strict">Chỉ chèn vật thể đồng bộ RGB</option>' +
        ('<option value="mesh_review">Mesh 3D · chỉ xem xét</option>' if mesh_review else '') +
        '</select></div>' +
        ('<input type="hidden" id="p2-mesh-delete" name="p2_mesh_delete" value="0" disabled>'
         '<div id="p2-mesh-asset-field" hidden><label class="top-l" for="p2-mesh-asset">Mẫu GLB</label>'
         '<select id="p2-mesh-asset" name="p2_mesh_asset" disabled><option value="">Tự chọn, ưu tiên đa dạng</option>'
         + '</select><label><input type="checkbox" id="p2-find-frame" name="p2_find_frame" value="1" disabled>'
         ' Tìm khung khác trong cùng scene nếu chèn thiếu</label></div>' if mesh_review else ''))
    rep('  const mode = playMode(), manual = mode === "manual";',
        '  const mode = playMode(), manual = mode === "manual";\n'
        '  $("p2-policy-field").hidden = $("p2-policy").disabled = mode !== "p1";')
    rep('  $("f-traj").hidden = !sequence;', '  $("f-traj").hidden = !sequence;\n  manualPlacementFields(manual);')
    rep('function setPicks(list) {','function setPicks(list, record = true) {\n  list = manualTrackHistory(list, record);')
    rep('function addPick(x, y, yaw, end) {','function addPick(x, y, yaw, end) {\n  if (addManualMeshPick(x, y, yaw)) return;')
    rep('  if (addManualMeshPick(x, y, yaw)) return;',
        '  if (nativeDataset() && $("tr-drag").checked && sequence && end) { createTrajectory([x,y],end); return; }\n'
        '  if (addManualMeshPick(x, y, yaw)) return;')
    rep('a, b, n, label: $("p-label").value, free:', 'a, b, n, label: $("p-label").value || $("manual-object-class")?.value, '
        'asset: $("manual-object-asset")?.value, existing_ids: Object.values(picks).flat().map(p=>p.id).filter(Number.isInteger), free:')
    rep('const o = { label, count: Math.min(room, Number($("z-count").value)), where:',
        'const o = { label, asset: $("manual-object-asset")?.value, count: Math.min(room, Number($("z-count").value)), where:')
    rep('onclick: turn(-15) }),','onclick: turn(-15) }), manualEditControls(p, i),')
    rep('    const turn = (deg) => () => setPicks',
        '    const turn = (deg) => () => {\n'
        '      if (manualMeshesEnabled()) {\n'
        '        const placed = p1p2Report?.poses?.find(object => object.index === i);\n'
        '        const yaw = p.yaw ?? placed?.box.yaw ?? 0;\n'
        '        return setPicks(myPicks().map(q => q === p ? {...p, yaw:yaw+deg*Math.PI/180} : q));\n'
        '      }\n'
        '      return setPicks')
    rep(' + deg * Math.PI / 180) * 1000) / 1000 } : q));',
        ' + deg * Math.PI / 180) * 1000) / 1000 } : q));\n    };')
    rep('$("p-save").addEventListener("click", async () => {',
        '$("p-save").addEventListener("click", async () => {\n'
        '  if (manualMeshesEnabled()) { $("p-save-msg").textContent = "Lô đặt tay GLB chỉ xuất bằng gói bằng chứng trong Camera 2D."; return; }')
    panel = (HERE/'p1p2_panel.html').read_text(encoding='utf-8')
    if mesh_review:
        panel = panel.replace('  <p id="p1p2-camera-status"',
            '  <label id="p2-backend-field" hidden>Chất lượng RGB <select id="p2-backend">'
            '<option value="fast">Xem nhanh</option><option value="cycles">Blender Cycles CPU</option>'
            '</select></label><p id="p2-backend-status" role="status" hidden></p>\n  <p id="p1p2-camera-status"')
    rep('<div class="card" id="p-export-card">',panel+'\n  <div class="card" id="p-export-card">')
    proof_hook = 'draw(c1, v.data.after, v.data.boxes, v.data.dropped, view(), pins, zones);'
    rep(proof_hook,proof_hook+' if (c1.id === "p-c1") p1p2DrawLidarProof(c1, view());')
    rep('function exportScope() {\n','function exportScope() {\n'
        '  if (manualMeshesEnabled() && playMode() === "manual") {\n'
        '    $("p-x-scope").textContent = "Đặt tay GLB chỉ xuất gói bằng chứng từ Camera 2D. CVAT đang khóa."; return;\n'
        '  }\n'
        '  if (p1p2Expected()) { $("p-x-scope").textContent = "P1–P2 xuất cảnh đang xem sau khi duyệt ảnh trên sáu camera."; return; }\n')
    rep('  Object.assign(body, { dataset: current, kind }, playMode() === "manual" ? { manual: picks } : {});','  Object.assign(body, { dataset: current, kind }, playMode() === "manual" ? { manual: picks } : {});\n  if (p1p2Expected()) {\n    if (!p1p2Token || !p1p2Ready || p1p2Key !== p1p2FormKey()) { msg.textContent = "Chưa có ảnh đồng bộ đã duyệt cho vị trí hiện tại."; return; }\n    body.p1p2_token = p1p2Token;\n  }')
    # An awaited export can finish after a different scene is selected.
    rep('    msg.textContent = out.message;\n    $("p-x-links").replaceChildren','    if (body.p1p2_token && body.p1p2_token !== p1p2Token) { for (const b of btns) b.removeAttribute("aria-disabled"); return; }\n    msg.textContent = out.message;\n    $("p-x-links").replaceChildren')
    rep('href: `/api/quick/file/${f}?t=${Date.now()}`','href: out.file_base ? `${out.file_base}/${f}` : `/api/quick/file/${f}?t=${Date.now()}`')
    rep('async function runPlay() {\n','const previewClient = crypto.randomUUID();\nlet previewRequest = null;\nasync function runPlay(randomScene = false, meshEdit = null) {\n  previewRequest?.abort();\n  const request = previewRequest = new AbortController();\n  clearTimeout(playTimer); p1p2Reset();\n')
    rep('  const manual = playMode() === "manual";\n  if (manual) q.set("picks", JSON.stringify(myPicks()));',
        '  const manual = playMode() === "manual";\n  if (manual) q.set("picks", JSON.stringify(myPicks()));\n  if (randomScene) q.set("random_scene", "1");\n  const replay = weatherLayoutKeys();\n  if (!randomScene && !meshEdit && weatherLayout?.layout === replay.layout && weatherLayout.weather !== replay.weather) q.set("p2_weather_from", weatherLayout.token);\n  if (meshEdit) for (const [key, value] of Object.entries(meshEdit)) q.set(key, value);')
    rep('    const res = await api("play?" + q); if (my !== playTicket) return;',
        '    q.set("preview_client", previewClient);\n'
        '    const res = await api("play?" + q, undefined, request.signal); if (my !== playTicket) return;\n'
        '    if (manual && manualMeshesEnabled()) rememberManualAssets(res.picks);\n'
        '    $("p-c1").style.visibility = $("p-list").style.visibility = "";\n'
        '    if (res.p1p2_scene) $("p-scene").value = res.p1p2_scene;')
    rep('    $("p-status").textContent = "";\n  } catch (e) { if (my === playTicket)',
        '    $("p-status").textContent = res.p2_scene_search ? '
        '`Đã thử ${res.p2_scene_search.length} khung trong cùng scene, chèn được ${syn.length}/${q.get("k")} vật thể. ${res.p2_scene_changed ? "Đã chuyển sang khung đang hiển thị." : "Giữ khung đã chọn."}` : '
        'res.p1p2_random_attempts ? `Đã thử ${res.p1p2_random_attempts} khung ngẫu nhiên, chèn được ${syn.length}/${q.get("k")} vật thể.` : '
        'res.p2_optimized === true ? "Đã tăng số vật thể có RGB trong scene này." : '
        'res.p2_optimized === false ? "Giữ bố cục P1 vì chưa tìm được bản ghép RGB tốt hơn." : "";\n'
        '    if (p1p2Expected()) p1p2Start(res.p1p2_token, my);\n'
        '  } catch (e) {\n'
        '    if (my === playTicket && meshEdit) {\n'
        '      $("p-c1").style.visibility = $("p-list").style.visibility = "";\n'
        '      p1p2Start(meshEdit.p2_mesh_from, my);\n'
        '    }\n'
        '    if (my === playTicket)')
    rep('const schedulePlay = () => { clearTimeout(playTimer); playTimer = setTimeout(runPlay, 150); };','const schedulePlay = () => { ++playTicket; previewRequest?.abort(); p1p2Reset(); clearTimeout(playTimer); playTimer = setTimeout(runPlay, 150); };')
    rep('$("f-play").addEventListener("input", playFields);',
        '$("f-play").addEventListener("input", (e) => {\n'
        '  if (e.target.id !== "p-label" || playMode() !== "manual") { ++playTicket; p1p2Reset(); }\n'
        '  playFields();\n'
        '});')
    photo_classes = 'const p1p2PhotoClasses = new Set(' + json.dumps(sorted(PHOTO_CLASSES)) + ');\n'
    from animal_donors import SOURCES
    photo_classes += 'const p1p2AnimalClasses = new Set(' + json.dumps(sorted(SOURCES)) + ');\n'
    rep('o.disabled = !manual;','o.disabled = !manual && !p1p2AnimalClasses.has(o.value);')
    ui = "\n".join((HERE/name).read_text(encoding="utf-8")
                   for name in ("p1p2_ui.js","rain_lab.js","rain_mentor.js","manual_mesh_ui.js"))
    rep('/* ---------- điều hướng ---------- */', photo_classes + ui + '\n/* ---------- điều hướng ---------- */')
    # The original P1 UI remains; only its default class is set to car when
    # a new dataset with that class is loaded. Other classes are not silently converted.
    start = page.index('      $("p-label").replaceChildren')
    end = page.index('      sequence = r.sequence;', start)
    rep(page[start:end], '      await loadSyntheticMenus();\n')
    rep('  playFields(); runPlay();\n}', '  configureNativeControls();\n  playFields(); runPlay();\n}')
    rep('  $("p-status").textContent = "Đang chạy… (lần đầu phải dựng kho vật, mất khoảng 15 giây)";',
        '  $("p-status").textContent = randomScene ? "Đang thử các scene ngẫu nhiên…" : p1p2Expected() ? "Đang kiểm tra vị trí và đồng bộ RGB…" : "Đang chạy…";')
    return page

class DiverseRGBEligibility:
    """Choose exact donor poses using the existing P1 fit and a P2 precommit."""
    def __init__(self, app, ds, fid, threads, requested, provider, labels=("car",)):
        import p2_render as renderer

        self.r = renderer
        self.app, self.ds, self.frame = app, ds, ds['frames'][fid]
        self.repair = None
        self.requested, self.provider = requested, provider
        self.labels = frozenset(labels)
        self.mesh_labels = self.labels.intersection(app.mesh.names())
        self.original_points = app.read_pts(ds, self.frame)
        self.original_obstacles = None
        self.bank, self.views, self.targets = [], {}, {}
        self.counts, self.reasons, self.ground_rejections = Counter(), Counter(), Counter()
        self.source_errors, self.pool_error = [], None
        self.search_stats, self.pose_plans, self.donor_search = {}, {}, {}
        from p2_ground import LaneHeadings
        self.lanes = LaneHeadings(app.core, ds, self.frame)
        self.accepted_views, self.ground_model = {}, None
        self.rendered_objects = 0
        self.layout_limit = 3
        self.collision_screen = None
        self.quarantined = renderer.QUARANTINED_DONORS
        renderer.cv2.setNumThreads(min(4, threads))
        if not renderer.daylight(self.frame):
            self.pool_error = 'TARGET_SCENE_NOT_DAYLIGHT'
            return
        try:
            for name in CAMERAS:
                cam = self.frame['cams'][name]
                self.targets[name] = cam, renderer.rgb(app._abs(ds, cam['path']))
        except (KeyError, ValueError, TypeError, OSError) as exc:
            self.pool_error = 'MISSING_TARGET_CAMERA: ' + str(exc)
            return
        self.brightness = {name: float(np.median(im)) for name, (_, im) in self.targets.items()}
        ids = set(provider.keys_by_donor)
        if provider.assets:
            ids.update(did for did,row in provider.assets.anchors.items()
                       if any(provider.assets.matches(row['scene'],row['box'])))
        fids = {d.rsplit('#', 1)[0] for d in ids}
        subset = {f: ds['frames'][f] for f in fids if f != fid and f in ds['frames']}
        target_instances = {b.get('inst') for b in self.frame['boxes']}
        if not subset and not self.mesh_labels:
            self.pool_error = 'NO_SAVED_DONOR_FROM_OTHER_FRAME'
            return
        # Standalone P1 builds the same donor point sets. Only read source
        # frames represented in the camera bank when running synchronized P1.
        if provider.source_donors is None:
            cached = {}
            if provider.assets:
                cached = {did:d for did in ids if (d:=provider.assets.donor(app.core,ds,did)) is not None}
            remaining = {did.rsplit('#',1)[0] for did in ids if did not in cached}
            source_frames = {f: ds['frames'][f] for f in sorted(remaining) if f in ds['frames']}
            fresh = app.insert.build_bank({**ds, 'frames': source_frames}, every=1)
            provider.source_donors = [*cached.values(), *[d for d in fresh if d['id'] not in cached]]
        candidates = (d for d in provider.source_donors if d['id'] in ids and d['box']['label'] in self.labels)
        for d in candidates:
            did = d['id']
            source = subset.get(did.rsplit('#', 1)[0])
            if source is None or not renderer.daylight(source):
                continue
            instance = d['box'].get('inst')
            same_scene = source.get('group') is not None and source.get('group') == self.frame.get('group')
            if same_scene and (d['box']['label'] == 'car' or not instance or instance in target_instances):
                continue
            views, errors = renderer.prepare_asset_views(provider, app.core, ds, source, d['box'], did)
            self.source_errors.extend(errors)
            if views:
                stamp = tuple((v[0],v[-1]['mask_sha256']) for v in views)
                cache_key = (did,stamp)
                if cache_key not in provider.cleaned_donors:
                    source_ground = provider.source_ground.get(did.rsplit('#', 1)[0])
                    exact = [v for v in views if v[-1].get('source_observation_id', did)==did]
                    provider.cleaned_donors[cache_key] = renderer.donor_vehicle_returns(d, exact, source_ground)
                vehicle = provider.cleaned_donors[cache_key]
                if len(vehicle) < app.insert.MIN_PTS:
                    self.source_errors.append(did + ': SOURCE_TOO_FEW_VEHICLE_RETURNS')
                    continue
                removed = len(d['pts'])-len(vehicle)
                self.counts['donor_road_returns_removed'] += removed
                entry = {**d, 'pts':vehicle, 'p2_road_returns_removed':removed}
                if same_scene:
                    entry['group'] = None  # Instance checked against the target above.
                self.bank.append(entry)
                self.views[did] = views
        if not self.bank and not self.mesh_labels:
            self.pool_error = 'NO_VALIDATED_RGB_DONOR'

    def expanded_bank(self):
        return self.bank

    def check(self, donor, result, boxes, ground):
        r = self.r
        rest, obj, box, info = result
        self.counts['p1_fits_tested'] += 1
        try:
            points = np.vstack([rest, obj])
            if self.original_obstacles is None:
                self.original_obstacles = self.original_points[np.asarray(ground.h) > self.app.OBST_H[0]]
            objects = [b for b in boxes if b.get('synthetic')]
            objects.append(dict(box, synthetic=True, donor=donor['id'], p2_ground=info['p2_ground']))
            object_points = [points[self.app.core.in_box(points, b)] for b in objects]
            r.require(all(len(p) for p in object_points), 'EMPTY_OR_LOST_SYNTHETIC_OBJECT')
            seen = set()
            rendered = set()
            for name, (cam, target) in self.targets.items():
                h, w = target.shape[:2]
                layers = []
                for i, (b, pts) in enumerate(zip(objects, object_points)):
                    pr = r.projection(b, cam, w, h)
                    if pr is None:
                        continue
                    seen.add(i)
                    did = b['donor']
                    try:
                        if b.get('mesh'):
                            out, mask, meta = r.fit_mesh(target, cam, b, pr, self.frame['boxes'],
                                                         self.original_obstacles, pts)
                        else:
                            fid, index = did.rsplit('#', 1)
                            src = self.ds['frames'][fid]['boxes'][int(index)]
                            out, mask, meta = r.fit_saved_pair(target, cam, b, pr, self.frame['boxes'],
                                                             self.original_obstacles, pts, src, self.views[did])
                    except ValueError as exc:
                        raise ValueError(name + ': ' + str(exc)) from exc
                    layers.append(({'box': b, 'object': i, **meta}, out, mask))
                if layers:
                    try:
                        _, resolved = r.resolve_camera_layers(target, cam, layers)
                        rendered.update(rec['object'] for rec, visible in resolved if visible.any())
                    except ValueError as exc:
                        raise ValueError(name + ': ' + str(exc)) from exc
            r.require(len(seen) == len(objects), 'NO_VISIBLE_TARGET_CAMERA')
            r.require(len(rendered) == len(objects), 'NO_VISIBLE_RGB_AFTER_OCCLUSION')
            self.accepted_views = {b['donor']: self.views[b['donor']] for b in objects if not b.get('mesh')}
            self.rendered_objects = len(rendered)
            self.counts['p2_fits_passed'] += 1
            return True
        except (ValueError, KeyError, TypeError) as exc:
            self.reasons[str(exc)] += 1
            return False

    def static_plan(self,d,b,g,max_dz):
        # Pose-specific gates depend only on original scene and source. Cache
        # exact poses across alternative layouts; dynamic overlap, occupancy,
        # LiDAR ray occlusion and RGB composition are NEVER cached away.
        key=(d['id'],*(float(b[k]) for k in GEOM),float(max_dz))
        if key in self.pose_plans:
            self.counts['static_cache_hits']+=1
            return self.pose_plans[key]
        self.counts['unique_poses_screened']+=1
        reason=None; plan=None
        lane_required = self.lanes.required and b['label'] in LANE_VEHICLES
        lane_yaw = self.lanes.closest(b['x'], b['y'], b['yaw']) if lane_required else None
        if lane_required and lane_yaw is None:
            reason = 'p2_lane_unverified'
        elif lane_yaw is not None and abs(self.lanes.difference(b['yaw'], lane_yaw)) > self.lanes.MAX_DEVIATION + 1e-8:
            reason = 'p2_wrong_lane_heading'
        elif any(not math.isclose(b[k], d['box'][k], abs_tol=1e-5)
               for k in ('length','width','height')):
            reason='p2_donor_dimensions'
        elif abs(float(g.z(b['x'],b['y']))-d['gz'])>max_dz:
            reason='dz'
        elif not g.on_road(b):
            reason='off_road'
        else:
            if self.ground_model is None:
                from p2_ground import GroundContact
                self.ground_model=GroundContact(self.app.core,self.ds,self.frame,self.original_points,g,use_raster=True)
            try:
                views = self.views.get(d['id'], [])
                exact = [meta for *_,meta in views if meta.get('source_observation_id', d['id'])==d['id']]
                evidence = exact or sorted((meta for *_,meta in views),
                                           key=lambda meta: -len(meta.get('source_wheel_contacts') or ()))[:1]
                contacts = [q for meta in evidence for q in (meta.get('source_wheel_contacts') or ())]
                adjusted,metrics=self.ground_model.plan(b,d,max_dz,contacts)
            except ValueError as e:
                self.ground_rejections[str(e)]+=1;reason='p2_ground_contact'
            else:
                metrics['donor_road_returns_removed'] = d.get('p2_road_returns_removed',0)
                if lane_yaw is not None:
                    metrics['lane_yaw_deg'] = math.degrees(lane_yaw)
                    metrics['lane_delta_deg'] = math.degrees(self.lanes.difference(b['yaw'], lane_yaw))
                corrected=dict(b,z=float(b['z']+metrics['dz_total_m']))
                seen=0
                for name,(cam,target) in self.targets.items():
                    h,w=target.shape[:2];pr=self.r.projection(corrected,cam,w,h)
                    if pr is None:continue
                    seen+=1
                    if self.brightness[name] < 45:
                        self.reasons[name + ': TARGET_DARK_CAMERA'] += 1
                        reason = 'p2_early_geometry'
                        break
                    try:
                        self.r.road_appearance_qc(target, cam, corrected, metrics['plane_relative_center'])
                    except ValueError as exc:
                        self.reasons[name + ': ' + str(exc)] += 1
                        reason = 'p2_target_surface'
                        break
                    if corrected.get('mesh'):
                        continue
                    source_fit = False
                    for source_name, source_cam, _, source_pr, _, meta in self.views[d['id']]:
                        try:
                            affine, _ = self.r.geometry(d['box'], source_cam, source_pr, corrected, cam, pr,
                                                        meta.get('source_wheel_contacts'))
                            self.r.validate_wheel_contacts({**corrected, 'p2_ground': metrics},
                                                           cam, affine, meta.get('source_wheel_contacts'), (w, h))
                        except ValueError as exc:
                            self.reasons[name + ': ' + str(exc)] += 1
                        else:
                            source_fit = True
                            break
                    if not source_fit:
                        reason = 'p2_early_geometry'
                        break
                if not seen:reason='p2_early_geometry'
                if reason is None and not self.ground_model.exact_road(corrected):
                    self.ground_rejections['GROUND_OUTSIDE_DRIVABLE_POLYGON'] += 1
                    reason = 'p2_ground_contact'
                if reason is None:
                    plan=(adjusted,metrics);self.counts['ground_and_geometry_passed']+=1
        self.pose_plans[key]=(plan,reason)
        return plan,reason

    def corrected_fit(self,d,p,b,scene,boxes,g,obst,why,info,original_fit,free,max_dz,contra=False):
        # All placements, including radial variants, retain P1's collision,
        # road, dz, direction, occupancy, point-occlusion and P2 quality gates.
        if self.collision_screen is None or self.collision_screen[0] is not boxes or self.collision_screen[1] != len(boxes):
            candidates = boxes + [self.app.core.EGO]
            x, y, radii = np.array([(o['x'], o['y'], math.hypot(o['length'], o['width']) / 2)
                                    for o in candidates]).T
            self.collision_screen = boxes, len(boxes), candidates, x, y, radii
        _, _, candidates, x, y, radii = self.collision_screen
        reach = radii + math.hypot(b['length'], b['width']) / 2 + self.app.insert.GAP
        near = np.flatnonzero((x-b['x'])**2 + (y-b['y'])**2 <= reach**2)
        if any(self.app.core.bev_overlap(b, candidates[i], self.app.insert.GAP) for i in near):
            why['overlap']+=1
            return None
        plan,reason=self.static_plan(d,b,g,max_dz)
        if plan is None:
            why[reason]+=1;return None
        adjusted,metrics=plan
        self.counts['p1_full_fit_attempts']+=1
        if metrics.get('tilt'):
            # Same rigid tilt for donor points and cuboid, before P1 re-checks occlusion/occupancy.
            p,b=p.copy(),dict(b);self.app.insert.incline(p,b,*metrics['tilt'])
        result=original_fit(adjusted,p,b,scene,boxes,g,obst,why,{**info,'p2_ground':metrics},free=free,max_dz=max_dz,contra=contra)
        if result is not None and not self.check(d,result,boxes,g):
            why['p2_rgb_precommit']+=1;return None
        return result

    def search(self,ds,fid,bank,freq,mode,k,seed,balance=False,why=None,labels=None,picks=None,log=None):
        # Search distinct poses, not repeated random draws from a tiny bank.
        # P1 original rotate/place_at primitives keep object dimensions and
        # aspect. Local radial shifts <= MAX_DR are an explicit extension of
        # Random P1 (the original manual mode already allows this distance
        # tolerance). No point creation, independent RGB shift, or QC relaxation.
        ins=self.app.insert;why=Counter() if why is None else why
        orig=self.original_points;g=ins.ground(ds,self.frame,orig,self.frame['boxes']);base=[dict(b) for b in self.frame['boxes']]
        rng=np.random.default_rng([seed,zlib.crc32(fid.encode())])
        pool=sorted({d['id']:d for d in self.bank if d['id'] not in self.quarantined and self.views.get(d['id'])}.values(),key=lambda d:d['id'])
        # Two interleaved 5-degree grids: the second fills gaps at 2.5 degrees.
        # Exact radii are tried first, followed by +/- 5 and +/- 10 percent.
        max_dr=min(.10,float(ins.MAX_DR)); factors=(1.,1.-max_dr/2,1.+max_dr/2,1.-max_dr,1.+max_dr)
        phases=[];candidates=[]
        # Preserve a reference grid for scarce donors when a new seed misses viable poses.
        reference = np.random.default_rng([42, zlib.crc32(fid.encode())])
        for di,d in enumerate(pool):
            b=d['box'];radius=math.hypot(b['x'],b['y']);shift=float(rng.uniform(0,2*math.pi/72))
            self.donor_search[d['id']]={'source_radius_m':radius,'eligible_source_cameras':[v[0] for v in self.views[d['id']]],'proposals':0,'accepted_proposals':0}
            reference_shift = float(reference.uniform(0, 2*math.pi/72))
            use_reference = b['label'] != 'car' and shift != reference_shift
            for fi,factor in enumerate(factors):
                for ai in range(144):
                    angle=shift+2*math.pi*ai/144
                    x,y=radius*factor*math.cos(angle),radius*factor*math.sin(angle)
                    # tier 0 exact range coarse; tier 1 local range coarse;
                    # tier 2 denser angular grid at all five ranges.
                    tier=2 if ai%2 else (0 if fi==0 else 1)
                    candidates.append((tier,di,fi,ai,x,y))
                    if use_reference:
                        reference_angle = reference_shift + 2*math.pi*ai/144
                        candidates.append((2, di, fi, ai, radius*factor*math.cos(reference_angle),
                                           radius*factor*math.sin(reference_angle)))
        if pool and self.lanes.required:
            radii = np.array([math.hypot(d['box']['x'],d['box']['y']) for d in pool])
            aspects = np.array([ins.aspect(d['box']) for d in pool])
            for x,y in self.lanes.sample_positions(dense='car' not in self.labels):
                radius = math.hypot(x,y)
                close = np.flatnonzero(np.abs(radii-radius) <= radii*max_dr)
                if not len(close):
                    continue
                headings = np.asarray(self.lanes.headings(x,y))
                if not len(headings):
                    continue
                natural = aspects[close] + math.atan2(y,x)
                delta = self.lanes.difference(natural[:,None], headings[None,:])
                compatible = close[np.any(np.abs(delta) <= ins.MAX_SPIN, axis=1)]
                candidates.extend((0,int(di),0,0,x,y) for di in compatible
                                  if pool[di]['box']['label'] in LANE_VEHICLES)
        repair_quota = None
        nearby = set()
        locked = []
        if self.repair is not None:
            anchors = self.repair['anchors']
            repair_quota = Counter(box['label'] for box in anchors)
            locked = self.repair['locked']
            candidates = [c for c in candidates if pool[c[1]]['box']['label'] in repair_quota]
            nearby = {c for c in candidates if any(
                a['label'] == pool[c[1]]['box']['label'] and math.hypot(a['x']-c[-2], a['y']-c[-1]) <= 4.
                for a in anchors)}
            if self.repair['nearby_only']:
                candidates = [c for c in candidates if c in nearby]
        best_scene=orig;best_boxes=base;best_views={};best_count=0;best_rendered=0;best_layout=None
        class_donors = {}
        for d in pool:
            class_donors.setdefault(d['box']['label'], set()).add(d['id'])
        tested=0;layout_budget=max(24,12*k)
        # Retain the most complete layout. A different greedy order can avoid
        # a first car blocking several feasible later cars. Never mix layouts.
        for layout in range(self.layout_limit):
            if (best_count,best_rendered)==(k,k) or not candidates:break
            scene=orig.copy();boxes=[dict(b) for b in base];placed=0;self.accepted_views={};self.rendered_objects=0
            obstacles=ins.obstacles(scene,g);start=tested;start_full=self.counts['p1_full_fit_attempts']
            by_class = Counter()
            # Xe y hệt lặp lại trong một frame là dấu vết model học vẹt: chỉ dùng lại donor khi mọi donor cùng lớp đã dùng.
            used = set()
            if layout==0:
                rank=[]
                for tier in range(3):
                    group=[c for c in candidates if c[0]==tier]
                    rank.extend(group[i] for i in rng.permutation(len(group)))
            else:
                # Small footprints leave room for other poses in tight roads.
                # Try distant placements first in another layout so a near
                # car cannot mask off all depth-compatible choices early.
                rank=[candidates[i] for i in rng.permutation(len(candidates))]
                if layout == 1:
                    rank.sort(key=lambda c: round(pool[c[1]]['box']['length'] *
                                                  pool[c[1]]['box']['width']))
                elif layout == 2:
                    rank.sort(key=lambda c: -round(math.hypot(c[-2], c[-1])/4))

            if nearby:
                # Try the neighborhood first, then other positions in this frame.
                rank.sort(key=lambda c: c not in nearby)
            for tier,di,fi,ai,x,y in rank:
                if placed>=k or self.counts['p1_full_fit_attempts']-start_full>=layout_budget:break
                d=pool[di];did=d['id']
                if did in used and len(used & class_donors[d['box']['label']]) < len(class_donors[d['box']['label']]):
                    why['p2_donor_already_used'] += 1
                    continue
                tested+=1;self.donor_search[did]['proposals']+=1
                # place_at calls the bridge's patched fit -> corrected_fit ->
                # real P1 fit and full multi-object RGB precommit. No free mode.
                yaw = None
                if self.lanes.required and d['box']['label'] in LANE_VEHICLES:
                    source = d['box']
                    natural_yaw = source['yaw'] + math.atan2(y,x) - math.atan2(source['y'],source['x'])
                    yaw = self.lanes.closest(x,y,natural_yaw)
                    if yaw is None:
                        why['p2_lane_unverified'] += 1
                        continue
                    if abs(self.lanes.difference(natural_yaw,yaw)) > ins.MAX_SPIN:
                        why['p2_wrong_lane_heading'] += 1
                        continue
                if repair_quota is not None:
                    source = d['box']
                    label = source['label']
                    if by_class[label] >= repair_quota[label]:
                        continue
                    proposal = dict(source, x=x, y=y, yaw=source['yaw'] + math.atan2(y,x) -
                                    math.atan2(source['y'],source['x']) if yaw is None else yaw)
                    if any(self.app.core.bev_overlap(proposal,b,ins.GAP) for b in locked):
                        continue
                res=ins.place_at(d,scene,boxes,g,obstacles,x,y,why,yaw=yaw)
                if res is None and yaw is not None and abs(self.lanes.difference(natural_yaw,yaw)) > math.radians(2):
                    res=ins.place_at(d,scene,boxes,g,obstacles,x,y,why)
                if res is None:continue
                if seed != 42 and d['box']['label'] == 'construction_vehicle':
                    # Check nearby placements when the reference grid yields just a narrow viable area.
                    pose_yaw = res[2]['yaw']
                    radius = self.donor_search[did]['source_radius_m']
                    for step in rng.permutation([-.6, -.3, .3, .6]):
                        near_x = x + step*math.cos(pose_yaw)
                        near_y = y + step*math.sin(pose_yaw)
                        if abs(math.hypot(near_x, near_y) - radius) > radius*max_dr:
                            continue
                        nearby = ins.place_at(d,scene,boxes,g,obstacles,near_x,near_y,why,yaw=pose_yaw)
                        if nearby is not None:
                            res = nearby
                            break
                rest,obj,b,info=res;scene=np.vstack([rest,obj]);boxes.append(dict(b,synthetic=True,donor=did,**info));placed+=1
                by_class[b['label']] += 1
                used.add(did)
                self.donor_search[did]['accepted_proposals']+=1
                if placed<k:obstacles=ins.obstacles(scene,g)
            phases.append({'phase':layout+1,'donor_attempts':tested-start,'new_objects':placed,'total_objects':placed,'full_fit_attempts':self.counts['p1_full_fit_attempts']-start_full})
            if (placed,self.rendered_objects)>(best_count,best_rendered):
                best_count=placed;best_rendered=self.rendered_objects;best_layout=layout+1;best_scene=scene;best_boxes=boxes;best_views={did:list(v) for did,v in self.accepted_views.items()}
            # A complete sweep that found no car has no different first pose
            # to try in another layout. Stop without repeating failed work.
            if best_count==0 and tested-start==len(candidates):break
        self.accepted_views=best_views
        self.search_stats={'policy':'depth_checked_donor_pose_search','seed':int(seed),'phases':phases,'attempts':tested,'max_donor_attempts':len(candidates)*self.layout_limit,'unique_grid_poses':len(candidates),'unique_poses_screened':self.counts['unique_poses_screened'],'static_pose_passes':self.counts['ground_and_geometry_passed'],'max_full_fits_per_layout':layout_budget,'max_relative_range_shift':max_dr,'best_layout':best_layout,'accepted':best_count,'rendered_unique':best_rendered,'requested':k,'shortfall':k-best_count,'donors':self.donor_search}
        return (best_scene,*ins.recount(best_scene,best_boxes))

    def summary(self):
        return {
            'policy': 'clear_daytime_object_sync',
            'requested_classes': sorted(self.labels),
            'eligible_donors_by_class': dict(Counter(d['box']['label'] for d in self.bank)),
            'requested_objects': self.requested,
            'eligible_donors': len(self.bank),
            'donor_ids': [donor['id'] for donor in self.bank],
            'eligible_offline_views': sum(meta['source_review'] == 'OFFLINE_QC_REVIEW_ONLY'
                                          for views in self.views.values() for *_, meta in views),
            'eligible_human_approved_views': sum(meta['source_review'] == 'HUMAN_APPROVED'
                                                 for views in self.views.values() for *_, meta in views),
            'counts': dict(self.counts),
            'rejections': dict(self.reasons),
            'ground_rejections': dict(self.ground_rejections),
            'source_errors': self.source_errors,
            'pool_error': self.pool_error,
            'search': self.search_stats,
        }


class PreviewSuperseded(Exception):
    pass


class Bridge:
    def check_preview(self):
        preview = getattr(self.local, 'preview', None)
        if preview and self.preview_requests.get(preview[0]) is not preview[1]:
            raise PreviewSuperseded

    def __init__(self,app,project,bank,ai_python,threads,cycles_blender=None, *, state_dir=None):
        self.app=app;self.project=project;self.bank=bank;self.ai=ai_python;self.threads=threads
        app.GLTF_PREVIEW_CLASSES.update(DEMO_MESH_CLASSES | EXTRA_MESH_CLASSES)
        self.page=patch_page((project/'app.html').read_text(encoding='utf-8'),cycles_blender is not None);self.lock=threading.RLock();self.render_lock=threading.Lock();self.export_lock=threading.Lock();self.local=threading.local();self.snapshots=OrderedDict()
        # A synchronized session owns its outputs. The installed P1 project
        # can be read-only independently of this integration folder.
        state = state_dir if state_dir is not None else HERE / 'runs'
        state.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(prefix='p1p2_', dir=state)
        self.root = Path(self.tmp.name)
        self.export_root = state / 'p1p2_review'
        self.export_root.mkdir(exist_ok=True)
        import mesh
        from animal_donors import SOURCES, animal_geometry
        self.original_mesh_get = mesh.get

        def get_mesh(label):
            return animal_geometry(label) if label in SOURCES else self.original_mesh_get(label)

        mesh.get = get_mesh
        self.original_compute=app.play_compute
        self.mask_session=None;self.mask_ds=None
        self.original_bank=app.get_bank;self.original_fit=app.insert.fit;self.original_insert=app.insert.insert_one
        # Thread-local overlay: outside supported Random P1 previews, the
        # original group's bank/fit calls remain unchanged. Inside a preview,
        # P1 still chooses donor/angle, with an extra pre-commit RGB gate.
        def get_bank(name):
            policy=getattr(self.local,'policy',None)
            if policy is None:return self.original_bank(name)
            bank=policy.expanded_bank();return bank,Counter(d['box']['label'] for d in bank)
        def fit(d,p,b,scene,boxes,g,obst,why,info,free=False,max_dz=app.insert.MAX_DZ,contra=False):
            policy=getattr(self.local,'policy',None)
            if policy is not None:
                return policy.corrected_fit(d,p,b,scene,boxes,g,obst,why,info,self.original_fit,free,max_dz,contra=contra)
            return self.original_fit(d,p,b,scene,boxes,g,obst,why,info,free=free,max_dz=max_dz,contra=contra)
        def insert_one(ds,fid,bank,freq,mode,k,seed,balance=False,why=None,labels=None,picks=None,log=None):
            policy=getattr(self.local,'policy',None)
            if policy is not None and mode=='p1' and picks is None:
                if policy.repair is not None:
                    k=len(policy.repair['anchors'])
                result=policy.search(ds,fid,bank,freq,mode,k,seed,balance,why,labels,picks,log)
                if policy.repair is not None:
                    return self.fill_original_positions(policy, result, why)
                return result
            return self.original_insert(ds,fid,bank,freq,mode,k,seed,balance,why,labels,picks,log)
        app.get_bank=get_bank;app.insert.fit=fit;app.insert.insert_one=insert_one
        def capture(*a,**kw):
            compute=getattr(self.local,'mesh_compute',None) or self.original_compute
            r=compute(*a,**kw)
            if getattr(self.local,'capture',False):self.local.result=r
            return r
        app.play_compute=capture
        self.preview_requests = OrderedDict()
        self.mesh_review = None
        self.mesh_reviews = {}
        if cycles_blender is not None:
            from phase2c_review_backend import MeshReview
            from phase2c_layouts import mesh_configs
            self.mesh_reviews = {label:MeshReview(self,cycles_blender,config) for label,config in
                                 mesh_configs(read(HERE/'runs/phase2c/asset_manifest.json')).items()}
            self.mesh_review = self.mesh_reviews["truck"]
        from synthetic_assets import SyntheticAssets
        self.synthetic_assets = SyntheticAssets(self)

    def mesh_for_token(self, token):
        # Token ownership survives switching class in the UI.
        return next((service for service in self.mesh_reviews.values() if service.has_snapshot(token)),None)
    def close(self):
        import mesh
        mesh.get = self.original_mesh_get
        self.app.play_compute=self.original_compute;self.app.get_bank=self.original_bank;self.app.insert.fit=self.original_fit;self.app.insert.insert_one=self.original_insert;self.tmp.cleanup()
    def signature(self,q):
        app=self.app
        def val(k,default=''):
            v=q.get(k,default);return v[0] if isinstance(v,list) and v else v
        name, mode, scene = val('dataset'), val('mode', 'p1'), val('scene')
        picks = []
        if mode == 'manual':
            raw = q.get('manual', {}).get(scene, []) if 'manual' in q else json.loads(val('picks', '[]'))
            picks = app.picks_arg(name, raw)
        rgb_policy = val('p2_policy', 'strict') if mode == 'p1' else 'strict'
        policies = ('strict', 'preserve', 'optimize')
        if self.mesh_review is not None:
            policies += ('mesh_review',)
        require(rgb_policy in policies, 'Chế độ LiDAR và RGB không hợp lệ.')
        return clean({'dataset':name, 'scene':scene, 'mode':mode, 'weather':app.weather_args(q), 'p2_policy':rgb_policy,
                      'seed':int(app.num(q,'seed',42,0,10**6)),
                      'k':len(picks) if mode == 'manual' else int(app.num(q,'k',3,1,6)),
                      'labels':app.labels_arg(name,q.get('labels')) if mode in ('p1','b0') else [], 'picks':picks,
                      'random_mesh_label':val('p2_random_label')})

    @staticmethod
    def manual_sync(signature):
        import mesh
        picks = signature['picks']
        supported = PHOTO_CLASSES | set(mesh.names())
        return (signature['mode'] == 'manual' and signature['weather']['model'] == 'none'
                and bool(picks) and all(p['label'] in supported and not any(k in p for k in ('free','pose','size','track'))
                                        for p in picks))

    def play_random_scene(self, q, mesh=None, mixed=False):
        import p2_render as renderer

        sig = self.signature(q)
        require(sig['mode'] == 'p1' and (mesh is not None or
                sig['weather']['model'] == 'none' and set(sig['labels']) <= PHOTO_CLASSES),
                'Thử scene ngẫu nhiên cần P1 ngẫu nhiên, trời quang và lớp hỗ trợ RGB.')
        frames = self.app.get_ds(sig['dataset'])['frames']
        current_group = frames[sig['scene']].get('group')
        candidates = {}
        for fid, frame in frames.items():
            supported = renderer.mesh_lighting_supported(frame) if mesh else renderer.daylight(frame)
            if fid != sig['scene'] and supported and all(c in frame.get('cams', {}) for c in CAMERAS):
                candidates.setdefault(frame.get('group') or fid, []).append(fid)
        require(candidates, 'Không có khung hình ban ngày khác có đủ camera.')
        rng = secrets.SystemRandom()
        other_groups = [group for group in candidates if group != current_group]
        groups = other_groups or list(candidates)
        rng.shuffle(groups)
        frame_ids = [rng.choice(candidates[group]) for group in groups[:3]]
        best = None
        best_count = -1
        if mixed:
            from manual_mesh import play as place_mixed
            def play(query):
                return place_mixed(mesh,query,random_mixed=True)
        else:
            play = mesh.play if mesh else self.play
        for attempts, fid in enumerate(frame_ids, 1):
            result = play({**q, 'scene': [fid]})
            token = result.get('p1p2_token')
            if token is None:
                continue
            count = (sum(r['syn'] for r in result['boxes']) if mixed else
                     len(result['mesh_review']['poses']) if mesh else
                     self.render(token).get('rendered_unique_objects', 0))
            if count > best_count:
                best, best_fid, best_count = result, fid, count
            if count >= sig['k']:
                break
        require(best is not None, 'Không tạo được bản xem trước RGB cho các scene đã thử.')
        with (mesh.lock if mesh else self.lock):
            retained = best['p1p2_token'] in (mesh.snapshots if mesh else self.snapshots)
        if not retained:
            best = play({**q, 'scene': [best_fid]})
        return {**best, 'p1p2_scene': best_fid, 'p1p2_random_attempts': attempts}

    def ensure_mask_session(self, ds):
        import p2_render as renderer
        if self.mask_ds is not ds:
            self.mask_session = renderer.SavedMasks(self.project, self.bank, self.threads, include_offline=True)
            self.mask_ds = ds
        return self.mask_session

    @staticmethod
    def rendered_poses(snap, report):
        indices = {row['object_id'] for row in report['records'] if row['status']=='RENDERED_REVIEW_ONLY'}
        return {(snap['boxes'][i]['donor'], *(round(snap['boxes'][i][k], 6) for k in GEOM)) for i in indices}

    def fill_original_positions(self, policy, result, why):
        scene, boxes, _ = result
        if not policy.rendered_objects:
            return result
        insert = self.app.insert
        g = insert.ground(policy.ds, policy.frame, policy.original_points, policy.frame['boxes'])
        placed = [b for b in boxes if b.get('synthetic')]
        boxes = [dict(b) for b in policy.frame['boxes']] + placed
        counts = Counter(b['label'] for b in placed)
        limit = policy.repair['counts']
        donors = policy.repair['donors']
        # Fill unused slots with their original P1 donor and pose, replaying
        # the original occlusion and occupancy checks on the new layout.
        for b in policy.repair['locked'] + policy.repair['anchors']:
            label = b['label']
            if counts[label] >= limit[label] or b['donor'] not in donors:
                continue
            d = donors[b['donor']]
            points, source = insert.rotate(d['pts'], d['box'], b['yaw']-d['box']['yaw'])
            points[:,:2] += np.asarray([b['x']-source['x'], b['y']-source['y']])
            source.update(x=b['x'], y=b['y'], yaw=b['yaw'])
            insert.incline(points, source, b.get('pitch', 0.), b.get('roll', 0.))
            fit = self.original_fit(d, points, source, scene, boxes, g,
                                    insert.obstacles(scene,g), why, {'dth':b['dth']})
            if fit is None:
                continue
            rest,obj,box,info = fit
            scene = np.vstack([rest,obj])
            boxes.append(dict(box, synthetic=True, donor=b['donor'], **info))
            counts[label] += 1
        return scene, *insert.recount(scene, boxes)

    def play(self,q):
        sig = self.signature(q)
        if (sig['p2_policy']=='optimize' and sig['weather']['model']=='none'
                and set(sig['labels']) <= PHOTO_CLASSES):
            return self.optimize_same_scene(q)
        return self._play(q)

    def optimize_same_scene(self,q):
        baseline = self._play(q)
        token = baseline.get('p1p2_token')
        if not token:
            return baseline
        report = self.render(token)
        if not report['synthetic_count'] or report.get('rendered_unique_objects', 0)==report['synthetic_count']:
            return baseline
        with self.lock:
            snap = self.get(token)
            snap['busy'] = True
        try:
            keep = self.rendered_poses(snap, report)
            rgb_ids = {row['object_id'] for row in report['records'] if row['status']=='RENDERED_REVIEW_ONLY'}
            anchors, locked = [], []
            for i, box in enumerate(snap['boxes']):
                if box.get('synthetic'):
                    (locked if i in rgb_ids else anchors).append(box)
            repair = {'anchors':anchors,'locked':locked,'counts':Counter(b['label'] for b in anchors+locked)}
            for nearby_only in (True, False):
                candidate = self._play(q, repair={**repair, 'nearby_only': nearby_only})
                candidate_token = candidate.get('p1p2_token')
                if candidate_token:
                    new_report = self.render(candidate_token)
                    new_snap = self.get(candidate_token)
                    if (new_report.get('committed_by_class') == dict(repair['counts'])
                            and new_report.get('rendered_unique_objects', 0) > len(keep)
                            and keep <= self.rendered_poses(new_snap, new_report)):
                        return {**candidate, 'p2_optimized':True}
            return {**baseline, 'p2_optimized':False}
        finally:
            with self.lock:
                snap['busy'] = False
                self.prune()

    def _play(self,q,repair=None):
        app=self.app
        started = time.perf_counter()
        with app.COMPUTE:
            self.check_preview()
            self.local.capture=True;self.local.result=None;self.local.policy=None
            try:
                sig=self.signature(q);ds=app.get_ds(sig['dataset']);fr=ds['frames'][sig['scene']]
                labels = set(sig['labels']) or PHOTO_CLASSES
                manual = self.manual_sync(sig)
                sync_p1 = (sig['mode']=='p1' and sig['weather']['model']=='none' and labels <= PHOTO_CLASSES)
                if (sync_p1 and (sig['p2_policy']=='strict' or repair is not None)) or manual:
                    self.ensure_mask_session(ds)
                    if manual:
                        labels = {pick['label'] for pick in sig['picks']}
                    self.local.policy = DiverseRGBEligibility(app, ds, sig['scene'], self.threads, sig['k'], self.mask_session, labels)
                    if repair is not None:
                        source_donors, _ = self.original_bank(sig['dataset'])
                        self.local.policy.repair = {**repair, 'donors':{d['id']:d for d in source_donors}}
                view=app.play(q);computed=self.local.result
                require(computed is not None,'Original P1 compute not captured')
                policy=self.local.policy;preflight=policy.summary() if policy is not None else None
                if repair is not None and preflight is not None:
                    preflight['policy']='same_scene_rgb_repair'
            finally:self.local.capture=False;self.local.result=None;self.local.policy=None
        pts0,g,pts,boxes,dropped,why,log,params=computed
        if preflight is not None:
            preflight['p1_rejections'] = dict(why)
        if sig['mode'] != 'p1' and policy is None:
            return view
        syn=[b for b in boxes if b.get('synthetic')];sources={}
        for b in syn:
            try:
                fid,_=b['donor'].rsplit('#',1);sources[fid]=ds['frames'][fid]
            except (KeyError,ValueError,AttributeError):pass
        # P1 result shown in the UI and in the export uses exactly these arrays and boxes.
        fixed_preview = sig['mode']=='p1' and sig['p2_policy']!='strict'
        fixed_ground = {}
        if fixed_preview and syn and sig['weather']['model']=='none':
            import p2_render as renderer
            if renderer.daylight(fr):
                from p2_ground import GroundContact
                ground_model = GroundContact(app.core, ds, fr, pts0, g, use_raster=True)
                instances = {(b['label'], b['inst']) for b in syn if b.get('inst')}
                with app.COMPUTE:
                    provider = self.ensure_mask_session(ds)
                    for (donor_id, _), (_, record) in provider.bank.items():
                        box = record['source_box']
                        if (box['label'], box.get('inst')) in instances:
                            donor_frame = donor_id.rsplit('#', 1)[0]
                            if donor_frame in ds['frames']:
                                sources.setdefault(donor_frame, ds['frames'][donor_frame])
                for index, box in enumerate(boxes):
                    if not box.get('synthetic') or box.get('p2_ground'):
                        continue
                    try:
                        plane, _, _ = ground_model.surface(box)
                        fixed_ground[str(index)] = {'plane_relative_center': plane.tolist()}
                    except ValueError as exc:
                        fixed_ground[str(index)] = {'error': str(exc)}
        if policy is not None and policy.provider.assets:
            for b in syn:
                anchor_fid,_,_ = b['donor'].partition('#')
                anchor = sources.get(anchor_fid)
                if anchor is None:
                    continue
                for row in policy.provider.assets.matches(anchor.get('group'),b):
                    source_fid = row['donor_id'].rsplit('#',1)[0]
                    if source_fid in ds['frames']:
                        sources.setdefault(source_fid,ds['frames'][source_fid])
        cloud=np.array(pts,copy=True);cloud.flags.writeable=False
        obst=np.array(pts0[np.asarray(g.h)>app.OBST_H[0]],copy=True);obst.flags.writeable=False
        token=secrets.token_hex(16);job=self.root/token;job.mkdir()
        snap={'token':token,'signature':sig,'points':cloud,'boxes':clean(boxes),'job':job,'frame_meta':clean({k:fr[k] for k in ('group','ts') if k in fr}), 'status':'PENDING','report':None,'busy':False}
        cameras={};camera_errors=[]
        try:
            for name in CAMERAS:
                try:
                    c=fr['cams'][name];p=app._abs(ds,c['path']);path=job/(name+'_original'+p.suffix.lower());path.write_bytes(p.read_bytes())
                    with Image.open(path) as im:im.verify()
                    cameras[name]={'original':path.name,'meta':clean({k:c[k] for k in ('K','R','t')}),'sha256':sha(path)}
                except (KeyError,ValueError,TypeError,OSError) as e:camera_errors.append(name+': '+str(e))
            req={'token':token,'dataset':sig['dataset'],'dataset_root':str(ds['_root']),'frame_id':sig['scene'],'frame':fr,'sources':sources,'boxes':snap['boxes'],'weather':sig['weather']['model'],'cameras':cameras,'points_sha256':array_hash(cloud),'camera_errors':camera_errors,'requested_objects':sig['k'],'p2_preflight':preflight,'fixed_preview':fixed_preview,'fixed_ground':fixed_ground}
            write(job/'input.json',req);np.save(job/'cloud.npy',cloud,allow_pickle=False);np.save(job/'obstacles.npy',obst,allow_pickle=False)
        except Exception:
            # The original view is still valid. Explicitly block P2 export if it cannot capture inputs.
            import shutil;shutil.rmtree(job,ignore_errors=True)
            view['p1p2_error']='Không lưu được snapshot P2. LiDAR P1 không bị sửa.';return view
        if policy is not None:
            try:
                r=policy.r.render(self.project,self.bank,self.threads,job,mask_provider=policy.provider,prepared_views=policy.accepted_views)
                r['runtime_seconds'] = round(time.perf_counter() - started, 3)
                self.finish_report(snap,r,req)
            except Exception as e:
                # Retain P1 geometry for diagnosis, never permit mismatched export.
                snap['report']=self.failure_report(snap, e);snap['status']='P2_ERROR'
                traceback.print_exc()
        with self.lock:
            self.snapshots[token]=snap
            # Keep up to four recent snapshots, never remove a running worker's inputs.
            self.prune()
        for index, row in enumerate(view['boxes']):
            if row['syn']:
                box = snap['boxes'][index]
                row['object_id'], row['donor_id'] = index, box.get('donor')
                row['pose_3d'] = {key:box[key] for key in GEOM}
        view['p1p2_token']=token
        return view
    def prune(self):
        import shutil
        while len(self.snapshots)>4:
            key=next((k for k,v in self.snapshots.items() if not v['busy']),None)
            if key is None:break
            old=self.snapshots.pop(key);shutil.rmtree(old['job'],ignore_errors=True)
    def get(self,token):
        require(isinstance(token,str) and TOKEN_RE.fullmatch(token),'Invalid P1 snapshot token')
        with self.lock:
            require(token in self.snapshots,'Snapshot hết hạn; chạy lại P1.');return self.snapshots[token]
    def render(self,token):
        # Serialized model subprocesses avoid exceeding the user's CPU/RAM budget.
        with self.render_lock:
            with self.lock:
                snap=self.get(token)
                if snap['report'] is not None:return snap['report']
                snap['busy']=True
            job=snap['job']
            try:
                cmd=[str(self.ai),'-u',str(HERE/'p2_render.py'),'--project',str(self.project),'--bank-dir',str(self.bank),'--job',str(job),'--threads',str(self.threads)]
                env=dict(os.environ,PYTHONIOENCODING='utf-8',PYTHONUNBUFFERED='1')
                with (job/'worker.log').open('w',encoding='utf-8') as f:
                    proc=subprocess.run(cmd,cwd=self.project,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=600)
                require(proc.returncode==0 and (job/'report.json').is_file(),'P2 worker failed: '+(job/'worker.log').read_text(encoding='utf-8',errors='replace')[-1800:])
                report=read(job/'report.json');self.finish_report(snap,report,read(job/'input.json'))
            except Exception as e:
                report=self.failure_report(snap, e)
            with self.lock:
                snap['report']=report;snap['status']=report['status'];snap['busy']=False;self.snapshots.move_to_end(token);self.prune()
            return report
    def failure_report(self, snap, error):
        objects = [(i, box) for i, box in enumerate(snap['boxes']) if box.get('synthetic')]
        records = [{'index':i, 'object_id':i, 'class':box['label'], 'box':box, 'donor_id':box.get('donor'),
                    'camera':name, 'status':'NOT_RENDERED', 'reason':str(error)}
                   for i, box in objects for name in CAMERAS]
        return {'status':'P2_ERROR', 'export_review_allowed':False, 'training_ready':False,
                'fusion_ready':False, 'human_qc':'PENDING', 'p1_token':snap['token'],
                'errors':[str(error)], 'cameras':{}, 'records':records,
                'visible_object_camera_pairs':0, 'rendered_object_camera_pairs':0,
                'resolved_object_camera_pairs':0, 'fully_occluded_object_camera_pairs':0,
                'requested_objects':snap['signature']['k'], 'synthetic_count':len(objects),
                'per_camera':{name:{'failed':len(objects)} for name in CAMERAS}}
    def finish_report(self,snap,report,req):
        report['p2_preflight']=req.get('p2_preflight');report['requested_objects']=req.get('requested_objects',snap['signature']['k'])
        self.verify_report(snap,report)
        pre=report['p2_preflight']
        report['shortfall'] = max(0, report['requested_objects'] - report['synthetic_count'])
        report['committed_by_class'] = dict(Counter(box['label'] for box in snap['boxes'] if box.get('synthetic')))
        report['rendered_unique_objects'] = len({r['object_id'] for r in report['records']
                                                if r['status'] == 'RENDERED_REVIEW_ONLY'})
        report['fixed_preview'] = req.get('fixed_preview', False)
        report['per_camera'] = {}
        for name in CAMERAS:
            rows = [r for r in report['records'] if r['camera'] == name]
            report['per_camera'][name] = {
                'visible': sum(r.get('visibility_status') == 'NO_OCCLUSION_DETECTED' for r in rows),
                'partial': sum(r.get('visibility_status') == 'PARTIALLY_OCCLUDED_ESTIMATED' for r in rows),
                'fully_occluded': sum(r['status'] == 'FULLY_OCCLUDED_ESTIMATED' for r in rows),
                'out_of_view': sum(r['status'] == 'OUT_OF_VIEW' for r in rows),
                'failed': sum(r['status'] == 'NOT_RENDERED' for r in rows),
            }
        if pre is not None and report['shortfall']:
            reasons = Counter(pre['p1_rejections'])
            report['placement_rejections'] = dict(reasons)
            details = ', '.join(f'{reason} ({count})' for reason, count in reasons.most_common(4))
            report['placement_note'] = (
                f"Committed {report['synthetic_count']}/{report['requested_objects']} objects. "
                + (pre['pool_error'] or details or 'No placement passed road, LiDAR and RGB checks.')
            )
        write(snap['job']/'report.json',report)
        snap['report']=report;snap['status']=report['status']
    def verify_report(self,snap,r):
        job=snap['job'];req=read(job/'input.json')
        require(r['p1_token']==snap['token'] and r['points_sha256']==array_hash(snap['points'])==req['points_sha256'] and r['boxes']==snap['boxes'],'P2 changed P1 geometry or points')
        require(r['training_ready'] is False and r['fusion_ready'] is False,'Review-only flag missing')
        syn={i:b for i,b in enumerate(snap['boxes']) if b.get('synthetic')}
        if (req.get('p2_preflight') or {}).get('policy')=='clear_daytime_object_sync':
            for b in syn.values():
                q=b['p2_ground'];require(-.10-1e-8<=q['min_gap_m']<=q['max_gap_m']<=.15+1e-8,'Ground contact evidence mismatch')
        expected={(i,n) for i in syn for n in CAMERAS}
        recs={(rec['index'],rec['camera']):rec for rec in r['records']};require(len(recs)==len(r['records']) and set(recs)==expected,'Missing object/camera record')
        for (i,n),rec in recs.items():
            require(rec['object_id']==i and rec['box']==syn[i] and rec['donor_id']==syn[i].get('donor'),
                    'Object identity mismatch')
            observation = rec.get('source_observation_id')
            if observation and rec['status'] in ('RENDERED_REVIEW_ONLY','FULLY_OCCLUDED_ESTIMATED'):
                from multiview_assets import dimensions_match
                anchor_id = syn[i]['donor']
                af, ai = anchor_id.rsplit('#',1)
                of, oi = observation.rsplit('#',1)
                anchor, source = req['sources'][af], req['sources'][of]
                a, b = anchor['boxes'][int(ai)], source['boxes'][int(oi)]
                require(rec.get('source_camera') in source.get('cams',{})
                        and a['label']==b['label'] and dimensions_match(a,b)
                        and (anchor_id==observation or (a.get('inst') and a['inst']==b.get('inst')
                             and anchor.get('group')==source.get('group'))),
                        'MULTIVIEW_REPORT_IDENTITY_MISMATCH')
        import p2_render as renderer
        visible=[rec for rec in recs.values() if rec['status']!='OUT_OF_VIEW']
        done=[rec for rec in visible if rec['status']=='RENDERED_REVIEW_ONLY']
        resolved=[rec for rec in visible if rec['status'] in renderer.RESOLVED]
        require(len(visible)==r['visible_object_camera_pairs'] and len(done)==r['rendered_object_camera_pairs'] and len(resolved)==r['resolved_object_camera_pairs'] and len(resolved)-len(done)==r['fully_occluded_object_camera_pairs'],'Render count mismatch')
        require(set(r['cameras'])==set(req['cameras']),'Camera coverage mismatch')
        for name,c in r['cameras'].items():
            o=req['cameras'][name];require(c['original']==o['original'] and c['after'] in (o['original'],name+'_after.png'),'Unexpected camera filename')
            require(sha(job/o['original'])==o['sha256'] and sha(job/c['after'])==c['sha256'],'Camera bytes changed')
            rendered=[rec for rec in done if rec['camera']==name];accounted=[rec for rec in resolved if rec['camera']==name]
            require(bool(rendered)==c['changed'],'Camera change flag mismatch')
            overlay_rows = ([rec for rec in visible if rec['camera']==name and 'roi_xyxy' in rec]
                            if req.get('fixed_preview') else accounted)
            require(c['overlay']==(name+'_cuboids.png' if overlay_rows else c['after']) and sha(job/c['overlay'])==c['overlay_sha256'],'Cuboid overlay mismatch')
            if overlay_rows:
                with Image.open(job/c['after']) as im:b=np.array(im.convert('RGB'))
                with Image.open(job/c['overlay']) as im:overlay=np.array(im.convert('RGB'))
                expected_overlay = renderer.cuboid_overlay(b, overlay_rows, o['meta'], include_failed=req.get('fixed_preview', False))
                require(np.array_equal(overlay,expected_overlay),'Projected cuboid overlay differs from exact P1 geometry')
            if accounted:
                with Image.open(job/c['original']) as im:a=np.array(im.convert('RGB'))
                with Image.open(job/c['after']) as im:b=np.array(im.convert('RGB'))
                require(a.shape==b.shape,'RGB dimensions mismatch');delta=np.any(a!=b,axis=2)
                union=np.zeros(delta.shape,bool)
                for rec in accounted:
                    require(rec['mask']==f'{name}_{rec["index"]}_mask.png','Unexpected mask filename')
                    with Image.open(job/rec['mask']) as im:mask=np.array(im.convert('L'))>0
                    require(mask.shape==delta.shape and not (mask&union).any(),'Visible masks overlap or wrong size')
                    count=int(mask.sum());full=rec['full_mask_pixels'];occluded=full-count
                    require(full>0 and count==rec['mask_pixels'] and occluded==rec['real_occluded_pixels']+rec['synthetic_occluded_pixels'] and rec['occluded']==bool(occluded) and abs(rec['occlusion_fraction']-occluded/full)<1e-8,'Occlusion count mismatch')
                    require((count>0 and (mask&delta).any() and rec['status']=='RENDERED_REVIEW_ONLY') or (count==0 and rec['status']=='FULLY_OCCLUDED_ESTIMATED'),'Rendered object missing in RGB')
                    union|=mask
                shadow_name = c.get('contact_shadow_mask')
                if shadow_name:
                    require(shadow_name == name + '_contact_shadow.png', 'Unexpected contact shadow filename')
                    with Image.open(job/shadow_name) as im:
                        shadow = np.array(im.convert('L')) > 0
                    require(shadow.shape == delta.shape and not (shadow & union).any()
                            and not (shadow & ~delta).any(), 'Invalid separate contact shadow mask')
                    union |= shadow
                require(not (delta&~union).any(),'RGB changed outside visible objects and contact shadows')
            if not rendered:require(c['after']==o['original'],'Unrendered camera changed')
        allowed=bool(syn and done and len(resolved)==len(visible) and {rec['index'] for rec in resolved}==set(syn) and not r['errors'] and set(req['cameras'])==set(CAMERAS))
        require(r['export_review_allowed']==allowed,'Invalid export gate')
    def visual_review(self,token,decision):
        require(decision in ('approve','reject'),'Invalid visual review decision')
        with self.lock:
            snap=self.get(token);r=snap['report']
            require(r is not None and not snap['busy'],'Snapshot not ready or busy')
            if decision=='approve':
                require(r['export_review_allowed'] and snap.get('visual_qc')!='REJECTED','Cannot approve rejected or incomplete snapshot')
            snap['visual_qc']='APPROVED_FOR_REVIEW' if decision=='approve' else 'REJECTED'
            r['visual_qc']=snap['visual_qc']
            write(snap['job']/'report.json',r)
            return {'visual_qc':snap['visual_qc']}
    def image(self,token,name,kind):
        require(name in CAMERAS and kind in ('original','after','overlay'),'Invalid camera request')
        with self.lock:
            snap=self.get(token);r=snap['report'];require(r and name in r['cameras'],'Camera result unavailable')
            c=r['cameras'][name];p=snap['job']/c[kind];return p.read_bytes(),'image/png' if p.suffix.lower()=='.png' else 'image/jpeg'
    @staticmethod
    def mask_rle(path):
        with Image.open(path) as image:
            mask = np.asarray(image.convert('L')) > 0
        # Row-major foreground runs [zero-based start, length].
        flat = np.r_[False, mask.ravel(), False]
        transitions = np.flatnonzero(flat[:-1] != flat[1:])
        runs = np.c_[transitions[::2], transitions[1::2]-transitions[::2]]
        return {'shape':list(mask.shape), 'order':'row-major', 'runs':runs.tolist()}

    def export(self,body,cookie):
        app=self.app;kind=body.get('kind');require(kind in ('cvat','cvat_push'),'Invalid export kind')
        token=body.get('p1p2_token')
        require(body.get('p2_policy')!='mesh_review' and not str(token).startswith('mesh-review-'),
                'Snapshot mesh chỉ dùng để xem xét. Xuất dữ liệu bị khóa.')
        with self.export_lock:
            with self.lock:
                snap=self.get(token);r=snap['report'];require(self.signature(body)==snap['signature'],'P1 parameters changed; rerun preview.')
                require(r and r['export_review_allowed'],'P2 chưa ghép đầy đủ camera của snapshot này; không xuất.');require(snap.get('visual_qc')=='APPROVED_FOR_REVIEW','Chưa duyệt ảnh RGB thực tế hoặc đã loại cảnh. Không xuất.');snap['busy']=True
            try:
                self.verify_report(snap,r);auth=app.cvat_auth(cookie) if kind=='cvat_push' else None
                job=snap['job'];req=read(job/'input.json');fid=req['frame_id'];out=self.export_root/token;out.mkdir(exist_ok=True)
                cams={n:{**req['cameras'][n]['meta'],'path':str(job/c['after'])} for n,c in r['cameras'].items()}
                key='p1p2_'+token
                with app.COMPUTE, tempfile.TemporaryDirectory(dir=out) as t:
                    temp=Path(t);app.MEM[key]=snap['points']
                    try:
                        boxes = [dict(b) for b in snap['boxes']]
                        for index,b in enumerate(boxes):
                            evidence = [row for row in r['records'] if row['object_id']==index]
                            if evidence:
                                b['occluded'] = object_occlusion(evidence)
                        ds={'name':'P1 + P2 review','frames':{fid:{**snap['frame_meta'],'bin':'mem:'+key,'boxes':boxes}}}
                        n,m=write_cvat(app.tools.cvat,ds,temp,images={fid:cams})
                        require(n==1 and m==len(snap['boxes']),'P1 exporter count mismatch')
                        # Confirm the actual generated task carries exactly the preview's RGB, PCD and camera matrices.
                        with zipfile.ZipFile(temp/'task.zip') as z:
                            names=z.namelist();pcd=[f for f in names if f.endswith('.pcd')];require(len(pcd)==1 and z.read(pcd[0])==app.tools.pcd_bytes(snap['points']),'PCD mismatch')
                            for cam,c in cams.items():
                                suffix=Path(c['path']).suffix;matches=[x for x in names if x.startswith('related_images/') and x.endswith('_'+cam+suffix)]
                                require(len(matches)==1 and z.read(matches[0])==Path(c['path']).read_bytes(),'CVAT RGB mismatch: '+cam)
                                mat=json.loads(z.read(matches[0]+'.json'))['meta']['sensorsData'];require(mat['intrinsicMatrix']==[v for row in c['K'] for v in row] and mat['extrinsicMatrix']==[v for row,tv in zip(c['R'],c['t']) for v in (*row,tv)],'CVAT calibration mismatch')
                        with zipfile.ZipFile(temp/'annotations.zip') as z:
                            doc=json.loads(z.read('annotations/default.json'));anns=doc['items'][0]['annotations'];labels=doc['categories']['label']['labels'];require(len(anns)==len(snap['boxes']),'Annotation mismatch')
                            for index, (a,b) in enumerate(zip(anns,snap['boxes'])):
                                require(a['id']==index and a['position']==[round(b[k],3) for k in 'xyz'] and a['rotation']==__import__('cvatio').rotation(b) and a['scale']==[round(b[k],3) for k in ('length','width','height')] and labels[a['label_id']]['name']==b['label'] and a['attributes']['origin']==('synthetic' if b.get('synthetic') else 'real'),'Cuboid export mismatch')
                        review = copy.deepcopy(r)
                        for item in review['inserted_annotations_2d']:
                            item['visible_mask_rle'] = self.mask_rle(job/item['mask'])
                        for camera in review['cameras'].values():
                            filename = camera.get('contact_shadow_mask')
                            if filename:
                                camera['contact_shadow_rle'] = self.mask_rle(job/filename)
                        write(temp/'review.json', review)
                        for f in ('task.zip','annotations.zip','review.json'):(temp/f).replace(out/f)
                    finally:app.MEM.pop(key,None)
                result={'message':f'P1 + P2 REVIEW ONLY: 1 frame, {m} cuboid; {r["rendered_object_camera_pairs"]} vật-camera đã ghép RGB.','files':['task.zip','annotations.zip','review.json'],'file_base':'/api/p1p2/file/'+token}
                if auth is not None:
                    tid=app.cvat_upload(auth,'P1 + P2 REVIEW ONLY | '+fid,sorted({b['label'] for b in snap['boxes']}),out);result['url']=f'{app.CVAT}/tasks/{tid}';result['message']+=f' CVAT task #{tid}.'
                return result
            finally:
                with self.lock:snap['busy']=False;self.prune()

def handler(app,bridge):
    class H(app.Handler):
        def route(self,method):
            u=urlparse(self.path);q=parse_qs(u.query);param=lambda k:q.get(k,[''])[0]
            if not self.local():return self.send(403,{'error':'Local only'})
            try:
                mesh_token = param('token').startswith('mesh-review-')
                mesh = bridge.mesh_for_token(param('token')) if mesh_token else bridge.mesh_review
                if method=='GET' and mesh_token:
                    require(mesh is not None,'Mesh review snapshot expired.')
                if method=='GET' and u.path=='/':return self.send(200,bridge.page.encode('utf-8'),'text/html; charset=utf-8')
                if method == 'GET' and u.path == '/api/play':
                    client = param('preview_client')
                    bridge.local.preview = None
                    if len(client) == 36:
                        ticket = object()
                        with bridge.lock:
                            bridge.preview_requests[client] = ticket
                            bridge.preview_requests.move_to_end(client)
                            while len(bridge.preview_requests)>64:
                                bridge.preview_requests.popitem(last=False)
                        bridge.local.preview = (client,ticket)
                native = getattr(bridge, 'av2_studio', None)
                if native and method == 'GET' and u.path == '/api/play' and param('dataset') in app.NATIVE_DATASETS:
                    try:
                        return self.send(200, clean(native.play(q)))
                    except (ValueError, KeyError) as exc:
                        return self.send(409, {'error':str(exc)})
                if native and param('token').startswith('av2-') and method == 'GET':
                    token, camera, kind = param('token'), param('camera'), param('kind')
                    with native.lock:
                        if u.path == '/api/p1p2/render':
                            return self.send(200, clean(native.report(token)))
                        if u.path == '/api/p1p2/rgb':
                            return self.send(200, native.image(token,camera,kind), 'image/jpeg')
                        if u.path == '/api/p1p2/proof':
                            return self.send(200, clean(native.proof(token,camera)))
                        if u.path == '/api/p1p2/rain-proof':
                            return self.send(200, clean(native.rain_proof(token,camera,param('control') or 'correct')))
                        if u.path == '/api/p1p2/rain-layers':
                            return self.send(200,clean(native.rain_layers(token)))
                        if u.path == '/api/p1p2/rain-diagnostic' and param('mode')=='controlled':
                            rate = app.num(q,"rate",25,1,200)
                            return self.send(200, native.rain_diagnostic(token,camera or "ring_front_center",rate))
                        if u.path == '/api/p1p2/rain-buffer':
                            return self.send(200, native.buffer_image(token,camera,kind), 'image/png')
                        if u.path == '/api/p1p2/rain-export':
                            return self.send(200, native.rain_export(token,camera), 'application/zip',
                                             [('Content-Disposition','attachment; filename="av2-rain-snapshot.zip"')])
                        if u.path == '/api/p1p2/av2-cvat':
                            return self.send(200, native.cvat(token), 'application/zip',
                                             [('Content-Disposition','attachment; filename="av2-cvat-review.zip"')])
                        return self.send(409, {'error':native.summary()['synthetic_capability']})
                if method=='GET' and u.path in ('/api/av2/logs','/api/av2/frame','/api/av2/image'):
                    av2 = getattr(bridge, 'av2_review', None)
                    require(av2 is not None, 'AV2 dataset root is unavailable')
                    with av2.lock:
                        if u.path.endswith('/logs'):
                            return self.send(200, av2.manifest())
                        data, images = av2.preview(param('log'), int(param('sweep')), param('camera'),
                                                   int(param('seed') or 42), float(param('rate') or 25))
                    if u.path.endswith('/frame'):
                        return self.send(200, clean(data))
                    return self.send(200, images[param('kind')], 'image/jpeg')
                if method=='GET' and u.path=='/api/p1p2/manual-catalog':
                    return self.send(200,clean(bridge.synthetic_assets.catalog))
                if method=='GET' and u.path=='/api/p1p2/manual-evidence':
                    from manual_mesh import evidence
                    require(mesh is not None and mesh_token,'Manual mesh snapshot required')
                    return self.send(200,evidence(mesh,param('token')),'application/zip',
                                     [('Content-Disposition','attachment; filename="manual-mesh-evidence.zip"')])
                if method=='GET' and u.path=='/api/play' and param('mode')=='b0' and mesh and (
                        param('p2_mesh_asset') or param('labels') in EXTRA_MESH_CLASSES):
                    from manual_mesh import play
                    if param('labels') in EXTRA_MESH_CLASSES:
                        q['p2_random_label'] = q.pop('labels')
                    return self.send(200,play(mesh,q,random_mixed=True))
                if method == 'GET' and u.path == '/api/play' and q.get('mode', ['p1'])[0] in ('p1', 'manual'):
                    if 'labels' in q:
                        q['labels'] = list(dict.fromkeys(canonical_class(label) for label in q['labels']))
                    if param('mode') == 'manual' and 'picks' in q:
                        picks = json.loads(param('picks'))
                        if isinstance(picks, list):
                            for pick in picks:
                                if isinstance(pick, dict) and isinstance(pick.get('label'), str):
                                    pick['label'] = canonical_class(pick['label'])
                            q['picks'] = [json.dumps(picks)]
                    random_p1 = param('mode') in ('','p1')
                    if random_p1 and mesh is not None and param('p2_mesh_asset') and not param('labels'):
                        selected = [label for label,rows in bridge.synthetic_assets.catalog.items()
                                    if param('p2_mesh_asset') in rows]
                        require(len(selected)==1,'ASSET_NOT_REGISTERED_FOR_SYNTHETIC_CLASS')
                        q['labels'] = selected
                    q.pop('p2_random_label', None)
                    if random_p1 and mesh is not None:
                        from animal_donors import SOURCES
                        if q.get('labels') == [param('labels')] and (param('labels') in SOURCES or param('labels') in EXTRA_MESH_CLASSES):
                            q['p2_random_label'] = q.pop('labels')
                    if param('p2_weather_from'):
                        from manual_mesh import play
                        owner = bridge.mesh_for_token(param('p2_weather_from'))
                        require(owner is not None,'Snapshot thời tiết đã hết hạn.')
                        return self.send(200,play(owner,q,weather_from=param('p2_weather_from')))
                    if not random_p1 and mesh is not None:
                        from manual_mesh import play
                        return self.send(200,play(mesh,q))
                    if random_p1 and mesh is not None and not param('labels'):
                        if param('random_scene')=='1':
                            return self.send(200,bridge.play_random_scene(q,mesh=mesh,mixed=True))
                        from manual_mesh import play
                        return self.send(200,play(mesh,q,random_mixed=True))
                    mesh_requested = param('p2_policy')=='mesh_review'
                    labels = (app.labels_arg(param('dataset'),q.get('labels'))
                              if bridge.mesh_reviews and (random_p1 or mesh_requested) else [])
                    selected_mesh = bridge.mesh_reviews.get(labels[0]) if len(labels)==1 else None
                    auto_mesh = selected_mesh is not None and random_p1
                    if mesh_requested or auto_mesh:
                        mesh = selected_mesh
                        require(mesh is not None,'Lớp đang chọn chưa có donor mesh đạt kiểm định.')
                        q['p2_mesh_camera_policy']=['review' if param('p2_policy')=='mesh_review' else 'strict']
                        q['p2_policy']=['mesh_review']
                        if param('random_scene')=='1':
                            return self.send(200,bridge.play_random_scene(q,mesh=mesh))
                        if (param('p2_find_frame')=='1' and param('p2_mesh_delete')!='1'
                            and not param('p2_mesh_from') and not param('p2_mesh_pose')):
                            return self.send(200,mesh.play_with_scene_search(q))
                        return self.send(200,mesh.play(q))
                    preview = bridge.play_random_scene(q) if param('random_scene') == '1' else bridge.play(q)
                    return self.send(200, preview)
                if method=='GET' and u.path=='/api/p1p2/render':
                    return self.send(200,mesh.report(param('token')) if mesh and mesh_token else bridge.render(param('token')))
                if method=='GET' and u.path=='/api/p1p2/proof':
                    return self.send(200,mesh.proof(param('token'),param('camera'),include_rain=param('objects_only')!='1') if mesh and mesh_token
                                     else {'status':'NOT_VERIFIED','rows':[]})
                if method=='GET' and u.path=='/api/p1p2/rain-diagnostic':
                    require(mesh is not None and mesh_token,'Mesh review required')
                    return self.send(200,mesh.rain_diagnostic(param('token'),param('mode'),param('rate')))
                if method=='GET' and u.path=='/api/p1p2/rain-proof':
                    require(mesh is not None and mesh_token,'Mesh review required')
                    return self.send(200,mesh.rain_proof(param('token'),param('camera'),param('control')))
                if method=='GET' and u.path=='/api/p1p2/rain-export':
                    require(mesh is not None and mesh_token,'Mesh review required')
                    return self.send(200,mesh.rain_export(param('token')),'application/zip',
                                     [('Content-Disposition','attachment; filename="rain-snapshot.zip"')])
                if method=='GET' and u.path=='/api/p1p2/rain-buffer':
                    require(mesh is not None and mesh_token,'Mesh review required')
                    return self.send(200,mesh.rain_buffer_image(param('token'),param('camera'),param('kind')),'image/png')
                if method=='GET' and u.path=='/api/p1p2/cycles':
                    require(mesh is not None and mesh_token,'Mesh review required')
                    require(not mesh.get(param('token')).get('manual_mesh'),'Đặt tay dùng Fast Preview.')
                    return self.send(200,mesh.cycles(param('token'),param('camera')))
                if method=='GET' and u.path=='/api/p1p2/rgb':
                    args=param('token'),param('camera'),param('kind')
                    data,ctype=mesh.image(*args,param('backend')) if mesh and mesh_token else bridge.image(*args)
                    return self.send(200,data,ctype)
                if method=='GET' and u.path.startswith('/api/p1p2/file/'):
                    parts=u.path.split('/');require(len(parts)==6 and TOKEN_RE.fullmatch(parts[4].removeprefix('mesh-review-')) and parts[5] in ('task.zip','annotations.zip','review.json'),'Invalid export path')
                    f=bridge.export_root/parts[4]/parts[5];return self.send(200,f.read_bytes(),'application/zip' if f.suffix=='.zip' else 'application/json',[('Content-Disposition',f'attachment; filename="P1P2-{f.name}"')])
                if method=='POST' and u.path=='/api/p1p2/review':
                    require(self.headers.get('Content-Type')=='application/json','JSON required');n=int(self.headers.get('Content-Length','0'));require(0<n<=1024,'Invalid body size');body=json.loads(self.rfile.read(n))
                    token = body.get('token')
                    if native and str(token).startswith('av2-'):
                        with native.lock:
                            return self.send(200,native.review(token,body.get('decision')))
                    reviewer = bridge.mesh_for_token(token) if str(token).startswith('mesh-review-') else bridge
                    require(reviewer is not None,'Mesh review snapshot expired.')
                    return self.send(200,reviewer.visual_review(body.get('token'),body.get('decision')))
                if method=='POST' and u.path=='/api/play/export':
                    require(self.headers.get('Content-Type')=='application/json','JSON required');n=int(self.headers.get('Content-Length','0'));require(0<n<=1024*1024,'Invalid body size');body=json.loads(self.rfile.read(n))
                    if native and (body.get('dataset') in app.NATIVE_DATASETS
                                   or str(body.get('p1p2_token')).startswith('av2-')):
                        return self.send(409, {'error':native.summary()['synthetic_capability']})
                    if str(body.get('p1p2_token')).startswith('mesh-review-'):
                        mesh = bridge.mesh_for_token(body.get('p1p2_token'))
                        require(mesh is not None,'Mesh review unavailable')
                        return self.send(200,mesh.export(body,self.headers.get('Cookie')))
                    require(body.get('p2_policy')!='mesh_review','Cần snapshot Truck Mesh đã duyệt.')
                    require(body.get('mode')!='manual' or mesh is None,
                            'Đặt tay GLB chỉ xuất bằng chứng từ snapshot đồng bộ.')
                    use_bridge = (body.get('mode','p1') == 'p1'
                                  or body.get('mode') == 'manual' and bridge.manual_sync(bridge.signature(body)))
                    result = (bridge.export(body, self.headers.get('Cookie')) if use_bridge
                              else app.quick_export(body, self.headers.get('Cookie')))
                    return self.send(200,result)
                return super().route(method)
            except (PreviewSuperseded,BrokenPipeError,ConnectionResetError,ConnectionAbortedError):return
            except Exception as e:
                traceback.print_exc();return self.send(400,{'error':str(e)})
    return H

def configure_batch_metadata(app):
    def read_meta(rid):
        path = app.run_dir(rid) / 'meta.json'
        try:
            return read(path)
        except UnicodeDecodeError:
            # Existing Windows batches used the platform's default encoding.
            return json.loads(path.read_text())

    def write_meta(meta):
        path = app.RUNS / meta['id'] / 'meta.json'
        temporary = path.with_name(f'.meta-{secrets.token_hex(8)}.tmp')
        try:
            write(temporary, meta)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

    def list_runs():
        rows = []
        for path in sorted(app.RUNS.glob('*/meta.json'), reverse=True):
            try:
                row = read_meta(path.parent.name)
            except (json.JSONDecodeError, UnicodeDecodeError):
                # Leave an incomplete historical batch in place for recovery.
                continue
            if row['status'] == 'running' and app.JOB['id'] != row['id']:
                row.update(status='error', error='Máy chủ đã dừng khi lô đang chạy.')
            rows.append(row)
        return rows

    app.read_meta, app.write_meta, app.list_runs = read_meta, write_meta, list_runs


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--project',type=Path,required=True);p.add_argument('--bank-dir',type=Path,required=True);p.add_argument('--ai-python',type=Path,required=True);p.add_argument('--threads',type=int,default=4);p.add_argument('--port',type=int,default=8933);p.add_argument('--cvat',default='http://localhost:8080')
    p.add_argument('--cycles-blender',type=Path,help='Portable Blender executable for optional mesh review')
    p.add_argument('--runs-dir',type=Path,help='Writable directory for Studio batches and quick exports')
    p.add_argument('--assets',type=Path,help='Root of the GLB asset bank')
    p.add_argument('--av2-root',type=Path,help='Local Argoverse 2 Sensor dataset root')
    a=p.parse_args()
    if a.assets: os.environ['P1P2_ASSETS'] = str(a.assets.resolve())
    require(1<=a.threads<=16 and 1024<=a.port<=65535,'Invalid threads/port');require(re.fullmatch(r'http://(localhost|127\.0\.0\.1)(:[0-9]+)?',a.cvat),'CVAT must be local');require(a.ai_python.is_file(),'Missing AI Python: '+str(a.ai_python))
    require(Path(sys.executable).resolve()==a.ai_python.resolve(),'Run this launcher with the camera-ai Python (same as --ai-python).')
    project=a.project.resolve();sys.path.insert(0,str(project));import app
    require(Path(app.__file__).resolve()==project/'app.py','Incorrect P1 source');app.PORT=a.port;app.CVAT=a.cvat
    runs_dir = a.runs_dir
    if runs_dir is None:
        try:
            app.RUNS.mkdir(parents=True, exist_ok=True)
            probe = app.RUNS / ('.studio-write-test-' + secrets.token_hex(8))
            probe.mkdir()
            probe.rmdir()
        except PermissionError:
            # The project can be shared read-only while the Studio workspace is writable.
            runs_dir = HERE / 'runs' / 'studio_batches'
    if runs_dir is not None:
        app.RUNS = runs_dir.resolve()
        app.RUNS.mkdir(parents=True, exist_ok=True)
        app.QUICK = app.RUNS / 'quick'
    print(f'Studio batches: {app.RUNS}', flush=True)
    configure_batch_metadata(app)
    bridge=Bridge(app,project,a.bank_dir.resolve(),a.ai_python.resolve(),a.threads,
                  a.cycles_blender.resolve() if a.cycles_blender else None,
                  state_dir=app.RUNS / 'p1p2_state' if runs_dir is not None else None)
    av2_root = a.av2_root or HERE.parents[1]/'datasets'/'argoverse2-mini'
    if a.av2_root is not None or (av2_root/'val').is_dir():
        from av2_adapter import Av2Dataset
        from av2_rain import Av2Review
        from av2_studio import Av2Studio
        dataset = Av2Dataset(av2_root)
        bridge.av2_review = Av2Review(dataset)
        bridge.av2_studio = Av2Studio(app, dataset, clean, bridge)
    server=ThreadingHTTPServer(('127.0.0.1',a.port),handler(app,bridge));server.daemon_threads=False;print(f'Random P1 + auto RGB P2: http://localhost:{a.port}/#thu-nhanh',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close();bridge.close()
if __name__=='__main__':main()
