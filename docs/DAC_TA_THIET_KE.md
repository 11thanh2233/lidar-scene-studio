# Tài liệu đặc tả và thiết kế: LiDAR Scene Studio

*Cập nhật 12/12/2026. Kiến trúc: [KIEN_TRUC.md](KIEN_TRUC.md). Kiểm thử: [KIEM_THU.md](KIEM_THU.md). Chi tiết kỹ thuật và số liệu: [README của tool](../source-tool/lidar-scene-studio/README.md).*

## 1. Bài toán

- **Thiếu dữ liệu:** detector LiDAR cho xe tự lái cần dữ liệu có nhãn của các tình huống hiếm, như vật cản lạ, động vật, trẻ em, xe đi sai luật, mưa và sương. Thu thập và gán nhãn ngoài đời tốn kém và nguy hiểm. nuScenes không có con trâu bò nào.
- **Đề bài:** chèn vật thể có nhãn (point cloud + cuboid) từ scene này sang scene khác, mô phỏng mưa và sương, rồi đo hai chỉ số:
  - **Tỉ lệ scene hợp lệ:** scene sinh ra không có lỗi vật lý.
  - **Số scene/giờ:** năng suất sinh dữ liệu.
- **Mốc so sánh:**
  - Baseline **B0** là GT-sampling, tức dán vật vào toạ độ cũ, không xét mặt đường hay che khuất.
  - Pilot **P1** là cách của tool.

## 2. Người dùng và nhu cầu

| Người dùng | Nhu cầu | Tính năng đáp ứng |
|---|---|---|
| Kỹ sư dữ liệu / perception | Sinh hàng loạt scene có tình huống hiếm để train hoặc kiểm thử detector | Tạo lô, cân bằng lớp, bản mô tả cảnh, thời tiết |
| Người gán nhãn / reviewer | Kiểm nhanh dữ liệu sinh ra có đúng không | Checker E/W, trang duyệt mù, xuất CVAT |
| Người không viết code | Tạo cảnh bằng một câu mô tả | AI Prompter, nút cảnh mẫu, bản web không cần cài |

Phần này là giả định của nhóm từ tính năng đã làm; chưa có phỏng vấn người dùng.

## 3. Yêu cầu chức năng

| Mã | Yêu cầu | Trạng thái |
|---|---|---|
| F1 | Nhập dữ liệu nuScenes (kể cả bản đồ, lidarseg) và dữ liệu không bản đồ (VF) | Xong (`adapters.py`) |
| F2 | Chèn vật thật từ scene khác, có cuboid, bám mặt đất, che khuất đúng | Xong (`insert.py`) |
| F3 | Chèn vật từ mô hình 3D cho lớp không có trong dữ liệu (trâu, bò, chó, xe hàng rong…) | Xong (`mesh.py`) |
| F4 | Đặt tay một vật tại điểm chọn; quỹ đạo nhiều frame; cảnh tai nạn (vật lật, chồng hộp có kiểm soát) | Xong |
| F5 | Mô phỏng mưa (theo mm/giờ) và sương (theo tầm nhìn m); bỏ nhãn còn 0 điểm | Xong (`weather.py`) |
| F6 | Checker scene hợp lệ, mã lỗi chặn và cảnh báo | Xong (`validate.py`) |
| F7 | Tạo lô hàng loạt, xem 3D, xem kết quả, tải về | Xong (desktop + web) |
| F8 | Xuất và đẩy sang CVAT 3D | Xong (bản desktop) |
| F9 | Tạo cảnh hiếm từ câu mô tả (AI Prompter, MCP) | Xong; cần khoá Claude API riêng |
| F10 | Đồng bộ chèn vật lên ảnh camera | Thử nghiệm (`p1_p2/`): chỉ ban ngày trời quang, chỉ để duyệt |

## 4. Yêu cầu phi chức năng

- **Không cần GPU, không cần máy chủ.** Bản desktop chạy trên máy thường. Bản web chạy hoàn toàn trong trình duyệt.
- **Cài đặt:** bộ cài Windows một file, khoảng 80 MB. Bản web mở bằng link.
- **Tái lập:** mọi lô có seed. Mọi con số trong báo cáo có lệnh chạy lại kèm theo.
- **Truy vết:** mỗi vật chèn có provenance trong `manifest.jsonl`. Nhãn bị bỏ được ghi lại, không xoá lặng lẽ.
- **Giấy phép:** dữ liệu nuScenes (CC BY-NC-SA 4.0) chỉ dùng phi thương mại. Mô hình 3D theo CC BY 4.0, có ghi công.

## 5. Định nghĩa "scene hợp lệ"

Chốt ngày 02/12/2026 và đã thống nhất với mentor.

- **Hợp lệ** khi scene có ít nhất một vật chèn, và mọi vật chèn qua đủ 5 luật chặn:

