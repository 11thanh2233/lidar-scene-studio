# LiDAR Scene Studio · Đội 001 Labelking

**Công cụ tạo dữ liệu tình huống hiếm cho LiDAR xe tự lái.** Tool chèn vật thể có nhãn (trâu bò, trẻ em, xe máy chở hàng, xe hàng rong…) vào point cloud thật, mô phỏng mưa và sương, rồi tự động kiểm tra từng scene có hợp lệ về vật lý không.

| | |
|---|---|
| **Live URL (bản web, không cần cài)** | *đang cập nhật* |
| **Bộ cài Windows** | bản phát hành `studio-v0.7.0` (chỉ thành viên đội tải được trong thời gian repo để private) |
| **Video demo** | *đang cập nhật* |
| **Pitch deck** | *đang cập nhật* |

## Kết quả chính

- **Scene hợp lệ:** P1 cho **100%** (404/404 scene nuScenes), so với 3% của cách dán thô thông thường (GT-sampling).
- **Kiểm chứng độc lập:**
  - checker bắt 235/236 lỗi cài sẵn;
  - nhóm duyệt mù khớp checker 27/30;
  - detector pretrained nhận ra 98% ô tô chèn trong 20 m, so với 100% vật thật.
- **Mưa:** khớp mưa thật của nuScenes.
- **Sương:** đạt 4/5 tiêu chí so với sương thật (Seeing Through Fog).
- **Train detector:** thêm mưa/sương mô phỏng giúp detector tốt hơn trên mưa thật (mAP 0,475 → 0,489, cả 3 seed).
- **Giới hạn còn mở:**
  - ô tô chèn ở 20–50 m được nhận ra ít hơn vật thật (tỉ lệ 0,81);
  - chưa đo giờ công người;
  - chưa có LiDAR thật có trâu bò để kiểm chứng.

Toàn bộ số liệu: [Báo cáo tổng quan](source-tool/lidar-scene-studio/docs/BAO_CAO_TONG_QUAN.md).

## Tài liệu nộp bài

| Hạng mục | Đường dẫn |
|---|---|
| Mã nguồn | [`source-tool/lidar-scene-studio/`](source-tool/lidar-scene-studio/) (tool chính), [`p1_p2/`](p1_p2/) (chèn đồng bộ ảnh camera, thử nghiệm) |
| Sơ đồ kiến trúc | [docs/KIEN_TRUC.md](docs/KIEN_TRUC.md) |
| Đặc tả và thiết kế | [docs/DAC_TA_THIET_KE.md](docs/DAC_TA_THIET_KE.md) |
| Kiểm thử | [docs/KIEM_THU.md](docs/KIEM_THU.md) |
| Báo cáo kết quả | [Tổng quan](source-tool/lidar-scene-studio/docs/BAO_CAO_TONG_QUAN.md) · [Mưa](source-tool/lidar-scene-studio/docs/rain-validation/BAO_CAO_CHUNG_MINH_MUA.md) · [Sương](source-tool/lidar-scene-studio/docs/fog-validation/BAO_CAO_CHUNG_MINH_SUONG.md) · [Train thời tiết](source-tool/lidar-scene-studio/docs/train-weather/BAO_CAO_TRAIN_THOI_TIET.md) |
| Hướng dẫn chi tiết của tool | [source-tool/lidar-scene-studio/README.md](source-tool/lidar-scene-studio/README.md) |
| Nhật ký tuần | [`nhat-ky-tuan/`](nhat-ky-tuan/) |

## Chạy thử

**Bản desktop (Windows):** tải bộ cài `LiDAR-Scene-Studio-0.7.0-setup.exe` rồi cài. Máy không cần Python.

**Từ mã nguồn** (Python 3, numpy, scipy, matplotlib):

```sh
cd source-tool/lidar-scene-studio
python test_selfcheck.py      # tự kiểm, in OK
python app.py                 # mở http://localhost:8932
```

**Bản web chạy trên máy:**

```sh
cd source-tool/lidar-scene-studio
python -m http.server 8940 --bind 127.0.0.1 --directory web   # mở http://localhost:8940/?sample
```

Dữ liệu nuScenes cần tải riêng (giấy phép CC BY-NC-SA 4.0, chỉ dùng phi thương mại). Hướng dẫn chuẩn bị dữ liệu: README của tool.

## Thành viên

| Thành viên | Vai trò |
|---|---|
| TRẦN QUANG NAM | Lead / Dev: bản web, scene spec + MCP, kho mẫu vật, thí nghiệm train lớp hiếm |
| VÕ DUY THÀNH | Dev / Reviewer: định nghĩa scene hợp lệ, kiểm chứng không bản đồ, thí nghiệm và kiểm chứng thời tiết |
| LÊ VĨNH KHẢI | Dev: cảnh hiếm người và động vật, hiệu chỉnh mưa |
| BÙI ANH DŨNG | Dev: cảnh hiếm vật cản trên làn |
| NGUYỄN MINH HIẾU | Dev: cảnh hiếm xe nguy hiểm, thời tiết, lỗi cảm biến |

## Cấu trúc repo

| Đường dẫn | Nội dung |
|---|---|
| `source-tool/lidar-scene-studio/` | Tool: nhân thuật toán, bản desktop, bản web, công cụ đo, báo cáo |
| `p1_p2/` | Chèn vật đồng bộ LiDAR và ảnh camera (thử nghiệm) |
| `docs/` | Kiến trúc, đặc tả, kiểm thử |
| `nhat-ky-tuan/` | Nhật ký và phân công từng tuần |
| `problem-backlog.md`, `so-quyet-dinh.md` | Edge case khi gán nhãn và các quyết định của đội |
| `.github/workflows/` | Triển khai bản web, dựng bộ cài |
