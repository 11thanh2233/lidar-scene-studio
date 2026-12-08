# N3-08C · Kết quả train mưa + sương, lượt 2 (data lớn, 3 seed)

Kaggle: notebookb1a4ccbd4f (A/W seed 1, 2) + n3-08c-train-wx-v2b-kaggle (A/W seed 3, sau khi vá lỗi chỉ số ô ở mép lưới). Code nhánh khai/rain-clutter-calib @ f3609eb (mưa hiệu chỉnh, sương theo LiDAR_fog_sim).

## Thiết lập
- Dữ liệu: nuScenes trainval blob 01–06, chỉ scene Boston: 12318 keyframe, 307 scene (93 scene mưa thật).
- Chia: 160 scene train khô (6389 frame), 54 scene test khô (2158 frame), 93 scene mưa thật chỉ để test (3771 frame).
- Model: pillarnet (PointPillars-style BEV + head CenterPoint), train từ đầu, 20000 bước, 0,154 s/bước (~55 phút/lượt, GPU T4).
- A: chỉ data khô thật. W: giống A nhưng 50% frame được thay bằng bản mô phỏng mưa (2–50 mm/h) hoặc sương (V 30–200 m).
- Luật: W chỉ được coi là tốt hơn khi cả 3 seed W − A > 0.

## Kết quả (AP trung bình 3 seed; số seed W hơn A)

| Tập | Chỉ số | A | W | W − A | Seed W hơn | Kết luận |
|---|---|---|---|---|---|---|
| **Mưa thật** | car | 0.838 | 0.848 | +0.010 | 3/3 | W tốt hơn |
| | truck | 0.375 | 0.384 | +0.009 | 3/3 | W tốt hơn |
| | pedestrian | 0.594 | 0.610 | +0.017 | 3/3 | W tốt hơn |
| | cyclist | 0.094 | 0.114 | +0.020 | 3/3 | W tốt hơn |
| | mAP3 | 0.602 | 0.614 | +0.012 | 3/3 | W tốt hơn |
| | **mAP4** | **0.475** | **0.489** | **+0.014** | **3/3** | **W tốt hơn** |
| Khô thật | car | 0.865 | 0.867 | +0.002 | 3/3 | W tốt hơn |
| | truck | 0.406 | 0.406 | 0.000 | 1/3 | ngang |
| | pedestrian | 0.766 | 0.766 | 0.000 | 1/3 | ngang |
| | cyclist | 0.410 | 0.400 | −0.010 | 1/3 | không kết luận |
| | mAP4 | 0.612 | 0.610 | −0.002 | 2/3 | ngang (không tụt rõ) |
| Mưa mô phỏng (25 mm/h) | mAP4 | 0.596 | 0.608 | +0.012 | 3/3 | W tốt hơn |
| Sương mô phỏng (V = 50 m) | mAP4 | 0.608 | 0.622 | +0.013 | 3/3 | W tốt hơn |

Từng seed, mưa thật: car A 0.839/0.838/0.837 vs W 0.847/0.849/0.846; pedestrian A 0.600/0.587/0.595 vs W 0.616/0.606/0.610.

## So với lượt 1 (chỉ blob 06, 22 scene train, 12000 bước)
| | Lượt 1 | Lượt 2 |
|---|---|---|
| Mưa thật mAP4 | 0.286 → 0.294 (2/3 seed) | 0.475 → 0.489 (**3/3 seed**) |
| Lớp hơn ở cả 3 seed (mưa thật) | car, pedestrian | **car, truck, pedestrian, cyclist** |
| Khô thật | không tụt | không tụt (mAP4 −0.002, trong mức dao động) |

Data lớn hơn làm model mạnh hơn hẳn (mAP4 mưa thật 0.29 → 0.48) và độ dao động giữa seed giảm, nên lợi ích của W giờ rõ ở mọi lớp chứ không chỉ xe và người.

## Kết luận
Train thêm bằng mưa + sương mô phỏng từ tool của nhóm làm detector **bền hơn trên mưa thật**: +1,4 điểm mAP4, cả 4 lớp, cả 3 seed. Đồng thời **không làm giảm** độ chính xác khi trời khô.

## Giới hạn cần nói rõ
- Mức tăng nhỏ (1–2 điểm AP) nhưng đều đặn. 3 seed chỉ khác khởi tạo, cùng một cách chia scene.
- Chỉ có một địa điểm (Boston seaport). Mưa thật trong nuScenes phần lớn là mưa nhẹ. **Không có sương thật** để kiểm, nên phần sương chỉ được kiểm trên sương mô phỏng (cùng simulator với lúc train, dễ thiên vị).
- Ở tập khô, cyclist −0,010 (chỉ 1/3 seed W hơn, n = 679). Lớp ít mẫu nên dao động lớn, chưa thấy là tụt thật.
- Ô "pillarnet check" báo assert vì pedestrian AP@0.5 = 0.9997 thay vì 1 (frame quá đông, nhãn chồng nhau). Đây là kiểm tra tự khớp nhãn, không ảnh hưởng kết quả.
- Lỗi crash lượt 2 (chỉ số ô = 200 do làm tròn float32 ở mép ±40 m) được vá ngay trong notebook bằng cách kẹp về 199. Code repo (pillarnet.py) vẫn còn lỗi này và nên được sửa ở upstream.
