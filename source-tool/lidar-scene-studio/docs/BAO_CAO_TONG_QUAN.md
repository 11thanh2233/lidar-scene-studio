# LiDAR Scene Studio: báo cáo tổng quan kết quả

*Cập nhật 12/12/2026. Mọi con số dưới đây lấy từ README của tool và các báo cáo chi tiết được dẫn link.*

## Tóm tắt

Tool chèn vật thể có nhãn vào scene LiDAR khác và mô phỏng mưa, sương. Bảng dưới gom kết quả của từng hạng mục; các mục sau giải thích số và nêu giới hạn.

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

Trên 1.212 vật của B0 có 697 vật không nằm trọn trên vùng lái được, 557 vật lơ lửng hoặc chìm, 182 vật đè vật cản và 595 vật thiếu bóng che (một vật có thể mắc nhiều lỗi).

Định nghĩa "hợp lệ" đã thống nhất với mentor. Nếu hiểu theo đúng câu chữ của đề thì cả dữ liệu thật cũng trượt: 11% nhãn thật chồng nhau và 47% có đáy hộp chờm mép vùng lái được.

## 2. Bằng chứng không phụ thuộc vào thiết kế của P1

Theo bản đồ nuScenes, tâm vật nằm ngoài vùng lái được ở 20% nhãn thật, 42% vật của B0 và 0% vật của P1.

Checker bắt 235/236 lỗi chèn sẵn (Wilson 95%: 98–100%) và báo nhầm 1/972 vật sạch. Nhóm duyệt mù 30 scene, khớp checker 27/30; cả 3 ca lệch là người duyệt sót, checker đúng.

**Detector pretrained** (PointPillars-FPN, MMDetection3D, scene chưa từng thấy; phép so theo cặp vật nguồn và vật chèn):

| Nhóm | Vật nguồn được tìm ra | Vật chèn được tìm ra |
|---|---|---|
| P1, tất cả | 78% | 74% |
| B0, tất cả | 76% | 41% |
| P1, ô tô 0–20 m | 100% | 98% |
| P1, ô tô 20–50 m (10 seed) | 83% | 68% (tỉ lệ 0,81) |

Ô tô ở 20–50 m nằm dưới KPI 0,9. Thí nghiệm E7 chèn lại xe vào đúng chỗ cũ trong frame gốc và vẫn được tỉ lệ 1,00, nên khâu xử lý điểm không làm hỏng xe; phần tụt đi theo bối cảnh của scene đích. Chưa có cách sửa.

Khi không có bản đồ (bản web, bộ VF), `verify.py` cho thấy checker báo 99% scene hợp lệ trong khi đáp án chỉ cho tối đa 95%. Checker bắt 65% bẫy "xe trên vỉa hè"; nhánh chặn bờ vỉa hè nâng lên 79%.

## 3. Mô phỏng thời tiết

### Mưa

Tham số mưa được hiệu chỉnh trên 56 scene mưa thật của nuScenes (Boston) và kiểm tra trên scene val. Ở mức điểm:

| | Khô | Mưa thật | Mưa mô phỏng | Bỏ đều 30% |
|---|---|---|---|---|
| Tia có phản hồi mỗi lần quét | 24.285 | 21.512 | 22.470 | 17.001 |
| Intensity trung vị mặt đường 5–15 m | 9,52 | 1,23 | 1,43 | 9,53 |
| Sai lệch đường cong điểm mặt đất so với mưa thật | 0,634 | 0 | 0,080 | 0,413 |

Ở mức detector, mức tụt mAP của CenterPoint và PointPillars do mưa giả nằm trong khoảng tin cậy 95% của mức tụt do mưa thật. Kiểm trên 24 scene mưa của val, trong đó 12 scene chưa từng dùng.

Mọi scene mưa đều từ một ngày ở Boston, cường độ mưa thật không được ghi, và khoảng tin cậy ở mức detector rộng.

### Sương

