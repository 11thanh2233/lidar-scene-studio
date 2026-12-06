// Kiểm nhanh rays.js:  node web/rays.check.mjs
import assert from "node:assert/strict";
import { raysThrough, HIT, STOP, PASS } from "./rays.js";

const box = { x: 10, y: 0, z: 0, length: 2, width: 2, height: 2, yaw: 0 };   // hộp chiếm x từ 9 tới 11
const P = new Float32Array([
  20, 0, 0, 1, 0,     // 0: đi xuyên hộp, dừng ở nền phía sau
  5, 0, 0, 1, 0,      // 1: dừng trước hộp
  10, 0.5, 0, 1, 1,   // 2: điểm của vật chèn số 1
  10, 0, 0, 1, 0,     // 3: điểm cảnh nằm trong hộp
  20, 10, 0, 1, 0,    // 4: tia lệch sang bên, không cắt hộp
  0, 20, 0, 1, 0,     // 5: tia vuông góc, không cắt hộp
  20, 0, 5, 1, 0,     // 6: tia đi phía trên hộp
]);
const kinds = (b, owner) => { const r = raysThrough(P, 7, b, owner), m = {}; for (let j = 0; j < r.length; j += 2) m[r[j]] = r[j + 1]; return m; };

assert.deepEqual(kinds(box, 1), { 0: PASS, 1: STOP, 2: HIT, 3: PASS });
assert.deepEqual(kinds(box, -1), { 0: PASS, 1: STOP, 2: PASS, 3: PASS });   // bản gốc: không có vật chèn nào để chạm
// hộp xoay 45°: đường chéo dài hơn nên tia lệch 1,2 m vẫn cắt hộp, còn hộp thẳng thì không
const side = new Float32Array([20, 2.4, 0, 1, 0]);
assert.equal(raysThrough(side, 1, box).length, 0);
assert.deepEqual(raysThrough(side, 1, { ...box, yaw: Math.PI / 4 }), [0, PASS]);
console.log("rays.js: ok");
