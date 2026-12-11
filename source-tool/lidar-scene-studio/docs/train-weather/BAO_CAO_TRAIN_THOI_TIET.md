# Báo cáo train detector LiDAR với mưa + sương mô phỏng

*Cập nhật 09/12/2026 · Code mô phỏng: nhánh `khai/rain-clutter-calib` @ `f3609eb`, đã gộp vào `main` (mưa đã hiệu chỉnh, sương theo LiDAR_fog_sim)*

Báo cáo này nối tiếp [báo cáo kiểm chứng mô hình mưa](../rain-validation/BAO_CAO_CHUNG_MINH_MUA.md). Báo cáo đó chứng minh mưa giả **giống** mưa thật. Báo cáo này trả lời câu hỏi tiếp theo: **train thêm bằng dữ liệu mưa/sương do tool của nhóm sinh ra có làm detector tốt hơn khi gặp mưa thật không?**

## 0. Tóm tắt

| | Trước (A: chỉ train dữ liệu khô) | Sau (W: thêm mưa/sương của nhóm) | Cải thiện | Ý nghĩa thống kê |
|---|---|---|---|---|
| **Mưa thật, mAP4** | 0.475 | **0.489** | **+0.014 (+2.9%)** | p = 0.021, cả 3 seed |
| Mưa thật, mAP3 (car/truck/ped) | 0.602 | 0.614 | +0.012 (+1.9%) | p = 0.005, cả 3 seed |
| Mưa thật, pedestrian | 0.594 | 0.610 | +0.017 (+2.8%) | p = 0.003 |
| Mưa thật, car | 0.838 | 0.848 | +0.009 (+1.1%) | p = 0.007 |
| Mưa thật, truck | 0.375 | 0.384 | +0.009 (+2.4%) | p = 0.025 |
| Mưa thật, cyclist | 0.094 | 0.114 | +0.020 (+20.7%) | p = 0.069 (lớp ít mẫu) |
| Trời khô, mAP4 | 0.612 | 0.610 | −0.002 (−0.3%) | p = 0.52, **không giảm có ý nghĩa** |
| Mưa to 50 mm/h (mô phỏng), mAP4 | 0.593 | 0.607 | +0.015 (+2.5%) | p = 0.035 |
| Sương dày, tầm nhìn 30 m (mô phỏng), mAP4 | 0.602 | 0.637 | +0.035 (+5.7%) | p = 0.001 |

**Mức tụt khi trời mưa giảm 11%.** Từ khô sang mưa thật, model A mất 0.136 mAP4 (−22.3%), còn model W mất 0.121 (−19.8%).

**Đối chứng nhiễu ngẫu nhiên (N)** thêm/bớt **cùng số điểm** như W nhưng không theo vật lý. Kết quả:
- Trên mưa thật, N đã lấy được phần lớn mức tăng (+0.011 mAP4).
- Mô phỏng vật lý thêm +0.003 (mAP3 cả 3 seed đều dương, p = 0.067).
- W hơn N **rõ ở xa**: 20–30 m có p = 0.046, 30–40 m có p = 0.035.
- W hơn N **khi thời tiết nặng**: sương 30 m +0.026 (p = 0.004), mưa 50 mm/h mAP3 +0.009 (p = 0.024).
- **N làm tụt điểm trời khô** (−0.004, p = 0.020), còn W thì không.

**Kết luận:** dữ liệu mưa/sương do tool của nhóm sinh ra làm detector bền hơn trên mưa thật mà không mất hiệu năng trời khô. Phần vật lý của mô phỏng tạo khác biệt ở khoảng cách xa và thời tiết nặng, đúng vùng mà mưa/sương làm suy hao tín hiệu LiDAR mạnh nhất.

---

## 1. Thiết lập thí nghiệm

### 1.1 Dữ liệu
- **Nguồn:** nuScenes trainval, blob 01–06, **chỉ scene Boston**: 12318 keyframe, 307 scene.
- Scene có chữ "rain" trong mô tả là **mưa thật**, còn lại là khô.

