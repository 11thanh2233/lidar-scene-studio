# Điều chỉnh thiết kế (11/12/2026, sau khi xem thống kê dữ liệu, TRƯỚC khi chạy mô phỏng)

## Phát hiện

HDL-64 của STF được ghi với ít nhất ba cấu hình khác nhau theo ngày. Bảng dưới lấy trung bình 6 frame mỗi ngày:

| Cấu hình | Ngày (ví dụ) | Điểm / frame | Điểm ở 1–1,5 m |
|---|---|---|---|
| A | 03–05/02/2018 | ~110.000 | ~20.000 |
| B | phần lớn các ngày khác | ~55.000 | ~10.000 |
| C | 08/10, 29/10, 09/12, 11/12, 12/12, 16/12/2018; 02/05/2019 | ~38.000–45.000 | ~0 |

- Điểm ở 1–1,5 m của cấu hình A/B không phải vật thật: cấu hình C không có, và chúng không phụ thuộc thời tiết. Đây là cách ghi tia không phản hồi hoặc nhiễu sát cảm biến.
- 552/572 frame sương dày ban ngày thuộc cấu hình C; phần lớn frame trời quang thuộc A/B.
- Nếu so như tiêu chí gốc (mọi frame trời quang), khoảng 2/3 mức mất điểm đo được sẽ đến từ cấu hình ghi, không phải từ sương.
- VLP-32 không có hiện tượng này: số điểm trời quang ổn định 26.000–32.000 / frame ở mọi ngày.

## Điều chỉnh

1. **HDL-64:** chỉ dùng frame cấu hình C, cho mọi tập (sương và trời quang). Quy tắc theo dữ liệu, không theo ngày: một frame thuộc C khi có < 100 điểm ở 1 m < r < 1,5 m.
   - Còn lại: sương dày 556, sương nhẹ khoảng 330, trời quang khoảng 870 frame (số chính xác ghi trong báo cáo).
2. **VLP-32:** giữ như tiêu chí gốc (mọi frame trời quang ban ngày).
   - Thêm một phân tích độ nhạy: VLP-32 chỉ trên các ngày cấu hình C của HDL-64, để kiểm soát mùa và nơi ghi.
3. **Lấy mẫu frame trời quang:** tối đa 450 frame mỗi nửa mỗi cảm biến, lấy đều theo thứ tự tên (mỗi frame thứ k). Lý do: thời gian chạy trên CPU, khoảng 40 cấu hình mô phỏng mỗi frame.
4. Mọi tiêu chí K1–K5, thước đo, cách chia khớp/kiểm tra và bootstrap giữ nguyên như `00_TIEU_CHI.md`.
