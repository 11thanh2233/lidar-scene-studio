# Train mưa + sương, lượt 1 (Kaggle notebookc02bd489d5, Version 1, 07–08/12/2026)

Code: nhánh khai/rain-clutter-calib @ f3609eb. Thí nghiệm `trainexp.py weather` + `pillarnet.py` (12000 bước, bs 4, 3 seed).
Data: nuScenes trainval blob 06 (Boston), 3444 keyframe. Split: train 22 scene khô (892 frame), test_real 7 scene khô (283 frame),
test_rain_real 56 scene mưa thật (2269 frame), test_rain_syn / test_fog_syn = test_real phủ mưa 25 mm/h / sương 50 m.
A = chỉ khô thật; W = 50% frame phủ mưa 2–50 mm/h hoặc sương 30–200 m (train_ins: fog 424, rain 468 frame).

| tập | lớp | A (s1, s2, s3) | W (s1, s2, s3) | W−A | seed W hơn |
|---|---|---|---|---|---|
| test_rain_real | car | 0.699 0.686 0.682 | 0.701 0.705 0.707 | +0.015 | 3/3 |
| test_rain_real | truck | 0.205 0.201 0.190 | 0.190 0.211 0.195 | 0.000 | 2/3 |
| test_rain_real | pedestrian | 0.256 0.260 0.240 | 0.268 0.274 0.268 | +0.018 | 3/3 |
| test_rain_real | mAP4 | 0.286 | 0.294 | +0.009 | 2/3 (s1 hòa) |
| test_real | car | 0.833 0.823 0.807 | 0.809 0.823 0.819 | −0.004 | 1/3 |
| test_real | pedestrian | 0.671 0.678 0.656 | 0.695 0.688 0.695 | +0.024 | 3/3 |
| test_real | mAP4 | 0.479 | 0.484 | +0.005 | 2/3 |
| test_fog_syn | car | 0.760 | 0.830 | +0.070 | 3/3 |
| test_fog_syn | mAP4 | 0.469 | 0.502 | +0.033 | 3/3 |
| test_rain_syn | mAP4 | 0.468 | 0.485 | +0.017 | 3/3 |

Kết luận: W hơn ở mưa/sương mô phỏng (cả 3 seed); mưa thật: xe và người hơn cả 3 seed, mAP4 chưa đạt luật 3/3 (xe tải dao động);
khô: không tụt. Cyclist n=10 (khô) / 228 (mưa), AP ~0.005: nhiễu. Hạn chế chính: data train nhỏ (22 scene).
Bước tiếp: lượt 2 với mọi scene Boston blob 01–06, 20000 bước.