| Tập | Scene | Frame | Dùng để |
|---|---|---|---|
| train | 160 khô | 6389 | train (A, W, N đều dùng cùng frame nền) |
| test_real | 54 khô | 2158 | đo trời khô |
| test_rain_real | 93 mưa thật | 3771 | **đo chính: mưa thật, không bao giờ dùng để train** |
| test_rain_syn / test_fog_syn | = test_real phủ mưa 25 mm/h / sương 50 m | 2158 | đo trên mô phỏng |
| test_rain_10 / test_rain_50 | = test_real phủ mưa 10 / 50 mm/h | 2158 | đường cong cường độ |
| test_fog_150 / 100 / 30 | = test_real phủ sương tầm nhìn 150 / 100 / 30 m | 2158 | đường cong cường độ |

### 1.2 Model và cách train
- **Model:** `pillarnet.py`, kiểu PointPillars: lưới BEV 200×200 (0.4 m, ±40 m) và head CenterPoint. Train từ đầu, 20000 bước, batch 4.
- **4 lớp đo:** car, truck, pedestrian, cyclist. AP theo khoảng cách tâm, ngưỡng 0.5/1/2/4 m như nuScenes.
- **mAP4** là trung bình 4 lớp. **mAP3** bỏ cyclist, vì cyclist trên mưa thật chỉ có AP khoảng 0.1 nên dao động lớn.

### 1.3 Ba nhánh, mỗi nhánh 3 seed

| Nhánh | Dữ liệu train |
|---|---|
| **A** (trước) | Chỉ dữ liệu khô thật |
| **W** (sau) | Như A, nhưng 50% frame được thay bằng bản mô phỏng **mưa 2–50 mm/h** hoặc **sương tầm nhìn 30–200 m** của tool |
| **N** (đối chứng) | Cùng frame, cùng rng với W. Trong vùng detector, xoá **cùng số điểm** đều ngẫu nhiên, thêm **cùng số điểm gần xe** rải đều 1.5–40 m, rung 2 cm. Trung bình mỗi frame bỏ 1068 điểm (3.2%) và thêm 304 điểm. |

Nhánh N trả lời câu hỏi "có phải chỉ cần làm bẩn point cloud là đủ?". Nếu W hơn N thì phần vật lý của mô phỏng có giá trị thật.

### 1.4 Luật kết luận
- **Luật chặt:** W chỉ được coi là "hơn" khi **cả 3 seed** đều hơn.
- **Thống kê bổ sung:** trung bình ± độ lệch chuẩn, khoảng tin cậy 95% (KTC) và kiểm định t ghép cặp theo seed (so W seed k với A seed k).
- Chỉ có 3 seed nên kiểm định có độ nhạy thấp. p < 0.05 là bằng chứng mạnh. p > 0.05 chỉ có nghĩa là **chưa đủ dữ liệu**, không có nghĩa là không có tác dụng.

---

## 2. Quá trình: 3 lượt train

| Lượt | Ngày | Dữ liệu | Bước | Nhánh | Chạy trên | Kết quả chính (mưa thật mAP4) |
|---|---|---|---|---|---|---|
| 1 | 07–08/12 | blob 06, 22 scene train (892 frame) | 12000 | A, W | Kaggle T4 | 0.286 → 0.294, chỉ 2/3 seed |
| 2 | 08/12 | blob 01–06 Boston, 160 scene train (6389 frame) | 20000 | A, W | Kaggle T4 | 0.475 → 0.489, **3/3 seed** |
| 3 | 08–09/12 | như lượt 2 | 20000 | + N, phân tích khoảng cách/cường độ | GPU RTX 3070 của lead | W vs N, xem mục 4–5 |

- **Lượt 1** cho thấy hướng đúng nhưng dữ liệu nhỏ quá: xe và người hơn cả 3 seed, nhưng xe tải dao động. Chi tiết ở [data/luot1_KET_QUA.md](data/luot1_KET_QUA.md).
- **Lượt 2** tăng dữ liệu 7 lần. Model mạnh hơn hẳn (mAP4 mưa thật 0.29 lên 0.48) và lợi ích của W rõ ở **cả 4 lớp, cả 3 seed**. Chi tiết ở [data/luot2_KET_QUA.md](data/luot2_KET_QUA.md).
- **Lượt 3** thêm đối chứng N và chấm lại 6 model của lượt 2 trên các tập mới. Điểm chấm lại khớp đúng số lượt 2 (A 0.475, W 0.489), chứng tỏ nạp đúng model và cách chấm ổn định.

