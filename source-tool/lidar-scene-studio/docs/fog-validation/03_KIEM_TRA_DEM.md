# Kiểm tra ngoài mẫu trên sương ban đêm: chốt trước

*Ghi ngày 12/12/2026, trước khi chỉnh bản 3 và trước mọi phép so mô phỏng với sương thật ban đêm.*

**Dữ liệu đêm đã đụng tới:**
- đã đếm số frame của từng tập;
- `fogval.py measure` đã lưu đặc trưng của frame đêm thật vào `feat_*.pkl`, nhưng chưa phân tích, chưa vẽ, chưa so với gì.

## Vì sao

- Bản 2 được sửa sau khi đã thấy lỗi trên nửa kiểm tra ban ngày, nên kết quả 4/5 của nó không phải phép thử mù.
- Để có bằng chứng sạch, chia lại vai trò dữ liệu:
  - **toàn bộ dữ liệu ban ngày** dùng để chỉnh (bản 3), được thử tuỳ ý;
  - **dữ liệu ban đêm** dùng để kiểm tra, chạy một lần.

## Bước chỉnh (bản 3), chỉ dùng dữ liệu ban ngày

- **Dữ liệu chỉnh:** HDL-64 sương dày ban ngày, cả hai nửa, cấu hình C, so với trời quang ban ngày cùng cấu hình.
- **Tiêu chí chọn:** nhỏ nhất M1 + M2.
- **Được thêm cơ chế:** ví dụ mất điểm ngẫu nhiên theo độ dày sương, hoặc mở rộng lưới. Mọi lựa chọn chỉ dựa trên dữ liệu ban ngày.
- **Sau khi chọn:** các hằng số sương ghi cố định vào `weather.py` và commit, **trước** khi chạy bất kỳ mô phỏng nào trên frame đêm.

## Kiểm tra trên sương ban đêm

**Tập dữ liệu** (giống ban ngày, chỉ đổi sang tập đêm của `splits/` STF):
- sương thật: `dense_fog_night`, `light_fog_night`;
- trời quang: `clear_night`;
- HDL-64 chỉ lấy frame cấu hình C, theo đúng luật của `01_DIEU_CHINH.md`;
- trời quang lấy tối đa 450 frame mỗi nửa, rải đều.

**Cách chạy:**
- Hằng số mô hình giữ nguyên như bản 3.
- V (tầm nhìn, không biết trước), β của mô hình STF và p của baseline bỏ đều: chỉ khớp trên nửa khớp của dữ liệu đêm (`crc32 % 2 == 0`), như thiết kế gốc.
- Kết quả là nửa kiểm tra của dữ liệu đêm.
- Script và thước đo không đổi: `report.py` chạy trên bộ đặc trưng đêm. Nhánh trời quang theo cấu hình C của VLP-32 (`clearC`) bỏ qua cho dữ liệu đêm.

**Tiêu chí:** K1–K5 giữ nguyên câu chữ của `00_TIEU_CHI.md`, áp lên sương dày ban đêm (K1, K4, K5) và dày/nhẹ ban đêm (K2, K3).
- Ô nào thiếu vật thì báo "không đủ dữ liệu", không tính là đạt. Ngưỡng vẫn là ≥ 20 vật ở cả hai bên.
- Kết quả báo nguyên, kể cả khi trượt, và không chỉnh lại sau đó.

**Giới hạn biết trước:**
- Ban đêm không có ánh sáng nền, nên nhiễu của cảm biến có thể khác ban ngày.
- Sương nhẹ ban đêm trên HDL-64 chỉ có 68 frame, nên khoảng tin cậy sẽ rộng.
