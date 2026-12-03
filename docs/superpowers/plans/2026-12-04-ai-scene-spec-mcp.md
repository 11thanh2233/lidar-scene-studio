# Kế hoạch triển khai: bản mô tả cảnh, MCP, trình xem mẫu vật

Thiết kế đã duyệt ngày 2026-12-04: `docs/superpowers/specs/2026-12-04-ai-scene-spec-mcp-design.md`. Đọc nó trước; file này chỉ nói làm gì, ở file nào, kiểm bằng gì.

## Quy ước chung

- Làm trên nhánh `feat/scene-spec-mcp`. Không push thẳng lên `main` giữa chừng: mỗi lần push `main` là một lần chạy workflow deploy.
- Commit theo kiểu repo đang dùng (`tên file hoặc phần: việc đã làm`, tiếng Việt), không thêm dòng co-author.
- Mỗi module giữ thói quen của repo: hàm `demo()` tự kiểm bằng `assert`, chạy bằng `python3 <file>.py`; `python3 test_selfcheck.py` phải qua sau mỗi việc.
- Việc nào sửa `app.html`: gọi skill `modern-web-guidance` trước khi viết, giao diện theo phong cách studio chuyên nghiệp, không biểu tượng vui nhộn, rồi kiểm trong trình duyệt ở `http://localhost:8932`.
- `app.py` giữ nguyên tắc chỉ dùng thư viện chuẩn. Thư viện `mcp` chỉ được nhập trong `mcp_server.py`.
- Nhân sửa xong chạy `sh web/sync.sh` và mở `http://localhost:8940/?sample` để chắc bản web không hỏng. `scenespec.py` không chép sang web.

## Giai đoạn 1: nhân (khoảng 3 ngày)

Trạng thái: xong ngày 2026-12-04 trên nhánh `feat/scene-spec-mcp`. Khác kế hoạch: hàm tên `validate_spec` và `compile_spec` (tránh trùng module `validate` và hàm dựng sẵn `compile`); phần dùng lại từ `app.make_trajectory` là `donor_size`; thêm hai phép lọc lúc chọn chỗ cho cảnh nhiều frame, `path_off_road` (cả quãng đường đi phải nằm trên đường) và `ego_path` (vật cách xe mang cảm biến ít nhất 5 m ở mọi frame).

File mới: `scenespec.py`, `scenarios/gia-suc-qua-duong.json`, `scenarios/mua-trong-pho.json`. File sửa: `insert.py`, `validate.py`, `app.py` (chỉ để dùng lại hàm quỹ đạo), `README.md`.

