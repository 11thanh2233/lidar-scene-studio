# Tài liệu kiểm thử: LiDAR Scene Studio

*Cập nhật 12/12/2026. Chạy mọi lệnh trong `source-tool/lidar-scene-studio/`, trừ khi ghi khác.*

Kiểm thử có ba tầng: kiểm thử tự động chạy trước mỗi commit, không cần dữ liệu; kiểm thử chất lượng đầu ra trên dữ liệu thật bằng thước đo độc lập với tool; và kiểm chứng mô phỏng thời tiết so với dữ liệu thời tiết thật.

## 1. Kiểm thử tự động

Không cần dataset: các bài thử dựng dữ liệu giả ngay trong code.

| Lệnh | Kiểm gì | Kết quả 12/12/2026 |
|---|---|---|
| `python test_selfcheck.py` | Hình học hộp; xoay giữ khoảng cách; z-buffer hai chiều; mặt đất và vùng lái được; đặt tay và chọn hướng; vật lật; quỹ đạo; bỏ nhãn 0 điểm; sương, mưa, bụi nước, lỗi cảm biến; chiếu cuboid lên ảnh; `nd.py` khớp scipy; `web/py/` trùng nhân; ghép detection; trên máy quét 32 tia giả: `--spread`, ước lượng mức lộ (`vis_level`), hướng tiến của xe (`forward`), 5 loại cờ của `qc.py` (7 lỗi cài mỗi loại), AUC của `realism.py`, tuyết, Argoverse 2 (cần `pyarrow`, thiếu thì bỏ qua) | `OK` |
| `python test_projects.py` | Lưu và mở dự án trong trình soạn (giữ nguyên thời tiết, vật, cờ) | `projects ok` |
| `python mesh.py` | Bắn tia vào mô hình 3D, điểm nằm trong hộp | `OK` |
| `python scenespec.py` | Bản mô tả cảnh → vị trí đặt | `ok` |
| `python test_collection.py` | Tạo trọn một bộ nhiều tình huống trên dữ liệu giả: train/val không chung cảnh nền và vật quét, không mã E, file gộp đọc được | `collection ok` |
| `python test_trainset.py` | Xuất bộ train OpenPCDet rồi đọc lại: điểm và hộp còn khớp sau khi xoay trục (3 hướng tiến), bỏ frame lỗi và frame trống, không xé cảnh ra hai tập | `trainset ok` |
| `python assistant.py` | Vòng lặp công cụ của AI Prompter, không gọi mạng | `ok` |
| `node web/rays.check.mjs` | Lớp vẽ tia LiDAR của bản web | `ok` |

`test_selfcheck.py` phải ra `OK` trước mọi commit; script build exe (`desktop/build_exe.ps1`) cũng dừng nếu không ra `OK`.

Phần chèn đồng bộ ảnh camera ([`p1_p2/`](../p1_p2/)) có 8 bài thử riêng: `test_integration.py`, `test_occlusion.py`, `test_ground_quality.py`, `test_strict_review.py`, `test_best_layouts.py`, `test_lan_host.py`, `test_lidar_first.py`, `test_real_nuscenes.py`. `test_lidar_first.py` cần Blender, `test_real_nuscenes.py` cần dữ liệu nuScenes và tham số `--out`. Sáu bài còn lại chạy trên dữ liệu giả (không cần AI, nuScenes hay máy chủ CVAT) và đã đạt ở lần chạy gần nhất trong lúc phát triển. Cách chạy: [`p1_p2/README.md`](../p1_p2/README.md).

Bản cài Windows 0.7.0 qua selfcheck trước khi build; exe khởi động được, máy chủ trả về `version 0.7.0`, và module thời tiết trong exe là bản mới nhất.

## 2. Kiểm thử chất lượng đầu ra

Checker do chính tool đặt ra, nên 100% scene hợp lệ chưa đủ làm bằng chứng. Các phép thử dưới đây dùng thước đo không phụ thuộc vào thiết kế của tool.

