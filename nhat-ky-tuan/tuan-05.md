# Nhật ký tuần 05 · 07/12 – 13/12/2026

**Lead tuần này:** TRẦN QUANG NAM

**Dự án Build Phase:** Chèn vật thể và mô phỏng thời tiết trong point cloud (nuScenes)

**Công cụ / source:** [`source-tool/lidar-scene-studio/`](../source-tool/lidar-scene-studio/) (LiDAR Scene Studio) và [`p1_p2/`](../p1_p2/) (ghép vật lên ảnh camera)

- Tuần chốt hồ sơ nộp bài: từ công cụ chạy bằng dòng lệnh thành ứng dụng desktop có bộ cài (0.2.0 → 0.8.2) và bản web.
- Repo chuyển về `AI20K-Build-Phase-Cohort-5/A-001` ngày 07/12; 20 PR được merge trong tuần (#1–#20).

## Thành viên và phân công

| Thành viên | Vị trí | Phân công tuần này |
|---|---|---|
| TRẦN QUANG NAM | Lead / Dev | Studio (giao diện chính), P1–P2: mô hình GLB lên ảnh camera, thời tiết trên ảnh RGB, bộ cài 0.8.x |
| VÕ DUY THÀNH | Dev / Reviewer | Ứng dụng desktop + bộ cài, kiểm chứng sương với sương thật, hồ sơ nộp bài, bản web, gộp nhánh |
| LÊ VĨNH KHẢI | Dev | Kiểm chứng mưa, train detector với thời tiết mô phỏng, tìm nguyên nhân ô tô chèn 20–50 m |
| BÙI ANH DŨNG | Dev | Đặt GLB nhiều lớp trong Studio, thư viện asset dùng chung, kiểm mưa (Rain QC) |
| NGUYỄN MINH HIẾU | Dev | Dataset cảnh hiếm nhóm C (#14 tuần 04) |

## Công việc

| # | Nội dung công việc | Người làm | Reviewer | Hoàn thành | Ghi chú |
|---|---|---|---|---|---|
| 1 | Ứng dụng desktop Windows/macOS/Linux, bộ cài 2 ngôn ngữ, AI Prompter, nhật ký lỗi, tìm bản mới (0.2.0 → 0.7.0) | VÕ DUY THÀNH | TRẦN QUANG NAM | ✅ 100% | PR #3, #14, #15, #17 |
| 2 | Studio thành giao diện chính: editor mới, 6 camera cùng lúc, chạy lô ngẫu nhiên, thêm bộ nuScenes ngay trong app (0.8.0 → 0.8.2) | TRẦN QUANG NAM | VÕ DUY THÀNH | ✅ 100% | PR #10, #11; 13/12 |
| 3 | P1–P2: 7 lớp GLB mới lên ảnh camera, chiếu tia LiDAR lên GLB, mưa/sương/đường ướt trên ảnh RGB; đặt ngẫu nhiên từ 60–100 s xuống 8–30 s mỗi lần | TRẦN QUANG NAM | VÕ DUY THÀNH | ✅ 100% | PR #11 |
| 4 | Đặt GLB nhiều lớp trong Studio, thư viện asset dùng chung, Rain QC V2.1 | BÙI ANH DŨNG | VÕ DUY THÀNH | ✅ 100% | PR #9, #12 (gộp tay 12 chỗ xung đột) |
| 5 | Hiệu chỉnh giọt mưa + độ ướt theo mm/h; sửa nhiễu sương theo mô hình soft target | LÊ VĨNH KHẢI | VÕ DUY THÀNH | ✅ 100% | PR #1 |
| 6 | Chứng minh mưa: so với mưa thật nuScenes, E3 so với nhiễu Gauss | LÊ VĨNH KHẢI | VÕ DUY THÀNH | ✅ 100% | PR #6 |
| 7 | Train PillarNet với mưa + sương mô phỏng (3 lượt, đối chứng nhiễu, kiểm định) | LÊ VĨNH KHẢI | VÕ DUY THÀNH | ✅ 100% | PR #4; sửa crash pillarnet PR #5 |
| 8 | Ô tô chèn 20–50 m: E6 (4 cách sửa) + E7 (nguyên nhân) | LÊ VĨNH KHẢI | TRẦN QUANG NAM | ✅ 100% | PR #7; chốt 0,81 là giới hạn |
| 9 | Kiểm chứng sương với sương thật Seeing Through Fog (tiêu chí chốt trước khi chạy), sương bản 2 | VÕ DUY THÀNH | TRẦN QUANG NAM | ✅ 100% | PR #17 |
| 10 | Chạy lại toàn bộ số liệu, khớp tài liệu; định nghĩa hợp lệ đã chốt với mentor | VÕ DUY THÀNH | TRẦN QUANG NAM | ✅ 100% | PR #16 |
| 11 | Hồ sơ nộp bài: README tổng thể, sơ đồ kiến trúc, đặc tả–thiết kế, kiểm thử; báo cáo tổng quan | VÕ DUY THÀNH | TRẦN QUANG NAM | ✅ 100% | PR #17, #18, #19 |
| 12 | Bản web của Studio 0.8 chạy trong trình duyệt (không cần máy chủ), có mật khẩu, AI qua Workers AI, ghép vật lên ảnh camera | VÕ DUY THÀNH | TRẦN QUANG NAM | ✅ 100% | PR #20; link nộp qua form Demo Day |
| 13 | Dataset cảnh hiếm nhóm A/B/C (#12–#14 tuần 04) | LÊ VĨNH KHẢI · BÙI ANH DŨNG · NGUYỄN MINH HIẾU | | ⬜ 0% | Chưa có kết quả trong repo; kịch bản vẫn chạy được bằng AI Prompter |

Mức hoàn thành: ✅ xong · 🟡 đang làm (ghi %) · ⛔ bị chặn (ghi lý do) · ⬜ chưa bắt đầu

## Tổng kết

- **Mưa:** mức tụt mAP do mưa giả nằm trong khoảng tin cậy 95% của mưa thật trên 24 scene val (CenterPoint −5,2 [−17,9; 7,2], PointPillars 6,3 [−12,3; 25,1]). Khoảng cách tới mưa thật giảm 54,6% so với không mưa; nhiễu Gauss theo đề chỉ giảm 0,8%.
- **Sương:** sương bản 2 đạt 4/5 tiêu chí đặt trước so với sương thật STF (mô hình gốc Hahner 3/5). Kiểm ngoài mẫu trên sương ban đêm: 3/5.
- **Train detector:** thêm mưa + sương mô phỏng, PillarNet trên mưa thật tăng mAP4 0,475 → 0,489 (+2,9%, p = 0,021, cả 3 seed); trời khô không giảm có ý nghĩa.
- **Ô tô chèn 20–50 m:** detector bắt 0,81 (10 seed), dưới KPI 0,9. Chèn lại đúng chỗ cũ đạt 1,00, nên nguyên nhân là bối cảnh scene mới, không phải khâu xử lý điểm.
- **Sản phẩm:** ứng dụng desktop 0.8.2 có bộ cài cho 3 hệ điều hành; bản web chạy đúng mã của bản desktop.
- **Qua review:** lượt duyệt 30 scene là của nhóm; định nghĩa hợp lệ E1–E5 đã thống nhất với mentor.

## Vướng mắc

- Ô tô chèn 20–50 m vẫn dưới KPI 0,9; ghi là giới hạn.
- Sương ban đêm mới đạt 3/5 tiêu chí; mưa vừa và mưa to chưa có dữ liệu thật để so (mưa Singapore quá nhẹ).
- Dataset cảnh hiếm #12–#14 của tuần 04 chưa có kết quả.
- Bản web: lần đầu mở mất 20–40 s; chưa có Blender, Ollama, Claude/Codex CLI, CVAT trên máy; ảnh ghép camera chỉ là khối 3D đơn giản.
- Đặt tay các lớp GLB mới của Dũng cần kho GLB trên máy Dũng, chưa thử được trên máy khác.

## Kế hoạch tuần sau

- Demo Day: mở sẵn bản web trước khi trình bày; cài thử bộ cài 0.8.2 trên một máy sạch.
- Chạy xong ít nhất một dataset cảnh hiếm mỗi nhóm (A/B/C), ghi số cảnh đạt, tỉ lệ hợp lệ, thời gian chạy.
- Tìm dữ liệu mưa to có nhãn để kiểm chứng mưa ở cường độ cao.
