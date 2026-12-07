# Hiệu chỉnh mưa giả theo mưa thật – blob 06, boston-seaport (Kaggle notebookac4806cd06 V3)

Dữ liệu: train 1786 frame mưa / 610 frame khô (dùng 600 / 200), val 483 frame mưa / 565 khô (dùng 483 / 200). Keyframe, 1 sweep.
Khoảng cách giả–thật = tổng 6 thành phần (càng nhỏ càng giống): all, ground, box, 0.5·int_g, 0.5·int_o, 0.5·clutter.
Tìm ngẫu nhiên 200 cấu hình trên: alpha_scale {1,2,4,8,16,26}, rho_min {0.02,0.05,0.1,0.2}, wet {0.6,0.8,1,1.2}, obj_dim {0,0.1,0.2,0.35,0.5}, clutter_n {0,40,120,300,600}, clutter_rmax {4,8}.

| Cấu hình | train total | val total | val all | val ground | val box | val int_g | val int_o | val clutter |
|---|---|---|---|---|---|---|---|---|
| Không mưa (khô thật so với mưa thật) | 2.854 | 2.782 | 0.188 | 0.491 | 0.359 | 2.980 | 0.134 | 0.374 |
| Mặc định của lead (mưa 25 mm/h) | 0.929 | 1.274 | 0.190 | 0.113 | 0.347 | 0.740 | 0.175 | 0.332 |
| Tốt nhất (c194: như lead, giọt mưa 120 điểm trong 1,5–4 m) | 0.899 | 1.255 | 0.190 | 0.113 | 0.347 | 0.740 | 0.172 | 0.296 |

Top khác (train total): c192 (wet 0.8, obj_dim 0.1, clutter 300/4 m) 0.959; c196 (alpha 2, rho 0.02, wet 0.8, clutter 300/8 m) 0.970; c074 (alpha 2, obj_dim 0.35, clutter 300) 0.982.

Kết luận:
- Mưa của lead đã giống mưa thật hơn trời khô khoảng 3 lần (0.93 so với 2.85), và đứng gần đầu trong 200 cấu hình: cấu hình tốt nhất chỉ hơn 3% (train) / 1.5% (val), khác lead ở điểm giọt mưa (120 điểm, gần xe hơn: 1,5–4 m).
- obj_dim > 0 (làm tối vật) làm int_o lệch xa hơn trên train (0.16 → 0.40 ở 0.35). Mức tối của vật thấy trên 26 scene val không lặp lại trên tập train lớn hơn, nhiều khả năng do khác scene.
- Tăng α (Goodin, alpha 6+) không giúp. Phần lệch còn lại lớn nhất là intensity mặt đất (int_g 0.74 trên val) và số điểm trên hộp (box 0.35, phần này giống cả với trời khô: chủ yếu do khác vật, không phải do mưa).