| # | Việc | Chi tiết | Kiểm |
|---|---|---|---|
| 1.1 | Khung và `validate(spec, ds) -> list[str]` | Kiểm kiểu và miền giá trị từng trường của mục 5.1; lớp phải có trong kho hoặc `mesh.names()`; `motion` khác `static` hoặc `length > 1` mà frame không có `pose` thì trả lỗi kèm cách sửa; `objects` được trống. Hằng `REFERENCE` (chuỗi mô tả từ vựng) để AI đọc. | `demo()`: một bản hợp lệ trả `[]`; 6 bản sai, mỗi bản đúng một lỗi |
| 1.2 | `select(spec, ds) -> list[list[fid]]` | Lọc theo `desc_any`, `desc_all`, `location`, `min_road_m2`, `max_objects`, `has_labels`. Cắt thành đoạn `length` frame liên tiếp cùng `group`, xếp theo `ts`. Mỗi frame chỉ thuộc một đoạn. Trả tối đa `scenes` đoạn và số hụt. | `demo()` trên bộ giả 3 nhóm × 10 frame: xin 5 đoạn 4 frame được 5; xin 10 được 6, hụt 4 |
| 1.3 | Vùng theo nghĩa: `cells(zone, g, fr, side, range) -> mảng (x, y)` | `road` = `g.road`; `roadside` = `g.walk` không thuộc `g.road`, cách ô đường ≤ 2 m; `ego_lane` = dải \|y\| ≤ 1,75 m phía trước giao `g.road`; `oncoming_lane` = có bản đồ thì ô có `g.lane` lệch hướng xe > 126°, không có thì dải kề bên theo chiều lái; `crossing` = ô đường phía trước, \|y\| ≤ 8 m; `anywhere` = mọi ô trong tầm, vật mang `free`. Chiều lái: `location` chứa `boston` là phải, `singapore` là trái, mặc định phải, ghi đè bằng `frames.drive_side`. | `demo()` trên `flat_scene()`: mỗi vùng trả ô đúng phía; đổi `drive_side` thì `oncoming_lane` đổi bên |
| 1.4 | Hướng: `heading(kind, g, x, y, rng)` | `along` = `g.lane(x, y)` hoặc 0; `against` = cộng π; `across` = vuông góc, quay về phía tim đường; `random`; số = radian. | `demo()` |
| 1.5 | Đặt một vật: `place(obj, cells, ...) -> (pick \| None, lý do)` | Lấy mẫu ô theo seed, thử lần lượt bằng `insert.insert_one(..., picks=[*đã_đặt, t], log=log)` như `webapi.suggest`; bỏ vật bị `validate.check_box` báo mã `E`. Trả vị trí đặt tay và `Counter` lý do loại. | `demo()`: đặt được trên cảnh phẳng; chặn kín đường thì trả `None` kèm lý do |
| 1.6 | Nhóm | Một điểm neo (1.5), các thành viên trên các vị trí cách nhau trong `spacing`, hướng chung lệch ±15°. Không đủ số tối thiểu của `count` thì đổi neo, tối đa 5 neo. Tôn trọng `MAX_PICKS = 12` mỗi frame. | `demo()`: nhóm 4, không cặp hộp nào chồng nhau, khoảng cách kề nhau nằm trong `spacing` |
| 1.7 | Chuyển động và nhóm di chuyển | Tách phần lõi của `app.make_trajectory` (kích thước hộp chung, mã `track`) thành `scenespec.track_picks`, `app.py` gọi lại nó. `cross`: từ mép đường bên này sang bên kia; `along`: dọc làn, dài bằng tốc độ nhân thời lượng đoạn. Nhóm: mỗi thành viên một `track`, cùng vectơ dịch chuyển. Luật giữ đoạn: vật đặt được ở ít nhất một nửa số frame và frame trượt chỉ vì `occluded` hoặc ra ngoài ±60 m. | `demo()` với `pose` giả (xe đi thẳng): vị trí trong hệ toàn cục đi thẳng đều; đoạn bị chồng vật ở mọi frame thì bị bỏ kèm lý do |
| 1.8 | `compile(spec, ds, bank, tick) -> {manual, weather, report}` và `preview(spec, ds, bank, n)` | `manual` đúng định dạng `picks_arg`; lô chỉ thời tiết thì mỗi frame một danh sách rỗng; `report` có số xin, số được, lý do loại theo frame, đoạn bị bỏ. | `demo()`: `app.picks_arg` nhận `manual` không lỗi |
| 1.9 | Dòng lệnh | `python3 scenespec.py --ds data/nusc_plus.json --spec scenarios/gia-suc-qua-duong.json --preview 3` in bảng; `--run out/spec_x` chạy `insert.run`, `weather.apply`, `validate.check`. | Chạy hai bản mẫu trên `nusc_plus.json`; chạy `mua-trong-pho.json` trên `vf.json` |
| 1.10 | `validate.summarize(..., allow_empty=False)` | `allow_empty=True`: frame không có vật chèn đếm vào `empty`, không vào mẫu số của tỉ lệ hợp lệ. Mặc định giữ hành vi cũ để số liệu trong `README.md` không đổi. | `demo()` của `validate.py`; `sh run_all.sh` cho số như cũ |
| 1.11 | Tài liệu | `README.md`: mục "Bản mô tả cảnh" với từ vựng và lệnh ở 1.9. | Đọc lại |

