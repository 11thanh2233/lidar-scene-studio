# LiDAR Scene Studio: chèn vật thể và mô phỏng thời tiết trong point cloud

Bộ công cụ cho bài tập lớn của nhóm Labelking: lấy điểm LiDAR của vật thể đã gán nhãn chèn vào scene khác kèm cuboid, mô phỏng mưa/sương, và đo hai chỉ số của đề: **tỉ lệ scene hợp lệ** và **số scene/giờ**.

Báo cáo tổng quan mọi kết quả: [docs/BAO_CAO_TONG_QUAN.md](docs/BAO_CAO_TONG_QUAN.md).

## Một nhân, hai bản

| Phần | File | Chạy |
|---|---|---|
| **Nhân** (thuật toán, dùng chung) | `core.py`, `insert.py`, `mesh.py`, `weather.py`, `validate.py`, `adapters.py`, `nd.py`, `cvatio.py` | không chạy riêng |
| **Bản local** "LiDAR Scene Studio": chạy lô, chấm, duyệt, đẩy sang CVAT trên máy | `app.py`, `app.html`, `tools.py`, `maps.py` | `python3 app.py` |
| **Bản web** "LiDAR Scene Studio": trang tĩnh, Python chạy trong trình duyệt | `web/`, `webapi.py` | máy chủ tĩnh bất kỳ trỏ vào `web/` |

Hai bản không gọi nhau và không cần nhau để chạy: bản local nhập thẳng các module của nhân; bản web mang theo một bản chép của nhân trong `web/py/` nên thư mục `web/` tự đứng được (triển khai Vercel: đặt Root Directory là `web`, không có bước build). Thuật toán chỉ sửa ở một chỗ, là các file nhân ở gốc; sau đó chạy `sh web/sync.sh` để chép sang `web/py/`. `python3 test_selfcheck.py` báo lỗi nếu `web/py/` lệch với nhân.

Không nằm trong repo: dữ liệu (`data/`), kết quả chạy (`runs/`, `out*/`) và dữ liệu thử của bản web (`web/dev-samples/`).

Tool nằm ở `A-001/source-tool/lidar-scene-studio/`. Các lệnh dưới đây giả định dữ liệu (`nuscenes-*`, `day13`, `day14-qc`, `.venv-mmdet3d`, `mmdet3d-ckpt`) nằm cạnh thư mục `A-001`, nên đường dẫn bắt đầu bằng `../../../`. Để chỗ khác thì sửa đường dẫn trong lệnh.

Chạy lại toàn bộ (cần `numpy`, `scipy`, `matplotlib`), seed 42:

```sh
sh run_all.sh                                                # 24 frame VinFast đã gán nhãn ở Day 13–14 -> out/
python3 -I adapters.py nusc --root ../../../nuscenes-mini --seg-root ../../../nuscenes-lidarseg-mini --map-root ../../../nuscenes-maps --out data/nusc.json
OUT=out_nusc PY="python3 -I" sh run_all.sh data/nusc.json    # 404 keyframe nuScenes v1.0-mini -> out_nusc/, khoảng 10 phút
# hiệu chỉnh mưa trên gói trainval06 (56 scene mưa thật + 29 scene khô ở Boston)
python3 -I adapters.py nusc --root ../../../nuscenes-trainval-meta --version v1.0-trainval --blob-root ../../../nuscenes-trainval06 --out data/nusc_tv06.json
python3 -I calib_rain.py --ds data/nusc_tv06.json --out out_rain
```

Mọi con số dưới đây do các lệnh đó sinh ra.

## Dùng bằng giao diện

```sh
python3 app.py     # rồi mở http://localhost:8932
```

**Bản ứng dụng cài đặt, không cần cài Python:** ở mục Releases của repo. Từ 0.6.0 chỉ có bản Windows vì GitHub Actions của repo không chạy được; khi workflow chạy, mỗi bản phát hành có `LiDAR-Scene-Studio-<phiên bản>-setup.exe` (Windows, cài không cần quyền admin), `.dmg` (macOS, kéo vào Applications) và `.AppImage` (Linux, cấp quyền chạy rồi mở). Bản không ký: lần mở đầu Windows SmartScreen và macOS Gatekeeper sẽ hỏi. Đóng cửa sổ là tắt. Đẩy tag `studio-v<phiên bản>` thì workflow `.github/workflows/release-studio.yml` dựng cả ba bản cài; dựng tay bằng `desktop/build_exe.ps1` (Windows) hoặc `desktop/build_unix.sh` (macOS, Linux), chi tiết ở [desktop/BUILD.md](desktop/BUILD.md). Khác với chạy `app.py`:

- Dữ liệu người dùng (bộ dữ liệu, lô, mô hình 3D nhập thêm, cài đặt, `app.log`) nằm ở thư mục dữ liệu người dùng (Windows `%LOCALAPPDATA%\LiDAR Scene Studio`, macOS `~/Library/Application Support/LiDAR Scene Studio`, Linux `~/.local/share/lidar-scene-studio`), không nằm cạnh mã. Lần mở đầu mất 1–2 phút. Chạy `app.py` từ mã nguồn vẫn dùng `data/`, `runs/` như cũ (đặt biến `STUDIO_HOME` để trỏ nơi khác).
- Thêm bộ dữ liệu ngay trong app (nút "Thêm bộ dữ liệu", chọn thư mục nuScenes), không cần gõ `adapters.py`.
- Cài đặt (bánh răng ở thanh bên): cách đọc câu lệnh của AI Prompter (mục AI: nhà cung cấp, model, mức suy nghĩ, khoá API; khoá lưu trong `settings.json` của thư mục dữ liệu, trang không đọc lại được), địa chỉ CVAT, giao diện sáng/tối, ngôn ngữ, token GitHub để tìm bản mới, và **phím tắt** (mục Phím tắt: bấm Đổi rồi bấm tổ hợp mới; trùng thì hai việc đổi phím cho nhau; lưu trong trình duyệt của app).
- Cho người mới: hướng dẫn nhanh lần đầu (F1 để xem lại), danh sách "Bắt đầu" 4 bước ở màn AI Prompter, bảng phím tắt (`?`), thông báo khi lô xong hoặc lỗi. Giao diện dùng chung cho cả `app.py` chạy bằng trình duyệt.
- Tiếng Việt và tiếng Anh: chọn ở bộ cài, ở màn chào lần đầu, hoặc trong Cài đặt. Một số phần vẫn chỉ có tiếng Việt: ghi chú của bản mô tả cảnh, báo cáo markdown xuất ra.
- Nhật ký lỗi (thanh bên): lỗi của app ghi bằng tiếng Anh ở `logs/errors.jsonl` trong thư mục dữ liệu; lọc, sao chép, xuất file zip (kèm đuôi `app.log` và thông tin máy, không kèm khoá hay token). Nút "Gửi" mở email cho nhóm phát triển khi `support.DEV_EMAIL` có địa chỉ; email không tự đính kèm được file, nên app xuất zip và mở thư mục để kéo vào thư.
- Thông tin (thanh bên): phiên bản, máy cần cài thêm gì (WebView2, Docker cho CVAT, khoá Claude, token GitHub), và kiểm tra bản mới. Repo riêng tư nên việc tìm bản mới cần token GitHub (Cài đặt > Cập nhật, quyền đọc Contents của repo này). Có token thì app tự tìm bản mới mỗi lần mở và chỉ báo khi có bản mới; tải bộ cài về `updates/` rồi chạy.
- Nút CVAT trên đầu trang: CVAT trên máy thì app kiểm tra Docker Desktop đã cài và đang chạy chưa, CVAT đã cài chưa (cài bằng `docker compose` từ bản phát hành mới nhất của CVAT vào `cvat/`), đã bật chưa, đã đăng nhập chưa, và có nút cho từng bước. CVAT online (mặc định `https://app.cvat.ai`): đăng nhập bằng tài khoản CVAT, app chỉ lưu token phiên (không lưu mật khẩu) trong `settings.json`; khi đó dữ liệu được gửi lên máy chủ CVAT đó.

Không cần gõ lệnh pipeline. Năm màn hình theo đúng thứ tự làm việc:

1. **AI Prompter** (gộp hai màn Dữ liệu và Tạo lô cũ): gõ cảnh cần tạo bằng lời (hoặc bấm một câu mẫu, hoặc một thẻ trong "Bộ dữ liệu đặc sắc" là các bản mẫu ở `scenarios/`); Studio đổi câu lệnh thành bản mô tả cảnh, dựng thử 3 cảnh (1 cảnh nếu cảnh nhiều frame), hiện 2D/3D trước và sau khi chèn kèm mã kiểm E1–E5 của từng vật; sửa JSON nếu cần, đặt tên và số cảnh rồi bấm "Tạo bộ dữ liệu". Mục "Nâng cao" giữ biểu mẫu tự chỉnh cũ (B0 hoặc P1, số vật, số scene, **lớp được chèn**, thời tiết, ưu tiên lớp hiếm, trộn scene bẫy). Cuối màn là bảng các lô đã tạo và bảng bộ dữ liệu trên máy (số khung hình, số nhãn theo lớp, có bản đồ hay không). Mỗi lô lưu ở `runs/<mã lô>/`.
2. **Kết quả**: tỉ lệ scene hợp lệ, mã lỗi, cân bằng lớp, kết quả người duyệt; so hai lô cạnh nhau; xuất file CVAT 3D và báo cáo. Nút **"Đẩy sang CVAT trên máy"** tạo thẳng một task 3D ở `http://localhost:8080` (point cloud + mọi cuboid, định dạng Datumaro 3D 1.0) qua REST, dùng phiên đăng nhập CVAT sẵn có của trình duyệt: không nhập mật khẩu, không lưu gì về tài khoản. Cần mở ứng dụng bằng `localhost` (không phải `127.0.0.1`) và đã đăng nhập CVAT trong cùng trình duyệt. CVAT ở địa chỉ khác trên máy: `python3 app.py --cvat http://localhost:<cổng>`. Mỗi cuboid mang thuộc tính `origin` = `real` hoặc `synthetic`: trong CVAT dùng Filters với `origin == synthetic` để chỉ xem vật chèn. Bộ dữ liệu có ảnh camera (nuScenes: 6 camera mỗi khung hình) thì task kèm ảnh làm ảnh bối cảnh; ảnh là ảnh thật nên không có vật chèn. Mỗi ảnh kèm file thông số camera `<ảnh>.json` (kiểu Supervisely: `meta.sensorsData.intrinsicMatrix` 3×3 và `extrinsicMatrix` 3×4 LiDAR → camera, lấy từ nuScenes qua `data/nusc.json`). CVAT từ 2.84 đọc file này và tự chiếu mọi cuboid lên ảnh, cập nhật ngay khi sửa cuboid; không cần vá CVAT. Với CVAT cũ hơn: `python3 tools.py cvat --bake` vẽ sẵn hình chiếu tĩnh lên ảnh (`tools.project_boxes`: vật thật nét xanh mảnh, vật chèn nét cam đậm kèm tên lớp).
3. **Duyệt**: người duyệt xem từng scene, kết luận, chọn lý do; kết quả ghi thẳng vào `runs/<mã lô>/reviews.csv` kèm thời gian. Mặc định duyệt mù (ẩn kết quả của máy). Có cùng ô "Kiểu xem" như màn Thử nhanh: 2D, hoặc 3D kèm khối low poly; vật lơ lửng hiện khe hở dưới đáy khối.
4. **Thử nhanh**: đổi tham số trên một scene và xem ngay. Khung **"Xuất sang CVAT"** ngay tại đây đẩy thẳng thứ đang xem thành một task trong CVAT trên máy, hoặc xuất `task.zip` + `annotations.zip`, không cần tạo lô: xuất scene đang xem với đúng tham số đang chọn; ở chế độ Đặt tay là mọi scene có vị trí đặt tay, nên một quỹ đạo qua nhiều frame ra thành một track. File của lần xuất gần nhất nằm ở `runs/quick/`. Chế độ **Đặt tay**: chọn lớp, bấm vào bản đồ (hoặc nhập x, y) để đặt vật đúng điểm đó; kéo chuột, nhập góc hoặc bấm "Xoay" để chọn hướng đầu vật; "Kiểu xem" đổi giữa 2D từ trên xuống và 3D phối cảnh (kéo chuột hoặc thanh trượt để xoay góc nhìn; 3D vẽ độ cao so với mặt đất tại chỗ nên điểm bấm trên nền cho đúng toạ độ x, y); phóng to, thu nhỏ bằng hai nút, Ctrl/⌘ + lăn chuột hoặc chụm hai ngón, ở cả 2D và 3D; trong 3D, ô "Dựng khối low poly" dựng những thứ có nhãn hoặc có trong bản đồ, không dựng nhà và cây: mỗi vật có nhãn là các ô vuông nhỏ gom từ chính điểm LiDAR trong hộp, kèm hình mờ theo lớp làm khung; vạch chia làn, dải phân cách, vạch qua đường lấy từ bản đồ; gờ thấp không nhãn (con lươn, bó vỉa, rào dưới 1,5 m) là khối thấp: vật chèn đạt màu xanh chanh, có lỗi màu đỏ, vị trí không đặt được là cột đỏ có dấu ✗; nền tô màu cho biết vùng đặt được; vị trí không đạt ghi rõ lý do. Nút "Lưu … thành lô" đưa các scene đã đặt tay sang Kết quả và Duyệt.
   - **Kho mẫu vật**: lưới mọi mẫu trong kho (điểm thật của một vật đã gán nhãn), lọc theo lớp, sắp theo số điểm hoặc khoảng cách. Bấm một mẫu để xem 3D: hộp nhãn, hướng đầu vật, phía cảm biến đã quét (mặt nào có điểm), tô theo độ cao hoặc cường độ phản xạ, kích thước, khe đáy hộp với mặt đất. "Đặt bằng mẫu này" chuyển sang Đặt tay và lần bấm kế tiếp chỉ dùng đúng mẫu đó (bỏ điều kiện khoảng cách và góc nhìn, luật đặt giữ nguyên; mẫu ở gần hơn chỗ đặt thì bỏ bớt điểm cho đúng mật độ). "Loại khỏi kho" ghi mã mẫu vào `data/<bộ>.exclude`; mọi lần chèn sau (Thử nhanh, lô, bản mô tả, MCP) bỏ qua mẫu đó, "Đưa lại vào kho" để hoàn tác. Mỗi vật đã chèn có nút "Xem mẫu nguồn".
   - **Đặt theo vùng**: chọn lớp, số lượng, vùng (cắt ngang trước xe, làn mình, làn ngược chiều, lề, bất kỳ chỗ nào trên đường), hướng, đi thành nhóm; máy dùng bộ đặt vật của bản mô tả cảnh cho frame đang xem và thêm kết quả thành các vị trí đặt tay để xoay hoặc bỏ từng cái.
   - **Nhập mô hình 3D (.obj)**: file tính bằng mét, trục x là hướng đầu, z hướng lên, tối đa 5 MB. Server chỉ giữ dòng `v` và `f`, từ chối số không hữu hạn, chỉ số mặt sai, kích thước ngoài 0,1–20 m và tên trùng một lớp có thật. Mô hình lưu ở `meshes/<tên>.obj`, dùng được ở Đặt tay, Đặt theo vùng và bản mô tả cảnh. Dựng sẵn: bò, trâu, chó, dê, hươu (chung một khung bốn chân, khác kích thước).

Ứng dụng gọi đúng các hàm của pipeline nên kết quả giống khi chạy script. Server chỉ nghe trên 127.0.0.1 và từ chối yêu cầu đến từ trang web khác. Lô 30 scene chiếm khoảng 60 MB; xoá lô bằng nút "Xoá" trong bảng.

Các script dưới đây vẫn dùng được để chạy lại toàn bộ thí nghiệm và sinh số liệu trong README này.

## Bản web: LiDAR Scene Studio

Thư mục [`web/`](web/) là một trang tĩnh chạy trọn trong trình duyệt: người dùng mở dữ liệu LiDAR của họ, đặt thêm vật trong khung 3D, rồi tải về file nhập được vào CVAT. Không có máy chủ xử lý; dữ liệu không rời máy người dùng.

```sh
sh web/sync.sh                                             # chép các module Python dùng chung vào web/py/
python3 -m http.server 8940 --bind 127.0.0.1 --directory web   # rồi mở http://localhost:8940 (thêm ?sample để mở cảnh mẫu)
```

Đưa lên máy chủ tĩnh bất kỳ (Vercel, GitHub Pages…): triển khai nguyên thư mục `web/` sau khi chạy `sync.sh`; `.vercelignore` đã loại `dev-samples/`.

