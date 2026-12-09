# E6 + E7: ô tô chèn ở 20–50 m (detcheck.py)

Hai lượt chẩn đoán cho khoảng hở ô tô 20–50 m của `detcheck.py`. Kết quả gộp ở README chính, mục "Detector pretrained làm người chấm độc lập".

| File | Nội dung |
|---|---|
| `E6_KET_QUA.md` | 10 seed thay 5; bốn cách sửa (viền hộp kho vật, xoay ±20°, chênh mặt đất ≤ 0,1 m, giữ ≥ 90% điểm); bảng theo ngưỡng |
| `E7_KET_QUA.md` | Bối cảnh hay khâu xử lý điểm: chèn lại đúng chỗ trong frame gốc, cùng toạ độ sang scene khác không xoay, tách lý do trượt (score / lệch tâm) |
| `e6_run.py`, `e7_run.py` | Script đã chạy. Không sửa code của tool: mọi biến thể chỉ vá tạm trong tiến trình |

Chạy trên Kaggle (GPU T4, Python 3.10, torch 2.1.2, mmcv 2.1.0, mmdet3d 1.4.0) với code ngày 08/12 (7177662) và `data/nusc.json` dựng như README chính (bản mini, có bản đồ + lidarseg). Đường dẫn `/kaggle/working`, `/tmp/e7`, `/tmp/pp_fpn_nus.pth` ở đầu script; chạy chỗ khác thì sửa ba dòng đó. Thứ tự: `python e7_run.py gen`, `det`, `ana`.
