# P1–P2: chèn vật đồng bộ LiDAR và ảnh RGB

Bản Studio chạy riêng (cổng 8941): P1 chèn vật vào point cloud như Studio gốc, P2 ghép đúng vật đó lên sáu ảnh camera
(cắt từ ảnh gốc của vật nguồn theo mask đã duyệt, hoặc vẽ từ mô hình 3D). Chỉ dùng để xem và duyệt, chưa dùng để train.
Không sửa file nào của Studio gốc: `p1p2.py` vá giao diện và API lúc chạy.

## Chạy

```powershell
$py = "<python của môi trường camera-ai>"
& $py p1_p2/p1p2.py --project source-tool/lidar-scene-studio --bank-dir <thư mục bank donor> --ai-python $py --port 8941
```

Mở http://localhost:8941/#thu-nhanh.

| Tham số | Ý nghĩa |
|---|---|
| `--project` | thư mục tool (`source-tool/lidar-scene-studio`), có `data/<bộ>.json` |
| `--bank-dir` | bank donor: `donor_*/report.json` + `recommended/mask_full.png`; chỉ mask có trong `approved_masks.json` mới được dùng |
| `--ai-python` | phải trùng python đang chạy launcher |
| `--assets` | thư mục GLB (thay cho `E:/BuildPhase/assets` ghi trong `runs/phase2c/asset_manifest.json`); hoặc đặt biến `P1P2_ASSETS` |
| `--cycles-blender` | Blender portable, chỉ cho chế độ "Mesh 3D · chỉ xem xét" |

Cần: numpy, scipy, pillow, opencv-python, psutil. Tạo bank mới (`generate_source_bank.py`, `camera_ai_step3.py`) cần thêm
torch (CPU được) và ultralytics cùng trọng số YOLO/SAM2. Dữ liệu nuScenes, ảnh/mask donor, GLB (CC BY 4.0, kèm file giấy phép)
và Blender không nằm trong repo.

## Phạm vi hiện tại

- Chỉ màn **Thử nhanh** (từng scene). Tạo lô, Duyệt và bản mô tả cảnh (`scenarios/*.json`) chưa có ảnh RGB.
- Chỉ cảnh **ban ngày, trời quang**. Chọn mưa/sương hoặc cảnh đêm thì không ghép RGB và không cho xuất từ bản này
  (thời tiết chỉ có ở luồng mesh xe tải).
- Lớp ghép ảnh thật: car, truck, bus, trailer, construction_vehicle, motorcycle, bicycle, barrier, traffic_cone, pedestrian
  (`p2_classes.py`; pedestrian chưa có ca đã xác minh). Lớp mô hình 3D (Đặt tay): buffalo, cow có texture GLB; dog, goat, deer, tire, cargo_box, branch,
  vendor_cart, motorcycle_cargo vẽ một màu theo lớp (`p2_render.MESH_RGB`).
- Đặt tay có cảnh tai nạn, vật lật, cỡ tùy chỉnh hoặc quỹ đạo thì không ghép RGB.

## Vì sao yêu cầu 6 vật mà chỉ chèn được ít hơn

Số vật là mức tối đa. Ảnh donor chỉ dùng lại được nếu nhìn từ gần đúng góc cũ, nên mỗi vị trí phải qua thêm:
cùng khoảng cách tới xe như ảnh gốc (±10%), góc nhìn sao cho hướng xe khớp hướng làn (±15°), mặt đường đỡ đủ bánh,
và mọi vật đã chèn vẫn còn thấy trên ít nhất một camera. Kho donor nhỏ thì ít vòng khoảng cách và ít góc nhìn, nên ít chỗ đặt.
Mỗi bố cục thử tối đa `max(24, 12·k)` lần khớp đầy đủ, thử 3 bố cục và giữ bố cục nhiều vật nhất.
Màn Thử nhanh ghi số donor của lớp và các lý do loại vị trí nhiều nhất.

Đo trên nuScenes mini (`diag_shortfall.py`; 21 khung ban ngày, yêu cầu 6 car, seed 42; phép kiểm ảnh RGB coi như luôn đạt,
nên đây là mức trần):

| Cách chèn | Trung bình | Đủ 6/6 | 0 vật |
|---|---|---|---|
| P1 gốc của Studio | 6,0 | 21/21 | 0 |
| P1–P2, kho = mọi car của mini (~1.000–1.200 donor) | 6,0 | 21/21 | 0 |
| P1–P2, kho = 5 donor ngẫu nhiên (sau lọc còn 1–5) | 2,2 | 4/21 | 7 |

Chín khung đêm của mini: 0 ở mọi cách P1–P2 (chỉ ghép cảnh ban ngày). Kết luận: thiếu vật chủ yếu do kho donor có mask đã duyệt
còn nhỏ, không phải do giới hạn số lần thử. Muốn nhiều vật hơn thì cần thêm donor (thêm mask đã duyệt).

## Kiểm thử (không cần nuScenes, trọng số hay CVAT)

```powershell
cd p1_p2
python test_integration.py --project ../source-tool/lidar-scene-studio
python test_strict_review.py --project ../source-tool/lidar-scene-studio
python test_occlusion.py --project ../source-tool/lidar-scene-studio
python test_ground_quality.py --project ../source-tool/lidar-scene-studio
```

Test dùng file duyệt mask tạm, không ghi vào `approved_masks.json`.