Xong giai đoạn 1 khi lệnh ở 1.9 in ra vật đặt được và lý do loại cho cả hai bản mẫu.

## Giai đoạn 2: HTTP, MCP, bản mẫu (khoảng 2 ngày)

Trạng thái: xong ngày 2026-12-04 (`f9fe8d2`). Nghiệm thu bằng một client MCP thật gọi đủ 10 tool. Chưa chạy được nghiệm thu bằng phiên Claude Code headless (`claude -p`) vì máy chưa đăng nhập cho chế độ đó.

File mới: `mcp_server.py`, 3 file trong `scenarios/` (xe lật chắn làn, đám đông qua ngã tư trong sương, xe ngược chiều). File sửa: `app.py`, `app.html`, `README.md`.

| # | Việc | Chi tiết | Kiểm |
|---|---|---|---|
| 2.1 | Tóm tắt cho AI | `ds_summary` thêm: mô hình 3D, có `pose` không, số vật nguồn mỗi lớp, các từ trong `desc`, các `location`. Mới: `GET /api/frames/find` (gọi `scenespec.select`), `GET /api/frames/describe` (vật có sẵn, lưới 9 ô diện tích đường và chỗ trống, hướng làn; `image=1` kèm PNG từ `tools.render`). | `curl` ba đường, đọc JSON |
| 2.2 | Từ vựng và thử | `GET /api/spec/reference` trả `scenespec.REFERENCE` và nội dung `scenarios/*.json`. `POST /api/spec/preview` trả kết quả `scenespec.preview`. | `curl` với bản mẫu gia súc |
| 2.3 | `POST /api/runs` nhận `spec` | `scenespec.validate` trước, lỗi trả 400 kèm danh sách. `meta` lưu `prompt`, `spec`. Trong `job`: giai đoạn mới "Biên dịch bản mô tả cảnh" gọi `compile` có `tick`, rồi đi tiếp đường `manual` sẵn có; lưu `meta["spec_report"]`. Giữ trần 500 frame. | Tạo lô bằng `curl`, `GET /api/job` thấy giai đoạn mới |
| 2.4 | Lô chỉ thời tiết | `job` chạy được với `manual` toàn danh sách rỗng; tóm tắt dùng `allow_empty=True` khi lô có `spec`. | Lô `mua-trong-pho.json` kết thúc `done`, không báo 0% |
| 2.5 | `dataset_card.md` | Ghi lúc xuất: prompt, bản mô tả, số xin và số được, tỉ lệ hợp lệ, lý do loại, giới hạn, giấy phép nuScenes khi nguồn là nuScenes. Thêm vào `FILES` và vào gói xuất. | Mở file trong thư mục lô |
| 2.6 | `mcp_server.py` | Thư viện `mcp` (FastMCP, stdio); kiểm tài liệu hiện hành của thư viện trước khi viết. `ensure_app()`: thử `127.0.0.1:8932`, chưa có thì `subprocess.Popen([sys.executable, "app.py"], start_new_session=True)` và chờ cổng tối đa 15 giây. Tám tool của mục 5.4, mỗi tool một lời gọi `urllib`. Lỗi HTTP trả về dạng văn bản để AI đọc. `get_status(run_id, wait_s=0)`, `wait_s` tối đa 50. Mô tả tool viết bằng tiếng Anh, nêu vòng làm việc: xem dữ liệu, đọc từ vựng, viết, thử, sửa, chạy, báo. | `claude mcp add lidar-scene-studio -- python3 <đường dẫn>/mcp_server.py`, rồi `claude mcp list` thấy kết nối |
| 2.7 | Giao diện lô | Trang lô: câu prompt, bản mô tả (JSON gập mở được), bảng "yêu cầu so với thực tế" từ `spec_report`. Màn Tạo lô: ô chọn "Tạo từ mẫu" liệt kê `scenarios/`, bấm là tạo lô với `spec` đó. | Trình duyệt: tạo lô từ mẫu, xem trang lô |
| 2.8 | Tài liệu | `README.md`: mục MCP gồm cài `pip install mcp`, lệnh kết nối Claude Code, mục `[mcp_servers.lidar-scene-studio]` cho Codex, danh sách tool, ví dụ prompt. | Làm theo đúng README trên một shell mới |
| 2.9 | Nghiệm thu | Phiên Claude Code mới, gõ nguyên văn prompt 1, 2, 4, 5 của mục 7. | Prompt 1, 2, 4 ra gói CVAT; prompt 5 được trả lời rõ phần nào không làm được |

