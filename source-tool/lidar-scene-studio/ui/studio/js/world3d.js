/* world3d.js: draws one scene rebuilt by worldbake.py. Loaded only when the 3D scene view is first opened (world.js).
   Ground = one photo stitched from every camera frame, structures = coloured LiDAR points, labelled objects = GLB models
   (worldmodels.py) sized to their box and painted with the colour the cameras saw. Coordinates: metres, z up, scene origin. */
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { MeshoptDecoder } from "three/addons/libs/meshopt_decoder.module.js";
import { clone as cloneSkinned } from "three/addons/utils/SkeletonUtils.js";

const PAINTED = new Set(["car", "truck", "bus", "trailer", "construction_vehicle", "barrier", "emergency_vehicle"]);   // classes repainted with the camera colour
const BY_HEIGHT = new Set(["pedestrian", "pedestrian_child", "traffic_cone"]), BY_LENGTH = new Set(["bicycle", "motorcycle"]);   // scaled as a whole; the rest stretch to their box
const NOT_BODY = /glass|window|windshield|tire|tyre|wheel|rubber|rim|light|lamp|chrome|interior|seat|plate|mirror|grill/i;
const TYPICAL = { car: [4.6, 1.9, 1.7], truck: [7, 2.5, 3], bus: [11, 2.9, 3.4], trailer: [10, 2.5, 3.5], construction_vehicle: [6, 2.7, 3], motorcycle: [2.1, 0.8, 1.5], bicycle: [1.8, 0.6, 1.3],
  pedestrian: [0.7, 0.7, 1.75], pedestrian_child: [0.4, 0.4, 0.9], traffic_cone: [0.4, 0.4, 0.7], barrier: [2, 0.6, 1] };   // size of an inserted object until the engine reports its real box
const hash = (s) => { let h = 2166136261; for (const c of s) h = Math.imul(h ^ c.charCodeAt(0), 16777619); return h >>> 0; };
const turn = (a, b, k) => a + (((b - a + Math.PI) % (2 * Math.PI) + 2 * Math.PI) % (2 * Math.PI) - Math.PI) * k;   // shortest way round