| Phép thử | Cách làm | Kết quả | Lệnh |
|---|---|---|---|
| Tỉ lệ scene hợp lệ | 404 keyframe nuScenes mini, 3 vật mỗi scene, B0 so với P1 | B0 3%, P1 100% (Wilson 95%: 99–100%) | `sh run_all.sh data/nusc.json` |
| Bẫy cho checker | Cài sẵn lỗi (lơ lửng, chìm, đè vật, ra ngoài đường) rồi xem checker có bắt không | Bắt 235/236; báo nhầm 1/972 vật sạch | `validate.py traps`, `tools.py score` |
| Duyệt mù bởi người | Nhóm chấm 30 scene (20 có bẫy) mà không biết đáp án | Khớp checker 27/30; bắt 17/20 bẫy; 0/10 scene sạch bị gọi là lỗi | `tools.py review`, `tools.py score` |
| Tâm vật ngoài đường (theo bản đồ) | So với nhãn thật của nuScenes | Nhãn thật 20%, B0 42%, P1 0% | `tools.py offroad` |
| Detector độc lập | PointPillars pretrained, scene chưa từng thấy; so vật chèn với chính vật nguồn | Trong 20 m: 98% so với 100%. B0 tụt 76% → 41% | `detcheck.py gen/det/score` |
| Chế độ không bản đồ | Chạy như bản web, chấm bằng bản đồ và lidarseg | Cận trên 95% scene hợp lệ; checker bắt 65% bẫy "xe trên vỉa hè" | `verify.py` |
| Checker trên nhãn thật | Mức báo nhầm nền của checker | 11% nhãn thật chồng nhau; 47% chờm mép vùng lái được | `validate.py real` |

Checker chỉ được dùng làm trọng tài khi bắt từ 95% bẫy, báo nhầm không quá 1% và khớp từ 90% với người duyệt mù (tiêu chí đặt trước). Khi có bản đồ, checker đạt cả ba. Khi không có bản đồ thì chưa đạt, nên tỉ lệ ở chế độ đó chỉ được báo là cận trên.

## 3. Kiểm chứng mô phỏng thời tiết

| Mô phỏng | Dữ liệu thật dùng để so | Kết quả | Báo cáo |
|---|---|---|---|
| Mưa | 56 scene mưa thật nuScenes (Boston); chọn tham số trên scene train, kiểm trên scene val | Sai lệch đường cong điểm mặt đất 0,080 so với 0,413 nếu bỏ điểm ngẫu nhiên; mức tụt mAP nằm trong khoảng tin cậy của mưa thật | [BAO_CAO_CHUNG_MINH_MUA.md](../source-tool/lidar-scene-studio/docs/rain-validation/BAO_CAO_CHUNG_MINH_MUA.md) |
| Sương | Seeing Through Fog (HDL-64, VLP-32); tiêu chí đặt trước; chọn tham số trên nửa khớp, kiểm trên nửa còn lại | Đạt 4/5 tiêu chí | [BAO_CAO_CHUNG_MINH_SUONG.md](../source-tool/lidar-scene-studio/docs/fog-validation/BAO_CAO_CHUNG_MINH_SUONG.md) |
| Hiệu quả khi train | Detector train có/không thời tiết mô phỏng, thử trên 93 scene mưa thật, 3 seed | mAP 0,475 → 0,489, cả 3 seed | [BAO_CAO_TRAIN_THOI_TIET.md](../source-tool/lidar-scene-studio/docs/train-weather/BAO_CAO_TRAIN_THOI_TIET.md) |

## 4. Lỗi đã tìm ra nhờ kiểm thử

- Kho vật từng lấy cả vật đang bị che. Detector độc lập chỉ nhận ra 72% ô tô chèn, so với 93% vật nguồn. Đã sửa: chỉ lấy vật nguồn lộ 80–100%. Sau khi sửa là 89% so với 96%.
- Khi không có bản đồ, vùng đường loang qua bờ vỉa hè. Checker giờ bắt được 79% bẫy, trước là 65% (nhánh chặn bờ vỉa hè).
- Mô hình sương gốc trượt 2/5 tiêu chí. Mô hình hiện tại đạt 4/5.
- Ở lượt duyệt mù, ba ca lệch đều do người duyệt bỏ sót vật nhỏ. Đã sửa trang duyệt để vẽ hộp nhãn thật nổi lên trên.

## 5. Chưa kiểm được

- Năng suất theo giờ công người: lượt duyệt mù không bấm giờ.
- Ô tô chèn ở 20–50 m: detector nhận ra ít hơn vật thật (tỉ lệ 0,81, KPI là 0,9).
- Hiệu quả khi train trên trâu bò thật: không có LiDAR thật có trâu bò.
- Bản web: chỉ lớp vẽ tia có kiểm thử tự động; giao diện được kiểm tay.
- Tổng hợp mọi giới hạn: [BAO_CAO_TONG_QUAN.md](../source-tool/lidar-scene-studio/docs/BAO_CAO_TONG_QUAN.md).