**Dùng chung với bản máy bàn.** Phần tính toán là cùng một bộ file: `core.py`, `insert.py`, `mesh.py`, `validate.py`, `weather.py`, `adapters.py`. Bản web chạy chúng bằng Pyodide (Python biên dịch sang WebAssembly) trong một luồng nền. Sửa thuật toán ở các file đó rồi chạy lại `sh web/sync.sh` là cả hai bản cùng đổi. Riêng của bản web: `webapi.py` (mở dữ liệu người dùng, xuất), `web/worker.js` (chạy Python), `web/app.js` + `index.html` + `style.css` (giao diện, khung 3D bằng three.js). Trình duyệt không tải scipy (nặng thêm khoảng 14 MB): `core.py` khi đó dùng `nd.py`, bản numpy của 5 hàm `scipy.ndimage`; `test_selfcheck.py` so hai bên cho cùng kết quả.

| Định dạng đưa vào | Nhận biết bằng | Ghi chú |
|---|---|---|
| Zip CVAT 3D | `pointcloud/*.pcd`, kèm nhãn Datumaro 3D (`annotations/*.json`) trong cùng zip hoặc zip khác | Ảnh bối cảnh và file thông số camera trong `related_images/` đi theo nguyên vẹn. PCD ascii hoặc binary; chưa đọc PCD nén |
| KITTI | thư mục `velodyne/`, `label_2/`, `calib/` | Nhãn đổi từ hệ camera về hệ LiDAR bằng `Tr_velo_to_cam` và `R0_rect`. Xuất ra vẫn là zip CVAT 3D, chưa xuất ngược về KITTI |
| nuScenes gốc | `v1.0-*/sample_data.json` cạnh `samples/` | Dùng chung bộ đọc với bản máy bàn; có pose (làm được quỹ đạo) và ảnh 6 camera kèm thông số. Bảng của trainval rất lớn, chưa thử trong trình duyệt |
| File rời | các file `.pcd` / `.bin` | Không có nhãn nên chỉ đặt được vật từ mô hình 3D |

Xuất ra: `task.zip` (point cloud dạng PCD `x y z intensity`, ảnh, thông số camera), `annotations.zip` (Datumaro 3D 1.0, mỗi cuboid có thuộc tính `origin`, quỹ đạo có `track_id`), và khai báo nhãn để dán vào tab Raw của CVAT.

Giao diện theo kiểu studio của các công cụ chuyên dụng (tham khảo cách chia vùng của Rerun và Foxglove): thanh trên (bộ dữ liệu, ngôn ngữ, trợ giúp, xuất) · bảng trái (thư viện lớp vật có ô lọc, danh sách vật đã chèn kèm trạng thái hợp lệ) · giữa (thanh công cụ, khung 3D có bản đồ nhỏ nhìn từ trên, dòng thời gian) · bảng phải có 3 tab (Thuộc tính, Môi trường, Hiển thị) · thanh trạng thái (bộ máy Python, thông báo kèm nút Hoàn tác, toạ độ con trỏ, số điểm). Nền xám trung tính, một màu nhấn xanh, biểu tượng nét, không emoji; theo chế độ sáng/tối của hệ thống và đổi được ở tab Hiển thị; khung 3D luôn nền tối. Dưới 62rem các bảng xếp dưới khung 3D.

Thao tác: phím 1–9 hoặc bấm một lớp trong thư viện để cầm vật; bóng mờ báo trước chỗ đặt được kèm lý do; bấm để đặt, giữ và kéo để đặt kèm hướng; kéo vật để dời (thả vào chỗ không hợp lệ thì vật ở nguyên và có thông báo lý do). Chọn một vật thì tab Thuộc tính hiện trạng thái, X/Y/góc nhập bằng số, tư thế, chế độ tai nạn, khoảng cách tới xe, kích thước, số điểm, cùng các nút Tới vật / Nhân bản / Xoá. Tab Môi trường: mưa, sương mù, mô hình đơn giản, bụi nước sau xe; đổi là thấy ngay và hoàn tác được. Tab Hiển thị: tô màu theo độ cao / cường độ / một màu, cỡ điểm, hộp nhãn thật, vòng khoảng cách, bản đồ nhỏ, giao diện sáng/tối. Thanh công cụ: Chọn (V), Đặt vật (P), Quỹ đạo (L), nhìn phối cảnh / từ trên (T), về góc mặc định (H), tới vật (F), so sánh trước/sau (C), hoàn tác / làm lại. Dòng thời gian: về đầu, lùi, phát, tới, về cuối (phím `,` `.` Space), thanh kéo có vạch đánh dấu frame đã sửa, ô nhập số frame. Phím khác: Q/E xoay 15°, R xoay tự động, D nhân bản, Delete xoá, Esc thôi, Ctrl+Z / Ctrl+Shift+Z. Bảng trái còn có: tự đặt 3 vật, tự đặt cho mọi frame, chép sang frame sau, xoá hết trong frame. Lưu và mở "công thức" (file nhỏ ghi mọi vật đã đặt, thời tiết, seed), tự lưu phiên trong trình duyệt, tiếng Việt và tiếng Anh. Hộp thoại xuất có bảng rà soát từng vật rồi cho tải gói `lidar-scene-studio.zip` (gồm `task.zip`, `annotations.zip`, `labels.json`, `recipe.json` và hướng dẫn nhập), hoặc tải riêng `task.zip` và `annotations.zip`.

Đã thử: khởi động 1 giây khi đã có bộ đệm (lần đầu phải tải Python và numpy, khoảng 20 MB); đặt một vật 150–270 ms; mở zip CVAT thật 6 frame có 94 nhãn và 36 ảnh, đặt 3 vật, xuất, nhập lại vào CVAT 2.84: đủ 6 frame, thông số camera còn nguyên, 2 track cũ còn đủ, 3 vật mới mang `origin = synthetic`. Bộ đọc nuScenes thử trên nuScenes mini (404 frame); bộ đọc KITTI mới thử trên dữ liệu tự dựng theo đặc tả, chưa thử với KITTI thật.

Giới hạn của bản web: không có bản đồ nên "trên vùng lái được" là ước lượng hình học và mặc định không chặn; kho vật nguồn quét tối đa 60 frame; thông báo từ phần Python (lỗi, ghi chú dữ liệu) mới có tiếng Việt; bố cục màn hình hẹp mới thử bằng giả lập 375 px (không tràn ngang), chưa thử thao tác chạm trên điện thoại thật.

## Tình huống hiếm

Các tính năng cho ca hiếm, đều nằm ở màn **Thử nhanh**, chế độ **Đặt tay**, và lưu được thành lô (rẽ và quay đầu thì qua bản mô tả cảnh):

| Tính năng | Cách dùng | Cách làm | Giới hạn |
|---|---|---|---|
| **Quỹ đạo qua nhiều frame** | Nhập điểm đầu, điểm cuối, số frame; hoặc đánh dấu "Kéo trên bản đồ để vẽ quỹ đạo" rồi kéo | `insert.trajectory`: vật đi thẳng đều trong hệ toàn cục, đổi về hệ cảm biến của từng frame theo pose và thời điểm, nên chuyển động của xe đã được bù. Cả quỹ đạo dùng chung một mã `track` và một kích thước hộp; đẩy sang CVAT thành một track | Đặt tay chỉ đi thẳng, tốc độ đều; rẽ theo cung tròn thì qua bản mô tả cảnh (`motion.type = turn`, xem dưới). Mỗi frame có thể lấy một vật nguồn khác nhau (trừ lớp mô hình 3D). Cần pose từng frame (bộ VF không có) |
| **Vật từ mô hình 3D** | Chọn lớp `cow`, `buffalo`, `dog`, `goat`, `deer`; vật rơi `tire`, `cargo_box`, `branch`; xe kiểu Việt Nam `vendor_cart` (xe đẩy hàng rong), `motorcycle_cargo` (xe máy chở kiện hàng rộng 1,4 m), `motorcycle_long` (xe máy chở ống dài 5 m), `tricycle_cargo` (ba gác), `cyclo` (xích lô), `street_stall` (quán cóc), `wedding_tent` (rạp cưới), `sand_pile` (đống cát) (hoặc mô hình đã nhập) ở ô "Lớp vật chèn" | `mesh.py`: bắn lại chùm tia của chính scene đích (góc ngẩng từng vòng quét, bước góc phương vị) vào lưới tam giác. Che khuất và bóng xử lý như vật khác. Đặt file `meshes/<tên lớp>.obj` (mét, trục x = đầu, z = lên) để thêm lớp hoặc thay mô hình dựng sẵn | Mô hình dựng sẵn là hình học thô (ellipsoid, hộp, lăng trụ), đủ cho LiDAR 32 tia. Vật đứng yên tư thế, không cử động chân. Độ phản xạ là ước lượng. Vật rơi và xe kiểu Việt Nam chưa khớp với điểm quét thật vì không bộ LiDAR công khai nào có nhãn riêng cho chúng. Vật thấp (lốp nằm 0,22 m, cành cây 0,18 m) ở xa chỉ trúng 1–2 vòng quét |
| **Cảnh tai nạn** | Đánh dấu "Cảnh tai nạn: bỏ luật vị trí", chọn "Tư thế của vật" | `free`: bỏ kiểm tra trên đường, chồng vật, vật cản, chiều làn, chênh mặt đất; hướng nào cũng nhận. Vẫn giữ bám mặt đất, che khuất, không đè xe mang cảm biến. Tư thế nằm nghiêng / lật ngửa: xoay điểm quanh trục dọc thân (`insert.tip`), hộp đổi chỗ rộng ↔ cao | Điểm của vật lật là mặt cảm biến từng thấy khi vật đứng thẳng, chỉ xoay đi. Không có xe móp. Máy chấm gắn mã `I_free` và miễn E1, E2, E4, W8 cho các vật này |
| **Mưa to và bụi nước** | Thanh "Cường độ mưa" (5–150 mm/giờ) và "Bụi nước sau xe đang chạy" | Bụi nước (`weather.spray_points`): tia nào của scene xuyên qua khối bụi sau đuôi xe đang chạy thì có xác suất dội lại sớm từ trong khối đó. Xe đang chạy lấy từ thuộc tính `vehicle.moving` của nuScenes | Mưa được khớp và kiểm chứng trên mưa ban ngày ở Boston (một ngày, xem [báo cáo mưa](docs/rain-validation/BAO_CAO_CHUNG_MINH_MUA.md)); trên 30 mm/giờ là ngoại suy. Khối bụi là hình hộp với tham số ước lượng, chưa khớp dữ liệu thật |
| **Lỗi cảm biến** | Ô "Thời tiết" chọn "Lỗi cảm biến", chỉnh số vòng quét chết, góc bị che kín, số điểm ma | `weather.sensor_fault`: bỏ hẳn điểm của vài vòng quét (theo cột ring; bộ không có ring thì chia theo góc ngẩng 1,33°), bỏ mọi điểm trong một góc phương vị ngẫu nhiên (bùn, lá trên kính), thêm điểm ma mượn hướng tia có thật ở khoảng cách ngẫu nhiên trước bề mặt thật. Nhãn còn 0 điểm bị bỏ như với thời tiết | Không phải thời tiết và chưa khớp với dữ liệu lỗi thật: dùng làm phép thử chịu lỗi cho detector, không báo như mô phỏng đã kiểm chứng. Không gộp được với mưa/sương trong cùng một lô |

Thêm lớp hiếm có sẵn trong nuScenes (trẻ em, mảnh vỡ, xe đẩy, động vật, xe ưu tiên) bằng một bộ dữ liệu riêng, để `nusc.json` giữ 10 lớp và số liệu ở mục 3 không đổi:

```sh
python3 -I adapters.py nusc --root ../../../nuscenes-mini --seg-root ../../../nuscenes-lidarseg-mini --map-root ../../../nuscenes-maps --extra --out data/nusc_plus.json
```

Trên nuScenes mini, `nusc_plus.json` thêm 45 `pedestrian_child`, 13 `debris`, 75 `pushable`; không có động vật nào.

Khi đặt tay, nếu kho không có vật nguồn ở khoảng cách tương tự thì tool lấy vật nguồn ở gần hơn (tới 3 lần) rồi bỏ bớt điểm theo bình phương tỉ lệ khoảng cách. Vật nguồn được ưu tiên theo độ khớp mặt đất; ngưỡng chênh mặt đất nới theo khoảng cách (0,04·r, tối thiểu 0,5 m). Lớp người đi bộ nhận mọi hướng.

Đã thử (nuScenes mini, scene-0757, 6 frame liên tiếp, xe đứng yên): người chạy ngang đường 12 m và bò đi ngang 10 m, mưa 80 mm/giờ có bụi nước. Cả 12 vật đặt được, 6/6 scene hợp lệ, hộp của mỗi quỹ đạo giống nhau ở cả 6 frame; đẩy sang CVAT ra 2 track, frame đúng thứ tự thời gian.

### Bản mô tả cảnh (`scenespec.py`)

Thay vì đặt tay từng frame, viết một file JSON nói cảnh cần gì: chọn frame nào, vật gì, bao nhiêu, ở vùng nào so với xe, đứng yên hay di chuyển, thời tiết gì. `scenespec.py` chọn frame, tìm chỗ đặt được trong vùng đó và sinh ra đúng danh sách vị trí đặt tay của lô. Mọi vật vẫn qua `insert.fit` và checker; bản mô tả không có cách nào bỏ qua hai phép kiểm đó. Đây là phần AI sẽ viết khi tool chạy qua MCP (kế hoạch ở `docs/superpowers/`).

```sh
python3 scenespec.py                                                                                   # tự kiểm
python3 -I scenespec.py --ds data/nusc_plus.json --spec scenarios/gia-suc-qua-duong.json --preview 3   # thử 3 cảnh
python3 -I scenespec.py --ds data/nusc_plus.json --spec scenarios/gia-suc-qua-duong.json --run out/spec_gia_suc
```

| Trường | Ý nghĩa |
|---|---|
| `frames.where` | Lọc frame: `desc_any`, `desc_all`, `location` (khớp chuỗi con, không phân biệt hoa thường), `max_objects`, `has_labels`, `min_road_m2` |
| `frames.scenes`, `frames.length` | Số cảnh xin, số frame liên tiếp mỗi cảnh. Mỗi frame gốc chỉ dùng một lần; thiếu thì làm ít hơn và báo hụt |
| `objects[].label`, `count` | Lớp trong kho hoặc tên mô hình 3D; một số hoặc `[nhỏ, lớn]` mỗi cảnh. Cảnh không đạt số nhỏ thì bị bỏ |
| `objects[].where` | `zone`: `ego_lane`, `oncoming_lane`, `road`, `roadside`, `crossing`, `anywhere` (bỏ luật vị trí). `range`: khoảng cách tới xe. `side`: `left`, `right`, `any` |
| `objects[].where.hidden_by` | `{"label": [lớp], "visible": [nhỏ, lớn]}`: chỉ đặt trong bóng (nhìn từ cảm biến) của một vật thật đứng yên thuộc các lớp đó (`moving` sai; bộ không có trường này thì nhận mọi hộp), quá mặt xa của vật che 0,2–3 m, nới 0,6 m mỗi mép; giữ vị trí có phần điểm còn thấy sau che khuất trong khoảng xin (mặc định 25–70%; sàn 25% của `fit` vẫn giữ) |
| `objects[].heading` | `along`, `against`, `across`, `random`, hoặc góc radian |
| `objects[].group.spacing` | Đặt cả nhóm: mỗi thành viên cách thành viên gần nhất trong khoảng này |
| `objects[].motion` | `static`, `cross`, `along` kèm `speed` (m/giây): đi thẳng đều theo hướng đầu qua các frame của cảnh. `turn` kèm `speed` và `angle` (radian, dương = rẽ trái, 3,14 = quay đầu): đi trên cung tròn, hướng đầu xoay đều cả đoạn; vật đang rẽ đi qua nhiều làn nên được bỏ luật chiều làn (như `contra`), mọi luật khác giữ, cả đường đi phải nằm trên đường |
| `weather` | Đúng tham số của mục Nâng cao ở AI Prompter, thêm `model: sensor` với `rings`, `sector`, `ghosts`. `objects` để trống thì lô chỉ áp thời tiết |

Đã chạy trên `nusc_plus.json` (ngày 2026-12-04):

| Bản mô tả | Xin | Được | Vật | Hợp lệ theo checker | Thời gian |
|---|---|---|---|---|---|
| `scenarios/gia-suc-qua-duong.json`: 2 đến 4 con trâu đi thành nhóm băng ngang đường, 1 m/giây, cảnh 8 frame | 12 cảnh | 12 cảnh, 96 frame, 27 con | 214 trên 216 lượt đặt | 96/96 frame | 51 giây |
| `scenarios/mua-trong-pho.json`: mưa 25 mm/giờ có bụi nước, không chèn vật | 40 frame | 40 frame | 0 | không áp dụng | chưa đo |
| `scenarios/tre-em-sau-xe-do.json`: một trẻ em (`pedestrian_child`) khuất sau ô tô, xe tải hoặc xe buýt đang đỗ, lộ 25–70%, chạy cắt ngang 2,5 m/giây, cảnh 6 frame | 20 cảnh | 3 cảnh trên `nusc_plus.json` (chỉ 10 scene, 60 đoạn); **20 cảnh, 120 frame** trên `nusc_tv06_extra.json` (85 scene, 510 đoạn) | 1 mỗi cảnh | thử nghiệm (preview) | 3,5 phút trên `nusc_tv06_extra` |