## Giai đoạn 3: trình xem mẫu vật (khoảng 2 ngày, độc lập với giai đoạn 1 và 2)

Trạng thái: xong ngày 2026-12-04 (`239e3a0`). Khác kế hoạch: file loại mẫu là `data/<bộ>.exclude` (đuôi `.json` sẽ bị nhận nhầm là một bộ dữ liệu).

File sửa: `app.py`, `app.html`, `insert.py`, `README.md`.

| # | Việc | Chi tiết | Kiểm |
|---|---|---|---|
| 3.1 | Dữ liệu kho | `GET /api/bank?dataset=&label=&sort=&offset=&limit=`: mã, lớp, frame nguồn, kích thước, khoảng cách, góc nhìn (`insert.aspect`), số điểm, mức lộ. `GET /api/bank/item?dataset=&id=`: điểm trong hệ toạ độ của hộp (mã hoá như `pack`), hộp, hướng cảm biến. | `curl`; số mẫu khớp `get_bank` |
| 3.2 | Loại mẫu | `POST /api/bank/exclude {dataset, id, on}` ghi `data/<tên bộ>.exclude.json`; `get_bank` bỏ các mã đó; khoá cache tính cả thời điểm sửa file này. | `demo()`: loại một mã, kho giảm 1, lô sau không dùng mã đó |
| 3.3 | Đặt bằng đúng một mẫu | `picks_arg` nhận `donor` (chuỗi, phải có trong kho). `insert_one`: có `pk["donor"]` thì chỉ xét mẫu đó, bỏ điều kiện khoảng cách; không đặt được thì lý do `donor_unfit`. | `demo()` trong `test_selfcheck.py`: hộp kết quả có `donor` đúng mã |
| 3.4 | Giao diện kho | Hộp thoại "Kho mẫu vật" mở từ màn Thử nhanh: lưới ô vẽ canvas 2D nhìn từ trên xuống, lọc theo lớp, xếp theo số điểm hoặc khoảng cách, tải dần theo trang. Bấm ô: khung 3D xoay được, khung hộp, mũi tên hướng đầu, mũi tên hướng cảm biến, tô màu theo cường độ hoặc độ cao, bảng số liệu, hai nút "Đặt bằng mẫu này" và "Loại khỏi kho". | Trình duyệt: mở kho `nusc.json`, xem một xe, đặt nó, loại nó |
| 3.5 | Từ vật đã chèn | Ở bảng vật của Thử nhanh: nút "Xem mẫu nguồn" mở đúng mẫu theo trường `donor` của hộp. Vật từ mô hình 3D thì hiện tên mô hình, không có nút. | Trình duyệt |

## Giai đoạn 4: phần còn lại của chèn vật (khoảng 2 đến 3 ngày)

Trạng thái: xong ngày 2026-12-04 (`dbaae73`). Khác kế hoạch: bóng nới 0,6 m mỗi mép (ở giữa bóng vật nhỏ bị che kín); ngưỡng bỏ cuộc thành 20 × (1 + số cảnh đã đạt); bản mẫu trẻ em đạt 20/20 trên `nusc_tv06_extra.json`, chỉ 3 trên `nusc_plus.json` (10 scene). Đặt theo vùng thêm vị trí để xoay hoặc bỏ, chưa kéo được từng vị trí.

