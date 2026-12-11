# LiDAR Scene Studio: báo cáo tổng quan kết quả

*Cập nhật 12/12/2026. Mọi con số dưới đây lấy từ README của tool và các báo cáo chi tiết được dẫn link.*

## Tóm tắt

**Tool chèn vật thể có nhãn vào scene LiDAR khác và mô phỏng mưa, sương.**

- **Scene hợp lệ:** P1 cho 100%, baseline B0 (dán thô kiểu GT-sampling) cho 3%, trên nuScenes mini.
- **Kiểm chứng độc lập:** checker và một detector pretrained không do tool làm ra đều xác nhận vật chèn trong 20 m trông như vật thật.
- **Mưa:** khớp mưa thật nuScenes.
- **Sương:** đạt 4/5 tiêu chí khi so với sương thật Seeing Through Fog.
- **Giới hạn chính:**
  - ô tô chèn ở 20–50 m bị detector tìm ra ít hơn vật nguồn (tỉ lệ 0,81, KPI là 0,9);
  - chưa có số scene hợp lệ trên giờ công người;
  - khi không có bản đồ, tỉ lệ hợp lệ phần lớn là tự chấm.

| Hạng mục | Kết quả chính | Mức chắc chắn | Chi tiết |
|---|---|---|---|
| Scene hợp lệ, nuScenes mini | B0 3% → P1 100% (404 scene) | cao, có kiểm chéo độc lập | README mục 3 |
| Scene hợp lệ, dữ liệu VF | B0 21% → P1 100% (24 scene) | thấp: ít scene, không bản đồ | README mục 4 |
| Scene/giờ máy | B0 115.463, P1 44.489 (scene hợp lệ/giờ: 3.144 → 44.489) | đo giờ máy, chưa có giờ người | README mục 3 |
| Checker bắt lỗi | 235/236 bẫy; báo nhầm 1/972 | cao | README mục 3 |
| Vật chèn trước detector độc lập | trong 20 m: 98% so với 100% vật nguồn; B0 76% → 41% | cao trong 20 m | README mục 3, `detcheck.py` |
| Mưa mô phỏng | giống mưa thật hơn trời khô 2,2–3,2 lần; mức tụt mAP nằm trong CI của mưa thật | cao ở mức điểm, yếu ở mức detector | [báo cáo mưa](rain-validation/BAO_CAO_CHUNG_MINH_MUA.md) |
| Sương mô phỏng | đạt 4/5 tiêu chí so với sương thật STF | vừa | [báo cáo sương](fog-validation/BAO_CAO_CHUNG_MINH_SUONG.md) |
| Train thêm mưa/sương mô phỏng | mưa thật mAP4 0,475 → 0,489 (3/3 seed) | vừa: mức tăng nhỏ | [báo cáo train thời tiết](train-weather/BAO_CAO_TRAIN_THOI_TIET.md) |
| Train thêm vật hiếm chèn (trâu bò, trẻ em) | trên vật chèn: AP 0 → 0,92; trên 17 trẻ em thật: chưa khác | thấp với dữ liệu thật | README "Dữ liệu chèn có giúp train detector không" |

## 1. Chèn vật và scene hợp lệ

**nuScenes v1.0-mini:** 404 keyframe, 3 vật chèn mỗi scene, vật nguồn luôn lấy từ scene khác.

| Nhánh | Scene hợp lệ (E1–E5) | Scene/giờ máy | Scene hợp lệ/giờ máy |
|---|---|---|---|
| B0 GT-sampling | 11/404 = 3% | 115.463 | 3.144 |
| P1 pilot | 404/404 = 100% (Wilson 95%: 99–100%) | 44.489 | 44.489 |

- **Lỗi của B0** trên 1.212 vật:
  - 697 không nằm trọn trên vùng lái được;
  - 557 lơ lửng hoặc chìm;
  - 182 đè vật cản;
  - 595 thiếu bóng che.
- **Định nghĩa "hợp lệ"** đã thống nhất với mentor. Hiểu theo câu chữ của đề thì cả dữ liệu thật cũng trượt: 11% nhãn thật chồng nhau, 47% có đáy hộp chờm mép vùng lái được.

## 2. Bằng chứng không phụ thuộc vào thiết kế của P1

**Tâm vật ngoài vùng lái được của bản đồ:**
- nhãn thật 20%;
- B0 42%;
- P1 0%.

**Checker:**
- bắt 235/236 lỗi chèn sẵn (Wilson 95%: 98–100%);
- báo nhầm 1/972 vật sạch.

**Nhóm duyệt mù 30 scene:**
- khớp checker 27/30;
- cả 3 ca lệch là người sót, checker đúng.

**Detector pretrained** (PointPillars-FPN, MMDetection3D, scene chưa từng thấy; phép so theo cặp vật nguồn và vật chèn):

| Nhóm | Vật nguồn được tìm ra | Vật chèn được tìm ra |
|---|---|---|
| P1, tất cả | 78% | 74% |
| B0, tất cả | 76% | 41% |
| P1, ô tô 0–20 m | 100% | 98% |
| P1, ô tô 20–50 m (10 seed) | 83% | 68% (tỉ lệ 0,81) |

- **Ô tô 20–50 m dưới KPI 0,9.** Thí nghiệm E7 cho thấy nguyên nhân là bối cảnh của scene đích, không phải khâu xử lý điểm: chèn lại xe vào đúng chỗ cũ trong frame gốc vẫn cho tỉ lệ 1,00. Chưa có cách sửa.