Giới hạn:

- Không có bản đồ (VF) thì làn xe là dải thẳng 3,5 m trước xe và vùng lái được là ước lượng hình học; báo cáo ghi rõ điều này.
- Bộ không có vị trí xe theo frame (VF) chỉ làm được cảnh một frame; `frames.length > 1` hoặc `motion` bị từ chối kèm lý do.
- Một vật đi qua nhiều frame bị bỏ nếu có frame trượt vì lý do khác che khuất. Ở bản mẫu gia súc, 15 trên 27 đoạn ứng viên đã thử bị bỏ vì vậy (vật khác đi cắt qua đường của con trâu, hoặc mép đường).
- `heading: against` bỏ luật chiều làn cho riêng vật đó (trường `contra` của vị trí đặt tay); mọi luật khác vẫn giữ.
- Hướng trục tiến của bộ VF (`-y`) nhận theo tên bộ dữ liệu; bộ khác ghi trường `forward` vào `dataset.json`.
- `hidden_by` cho cảnh "trẻ em chạy ra từ sau xe đỗ" có tỉ lệ đặt được thấp: chỉ khoảng 26% ô trong bóng của xe đỗ cho đường chạy không đâm vào chính chiếc xe hay xe đỗ khác, kho chỉ có 17 mẫu trẻ em (`nusc_plus`). Bỏ cuộc sau 20 × (1 + số cảnh đã đạt) đoạn hỏng liên tiếp, nên bản mô tả hiếm nhưng làm được vẫn chạy hết ứng viên.
- Vật rơi thấp chỉ đặt được ở gần: trên một frame nuScenes, lốp nằm (cao 0,22 m) nhận 22 điểm ở 8 m, 7 điểm ở 16 m, 0 điểm từ 20 m; thùng hàng 0,45 m còn 5 điểm ở 20 m. Dưới 5 điểm thì `fit` loại (lý do ghi là `occluded`). Hai bản mẫu vật rơi vì thế đặt trong 6–18 m.
- `motion.type = turn` cần chỗ: quay đầu 3 m/giây qua 6 frame là cung 7,5 m, bán kính 2,4 m, nên đường phải rộng khoảng 2 làn; cả đường đi phải nằm trên đường (`path_off_road`).

### Cả một bộ dữ liệu tình huống Việt Nam (`collection.py`)

nuScenes chỉ có Boston và Singapore. Lệnh này tạo một bộ dữ liệu hoàn chỉnh gồm 15 loại tình huống hay gặp ở Việt Nam, thay vì từng lô một tình huống:

```sh
python -I collection.py --ds data/nusc_plus.json --recipe collections/viet-nam.json --scenes 200 --out out_vn
```

- **Tình huống** (`collections/viet-nam.json`, sửa được tỉ trọng): xe máy dày đặc, xe máy trong mưa rào, người băng qua dòng xe máy, xe máy ngược chiều, hàng rong, xe máy chở hàng cồng kềnh và chở ống dài, ba gác và xích lô, quán cóc lấn đường, rạp cưới, đống cát, trâu qua đường, chó chạy ngang, trẻ em sau xe đỗ, vật rơi, ô tô quay đầu. Danh sách và tỉ trọng do nhóm chọn, chưa dựa trên thống kê giao thông.
- **Ra** `dataset.json` (mỗi frame có `situation`, `split`, `clip`), `index.csv`, `dataset_card.md` (từng tình huống xin bao nhiêu, được bao nhiêu, hụt vì sao).
- **Đem đi train**: `python -I tools.py train --ds out_vn/dataset.json --out out_vn_train` (giữ nguyên cách chia).
- **Chia train/val theo cảnh nền**; mỗi tập chỉ lấy vật quét thật trong cảnh nền của chính nó. Cảnh có frame dính mã E bị bỏ cả cảnh.
- **Nền chỉ lấy ở Boston** vì đi bên phải như Việt Nam. Muốn bộ khác thì viết công thức khác, không phải sửa code.

Giới hạn: chỉ tình huống là của Việt Nam, còn mặt đường, nhà cửa và xe nền vẫn của Boston. Mô hình 3D là hình học thô, chưa đối chiếu với scan thật, và dùng chung ở cả hai tập. Mới chạy trên bộ giả (40 cảnh xin, 37 được, 64 frame, 0 mã E); **chưa chạy trên nuScenes thật và chưa đo có giúp detector hay không**. Các lớp mới chưa có trong phần ghép ảnh camera (`p1_p2`).

### Độ hiếm đo bằng số (`rarity.py`)

Tên cảnh nói "hiếm" chưa chứng minh được gì. `rarity.py` chia mọi vật thành ô **lớp × khoảng cách × hướng so với làn × mức lộ × tư thế**, đếm tần suất của từng ô trên dữ liệu thật, rồi xem vật chèn (chỉ vật thuộc scene hợp lệ, E1–E5) rơi vào ô hiếm tới đâu. Ô hiếm = ô chiếm dưới 0,1% số vật thật (14 trên 14.217 nhãn của `nusc_plus.json`), kể cả ô dữ liệu thật không có vật nào. Cột "bỏ lớp" tính lại khi bỏ cột lớp: lớp mới (trâu) luôn "hiếm", cột này cho biết **tình huống** của nó có hiếm không.

```sh
python3 -I rarity.py --real data/nusc_plus.json --gen out/spec_gia_suc/ins/dataset.json --checks out/spec_gia_suc/checks.csv --out out/spec_gia_suc/rarity.md
```

Đo trên nuScenes mini (ngày 2026-12-04, mọi lô đều 100% scene hợp lệ E1–E5):

| Lô | Vật chèn | Trong ô hiếm | Trong ô hiếm, bỏ lớp |
|---|---|---|---|
| Nhãn thật (mốc) | 14.217 | 6,9% | 0,8% |
| P1 ngẫu nhiên, 404 frame × 3 vật | 1.204 | 29,2% | 0,5% |
| Trâu qua đường (`gia-suc-qua-duong`, 12 cảnh × 8 frame) | 214 | 100% | 0% |
| Trẻ em sau xe đỗ (`tre-em-sau-xe-do`, 3 cảnh × 6 frame) | 15 | 80% | 0% |
| Ô tô ngược chiều trên làn mình (`xe-nguoc-chieu`, 30 cảnh) | 30 | 53,3% | 23,3% |
| Xe máy đi dày đặc (`xe-may-day-dac`, 30 cảnh, 7 xe mỗi cảnh) | 210 | 52,4% | 0% |
| Ô tô quay đầu (`xe-quay-dau`, xin 20 được 13 cảnh × 6 frame) | 77 | 15,6% | 0% |

Đọc bảng:

- Phần lớn "độ hiếm" hiện nay đến từ **lớp** (trâu, trẻ em, lớp mô hình 3D), không đến từ **tình huống**. Bỏ cột lớp thì trâu và trẻ em rơi vào đúng các ô phổ biến của dữ liệu thật (10–20 m, ngoài làn, lộ gần hết, đứng).
- Bản mẫu duy nhất hiếm cả về tình huống là ô tô ngược chiều (23% vật nằm trong ô hiếm khi bỏ lớp).
- P1 ngẫu nhiên có 29% vật trong ô hiếm chỉ vì ghép lớp hiếm với khoảng cách lạ; về tình huống thì còn phổ biến hơn dữ liệu thật (0,5% so với 0,8%).

Giới hạn:

- Mức lộ của vật thật là `visibility` của nuScenes (đo trên 6 camera), của vật chèn là phần điểm LiDAR còn thấy sau che khuất. Cùng thang 4 mức nhưng khác cảm biến.
- Hướng so với làn lấy từ đa giác `lane` của bản đồ, tính thô như `core.wrong_way`. Bản đồ nuScenes không vẽ làn trong ngã tư, nên 75% nhãn thật và phần lớn vật băng qua đường rơi vào "ngoài làn". Cột này chưa phân biệt được "băng ngang ở ngã tư".
- Trẻ em sau xe đỗ chỉ lộ 25–70% ở frame đầu; qua 6 frame em chạy ra nên 73% lượt nhìn thấy là lộ 80–100%.
- Bộ không có bản đồ (VF) thì cột hướng là "?" cho mọi vật.
- Đo theo từng vật ở từng frame: chưa thấy được độ hiếm của **cả cảnh** (7 xe máy sát nhau) hay của **chuyển động** (một xe đang quay đầu). Hai bản mẫu đó vì thế ra 0% khi bỏ lớp dù tình huống hiếm thật.
- Ô tô quay đầu: nửa sau cung quay ngược chiều làn nên checker gắn cảnh báo W8 cho 4 lượt (chỉ là cảnh báo; vật đang rẽ được bỏ luật chiều làn lúc đặt).
- Ngưỡng 0,1% và cách chia ô là lựa chọn của nhóm, chưa hỏi mentor.

### Đặt vật cạnh một vật thật (`where.near`)

`"near": {"label": ["car"], "max_m": 2}`: chỉ đặt vật cách mép một vật thật thuộc các lớp đó không quá `max_m`. Mục đích: đặt vật vào bối cảnh hợp lý hơn (trẻ em cạnh xe đỗ thay vì đứng một mình giữa đường), vì README mục "trẻ em chèn" nghi bối cảnh là một lý do detector khó nhận ra vật chèn. Vật vẫn qua đủ các phép kiểm như mọi vật khác. Ví dụ: `scenarios/tre-em-canh-xe-do.json` (xem thử 3/3 cảnh trên nuScenes mini). **Chưa đo** detector có nhận ra trẻ em đặt kiểu này tốt hơn không.

### Từ chỗ thiếu dữ liệu và chỗ detector bỏ sót ra bản mô tả cảnh (`rarity.py gaps|failures`)

```
python -I rarity.py gaps --real data/nusc_plus.json --min 20 --top 20 --out specs/gaps
python -I rarity.py failures --det out_det/p1_s42 --min 5 --out specs/fail     # thư mục nhánh của detcheck.py
```

- `gaps`: các ô (lớp × khoảng cách × hướng so với làn × mức lộ, đứng thẳng) có ít hơn `--min` vật thật, ít nhất trước; mỗi ô thành một bản mô tả cảnh chèn đúng 1 vật vào đúng ô đó (mức lộ thấp = `hidden_by`). Hướng so với làn chỉ xét cho phương tiện.
- `failures`: gộp vật thật mà detector của `detcheck.py` bỏ sót theo ô, xếp theo tỉ lệ sót.
- Mọi bản mô tả sinh ra đều qua được bước kiểm của `scenespec.py`. Một số ô thật sự khó đặt (người đi bộ > 40 m bị che 20–40%, ô tô cắt ngang trong 10 m bị che): scenespec trả 0 scene kèm lý do, không ép.
- `failures` mới thử trên detection giả (coi như detector thấy mọi vật trong 25 m) vì máy này không có kết quả detcheck; kết quả xếp đúng các ô xa lên đầu.

### Dùng từ Claude Code hoặc Codex (MCP)

`mcp_server.py` cho Claude Code hoặc Codex gọi Studio: người dùng gõ một câu như "Tạo cho tôi 1 bộ dataset với cảnh trâu bò đi qua đường", AI xem bộ dữ liệu, viết bản mô tả cảnh, thử, sửa, chạy lô, báo tiến độ và trả đường dẫn gói CVAT. Mọi thứ chạy trên máy; AI chỉ nhận số liệu tóm tắt (và ảnh nhìn từ trên xuống nếu tự xin), không nhận point cloud.

Cần `uv` (nó tự cài thư viện `mcp` vào môi trường riêng của file, không đụng python của dự án):

```sh
claude mcp add lidar-scene-studio -- uv run /đường/dẫn/A-001/source-tool/lidar-scene-studio/mcp_server.py
```

Codex, thêm vào `~/.codex/config.toml`:

```toml
[mcp_servers.lidar-scene-studio]
command = "uv"
args = ["run", "/đường/dẫn/A-001/source-tool/lidar-scene-studio/mcp_server.py"]
```

Studio (`app.py`) chưa chạy thì MCP tự bật nó lên thành tiến trình riêng, nên lô vẫn chạy tiếp khi đóng phiên AI và hiện trong màn Kết quả. Python để chạy `app.py` phải có numpy và scipy; MCP tự tìm, hoặc đặt `STUDIO_PYTHON=/đường/dẫn/python3`. Nhật ký của lần tự bật ở `runs/app.log`.

Mọi lời gọi MCP (bắt tay, tool nào, tham số, thời gian, lỗi, kết quả rút gọn, các lời gọi HTTP xuống Studio) ghi vào `runs/mcp_calls.jsonl`, mỗi message một dòng JSON, quá 5 MB thì đổi thành `.jsonl.1`. Xem ở màn **Nhật ký MCP** của Studio (`/#mcp`): thống kê theo tool, lọc theo phiên, tool, chỉ lỗi, tự cập nhật mỗi 2 giây.

| Tool | Việc |
|---|---|
| `list_datasets`, `describe_dataset` | Các bộ dữ liệu; số vật nguồn mỗi lớp, mô hình 3D, có bản đồ, có vị trí xe, các từ trong mô tả scene |
| `spec_reference` | Từ vựng của bản mô tả cảnh và các bản mẫu trong `scenarios/` |
| `find_frames`, `describe_frame` | Frame khớp điều kiện; một frame bằng số (vật có sẵn, đường và chỗ trống phía trước, số ô mỗi vùng), tuỳ chọn kèm ảnh |
| `preview_spec` | Biên dịch thử vài cảnh, trả lỗi hoặc vị trí đặt và lý do loại |
| `start_dataset`, `get_status`, `list_runs` | Chạy lô; giai đoạn, phần trăm, chờ tối đa 50 giây mỗi lần hỏi; kết quả khi xong |
| `export_dataset` | Gói CVAT 3D, báo cáo, `dataset_card.md`; trả đường dẫn trên máy |

### AI Prompter: câu lệnh → bản mô tả cảnh (`prompter.py`, `assistant.py`)

Chọn cách đọc câu lệnh ở Cài đặt > AI. Mọi cách đều chỉ gửi câu lệnh và tóm tắt bộ dữ liệu (tên lớp, số mẫu, từ mô tả scene), không gửi point cloud; bản mô tả vẫn qua `validate_spec`, `insert.fit` và checker như mọi đường khác.

| Cách | Cần gì | Ghi chú |
|---|---|---|
| Không dùng AI (mặc định) | không | Khớp từ khoá tiếng Việt có dấu và tiếng Anh: vật, số lượng ("3 xe tải", "vài", "đàn"), số cảnh, mưa/sương/lỗi cảm biến, vị trí (qua đường, lề đường, trên làn, ngược chiều, sau xe, lật); ghép với bản mẫu gần nhất khi trùng từ khoá. Câu lệnh lạ thì báo chưa hiểu. |
| Ollama | Ollama trên máy | Miễn phí; dùng API gốc của Ollama (`format: json`, tắt suy nghĩ, `num_ctx` 16384). Máy không có GPU thì rất chậm: thử gemma4 8B trên CPU của máy dev quá 10 phút một câu lệnh. |
| Claude Code, Codex CLI | đã cài và đăng nhập | Gọi `claude -p` / `codex exec -`, tính vào gói của người dùng. Chưa thử được: máy dev không cài hai CLI này. |
| Claude, OpenAI, Gemini | khoá API | Danh sách model đọc từ `/models` của từng nhà cung cấp (Claude kèm mức suy nghĩ model nhận). Gemini dùng cổng tương thích OpenAI. Claude có thêm "Chế độ kỹ": vòng lặp công cụ của `assistant.py`, chậm hơn. |
| Nhà cung cấp khác | địa chỉ API kiểu OpenAI, khoá | `/models` và `/chat/completions`. |

Model được gọi một lần để viết bản mô tả, máy dựng thử ngay; lỗi hoặc không đặt được vật thì gửi lý do để model sửa, tối đa 2 lần. Đo trên máy dev (`nusc.json` mini): cách không dùng AI ra cảnh thử trong khoảng 13 giây khi kho vật đã dựng sẵn (app dựng kho lúc mở, lần đầu mất khoảng 90 giây); thẻ bộ đặc sắc dưới 3 giây với cảnh một frame. Chưa đo với API trả tiền.

```sh
ANTHROPIC_API_KEY=... python3 app.py          # chưa chọn gì ở Cài đặt > AI mà có khoá thì dùng Claude như bản trước
STUDIO_MODEL=claude-opus-5-5 STUDIO_EFFORT=medium   # mặc định cho trường hợp đó
python3 prompter.py                            # tự kiểm bộ đọc không AI và vòng sửa với model giả, không gọi mạng
python3 assistant.py                           # tự kiểm vòng lặp công cụ với API giả, không gọi mạng
```

