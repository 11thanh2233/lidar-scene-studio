/* rays.js: scan rays that cross a box, to check occlusion by eye. Port of web/rays.js to this page's point layout.

   Every LiDAR point is where one ray from the sensor (the origin) stopped. This keeps the rays whose path crosses box b
   and sorts them by where they stop:
     HIT  = on the inserted object inside the box (the point carries that owner number)
     STOP = before reaching the box: another object or the ground is closer to the sensor
     PASS = beyond the box: the background behind it (including a few scene points that lie inside the box)
   It only reads the exported points and never calls the insertion code, so it is a check independent of insert.py.

   P: Float32Array, 4 numbers per point [x, y, height above ground, owner]. Z: the same points' true z in the sensor frame (metres).
   b: box { x, y, z (true centre), length, width, height, yaw }. Returns a flat array [point index, kind, ...]. */
export const HIT = 0, STOP = 1, PASS = 2;

export function raysThrough(P, Z, b, owner = -1, pad = 0.02) {
  const c = Math.cos(b.yaw), s = Math.sin(b.yaw), half = [b.length / 2 + pad, b.width / 2 + pad, b.height / 2 + pad];
  const o = [-(b.x * c + b.y * s), b.x * s - b.y * c, -b.z];   // the sensor in the box's own frame
  const out = [];
  for (let i = 0; i < Z.length; i++) {
    const x = P[i * 4], y = P[i * 4 + 1], z = Z[i];
    if (owner > 0 && P[i * 4 + 3] === owner) { out.push(i, HIT); continue; }
    const d = [x * c + y * s, -x * s + y * c, z];   // un-normalised direction: parameter 1 is exactly at the point
    let t0 = 0, t1 = Infinity;                       // the parameter span where the ray is inside the box (slab test on three face pairs)
    for (let k = 0; k < 3 && t0 <= t1; k++) {
      if (Math.abs(d[k]) < 1e-9) { if (Math.abs(o[k]) > half[k]) t0 = Infinity; continue; }
      const a = (-half[k] - o[k]) / d[k], e = (half[k] - o[k]) / d[k];
      t0 = Math.max(t0, Math.min(a, e)); t1 = Math.min(t1, Math.max(a, e));
    }
    if (t0 <= t1) out.push(i, t0 > 1 ? STOP : PASS);
  }
  return out;
}