**Khi không có bản đồ** (bản web, bộ VF), đo bằng `verify.py`:
- checker báo 99% scene hợp lệ, đáp án chỉ cho tối đa 95%;
- checker bắt 65% bẫy "xe trên vỉa hè". Nhánh chặn bờ vỉa hè nâng lên 79%.

## 3. Mô phỏng thời tiết

### Mưa

**Mức điểm:** hiệu chỉnh trên 56 scene mưa thật nuScenes (Boston), kiểm tra trên scene val.

| | Khô | Mưa thật | Mưa mô phỏng | Bỏ đều 30% |
|---|---|---|---|---|
| Tia có phản hồi mỗi lần quét | 24.285 | 21.512 | 22.470 | 17.001 |
| Intensity trung vị mặt đường 5–15 m | 9,52 | 1,23 | 1,43 | 9,53 |
| Sai lệch đường cong điểm mặt đất so với mưa thật | 0,634 | 0 | 0,080 | 0,413 |

**Mức detector:** mức tụt mAP của CenterPoint và PointPillars do mưa giả nằm trong khoảng tin cậy 95% của mức tụt do mưa thật. Kiểm trên 24 scene mưa của val, trong đó 12 scene chưa từng dùng.

**Giới hạn:**
- mọi scene mưa đều từ một ngày ở Boston;
- cường độ mưa thật không được ghi;
- khoảng tin cậy mức detector rộng.

### Sương

**So với sương thật Seeing Through Fog** (Bijelic et al., CVPR 2020; HDL-64 và VLP-32 cùng xe; tham số chọn trên nửa khớp, kiểm tra trên nửa còn lại; tiêu chí chốt trước):

| Tiêu chí | Kết quả |
|---|---|
| K1: đường cong số điểm theo khoảng cách khớp hơn bỏ điểm đều | đạt (M1 0,337 so với 0,586) |
| K2: tầm nhìn sương dày < sương nhẹ, cả hai LiDAR | đạt |
| K3: hai LiDAR cho tầm nhìn nhất quán | đạt (60/75 m) |
| K4: số điểm trên vật khớp hơn bỏ điểm đều | không đạt (ngang nhau) |
| K5: số điểm gần cảm biến trong ×2 | đạt |

- **Kết quả:** đạt 4/5. Mô hình gốc Hahner et al. đạt 3/5; mô hình sương do chính nhóm STF công bố khớp đường cong kém hơn tool (M1 0,459).
- **Không kiểm được:** tầm nhìn tính theo mét, vì STF không đo tầm nhìn.
- **Phát hiện phụ:** trong sương, VLP-32 mất 85–89% điểm chỉ ở cung phía trước. Hiện tượng này giống hơi nước đọng trên kính, không phải sương khí quyển.

### Train detector với thời tiết mô phỏng

- **Kết quả:** train thêm mưa/sương của tool tăng mAP4 trên mưa thật từ 0,475 lên 0,489, cả 3 seed. Trên trời khô không tụt.
- **So với nhiễu ngẫu nhiên cùng số điểm:** nhiễu này lấy được phần lớn mức tăng. Tool hơn thêm khoảng 0,003 mAP4, và hơn rõ ở 20–40 m.
- **Sương:** chỉ đo trên sương mô phỏng, vì nuScenes không có sương thật. Các lượt train dùng mô hình sương gốc.

## 4. Dữ liệu chèn cho lớp hiếm

**Thí nghiệm:** chèn trâu bò (mô hình 3D) và trẻ em vào bộ train "nghèo"; detector nhỏ, 3 seed.

- **Trên vật chèn (chẩn đoán):** trâu AP 0 → 0,92, trẻ em 0,03 → 0,87.
- **Trên 17 trẻ em thật:** bắt được 45% → 55%, chưa đạt tiêu chí 3/3 seed.
- **Lớp thường:** AP không tụt.
- **Cái giá:** báo nhầm khoảng 0,22 trâu và 0,37 trẻ em mỗi frame thật.

## 5. Chèn đồng bộ ảnh camera (P1–P2)

- **Phạm vi:** bản Studio riêng ghép vật lên 6 ảnh camera, chỉ để xem và duyệt, chỉ cảnh ban ngày trời quang. Chi tiết: `p1_p2/README.md`.
- **Hạn chế chính:** số vật chèn được bị giới hạn bởi kho ảnh donor. Chạy thật với kho 136 mask chèn được 0–2 trên 6 xe yêu cầu.

## 6. Giới hạn và việc tiếp theo

- **Chưa có giờ công người:** scene/giờ hiện là giờ máy. Cần một lượt duyệt có bấm giờ (`tools.py score`).
- **Ô tô chèn 20–50 m:** tỉ lệ tìm ra 0,81, dưới KPI 0,9, do bối cảnh scene đích.
- **Vật chèn dồn về gần:** 96% trong 30 m.
- **Không có bản đồ:** tỉ lệ hợp lệ là tự chấm (cận trên 95%). Bộ VF chỉ có 24 scene.
- **Mưa:** một ngày mưa duy nhất, không có cường độ đo được.
- **Sương:**
  - số điểm trên vật ở gần còn lạc quan;
  - tầm nhìn không kiểm được theo mét;
  - cần dữ liệu có đo tầm nhìn (buồng sương DENSE).
- **Giấy phép:** dữ liệu nuScenes và mọi thứ dẫn xuất từ nó theo CC BY-NC-SA 4.0. Dữ liệu STF theo giấy phép học thuật, không có trong repo.
