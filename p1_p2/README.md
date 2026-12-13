# P1–P2: chèn vật đồng bộ LiDAR và ảnh RGB

Bản Studio chạy riêng (cổng 8941): P1 chèn vật vào point cloud như Studio gốc, P2 ghép đúng vật đó lên sáu ảnh camera
(cắt từ ảnh gốc của vật nguồn theo mask đã duyệt, hoặc vẽ từ mô hình 3D). Chỉ dùng để xem và duyệt, chưa dùng để train.
Không sửa file nào của Studio gốc: `p1p2.py` vá giao diện và API lúc chạy.

## Chạy

```powershell
$py = "<python của môi trường camera-ai>"
& $py p1_p2/p1p2.py --project source-tool/lidar-scene-studio --bank-dir <thư mục bank donor> --ai-python $py --port 8941
```

Mở http://localhost:8941/classic#thu-nhanh (trang gốc `/` là Scene Studio).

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

Đo trên nuScenes mini (`diag_shortfall.py`; 21 khung ban ngày, yêu cầu 6 car, seed 42; chạy lại 11/12/2026). Script này coi các phép kiểm ảnh
(khớp hình học ảnh nguồn/đích, bánh xe trong ảnh, mặt đường đích, kiểm RGB cuối) là luôn đạt, nên đây là mức trần
và **cao hơn thực tế nhiều**:

| Cách chèn | Trung bình | Đủ 6/6 | 0 vật |
|---|---|---|---|
| P1 gốc của Studio | 6,0 | 21/21 | 0 |
| P1–P2, kho = mọi car của mini (~1.000–1.200 donor) | 6,0 | 21/21 | 0 |
| P1–P2, kho = 5 donor ngẫu nhiên (sau lọc còn 1–5) | 1,5 | 2/21 | 7 |
| P1–P2, kho = `source_bank/` tạo bằng `generate_source_bank.py` (136 mask car, sau lọc còn 92–131) | 6,0 | 21/21 | 0 |

Chín khung đêm của mini: 0 ở mọi cách P1–P2 (chỉ ghép cảnh ban ngày).

Chạy thật qua Studio P1–P2 (đủ mọi phép kiểm) với kho 136 mask car (sau lọc còn 73 donor), 5 khung ban ngày, 6 car:
chèn được **0, 1, 1, 2, 2**. Ở khung 38a28a3a, search duyệt hết 17.401 vị trí; chỉ 3 vị trí qua được mặt đất + hình học
ảnh, không chạm giới hạn số lần thử. Lý do loại theo vị trí: dốc mặt đường cần nghiêng xe (`GROUND_SLOPE_REQUIRES_TILT`,
9.117), bánh xe cần nghiêng (1.013), cùng hai luật làn (hướng làn ±15°, vị trí có làn xác định).
Kết luận: kho donor nhỏ là một nguyên nhân (5 donor → 2,2 ngay cả ở mức trần), nhưng khi kho đã lớn thì nút cổ chai là các
phép kiểm mặt đất/hình học ảnh. Thêm donor một mình không đưa lên 6/6.

Tắt từng luật để đo (`diag_gates.py`, chỉ để đo, không dùng để xuất; cùng 5 khung, 6 car, kho 136 mask):

| Tắt luật | Số car chèn được | Trung bình |
|---|---|---|
| không tắt | 1, 2, 0, 1, 2 | 1,2 |
| dốc mặt đường (`GROUND_SLOPE_REQUIRES_TILT`, chênh > 15 cm dưới gầm) | 6, 4, 2, 4, 3 | 3,8 |
| bánh xe phải nghiêng (`GROUND_WHEEL_CONTACT_REQUIRES_TILT`) | 1, 2, 0, 1, 2 | 1,2 |
| luật làn (vị trí có làn + hướng làn ±15°) | 4, 6, 2, 3, 4 | 3,8 |
| dốc + bánh xe + làn | 6, 6, 6, 6, 5 | 5,8 |

Hai luật chặn chính là dốc mặt đường và luật làn; luật bánh xe không đổi kết quả. Cả hai luật có lý do: hộp chỉ có yaw nên xe
không nghiêng theo dốc (một đầu xe lơ lửng trên ảnh), và xe lệch làn trông sai. Nới luật nào, nới bao nhiêu là quyết định về
độ thật của ảnh, cần xem ảnh trước/sau rồi mới đổi.

### Đã sửa: nghiêng xe theo dốc, bãi đỗ, điểm đường từ khung lân cận

- **Nghiêng xe (pitch/roll)** thay vì loại vị trí dốc. Hộp có thêm `pitch`, `roll` (rad), R = Rz(yaw)·Ry(pitch)·Rx(roll).
  Dùng chung một phép quay cho điểm LiDAR (`insert.incline`), `core.in_box`, hộp vẽ trên ảnh, mesh 3D và file xuất CVAT
  (`cvatio.rotation`, góc Euler XYZ). Mặt đường dốc quá 10% vẫn bị loại.
  Góc nghiêng chọn sao cho mọi bánh donor chạm mặt đường đích (donor chụp trên dốc thì bánh không phẳng với hộp),
  kéo nhẹ về độ dốc mặt đường. Bánh còn lệch > 4 cm hoặc gầm hộp lệch mặt đường ngoài −10/+15 cm thì vẫn loại.
