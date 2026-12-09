# E6 chẩn đoán ô tô chèn 20–50 m (Kaggle notebook41065e1a5e, Version 2, 09/12/2026)

Tỉ lệ = recall vật chèn / recall vật nguồn, chấm theo cặp bằng PointPillars-FPN (mmdet3d 1.4.0), scene-0103 và scene-0916.
Ngưỡng chính: score 0,3 / ghép 1 m. KPI ≥ 0,9. Hiệu kèm khoảng tin cậy 95%.

## Base (code lead y nguyên)
| Seed | Nhóm | Cặp | Nguồn | Chèn | Tỉ lệ | Hiệu (95%) |
|---|---|---|---|---|---|---|
| 5 seed như lead | ô tô 20–50 m | 105 | 85% | 60% | 0,708 | −0,25 (−0,35 … −0,14) |
| 10 seed | mọi lớp | 2416 | 77% | 75% | 0,978 | −0,02 (−0,05 … +0,01) |
| 10 seed | ô tô | 928 | 96% | 91% | 0,947 | −0,05 |
| 10 seed | ô tô 0–20 m | 708 | 100% | 98% | 0,982 | −0,02 |
| 10 seed | ô tô 20–50 m | 220 | 83% | 68% | 0,814 | −0,15 (−0,26 … −0,05) |
| 10 seed | người đi bộ 20–50 m | 244 | 54% | 47% | 0,871 | −0,07 (−0,21 … +0,06) |

## Ô tô 20–50 m theo biến thể (10 seed, ngưỡng chính)
| Biến thể | Thay đổi | Cặp | Tỉ lệ | Hiệu (95%) |
|---|---|---|---|---|
| base | code lead | 220 | 0,814 | −0,15 (−0,26 … −0,05) |
| margin | kho vật nới hộp 0,25 m, bỏ điểm mặt đất | 219 | 0,830 | −0,14 (−0,24 … −0,04) |
| spin20 | chỉ xoay ±20° quanh cảm biến | 226 | 0,805 | −0,15 (−0,26 … −0,05) |
| dz10 | chênh mặt đất ≤ 0,1 m | 129 | 0,817 | −0,15 (−0,29 … +0,00) |
| keep90 | chỉ nhận chỗ đặt còn ≥ 90% điểm | 202 | 0,818 | −0,15 (−0,25 … −0,05) |

## Ô tô 20–50 m theo ngưỡng (10 seed)
| Biến thể | 0,3/1 m | 0,1/2 m | 0,5/0,5 m |
|---|---|---|---|
| base | 0,814 | 0,973 | 0,579 |
| margin | 0,830 | 0,972 | 0,606 |
| spin20 | 0,805 | 0,986 | 0,798 |
| dz10 | 0,817 | 0,969 | 0,625 |
| keep90 | 0,818 | 0,975 | 0,628 |

Bảng đầy đủ (mọi nhóm, 5 và 10 seed) nằm ở output Kaggle: E6_KET_QUA.md, e6_ket_qua.csv, log_det_*.txt.
