# E7: ô tô chèn 20–50 m kém vì bối cảnh hay vì khâu xử lý điểm (Kaggle notebooka9b8348072, Version 1, 09/12/2026)

Code lead btc/main 7177662 (cùng E6), PointPillars-FPN, scene-0103 + scene-0916, 10 seed (42–51), ngưỡng chính score 0,3 / ghép 1 m.

## Tỉ lệ ô tô 20–50 m (recall chèn / recall nguồn)
| Nhánh | Cách chèn | Cặp | Nguồn | Chèn | Tỉ lệ | Hiệu (95%) |
|---|---|---|---|---|---|---|
| p1 | P1 code lead (= E6 base, tái lập đúng) | 220 | 83% | 68% | 0,814 | −0,15 (−0,26 … −0,05) |
| z0 | cùng toạ độ, không xoay, sang scene khác, qua insert.fit | 125 | 82% | 67% | 0,816 | −0,15 (−0,27 … −0,04) |
| b0 | cùng toạ độ, sang scene khác, dán thô (B0) | 456 | 82% | 27% | 0,332 | −0,55 (−0,62 … −0,48) |
| self_raw | chính frame gốc, xoá rồi dán lại y nguyên (kiểm tra phép đo) | 220 | 84% | 84% | 1,000 | 0 |
| self_occ | chính frame gốc, qua che khuất core.occlude | 218 | 84% | 84% | 0,995 | −0,01 (−0,02 … +0,01) |
| self_fit | chính frame gốc, qua insert.fit (bám đất + che khuất) | 218 | 84% | 84% | 1,000 | 0,00 (−0,01 … +0,01) |

Theo ngưỡng (ô tô 20–50 m): p1 0,814 / 0,973 (0,1/2 m) / 0,579 (0,5/0,5 m); z0 0,816 / 0,983 / 0,692; self_fit 1,000 / 1,000 / 1,008.

## (1) Lý do trượt ngưỡng chính, ô tô 20–50 m, P1 (220 cặp)
| Bên | Đạt | score < 0,3 | lệch tâm > 1 m | cả hai | trượt cả ngưỡng nới |
|---|---|---|---|---|---|
| Vật chèn | 149 | 41 | 14 | 9 | 7 |
| Vật nguồn | 183 | 19 | 11 | 6 | 1 |
| Chênh | −34 | +22 | +3 | +3 | +6 |

Score trung vị của detection ứng viên: chèn 0,43 vs nguồn 0,58 (hiệu theo cặp −0,14). Lệch tâm trung vị: 0,32 m vs 0,27 m.
z0 giống P1: score < 0,3 là 19 vs 8; score trung vị 0,47 vs 0,54.

## Kết luận
- Khâu xử lý điểm không làm hỏng xe: chèn lại đúng chỗ cũ trong frame gốc qua che khuất + insert.fit giữ nguyên 84% (tỉ lệ 1,00; che khuất giữ 99,2% điểm). Theo tiêu chí của lead: ~85% ⇒ lỗi do bối cảnh.
- Xoay không phải nguyên nhân: cùng toạ độ, không xoay, sang scene khác (z0) cho 0,816, bằng P1.
- Cái mất chủ yếu là score: 2/3 số xe trượt thêm là do score < 0,3, ít do lệch tâm.
- detcheck đặt intensity = 0 trước detector ⇒ intensity không phải nguyên nhân.
- Các bước xử lý của fit (bám đất + che khuất) giúp rất nhiều: dán thô B0 chỉ 0,33.
- Giới hạn: ở self_fit dz = 0 (cùng mặt đất), nên bám đất với dz ≠ 0 chỉ được E6 (dz10) kiểm gián tiếp. Bối cảnh cụ thể nào (xe đỗ thành hàng, mặt đất quanh xe, vật xung quanh) chưa tách.
- Số E6/E7 là của bản 7177662; main hiện đã có thay đổi insert.py/core.py của Thành (nghiêng xe theo dốc, PR #2).

Output Kaggle: E7_KET_QUA.md, e7_ti_le.csv, e7_ly_do.csv, e7_chat_luong.csv, e7_gen_stats.json, log_gen.txt, log_det.txt.
Code: colab/e7/{e7_run.py, build_e7.py}.