/* ---------------------------------------------------------------- drawing */
export function createWorld(canvas, onTime, onCamera) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
  renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 0.62;
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(48, 1, 0.3, 3000);
  camera.up.set(0, 0, 1);
  const controls = new OrbitControls(camera, canvas);
  Object.assign(controls, { maxPolarAngle: 1.54, minDistance: 2, maxDistance: 400, zoomToCursor: true, zoomSpeed: 1.3 });
  controls.mouseButtons = { LEFT: THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.DOLLY, RIGHT: THREE.MOUSE.PAN };

  /* Sky: a dome that fades from haze at the horizon to blue overhead, with a soft glow round the sun. Written in display colours, like the ground photo. */
  const sky = new THREE.Mesh(new THREE.SphereGeometry(2000, 32, 16), new THREE.ShaderMaterial({ side: THREE.BackSide, depthWrite: false, fog: false,
    uniforms: { low: { value: new THREE.Vector3() }, high: { value: new THREE.Vector3() }, sunDir: { value: new THREE.Vector3(0, 0, 1) }, glow: { value: 1 } },
    vertexShader: "varying vec3 vDir; void main() { vDir = normalize(position); gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }",
    fragmentShader: `uniform vec3 low, high, sunDir; uniform float glow; varying vec3 vDir;
      void main() { vec3 d = normalize(vDir); float h = pow(clamp(d.z, 0.0, 1.0), 0.45), s = max(dot(d, sunDir), 0.0);
        gl_FragColor = vec4(mix(low, high, h) + glow * (0.10 * pow(s, 8.0) + 0.5 * pow(s, 600.0)), 1.0); }`,
  }));
  const hemi = new THREE.HemisphereLight(0xdfe9f5, 0x55524c, 1.1), sun = new THREE.DirectionalLight(0xfff3e0, 3.2);
  hemi.position.set(0, 0, 1);
  sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048); sun.shadow.bias = -0.0004; sun.shadow.normalBias = 0.04;
  Object.assign(sun.shadow.camera, { left: -55, right: 55, top: 55, bottom: -55, near: 1, far: 400 }); sun.shadow.camera.updateProjectionMatrix();
  const content = new THREE.Group(), actors = new THREE.Group();
  scene.add(sky, hemi, sun, sun.target, content, actors);
  const pmrem = new THREE.PMREMGenerator(renderer), sunDir = new THREE.Vector3(0.4, 0.3, 0.86);
  const haze = new THREE.Vector3(0.74, 0.79, 0.84);   // sRGB, as the unlit ground and points use it

  let meta = null, tracks = [], ego = null, time = 0, playing = false, rate = 1, follow = true, raf = 0, last = 0, points = null, lastEgo = null;
  let road = null, heightAt = () => 0, placed = [], placedKey = "", models = {}, modelUrl = null;
  const inserted = new THREE.Group(); scene.add(inserted);
  const protos = new Map(), painted = new Map();
  const loader = new GLTFLoader(); loader.setMeshoptDecoder(MeshoptDecoder);

  /* Structure points. Drawn as flat discs they look like confetti up close, so they are blended into surfaces instead
     (the splatting of point-cloud viewers such as Potree): 1) depth only; 2) colour, added up with a weight that falls off from
     the centre, each disc pulled towards the eye by about its own width before the depth test, so the front layer mixes and
     what lies well behind it does not; 3) one screen-size quad in the main scene divides colour by weight and writes the depth
     back, so cars and the road hide points and points hide them as usual. Without float render targets the discs are drawn as they are. */
  const smooth = renderer.capabilities.isWebGL2 && renderer.extensions.has("EXT_color_buffer_float");
  const splatVert = `attribute vec4 rgb; uniform float size, scale; varying vec3 vC; varying float vD;   // rgb.a: distance to the 4th nearest point, 1.0 = 1 m (worldbake)
    void main() { vC = rgb.rgb; vec4 mv = modelViewMatrix * vec4(position, 1.0); vD = -mv.z; gl_Position = projectionMatrix * mv; gl_PointSize = clamp(size * clamp(rgb.a, 0.07, 0.36) * scale / vD, LO, HI);
      #ifdef PULL
      float pull = min(max(0.3, 0.75 * gl_PointSize * vD / scale), vD * 0.5);   // sparse foliage has big discs and is deep: it mixes over a deeper layer
      vec4 front = projectionMatrix * vec4(mv.xy, mv.z + pull, 1.0); gl_Position.z = front.z / front.w * gl_Position.w;
      #endif
    }`;
  const sizes = { size: { value: smooth ? 2.6 : 1.2 }, scale: { value: 800 } }, lohi = smooth ? { LO: "3.0", HI: "140.0" } : { LO: "2.0", HI: "48.0" };   // size: disc diameter, in point spacings
  const air = { haze: { value: haze }, dens: { value: 1 / 360 }, dim: { value: 1 } };   // shared by both ways of drawing points: haze colour, fog density, how dull the weather makes them
  const pointMat = new THREE.ShaderMaterial({ uniforms: { ...sizes, ...air }, defines: lohi, vertexShader: splatVert,
    fragmentShader: `uniform vec3 haze; uniform float dens, dim; varying vec3 vC; varying float vD;
      void main() { vec2 p = gl_PointCoord - 0.5; if (dot(p, p) > 0.25) discard; gl_FragColor = vec4(mix(dim * vC, haze, 1.0 - exp(-dens * dens * vD * vD)), 1.0); }` });
  const depthMat = new THREE.ShaderMaterial({ uniforms: sizes, defines: lohi, vertexShader: splatVert, colorWrite: false,
    fragmentShader: `void main() { vec2 p = gl_PointCoord - 0.5;
      float n = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715))));   // a ragged edge, pixel by pixel: one disc in front of a far layer then ends in a grain, not in a drawn circle
      if (dot(p, p) > 0.02 + 0.07 * n) discard; gl_FragColor = vec4(0.0); }` });   // the core of the disc only: under its faint rim the layer behind still shows, or every disc would wear a halo of sky
  const sumMat = new THREE.ShaderMaterial({ uniforms: { ...sizes, ...air }, defines: { ...lohi, PULL: 1 }, vertexShader: splatVert, depthWrite: false, transparent: true,
    blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, blendSrcAlpha: THREE.OneFactor, blendDstAlpha: THREE.OneFactor,
    fragmentShader: `uniform vec3 haze; uniform float dens, dim; varying vec3 vC; varying float vD;
      void main() { vec2 p = gl_PointCoord - 0.5; float r = dot(p, p) * 4.0; if (r > 1.0) discard; float w = exp(-4.0 * r);
        gl_FragColor = vec4(mix(dim * vC, haze, 1.0 - exp(-dens * dens * vD * vD)) * w, w); }` });   // haze goes on here, where each disc still knows how far it is
  const pointScene = new THREE.Scene(), splats = new THREE.WebGLRenderTarget(4, 4, { type: THREE.HalfFloatType, minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter, depthTexture: new THREE.DepthTexture(4, 4) });
  const resolve = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.ShaderMaterial({ transparent: true,
    uniforms: { sum: { value: splats.texture }, depth: { value: splats.depthTexture }, },
    vertexShader: "varying vec2 vUv; void main() { vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }",
    fragmentShader: `uniform sampler2D sum, depth; varying vec2 vUv;
      void main() { vec4 a = texture2D(sum, vUv); if (a.a < 0.02) discard;
        gl_FragColor = vec4(a.rgb / a.a, smoothstep(0.02, 0.35, a.a));
        gl_FragDepth = texture2D(depth, vUv).x; }` }));   // depth 1: only the faint rim of a disc is here. It passes the depth test against open sky alone, which gives foliage a soft outline there.
  resolve.frustumCulled = false; resolve.renderOrder = -1; resolve.visible = false;
  if (smooth) scene.add(resolve);

  function free(g) { g.traverse((o) => { o.geometry?.dispose(); for (const m of [].concat(o.material || [])) { m.map?.dispose(); m.dispose(); } }); g.clear(); }

  /* Weather of the project (the numbers the LiDAR engine uses: fog by visibility in metres, rain by mm/h and how wet the road is).
     Fog and rain both thicken the haze, grey the sky and take the sun and its shadows away; rain adds streaks round the camera
     and a sheen on the road. Streaks fall only while the scene plays, so the play button stops them too. */
  const RAIN = 16000, BOX = new THREE.Vector3(44, 44, 26), seeds = new Float32Array(RAIN * 6), ends = new Float32Array(RAIN * 2);
  for (let i = 0; i < RAIN; i++) { const x = Math.random(), y = Math.random(), z = Math.random(); seeds.set([x, y, z, x, y, z], i * 6); ends[i * 2 + 1] = 1; }
  const rainGeo = new THREE.BufferGeometry();
  rainGeo.setAttribute("position", new THREE.BufferAttribute(seeds, 3)); rainGeo.setAttribute("end", new THREE.BufferAttribute(ends, 1));
  const rain = new THREE.LineSegments(rainGeo, new THREE.ShaderMaterial({ transparent: true, depthWrite: false,
    uniforms: { t: { value: 0 }, box: { value: BOX }, fall: { value: new THREE.Vector3(1.6, 0.5, -9) }, tint: { value: new THREE.Vector3(0.8, 0.84, 0.9) } },
    vertexShader: `attribute float end; uniform float t; uniform vec3 box, fall; varying float vA;
      void main() { float k = 0.75 + 0.5 * fract(position.x * 71.3 + position.y * 13.7);   // big drops fall faster than small ones
        vec3 q = mod(position * box + fall * k * t - cameraPosition + 0.5 * box, box) - 0.5 * box;   // the same drops wrap round the camera wherever it goes
        vA = (1.0 - smoothstep(0.55, 1.0, length(q.xy) / (0.5 * box.x))) * (0.55 - 0.4 * end);   // bright head, faint tail
        gl_Position = projectionMatrix * viewMatrix * vec4(cameraPosition + q - fall * k * 0.055 * end, 1.0); }`,   // a streak: where the drop was 1/18 s ago
    fragmentShader: "uniform vec3 tint; varying float vA; void main() { gl_FragColor = vec4(tint, vA); }" }));
  rain.frustumCulled = false; rain.visible = false; scene.add(rain);
  /* Tyre spray: a mist thrown up behind each rear wheel of a vehicle that is moving on a wet road. One set of 140 puffs is shared;
     each vehicle has its own copy placed at its tail and stretched by its speed (x), half its width (y) and how high it rises (z).
     Like the rain, it moves only while the scene plays. */
  const SPRAYS = new Set(["car", "truck", "bus", "trailer", "construction_vehicle", "motorcycle"]);
  const sprayGeo = new THREE.BufferGeometry();
  sprayGeo.setAttribute("position", new THREE.BufferAttribute(Float32Array.from({ length: 140 * 3 }, Math.random), 3));
  const sprayMat = new THREE.ShaderMaterial({ transparent: true, depthWrite: false,
    uniforms: { t: rain.material.uniforms.t, scale: sizes.scale, amount: { value: 0 }, tint: { value: new THREE.Vector3(1, 1, 1) } },
    vertexShader: `uniform float t, scale, amount; varying float vA;
      void main() { float age = fract(position.x + t * (0.7 + 0.5 * position.z)), side = position.y < 0.5 ? -1.0 : 1.0, r = fract(position.y * 2.0);
        vec4 mv = modelViewMatrix * vec4(-age, side * 0.8 + (r - 0.5) * (0.3 + 1.3 * age), 0.15 + age * (0.3 + position.z), 1.0);   // back, outwards, up
        vA = amount * 0.11 * smoothstep(0.0, 0.3, age) * (1.0 - age);   // thin at the wheel, thickest a little behind, gone at the end
        gl_Position = projectionMatrix * mv; gl_PointSize = min((0.5 + 2.4 * age) * scale / -mv.z, 400.0); }`,   // a puff grows and thins as it drifts back
    fragmentShader: "uniform vec3 tint; varying float vA; void main() { vec2 p = gl_PointCoord - 0.5; float d = dot(p, p) * 4.0; if (d > 1.0) discard; gl_FragColor = vec4(tint, vA * (1.0 - d)); }" });
  let wx = { model: "none" }, sunAt = null, shade = null, sheen = null, lanes = null, showLanes = true;
  function light() {
    const dir = sunAt, night = !!dir && dir[2] < 0.08;   // no sun position known: assume day
    const fog = wx.model === "fog", wet = wx.model === "rain", dark = night ? 0.16 : 1;
    const thick = fog ? Math.max(0, Math.min(1, 1 - wx.v / 600)) : wet ? 0.85 : 0;   // how much of the sun the weather takes away
    const sight = fog ? wx.v : wet ? Math.min(720, Math.max(160, 11600 * wx.rate ** -0.63)) : 720;   // metres; rain: an empirical fit of visibility to rain rate
    const gloom = wet ? 0.82 : 1 - 0.1 * thick;   // the unlit ground photo and points were taken in sunshine
    sunDir.set(...(night ? [0.35, 0.25, 0.9] : dir || [0.4, 0.3, 0.86])).normalize();
    if (night) haze.set(0.10, 0.12, 0.16); else if (fog) haze.set(0.80, 0.82, 0.84); else if (wet) haze.set(0.66, 0.69, 0.72); else haze.set(0.78, 0.83, 0.88);
    const u = sky.material.uniforms;
    u.low.value.copy(haze); u.sunDir.value.copy(sunDir); u.glow.value = night ? 0 : 1 - thick;
    u.high.value.set(...(night ? [0.02, 0.03, 0.07] : [0.30, 0.52, 0.86])).lerp(new THREE.Vector3(0.74, 0.76, 0.78).multiplyScalar(wet ? 0.82 * dark : dark), thick ? 0.55 + 0.45 * thick : 0);
    sun.intensity = (night ? 0.5 : 3.2) * (1 - 0.88 * thick); hemi.intensity = (night ? 0.45 : 1.1) * (1 + 0.35 * thick) * (wet ? 0.8 : 1);
    const env = new THREE.Scene(); env.add(sky);
    scene.environment?.dispose(); scene.environment = pmrem.fromScene(env).texture;
    scene.add(sky);
    scene.fog = new THREE.FogExp2(new THREE.Color().setRGB(haze.x, haze.y, haze.z, THREE.SRGBColorSpace), 2 / sight);   // 98 % hidden at the visibility distance
    air.dens.value = 2 / sight; air.dim.value = gloom;
    if (road) { road.material.color.setScalar(gloom * (wet ? 1 - 0.3 * wx.wet : 1)); shade.material.opacity = 0.42 * (1 - thick); sheen.visible = wet && wx.wet > 0; sheen.material.opacity = wet ? wx.wet : 0; }
    if (lanes) lanes.children[0].material.color.setScalar(gloom * (night ? 0.12 : 1));   // paint is not lit: dull it with the weather, darken it at night
    rain.visible = wet; rainGeo.setDrawRange(0, 2 * Math.min(RAIN, Math.round(600 + 90 * (wet ? wx.rate : 0))));
    rain.material.uniforms.tint.value.set(0.8, 0.84, 0.9).multiplyScalar(night ? 0.45 : 1);
    sprayMat.uniforms.amount.value = wet ? wx.spray : 0; sprayMat.uniforms.tint.value.copy(haze).multiplyScalar(night ? 2.2 : 0.98);
  }

  /* Ground: a height-field mesh at the baked 1 m grid, textured with the stitched photo; a second copy only receives shadows. */
  function ground(g, heights, tex) {
    const pos = new Float32Array(g.hw * g.hh * 3), uv = new Float32Array(g.hw * g.hh * 2), idx = new Uint32Array((g.hw - 1) * (g.hh - 1) * 6);
    for (let j = 0, n = 0; j < g.hh; j++) for (let i = 0; i < g.hw; i++, n++) {
      const x = g.x0 + i * g.hres + g.hres / 8, y = g.y0 + j * g.hres + g.hres / 8;   // centre of the 0.25 m cell each sample came from
      pos.set([x, y, heights[n]], n * 3); uv.set([(x - g.x0) / g.w, (y - g.y0) / g.h], n * 2);
    }
    for (let j = 0, k = 0; j < g.hh - 1; j++) for (let i = 0; i < g.hw - 1; i++) { const a = j * g.hw + i, b = a + g.hw; idx.set([a, a + 1, b + 1, a, b + 1, b], k); k += 6; }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(pos, 3)); geo.setAttribute("uv", new THREE.BufferAttribute(uv, 2)); geo.setIndex(new THREE.BufferAttribute(idx, 1));
    geo.computeVertexNormals();   // the shadow lookup is offset along the normal: without normals it is NaN and nothing is ever in shadow
    tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = renderer.capabilities.getMaxAnisotropy();
    shade = new THREE.Mesh(geo, new THREE.ShadowMaterial({ opacity: 0.42, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 }));
    shade.receiveShadow = true;
    road = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ map: tex, toneMapped: false }));
    /* Wet road: a black, smooth coat that only adds what it mirrors (the sky, most at a low angle), over the darkened photo. */
    sheen = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color: 0x000000, roughness: 0.16, metalness: 0, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -3, polygonOffsetUnits: -3 }));
    sheen.visible = false;
    content.add(road, shade, sheen);
    heightAt = (x, y) => {   // road height under a point, between the four samples of the 1 m grid around it
      const u = Math.max(0, Math.min(g.hw - 1.001, (x - g.x0 - g.hres / 8) / g.hres)), v = Math.max(0, Math.min(g.hh - 1.001, (y - g.y0 - g.hres / 8) / g.hres));
      const i = Math.floor(u), j = Math.floor(v), a = u - i, b = v - j, n = j * g.hw + i;
      return (heights[n] * (1 - a) + heights[n + 1] * a) * (1 - b) + (heights[n + g.hw] * (1 - a) + heights[n + g.hw + 1] * a) * b;
    };
  }

  /* One GLB turned so its nose is +x and its feet are at z = 0, with its size and the material that is its paint. */
  async function proto(entry, url) {
    if (!protos.has(entry.file)) protos.set(entry.file, loader.loadAsync(url(entry.file)).then((gltf) => {
      const g = gltf.scene, up = new THREE.Vector3(0, 1, 0), one = entry.wheels && g.getObjectByName("Wheel");
      if (one) {   // the file has one wheel, centred on its own origin, rim facing +x. The body's origin is on the road, so a wheel centre is one radius up.
        const [track, base, r] = entry.wheels;
        for (const sx of [1, -1]) for (const sz of [1, -1]) {
          const mount = new THREE.Group(); mount.position.set(sx * track, r, sz * base); if (sx < 0) mount.rotation.y = Math.PI;
          mount.add(one.clone()); one.parent.add(mount);   // the wheel node keeps its own transform (it undoes the file's vertex quantisation)
        }
        one.removeFromParent();
      }
      g.updateMatrixWorld(true);
      const raw = new THREE.Box3().setFromObject(g).getSize(new THREE.Vector3());
      const fwd = (entry.axis ? new THREE.Vector3(...entry.axis) : raw.x >= raw.z ? new THREE.Vector3(1, 0, 0) : new THREE.Vector3(0, 0, 1)).normalize();
      const pivot = new THREE.Group(), root = new THREE.Group();
      pivot.add(g); pivot.applyMatrix4(new THREE.Matrix4().makeBasis(fwd, up.clone().cross(fwd).normalize(), up).transpose());
      pivot.updateMatrixWorld(true);
      const box = new THREE.Box3().setFromObject(pivot, true), c = box.getCenter(new THREE.Vector3()), size = box.getSize(new THREE.Vector3());
      pivot.position.sub(new THREE.Vector3(c.x, c.y, box.min.z)); root.add(pivot);
      /* The paint is the opaque material that covers most of the outer shell: triangles count by area, far more when they lie
         near the faces of the bounding box (seats and engines do not), and a plain black material counts little (tyres, trim). */
      const area = new Map(), a = new THREE.Vector3(), b = new THREE.Vector3(), d = new THREE.Vector3(), half = size.clone().multiplyScalar(0.5), mid = new THREE.Vector3(0, 0, half.z);
      root.updateMatrixWorld(true);
      root.traverse((o) => {
        if (!o.isMesh) return;
        o.castShadow = true; if (o.isSkinnedMesh) o.frustumCulled = false;
        const m = o.material, p = o.geometry.attributes.position, ix = o.geometry.index;
        if (Array.isArray(m) || m.transparent || m.opacity < 1 || NOT_BODY.test(m.name + " " + o.name)) return;
        const n = ix ? ix.count : p.count, step = Math.max(1, Math.floor(n / 3 / 4000)) * 3;   // a few thousand triangles tell which material covers most
        let sum = 0;
        for (let i = 0; i + 2 < n; i += step) {
          a.fromBufferAttribute(p, ix ? ix.getX(i) : i).applyMatrix4(o.matrixWorld); b.fromBufferAttribute(p, ix ? ix.getX(i + 1) : i + 1).applyMatrix4(o.matrixWorld); d.fromBufferAttribute(p, ix ? ix.getX(i + 2) : i + 2).applyMatrix4(o.matrixWorld);
          const shell = Math.max(Math.abs(a.x + b.x + d.x) / 3 / half.x, Math.abs(a.y + b.y + d.y) / 3 / half.y, Math.abs((a.z + b.z + d.z) / 3 - mid.z) / half.z);
          sum += b.sub(a).cross(d.sub(a)).length() * step * Math.min(shell, 1) ** 4;
        }
        const dark = !m.map && 0.2126 * m.color.r + 0.7152 * m.color.g + 0.0722 * m.color.b < 0.02;
        area.set(m, (area.get(m) || 0) + sum * (dark ? 0.2 : 1));
      });
      const body = [...area].sort((p, q) => q[1] - p[1])[0]?.[0] || null;
      return { root, size: [size.x, size.y, size.z], body, name: entry.name };
    }, () => null));
    return protos.get(entry.file);
  }

  /* The paint of one model in one colour. A textured paint keeps its light and dark (panel lines, dirt) but takes the new hue. */
  function paint(p, hex) {
    const key = p.name + hex;
    if (painted.has(key)) return painted.get(key);
    const m = p.body.clone(), c = new THREE.Color(hex);
    if (m.map) {
      const cv = new OffscreenCanvas(16, 16).getContext("2d", { willReadFrequently: true });
      let mean = 0.5;
      try { cv.drawImage(m.map.image, 0, 0, 16, 16); const px = cv.getImageData(0, 0, 16, 16).data; let s = 0; for (let i = 0; i < px.length; i += 4) s += (0.3 * px[i] + 0.59 * px[i + 1] + 0.11 * px[i + 2]) / 255; mean = s / 256; } catch { /* keep 0.5 */ }
      m.color.copy(c);
      m.onBeforeCompile = (sh) => {
        sh.uniforms.meanLum = { value: Math.max(Math.pow(mean, 2.2), 0.04) };
        sh.fragmentShader = "uniform float meanLum;\n" + sh.fragmentShader.replace("#include <map_fragment>",
          "#ifdef USE_MAP\n vec4 tx = texture2D( map, vMapUv ); diffuseColor.rgb *= min(dot(tx.rgb, vec3(0.2126, 0.7152, 0.0722)) / meanLum, 1.6); diffuseColor.a *= tx.a;\n#endif");
      };
      m.customProgramCacheKey = () => "repaint";
    } else m.color.copy(c);
    m.metalness = Math.min(m.metalness, 0.4); m.roughness = Math.max(m.roughness, 0.35);
    painted.set(key, m);
    return m;
  }

  function fallback(tr) {
    const [l, w, h] = tr.size, m = new THREE.Mesh(new THREE.BoxGeometry(l, w, h), new THREE.MeshStandardMaterial({ color: tr.color, roughness: 0.7 }));
    m.position.z = h / 2; m.castShadow = true;
    return m;
  }

  /* The models of a class whose proportions are nearest to a box, nearest first (all of them where the model is not stretched anyway). */
  function closest(list, label, [l, w, h]) {
    if (BY_HEIGHT.has(label) || BY_LENGTH.has(label)) return list;
    const off = (p) => Math.abs(Math.log(p.size[1] / p.size[0] / (w / l))) + Math.abs(Math.log(p.size[2] / p.size[0] / (h / l)));
    return [...list].sort((p, q) => off(p) - off(q)).slice(0, 3);
  }

  /* Size a model to a labelled box: people and cones by height, two-wheelers by length, vehicles stretched to all three sides. */
  function fit(m, p, label, [l, w, h]) {
    if (BY_HEIGHT.has(label)) m.scale.setScalar(h / p.size[2]); else if (BY_LENGTH.has(label)) m.scale.setScalar(l / p.size[0]); else m.scale.set(l / p.size[0], w / p.size[1], h / p.size[2]);
  }

  /* Objects inserted in the Studio project. Each belongs to one keyframe, so it shows for the half second around that frame.
     list: [{ id, t, label, asset, scale, x, y, yaw, size: [l, w, h] | null, sel }] in scene coordinates. It stands on the road
     (the engine put it there too), wears the GLB that P1–P2 composites into the photos when the result names one, and has a
     ring under it, because unlike everything else in the scene it was not recorded. */
  function setInserted(list) {
    const key = JSON.stringify(list);
    if (key === placedKey || !meta) return;
    placedKey = key; clearPlaced();
    placed = list.map((it) => {
      const node = new THREE.Group(), size = it.size || TYPICAL[it.label] || [1, 1, 1], r = Math.hypot(size[0], size[1]) / 2 + 0.15;
      node.position.set(it.x, it.y, heightAt(it.x, it.y)); node.rotation.z = it.yaw;
      const ring = new THREE.Mesh(new THREE.RingGeometry(r, r + (it.sel ? 0.14 : 0.07), 48), new THREE.MeshBasicMaterial({ color: it.sel ? 0xffffff : 0xa6e86c, toneMapped: false, transparent: true, opacity: 0.95, depthWrite: false }));
      ring.position.z = 0.1;
      const body = new THREE.Group(); body.add(fallback({ size, color: "#a6e86c" }));
      node.add(ring, body); inserted.add(node);
      const all = models[it.label];
      if (all) Promise.all(all.map((e) => proto(e, modelUrl))).then((ps) => {
        if (key !== placedKey) return;
        const named = ps[all.findIndex((e) => e.name.toLowerCase() === String(it.asset || "").replace(/@\d+$/, "").toLowerCase())], ok = ps.filter(Boolean);
        const p = named || (it.size ? closest(ok, it.label, it.size)[0] : ok[0]);   // the GLB the result names; failing that (an object cut from a real scan) the nearest in shape
        if (!p) return;
        const m = cloneSkinned(p.root), real = all[ps.indexOf(p)].scale;
        if (it.size && real == null) fit(m, p, it.label, it.size);
        else if (it.size) m.scale.setScalar(it.size[0] / p.size[0]);                 // animals and props keep their proportions
        else if (real != null) m.scale.setScalar(real * (it.scale || 1));
        else m.scale.setScalar(BY_HEIGHT.has(it.label) ? size[2] / p.size[2] : size[0] / p.size[0]);
        body.clear(); body.add(m); draw();
      });
      return { node, t: it.t, ring };
    });
    showPlaced(); draw();
  }
  function clearPlaced() { for (const a of placed) { a.ring.geometry.dispose(); a.ring.material.dispose(); } placed = []; inserted.clear(); }   // the models are shared with the scene's own objects: not disposed
  const showPlaced = () => { for (const a of placed) a.node.visible = Math.abs(time - a.t) <= 0.26; };

  /* Give every actor the model of its class whose proportions are closest to its box (a few close ones, picked by id, so a row of cars is not one car). */
  async function dress(index, url) {
    const want = [...new Set(tracks.map((a) => a.tr.label))].filter((l) => index[l]), mine = index.ego && await proto(index.ego[0], url);
    await Promise.all(want.map(async (label) => {
      const list = (await Promise.all(index[label].map((e) => proto(e, url)))).filter(Boolean);
      if (!list.length || !meta) return;
      for (const a of tracks.filter((x) => x.tr.label === label)) {
        if (a === ego && mine) { a.node.clear(); a.node.add(cloneSkinned(mine.root)); continue; }   // our own car: its own model at its real size, in its own paint
        const best = closest(list, label, a.tr.size), p = best[hash(a.tr.id) % best.length];
        const m = cloneSkinned(p.root);
        fit(m, p, label, a.tr.size);
        if (PAINTED.has(label) && p.body) { const skin = paint(p, a.tr.color); m.traverse((o) => { if (o.isMesh && o.material === p.body) o.material = skin; }); }
        a.node.clear(); a.node.add(m);
      }
    }));
    draw();
  }

  /* Road paint from the HD map: lane lines in the paint the map records for each stretch, the centre line, road edges and
     crossings. The map is flat, so every line is cut into pieces of a metre at most (worldbake does that) and each piece is a
     ribbon laid on the road's height. A copy that only receives shadows lies on top, as on the road itself. */
  const WHITE = [0.9, 0.9, 0.88], YELLOW = [0.92, 0.7, 0.16], KERB = [0.58, 0.61, 0.64];
  const PAINT = {   // style: [width (m), sideways offsets of its ribbons (m), [painted, period] (m) of a broken line or null, colour]
    dash: [0.14, [0], [2, 6], WHITE], solid: [0.14, [0], null, WHITE], double: [0.12, [-0.13, 0.13], null, WHITE],
    yellow: [0.14, [0], null, YELLOW], yellow2: [0.12, [-0.13, 0.13], null, YELLOW], edge: [0.12, [0], null, KERB], bar: [0.5, [0], null, WHITE],
  };
  function roadPaint(list) {
    const pos = [], col = [];
    for (const [style, line] of list) {
      const [w, offs, dash, c] = PAINT[style] || PAINT.solid;
      for (let i = 0, s = 0; i + 1 < line.length; i++) {
        const [ax, ay] = line[i], [bx, by] = line[i + 1], len = Math.hypot(bx - ax, by - ay), on = !dash || s % dash[1] < dash[0];
        s += len;
        if (!on || !len) continue;
        const nx = (ay - by) / len, ny = (bx - ax) / len;
        for (const o of offs) {
          const q = [[ax, ay, o - w / 2], [bx, by, o - w / 2], [bx, by, o + w / 2], [ax, ay, o + w / 2]].map(([x, y, d]) => [x + nx * d, y + ny * d, heightAt(x + nx * d, y + ny * d) + 0.02]);
          for (const k of [0, 1, 2, 0, 2, 3]) { pos.push(...q[k]); col.push(...c); }
        }
      }
    }
    if (!pos.length) return;
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); geo.setAttribute("color", new THREE.Float32BufferAttribute(col, 3));
    geo.computeVertexNormals();
    const off = { polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -1 };
    const ink = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ vertexColors: true, toneMapped: false, ...off }));
    const dark = new THREE.Mesh(geo, shade.material); dark.receiveShadow = true;
    lanes = new THREE.Group(); lanes.add(ink, dark); lanes.visible = showLanes;
    content.add(lanes);
  }

  async function load(m, url, index, modelUrlOf) {
    unload(); meta = m;
    sunAt = m.sun; light(); models = index; modelUrl = modelUrlOf;
    const bin = (name) => fetch(url(name)).then((r) => { if (!r.ok) throw new Error(name); return r.arrayBuffer(); });
    const [h, p, c, tex] = await Promise.all([bin("height.bin"), bin("points.bin"), bin("colors.bin"), new THREE.TextureLoader().loadAsync(url("ground.jpg"))]);
    if (meta !== m) return;
    ground(m.ground, new Float32Array(h), tex); roadPaint(m.paint || []); light();
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(p), 3)); geo.setAttribute("rgb", new THREE.BufferAttribute(new Uint8Array(c), 4, true));
    points = new THREE.Points(geo, pointMat); points.frustumCulled = false;
    if (smooth) { pointScene.add(points); resolve.visible = true; } else scene.add(points);
    const actor = (tr) => {
      const node = new THREE.Group(), spray = SPRAYS.has(tr.label) && !tr.still ? new THREE.Points(sprayGeo, sprayMat) : null;
      node.add(fallback(tr)); actors.add(node);
      if (spray) { spray.frustumCulled = false; spray.visible = false; actors.add(spray); }   // beside the node, not in it: the node is emptied when its model arrives
      return { tr, node, spray, i: 0 };
    };
    tracks = m.tracks.map(actor);
    ego = actor({ id: "ego", label: "car", size: m.ego.size, color: "#e4e7ea", states: m.ego.states }); tracks.push(ego);
    lastEgo = null; follow = true;
    seek(time);
    const e = ego.node.position, yaw = ego.node.rotation.z;
    controls.target.set(e.x + Math.cos(yaw) * 5, e.y + Math.sin(yaw) * 5, e.z + 1);
    camera.position.set(e.x - Math.cos(yaw) * 15, e.y - Math.sin(yaw) * 15, e.z + 7.5);
    controls.update(); draw();
    dress(index, modelUrlOf);
  }
  function unload() {
    pause(); meta = null; tracks = []; ego = null; free(content); actors.clear(); clearPlaced(); placedKey = ""; road = shade = sheen = lanes = null;
    if (points) { points.removeFromParent(); points.geometry.dispose(); points = null; resolve.visible = false; }
  }

  /* Put every actor where it is at time s: between two labelled keyframes, in a straight line and the shortest turn. */
  function seek(s) {
    if (!meta) { time = s; return; }
    time = Math.max(0, Math.min(meta.duration, s));
    for (const a of tracks) {
      const st = a.tr.states, n = st.length;
      a.node.visible = a === ego || (time >= st[0][0] - 0.25 && time <= st[n - 1][0] + 0.25);
      if (a.spray) a.spray.visible = false;
      if (!a.node.visible) continue;
      let i = Math.min(a.i, n - 2); if (i < 0) i = 0;
      while (i > 0 && st[i][0] > time) i--;
      while (i < n - 2 && st[i + 1][0] <= time) i++;
      a.i = i;
      const p = st[i], q = st[Math.min(i + 1, n - 1)], k = q[0] > p[0] ? Math.max(0, Math.min(1, (time - p[0]) / (q[0] - p[0]))) : 0;
      const x = p[1] + (q[1] - p[1]) * k, y = p[2] + (q[2] - p[2]) * k, z = p[3] + (q[3] - p[3]) * k, zr = heightAt(x, y);
      a.node.position.set(x, y, Math.abs(z - zr) < 0.6 ? zr : z);   // a labelled box floats or sinks a little; what stands on the road is put on it
      a.node.rotation.z = turn(p[4], q[4], k);
      const v = a.spray && sprayMat.uniforms.amount.value > 0 && q[0] > p[0] ? Math.hypot(q[1] - p[1], q[2] - p[2]) / (q[0] - p[0]) : 0;   // m/s between the two keyframes
      if (v > 2) {
        const yaw = a.node.rotation.z, back = a.tr.size[0] * 0.42;
        a.spray.visible = true; a.spray.rotation.z = yaw;
        a.spray.position.copy(a.node.position); a.spray.position.x -= Math.cos(yaw) * back; a.spray.position.y -= Math.sin(yaw) * back;
        a.spray.scale.set(Math.min(14, 1 + 0.8 * v), a.tr.size[1] / 2, Math.min(1.8, 0.6 + 0.07 * v));   // faster: longer and higher
      }
    }
    const e = ego.node.position, yaw = ego.node.rotation.z;
    if (follow && lastEgo) {   // carry the camera with the car, and turn it as the car turns, keeping whatever angle the user chose
      const off = camera.position.clone().sub(controls.target), aim = controls.target.clone().sub(lastEgo.p), z = new THREE.Vector3(0, 0, 1), dy = turn(lastEgo.yaw, yaw, 1) - lastEgo.yaw;
      aim.applyAxisAngle(z, dy); off.applyAxisAngle(z, dy);
      controls.target.copy(e).add(aim); camera.position.copy(controls.target).add(off); controls.update();
    }
    lastEgo = { p: e.clone(), yaw };
    showPlaced();
    sun.target.position.copy(controls.target); sun.position.copy(controls.target).addScaledVector(sunDir, 200);
    draw();
  }

  /* ---- render on demand; a loop only while playing */
  function frame(now) {
    if (playing) {
      const dt = Math.min((now - last) / 1000, 0.1), s = time + dt * rate; last = now;
      rain.material.uniforms.t.value += dt;
      seek(s >= meta.duration ? 0 : s); onTime(time, playing);   // loop: past the last frame, start over
    }
    raf = playing ? requestAnimationFrame(frame) : 0;   // only now: moving the camera with the car asks for a redraw from inside seek, and that must not start a second loop
    if (resolve.visible) {
      renderer.setRenderTarget(splats); renderer.setClearColor(0x000000, 0); renderer.clear();
      renderer.autoClear = false;
      points.material = depthMat; renderer.render(pointScene, camera);
      points.material = sumMat; renderer.render(pointScene, camera);
      renderer.autoClear = true; renderer.setRenderTarget(null);
    }
    renderer.render(scene, camera);
  }
  function draw() { if (!raf) raf = requestAnimationFrame(frame); }
  function play() { if (!meta || playing) return; if (time >= meta.duration - 0.01) seek(0); playing = true; last = performance.now(); draw(); onTime(time, true); }
  function pause() { if (!playing) return; playing = false; onTime(time, false); }
  controls.addEventListener("change", () => { draw(); onCamera?.(); });
  new ResizeObserver(() => {
    const w = canvas.clientWidth, h = canvas.clientHeight; if (!w || !h) return;   // the canvas, not the stage: in split view each takes half
    renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix();
    const px = renderer.getDrawingBufferSize(new THREE.Vector2());
    sizes.scale.value = px.y / (2 * Math.tan(camera.fov * Math.PI / 360)); splats.setSize(px.x, px.y);
    draw();
  }).observe(canvas);

  return {
    load, unload, seek: (s) => { seek(s); onTime(time, playing); }, play, pause, draw,
    /* camera as plain arrays, for the split view that keeps the two sides looking from the same place */
    getCam() { return { p: camera.position.toArray(), t: controls.target.toArray() }; },
    setCam(p, t) { camera.position.fromArray(p); controls.target.fromArray(t); controls.update(); draw(); },
    get time() { return time; }, get playing() { return playing; }, get loaded() { return !!meta; },
    setRate(r) { rate = r; },
    setFollow(on) { follow = on; },
    setLanes(on) { showLanes = on; if (lanes) { lanes.visible = on; draw(); } },
    setWeather(w) { wx = w; if (meta) { light(); seek(time); draw(); } },
    setInserted,
    /* Where on the road a click lands, in scene coordinates, or null. */
    pick(clientX, clientY) {
      if (!road) return null;
      const r = canvas.getBoundingClientRect(), ray = new THREE.Raycaster();
      ray.setFromCamera(new THREE.Vector2((clientX - r.left) / r.width * 2 - 1, 1 - (clientY - r.top) / r.height * 2), camera);
      return ray.intersectObject(road)[0]?.point || null;
    },
    setPoints(on) { if (points) { points.visible = on; resolve.visible = on && smooth; draw(); } },
    home() {
      if (!ego) return;
      const e = ego.node.position, yaw = ego.node.rotation.z;
      controls.target.set(e.x + Math.cos(yaw) * 5, e.y + Math.sin(yaw) * 5, e.z + 1); camera.position.set(e.x - Math.cos(yaw) * 15, e.y - Math.sin(yaw) * 15, e.z + 7.5); controls.update(); draw();
    },
  };
}
