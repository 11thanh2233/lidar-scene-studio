# Báo cáo kiểm chứng mô hình mưa LiDAR

*Cập nhật 09/12/2026 (thêm mục 4.2b: so với nhiễu Gauss) · Code: nhánh `khai/rain-clutter-calib`, đã gộp vào `main` (PR #1)*

## 0. Tóm tắt

**Câu hỏi:** mưa giả mà công cụ tạo ra trên point cloud nuScenes có giống mưa thật không? Và bộ tham số đang dùng có phải là bộ nên chốt không?

**Trả lời ngắn:**

1. **Ở mức điểm** (phân bố điểm, intensity, nhiễu gần xe), mưa giả 25 mm/h giống mưa thật Boston **hơn trời khô 2,2–3,2 lần**. Kết quả này đúng trên cả tập dùng để chọn tham số lẫn tập kiểm tra. Bộ tham số mới tốt hơn bộ cũ trên cả hai tập.
   **Nhiễu ngẫu nhiên thì không làm được điều này:** nhiễu Gauss theo câu chữ đề bài (bỏ đều p% điểm + nhiễu vị trí) chỉ giảm khoảng cách 1%, nhiễu ngẫu nhiên cùng số điểm bớt/thêm như mưa giả giảm 3%, còn mưa giả giảm 55% (val: 2,78 → 2,76 / 2,70 / 1,26; mục 4.2b).
2. **Ở mức detector** (mAP của CenterPoint và PointPillars đã train sẵn), mức tụt do mưa giả **nằm trong khoảng tin cậy 95% của mức tụt do mưa thật**. Điều này đúng trên toàn bộ 24 scene mưa ban ngày của tập val nuScenes, trong đó 12 scene chưa từng được nhìn đến trong lúc làm mô hình.
3. **Mỗi thành phần đều có lý do tồn tại.** Đường ướt quyết định mức điểm và mức tụt của CenterPoint. Giọt mưa gần xe quyết định mức tụt của PointPillars. Suy hao trong không khí nhỏ, đúng như vật lý ở bước sóng 905 nm.
4. **Không có dữ liệu nào trong nuScenes bác bỏ mô hình.** Mưa đêm ở Singapore quá nhẹ, không phân biệt được với trời khô, nên không dùng được để kiểm chứng thêm.

**Mức độ chắc chắn:** bằng chứng mạnh nhất nằm ở mức điểm. Phép thử mức detector là **điều kiện cần nhưng yếu**: khoảng tin cậy của mưa thật rộng tới 25–37 điểm %, nên ngay cả cấu hình gần như không mưa cũng lọt vào khoảng đó (xem mục 6). Vì vậy báo cáo dùng **cả hai mức**, chứ không dựa vào riêng KPI mAP.

**Quyết định:** chốt bộ tham số ở mục 2, không sửa thêm.

---

## 1. Tiêu chí đặt ra trước khi chạy

Hai tiêu chí sau được ghi trong detail plan ngày 02/12, trước mọi lần hiệu chỉnh:

| Mức | Tiêu chí | Ý nghĩa |
|---|---|---|
| Dữ liệu (E3) | Khoảng cách giả–thật nhỏ hơn rõ so với khoảng cách khô–thật, và so với nhiễu Gauss | Mưa giả phải làm point cloud trông giống mưa thật hơn so với để nguyên, và hơn việc chỉ thêm nhiễu ngẫu nhiên |
| Detector (E1 + E2) | Δ giả nằm trong khoảng tin cậy 95% của Δ thật | Mưa giả làm detector kém đi ở mức không phân biệt được với mưa thật |

Ở đây Δ là % mAP bị tụt so với trời khô.

Có ba nguyên tắc để tránh "tự chấm bài mình":
- Tham số chỉ được chọn trên **scene train**, sau đó mới kiểm tra trên **scene val**.
- Detector là **checkpoint có sẵn** của mmdetection3d, không train lại. Chúng chỉ đóng vai thước đo.
- Bước kiểm chứng cuối (mục 5) dùng **12 scene mưa ở blob 09** mà chưa bước nào trước đó chạm tới.

---

## 2. Mô hình mưa đã chốt

Ký hiệu: R là cường độ mưa (mm/h), r là khoảng cách tới cảm biến.

| Thành phần | Công thức / giá trị | Ở 25 mm/h | Nguồn gốc |
|---|---|---|---|
| Suy hao trong không khí | α = 3,8·10⁻⁴ · R^0,6 (m⁻¹); công suất giảm theo e^(−2αr) | α ≈ 2,6·10⁻³ m⁻¹ | Lý thuyết Mie trên phân bố hạt Marshall–Palmer (LISA, 2021). Giữ nguyên code lead |
| Mặt đường ướt | wet = 1 − exp(−R / 4). Điểm mặt đất mất dần theo khoảng cách (phản xạ gương), điểm còn lại tối đi | wet = 1,00 (2 mm/h: 0,39; 5: 0,71; 10: 0,92) | Mức wet = 1 khớp 56 scene mưa thật Boston (`calib_rain.py` của lead). Hằng số 4 mm/h lấy theo lý thuyết màng nước phủ kín mặt đường rất nhanh (Gallaway 1979), **không khớp từ dữ liệu** |
| Giọt mưa gần xe (clutter) | 4,8 · R điểm, khoảng cách 1,5–4 m, intensity thấp | 120 điểm / frame | Hiệu chỉnh 200 cấu hình, chọn trên train (mục 3). Bản cũ là 3 · R điểm trong 1,5–8 m |
| `RHO_MIN`, rung khoảng cách, spray | Giữ nguyên của lead | — | Hiệu chỉnh không tìm được giá trị tốt hơn |

Code (nhánh `khai/rain-clutter-calib`, đã gộp vào `main`) gồm 5 file: `weather.py`, `web/py/weather.py`, `web/app.js`, `app.html`, `calib_rain.py`. Trên giao diện web, kéo thanh mm/h thì độ ướt tự cập nhật theo công thức trên, nhưng vẫn chỉnh tay được.

---

## 3. Phương pháp

### 3.1 Dữ liệu (nuScenes trainval, LiDAR 32 tia)

- Quét đủ 10 blob trainval (file `data/06_blob_table.csv`).
- **Mưa ban ngày chỉ có ở Boston**, trong cùng một ngày 18/09/2018. Chúng nằm ở blob 05 (37 scene), 06 (56), 08 (34) và 09 (22).
- **Tập val có đúng 24 scene mưa ban ngày**, 12 scene ở blob 06 và 12 scene ở blob 09.
- Mưa ở Singapore gồm 16 scene, đều là mưa **đêm**, cùng tối 21/11/2018 ở khu holland village (blob 10).
- Nhóm khô dùng để so sánh là các scene khô ban ngày **cùng khu vực** (boston-seaport) hoặc khô ban đêm cùng khu vực (Singapore).

### 3.2 Thước đo mức điểm: tổng 6 khoảng cách giả–thật

Mỗi khoảng cách so sánh hai nhóm frame (mưa giả và mưa thật). Giá trị càng nhỏ thì càng giống.

| Thành phần | Đo gì | Cách tính |
|---|---|---|
| all | Số điểm không thuộc mặt đất theo khoảng cách (2,5–70 m) | trung bình \|log tỉ lệ\| theo bin |
| ground | Số điểm mặt đất theo khoảng cách | trung bình \|log tỉ lệ\| |
| box | Trung vị số điểm trên mỗi hộp, theo lớp × khoảng cách | trung bình \|log tỉ lệ\| |
| int_g | Phân bố intensity mặt đất ở 5–30 m | Wasserstein / IQR của mưa thật |
| int_o | Phân bố intensity điểm trên vật | Wasserstein / IQR |
| clutter | Số điểm lạ ở 2,5–6 m, cao hơn mặt đất, ngoài hộp | \|log tỉ lệ\| |

Mốc so sánh là cùng phép đo giữa **khô thật và mưa thật** (dòng "không mưa").

### 3.3 Thước đo mức detector

- **Detector:** CenterPoint (voxel 0,1, 10 sweep) và PointPillars (FPN), checkpoint có sẵn được train trên split train. Vì vậy mAP chỉ được tính trên scene val.
- **Áp mưa:** áp lên **mọi sweep** (11 lần quét mỗi keyframe), mỗi sweep dùng seed riêng.
- **mAP6:** trung bình AP của 6 lớp đủ mẫu ở cả nhóm mưa lẫn nhóm khô (car, truck, trailer, barrier, traffic_cone, pedestrian). Các lớp có vài chục hộp, như bus và bicycle chỉ có khoảng 33–35 hộp trong nhóm mưa, làm AP dao động rất mạnh nên bị loại.
- **Bootstrap theo scene, 2000 lần:**
  - Mỗi lần, bốc lại có hoàn lại các scene mưa và các scene khô.
  - Δ thật = 1 − mAP6(mưa thật) / mAP6(khô).
  - Δ giả = 1 − mAP6(mưa giả) / mAP6(khô), tính **trên cùng các scene khô của lần bốc đó**.
  - Hiệu số = Δ thật − Δ giả. Khoảng tin cậy lấy theo phân vị 2,5–97,5%.
- **Kiểm tra tính đúng của code:**
  - Để chạy nhanh, kết quả ghép dự đoán với hộp thật được tính trước cho từng sample. Cách này đúng vì thứ tự ghép tham lam của nuScenes trong một sample chỉ phụ thuộc điểm tin cậy của các dự đoán trong sample đó.
  - Mỗi lần chạy đều tự so với bộ chấm gốc của devkit. AP lớp car khớp đến 4 chữ số: CenterPoint 0,8316 và PointPillars 0,7839 ở blob 06; 0,8499 và 0,8055 ở toàn val.

---

## 4. Kết quả trên blob 06 (chọn tham số và chứng minh từng thành phần)

### 4.1 Hiệu chỉnh: chọn trên train, kiểm tra trên val

Thử ngẫu nhiên 200 cấu hình gồm hệ số suy hao (×1–26), `RHO_MIN`, độ ướt, độ tối của vật, số điểm và tầm xa của giọt mưa. Dữ liệu chọn là 600 frame mưa và 200 frame khô của scene train; dữ liệu kiểm tra là 483 frame mưa và 200 frame khô của scene val (`data/00_calib_200cfg_blob06.md`).

| Cấu hình | Train (chọn) | Val (kiểm tra) |
|---|---|---|
| Không mưa (khô so với mưa thật) | 2,85 | 2,78 |
| Mặc định cũ của lead | 0,93 | 1,28 |
| **Chốt: giọt mưa 120 điểm trong 1,5–4 m** | **0,90** | **1,25** |

- Mưa giả giảm khoảng cách tới mưa thật **3,2 lần trên train và 2,2 lần trên val**. Kết quả trên val không bị đảo chiều nên không phải khớp quá đà.
- Trong 200 cấu hình chỉ có 1 cấu hình tốt hơn bản cũ. Những thay đổi lớn đều làm **kém** đi: tăng suy hao kiểu Goodin (×26) hay làm tối vật 35%.

### 4.2 Ablation mức điểm: tắt từng thành phần (`data/01_ablation_points_blob06.csv`)

| Cấu hình (25 mm/h) | Train | Val |
|---|---|---|
| Không mưa | 2,85 | 2,78 |
| **Đầy đủ** | **0,90** | **1,25** |
| Bỏ đường ướt | 2,71 | 2,68 |
| Bỏ giọt mưa | 0,96 | 1,29 |
| Bỏ suy hao α | 0,87 | 1,23 |
| Chỉ đường ướt | 0,93 | 1,27 |
| Chỉ giọt mưa | 2,80 | 2,76 |
| Chỉ α | 2,77 | 2,71 |

- **Đường ướt là thành phần chính.** Bỏ nó đi thì mưa giả gần như trùng với trời khô (2,71 so với 2,85).
- **Giọt mưa có đóng góp nhỏ nhưng nhất quán**, ở cả train lẫn val.
- **α gần như không có tác dụng.** Bỏ α còn khớp nhỉnh hơn 0,02–0,03. Thành phần này vẫn được giữ vì có cơ sở vật lý và vì ảnh hưởng nhỏ chính là điều vật lý dự đoán cho laser 905 nm. Báo cáo ghi rõ điểm này.

### 4.2b So với nhiễu ngẫu nhiên (`data/09_e3_gaussian_blob06.csv`)

Phép so ở 4.1–4.2 chỉ cho thấy mưa giả hơn **không mưa**. Câu hỏi khó hơn: mưa giả có hơn **nhiễu ngẫu nhiên** không? Nếu chỉ cần làm bẩn point cloud là khoảng cách đã giảm thì mô hình vật lý không có giá trị riêng. Detail plan cũng hứa bảng E3 "so với nhiễu Gauss". Nhiễu Gauss chính là cách đề bài mô tả mưa (model `naive` trong `weather.py`).

Cùng thước đo, cùng 200 frame khô / 600 (train) và 483 (val) frame mưa, cùng seed với 4.1–4.2. Có hai đối thủ:
- **Nhiễu Gauss theo đề:** bỏ đều ngẫu nhiên p số điểm và cộng nhiễu vị trí N(0; 2 cm). p được chọn trên **train** trong lưới 0,02–0,5, như cách mưa giả được hiệu chỉnh trên train.
- **Nhiễu ngẫu nhiên cùng ngân sách:** mỗi frame bỏ **đúng số điểm** mà mưa giả bỏ (trung bình 1931 điểm/frame ở val), nhưng bỏ đều. Thêm **đúng số điểm** mưa giả thêm (120), đặt đều ở 1,5–40 m trên hướng tia thật. Cách làm giống nhánh đối chứng N trong [báo cáo train](../train-weather/BAO_CAO_TRAIN_THOI_TIET.md).

| Cấu hình (so với mưa thật) | Train | Val | Val so với không mưa |
|---|---|---|---|
| Không mưa | 2,85 | 2,78 | — |
| Nhiễu Gauss theo đề, p = 0,05 (chọn trên train) | 2,81 | 2,76 | −0,8% |
| Nhiễu Gauss, p tốt nhất nếu chọn trên val (p = 0,1; không công bằng, chỉ để tham khảo) | 2,84 | 2,73 | −1,9% |
| Nhiễu ngẫu nhiên cùng ngân sách | 2,80 | 2,70 | −3,0% |
| **Mưa giả (mô hình đã chốt)** | **0,85** | **1,26** | **−54,6%** |

Theo từng thành phần trên val (nhỏ hơn = giống mưa thật hơn):

| Thành phần | Không mưa | Gauss p = 0,05 | Ngẫu nhiên cùng ngân sách | Mưa giả |
|---|---|---|---|---|
| all (số điểm theo khoảng cách) | 0,188 | 0,189 | 0,184 | 0,190 |
| ground (số điểm mặt đất) | 0,491 | 0,459 | 0,450 | **0,113** |
| box (điểm trên mỗi vật) | 0,359 | 0,342 | 0,334 | 0,351 |
| int_g (Wasserstein, intensity mặt đất) | 2,980 | 2,993 | 2,931 | **0,740** |
| int_o (Wasserstein, intensity trên vật) | 0,134 | 0,137 | 0,133 | 0,180 |
| clutter (điểm lạ gần xe) | 0,374 | 0,409 | 0,399 | **0,296** |

- **Nhiễu ngẫu nhiên gần như không làm point cloud giống mưa thật hơn**, kể cả khi được cho đúng số điểm bớt/thêm như mưa giả. Lý do: mưa thật làm **mặt đường ướt**, nên mặt đường mất điểm và intensity mặt đất giảm mạnh. Bỏ điểm đều ngẫu nhiên không tạo ra được hiệu ứng có cấu trúc này (int_g 2,93–2,99 so với 0,74 của mưa giả).
- Mưa giả cũng là cách duy nhất làm **điểm lạ gần xe** giống mưa thật hơn (0,30). Nhiễu Gauss còn làm thành phần này kém đi (0,41).
- **Điểm yếu nhỏ:** int_o (intensity trên vật) của mưa giả kém hơn không mưa (0,18 so với 0,13). Đây là thành phần có trọng số 0,5 và giá trị nhỏ. Ở 4.1, thêm "làm tối vật" cũng không cải thiện (xem `data/00_…`).
- **Tái lập:** lần chạy này cho không mưa đúng bằng 2,782 như 04/12. Mưa giả ra 1,262 so với 1,255 trước đây (lệch 0,6%). Khả năng cao là do khác phiên bản numpy (1.26 so với 2.x) khi làm tròn float32 trong phần suy hao, nhưng chưa kiểm tra trực tiếp. Mọi cấu hình trong bảng trên chạy cùng một môi trường nên so sánh với nhau vẫn công bằng.

### 4.3 Ablation mức detector, 25 mm/h, trên 14 scene khô (`data/02_map_ablation_mmh_blob06.csv`)

| % mAP tụt | Đầy đủ | Bỏ đường ướt | Bỏ giọt mưa | Bỏ α | Chỉ α |
|---|---|---|---|---|---|
| CenterPoint | 4,9 | **0,5** | 4,6 | 5,3 | 1,1 |
| PointPillars | 3,1 | 3,1 | **−0,1** | 3,0 | 0,1 |

**Hai detector nhạy với hai hiệu ứng khác nhau.** CenterPoint tụt gần như hoàn toàn do đường ướt, còn PointPillars tụt gần như hoàn toàn do giọt mưa gần xe. Một mô hình chỉ có một trong hai thành phần sẽ đánh giá sai một trong hai detector. Đây là lý do giữ cả hai.

### 4.4 Đường cong theo cường độ mưa (% mAP tụt, 14 scene khô)

| mm/h | 5 | 10 | 25 | 50 | 100 | 150 |
|---|---|---|---|---|---|---|
| CenterPoint | 2,6 | 3,1 | 4,9 | 6,0 | 7,4 | 9,2 |
| PointPillars | 0,9 | 1,9 | 3,1 | 4,0 | 4,7 | 4,9 |

Mức tụt tăng đơn điệu theo mm/h, không có điểm bất thường. Trước khi sửa, các mức 10, 25 và 50 mm/h cho mức tụt gần như nhau.

### 4.5 Bootstrap trên 12 scene mưa của blob 06 (`data/03_bootstrap_blob06_12scene.csv`)

| % mAP6 tụt [CI 95%] | CenterPoint | PointPillars |
|---|---|---|
| Mưa thật | 5,0 [−10,7; 19,3] | 18,3 [−7,1; 37,8] |
| Mưa giả 25 mm/h | 2,4 [−1,8; 5,5] | 3,4 [1,1; 5,6] |
| Hiệu số thật − giả | 2,6 [−12,7; 17,2], P(≤ 0) = 0,31 | 14,9 [−10,7; 35,3], P(≤ 0) = 0,10 |

---

## 5. Kiểm chứng trên toàn bộ 24 scene mưa của val (dữ liệu mới)

Dùng 24 scene mưa và 30 scene khô ban ngày, tổng 2170 keyframe (`data/04_…`, `data/05_…`). 12 scene ở blob 09 chưa từng được dùng ở bất kỳ bước nào trước đó. Tham số giữ nguyên, **không hiệu chỉnh lại**.

| | CenterPoint | PointPillars |
|---|---|---|
| mAP6 mưa thật / khô | 0,664 / 0,637 | 0,457 / 0,505 |
| Δ thật [CI 95%] | −4,3% [−17,1; 8,1] | 9,5% [−8,7; 28,0] |
| Δ giả 25 mm/h [CI 95%] | 0,8% [−1,6; 4,0] | 3,2% [1,4; 5,0] |
| Hiệu số thật − giả [CI 95%] | −5,2 [−17,9; 7,2] | 6,3 [−12,3; 25,1] |
| P(hiệu số ≤ 0) | 0,74 | 0,19 |

- mAP đầy đủ 10 lớp trên 30 scene khô: CenterPoint 0,5506 → 0,5309 (−3,6%), PointPillars 0,3663 → 0,3570 (−2,5%). Mưa giả giữ lại 96,0% số điểm.
- **Tiêu chí detector đạt với cả hai model.** So với 12 scene, khoảng tin cậy của Δ thật hẹp lại: CenterPoint từ 30 xuống 25 điểm %, PointPillars từ 45 xuống 37. Khoảng chênh của PointPillars giảm từ 14,9 xuống 6,3 điểm %.
- Với CenterPoint, cảnh mưa thật còn cho điểm **cao** hơn cảnh khô. Lý do là Δ thật so sánh **các đoạn đường khác nhau**, nên độ khó của từng cảnh lẫn vào kết quả. Ngược lại, Δ giả được đo trên **đúng các frame khô đó**, nên là phép so sánh sạch hơn.

---

## 6. Phép thử mức detector mạnh đến đâu (tự phản biện)

Bootstrap trên 12 scene cho thấy **mọi cấu hình đều lọt** vào khoảng tin cậy của Δ thật (`data/03_…`):

| Cấu hình | Hiệu số CenterPoint [CI 95%] | Hiệu số PointPillars [CI 95%] |
|---|---|---|
| Đầy đủ | 2,6 [−12,7; 17,2] | 14,9 [−10,7; 35,3] |
| Bỏ đường ướt | 5,0 [−10,4; 19,0] | 14,9 [−10,7; 35,1] |
| Chỉ α (gần như không mưa) | 5,3 [−10,0; 19,4] | 18,3 [−7,1; 37,8] |

Như vậy, **riêng KPI mAP không phân biệt được mô hình tốt với mô hình gần như không làm gì**, vì dữ liệu mưa thật quá ít và các cảnh quá khác nhau.

Cách đọc đúng như sau:
- KPI mAP là **điều kiện cần**: mưa giả không làm detector kém đi quá mức mưa thật, và cũng không thể bác bỏ nó.
- **Bằng chứng phân biệt** được các mô hình nằm ở mức điểm (mục 4.1–4.2). Ở mức này, "không mưa" cho 2,78 còn "đầy đủ" cho 1,25 trên val, và mỗi thành phần đều thay đổi kết quả theo đúng chiều dự đoán.
- Hai mức bổ sung cho nhau. Mức điểm cho biết **point cloud giống thật**. Mức detector cho biết **tác động lên mô hình nằm trong vùng hợp lý** và **ai nhạy với gì** (mục 4.3).

---

## 7. Singapore: kiểm chứng ngoài thành phố (`data/07_…`, `data/08_…`)

- **Dữ liệu:** 16 scene mưa đêm (642 keyframe) và 40 scene khô đêm cùng khu vực. LiDAR tự phát tia nên ánh sáng ngày hay đêm không làm đổi cách đo.
- **Thiết kế:** chia 16 scene mưa theo scene thành nửa A (dùng để chọn) và nửa B (dùng để kiểm tra). Đo thêm mức nhiễu nền.

| Khoảng cách tới mưa thật | Nửa A | Nửa B |
|---|---|---|
| Nhiễu: khô nửa 1 so với khô nửa 2 | 0,58 | — |
| Nhiễu: mưa A so với mưa B | 0,76 | — |
| **Không thêm mưa** | **0,59** | 1,14 |
| Mưa giả 0,5 / 1 / 2 mm/h | 0,68 / 0,76 / 0,93 | 1,06 / 1,04 / 1,12 |
| Mưa giả 5 / 10 / 25 mm/h | 1,29 / 1,59 / 1,72 | 1,57 / 1,98 / 2,15 |

- Nửa A: "không mưa" đã nằm ngay ở mức nhiễu. **Trận mưa này gần như không làm thay đổi point cloud.**
- Nửa B: mức 0,5–1 mm/h gần mưa thật hơn "không mưa" khoảng 0,1, nhưng chênh lệch này nhỏ hơn nhiều so với mức nhiễu (0,6–0,8), nên không có ý nghĩa.
- Lưới 48 tổ hợp độ ướt × số giọt mưa: thêm giọt mưa luôn làm xa hơn; độ ướt từ 0,5 trở lên xa hơn "không mưa" ở cả hai nửa.
- **Kết luận:**
  - Nhãn "rain" của nuScenes gộp nhiều cường độ mưa khác nhau. Mưa Boston tương ứng khoảng 25 mm/h trong app, còn mưa đêm Singapore tương ứng khoảng 1–2 mm/h trở xuống.
  - Hành vi của mô hình nhất quán: mưa nhẹ thì thay đổi nhỏ. Không có tín hiệu nào cho thấy cần sửa đường cong độ ướt.
  - Tuy vậy, **Singapore không kiểm chứng được mưa vừa hay mưa to**, vì tín hiệu mưa ở đây nhỏ hơn mức nhiễu.

---

## 8. Chuỗi lập luận

1. Tham số được chọn trên scene train. Trên scene val, bộ tham số vẫn giữ ưu thế với mức giảm khoảng cách 2,2 lần, nên **không phải khớp quá đà** (4.1). Nhiễu Gauss theo đề và nhiễu ngẫu nhiên cùng ngân sách chỉ giảm 1–3%, nên mức giảm này đến từ **cấu trúc vật lý** của mô hình, không phải từ việc làm bẩn point cloud (4.2b).
2. Mỗi thành phần đều được kiểm bằng cách tắt riêng nó. Đường ướt và giọt mưa đều cần thiết; α nhỏ nhưng đúng vật lý (4.2, 4.3).
3. Hai detector nhạy với hai thành phần khác nhau, nên việc có cả hai thành phần **mô phỏng được tác động lên nhiều loại kiến trúc** (4.3).
4. Mức tụt tăng đơn điệu theo mm/h, nên thanh mm/h có ý nghĩa (4.4).
5. Trên toàn bộ dữ liệu mưa ban ngày của val, gồm cả phần chưa dùng, mức tụt do mưa giả nằm trong khoảng tin cậy của mưa thật (5).
6. Giới hạn của phép thử detector được nêu rõ (6), và kết quả trung tính ở Singapore cũng được báo đủ (7).
7. Code đánh giá tự kiểm tra với devkit chính thức ở mỗi lần chạy (3.3).

Từ 1–7, có thể kết luận: **bộ tham số ở mục 2 là bộ tốt nhất mà dữ liệu nuScenes cho phép kiểm chứng.** Không có kết quả nào trong nuScenes cho thấy cần sửa bộ tham số này.

---

## 9. Hạn chế: những gì CHƯA được chứng minh

1. **Thang mm/h là quy ước.** nuScenes không ghi lượng mưa, nên "mưa Boston ≈ 25 mm/h" là quy ước. Hằng số độ ướt 4 mm/h cũng lấy theo lý thuyết. Hướng khắc phục là kiểm chứng (không hiệu chỉnh lại) bằng dữ liệu có đo lượng mưa, như buồng mưa DENSE / Seeing Through Fog hoặc RADIATE.
2. **Một trận mưa ban ngày duy nhất**: Boston, 18/09/2018. Singapore chỉ có một tối mưa rất nhẹ. Mô hình chưa được kiểm ở nơi khác hay ở các cường độ khác.
3. **"Không phát hiện khác biệt" không đồng nghĩa với "chứng minh giống hệt".** Khoảng tin cậy vẫn rộng 25–37 điểm %, và mục 6 cho thấy phép thử detector có độ nhạy thấp.
4. **Khoảng chênh của PointPillars**: mưa thật làm tụt 9,5%, mưa giả 3,2%, với p = 0,19. Chênh lệch này chưa có ý nghĩa thống kê nhưng là dấu hiệu cần theo dõi. Bụi nước sau xe (spray) có thể là phần còn thiếu.
5. Mỗi điều kiện chỉ chạy **1 seed** mô phỏng.
6. Chỉ áp dụng cho LiDAR 32 tia của nuScenes. **Không dùng tham số này cho cảm biến khác** khi chưa hiệu chỉnh lại.

---

## 10. Tái lập

| Bước | Kaggle notebook | Phần cứng / thời gian | Kết quả |
|---|---|---|---|
| Hiệu chỉnh 200 cấu hình (03/12) | notebookac4806cd06 | GPU T4 | `data/00_calib_200cfg_blob06.md` |
| Ablation, đường cong mm/h, bootstrap 12 scene (04/12) | notebook369a26a3ff | GPU T4, 4,7 giờ | `data/01–03` |
| Toàn bộ 24 scene val (07/12) | notebook762823817f | GPU T4 ×2, 3 giờ 23 phút | `data/04–06` |
| Singapore 25 mm/h (07/12) | notebookc6b968aa8b | CPU, 41 phút | `data/07` |
| Singapore: quét mm/h và lưới (07/12) | notebook9613b71128 | CPU, 24 phút | `data/08` |
| E3: so với nhiễu Gauss và nhiễu cùng ngân sách (09/12) | notebook9n3-08c-e3-gaussian-kaggle2f2c0d23b | CPU, 20 phút | `data/09` |

- Notebook và script nằm trong thư mục project của nhóm (`colab/`, `results/*/scripts/`). Script của mục 4.2b nằm trong `scripts/` cạnh báo cáo này: `e3_gaussian.py` (dùng `rain_calib.py`, `ablate_points.py`). `build_notebook_e3.py` dựng notebook Kaggle khi chạy trong thư mục có `weather.py`, `core.py` của nhánh và các script trên.
- Dữ liệu nuScenes được tải trực tiếp từ CDN chính thức, và chỉ lấy những file cần dùng.
- Mọi bước dùng seed cố định (`numpy.random.default_rng(0)` cho việc chọn frame và bootstrap). Seed mô phỏng mưa được tính từ đường dẫn file.