---

## 3. Trước và sau khi train với dữ liệu của nhóm (A so với W)

![Mưa thật và trời khô](hinh/hinh1_mua_that.png)

| Tập | Chỉ số | A (trước) | W (sau) | W − A [KTC 95%] | % | p | Seed W hơn |
|---|---|---|---|---|---|---|---|
| **Mưa thật** | car | 0.838 ± 0.000 | 0.848 ± 0.001 | +0.009 [+0.006, +0.013] | +1.1% | 0.007 | 3/3 |
| | truck | 0.375 | 0.384 | +0.009 | +2.4% | 0.025 | 3/3 |
| | pedestrian | 0.594 ± 0.006 | 0.610 ± 0.005 | +0.017 [+0.013, +0.021] | +2.8% | 0.003 | 3/3 |
| | cyclist | 0.094 ± 0.014 | 0.114 ± 0.017 | +0.020 [−0.004, +0.043] | +20.7% | 0.069 | 3/3 |
| | mAP3 | 0.602 ± 0.005 | 0.614 ± 0.004 | +0.012 [+0.008, +0.015] | +1.9% | 0.005 | 3/3 |
| | **mAP4** | **0.475 ± 0.002** | **0.489 ± 0.001** | **+0.014 [+0.005, +0.022]** | **+2.9%** | **0.021** | **3/3** |
| **Trời khô** | car | 0.865 | 0.867 | +0.002 | +0.3% | 0.009 | 3/3 |
| | truck | 0.406 | 0.406 | 0.000 | −0.1% | 0.96 | 1/3 |
| | pedestrian | 0.766 | 0.766 | 0.000 | 0.0% | 1.00 | 1/3 |
| | cyclist | 0.410 | 0.400 | −0.010 | −2.4% | 0.43 | 1/3 |
| | mAP4 | 0.612 ± 0.003 | 0.610 ± 0.002 | −0.002 [−0.013, +0.009] | −0.3% | 0.52 | 1/3 |
| Mưa mô phỏng 25 mm/h | mAP4 | 0.597 | 0.608 | +0.011 | +1.9% | 0.048 | 3/3 |
| Sương mô phỏng 50 m | mAP4 | 0.609 | 0.622 | +0.013 | +2.2% | 0.024 | 3/3 |

Mỗi giá trị là trung bình 3 seed (± độ lệch chuẩn khi có ghi).

**Đọc kết quả:**
- Trên **mưa thật** (93 scene chưa từng dùng để train), W tốt hơn ở **cả 4 lớp, cả 3 seed**. mAP4 tăng +2.9% (p = 0.021).
- Cyclist tăng nhiều nhất về % (+20.7%) nhưng từ nền rất thấp (AP 0.09). Vì vậy báo cáo **dựa vào mAP3 và mAP4**, không dựa vào riêng cyclist.
- **Trời khô không bị ảnh hưởng.** −0.002 mAP4 nằm trong mức dao động giữa các seed (p = 0.52). Car còn tăng nhẹ ở cả 3 seed.
- **Khoảng cách khô–mưa được thu hẹp 11%.** A tụt 0.136 mAP4 khi gặp mưa (−22.3%), W chỉ tụt 0.121 (−19.8%).

---

## 4. Mô phỏng vật lý có hơn nhiễu ngẫu nhiên? (W so với N)

| Tập | Chỉ số | A | N | W | W − N | % | p | Seed W hơn N |
|---|---|---|---|---|---|---|---|---|
| Mưa thật | mAP4 | 0.475 | 0.486 | 0.489 | +0.003 | +0.6% | 0.53 | 2/3 |
| Mưa thật | mAP3 | 0.602 | 0.611 | 0.614 | +0.003 | +0.5% | 0.067 | **3/3** |
| Mưa thật | car | 0.838 | 0.842 | 0.848 | +0.006 | +0.7% | 0.078 | **3/3** |
| Trời khô | mAP4 | 0.612 | **0.607** | 0.610 | +0.002 | +0.4% | 0.50 | 2/3 |
| Trời khô | car | 0.865 | 0.865 | 0.867 | +0.002 | +0.3% | 0.007 | **3/3** |
| Mưa mô phỏng 25 mm/h | mAP3 | 0.666 | 0.669 | 0.678 | +0.009 | +1.3% | 0.029 | **3/3** |
| Mưa 50 mm/h | mAP3 | 0.664 | 0.668 | 0.677 | +0.009 | +1.3% | 0.024 | **3/3** |
| Sương 50 m | car | 0.858 | 0.867 | 0.881 | +0.014 | +1.7% | 0.005 | **3/3** |
| Sương 30 m | mAP4 | 0.602 | 0.610 | 0.637 | +0.026 | +4.3% | 0.004 | **3/3** |