| # | Việc | Chi tiết | Kiểm |
|---|---|---|---|
| 4.1 | `where.hidden_by` | Ứng viên che: hộp thật thuộc lớp yêu cầu, `moving` sai (bộ không có trường này thì nhận mọi hộp). Lấy mẫu vị trí sau vật che dọc tia từ cảm biến, lệch ngang dần; giữ vị trí có tỉ lệ điểm còn lại sau `core.occlude` nằm trong khoảng yêu cầu (sàn 25% và 5 điểm của `fit` vẫn giữ). | `demo()`: tỉ lệ còn thấy nằm trong khoảng xin |
| 4.2 | Bản mẫu "người chạy ra từ sau xe đỗ" | `scenarios/` thêm file; kết hợp `hidden_by` với `motion: cross`. | Prompt nghiệm thu 3 đạt |
| 4.3 | Thêm mô hình 3D | `mesh.BUILTIN` thêm chó, dê, hươu (tham số của `mesh.quadruped`). Nhập `.obj`: `POST /api/meshes` (tối đa 5 MB, chỉ nhận `v` và `f`, tên file làm sạch, lưu vào `meshes/`), nút trong màn Thử nhanh. Bản mô tả gọi mô hình theo tên. | `python3 mesh.py`; nhập một file `.obj`, chèn nó, xuất CVAT |

| 4.4 | "Đặt theo vùng" trong Thử nhanh | Cạnh chế độ Đặt tay: chọn lớp, số lượng, vùng (làn mình, làn ngược chiều, lề, cắt ngang), hướng, có nhóm hay không. `POST /api/place {dataset, scene, object, existing}` gọi `scenespec.place` cho frame đang xem và trả các vị trí đặt tay để người dùng sửa tiếp. | Trình duyệt: đặt 3 con bò cắt ngang đường trên một frame `nusc_plus.json`, rồi kéo sửa một con |

## Giai đoạn 5: ô prompt trong Studio (khoảng 1 ngày)

Trạng thái: xong ngày 2026-12-04. Vòng lặp nằm ở `assistant.py` (công cụ truyền vào, tự kiểm bằng API giả); `app.py` thêm `GET/POST /api/prompt` chạy ở luồng nền và trả tiến độ. Chưa thử với API thật (không có khoá trên máy).

| # | Việc | Chi tiết | Kiểm |
|---|---|---|---|
| 5.1 | Vòng gọi tool | Gọi skill `claude-api` trước. `POST /api/prompt`: `app.py` gọi API của Claude bằng `urllib`, khai báo đúng tám tool, tool chạy bằng lời gọi hàm trong tiến trình, dừng khi có bản mô tả đã qua `preview`. Key đọc từ `ANTHROPIC_API_KEY`; mô hình đổi bằng biến môi trường. | `curl` với prompt 1 trả về một bản mô tả hợp lệ |
| 5.2 | Giao diện | Ô nhập ở màn Tạo lô; hiện bản mô tả cho người dùng xem và sửa; nút chạy tạo lô qua `POST /api/runs`. Không có key thì ẩn ô, hiện hướng dẫn kết nối MCP. | Trình duyệt, có và không có key |

## Thứ tự và điểm dừng

1. Giai đoạn 1 rồi 2, theo thứ tự. Dừng ở đây đã có MCP dùng được.
2. Giai đoạn 3 không phụ thuộc 1 và 2, làm song song được; đụng chung `app.py` và `app.html` với giai đoạn 2 nên nếu song song thì làm ở worktree riêng và gộp sau.
3. Giai đoạn 4 cần 1. Giai đoạn 5 cần 2.
