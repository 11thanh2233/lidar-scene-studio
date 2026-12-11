# Sửa mô hình sương (bản 2): quy tắc chốt trước khi khớp

*Ghi ngày 12/12/2026, sau báo cáo bản 1 (đạt 3/5 tiêu chí) và **trước** khi khớp hay chạy bản 2 trên dữ liệu.*

## Trung thực về thứ tự

- Lỗi của bản 1 được chẩn đoán khi đã xem kết quả của cả nửa kiểm tra.
- Vì thế bản 2 **không** phải kiểm chứng mù như bản 1, và kết quả bản 1 vẫn giữ nguyên trong báo cáo.
- Bản 2 vẫn giữ đúng các luật sau:
  - tham số chỉ chọn trên nửa khớp;
  - giữ nguyên tiêu chí K1–K5 và thước đo của `00_TIEU_CHI.md`;
  - nửa kiểm tra chỉ chạy một lần, với tham số đã chốt ở đây.

## Ba cơ chế thêm cho sương

Cả ba chỉ chạy khi chọn sương; mưa không đổi.

1. **Nền nhiễu của sương** (`FOG_NOISE`): ngưỡng phát hiện tăng khi sương dày. Một điểm mất khi `biên độ · e^(−2αR) < 1 + FOG_NOISE · 100/V`. Cơ chế này nhắm vào lỗi "không mất điểm trên vật trong 50 m".
2. **Dao động biên độ** (`FOG_JITTER`): biên độ mỗi điểm nhân với `e^(FOG_JITTER · z)`, z chuẩn tắc. Mục đích là làm đuôi xa mềm thay vì tụt như vách.
3. **Tán xạ ngược** (`FOG_BACKSCATTER` 0/1): có dời điểm về đỉnh tiếng vọng sương (khoảng 4,6 m) hay không.

## Cách chọn

- **Dữ liệu chọn:** nửa khớp của HDL-64 sương dày, cấu hình C. Đây là đúng bộ dữ liệu bản 1 dùng để khớp V.
- **Lưới:**
  - V ∈ {30, 40, 50, 60, 75, 100, 125, 150, 200, 300, 500, 1000};
  - FOG_NOISE ∈ {0, 1, 3, 10, 30, 100, 300};
  - FOG_JITTER ∈ {0; 0,5; 1; 1,5};
  - FOG_BACKSCATTER ∈ {0, 1}.
- **Tiêu chí chọn:** nhỏ nhất M1 + M2, hai thước đo đã chốt trong `00_TIEU_CHI.md`.
- **Sau khi chọn:**
  - ba hằng số ghi cố định vào `weather.py`, dùng chung cho mọi cảm biến và mọi điều kiện;
  - riêng V được khớp lại cho từng tập (HDL-64 nhẹ, VLP-32 dày và nhẹ), như bản 1, bằng `report.py` không sửa;
  - K2 và K3 vì thế vẫn có nghĩa.
- **Kiểm tra:** chạy `report.py` một lần trên nửa kiểm tra và báo nguyên kết quả, kể cả khi trượt.
- **Script:** `scripts/fogv2.py`.