- **Bãi đỗ**: chỗ không có làn nhưng nằm trong `carpark_area` của map expansion thì hướng hợp lệ là hướng bãi + k·90°.
- **Điểm mặt đường từ khung lân cận**: gộp keyframe cùng scene trong ±1,1 s, đưa về hệ khung đích bằng pose, bỏ điểm
  trong hộp chú thích (lề 30 cm) và chỉ giữ điểm gần mặt đường (±30 cm, ≤ 60 m).
- **Không lặp donor trong một frame**: một donor chỉ được dùng lại khi mọi donor cùng lớp trong kho đã dùng ở frame đó
  (lý do loại `p2_donor_already_used`). Xe y hệt nhau trong cùng ảnh là dấu vết detector có thể học vẹt.
- **`diag_footprint.py`**: vẽ hộp lên bản đồ (vùng lái được, vỉa hè, bãi đỗ, điểm đường) để xem vị trí bị loại
  "ngoài vùng lái được" là do bản đồ lệch hay thân xe lấn ra thật.

Đo lại bằng Studio thật, cùng 5 khung, 6 car, kho 136 mask: **2, 3, 2, 4, 1 (trung bình 2,4; trước 1,2)**. Trước luật không lặp
donor là 2, 4, 3, 6, 1 (3,2), nhưng 4 trong 16 xe là donor dùng lại trong cùng frame. Khung e63b83b4
giảm 2 → 1 (thứ tự thử vị trí đổi khi có thêm điểm đường). Lý do loại chính giờ là luật làn (hướng làn, vị trí có làn)
và khe hở gầm hộp. Xem ảnh: chưa thấy xe nghiêng 1–3° trông sai, nhưng ảnh ghép còn lỗi có sẵn: một donor dùng
lặp cho nhiều xe (đã chặn, xem trên), màu donor tối hơn cảnh, xe chèn dồn cụm, và một xe đè vạch giữa (luật làn chỉ kiểm hướng tại tâm xe).

ponytail (đã biết, chưa làm):
- Thứ tự Euler XYZ cho CVAT chưa thử trên CVAT thật.
- Hộp donor coi như phẳng; nghiêng chỉ bù qua điểm chạm bánh.
- Viewer 3D của Studio vẫn vẽ hộp chỉ có yaw.
- Điểm từ khung lân cận chưa lọc vật di chuyển không có chú thích.

## Tạo thêm donor (kho `source_bank/`)

`generate_source_bank.py` cắt mask từ ảnh gốc nuScenes: YOLO26n xác nhận đúng là xe (chỉ lớp car bắt buộc), SAM2.1-t tách
mask theo hộp chú thích + điểm LiDAR, rồi qua QC (che khuất, độ phủ LiDAR, mảnh vỡ, mờ). Kết quả ghi `OFFLINE_QC_REVIEW_ONLY`,
Studio tự đọc mọi thư mục con có `generation.json` trong `p1_p2/source_bank/` (không cần `approved_masks.json`).
Mask xấu thì ghi vào `quarantined.json` cạnh `generation.json` để loại. `source_bank/` không commit (đã có trong `.gitignore`).

```powershell
# cần torch (CPU được) + ultralytics >= 8.4 (8.3 không đọc được YOLO26); trọng số yolo26n.pt, sam2.1_t.pt trong <models>
python generate_source_bank.py --project ../source-tool/lidar-scene-studio --dataset <nuscenes-mini> `
  --models <models> --approved-bank <thư mục trống> --out source_bank --limit 1000 --max-attempts 1500
# trainval: --ds <bộ có cams>.json --dataset <nuscenes-meta> --version v1.0-trainval --out source_bank/tv06
```

Đo trên máy CPU: mini cho 136 mask car / 687 lần thử (~2,8 giây/lần, 33 phút); trainval06 cho 411 / 1.934 (80 phút). Lý do loại nhiều nhất: vật bị che (260),
YOLO không thấy xe khớp hộp (104), YOLO không chắc (72). Xem một tờ duyệt 12 mask đạt QC thì 4 mask còn mờ hoặc viền xấu,
nên vẫn cần người duyệt. Donor của trainval chỉ dùng được khi Studio mở đúng bộ dữ liệu đó.

## Kiểm thử (không cần nuScenes, trọng số hay CVAT)

```powershell
cd p1_p2
python test_integration.py --project ../source-tool/lidar-scene-studio
python test_strict_review.py --project ../source-tool/lidar-scene-studio
python test_occlusion.py --project ../source-tool/lidar-scene-studio
python test_ground_quality.py --project ../source-tool/lidar-scene-studio
```

Test dùng file duyệt mask tạm, không ghi vào `approved_masks.json`.