Trong Studio, màn **AI Prompter** có "Bộ dữ liệu đặc sắc": bấm một bản mẫu để dựng thử, sửa JSON nếu cần, rồi "Tạo bộ dữ liệu". Trang kết quả của lô hiện câu yêu cầu gốc, bảng yêu cầu so với thực tế và bản mô tả đã dùng. Mỗi lô kèm `dataset_card.md`.

Năm bản mẫu (`scenarios/`), thử 3 cảnh đầu trên `nusc_plus.json` đều đặt đủ: gia súc qua đường (trâu đi nhóm, cảnh 8 frame), mưa trong phố (chỉ thời tiết), xe tải lật chắn làn trong sương, đám đông qua ngã tư trong sương, ô tô đi ngược chiều trên làn mình. Sáu bản mẫu thêm sau, cũng đặt đủ 3/3 cảnh thử: xe máy đi dày đặc (5–10 chiếc theo nhóm), xe hàng rong ở mép đường cùng xe máy chở hàng cồng kềnh, vật rơi trên làn (lốp, thùng hàng), cành cây gãy chắn làn sau mưa, ô tô quay đầu ngay trước xe (cảnh 6 frame), lỗi cảm biến (chỉ áp lỗi, không chèn vật). Bản "xe ngược chiều rẽ trái cắt ngang" đã thử và bỏ: 0/3 cảnh trên mini, phần lớn vị trí ở làn ngược chiều trượt luật trên đường hoặc đường rẽ ra khỏi đường. Trên VF: bản gia súc bị từ chối vì VF không có vị trí xe theo frame; bản xe tải lật không đặt được vì kho VF chỉ có 7 xe tải; điều kiện lọc theo mô tả scene bị bỏ qua kèm ghi chú.

### Nguồn dữ liệu có thể mở rộng (tra cứu ngày 2026-12-02, chưa tải bộ nào)

Không bộ LiDAR lái xe công khai nào đã kiểm tra có lớp riêng cho bò hay trâu; gần nhất là lớp `animal` chung, không công bố số lượng theo loài. Vì vậy trâu bò đi theo hướng mô hình 3D.

