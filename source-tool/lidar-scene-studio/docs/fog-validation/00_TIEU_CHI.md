# Kiểm chứng sương mô phỏng với sương thật (Seeing Through Fog) — tiêu chí chốt TRƯỚC khi chạy

*Ghi ngày 11/12/2026, trước khi chạy bất kỳ phép mô phỏng nào trên dữ liệu STF. Đã xem dữ liệu chỉ ở mức định dạng file (cột của point cloud, nhãn, calib, trạm thời tiết). Sau khi có kết quả, file này không sửa; mọi thay đổi ghi ở báo cáo kèm lý do.*

## Dữ liệu

- Seeing Through Fog (Bijelic et al., CVPR 2020), bản tải từ light.princeton.edu, giấy phép học thuật. Chỉ giữ trên máy, không đưa vào repo.
- Hai LiDAR gắn cùng xe, cùng frame: Velodyne HDL-64 S3D (64 tia) và VLP-32 (32 tia, gần LiDAR 32 tia của nuScenes). Dùng tiếng vọng mạnh nhất (`strongest`).
- Nhãn điều kiện theo `splits/` của repo STF:
  - sương thật: `dense_fog_day` (sương dày, ban ngày), `light_fog_day` (sương nhẹ, ban ngày);
  - trời quang: `train_clear_day` + `val_clear_day` + `test_clear_day`.
  - Đêm chỉ báo phụ.
- STF không ghi tầm nhìn từng frame (trạm thời tiết trên xe không đo tầm nhìn), nên không kiểm được tham số tuyệt đối; chỉ kiểm được **dạng** của hiệu ứng và **tính nhất quán** của tham số.

## Chia khớp / kiểm tra

- Đơn vị là **chuỗi ghi** (`<ngày>_<giờ>` trong tên frame). Chuỗi được chia cố định làm hai nửa theo mã băm (`zlib.crc32(tên chuỗi) % 2`): nửa 0 để khớp tham số, nửa 1 để kiểm tra. Áp cho cả frame sương thật lẫn frame trời quang.
- Mọi tham số (tầm nhìn V của tool, β của mô hình STF, tỉ lệ bỏ p của baseline bỏ đều) chỉ được chọn trên nửa khớp. Kết quả chính là trên nửa kiểm tra.

## Các nhánh so sánh (áp lên frame trời quang)

1. `none`: không làm gì (trời quang nguyên).
2. `naive`: bỏ đều p% điểm (baseline đúng câu chữ đề bài), p chọn để tổng số điểm khớp sương thật trên nửa khớp.
3. `tool`: `weather.simulate(model="fog", v=V)` của tool (suy giảm hai chiều + tán xạ ngược theo Hahner et al. 2021), V chọn trên nửa khớp.
4. `tool_att`: như `tool` nhưng tắt tán xạ ngược (β = 0) — tách phần đóng góp của tán xạ ngược.
5. `stf`: mô hình sương của chính nhóm tác giả STF (`tools/DatasetFoggification/lidar_foggification.py`, chép lại bằng numpy, hằng số HDL-64 S3D), β chọn trên nửa khớp. Đây là baseline đã công bố, cùng cảm biến.

## Thước đo

- **M1, đường cong số điểm theo khoảng cách** (thước đo chính): trung bình số điểm mỗi frame trong 12 khoảng 0–3, 3–5, 5–7,5, 7,5–10, 10–15, 15–20, 20–25, 25–30, 30–40, 40–50, 50–60, 60–80 m. M1 = trung bình trên 12 khoảng của |ln(N_mô phỏng / N_thật)|. 0 là khớp hoàn toàn; 0,1 ≈ lệch trung bình 10% mỗi khoảng.
- **M2, điểm trên vật có nhãn**: trung bình số điểm trong hộp, theo nhóm (xe con, người) × khoảng cách (0–10, 10–20, 20–30, 30–50 m); chỉ ô có ≥ 20 vật ở cả hai bên. M2 = trung bình |ln(tỉ số)| như M1.
- **M3, điểm gần cảm biến**: số điểm mỗi frame trong 0–5 m, thước đo của tán xạ ngược.
- Khoảng tin cậy: bootstrap 2.000 lần, lấy mẫu lại theo chuỗi ghi (cả bên sương thật lẫn bên trời quang).

## Tiêu chí (đạt / không đạt), trên nửa kiểm tra

- **K1 (chính)**: với sương dày trên HDL-64, M1 của `tool` nhỏ hơn M1 của `naive` và của `none`; khoảng tin cậy 95% của hiệu M1(`naive`) − M1(`tool`) nằm hoàn toàn trên 0.
- **K2 (thứ tự)**: V khớp cho sương dày nhỏ hơn V khớp cho sương nhẹ, trên cả hai LiDAR.
- **K3 (hai cảm biến)**: V khớp cho sương dày trên VLP-32 nằm trong khoảng ×1,5 của V khớp trên HDL-64 (cùng màn sương, cùng frame, nên mô hình đúng vật lý phải cho V gần nhau).
- **K4 (vật có nhãn)**: với sương dày trên HDL-64, M2 của `tool` nhỏ hơn M2 của `naive`; khoảng tin cậy 95% của hiệu nằm trên 0.
- **K5 (tán xạ ngược)**: số điểm 0–5 m của `tool` nằm trong khoảng ×2 của sương thật (dày, HDL-64).

Báo thêm, không tính đạt/không đạt: so với `stf`, sương nhẹ, VLP-32 cho K1/K4, ban đêm, phân tích độ nhạy theo loại đường (trong phố / ngoại ô / cao tốc).

## Diễn giải trước

- Đạt K1–K5: mô hình sương của tool tái hiện dạng hiệu ứng của sương thật tốt hơn bỏ đều, và tham số nhất quán giữa hai cảm biến. **Vẫn không** chứng minh V đúng theo mét (STF không đo tầm nhìn).
- Không đạt tiêu chí nào thì ghi rõ trong báo cáo và README; nếu hiệu chỉnh lại mô hình thì phải chọn trên nửa khớp và báo lại trên nửa kiểm tra.
