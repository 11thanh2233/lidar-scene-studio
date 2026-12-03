/* rays.js — tia quét đi qua một hộp, để kiểm chứng che khuất bằng mắt.

   Mỗi điểm LiDAR là chỗ một tia từ cảm biến (gốc toạ độ) dừng lại. Hàm này giữ những tia có đường đi cắt hộp b
   và xếp loại theo chỗ tia dừng:
     HIT  = dừng ở vật chèn nằm trong hộp (điểm mang số chủ = owner)
     STOP = dừng trước khi tới hộp: gặp vật khác hoặc mặt đất ở gần cảm biến hơn
     PASS = đi hết đoạn cắt hộp rồi mới dừng: tới nền phía sau (gồm cả vài điểm cảnh nằm trong hộp)
   Chỉ đọc mảng điểm đã xuất ra, không gọi lại code chèn: là phép kiểm độc lập với insert.py.

   P: Float32Array, mỗi điểm 5 số [x, y, z, cường độ, chủ]. Trả mảng phẳng [chỉ số điểm, loại, ...]. */
export const HIT = 0, STOP = 1, PASS = 2;

export function raysThrough(P, n, b, owner = -1, pad = 0.02) {
  const c = Math.cos(b.yaw), s = Math.sin(b.yaw), half = [b.length / 2 + pad, b.width / 2 + pad, b.height / 2 + pad];
  const o = [-(b.x * c + b.y * s), b.x * s - b.y * c, -b.z];   // cảm biến trong hệ toạ độ của hộp
  const out = [];
  for (let i = 0; i < n; i++) {
    const x = P[i * 5], y = P[i * 5 + 1], z = P[i * 5 + 2];
    if (owner > 0 && P[i * 5 + 4] === owner) { out.push(i, HIT); continue; }
    const d = [x * c + y * s, -x * s + y * c, z];   // hướng tia chưa chuẩn hoá: tham số 1 là đúng tại điểm
    let t0 = 0, t1 = Infinity;                       // đoạn tham số mà tia nằm trong hộp (phép cắt theo ba cặp mặt)
    for (let k = 0; k < 3 && t0 <= t1; k++) {
      if (Math.abs(d[k]) < 1e-9) { if (Math.abs(o[k]) > half[k]) t0 = Infinity; continue; }
      const a = (-half[k] - o[k]) / d[k], e = (half[k] - o[k]) / d[k];
      t0 = Math.max(t0, Math.min(a, e)); t1 = Math.min(t1, Math.max(a, e));
    }
    if (t0 <= t1) out.push(i, t0 > 1 ? STOP : PASS);
  }
  return out;
}
