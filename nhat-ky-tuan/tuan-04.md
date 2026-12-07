
# Nhật ký tuần 04 · 30/11 – 06/12/2026

**Lead tuần này:** TRẦN QUANG NAM

**Dự án Build Phase:** đề N3-08C — Chèn vật thể và mô phỏng thời tiết trong point cloud (nuScenes)

**Công cụ / source:** [`source-tool/lidar-scene-studio/`](../source-tool/lidar-scene-studio/) (LiDAR Scene Studio)

- Hai chỉ số của đề: **tỉ lệ scene hợp lệ** và **số scene/giờ**.
- Dữ liệu: nuScenes v1.0-mini (404 keyframe, 10 scene), gói trainval06 (56 scene mưa / 29 scene khô), bộ VinFast Day 13–14 (24 frame).
- Kiểm tra đầu ra bằng CVAT 3D (task 52–58 trên CVAT local).

## Thành viên và phân công

| Thành viên | Vị trí | Phân công tuần này |
|---|---|---|
| TRẦN QUANG NAM | Lead / Dev | Điều phối, chốt phạm vi dự án và mốc tiến độ; Bản web LiDAR Scene Studio, scene-spec + MCP, kho mẫu vật, thí nghiệm train detector có/không dữ liệu chèn |
| VÕ DUY THÀNH | Dev / Reviewer | Định nghĩa scene hợp lệ, `verify.py`, xử lý bờ vỉa hè, ca hiếm, thí nghiệm thời tiết |
| LÊ VĨNH KHẢI | Dev | Dataset cảnh hiếm nhóm A: người và động vật bất ngờ (#12); review nhóm C |
| BÙI ANH DŨNG | Dev | Dataset cảnh hiếm nhóm B: vật cản trên làn (#13); review nhóm A |
| NGUYỄN MINH HIẾU | Dev | Dataset cảnh hiếm nhóm C: xe nguy hiểm, thời tiết, lỗi cảm biến (#14); review nhóm B |

## Công việc

| # | Nội dung công việc | Người làm | Reviewer | Hoàn thành | Ghi chú |
|---|---|---|---|---|---|
| 1 | Gộp repo thành một nhân, hai bản (Studio local + bản web chạy trong trình duyệt); "Thử nhanh" xuất thẳng sang CVAT | TRẦN QUANG NAM | VÕ DUY THÀNH | ✅ 100% | 02/12 |
| 2 | Chốt định nghĩa scene hợp lệ (E1–E5 là số chính), lượt duyệt mù 30 scene | VÕ DUY THÀNH | TRẦN QUANG NAM | ✅ 100% | Chưa hỏi mentor |
| 3 | `verify.py`: đo độ chính xác khi không có bản đồ bằng đáp án độc lập; chặn vùng đường loang qua bờ vỉa hè | VÕ DUY THÀNH | TRẦN QUANG NAM | ✅ 100% | 404 frame × 3 seed |
| 4 | Bản web: lớp phủ Tia quét kiểm chứng che khuất; deploy Cloudflare Workers qua GitHub Actions | TRẦN QUANG NAM |  | ✅ 100% | 03/12 |
| 5 | `detcheck.py`: detector pretrained (PointPillars-FPN) chấm vật chèn; kho vật chỉ lấy vật nguồn lộ 80–100% | TRẦN QUANG NAM |  | ✅ 100% | Còn mở: xe chèn 20–50 m bị bắt 60% so với 85% |
| 6 | Ca hiếm: `rarity.py`, vật rơi, xe kiểu Việt Nam, rẽ/quay đầu, lỗi cảm biến | VÕ DUY THÀNH |  | ✅ 100% | 12 kịch bản trong `scenarios/` |
| 7 | Scene-spec + MCP: viết yêu cầu bằng lời → bản mô tả cảnh → lô dữ liệu; ô câu lệnh trong Studio | TRẦN QUANG NAM |  | ✅ 100% | Ô câu lệnh chưa thử với API thật |
| 8 | Kho mẫu vật, chèn khuất sau xe đỗ, nhập mô hình 3D `.obj`, đặt theo vùng | TRẦN QUANG NAM |  | ✅ 100% | 04/12 |
| 9 | Thí nghiệm train detector có/không dữ liệu chèn trẻ em và trâu bò (2 nhánh × 3 seed) | TRẦN QUANG NAM |  | ✅ 100% | Trâu: AP 0 → 0,919 trên tập thử chèn |
| 10 | Thí nghiệm thời tiết: gói A/W, thử trên mưa thật nuScenes | VÕ DUY THÀNH |  | 🟡 80% | Đã có số trên trainval06, chưa kiểm chứng trên gói khác |
| 11 | Gộp mọi nhánh vào `main`, chuyển source vào `source-tool/` (giữ nguyên lịch sử commit) | TRẦN QUANG NAM |  | ✅ 100% | 06/12 |
| 12 | Dataset cảnh hiếm nhóm A: [trẻ em sau xe đỗ](../source-tool/lidar-scene-studio/scenarios/tre-em-sau-xe-do.json), [gia súc qua đường](../source-tool/lidar-scene-studio/scenarios/gia-suc-qua-duong.json), [đám đông qua ngã tư trong sương](../source-tool/lidar-scene-studio/scenarios/dam-dong-qua-nga-tu-suong.json), [xe máy dày đặc](../source-tool/lidar-scene-studio/scenarios/xe-may-day-dac.json) | LÊ VĨNH KHẢI | BÙI ANH DŨNG | ⬜ 0% | |
| 13 | Dataset cảnh hiếm nhóm B: [vật rơi trên làn](../source-tool/lidar-scene-studio/scenarios/vat-roi-tren-lan.json), [cành cây gãy chắn đường](../source-tool/lidar-scene-studio/scenarios/cay-gay-chan-duong.json), [xe tải lật chắn làn](../source-tool/lidar-scene-studio/scenarios/xe-lat-chan-lan.json), [hàng rong và xe chở hàng cồng kềnh](../source-tool/lidar-scene-studio/scenarios/hang-rong-va-xe-cho-hang.json) | BÙI ANH DŨNG | NGUYỄN MINH HIẾU | ⬜ 0% | |
| 14 | Dataset cảnh hiếm nhóm C: [xe ngược chiều](../source-tool/lidar-scene-studio/scenarios/xe-nguoc-chieu.json), [ô tô quay đầu phía trước](../source-tool/lidar-scene-studio/scenarios/xe-quay-dau.json), [mưa to trong phố](../source-tool/lidar-scene-studio/scenarios/mua-trong-pho.json), [lỗi cảm biến](../source-tool/lidar-scene-studio/scenarios/loi-cam-bien.json) | NGUYỄN MINH HIẾU | LÊ VĨNH KHẢI | ⬜ 0% | |

**Yêu cầu chung cho #12–#14** (mỗi kịch bản là một dataset riêng):

1. Chạy bằng `scenespec.py` (hoặc MCP `lidar-scene-studio`) trên `data/nusc_tv06_extra.json`; bộ `nusc_plus.json` chỉ có 10 scene nên ít cảnh đặt được.
2. Mục tiêu 20 cảnh mỗi kịch bản. Thử `--preview 3` trước, đọc lý do bị từ chối rồi chỉnh spec.
3. Ghi lại: số cảnh yêu cầu / đạt, tỉ lệ scene hợp lệ (E1–E5), thời gian chạy.
4. Xuất sang CVAT 3D; reviewer duyệt bằng filter `origin == synthetic`, trả lại cảnh sai kèm lý do.
5. Edge case gặp khi duyệt ghi vào [`problem-backlog.md`](../problem-backlog.md).

Mức hoàn thành: ✅ xong · 🟡 đang làm (ghi %) · ⛔ bị chặn (ghi lý do) · ⬜ chưa bắt đầu

## Tổng kết

- **Tỉ lệ scene hợp lệ** trên nuScenes mini (404 keyframe, 3 vật chèn/scene): nhánh P1 đạt 404/404 = 100% (E1–E5), baseline B0 GT-sampling chỉ 11/404 = 3%.
- **Số scene/giờ máy** (MacBook, một luồng): P1 khoảng 44.500 scene hợp lệ/giờ; B0 3.144.
- Không có bản đồ (chế độ geom): checker báo 99% nhưng đáp án độc lập chỉ cho tối đa 95%; có lidarseg thì đạt 99%.
- Dữ liệu chèn giúp detector nhận lớp mới: trâu AP 0 → 0,919, trẻ em (chèn) 0,032 → 0,873; lớp thường không tụt AP. Trên 17 trẻ em thật chưa chứng minh được tác dụng.
- Đầu ra mở được trong CVAT 3D, mỗi cuboid có thuộc tính `origin = real / synthetic`.
- Qua review: chưa có người thật duyệt, mới có lượt duyệt mù của Claude (30 scene).

## Vướng mắc

- Định nghĩa "scene hợp lệ" mới chốt nội bộ: hiểu đúng câu chữ đề thì loại cả dữ liệu thật (11% nhãn chồng nhau, 37% ô tô chờm mép vùng lái được).
- Mô hình mưa mới khớp trên một ngày mưa ở Boston, chưa kiểm chứng; sương không có dữ liệu thật để đối chiếu.
- Ô tô chèn ở 20–50 m bị detector bỏ sót nhiều hơn vật nguồn, chưa rõ nguyên nhân.
- Vật chèn vẫn dồn về gần (96% trong 30 m).
- Bộ VF không có bản đồ, không có lidarseg: vùng lái được chỉ là ước lượng hình học.

## Kế hoạch tuần 05

- Ít nhất một người thật duyệt `out_nusc/review/`, chạy `tools.py score`, so với lượt duyệt của Claude.
- Đưa định nghĩa scene hợp lệ (E1–E5) cho mentor xác nhận.
- Kiểm chứng mô hình mưa trên 16 scene mưa Singapore (gói trainval10).
- Tìm nguyên nhân xe chèn ở 20–50 m bị detector bỏ sót; xử lý vật chèn dồn về gần.
