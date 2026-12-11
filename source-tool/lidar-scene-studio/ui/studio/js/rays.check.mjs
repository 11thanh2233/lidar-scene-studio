// Quick check of rays.js:  node ui/studio/js/rays.check.mjs
import assert from "node:assert/strict";
import { raysThrough, HIT, STOP, PASS } from "./rays.js";

const box = { x: 10, y: 0, z: 0, length: 2, width: 2, height: 2, yaw: 0 };   // the box spans x from 9 to 11
const pts = [   // x, y, true z, owner
  [20, 0, 0, 0],     // 0: goes through the box, stops on the background
  [5, 0, 0, 0],      // 1: stops before the box
  [10, 0.5, 0, 1],   // 2: a point of inserted object 1
  [10, 0, 0, 0],     // 3: a scene point inside the box
  [20, 10, 0, 0],    // 4: off to the side, misses the box
  [0, 20, 0, 0],     // 5: perpendicular, misses the box
  [20, 0, 5, 0],     // 6: passes above the box
];
const P = new Float32Array(pts.flatMap(([x, y, , own]) => [x, y, 99, own])), Z = new Float32Array(pts.map((p) => p[2]));   // 99: height above ground must not matter
const kinds = (b, owner) => { const r = raysThrough(P, Z, b, owner), m = {}; for (let j = 0; j < r.length; j += 2) m[r[j]] = r[j + 1]; return m; };

assert.deepEqual(kinds(box, 1), { 0: PASS, 1: STOP, 2: HIT, 3: PASS });
assert.deepEqual(kinds(box, -1), { 0: PASS, 1: STOP, 2: PASS, 3: PASS });   // original scene: nothing inserted to hit
// a box turned 45 degrees has a longer diagonal, so a ray 1.2 m off still crosses it; the straight box does not
const side = new Float32Array([20, 2.4, 99, 0]), sz = new Float32Array([0]);
assert.equal(raysThrough(side, sz, box).length, 0);
assert.deepEqual(raysThrough(side, sz, { ...box, yaw: Math.PI / 4 }), [0, PASS]);
console.log("rays.js: ok");