| Mục đích | Nguồn | Ghi chú |
|---|---|---|
| Động vật | [Zenseact Open Dataset](https://zod.zenseact.com/annotations/) | Có lớp `Animal`; CC BY-SA 4.0, dùng thương mại được; xin qua email |
| Động vật, cao tốc | [MAN TruckScenes](https://registry.opendata.aws/man-truckscenes/) | Lớp `animal`, có mưa, sương, tuyết; cùng định dạng nuScenes; CC BY-NC-SA 4.0 |
| Động vật | [Argoverse 2 Sensor](https://argoverse.github.io/user-guide/datasets/sensor.html) | Lớp `ANIMAL` (vật lớn) và `DOG`; phi thương mại |
| Động vật trong nuScenes đủ bộ | lớp `animal` | 787 hộp trên toàn bộ trainval (0,07%), theo [bảng thống kê](https://tillbeemelmanns.github.io/trustworthy_ai/data/data_card_nuScenes.pdf); mini không có |
| Mô hình bò | [Quaternius Cow](https://poly.pizza/m/5XSc2Fka3F) | CC0 |
| Mô hình trâu | [Water Buffalo, kenchoo](https://sketchfab.com/3d-models/water-buffalo-124c4dec50a144489158eda878017f8c) | CC Attribution, 30,2 nghìn tam giác |
| Khớp bụi nước | [SemanticSpray](https://semantic-spray-dataset.github.io) | Bộ duy nhất gán nhãn bụi nước, VLP-32C, CC BY 4.0, vài GB |
| Khớp mưa theo mm/giờ | [DENSE Point Cloud De-Noising](https://github.com/rheinzler/PointCloudDeNoising) | Buồng mưa 15/33/55 mm/giờ, sương 10–100 m; cần đăng ký |
| Khớp mưa to | [LIBRE](https://ar5iv.labs.arxiv.org/html/2003.06129) | Buồng mưa 30 và 80 mm/giờ, có cả HDL-32E (cảm biến của nuScenes) |
| Tai nạn | [DeepAccident](https://deepaccident.github.io/data.html) | Mô phỏng CARLA, LiDAR 32 kênh; khoảng 313 GB, giấy phép chưa rõ |
| Tai nạn thật | [TUMTraf-A](https://arxiv.org/abs/2508.14567) | 10 vụ va chạm trên cao tốc, LiDAR đặt ven đường; CC BY-NC-SA 4.0 |

Chưa tìm thấy bộ LiDAR mưa nhiệt đới nào, và chưa có bộ tai nạn thật quay từ xe.

## 1. Thị trường đã có gì

Chưa có một công cụ dùng ngay cho đúng bài toán của đề (chèn lên scan thật + chấm "scene hợp lệ" + thời tiết + provenance). Có các mảnh rời, và bộ này ghép ý tưởng của chúng lại:

| Nhóm | Ví dụ | Hoạt động thế nào | Tận dụng được gì |
|---|---|---|---|
| GT-sampling trong framework detector | OpenPCDet, MMDetection3D | Dán vật ở đúng toạ độ cũ, chỉ loại khi chồng hộp trên BEV | Làm **baseline B0** (`insert.py --mode b0`) |
| Copy-paste có ngữ cảnh | [Real3D-Aug](https://ar5iv.labs.arxiv.org/html/2206.07634), [D-Aug](https://arxiv.org/html/2404.11127v1), [LiDAR-EDIT](https://arxiv.org/html/2412.00592v2) | Xoay vật quanh cảm biến, tìm vùng đường để đặt, xử lý che khuất; LiDAR-EDIT dùng mô hình sinh để vá nền | Quy tắc đặt vật của **pilot P1**. Code nghiên cứu gắn với KITTI/SemanticKITTI hoặc cần GPU |
| Benchmark thời tiết | [3D_Corruptions_AD](https://github.com/thu-ml/3D_Corruptions_AD), [Robo3D](https://ar5iv.labs.arxiv.org/html/2303.17597), [mô hình sương Hahner](https://ar5iv.labs.arxiv.org/html/2108.05249) | Suy giảm theo khoảng cách + tán xạ ngược, 3–5 mức nghiêm trọng | Công thức và dải tham số của `weather.py`. Chúng không đếm lại điểm cho nhãn và không chèn vật |
| Simulator | CARLA, [Isaac Sim RTX Lidar](https://docs.isaacsim.omniverse.nvidia.com/4.5.0/sensors/omni_sensors_docs/lidar_extension.html) | Dựng cảnh ảo hoàn toàn. Isaac Sim mới có mô hình mưa; theo [một báo cáo trên diễn đàn NVIDIA](https://forums.developer.nvidia.com/t/fog-and-volumetrics-do-not-affect-lidar-sensor-rtx-lidar-in-isaac-sim-rviz2/328503), sương thể tích không tác động lên point cloud | Không sửa được scan thật, là hướng của đề N3-09A |
| Dataset tổng hợp lớp hiếm | [RareBoost3D](https://arxiv.org/html/2510.10876v1) | Sinh sẵn dữ liệu ảo giàu lớp hiếm | Chỉ để tham khảo |

Chưa kiểm tra giấy phép và tình trạng bảo trì của từng repo. Nghiên cứu nền đầy đủ hơn: [../reports/Chèn vật thể và thời tiết LiDAR.md](../reports/Chèn%20vật%20thể%20và%20thời%20tiết%20LiDAR.md).

## 2. Các phần mềm trong thư mục này

Mọi tool đọc và ghi cùng một định dạng `dataset.json` (đường dẫn `.bin` + danh sách cuboid), nên đầu ra của tool này là đầu vào của tool kia.

| File | Việc | Lệnh |
|---|---|---|
| `adapters.py` | Đưa dữ liệu VF hoặc nuScenes về `dataset.json` | `python3 adapters.py vf ...` / `nusc ...` |
| **`insert.py`** | **Tool chính**: chèn vật, hai chế độ `b0` và `p1`, ghi `manifest.jsonl` có provenance | `python3 insert.py --ds data/vf.json --out out/p1 --mode p1 --k 3` |
| `mcp_server.py` | Cho Claude Code / Codex gọi Studio qua MCP | `claude mcp add lidar-scene-studio -- uv run $PWD/mcp_server.py` |
| `assistant.py` | Ô câu lệnh trong Studio: vòng lặp công cụ Claude Messages API qua urllib | `python3 assistant.py` (tự kiểm, không gọi mạng) |
| `scenespec.py` | Bản mô tả cảnh -> vị trí đặt tay: chọn frame, đặt theo vùng, theo nhóm, theo quỹ đạo, khuất sau vật đỗ | `python3 scenespec.py --ds data/nusc_plus.json --spec scenarios/gia-suc-qua-duong.json --preview 3` |
| `validate.py check` | Checker "scene hợp lệ" với mã E (chặn) và W (cảnh báo) | `python3 validate.py check --ds out/p1/dataset.json` |
| `validate.py real` | Tỉ lệ cờ trên nhãn thật, tức mức báo nhầm nền của checker | `python3 validate.py real --ds data/vf.json` |
| `validate.py traps` | Sinh scene bẫy có lỗi chèn sẵn + đáp án `MANIFEST.csv` | `python3 validate.py traps --ds out/p1/dataset.json --out out/traps` |
| `weather.py apply` | Mưa, sương, hoặc bỏ điểm đều; đếm lại điểm và bỏ nhãn 0 điểm | `python3 weather.py apply --ds ... --model fog --v 50` |
| `weather.py stress` | Bảng "nhãn sống sót" theo khoảng cách cho 13 mức thời tiết | `python3 weather.py stress --ds data/vf.json --out out/stress` |
| `tools.py balance` | Phân bố lớp × khoảng cách trước và sau khi chèn | xem `run_all.sh` |
| `tools.py cvat` | Xuất task CVAT 3D (`task.zip`) + nhãn Datumaro 3D (`annotations.zip`) | `python3 tools.py cvat --ds out/p1/dataset.json --out out/cvat_p1` |
| `tools.py train` | Xuất thành bộ train detector theo định dạng custom dataset của OpenPCDet (`trainset.py`): điểm, nhãn, train/val, cấu hình đã điền lớp, hướng dẫn. Bỏ frame dính mã E, nhãn không có điểm và frame không còn nhãn; xoay để trục x là hướng xe tiến. Trong app: màn Bộ dữ liệu, nút **Xuất bộ train**. Đã đọc lại được theo mô tả định dạng của họ, chưa train thử bằng OpenPCDet | `python -I tools.py train --ds out_vn/dataset.json --out out_vn_train` |
| `tools.py review` | Trang duyệt mù cho người: ảnh, kết luận, lý do, bấm giờ, xuất CSV | mở `out/review/index.html` qua một web server |
| `tools.py score` | Ghép CSV người duyệt với checker và đáp án bẫy | `python3 tools.py score --csv review.csv --checks out/traps/checks.csv --answer out/traps/MANIFEST.csv` |
| `tools.py report` | Bảng baseline → pilot | xem `run_all.sh` |
| `maps.py` | Đọc nuScenes map expansion: vùng lái được, vỉa hè, hướng làn (không cần devkit) | được `core.ground()` gọi khi dataset có bản đồ |
| `tools.py offroad` | Tỉ lệ vật có tâm nằm ngoài vùng lái được của bản đồ | `python3 tools.py offroad --ds out_nusc/b0/dataset.json --synthetic-only` |
| **`app.py` + `app.html`** | **Ứng dụng web cho trọn quy trình** (xem mục "Dùng bằng giao diện") | `python3 app.py` rồi mở http://localhost:8932 |
| `calib_rain.py` | So mưa mô phỏng với scene mưa thật của nuScenes, theo từng scene | `python3 calib_rain.py --ds data/nusc_tv06.json --out out_rain` |
| `mesh.py` | Vật nguồn từ mô hình 3D (bò, trâu, chó, dê, hươu, lốp, thùng hàng, cành cây, xe hàng rong, xe máy chở hàng dựng sẵn, hoặc `meshes/*.obj`): bắn chùm tia của scene vào lưới tam giác | `python3 mesh.py` (tự kiểm) |
| `collection.py` | Một bộ dữ liệu gồm nhiều loại tình huống, chia train/val, kèm thẻ mô tả | `python -I collection.py --ds data/nusc_plus.json --scenes 200 --out out_vn` |
| `rarity.py` | Độ hiếm của vật chèn so với dữ liệu thật: ô lớp × khoảng cách × hướng so với làn × mức lộ × tư thế | `python3 -I rarity.py --real data/nusc_plus.json --gen runs/<lô>/ins/dataset.json --checks runs/<lô>/checks.csv` |
| `test_selfcheck.py` | Tự kiểm hình học, z-buffer, thời tiết, bụi nước, quỹ đạo, vật lật, phép chiếu lên ảnh | `python3 test_selfcheck.py` |
| `detcheck.py` | Phép thử không cần train: detector pretrained nuScenes có tìm ra vật chèn như tìm ra vật nguồn không | xem mục "Detector pretrained làm người chấm độc lập" |
| `verify.py` | Độ chính xác khi **không có bản đồ** (bản web, bộ VF): chạy tool như thế trên nuScenes, chấm bằng bản đồ và lidarseg | xem mục "Khi không có bản đồ" |

### Pilot P1 đặt vật thế nào

0. Kho vật nguồn: vật thật có ≥ 5 điểm, đáy bám mặt đất, và lộ 80–100% ở frame gốc (`MIN_VIS`; bộ không có trường `vis` thì ước lượng từ scan bằng `core.vis_level`). B0 dùng chung kho này.
1. Xoay cả điểm lẫn hộp quanh trục z của cảm biến một góc ngẫu nhiên. Khoảng cách, góc nhìn và mật độ điểm giữ nguyên, nên không phải lấy mẫu lại.
2. Dịch theo z bằng chênh lệch mặt đất giữa chỗ mới và chỗ cũ; bỏ nếu lệch quá 0,5 m.
3. Đáy hộp phải nằm trọn trên vùng lái được, cách hộp khác tối thiểu 0,3 m, và chỗ đặt không có vật cản trong scene gốc.
4. Z-buffer hai chiều: điểm của vật nằm sau vật cản bị xoá, điểm scene nằm trong bóng của vật bị xoá. Bỏ nếu vật còn dưới 5 điểm hoặc mất hơn 75% số điểm.
5. Có bản đồ thì bỏ thêm góc làm xe quay ngược chiều làn.
6. Thử tối đa 20 góc cho mỗi vật. Nhãn thật bị bóng che xoá hết điểm thì bỏ và ghi lại.

Đặt tay (`place_at`) thay bước 1: lấy vật nguồn cùng lớp có khoảng cách tới cảm biến gần điểm chọn nhất (lệch tối đa 10%, ít nhất 1 m), xoay tới đúng tia đi qua điểm chọn rồi dịch dọc tia cho tâm hộp trùng điểm đó. Bước 2–5 giữ nguyên; thử tối đa 20 vật nguồn. Không chọn hướng thì hướng do vật nguồn quyết định. Có chọn hướng thì chỉ lấy vật nguồn mà cảm biến nhìn từ gần đúng góc đó (lệch tối đa 15°), rồi xoay vật quanh tâm hộp phần lệch còn lại cho đúng hướng yêu cầu. Nếu các ngưỡng trên không đặt được thì thử thêm một vòng nới (hằng số `LOOSE_*` trong `insert.py`): vật nguồn gần hơn bao nhiêu cũng nhận (bỏ bớt điểm theo bình phương khoảng cách) hoặc xa hơn tối đa 25%, lệch góc nhìn tối đa 45° (vật có đáy nhỏ hơn 1,2 m thì hướng nào cũng nhận), chênh mặt đất gấp đôi, khe hở tới hộp khác còn 0,1 m, và chỉ cần còn 5 điểm sau che khuất. Vật đặt nhờ vòng nới mang cờ `loose` trong hộp. Các mã chặn của checker (chồng hộp, ngoài đường, chỗ có vật cản) không nới.

### Mã của checker

| Mã | Nghĩa | Tiêu chí của đề? |
|---|---|---|
| E1_overlap | Giao hộp khác hoặc xe thu dữ liệu trên BEV | Có |
| E2_off_road | Đáy hộp không nằm trọn trên vùng lái được | Có |
| E3_float / E3_sink | Đáy cao hơn mặt đất > 0,45 m / thấp hơn > 0,25 m | Có |
| E4_occupied | Chỗ đặt vốn có vật cản (xuyên tường, đè xe chưa gán nhãn) | Thêm |
| E5_empty | Sau z-buffer không còn điểm nào nhìn thấy | Thêm |
| W5, W6, W7 | Ít điểm, mật độ lệch dải của vật thật, thiếu bóng che | Cảnh báo |
| W8_wrong_way | Xe nằm trong làn nhưng lệch hướng làn quá 126° (chỉ khi có bản đồ) | Cảnh báo |

### Định nghĩa "scene hợp lệ" (chốt 02/12/2026, đã thống nhất với mentor)

Một scene tổng hợp (một lần quét thật cộng các vật chèn) **hợp lệ** khi có ít nhất một vật chèn và **mọi** vật chèn qua đủ 5 luật dưới đây. Nhãn thật sẵn có trong scan không bị chấm; chúng là mốc so sánh (xem "Tiêu chí của đề chặt hơn dữ liệu thật").

| Luật | Mã | Ngưỡng | Lý do |
|---|---|---|---|
| Không chồng | E1 | Đáy hộp nhìn từ trên không giao hộp nào khác, kể cả xe thu dữ liệu. Không nới | Câu chữ của đề. Vật chèn không được miễn như rơ-moóc, rào chắn của dữ liệu thật, vì tool tự chọn chỗ đặt |
| Đúng mặt đường | E2 | Cả 9 điểm đáy hộp (4 góc, 4 trung điểm cạnh, tâm) trong vùng lái được; người đi bộ được tính cả vỉa hè. Không nới mép | Câu chữ của đề. Nới 0,5 m chỉ cần cho nhãn thật (xe đỗ sát lề); P1 vẫn đạt khi không nới |
| Chạm mặt đất | E3 | Đáy cao hơn mặt đất ≤ 0,45 m, thấp hơn ≤ 0,25 m | Sai số mặt đất (bản đồ hoặc lidarseg) có P95 7 cm trong 20 m và khoảng 20 cm ở 20–40 m; ngưỡng phải lớn hơn mức này để không báo oan. Chưa đủ bằng chứng để siết |
| Không xuyên vật cản | E4 | ≤ 3 điểm vật cản của scan gốc trong hộp nới 0,2 m | Tường, cột, xe chưa gán nhãn cũng là vật thể. Hộp xuyên cột là nhãn sai với detector |
| Có điểm | E5 | ≥ 1 điểm nhìn thấy sau z-buffer | Hộp rỗng là nhãn ma: dạy detector đoán vật ở chỗ không có điểm |

- **Số chính là E1–E5.** E1–E3 (đúng câu chữ đề) báo kèm. Trên nuScenes và VF, hai số của B0 và P1 trùng nhau, nên các bảng kết quả không đổi. Trong code giữ tên khoá: `valid_extended` là số chính, `valid_official` là E1–E3.
- **Chỉ cảnh báo, không làm mất hợp lệ:** W5 (dưới 5 điểm), W6 (mật độ lệch), W7 (thiếu bóng che), W8 (ngược chiều làn).
- **Vật đặt tự do** (cảnh tai nạn, cờ `free`) được miễn E1, E2, E4 và mang mã `I_free`. Báo riêng, không gộp vào tỉ lệ chính.
- **Sau thời tiết:** nhãn còn 0 điểm bị bỏ khỏi nhãn (đã có, ghi trong `manifest.jsonl`). Scene sau thời tiết hợp lệ khi scene gốc hợp lệ và còn ít nhất một vật chèn.
- **Mỗi tỉ lệ ghi kèm nguồn "mặt đường":** bản đồ (số chính), lidarseg, hay ước lượng hình học. Số theo hình học là tự chấm, nên luôn đi kèm cận trên của `verify.py` (hiện 95% cho P1).
- **Số scene/giờ:** số chính là scene hợp lệ/giờ máy = scene/giờ máy × tỉ lệ E1–E5 (`tools.py report`). Scene hợp lệ/giờ công người chỉ có khi người thật duyệt và bấm giờ.
- **Checker được làm trọng tài** khi bắt ≥ 95% bẫy, báo nhầm ≤ 1% vật sạch, và khớp ≥ 90% với lượt duyệt mù. Có bản đồ: đạt (bắt 235/236 bẫy, báo nhầm 1/972, khớp 27/30 với lượt duyệt mù của nhóm ở mục 3). Không bản đồ (bản web, VF): chưa đạt (bắt 65% bẫy vỉa hè/cỏ), nên tỉ lệ ở chế độ này chỉ được báo là cận trên.

## 3. Kết quả trên nuScenes v1.0-mini

404 keyframe của 10 scene, 14.129 hộp, 3 vật chèn mỗi scene. Vật nguồn luôn lấy từ scene khác scene đích. Vùng lái được lấy từ lớp `drivable_area` của map expansion v1.3, tra đa giác chính xác cho 9 điểm đáy hộp; độ cao mặt đường lấy từ điểm LiDAR mang nhãn lidarseg `flat.*`.

Hai phép kiểm chéo dữ liệu đầu vào: số điểm trong hộp khớp `num_lidar_pts` của nuScenes (tương quan 0,9998 trên 699 hộp), và 96% điểm LiDAR mang nhãn `flat.driveable_surface` rơi vào vùng lái được của bản đồ.

| Nhánh | Scene hợp lệ (E1–E3) | Scene hợp lệ (E1–E5) | Vật chèn | Scene/giờ máy | Scene hợp lệ/giờ máy |
|---|---|---|---|---|---|
| B0 GT-sampling | 11/404 = 3% (Wilson 95%: 2–5%) | 11/404 = 3% | 1.212 | 115.463 | 3.144 |
| P1 pilot | 404/404 = 100% (Wilson 95%: 99–100%) | 404/404 = 100% | 1.208 | 44.489 | 44.489 |
| P1 ưu tiên lớp hiếm | 404/404 = 100% (Wilson 95%: 99–100%) | 404/404 = 100% | 1.206 | 43.071 | 43.071 |

Giờ máy đo trên MacBook, một luồng, tính cả đọc và ghi file. Chưa tính 11 s dựng kho 4.851 vật (đã lọc theo mức lộ; trước khi lọc: 6.920) và 0,27 s mỗi frame cho lần tra bản đồ đầu tiên (kết quả được lưu ở `data/mapcache/`). Con số dao động theo tải máy (các lần chạy trước cho 74.225–92.078 và 34.659–41.031).

Lỗi của B0 trên 1.212 vật: 697 không nằm trọn trên vùng lái được, 557 lơ lửng hoặc chìm, 182 đè vật cản, 58 không còn điểm nhìn thấy, 595 thiếu bóng che, 38 xe ngược chiều làn.

### Bằng chứng không phụ thuộc vào thiết kế của P1

P1 được thiết kế để qua đúng các tiêu chí checker kiểm, nên 100% chưa đủ. Ba phép đo dưới đây không dùng ngưỡng nào của checker hoặc dùng dữ liệu checker chưa từng thấy:

**Tâm vật nằm ngoài vùng lái được của bản đồ** (`tools.py offroad`; người đi bộ được tính cả vỉa hè và vạch qua đường):

| | Phương tiện | Người đi bộ | Rào chắn, cọc tiêu | Tất cả |
|---|---|---|---|---|
| Nhãn thật của nuScenes | 754/7.246 = 10% | 810/4.310 = 19% | 1.327/2.573 = 52% | 20% |
| B0 | 282/612 = 46% | 128/392 = 33% | 103/208 = 50% | 42% |
| P1 | 0/511 | 0/458 | 0/239 | 0% |

B0 đặt phương tiện ra ngoài đường nhiều gấp hơn 4 lần dữ liệu thật. P1 thì chặt hơn cả dữ liệu thật.

**Bẫy**: checker bắt 235/236 lỗi chèn sẵn (Wilson 95%: 98–100%); lọt 1 lỗi chìm. Báo nhầm trên vật sạch: 1/972.

**Hướng làn**: trong số xe thật nằm trong một làn, checker chỉ gắn cờ ngược chiều 3 xe. B0 có 38 xe ngược chiều; P1 loại 168 lần thử như vậy trong lúc đặt.

Lượt duyệt mù 30 scene: xem mục "Duyệt mù 30 scene" ngay dưới.

### Duyệt mù 30 scene (nhóm duyệt)

Bộ `out_nusc/review/` (`tools.py review` trên bộ bẫy, có bản đồ): 30 scene, 20 scene có bẫy. Nhóm xem đúng ảnh mà trang duyệt hiện (BEV toàn cảnh, BEV cận cảnh, mặt cắt từng vật) và chỉ mở đáp án bẫy cùng mã lỗi của checker sau khi chấm xong. Kết quả ở `review_nhom/review_nhom.csv`; chấm bằng `tools.py score`.

| | |
|---|---|
| Scene kết luận hợp lệ | 13/30 |
| Khớp với checker | 27/30 = 90% (Wilson 95%: 74–97%) |
| Bẫy bắt được | 17/20 = 85% (Wilson 95%: 64–95%) |
| Scene sạch bị gọi là lỗi | 0/10 |

- **Cả 3 ca lệch đều do người duyệt sót, checker đúng:** hai bẫy chồng lên vật nhỏ (cọc tiêu nằm dưới xe máy, người đứng trên xe máy) gần như không thấy ở khung 16 m; một xe buýt lơ lửng 0,8 m bị đọc nhầm mặt cắt.
- Đã sửa: hộp nhãn thật giờ vẽ nổi trên hộp đang duyệt. Vật rất nhỏ vẫn khó thấy.
- **Chưa có giờ công:** lượt này không bấm giờ (cột `seconds` để 0), nên chưa tính được scene hợp lệ trên giờ công người.
- **Phạm vi hẹp:** bộ này có bản đồ (chỗ checker mạnh nhất) và bẫy là lỗi rõ (lệch 0,5–0,8 m). Nó chưa thử chế độ không bản đồ, chỗ checker yếu.

### Detector pretrained làm người chấm độc lập (`detcheck.py`)

Checker chấm vị trí bằng luật do tool đặt ra. Ở đây người chấm là PointPillars-FPN của MMDetection3D (train trên split train của nuScenes; cấu hình train không có GT-sampling), thứ tool chưa từng đụng tới. Scene đích và kho vật nguồn chỉ lấy từ `scene-0103` và `scene-0916`, hai scene của bản mini thuộc split val, nên detector chưa từng thấy điểm nào. Phép so là so **cặp**: mỗi vật chèn là điểm của một vật thật xoay quanh cảm biến sang scene khác; detector tìm ra vật nguồn ở chỗ cũ với tỉ lệ nào thì phải tìm ra vật chèn với tỉ lệ gần bằng thế.

```sh
# một lần: môi trường riêng cho detector (1,4 GB), không đụng Python của toolkit
uv venv --python 3.10 ../../../.venv-mmdet3d
uv pip install --python ../../../.venv-mmdet3d/bin/python torch==2.1.2 torchvision==0.16.2 numpy==1.26.4 setuptools==69.5.1 wheel
uv pip install --python ../../../.venv-mmdet3d/bin/python --no-build-isolation mmcv==2.1.0 numpy==1.26.4   # biên dịch từ nguồn, vài phút
uv pip install --python ../../../.venv-mmdet3d/bin/python mmengine mmdet==3.2.0 mmdet3d==1.4.0 numpy==1.26.4
mkdir -p ../../../mmdet3d-ckpt && curl -o ../../../mmdet3d-ckpt/pp_fpn_nus.pth https://download.openmmlab.com/mmdetection3d/v1.0.0_models/pointpillars/hv_pointpillars_fpn_sbn-all_4x8_2x_nus-3d/hv_pointpillars_fpn_sbn-all_4x8_2x_nus-3d_20210826_104936-fca299c1.pth   # 24,7 MB, sha256 bắt đầu bằng fca299c1

python3 -I detcheck.py gen --ds data/nusc.json --out out_det                                       # P1, B0, bẫy; 5 seed; 1 phút
../../../.venv-mmdet3d/bin/python detcheck.py det --out out_det --ckpt ../../../mmdet3d-ckpt/pp_fpn_nus.pth   # 1.296 frame, CPU, 5 phút
python3 -I detcheck.py score --out out_det                                                         # out_det/report.md
# nhánh "trước khi lọc kho vật": thêm --min-vis 1 --out out_det_nofilter vào gen, rồi det và score trên thư mục đó
```

81 frame val × 5 seed × 3 vật. "Tìm ra" = có detection cùng lớp, điểm số ≥ 0,3, tâm BEV lệch ≤ 1 m; chỉ tính vật có ≥ 5 điểm trong 50 m. Mốc: trên vật thật của hai scene này detector tìm ra 74% (ô tô 88%, người đi bộ 62%); nó nhận một sweep trong khi được train với 10 sweep gộp, nên số tuyệt đối thấp hơn số công bố, và vật nguồn lẫn vật chèn chịu cùng điều kiện đó.

**Lần chạy đầu tìm ra một lỗi của P1, đã sửa.** Kho vật khi đó lấy mọi vật thật có ≥ 5 điểm, kể cả vật đang bị che một phần. Ở frame gốc, ô tô lộ dưới 40% vẫn được tìm ra 84% vì vật che nó còn đứng đó; dời mảnh xe ấy ra chỗ trống thì còn 26% (104 cặp). Ô tô lộ 80–100%: 96% → 90% (289 cặp). Từ đó `insert.build_bank` chỉ lấy vật nguồn lộ 80–100% (`MIN_VIS`, theo `visibility_token` của nuScenes: người gán nhãn ước lượng trên 6 camera). Kho của hai scene val giảm từ 2.034 xuống 1.124 vật (ô tô 1.176 → 526, người đi bộ 635 → 475, xe máy 94 → 21).

| Nhóm | Số cặp | Vật nguồn được tìm ra | Vật chèn được tìm ra | Hiệu, điểm % (95%) |
|---|---|---|---|---|
| P1 trước khi lọc, tất cả | 1.207 | 75% | 65% | −10 (−13 … −6) |
| **P1, tất cả** | 1.205 | 78% | 74% | −4 (−7 … 0) |
| **B0, tất cả** (cùng kho đã lọc) | 1.214 | 76% | 41% | −35 (−39 … −30) |
| P1 trước khi lọc, ô tô | 567 | 93% | 72% | −21 (−25 … −17) |
| P1, ô tô | 449 | 96% | 89% | −7 (−11 … −4) |
| … 0–20 m | 344 | 100% | 98% | −2 (−4 … −1) |
| … 20–50 m | 105 | 85% | 60% | −25 (−35 … −14) |
| … từ 50 điểm | 314 | 100% | 99% | −1 (−3 … 0) |
| … 5–49 điểm | 135 | 88% | 67% | −21 (−31 … −12) |
| P1, người đi bộ | 630 | 69% | 68% | −1 (−7 … +6) |
| … 20–50 m | 120 | 58% | 46% | −12 (−28 … +6) |
| P1, xe máy, xe đạp, xe tải, buýt | 107 | 66% | 57% | −9 (−19 … +1) |

Khoảng 95%: bootstrap theo vật nguồn.

- **Trong 20 m, detector tìm ra vật chèn của P1 như tìm ra vật nguồn**: ô tô 337/344 so với 344/344, người đi bộ 73% so với 72%. B0 dán cùng kho vật ở toạ độ cũ, không hạ theo mặt đất, không che khuất: mất gần nửa (76% → 41%).
- **Ô tô ở 20–50 m: tỉ lệ 0,81, dưới KPI 0,9; ghi là giới hạn.** Với 5 seed ở trên là 85% → 60% (105 cặp, tỉ lệ 0,71); chạy lại 10 seed (42–51, 220 cặp) là 83% → 68%, tỉ lệ 0,81, hiệu −15 (−26 … −5) điểm %. Tỉ lệ phụ thuộc mạnh vào ngưỡng chấm: 0,97 ở ngưỡng nới (≥ 0,1 / ≤ 2 m), 0,58 ở ngưỡng chặt (≥ 0,5 / ≤ 0,5 m); số chính vẫn là ngưỡng 0,3 / 1 m, hai ngưỡng kia chỉ để xem độ nhạy.
  - **E6, bốn cách sửa không cách nào đưa lên 0,9** (vá tạm trong notebook, không sửa `insert.py`; 10 seed): kho vật lấy thêm điểm sát mép hộp 0,83; chỉ xoay ±20° 0,81; chênh mặt đất ≤ 0,1 m 0,82; chỉ nhận chỗ đặt còn ≥ 90% điểm 0,82. Nên nguyên nhân không nằm ở viền hộp kho vật, góc xoay, chênh mặt đất hay che khuất.
  - **E7, bối cảnh chứ không phải khâu xử lý điểm** (10 seed, ô tô 20–50 m):

    | Cách chèn | Cặp | Vật nguồn | Vật chèn | Tỉ lệ |
    |---|---|---|---|---|
    | P1 (như trên) | 220 | 83% | 68% | 0,81 |
    | Cùng toạ độ, không xoay, sang scene khác, qua `insert.fit` | 125 | 82% | 67% | 0,82 |
    | Cùng toạ độ, sang scene khác, dán thô (B0) | 456 | 82% | 27% | 0,33 |
    | Chính frame gốc: xoá rồi dán lại y nguyên (kiểm tra phép đo) | 220 | 84% | 84% | 1,00 |
    | Chính frame gốc, qua che khuất `core.occlude` | 218 | 84% | 84% | 1,00 |
    | Chính frame gốc, qua `insert.fit` (bám mặt đất + che khuất) | 218 | 84% | 84% | 1,00 |

    Chèn lại xe nguồn đúng chỗ cũ trong chính frame gốc, qua đúng các bước xử lý điểm của P1, vẫn được tìm ra 84% như xe thật: khâu xử lý điểm không làm hỏng xe (che khuất giữ 99,2% số điểm). Đưa cùng xe sang scene khác ở đúng toạ độ cũ, không xoay, thì tụt như P1: lỗi đi theo bối cảnh của scene đích, không theo góc xoay.
  - **Detector vẫn thấy xe chèn nhưng kém tự tin hơn.** Trong 220 cặp P1, vật chèn trượt ngưỡng chính 71 lần, vật nguồn 37 lần. Phần trượt thêm (34) chủ yếu vì điểm số < 0,3 (41 so với 19), ít vì tâm lệch > 1 m (14 so với 11) hay cả hai (9 so với 6); 7 so với 1 trượt cả ngưỡng nới. Điểm số trung vị của detection gần nhất: 0,43 so với 0,58 (hiệu theo cặp −0,14); tâm lệch trung vị 0,32 m so với 0,27 m. `detcheck.py det` đặt intensity = 0 nên intensity không phải nguyên nhân.
  - Chưa tách được yếu tố bối cảnh cụ thể nào (xe đỗ thành hàng ở frame gốc, đứng một mình sau khi chèn; mặt đất và vật xung quanh). Ở phép chèn lại trong frame gốc, chênh mặt đất bằng 0, nên bám mặt đất khi chênh khác 0 chỉ được E6 kiểm gián tiếp. Số E6/E7 chạy trên code ngày 08/12 (7177662), trước thay đổi nghiêng xe theo dốc trong `insert.py`/`core.py`. Script và bảng đầy đủ: `docs/detcheck-e6-e7/` (chạy trên Kaggle, PointPillars-FPN trên GPU).
- **Kết luận không đổi khi đổi ngưỡng**: điểm số ≥ 0,1 và ≤ 2 m: P1 96% → 93%, B0 95% → 67%. Điểm số ≥ 0,5 và ≤ 0,5 m: P1 48% → 45%, B0 45% → 22%.
- **Hộp**: với vật được tìm ra ở cả hai bên, tâm hộp của detector lệch cuboid của tool 0,12 m (vật nguồn: 0,12 m); góc xe 4 bánh lệch 3,1° (vật nguồn: 1,4°); điểm số trung vị 0,61 so với 0,64.
- **Vật thật trong scene sau khi chèn**: 8.681 → 8.583 trên 11.677 vật được tìm ra (74% cả hai). Detection thừa tăng 0,15 mỗi frame cho 3 vật chèn.
- **Phép thử nhạy với lỗi vị trí thô, kém nhạy với lệch độ cao**: bẫy dời vào vật cản 83% → 7% (46 vật), chồng lên vật thật 67% → 24% (46), nâng 0,7 m 72% → 58% (50), dìm 0,5 m 79% → 60% (47).

Giới hạn: hai scene, một detector, một sweep. Kho vật gần như chỉ có ô tô và người đi bộ; cọc tiêu 19 cặp và detector không tìm ra cọc tiêu nào ở frame gốc. Lớp chỉ có ở dạng mô hình 3D (bò, trâu) không đo được vì detector không có lớp đó. Mức lộ là ước lượng trên camera, không phải trên LiDAR. Phép thử nói vật chèn "trông thật với một detector", không nói dữ liệu sinh ra giúp train tốt hơn.

### Tiêu chí của đề chặt hơn dữ liệu thật

Chạy checker trên chính nhãn thật của nuScenes:

- **Không chồng**: 11% nhãn giao nhau. Trailer 71%, construction_vehicle 49%, bicycle 34%, barrier 33%, pedestrian 14%, car 0% (rơ-moóc nối đầu kéo, rào chắn xếp liền, người đi theo nhóm).
- **Đúng mặt đường, hiểu là cả đáy hộp nằm trong vùng lái được**: 47% nhãn không đạt (car 40%, pedestrian 42%, barrier 79%). Riêng ô tô: 94% có tâm trên đường nhưng chỉ 63% có cả 9 điểm đáy hộp trên đường, vì xe đỗ sát lề chờm qua mép vùng lái được. Nới mép 0,5 m thì 84% ô tô đạt. (Ba con số này đo trên 1/5 số frame, 1.103 ô tô.)
- **Lơ lửng, chìm**: 8% và 6%, tập trung ở xa; trong 30 m còn 1% và 3%.

Vì vậy một scene thật gần như không bao giờ "hợp lệ" theo đúng câu chữ của đề. So sánh có nghĩa là theo từng vật và so với mốc dữ liệu thật, như bảng tâm vật ở trên.

### Khi không có bản đồ (bản web, bộ VF)

Ở trên, bộ sinh và checker cùng tra một bản đồ. Bản web và bộ VF không có bản đồ, nên "vùng lái được" và "độ cao mặt đất" là ước lượng từ chính point cloud, và checker chấm bằng chính ước lượng đó. `verify.py` chạy tool đúng như vậy trên nuScenes, rồi chấm bằng thứ tool không dùng: đa giác `drivable_area` cho 9 điểm đáy hộp (mép ±0,5 m bỏ qua) và độ cao điểm lidarseg `flat.*`. Hai chế độ: **geom** (không bản đồ, không lidarseg: đúng như bản web và VF) và **seg** (không bản đồ, có lidarseg).

```sh
python3 -I verify.py --root ../../../nuscenes-mini --seg-root ../../../nuscenes-lidarseg-mini --map-root ../../../nuscenes-maps --out out_verify   # 1/4 số frame, khoảng 5 phút
```

Số dưới đây: cả 404 frame bản mini, 3 seed (42, 7, 123), mỗi seed khoảng 23 phút với `--every 1`. Mỗi ô là tổng 3 seed.

| | geom | seg |
|---|---|---|
| Chỗ trống trên đường thật được cho qua, trong 20 m | 80% (2812/3507) | 76% (2677/3507) |
| … ở 20–40 m | 9% (664/7148) | 6% (448/7148) |
| Chỗ trống ngoài đường bị chặn, trong 20 m | 94% (2007/2138) | 99% (2122/2138) |
| Sai số độ cao mặt đất, trong 20 m: trung vị / P95 | 3 cm / 16 cm | 1 cm / 7 cm |
| … ở 20–40 m | 3 cm / 1,1–1,3 m | 1 cm / 20–23 cm |
| Vật đặt đúng mặt đất mà vẫn bị E3, trong 20 m | 1% (48/4260) | 0,2% (9/4260) |
| … ở 20–40 m | 11% (109/950) | 4% (34/950) |
| P1: scene hợp lệ theo checker | 1205/1212 = 99% | 1212/1212 |
| P1: scene hợp lệ theo đáp án (cận trên) | 1146/1212 = 95% (Wilson 95%: 93–96%) | 1204/1212 = 99% |
| P1: xe nằm ngoài vùng lái được của bản đồ | 60/3627 | 7/3619 |
| Bẫy: xe đã chèn bị dời lên vỉa hè, bãi, cỏ (theo lidarseg); checker bắt được | 284/437 = 65% (Wilson 95%: 60–69%; từng seed 60–70%) | 438/442 = 99% |

- **Không có bản đồ thì "hợp lệ" của P1 phần lớn là tự chấm.** Ở chế độ geom, checker báo 99%, đáp án chỉ cho tối đa 95%: 60/3627 xe nằm ngoài vùng lái được. Checker bỏ sót 35% bẫy "mặt phẳng không phải đường", đúng như giới hạn đã ghi: ước lượng hình học không phân biệt lòng đường với vỉa hè thông với đường.
- **Có lidarseg là đủ ở gần.** Chế độ seg cho 99% scene hợp lệ theo đáp án và bắt 99% bẫy. Bộ VF không có lidarseg nên rơi vào chế độ geom.
- **Tool thận trọng ở xa.** Ngoài 20 m, chỉ 6–9% chỗ trống trên đường thật được cho qua (khớp bảng "Bản đồ mở khoá khoảng cách xa" dưới đây). Lỗi ở đây là bỏ lỡ chỗ đặt, không phải đặt sai.
- **Độ cao mặt đất tốt ở gần, kém ở xa khi không có lidarseg.** Trong 20 m, 1% vật đặt đúng bị E3 oan. Ở 20–40 m, chế độ geom có P95 sai hơn 1 m và 11% vật đặt đúng bị E3 oan.
- **Đáp án không phủ hết**: chỉ 35% (geom) và 48% (seg) scene P1 có mọi vật được đáp án kết luận; phần còn lại có vật chờm mép bản đồ hoặc không có điểm mặt đất thật trong 1,5 m. Vì vậy tỉ lệ theo đáp án là cận trên.
- **Khoảng tin cậy hơi lạc quan**: 3 seed dùng chung 404 frame, nên 1212 scene không hoàn toàn độc lập. Dải "từng seed" cho thấy độ dao động thật giữa các lần chạy.
- **Bảng này đo trước khi kho vật có bộ lọc mức lộ** (2026-12-03). Chạy lại sau khi lọc, trên 101 frame × 1 seed (`out_verify/report.md`), cho số cùng mức: geom 97/101 = 96% scene hợp lệ theo đáp án (Wilson 95%: 90–98%) và bắt 25/37 = 68% bẫy; seg 101/101 và 35/35. Chưa chạy lại cả 404 frame × 3 seed.

**Nhánh `feature/curb-barrier`: chặn vùng đường loang qua bờ vỉa hè** (`core.Ground`, chỉ chế độ không bản đồ, không lidarseg). Lưới mặt đất 2 m bám theo cả vỉa hè nên độ cao so với mặt đất không tách được đường với vỉa hè (đã thử siết ngưỡng 15 cm xuống 6 cm và lọc intensity: đổi không quá 4 điểm %). Thay vào đó tìm **bậc**: ô 0,5 m lấy phân vị 30 của z điểm sát đất, hai ô liền nhau chênh > 8 cm (`CURB_M`) là bờ vỉa hè, và vùng đường loang từ xe không đi qua ô đó. Đo lại bằng `verify.py`, cùng 404 frame × 3 seed như bảng trên (Wilson 95% trong ngoặc):

| Chế độ geom | Trước (`main`) | Sau |
|---|---|---|
| Bẫy vỉa hè/bãi/cỏ checker bắt được | 284/437 = 65% (60–69%) | 343/434 = 79% (75–83%) |
| Chỗ trống trên đường thật được cho qua, trong 20 m | 80,2% (79–82%) | 78,3% (77–80%) |
| Chỗ trống ngoài đường bị chặn, trong 20 m | 93,9% (93–95%) | 94,9% (94–96%) |
| P1: scene hợp lệ theo đáp án (cận trên) | 94,6% | 94,2% |
| P1: xe ngoài vùng lái được của bản đồ | 60/3627 | 64/3628 |
| P1: xe chờm mép bản đồ (±0,5 m) | 643/3627 | 501/3628 |

Checker bắt thêm bẫy rõ rệt (hai khoảng tin cậy không chồng nhau), đổi lại chặn oan thêm khoảng 2 điểm % chỗ trống trên đường thật. P1 không tốt lên: xe đặt sai vẫn lọt, vì chỗ đó không có bậc để thấy (cỏ ngang mặt đường, lối xe vào, bờ không được quét tới). Chế độ seg và có bản đồ không đổi. Cỏ sáng hơn mặt đường rõ (intensity trung vị khoảng 30–50 so với 1–9) nên là hướng tiếp theo. Chưa chạy lại trên VF: số VF ở mục 4 có thể đổi. Chậm thêm khoảng 30 ms mỗi frame; `nd.py` cho kết quả giống scipy.

### Bản đồ mở khoá khoảng cách xa

Tỉ lệ vị trí trên làn xe thu dữ liệu đang chạy được checker nhận là mặt đường:

| Khoảng cách | 8 m | 16 m | 20 m | 25 m | 30 m | 40 m | 50 m |
|---|---|---|---|---|---|---|---|
| Chỉ dùng tia LiDAR (lidarseg) | 100% | 86% | 64% | 22% | 3% | 0% | 0% |
| Dùng bản đồ | 99% | 96% | 92% | 80% | 77% | 59% | 55% |

Ở xa tỉ lệ giảm vì đường cong hoặc rẽ, nên điểm thẳng phía trước xe không còn là đường. Vật do P1 chèn giờ nằm ở trung vị 13 m, 4% ngoài 30 m, xa nhất 44 m (trước khi có bản đồ: trung vị 12 m, xa nhất 29 m). Phần lớn vật vẫn ở gần vì vật nguồn giữ nguyên khoảng cách gốc, và ở xa mô hình độ cao mặt đất kém tin cậy nên nhiều lần thử bị loại.

**Cân bằng lớp** (`--balance`): chênh lệch lớp nhiều nhất ÷ ít nhất giảm từ 95× (car 5.516, trailer 58) xuống 47×. Trailer 58 → 121, construction_vehicle 164 → 280, bicycle 189 → 289, motorcycle 407 → 582.

### Thời tiết

**Mưa thật trong nuScenes trông thế nào** (`calib_rain.py` trên gói trainval06: 56 scene mưa và 29 scene khô, cùng ở Boston, 3.444 keyframe; số trong ngoặc là sai số chuẩn giữa các scene; cột mô phỏng chạy lại ngày 11/12/2026 với `weather.py` hiện tại, mưa 25 mm/giờ):

| | Khô | Mưa thật | Mưa mô phỏng (đã hiệu chỉnh) | Bỏ đều 30% |
|---|---|---|---|---|
| Tia có phản hồi mỗi lần quét | 24.285 (±269) | 21.512 (±233) | 22.470 | 17.001 |
| Intensity trung vị của mặt đường ở 5–15 m | 9,52 | 1,23 | 1,43 | 9,53 |
| Điểm lạ gần cảm biến, 2,5–6 m | 481 (±122) | 636 (±104) | 569 | 362 |
| Điểm mặt đất còn lại ở 15–20 m, so với khô | 100% | 45% | 41% | 69% |
| Điểm mặt đất còn lại ở 25–30 m | 100% | 31% | 34% | 70% |
| Sai lệch đường cong số điểm mặt đất so với mưa thật | 0,634 | 0 | 0,080 | 0,413 |

- Trong mưa thật, LiDAR mất 11% số tia phản hồi. Phần mất dồn vào **mặt đường**: tối đi 87% và mất 39–68% số điểm ở 10–35 m.
- Bỏ điểm đều, cách đề mô tả, sai dạng: bỏ mặt đường và vật thể như nhau, không làm đường tối đi.
- Hệ số tắt dần kiểu Goodin quá mạnh (ở 10 mm/h làm sai lệch đường cong mọi điểm tăng gấp đôi so với không làm gì). Hệ số kiểu LISA đúng bậc độ lớn, và ảnh hưởng của nó nhỏ: đổi cường độ từ 2 lên 50 mm/h gần như không đổi kết quả.
- Mô hình đường ướt có ba tham số (`WET_LMAX`, `WET_R0`, `WET_S` trong `weather.py`) và một hệ số làm tối; độ ướt theo cường độ mưa là `1 − exp(−R/4)`. Giọt mưa gần xe: 4,8 điểm mỗi mm/giờ trong 1,5–4 m. Mô hình giải thích khoảng 2/3 mức giảm số tia phản hồi.
- **Kiểm chứng ngoài mẫu**: tham số chọn trên scene train, kiểm tra trên scene val; trên 24 scene mưa ban ngày của val (12 scene chưa từng dùng), mức tụt mAP của CenterPoint và PointPillars do mưa giả nằm trong khoảng tin cậy 95% của mức tụt do mưa thật. Chi tiết: [báo cáo mưa](docs/rain-validation/BAO_CAO_CHUNG_MINH_MUA.md).
- **Hạn chế**: mọi scene mưa ban ngày thu cùng một ngày (18/09/2018) ở Boston, cường độ mưa thật không được ghi lại (25 mm/giờ là quy ước), và khoảng tin cậy mức detector rộng 25–37 điểm %. Mức tăng điểm lạ gần cảm biến (+32%) chưa vượt sai số giữa các scene. nuScenes ghi tia không phản hồi thành điểm sát gốc toạ độ, còn mô phỏng thì xoá hẳn điểm.

Bản trainval có 165 scene mưa trên 850: 149 scene ở Boston, tất cả thu ngày 18/09/2018, và 16 scene ở Singapore Holland Village tối 21/11/2018 (gói 10). Mưa đêm ở Singapore quá nhẹ, không phân biệt được với trời khô, nên không dùng để kiểm chứng được (báo cáo mưa, mục 7).

**Nhãn còn từ 5 điểm trở lên** trên 8.418 nhãn thật của bản mini (`out_nusc/stress/label_survival.csv`):

| Điều kiện | Điểm còn lại | 0–10 m | 20–30 m | 30–40 m | 40–60 m |
|---|---|---|---|---|---|
| Bỏ đều 30% | 70% | 97% | 81% | 68% | 64% |
| Bỏ đều 50% | 50% | 94% | 64% | 44% | 39% |
| Sương, tầm nhìn 100 m | 97% | 100% | 96% | 81% | 52% |
| Sương, tầm nhìn 50 m | 91% | 100% | 80% | 35% | 6% |
| Mưa đã hiệu chỉnh, 25 mm/h | 95% | 100% | 98% | 95% | 97% |
| Mưa 25 mm/h, hệ số Goodin | 87% | 100% | 78% | 12% | 0% |

Bảng chạy lại ngày 12/12/2026 với sương bản 2. Sương 50 m bỏ 9% số điểm nhưng xoá 94% nhãn ngoài 40 m; bỏ đều 50% số điểm thì vẫn giữ 39% nhãn ở đó và lại làm mất 7% nhãn ngay trong 10 m. Mưa đã hiệu chỉnh bỏ 5% số điểm, hầu hết là mặt đường, nên chỉ mất 3–5% nhãn. Áp lên 404 scene P1: sương 50 m làm 3.140 nhãn còn 0 điểm, mưa làm 133 nhãn; chúng bị bỏ và ghi trong `manifest.jsonl`. Sương dựa trên mô hình của Hahner et al. (ICCV 2021), đã sửa theo sương thật Seeing Through Fog ([báo cáo sương](docs/fog-validation/BAO_CAO_CHUNG_MINH_SUONG.md)). Bản 2 thêm dao động biên độ từng điểm và bỏ đám điểm tán xạ ngược. Kết quả: đạt 4/5 tiêu chí đặt trước (bản 1 đạt 3/5). Tiêu chí còn trượt là số điểm trên vật: tool chỉ ngang với bỏ điểm ngẫu nhiên, và trong 20 m vẫn giữ nhiều điểm trên xe hơn sương thật.

## 4. Kết quả trên dữ liệu VF

24 scene đích, 3 vật mỗi scene, cùng vật nguồn và seed cho mọi nhánh. Máy: MacBook, một luồng, tính cả đọc và ghi file, chưa tính khoảng 1 s dựng kho vật; con số dao động mạnh theo tải máy (lần chạy riêng lẻ cho 125.086 và 43.561).

| Nhánh | Scene hợp lệ (E1–E3) | Scene hợp lệ (E1–E5) | Scene/giờ máy | Scene hợp lệ/giờ máy |
|---|---|---|---|---|
| B0 GT-sampling | 5/24 = 21% (Wilson 95%: 9–40%) | 5/24 = 21% | 88.805 | 18.501 |
| P1 pilot | 24/24 = 100% (Wilson 95%: 86–100%) | 24/24 = 100% | 39.484 | 39.484 |
| P1 ưu tiên lớp hiếm | 24/24 = 100% (Wilson 95%: 86–100%) | 24/24 = 100% | 37.186 | 37.186 |

Lỗi của B0 trên 72 vật: 47 ngoài vùng lái được, 15 lơ lửng hoặc chìm, 15 đè vật cản, 10 không còn điểm nhìn thấy, 41 thiếu bóng che.

**Con số 100% của P1 phải đọc cùng ba phép kiểm định dưới đây**, vì P1 được thiết kế để qua đúng các tiêu chí mà checker kiểm:

- Bẫy: checker bắt 11/11 lỗi chèn sẵn (Wilson 95%: 74–100%), mỗi loại chỉ 2–3 bẫy. Báo nhầm trên vật sạch: 0/60.
- Nhãn thật: checker gắn cờ lơ lửng 4%, chìm 2%, chồng hộp 1% trên 276 nhãn người gán. Đây là mức báo nhầm nền.
- Phép kiểm vùng lái được nhận đúng 161/181 = 89% vị trí chắc chắn là đường (làn xe thu dữ liệu đang chạy).
- Chưa có người duyệt. Trang duyệt và 24 scene (11 bẫy) đã sẵn ở `out/review/`.

**Cân bằng lớp** (`--balance`): chênh lệch lớp nhiều nhất ÷ ít nhất giảm từ 31× xuống 16×. Chọn vật nguồn ngẫu nhiên đều thì không cải thiện (31× thành 34×). Biểu đồ: `out/balance/balance.png`.

**Thời tiết** trên 274 nhãn thật có từ 5 điểm trở lên (`out/stress/label_survival.csv`, biểu đồ cùng thư mục):

| Điều kiện | Điểm còn lại | Nhãn còn ≥ 5 điểm ở 30–40 m | Ở 40–60 m |
|---|---|---|---|
| Bỏ đều 50% | 50% | 100% | 100% |
| Sương bản 1, tầm nhìn 100 m | 95% | 100% | 100% |
| Sương bản 1, tầm nhìn 50 m | 88% | 90% | 36% |
| Mưa đã hiệu chỉnh, 25 mm/h | 92% | 100% | 100% |
| Mưa 25 mm/h, hệ số Goodin | 77% | 82% | 3% |

Bỏ điểm đều (cách đề mô tả) xoá một nửa số điểm mà gần như không làm mất nhãn nào; sương phụ thuộc khoảng cách thì xoá nhãn ở xa. Mô hình mưa được hiệu chỉnh trên LiDAR 32 tia của nuScenes; áp sang cảm biến 40 tia của VF là ngoại suy. Các dòng sương của bảng này là bản 1 (chưa chạy lại vì máy không có dữ liệu VF). Áp sương 50 m lên 24 scene P1 làm 20 nhãn còn 0 điểm; chúng bị bỏ và ghi trong `manifest.jsonl`.

### Tuyết (chưa hiệu chỉnh)

`weather.py apply --model snow --snow 5` (mm/h quy ra nước), có ở cả bản máy bàn, Studio và bản web. Cơ chế giống mưa/sương: α theo tầm nhìn trong tuyết (ước đoán V = 1000 / snow^0,7 m), bông tuyết gần cảm biến tới 10 m, mặt đất phủ tuyết sáng hơn, và độ lệch biên độ từng điểm mượn của sương bản 2. **Mọi hằng số là ước đoán**: nuScenes không có tuyết, chưa so với dữ liệu tuyết thật (CADC là nguồn để khớp). Manifest ghi `"calibrated": false`.

| Điều kiện | Điểm còn lại | Nhãn còn ≥ 5 điểm ở 30–40 m | Ở 40–60 m |
|---|---|---|---|
| Tuyết 1 mm/h | 100% | 97% | 96% |
| Tuyết 5 mm/h | 100% | 96% | 91% |
| Tuyết 10 mm/h | 100% | 93% | 82% |
| (so sánh) Sương, tầm nhìn 150 m | 98% | 92% | 77% |

Số điểm "còn lại" ~100% vì điểm mất được bù bằng điểm bông tuyết gần cảm biến (nuScenes mini, 8.418 nhãn).

## Dữ liệu chèn có giúp train detector không (trẻ em, trâu bò)

Thí nghiệm này lấy một bộ "nghèo", chèn thêm trẻ em và trâu bò chạy qua đường, rồi xem detector train trên đó có bắt được các vật này tốt hơn không và có tụt ở lớp thường không.

**Thiết kế** (`trainexp.py`, `pillarnet.py`, chốt tiêu chí trước khi chạy):

- Bộ nghèo: 40 trong 85 scene Boston của gói trainval06. nuScenes không có trâu bò; trẻ em chỉ có ở 2 scene (scene-0592, scene-0597), 12 hộp đủ 5 điểm.
- Nhánh A train trên dữ liệu thật. Nhánh C: mỗi frame có 50% khả năng được thay bằng bản đã chèn 1 con bò (mô hình 3D) và 2 trẻ em (lấy từ 2 scene trên), đặt ngẫu nhiên trên lòng đường bằng luật P1. Hai nhánh cùng số bước, cùng seed, cùng frame nền.
- Detector: pillar + đầu CenterPoint, viết bằng torch thuần, 6 lớp (car, truck, pedestrian, child, cattle, cyclist), tầm 40 m. Train 12.000 bước, batch 4, khoảng 16 phút một lượt trên RTX 3070. 3 seed mỗi nhánh.
- Tập thử, không frame nào và không vật nguồn nào dùng chung với train:
  - `test_real`: 45 scene còn lại (1.824 frame), dữ liệu thật.
  - `test_syn`: cùng các frame đó, chèn 1 con trâu và 2 trẻ em. Con trâu dùng mô hình 3D khác con bò của train. Trẻ em lấy từ scene-0103 của bản mini.
  - `child_real`: scene-0103 (val chính thức của nuScenes), 17 trẻ em thật.
- Chỉ số: AP theo khoảng cách tâm (trung bình ngưỡng 0,5/1/2 m). `recall` là tỉ lệ bắt đúng lớp ở điểm ≥ 0,3 trong 1 m; `recall_any` cũng thế nhưng chấp nhận bất kỳ lớp nào. Chỉ tính nhãn thật có ≥ 5 điểm và trong 40 m.
- Tiêu chí: một chỉ số chỉ được tính là khác biệt nếu cả 3 seed của C cùng nằm một phía so với cả 3 seed của A.

**Kết quả** (trung bình 3 seed; số từng seed ở `results/rare/report.md`, toàn bộ ở `results/rare/*.json`):

| Tập | Lớp | Chỉ số | A: chỉ dữ liệu thật | C: có dữ liệu chèn | Theo tiêu chí |
|---|---|---|---|---|---|
| test_syn | trâu (1.709) | AP | 0,000 | 0,919 | C tốt hơn |
| test_syn | trâu | bắt được, lớp bất kỳ | 19% | 90% | C tốt hơn |
| test_syn | trẻ em (2.367) | AP | 0,032 | 0,873 | C tốt hơn |
| test_syn | trẻ em | bắt được, lớp bất kỳ | 22% | 89% | C tốt hơn |
| child_real | trẻ em thật (17) | AP | 0,009 | 0,012 | không khác |
| child_real | trẻ em thật | bắt được, lớp bất kỳ | 45% | 55% | không khác |
| test_real | car / truck / pedestrian / cyclist | AP | 0,815 / 0,318 / 0,614 / 0,103 | 0,815 / 0,315 / 0,615 / 0,094 | không khác |
| test_real | báo nhầm trâu (không có trâu thật) | hộp/frame | 0,000 | 0,220 | C tệ hơn |
| test_real | báo nhầm trẻ em | hộp/frame | 0,010 | 0,366 | C tệ hơn |

Điểm 1 dưới đây đo trên `test_syn`, tức trên dữ liệu sinh bằng chính bộ dựng: đó là phép **chẩn đoán**, không phải bằng chứng trên dữ liệu thật. Kết luận về dữ liệu thật chỉ dựa trên `child_real` và `test_real` (điểm 2–4). Tiêu chí báo nhầm không được chốt trước khi chạy thí nghiệm này; thí nghiệm thời tiết đã chốt (xem dưới).

1. **Trên vật chèn (chẩn đoán), dữ liệu chèn có tác dụng.** Không có nó, model không bao giờ gán lớp trâu (AP 0) và bỏ sót 81% số trâu. Có nó, model bắt 90% và gán đúng lớp. Con trâu ở tập thử dùng mô hình 3D khác con bò ở train, nên model không chỉ thuộc lòng một hình.
2. **Lớp thường không tụt về AP.** Ở ngưỡng điểm 0,3, recall của ô tô giảm 0,8 điểm phần trăm và của người đi bộ giảm 1,6 điểm; báo nhầm của hai lớp này cũng giảm theo. Điểm tin cậy của model bị dịch xuống, chứ model không mất khả năng phát hiện.
3. **Chưa chứng minh được tác dụng trên trẻ em thật.** Trên 17 trẻ em thật, bắt được tăng từ 45% lên 55%, nhưng các seed chồng nhau, nên chưa đạt tiêu chí. Cả hai nhánh gần như không gán đúng lớp "trẻ em" (AP khoảng 0,01).
4. **Cái giá phải trả là báo nhầm.** Trên frame thật không có trâu bò, nhánh C báo nhầm 0,22 con trâu và 0,37 trẻ em mỗi frame, tức khoảng 400 và 670 hộp trên 1.824 frame. Để so sánh: ô tô có 8,5 báo nhầm mỗi frame ở cùng ngưỡng.

**Giới hạn của thí nghiệm này:**

- Tập thử trâu bò cũng là dữ liệu chèn, cùng bộ dựng. Model có thể đã học dấu vết của bộ dựng chứ không phải hình dạng con vật. Muốn khẳng định cần LiDAR thật có trâu bò, mà nuScenes không có.
- Chỉ có 17 trẻ em thật để thử. Trẻ em chèn có ít điểm (khoảng 6–7 điểm), gần ngưỡng 5 điểm.
- Chỉ một kiến trúc nhỏ, một thành phố, 12.000 bước. Chưa thử tỉ lệ chèn khác 50% (đổi bằng `pillarnet.py train --p-ins`; synthetic quá nhiều có thể làm lệch phân bố train). `pillarnet.py check` in phân bố nhãn thật/sinh theo tầm, số điểm và lớp cho từng tập của gói.

**Đối chiếu với một detector pretrained** (`pillarnet.py pretrained`): PointPillars-FPN của MMDetection3D, cùng checkpoint với `detcheck.py`, train trên split train của toàn bộ nuScenes (khoảng 700 scene, 10 sweep gộp; ở đây nó nhận một sweep, như mọi model khác trong bảng). Model này có 10 lớp nhưng không có trẻ em hay trâu bò, nên với hai lớp đó chỉ đo được tỉ lệ bắt được dưới lớp bất kỳ. Chạy trên Mac bằng CPU, khoảng 13 phút cho cả ba tập.

| Tập | Chỉ số | Pretrained | A | C |
|---|---|---|---|---|
| test_syn | trâu chèn: bắt được, lớp bất kỳ | 17% | 19% | 90% |
| test_syn | trẻ em chèn: bắt được, lớp bất kỳ | 10% | 22% | 89% |
| child_real | trẻ em thật: bắt được, lớp bất kỳ | 71% (12/17, đều là pedestrian) | 45% | 55% |
| test_real | AP car / truck / pedestrian / cyclist | 0,887 / 0,482 / 0,744 / 0,354 | 0,815 / 0,318 / 0,614 / 0,103 | 0,815 / 0,315 / 0,615 / 0,094 |
| test_real, chỉ 14 scene thuộc split val | AP car / pedestrian | 0,869 / 0,681 | | |

1. **Detector lớn cũng mù với trâu bò**: chỉ bắt 17%, ngang model nhỏ chưa thấy trâu bò bao giờ (A: 19%). Nhiều dữ liệu hơn không thay được việc có mẫu của lớp hiếm.
2. **Lớp thường: detector pretrained mạnh hơn nhiều**, kể cả trên 14 scene nó chưa từng thấy (31 trong 45 scene thử nằm trong split train của nó). Model nhỏ của thí nghiệm này chỉ dùng để so A với C, không để so với detector công bố.
3. **Trẻ em chèn bị nhận ra kém hơn nhiều so với trẻ em thật, ở cùng số điểm.** Trẻ em chèn ở `test_syn` chính là trẻ em của scene-0103 được dời sang chỗ khác. Detector pretrained tìm ra 71% số trẻ em này ở chỗ gốc, nhưng chỉ 10% sau khi dời. Với vật 5–9 điểm: 8/12 trẻ em thật so với 222/2.172 trẻ em chèn. Với vật 10–19 điểm: 4/5 so với 6/231. Phép thử cặp của `detcheck.py` trên người lớn không thấy khoảng hở này (68% so với 69%). Độ cao của điểm không giải thích được: đỉnh đám điểm cách đáy hộp 1,02 m ở trẻ em chèn và 1,10 m ở trẻ em thật. Khả năng còn lại là bối cảnh (trẻ em chèn bị đặt một mình giữa lòng đường, khác chỗ và vật xung quanh ở frame gốc) hoặc kiểu phân bố điểm; chưa kiểm chứng.

Điểm 3 làm yếu kết quả trẻ em của nhánh C. Model có thể đã học dấu vết của trẻ em chèn chứ không phải hình dạng trẻ em. Điều đó khớp với việc nhánh C không cải thiện trên trẻ em thật.

Gói dữ liệu dùng cho detector pretrained được sinh trên Mac. Gói này lệch nhẹ so với gói trên PC: 2.403 trẻ em chèn so với 2.367, cùng 1.709 trâu và cùng 13.379 ô tô ở `test_real`. Kết quả: `results/rare/P_pretrained.json`; khoá `*_unseen` là phần tính riêng trên các scene thuộc split val.

```
../../../.venv-mmdet3d/bin/python pillarnet.py pretrained --pack pack --ckpt ../../../mmdet3d-ckpt/pp_fpn_nus.pth --out results/rare/P_pretrained.json
```

Chạy lại (Windows, có GPU; `run_rare.cmd` bỏ qua lượt đã có `res.json`):

```
python -I trainexp.py gen --tv data/nusc_tv06_extra.json --mini data/nusc_plus.json --out pack
python -I pillarnet.py check --pack pack
run_rare.cmd <python> <pack> <runs> 12000
```

Demo không cần train lại. Lệnh nạp hai model có sẵn, chạy trên một frame (chọn theo nhãn, không theo kết quả model), in ra vật nào được bắt và vẽ hai ảnh nhìn từ trên xuống cạnh nhau. `--set child_real` thì dùng trẻ em thật; `--frame <id>` thì chọn frame khác.

```
python -I pillarnet.py demo --pack pack --models runs/A_s1/model.pt runs/C_s1/model.pt --out demo.png
```

## Mưa/sương mô phỏng có giúp detector trong mưa thật không

Thí nghiệm này kiểm một model chỉ thấy trời khô, train thêm bản phủ mưa/sương của `weather.py`, có nhận diện tốt hơn trên scene mưa thật không và có tụt trên trời khô không. Báo cáo đầy đủ: [docs/train-weather/BAO_CAO_TRAIN_THOI_TIET.md](docs/train-weather/BAO_CAO_TRAIN_THOI_TIET.md); số liệu: `docs/train-weather/data/luot3/`.

**Thiết lập (lượt 3, lượt chính):**

- nuScenes trainval blob 01–06, chỉ scene Boston: 12.318 keyframe, 307 scene. Scene có chữ "rain" trong mô tả là mưa thật.
- Train trên 160 scene khô (6.389 frame). Thử trên 54 scene khô (`test_real`, 2.158 frame) và 93 scene mưa thật (`test_rain_real`, 3.771 frame, không bao giờ dùng để train); thêm các bản phủ mưa/sương mô phỏng của `test_real`.
- `pillarnet.py` (lưới BEV ±40 m, đầu CenterPoint), train từ đầu 20.000 bước, batch 4; 4 lớp car, truck, pedestrian, cyclist; 3 seed mỗi nhánh.
- Nhánh A: chỉ dữ liệu khô. Nhánh W: 50% frame thay bằng bản mưa 2–50 mm/giờ hoặc sương tầm nhìn 30–200 m. Nhánh N (đối chứng): cùng frame, xoá và thêm **cùng số điểm** như W nhưng ngẫu nhiên, không theo vật lý.
- Luật kết luận chốt trước khi chạy: chỉ tính là khác nếu cả 3 seed cùng một phía.

**Kết quả** (trung bình 3 seed):

| Tập | A: chỉ khô | W: thêm mưa/sương của tool | W − A | Seed W hơn A |
|---|---|---|---|---|
| Mưa thật, mAP4 | 0,475 | 0,489 | +0,014 | 3/3 |
| Mưa thật, mAP3 (car, truck, pedestrian) | 0,602 | 0,614 | +0,012 | 3/3 |
| Trời khô, mAP4 | 0,612 | 0,610 | −0,002 | 1/3 (không tụt có ý nghĩa) |
| Mưa mô phỏng 50 mm/giờ, mAP4 | 0,593 | 0,607 | +0,015 | 3/3 |
| Sương mô phỏng, tầm nhìn 30 m, mAP4 | 0,602 | 0,637 | +0,035 | 3/3 |

- **Trên mưa thật, W tốt hơn A ở cả 3 seed**, mức tăng nhỏ (khoảng 1–2 điểm AP) nhưng đều; trời khô không tụt.
- **So với nhiễu ngẫu nhiên N:** trên mưa thật, N đã lấy được phần lớn mức tăng (mAP4 +0,011 so với A); W hơn N thêm +0,003 (mAP3 hơn ở cả 3 seed). W hơn N rõ ở xa (20–40 m) và khi thời tiết nặng (sương 30 m +0,026). N làm tụt trời khô (mAP4 −0,004, cả 3 seed), W thì không.
- **Sương chỉ đo trên sương mô phỏng** (cùng bộ mô phỏng với lúc train, dễ thiên vị): nuScenes không có sương thật. Các lượt này dùng sương bản 1.
- Lượt 1 (chỉ gói trainval06, 22 scene train, 12.000 bước) cho mưa thật mAP4 0,286 → 0,294, chỉ 2/3 seed; lượt 2 (blob 01–06, chưa có nhánh N) cho 0,475 → 0,489, 3/3 seed (`docs/train-weather/data/`).

## Kiểm nhãn người gán (`qc.py`)

Dùng lại các phép kiểm của checker trên nhãn thật, không chèn gì, để tìm nhãn có khả năng sai trước khi đưa đi train.

```
python -I qc.py --ds data/nusc.json --out out_qc
python -I qc.py --zip task.zip annotations.zip --out out_qc     # zip xuất từ CVAT 3D (Datumaro 3D)
```

Ra `qc.csv`, `qc.md` và `qc.html` (frame xếp theo số cờ). Cờ: E3 lơ lửng/chìm (chỉ trong 30 m), E5 hộp không có điểm, Q1 kích thước lệch hẳn so với lớp, Q2 hộp trùng, Q3 hướng lật giữa hai frame liền nhau của cùng vật, Q4 kích thước đổi > 20% giữa hai frame. Không dùng E1, E2, W5, W7, W8 vì với nhãn thật đó là cảnh bình thường.

**Kết quả trên nuScenes v1.0-mini (14.129 hộp, 2 phút trên laptop):** 4,8% hộp có cờ: E3 chìm 2,1%, E5 1,7%, E3 lơ lửng 0,8%, Q1 0,1%, Q2 0,1%, Q3/Q4 0. Đây chủ yếu là mức báo nhầm nền, chưa ai duyệt xem bao nhiêu trong số đó là lỗi thật. Bản đầu dùng nguyên bộ cờ của checker báo 75% hộp, nên không dùng được cho nhãn thật.

**Bẫy:** cài 5 lỗi (nâng 1 m, hạ 0,6 m, dài gấp 3, hộp trùng, lật 180°) vào 12 frame của một scene: bắt đủ 5/5. Mỗi loại chỉ có một bẫy, nên đây là phép thử chạy được, chưa phải số đo recall.

## Chạy song song và bộ Argoverse 2

- `insert.py --jobs N`: chạy N tiến trình. Mỗi frame có seed riêng nên kết quả giống hệt `--jobs 1` (đã so từng byte trên 200 frame). Trên laptop 4 luồng: 200 frame 45 s → 23 s; 40 frame không nhanh hơn vì mỗi tiến trình phải nhận lại kho vật. Dựng kho vật vẫn chạy một luồng. `weather.py apply` chưa có `--jobs`.
- `insert.py --spread`: mỗi vật bốc ngẫu nhiên một dải khoảng cách 10 m trước rồi mới bốc vật nguồn trong dải đó, để vật chèn bớt dồn về gần (mặc định tắt; tắt thì kết quả giống hệt bản trước). Chỉ có tác dụng xa khi bộ dữ liệu có bản đồ: không bản đồ thì ngoài khoảng 30 m LiDAR 32 tia không đủ điểm để biết đâu là mặt đường, luật `off_road` loại gần hết. **Mới thử trên máy quét giả trong `test_selfcheck.py`** (vật chèn ngoài 20 m: 33% → 57%), chưa đo trên nuScenes.
- `adapters.py av2 --root <split> --out data/av2.json --bins data/av2_bins`: đọc Argoverse 2 sensor (cần `pip install pyarrow`), đổi lớp về tên chung với nuScenes, ghi `forward = "x"`, dời gốc toạ độ từ mặt đất dưới cầu sau lên LiDAR trên (cần `calibration/` của log; bản đầu quên bước này nên độ cao mặt đất và che khuất tính sai). **Mới thử trên log giả cùng định dạng** (dựng từ frame nuScenes), chưa thử trên log AV2 thật. Phải có từ 2 log trở lên thì mới có vật nguồn, vì vật nguồn không lấy từ cùng log với scene đích.
- Vật từ mô hình 3D (`mesh.py`) có cường độ theo góc tới kiểu Lambert thay vì ngẫu nhiên đều. Hệ số chưa khớp với dữ liệu thật.

## Vật chèn có trông như thật không (`realism.py`)

Hồi quy logistic (numpy) phân biệt vật chèn với vật thật cùng frame, cùng lớp, chia train/thử theo cảnh gốc. Vật thật lấy theo cùng bộ lọc mức lộ với kho vật nguồn (`insert.MIN_VIS`): vật lộ hẳn sáng gấp đôi vật bị che một phần, so lẫn thì AUC đo cả chênh lệch chọn mẫu. Chạy trên 404 frame nuScenes mini:

```
python -I insert.py --ds data/nusc.json --out out_real/p1 --jobs 4
python -I realism.py train --ds out_real/p1/dataset.json --out results/realism
python -I validate.py check --ds out_real/p1/dataset.json --realism results/realism/weights.json   # thêm cảnh báo W9_unreal
```

| Bộ đặc trưng | Bóng che lấp 5×5 (cũ) | Bóng che lấp 3×3 (hiện tại) |
|---|---|---|
| Chỉ hình dạng đám điểm | 0,76 | **0,54** |
| Thêm chỗ đặt (khoảng cách, hở đất, vật gần nhất) | 0,76 | 0,60 |

(AUC trên ~825 vật của các cảnh thử; 0,5 = không phân biệt được.)

- **Dấu vết lớn nhất trước đây là bóng che quá sạch.** `core.occlude` lấp bóng bằng ô 5×5 pixel nên 98% vật chèn có 0 điểm sau vật; vật thật còn điểm lọt qua khe giữa hai lượt quét. Lấp bằng 3×3 (`insert.SHADOW_CLOSE`) cho tỉ lệ điểm sau vật trung vị 0,013 / P95 0,25, vật thật 0,013 / 0,33 (80 frame).
- Sau khi sửa, hình dạng đám điểm gần như không còn phân biệt được bằng bộ phân loại này. Dấu vết còn lại chủ yếu là **chỗ đặt**: vật chèn hay nằm gần cảm biến hơn và xa vật khác hơn vật thật.
- Không đổi kết quả kiểm: 404/404 scene hợp lệ; bẫy QC bắt 235/236, báo nhầm 1/972 vật sạch.
- Đây chỉ là bộ phân loại tuyến tính nhỏ; detector sâu có thể thấy dấu vết mà nó không thấy. Chưa đo lại bằng detector sau khi sửa (máy này không có GPU).

## Một lệnh, một trang kết quả trên bộ dữ liệu của bạn (`evidence.py`)

```
python -I evidence.py --ds data/nusc.json --out out_evidence --targets 60 --jobs 4
```

Chạy trên `--targets` frame rải đều: chèn B0 và P1 rồi chấm bằng `validate.py`, đo `realism.py`, kiểm nhãn bằng `qc.py`, áp mưa/sương/tuyết và đếm nhãn còn đủ điểm, liệt kê ô thiếu dữ liệu (`rarity.py gaps`, kèm bản mô tả cảnh trong `specs/`), vẽ 3 frame. Ra `out_evidence/index.html`. Mọi số trên trang do lần chạy đó tính, không chép sẵn.

Trên nuScenes mini (60 frame, 2,5 phút, 4 tiến trình): B0 hợp lệ 0/60, P1 60/60; AUC trông như thật 0,50 (chỉ 97 vật thử nên dao động lớn); 6% hộp nhãn thật có cờ QC; sương 50 m giữ 25% nhãn ở 30–60 m, mưa 25 mm/h giữ 97%.

## 5. Giới hạn

- **Định nghĩa "hợp lệ"** (mục 2) đã thống nhất với mentor. Hiểu theo câu chữ, hai tiêu chí của đề loại cả dữ liệu thật (11% nhãn chồng nhau, 37% ô tô chờm mép vùng lái được). Mọi tỉ lệ scene hợp lệ ở trên theo cách hiểu chặt nhất.
- **Chưa có số giờ công người.** Lượt duyệt mù 30 scene của nhóm (mục 3) khớp checker 27/30 nhưng không bấm giờ. Scene/giờ ở trên là giờ máy; scene hợp lệ trên giờ công người cần một lượt duyệt có bấm giờ rồi chạy `tools.py score`.
- **Mưa đã kiểm chứng nhưng chỉ trên một ngày mưa** (Boston, 18/09/2018): khớp trên scene train, kiểm tra trên 24 scene mưa của val ([báo cáo mưa](docs/rain-validation/BAO_CAO_CHUNG_MINH_MUA.md)); khoảng tin cậy mức detector rộng, cường độ mưa thật không được ghi. **Sương đạt 4/5 tiêu chí khi so với sương thật** (Seeing Through Fog, [báo cáo sương](docs/fog-validation/BAO_CAO_CHUNG_MINH_SUONG.md)). Đó là kết quả của mô hình bản 2; mô hình gốc của Hahner đạt 3/5. Đúng: đường cong số điểm theo khoảng cách, và tham số nhất quán giữa hai LiDAR. Chưa đạt: số điểm trên vật, nơi tool chỉ ngang với bỏ điểm ngẫu nhiên. Tầm nhìn V không kiểm được theo mét, vì STF không đo tầm nhìn. Núm chỉnh: `--wet`, `--alpha-scale`, `RHO_MIN`. Các chỗ heuristic có ghi chú `ponytail:` trong code.
- **Bộ lọc mức lộ của kho vật (thêm ngày 2026-12-03) làm kho của bản mini nhỏ đi 30%** (bộ `nusc_plus.json`: 6.978 → 4.902 vật; ô tô 3.066 → 1.901, xe máy 184 → 94). Lớp `debris` mất vật nguồn duy nhất nên không chèn được nữa trên bản mini. Mục 3 đã chạy lại với kho đã lọc; ví dụ ở mục "Tình huống hiếm" (scene-0757) chưa chạy lại.
- **Bộ không có mức lộ (VF, KITTI, zip CVAT): mức lộ là ước lượng.** `core.vis_level` đếm trong các tia đi qua hộp có bao nhiêu tia dừng trước hộp. Trên 60 cảnh của máy quét giả, 59 cảnh ra đúng mức so với đáp án, 1 vật bị che lọt qua; chưa đối chiếu với `visibility` thật của nuScenes. Kho vật của các bộ này nhỏ đi so với trước, và các số đo trên bộ VF trong README là từ trước khi có bộ lọc này.
- **Ô tô chèn ở 20–50 m**: tỉ lệ tìm ra so với vật nguồn 0,81 (83% → 68%, 10 seed), dưới KPI 0,9. Nguyên nhân là bối cảnh của scene đích, không phải khâu xử lý điểm (E7, mục 3 `detcheck.py`); chưa có cách sửa.
- **Vật chèn vẫn dồn về gần** (96% trong 30 m) dù bản đồ đã cho phép đặt xa. `insert.py --spread` rải đều theo khoảng cách, chưa đo lại trên nuScenes.
- **Hướng làn tính thô**: từ điểm đầu tới điểm cuối đường tâm làn, nên làn cong bị lệch; ngưỡng 126° chỉ bắt ca ngược chiều rõ ràng.
- **Trên VF không có bản đồ**: vùng lái được là ước lượng hình học, không phân biệt lòng đường với vỉa hè thông với đường. Đo trên nuScenes ở cùng điều kiện (`verify.py`, chế độ geom): checker bắt 65% xe bị dời lên vỉa hè/bãi/cỏ, và P1 hợp lệ thật tối đa 95% dù checker báo 99% (404 frame × 3 seed). Bộ VF cũng chỉ có 24 scene và 11 bẫy.
- Dữ liệu nuScenes và mọi thứ dẫn xuất từ nó theo giấy phép CC BY-NC-SA 4.0 (phi thương mại, ghi công, chia sẻ tương tự).

## 6. Việc tiếp theo

1. Một lượt duyệt có bấm giờ trên `out_nusc/review/` (chạy `python3 -m http.server --directory out_nusc/review` rồi mở trang), nộp CSV, chạy `tools.py score` để có scene hợp lệ trên giờ công người.
2. Sương: làm mất điểm trên vật trong 20 m cho khớp sương thật (tiêu chí K4 còn trượt). Đối chiếu mưa với dữ liệu có đo lượng mưa (buồng mưa DENSE, RADIATE).
3. Tách yếu tố bối cảnh làm detector kém tự tin với ô tô chèn ở 20–50 m (E7 đã loại khâu xử lý điểm và góc xoay): ví dụ chỉ chèn vào chỗ có xe đỗ cạnh, hoặc so với chèn vào chỗ trống trong chính scene gốc.
4. Vật chèn dồn về gần: chạy `insert.py --spread` trên nuScenes, so tỉ lệ ngoài 30 m, tỉ lệ hợp lệ và `realism.py` với mặc định; nếu chưa đủ thì cải thiện độ cao mặt đất ở xa.
