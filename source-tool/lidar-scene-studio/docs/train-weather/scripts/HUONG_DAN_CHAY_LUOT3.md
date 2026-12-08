# N3-08C · Lượt 3 chạy trên GPU của lead

## Mục đích
Lượt 2 (Kaggle) đã cho thấy model **W** (train thêm mưa/sương mô phỏng bằng `weather.py` của tool) tốt hơn model **A** (chỉ dữ liệu khô) trên **mưa thật** của nuScenes. mAP4 tăng từ 0,475 lên 0,489, đúng ở cả 3 seed và cả 4 lớp, và không tụt khi trời khô.

Lượt 3 trả lời câu hỏi: **cái giúp có phải là mô hình vật lý, hay chỉ là "thêm nhiễu nào cũng được"?**

- **N (đối chứng):** mỗi frame bị mất và thêm **đúng số điểm** như frame tương ứng của W, nhưng không theo vật lý:
  - bỏ điểm ngẫu nhiên đều, không theo khoảng cách hay độ phản xạ;
  - thêm điểm giả rải đều từ 1,5 đến 40 m;
  - rung mỗi điểm 2 cm.
  
  50% frame được thay, 20000 bước, seed 1–3, giống hệt W.
- Chấm lại cả 9 model (A, W, N × 3 seed) trên cùng các tập thử:
  - theo khoảng cách: 0–20, 20–30, 30–40 m;
  - theo cường độ: mưa 0/10/25/50 mm/h, sương ∞/150/100/50/30 m.
- **A và W không train lại.** Hai model này lấy từ lượt 2, ở thư mục `models_luot2/`.

## File cần có
```
n308c_luot3/
  run_local.py      script chính
  ctl.py, ana.py    sinh dữ liệu N + tập theo cường độ; chấm theo khoảng cách
  lss/              code repo nhánh khai/rain-clutter-calib @ f3609eb (9 file, không sửa)
  README_LEAD.md
models_luot2/       Khai gửi kèm (output Kaggle lượt 2)
  A_s1/model.pt  A_s2/model.pt  A_s3/model.pt
  W_s1/model.pt  W_s2/model.pt  W_s3/model.pt
  split.json        cách chia scene của lượt 2 (script kiểm tra phải khớp)
```

## Cần trên máy
- Linux là tốt nhất. Windows vẫn chạy được, nhưng chậm hơn ở bước đóng gói.
- Python 3.10 trở lên, PyTorch có CUDA, numpy, pandas, matplotlib. Không cần mmdet3d hay biên dịch gì.
  `pip install numpy pandas matplotlib`, cộng thêm torch đúng bản CUDA của máy.
- GPU: 1 card là đủ. Có 2 card thì script tự chạy song song. Model nhỏ, khoảng 3–4 GB VRAM là đủ.
- Đĩa trống: khoảng 40 GB nếu đã có nuScenes; khoảng 60 GB nếu để script tự tải.
- RAM: từ 16 GB trở lên.

## Chạy
**Nếu máy đã có nuScenes trainval** (có `v1.0-trainval/` và `samples/LIDAR_TOP/`, ít nhất các scene Boston):
```
python run_local.py --prev ../models_luot2 --work ./work --nusc /đường/dẫn/nuscenes
```
**Nếu chưa có:** script tự tải metadata và đọc luồng 6 blob trainval 01–06, chỉ giữ keyframe LIDAR_TOP của Boston, giống hệt Kaggle. Phải đọc qua khoảng 6 file lớn nên tốn nhiều mạng, khoảng vài giờ ở 100 Mbps.
```
python run_local.py --prev ../models_luot2 --work ./work --download
```
Các tuỳ chọn:
- `--gpus 0` hoặc `--gpus 0,1`: chọn card.
- `--procs 8`: số tiến trình đóng gói.
- `--workers 4`: số DataLoader worker mỗi lượt train.

Nếu bị ngắt, chạy lại **đúng lệnh cũ**. Bước nào đã xong (dữ liệu, gói, từng model, từng lần chấm) sẽ được bỏ qua.

## Script tự kiểm tra
- Đủ 6 model A/W và có `split.json`.
- Chia scene **khớp từng scene** với lượt 2: 160 train khô, 54 test khô, 93 mưa thật. Nếu không khớp, script dừng để tránh lẫn scene train vào test.
- `pillarnet.py` được vá 2 chỗ, giống notebook Kaggle:
  - kẹp chỉ số ô ở mép lưới (lỗi CUDA "index out of bounds" của lượt 2);
  - cho phép nhãn nhánh `N`.

## Thời gian ước tính
| Bước | Thời gian |
|---|---|
| Đổi dữ liệu + đóng gói (train_real, 4 tập thử, train_noise, 5 tập cường độ) | khoảng 30–40 phút |
| Train N, mỗi seed 20000 bước | trên T4 khoảng 55 phút; card mạnh hơn thì nhanh hơn, nhưng thường bị CPU giới hạn |
| Chấm lại 9 model | khoảng 5 phút mỗi model |

Tổng cộng: 1 GPU khoảng 4–5 giờ, 2 GPU khoảng 3 giờ, chưa tính thời gian tải dữ liệu.

## Kết quả gửi lại cho Khai
Toàn bộ `work/runs_ctl/`, **trừ** các file `N_s*/model.pt` nếu thấy nặng:
- `log.txt`: toàn bộ quá trình và các bảng.
- `summary_ctl.csv`: A, N, W trên 4 tập chính, từng lớp và mAP3/mAP4, kèm số seed W hơn N.
- `range.csv`: mAP4 theo khoảng cách.
- `levels.csv` và `levels.png`: mAP4 theo cường độ mưa/sương.
- `ana/*.json` và `ana_per_seed.csv`: số liệu thô từng model.

Dòng quan trọng nhất trong log là `CÂU HỎI CHÍNH, mưa thật mAP4: A … | N … | W … → W so với N: …`.