**So với sương thật Seeing Through Fog** (Bijelic et al., CVPR 2020; HDL-64 và VLP-32 cùng xe; tham số chọn trên nửa khớp, kiểm tra trên nửa còn lại; tiêu chí chốt trước):

| Tiêu chí | Kết quả |
|---|---|
| K1: đường cong số điểm theo khoảng cách khớp hơn bỏ điểm đều | đạt (M1 0,337 so với 0,586) |
| K2: tầm nhìn sương dày < sương nhẹ, cả hai LiDAR | đạt |
| K3: hai LiDAR cho tầm nhìn nhất quán | đạt (60/75 m) |
| K4: số điểm trên vật khớp hơn bỏ điểm đều | không đạt (ngang nhau) |
| K5: số điểm gần cảm biến trong ×2 | đạt |

Tool đạt 4/5. Mô hình gốc của Hahner et al. đạt 3/5, còn mô hình sương do chính nhóm STF công bố khớp đường cong kém hơn tool (M1 0,459). Tầm nhìn tính theo mét không kiểm được vì STF không đo tầm nhìn. Ngoài ra, trong sương VLP-32 mất 85–89% điểm chỉ ở cung phía trước, giống hơi nước đọng trên kính hơn là sương khí quyển.

### Train detector với thời tiết mô phỏng

Train thêm mưa/sương của tool tăng mAP4 trên mưa thật từ 0,475 lên 0,489 ở cả 3 seed, và trời khô không tụt. Nhiễu ngẫu nhiên cùng số điểm đã lấy được phần lớn mức tăng đó; tool hơn nó thêm khoảng 0,003 mAP4, chủ yếu ở 20–40 m. Sương chỉ đo được trên sương mô phỏng vì nuScenes không có sương thật, và các lượt train này dùng mô hình sương gốc.

## 4. Dữ liệu chèn cho lớp hiếm

Nhóm chèn trâu bò (mô hình 3D) và trẻ em vào một bộ train "nghèo", rồi train detector nhỏ với 3 seed. Trên chính vật chèn (phép chẩn đoán), AP của trâu tăng từ 0 lên 0,92 và của trẻ em từ 0,03 lên 0,87. Trên 17 trẻ em thật, tỉ lệ bắt được tăng từ 45% lên 55% nhưng chưa đạt tiêu chí 3/3 seed. AP của lớp thường không tụt; đổi lại model báo nhầm khoảng 0,22 trâu và 0,37 trẻ em mỗi frame thật.

## 5. Chèn đồng bộ ảnh camera (P1–P2)

Một bản Studio riêng ghép vật chèn lên 6 ảnh camera, chỉ để xem và duyệt, chỉ cho cảnh ban ngày trời quang (chi tiết: `p1_p2/README.md`). Số vật chèn được bị giới hạn bởi kho ảnh donor: chạy thật với kho 136 mask chỉ chèn được 0–2 trên 6 xe yêu cầu.

## 6. Giới hạn và việc tiếp theo

- **Chưa có giờ công người:** scene/giờ hiện là giờ máy. Cần một lượt duyệt có bấm giờ (`tools.py score`).
- **Ô tô chèn 20–50 m:** tỉ lệ tìm ra 0,81, dưới KPI 0,9, do bối cảnh scene đích.
- **Vật chèn dồn về gần:** 96% trong 30 m.
- **Không có bản đồ:** tỉ lệ hợp lệ là tự chấm (cận trên 95%). Bộ VF chỉ có 24 scene.
- **Mưa:** một ngày mưa duy nhất, không có cường độ đo được.
- **Sương:** số điểm trên vật ở gần còn lạc quan và tầm nhìn không kiểm được theo mét; muốn kiểm cần dữ liệu có đo tầm nhìn (buồng sương DENSE).
- **Giấy phép:** dữ liệu nuScenes và mọi thứ dẫn xuất từ nó theo CC BY-NC-SA 4.0. Dữ liệu STF theo giấy phép học thuật, không có trong repo.