Trên trời khô, N tụt so với A: N − A = −0.004 mAP4, p = 0.020, **cả 3 seed đều tụt**.

**Đọc kết quả (nói thẳng):**
- Trên mưa thật, **phần lớn mức tăng đến từ việc augment bằng cách xoá/thêm điểm nói chung.** N đạt +0.011, W đạt +0.014.
- Phần vật lý thêm khoảng +0.003. Mức này nhất quán ở mAP3 (3/3 seed) nhưng chưa có ý nghĩa thống kê ở mAP4, vì cyclist dao động.
- W có **hai lợi thế rõ** so với N:
  1. **Không làm hại trời khô.** N làm tụt có ý nghĩa, W thì không.
  2. **Hơn hẳn ở xa và khi thời tiết nặng** (mục 5).

---

## 5. Phân tích theo khoảng cách và cường độ

### 5.1 Theo khoảng cách (mưa thật, mAP4)

![Theo khoảng cách](hinh/hinh2_khoang_cach.png)

| Khoảng | A | N | W | W − A | W − N | p (W − N) |
|---|---|---|---|---|---|---|
| 0–20 m | 0.578 | 0.589 | 0.591 | +0.013 | +0.002 | 0.72 |
| 20–30 m | 0.398 | 0.405 | 0.410 | +0.012 | **+0.005** | **0.046** |
| 30–40 m | 0.245 | 0.247 | 0.254 | +0.010 | **+0.008** | **0.035** |

Gần xe, nhiễu ngẫu nhiên đã đủ để model quen với point cloud "bẩn". Ở **xa**, chỉ mô phỏng vật lý mới giúp thêm. Lý do: mưa làm tín hiệu suy hao theo quãng đường, nên vật ở xa mất điểm nhiều nhất. Mô phỏng vật lý dạy model đúng kiểu mất điểm đó, còn nhiễu đều thì không.

### 5.2 Theo cường độ (mAP4, tăng so với A)

![Theo cường độ](hinh/hinh3_cuong_do.png)

| Mưa (mm/h) | A | N | W | W − A | W − N |
|---|---|---|---|---|---|
| 0 (khô) | 0.612 | 0.607 | 0.610 | −0.002 | +0.002 |
| 10 | 0.601 | 0.603 | 0.609 | +0.008 | +0.006 (3/3) |
| 25 | 0.597 | 0.601 | 0.608 | +0.011 | +0.007 (3/3) |
| 50 | 0.593 | 0.598 | 0.607 | **+0.015** | +0.010 (3/3) |

| Sương (tầm nhìn) | A | N | W | W − A | W − N |
|---|---|---|---|---|---|
| 150 m | 0.611 | 0.607 | 0.609 | −0.002 | +0.002 |
| 100 m | 0.610 | 0.608 | 0.611 | +0.001 | +0.003 |
| 50 m | 0.609 | 0.611 | 0.622 | +0.013 | +0.011 (3/3) |
| 30 m | 0.602 | 0.610 | 0.637 | **+0.035** | **+0.026** (3/3) |

**Xu hướng** (hồi quy chênh lệch theo mức thời tiết, 3 seed × các mức):
- W − A theo lượng mưa: dốc dương, **p = 0.004**. Mưa càng to, lợi ích càng lớn. Model A tụt dần (0.612 xuống 0.593), còn model W gần như giữ nguyên (0.610 xuống 0.607).
- W − N theo độ dày sương: **p < 0.0001**.
- W − N theo lượng mưa: p = 0.12, có xu hướng nhưng chưa chắc.

Lưu ý: ở sương dày, những hộp nằm ngoài tầm nhìn bị bỏ khỏi đáp án (sương 30 m bỏ 48742 hộp), nên mAP tuyệt đối có thể **tăng** khi sương dày hơn. Chỉ so A/N/W **trong cùng một mức**, không so giữa các mức.