| Mã | Luật |
|---|---|
| E1 | Đáy hộp không giao hộp khác, kể cả xe thu dữ liệu |
| E2 | Cả 9 điểm đáy hộp trong vùng lái được (người đi bộ được tính cả vỉa hè) |
| E3 | Đáy không cao hơn mặt đất quá 0,45 m, không thấp hơn quá 0,25 m |
| E4 | Chỗ đặt không có vật cản trong scan gốc |
| E5 | Còn ít nhất 1 điểm nhìn thấy sau che khuất |

- **Cảnh báo, không làm mất hợp lệ:** W5 (ít điểm), W6 (mật độ lệch), W7 (thiếu bóng che), W8 (ngược chiều làn).
- **Vật đặt tự do** (cảnh tai nạn) được miễn E1, E2, E4 và báo riêng.
- Lý do chọn từng ngưỡng: README của tool, mục "Định nghĩa scene hợp lệ".

## 6. Thiết kế thuật toán chèn (P1)

1. **Kho vật nguồn:** vật thật có từ 5 điểm trở lên, đáy bám đất, lộ 80–100% ở frame gốc.
2. **Xoay quanh cảm biến:** xoay cả điểm và hộp quanh trục z của LiDAR. Khoảng cách, góc nhìn và mật độ điểm giữ nguyên, nên không phải lấy mẫu lại.
3. **Bám mặt đất:** dịch theo chênh độ cao mặt đất giữa chỗ mới và chỗ cũ; lệch quá 0,5 m thì bỏ.
4. **Kiểm chỗ đặt:** vùng lái được, khe hở tới hộp khác, vật cản, hướng làn (khi có bản đồ).
5. **Z-buffer hai chiều:** xoá điểm của vật bị che, và xoá điểm scene nằm trong bóng của vật.
6. Mỗi vật thử tối đa 20 góc; vị trí bị loại được ghi lý do.

**Nguồn mặt đất và vùng lái được:**
- có bản đồ nuScenes: dùng bản đồ;
- có lidarseg: dùng nhãn mặt đường;
- không có cả hai: ước lượng hình học từ point cloud, có chặn bờ vỉa hè.

## 7. Thiết kế mô phỏng thời tiết

- **Mưa:** đường ướt (giảm intensity, mất điểm mặt đường), giọt mưa gần cảm biến, suy hao trong không khí. Hiệu chỉnh trên 56 scene mưa thật của nuScenes. Báo cáo: [`rain-validation`](../source-tool/lidar-scene-studio/docs/rain-validation/BAO_CAO_CHUNG_MINH_MUA.md).
- **Sương:** suy giảm hai chiều e^(−2αR) theo biên độ phản hồi của từng điểm, có dao động ngẫu nhiên giữa các điểm. Đối chiếu với sương thật Seeing Through Fog: [`fog-validation`](../source-tool/lidar-scene-studio/docs/fog-validation/BAO_CAO_CHUNG_MINH_SUONG.md).
- **Sau thời tiết:** đếm lại điểm trong mọi hộp và bỏ nhãn còn 0 điểm.

## 8. Thiết kế tạo cảnh từ câu lệnh

- Câu mô tả → AI viết **bản mô tả cảnh** (`scenarios/*.json`). Bản này ghi chọn frame nào, vật gì, bao nhiêu, đặt theo vùng (làn, lề, cắt ngang đường), đứng yên hay di chuyển, thời tiết gì.
- `scenespec.py` dịch bản mô tả thành vị trí đặt, rồi gọi nhân chèn. Mọi luật vật lý vẫn do nhân quyết định, không do AI.
- Có 12 bản mô tả mẫu, ví dụ: gia súc qua đường, trẻ em sau xe đỗ, xe ngược chiều, xe máy dày đặc, mưa trong phố.
- Đặc tả chi tiết: [`2026-12-04-ai-scene-spec-mcp-design.md`](../source-tool/lidar-scene-studio/docs/superpowers/specs/2026-12-04-ai-scene-spec-mcp-design.md).

## 9. Quyết định thiết kế chính

| Quyết định | Lý do |
|---|---|
| Xoay vật quanh cảm biến thay vì dời tự do | Giữ đúng mật độ điểm và góc nhìn thật, không phải lấy mẫu lại |
| Nhân chỉ dùng numpy | Chạy được trong trình duyệt bằng Pyodide |
| Checker chặt hơn dữ liệu thật | Tool tự chọn chỗ đặt, nên không được miễn như nhãn thật (rơ-moóc, rào chắn liền nhau) |
| Bỏ nhãn 0 điểm sau thời tiết | Hộp rỗng dạy detector đoán vật ở chỗ không có điểm |
| Kiểm chứng bằng bên thứ ba (bản đồ, detector pretrained, người duyệt mù) | Checker do tool đặt ra; 100% tự chấm chưa đủ làm bằng chứng |
