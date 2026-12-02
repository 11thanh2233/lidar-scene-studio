# LiDAR Scene Studio

Trang tĩnh chạy trọn trong trình duyệt: mở dữ liệu LiDAR của bạn, đặt thêm xe, người, động vật vào từng frame, mô phỏng mưa và sương mù, rồi tải về gói nhập được vào CVAT. Không có máy chủ xử lý; dữ liệu không rời máy người dùng.

![Giao diện](docs/studio-ui.jpg)

## Chạy

```sh
python3 -m http.server 8940 --bind 127.0.0.1
```

Mở `http://localhost:8940` (thêm `?sample` để mở cảnh mẫu). Đưa lên máy chủ tĩnh bất kỳ (Vercel, GitHub Pages…): triển khai nguyên thư mục này, không cần bước build.

## Dữ liệu đưa vào

| Định dạng | Nhận biết bằng |
|---|---|
| Zip CVAT 3D | `pointcloud/*.pcd`, kèm nhãn Datumaro 3D (`annotations/*.json`) |
| KITTI | thư mục `velodyne/`, `label_2/`, `calib/` |
| nuScenes gốc | `v1.0-*/sample_data.json` cạnh `samples/` |
| File rời | các file `.pcd` / `.bin` (không có nhãn, chỉ đặt được vật từ mô hình 3D) |

Xuất ra: `lidar-scene-studio.zip` gồm `task.zip` (point cloud, ảnh, thông số camera), `annotations.zip` (Datumaro 3D 1.0, vật chèn mang thuộc tính `origin = synthetic`), `labels.json`, `recipe.json` và hướng dẫn nhập vào CVAT.

## Cấu trúc

- `index.html`, `style.css`, `app.js`: giao diện và khung 3D (three.js r0.160).
- `worker.js`: chạy Python bằng Pyodide 0.26.4 trong một luồng nền.
- `py/`: các module tính toán (chèn vật, che khuất, thời tiết, kiểm tra hợp lệ, đọc và xuất dữ liệu). Đây là bản chép của nhân ở thư mục gốc của repo: sửa thuật toán ở gốc rồi chạy `sh web/sync.sh`, không sửa trực tiếp trong `py/`.

## Giới hạn

Không có bản đồ nên "trên vùng lái được" là ước lượng hình học; kho vật nguồn quét tối đa 60 frame; chưa đọc PCD nén; chưa thử thao tác chạm trên điện thoại thật.