---

## 6. Hạn chế

1. **Chỉ một địa điểm** (Boston seaport). Mưa thật trong nuScenes phần lớn là mưa nhẹ, và nuScenes không ghi lượng mưa.
2. **Không có sương thật** để kiểm. Phần sương chỉ được đo trên sương mô phỏng, tức cùng simulator với lúc train, nên dễ thiên vị cho W.
3. **3 seed** chỉ khác khởi tạo, cùng một cách chia scene. Mức tăng nhỏ về tuyệt đối (1–3 điểm AP) dù đều đặn.
4. **Cyclist ít mẫu:** AP trên mưa thật khoảng 0.1, dao động giữa seed lớn.
5. **Trên mưa thật, mô phỏng vật lý chỉ hơn nhiễu ngẫu nhiên khoảng +0.003.** Phần lớn mức tăng đến từ augment nói chung. Lợi thế riêng của vật lý chỉ rõ ở xa và khi thời tiết nặng.
6. Ở trời khô, dải 20–30 m của W tụt khoảng 0.011 mAP4 so với A (cả 3 seed, p = 0.074).
7. **Lỗi trong `pillarnet.py`:** tâm hộp sát mép ±40 m có thể làm chỉ số ô bằng 200 (float32 làm tròn). Lỗi này làm crash lượt 2. Lỗi được vá **trong notebook/script chạy** (kẹp về 199), code repo chưa sửa. Nhánh N cũng được thêm vào `choices` theo cùng cách. Xem [scripts/build_notebook_luot3.py](scripts/build_notebook_luot3.py). Nên sửa ở upstream sau khi lead đồng ý.

---

## 7. Tái lập

| File | Nội dung |
|---|---|
| [scripts/run_local.py](scripts/run_local.py) | Chạy lượt 3 trên máy có GPU: tự tải hoặc dùng nuScenes, kiểm tra cách chia khớp lượt 2, train N, chấm lại A/W/N, xuất CSV và hình. Xem [scripts/HUONG_DAN_CHAY_LUOT3.md](scripts/HUONG_DAN_CHAY_LUOT3.md) |
| [scripts/ctl.py](scripts/ctl.py) | Sinh gói `train_noise` (nhánh N) và các tập theo cường độ |
| [scripts/ana.py](scripts/ana.py) | Chấm một model trên nhiều tập, có chia khoảng cách |
| [scripts/build_notebook_luot2.py](scripts/build_notebook_luot2.py), [scripts/build_notebook_luot3.py](scripts/build_notebook_luot3.py) | Dựng notebook Kaggle cho lượt 2 và 3 (nhúng code nhánh, vá lỗi ô ở mép lưới) |
| [scripts/thong_ke.py](scripts/thong_ke.py) | Tính trung bình ± SD, KTC 95%, p ghép cặp: `python3 scripts/thong_ke.py data/luot3/tung_seed.csv data/luot3/thong_ke_ghep_cap.csv` |
| [scripts/ve_hinh.py](scripts/ve_hinh.py) | Vẽ 3 hình trong `hinh/`: `python3 scripts/ve_hinh.py <thư mục runs_ctl> hinh` |
| [data/luot3/tung_seed.csv](data/luot3/tung_seed.csv) | AP từng lớp, từng seed, từng tập, từng khoảng cách (A, N, W) |
| [data/luot3/thong_ke_ghep_cap.csv](data/luot3/thong_ke_ghep_cap.csv) | Bảng thống kê đầy đủ (126 dòng) |
| [data/luot3/summary_A_N_W.csv](data/luot3/summary_A_N_W.csv), [theo_khoang_cach.csv](data/luot3/theo_khoang_cach.csv), [theo_cuong_do.csv](data/luot3/theo_cuong_do.csv) | Bảng tóm tắt do `run_local.py` xuất |
| [data/luot3/log_chay_gpu_lead.txt](data/luot3/log_chay_gpu_lead.txt) | Log chạy lượt 3 (RTX 3070) |

Model đã train (`model.pt`, 21.6 MB mỗi file × 9) **không đưa vào repo** vì nặng. Model A/W nằm ở output của 2 notebook Kaggle lượt 2. Model N nằm trên máy của lead.
