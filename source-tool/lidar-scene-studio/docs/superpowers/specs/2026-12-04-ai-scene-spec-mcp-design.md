# Tạo dataset cảnh hiếm từ một câu mô tả: bản mô tả cảnh, MCP, trình xem mẫu vật

Ngày 2026-12-04. Trạng thái: đã duyệt ngày 2026-12-04 (đã qua một lượt reviewer độc lập). Kế hoạch triển khai: `docs/superpowers/plans/2026-12-04-ai-scene-spec-mcp.md`.

## 1. Ý định

Người dùng kết nối Claude hoặc Codex với LiDAR Scene Studio đang chạy trên máy họ, gõ một câu như "Tạo cho tôi một bộ dataset với cảnh trâu bò đi qua đường" hoặc "Tạo bộ dataset cảnh mưa trong thành phố", và nhận về một bộ dataset mới, theo dõi được tiến độ trong lúc chờ.

Lý do: cảnh hiếm là thứ dataset thật thiếu. Hiện muốn có một cảnh hiếm, người dùng phải tự nghĩ ra cần vật gì, đặt ở đâu, rồi đặt tay từng frame ở màn Thử nhanh. Phần "nghĩ ra cảnh cần gì" giao cho AI; phần "đặt cho đúng vật lý" vẫn do nhân chèn làm.

Câu mô tả là tuỳ ý, không phải chọn từ một danh sách cảnh cố định. Nếu chỉ có vài cảnh dựng sẵn thì một hàng nút bấm là đủ, không cần prompt.

## 2. Mục tiêu, ngoài phạm vi, điều phải tránh

Mục tiêu:

1. AI đọc prompt và viết ra một **bản mô tả cảnh**: chọn frame nào, chèn vật gì, bao nhiêu, ở đâu theo nghĩa (làn, lề, cắt ngang đường), đứng yên hay di chuyển, thời tiết gì.
2. Tool thực thi bản mô tả đó bằng nhân chèn hiện có, trả lý do từng vật bị loại để AI sửa.
3. Chạy được qua MCP từ Claude Code và Codex; lô do AI tạo hiện trong màn Kết quả của Studio như mọi lô khác.
4. Có một số bản mô tả mẫu cho các cảnh hiếm thường gặp, dùng làm điểm xuất phát cho AI và làm nút bấm nhanh.
5. Trong Studio xem được từng mẫu vật trong kho: hình dáng, hướng, các điểm, nguồn gốc.
6. Thêm khả năng cho phần chèn vật, ưu tiên những gì bản mô tả cảnh cần mà nhân chưa làm được.

Ngoài phạm vi:

- Sinh point cloud từ mô hình sinh (diffusion, GAN). Mọi điểm vẫn đến từ vật thật cắt ra hoặc từ phép bắn tia vào mô hình 3D.
- Dựng cả một scene từ con số không. Tính năng chính vẫn là chèn vật vào scene có sẵn.
- Máy chủ dùng chung, tài khoản, hàng đợi nhiều người. Mọi thứ chạy trên máy người dùng.
- Huỷ lô đang chạy, chạy nhiều lô song song (`app.py` hiện chạy một lô một lúc; giữ nguyên).

Điều phải tránh (làm được mà vẫn là thất bại):

- AI tự viết toạ độ rồi tool đặt mà không qua các phép kiểm của `insert.fit` và `validate.check`.
- Prompt chỉ khớp vào vài cảnh cài cứng; prompt lạ thì báo "không hỗ trợ" dù nhân làm được.
- Gửi point cloud hoặc ảnh camera lên dịch vụ AI. AI chỉ nhận số liệu tóm tắt của scene.
- AI báo "xong" khi phần lớn vật bị loại. Kết quả phải nói rõ bao nhiêu scene đạt, bao nhiêu vật bị loại và vì sao.

## 3. Ràng buộc

- Bản web (`web/`, Cloudflare) là file tĩnh, Python chạy trong trình duyệt: không làm MCP server được. MCP gắn với bản chạy trên máy (`app.py`, cổng 8932).
- `app.py` chỉ nghe trên 127.0.0.1, kiểm `Host` và `Origin`, chỉ dùng thư viện chuẩn cho phần web. Giữ nguyên.
- Một nhân, hai bản: thuật toán sửa ở thư mục gốc, `sh web/sync.sh` chép sang `web/py/`.
- Giao diện mới của kế hoạch này chỉ làm ở bản chạy trên máy (`app.html`); người dùng đã quyết ngày 2026-12-04. "Studio" trong tài liệu này là bản đó. Bản web chỉ nhận phần nhân qua `web/sync.sh` và không được hỏng vì các thay đổi ở nhân.
- Quỹ đạo qua nhiều frame cần `pose` của từng frame. nuScenes có; VF, KITTI, zip CVAT không có.
- Chiều lái khác nhau theo nơi: nuScenes Boston đi bên phải, Singapore đi bên trái. "Làn ngược chiều" phải tính theo đó.
- Bộ VF chỉ có 5 lớp (Car, Cyclist, Pedestrian, Bus, Truck), 24 frame, không có bản đồ. Lớp hiếm đến từ mô hình 3D (`cow`, `buffalo`, file `.obj`) hoặc từ `nusc_plus.json`.
- Dữ liệu nuScenes theo giấy phép CC BY-NC-SA 4.0.
- Lô đặt tay hiện giới hạn 500 scene và `MAX_PICKS` vật mỗi scene.

## 4. Các cách đã cân nhắc

### Đặt phần AI ở đâu (người dùng đã chọn cách 3)

| Cách | Mô tả | Đánh đổi |
|---|---|---|
| 1. Claude/Codex làm bộ phân tích | MCP cấp số liệu scene và từ vựng; AI ngoài viết bản mô tả | Không cần API key, không tốn thêm tiền. Studio tự nó không có ô gõ prompt. |
| 2. AI nằm trong tool | Studio có ô prompt, `app.py` gọi API của Claude | Dùng được không cần Claude Code. Cần API key, tốn tiền, hai tầng AI khi đã ở trong Claude. |
| **3. Cả hai, chung một bản mô tả cảnh** | Làm cách 1 trước, ô prompt thêm sau | Phần thực thi viết một lần. Tốn thêm một giai đoạn cuối. |

Chọn cách 3 vì phần khó và có giá trị là bản mô tả cảnh cùng các tool cho AI "nhìn" scene, và phần đó dùng chung cho cả hai đường.

### MCP nối vào tool thế nào (tôi chọn, chưa hỏi người dùng)

| Cách | Mô tả | Đánh đổi |
|---|---|---|
| **A. Tiến trình MCP stdio mỏng, gọi HTTP vào `app.py`** | `mcp_server.py` do Claude/Codex khởi chạy; nếu `app.py` chưa chạy thì bật nó lên thành tiến trình riêng | Lô sống tiếp khi đóng phiên Claude; Studio thấy lô ngay; một chỗ giữ trạng thái. Thêm một file và một thư viện (`mcp`). |
| B. `app.py` tự nói MCP qua HTTP | Thêm đường `/mcp` vào server sẵn có | Không thêm tiến trình. Phải tự viết giao thức bằng thư viện chuẩn hoặc kéo thư viện vào `app.py`; người dùng phải bật app trước khi kết nối. |
| C. Tiến trình MCP tự chạy nhân | Không cần `app.py` | Lô chết theo phiên Claude; Studio không thấy tiến độ; hai chỗ cùng ghi `runs/`. |

Chọn A.

## 5. Thiết kế

### 5.1 Bản mô tả cảnh

Một tài liệu JSON. AI viết, người đọc được, lưu kèm lô để tái lập. Ví dụ cho "trâu bò đi qua đường, trời mưa nhẹ":

```json
{
  "name": "Trâu bò qua đường",
  "prompt": "Tạo cho tôi 1 bộ dataset với cảnh trâu bò đi qua đường",
  "dataset": "nusc_plus.json",
  "frames": { "where": { "desc_any": ["intersection", "turn"], "min_road_m2": 200 }, "scenes": 12, "length": 8 },
  "objects": [
    { "label": "buffalo", "count": [2, 4],
      "where": { "zone": "crossing", "range": [8, 30] },
      "heading": "across",
      "group": { "spacing": [1.5, 3.0] },
      "motion": { "type": "cross", "speed": 1.0 } }
  ],
  "weather": { "model": "rain", "rate": 10 },
  "seed": 42
}
```

Từ vựng (đề xuất; người xây được thêm bớt miễn giữ ý):

- `frames.where`: lọc frame theo `desc` và `location` của nuScenes, diện tích đường thấy được, số vật có sẵn, lớp vật có sẵn. `scenes`: số cảnh cần. `length`: số frame liên tiếp mỗi cảnh (1 = cảnh tĩnh).
- Mỗi frame gốc chỉ dùng một lần trong một lô (định dạng `manual` khoá theo id frame). `scenes` là số xin: không đủ frame khớp thì tool làm số tối đa được và báo hụt bao nhiêu, AI phải nói lại với người dùng. Ví dụ `nusc_plus.json` có 404 frame, 201 frame khớp `desc_any` ở trên, tức nhiều nhất 25 đoạn 8 frame.
- `objects` được để trống: lô chỉ áp thời tiết lên các frame đã chọn (cho prompt kiểu "cảnh mưa trong thành phố").
- `objects[].label`: lớp trong kho hoặc tên mô hình 3D. `count`: một số hoặc khoảng.
- `where.zone`: `ego_lane`, `oncoming_lane`, `road` (chỗ lái được bất kỳ), `roadside` (lề, vỉa hè sát đường), `crossing` (trên đường, phía trước xe), `anywhere` (bỏ luật vị trí, tức `free` hiện có).
- `where.range`: khoảng cách tới xe (m). `where.side`: `left`, `right`, `any`.
- `where.hidden_by` (tuỳ chọn): lớp vật có sẵn che một phần vật chèn, kèm tỉ lệ còn thấy. Cho cảnh "người chạy ra từ sau xe đỗ".
- `heading`: `along`, `against`, `across`, `random`, hoặc góc.
- `pose`: `side`, `roof` (vật lật, đã có).
- `group`: đặt cả nhóm quanh một điểm, giữ khoảng cách, không chồng nhau.
- `motion`: `static`, `cross` (cắt ngang đường), `along` (dọc làn), kèm tốc độ m/giây.
- `weather`: đúng các tham số `weather.simulate` đang nhận (mưa, sương, bụi nước).

### 5.2 Bộ biên dịch

File mới `scenespec.py` ở thư mục gốc (thuộc nhân, chép sang web được). Ba hàm chính:

1. `validate(spec, ds)`: kiểm định dạng, lớp có trong kho hoặc mô hình 3D, khả năng của bộ dữ liệu (ví dụ `motion` khác `static` mà bộ không có `pose` thì báo lỗi rõ ràng kèm cách sửa). Trả danh sách lỗi cho AI đọc.
2. `select(spec, ds)`: chọn các frame khớp `frames.where`.
3. `compile(spec, ds)`: với mỗi frame, đổi vị trí theo nghĩa thành toạ độ, thử đặt bằng `insert.insert_one`, và trả đúng định dạng `manual` mà `app.start_run` đã nhận: `{id frame: [{x, y, label, yaw, free, pose, size, track}]}` cùng tham số thời tiết.

Nhờ đó phần chạy lô, chấm, thống kê, xuất CVAT không phải viết lại.

Đổi vị trí theo nghĩa:

- Có bản đồ (nuScenes): vùng lấy từ `Ground.road`, `Ground.walk`, `Ground.exact`; hướng làn từ `maps.lane_yaw`.
- Không có bản đồ: vùng lấy từ ước lượng hình học của `Ground`; hướng làn coi như trùng trục tiến của xe; `ego_lane` là dải rộng 3,5 m trước xe. Kết quả ghi rõ là ước lượng.
- Cách tìm chỗ: lấy mẫu các ô của vùng trong khoảng `range`, thử lần lượt qua `insert_one` như `webapi.suggest` đang làm, giữ ô đầu tiên đặt được và không bị checker báo lỗi.

Mọi vật vẫn qua đủ các phép kiểm hiện có. Bộ biên dịch không có đường tắt nào bỏ qua `fit`.

Giữ hay bỏ, và đếm thế nào:

- Đơn vị chấm là frame, báo thêm theo đoạn. `validate.check` hiện coi frame không có vật chèn là không hợp lệ; với lô từ bản mô tả, frame không có vật chèn được đếm riêng ("chỉ thời tiết" hoặc "vật chưa vào tầm"), không tính vào mẫu số của tỉ lệ hợp lệ. Việc này cần một thay đổi nhỏ ở phần tóm tắt, không đổi luật chấm từng vật.
- Đoạn nhiều frame: giữ đoạn nếu vật đặt được ở ít nhất một nửa số frame và các frame còn lại chỉ trượt vì bị che hoặc ra ngoài tầm. Trượt vì lý do khác (chồng vật, lệch mặt đất) thì bỏ cả đoạn và ghi lý do.
- Lô chỉ thời tiết: không có tỉ lệ hợp lệ của vật chèn; báo số frame, tham số thời tiết, tỉ lệ điểm còn lại.

### 5.3 Cho AI nhìn scene

AI cần số liệu để suy luận, không cần điểm. Hai hàm, trả JSON ngắn:

- Tóm tắt bộ dữ liệu: số frame, các lớp và số vật nguồn mỗi lớp, mô hình 3D có sẵn, có bản đồ không, có `pose` không, các từ xuất hiện trong `desc`, các `location`.
- Tóm tắt một frame: `desc`, `location`, từng vật có sẵn (lớp, x, y, hướng, khoảng cách), diện tích đường theo 9 ô (trái, giữa, phải × gần, vừa, xa) và trong mỗi ô còn trống bao nhiêu, hướng làn tại vài điểm. Tuỳ chọn kèm một ảnh nhìn từ trên xuống (đã có `tools.render`).

### 5.4 MCP

File mới `mcp_server.py`, giao thức stdio, dùng thư viện Python `mcp` chính thức. Nó là máy khách HTTP của `app.py`: lúc khởi động kiểm `127.0.0.1:8932`, chưa có thì chạy `python3 app.py` thành tiến trình tách rời.

Tám tool:

| Tool | Việc | Đường HTTP trong `app.py` |
|---|---|---|
| `list_datasets` | Tóm tắt các bộ dữ liệu | mở rộng `GET /api/datasets` |
| `find_frames` | Frame khớp điều kiện | mới |
| `describe_frame` | Tóm tắt một frame, tuỳ chọn kèm ảnh | mới |
| `spec_reference` | Từ vựng của bản mô tả, các bản mẫu | mới |
| `preview_spec` | Biên dịch thử trên vài frame: vật nào đặt được, vật nào bị loại và vì sao | mới |
| `start_dataset` | Chạy cả lô, trả mã lô | `POST /api/runs` nhận thêm `spec` |
| `get_status` | Giai đoạn, số đã xong trên tổng, phần trăm; xong thì trả tóm tắt và đường dẫn. Có tham số chờ tối đa N giây để AI khỏi hỏi dồn | `GET /api/job`, `GET /api/runs/<mã>` |
| `export_dataset` | Xuất gói CVAT, trả đường dẫn file trên máy | `POST /api/runs/<mã>/export` |

Vòng làm việc mà mô tả tool hướng AI đi theo: xem bộ dữ liệu, đọc từ vựng, viết bản mô tả, thử trên vài frame, sửa theo lý do bị loại, chạy lô, báo tiến độ, báo kết quả kèm tỉ lệ đạt.

Kết nối (người xây kiểm lại theo tài liệu hiện hành của từng công cụ):

```sh
claude mcp add lidar-scene-studio -- python3 /đường/dẫn/lidar-scene-studio/mcp_server.py
```

Codex: thêm mục `[mcp_servers.lidar-scene-studio]` với `command` và `args` tương ứng vào `~/.codex/config.toml`.

### 5.5 Theo dõi tiến độ

- Trong Claude/Codex: `get_status`.
- Trong Studio: màn Kết quả đã hiện lô đang chạy. Thêm: `meta.json` của lô lưu `prompt` và `spec`; trang lô hiện câu prompt, bản mô tả, và bảng "yêu cầu so với thực tế" (xin 40 cảnh, được 36; xin 2 đến 4 con mỗi cảnh, trung bình 2,7; lý do loại).
- Gói xuất kèm `dataset_card.md`: prompt, bản mô tả, số liệu, giới hạn. Người nhận dataset biết nó được tạo thế nào.

### 5.6 Bản mô tả mẫu cho cảnh hiếm

Thư mục `scenarios/*.json`, mỗi file là một bản mô tả cảnh hợp lệ kèm một dòng giải thích. Dùng ở ba chỗ: AI đọc qua `spec_reference` để bắt chước và sửa; Studio hiện thành nút "Tạo từ mẫu"; bộ kiểm tự động chạy từng mẫu. Đợt đầu (đề xuất):

1. Gia súc qua đường (`buffalo`, `cow`, nhóm, cắt ngang).
2. Mưa to trong phố (chọn frame phố, mưa và bụi nước).
3. Người chạy ra từ sau xe đỗ (`hidden_by`).
4. Xe lật chắn làn (`pose: side`, `zone: ego_lane`).
5. Đám đông qua ngã tư trong sương.
6. Xe đi ngược chiều trên làn mình.

### 5.7 Trình xem mẫu vật

Nơi đặt (người dùng đã quyết): bản chạy trên máy, `app.html`, nơi có lô, bản đồ và kho vật mà lô của AI dùng. Kho lấy từ `app.get_bank`.

- Dữ liệu: hai đường HTTP mới trong `app.py`, một liệt kê mẫu trong kho theo lớp (mã, lớp, frame nguồn, kích thước hộp, khoảng cách và góc nhìn lúc được quét, số điểm, mức lộ nếu có) và một trả các điểm của một mẫu trong hệ toạ độ của hộp.
- Giao diện: bảng "Kho mẫu vật" mở từ thanh vật phẩm. Lưới ô nhỏ, mỗi ô vẽ mẫu nhìn từ trên xuống bằng canvas 2D; lọc theo lớp; xếp theo số điểm hoặc khoảng cách. Bấm một ô: xem 3D xoay được, có khung hộp, mũi tên hướng đầu, mũi tên hướng cảm biến đã nhìn vật, tô màu theo cường độ hoặc độ cao, bảng số liệu.
- Hai thao tác nối sang việc chèn: **Đặt bằng đúng mẫu này** (vị trí đặt tay mang thêm mã mẫu) và **Loại mẫu khỏi kho** (mẫu xấu, cắt lẫn nền).
- Từ một vật đã chèn trong scene: nút "Xem mẫu nguồn" mở đúng mẫu đó.
- Danh sách mẫu bị loại lưu cạnh bộ dữ liệu (`data/<tên bộ>.exclude.json`); `get_bank` đọc file này, nên nó có hiệu lực với cả Thử nhanh lẫn lô do AI tạo.

### 5.8 Làm giàu phần chèn vật

Xếp theo thứ tự cần cho bản mô tả cảnh:

1. **Đặt theo nghĩa** (mục 5.2). Trong Studio thành lựa chọn "Đặt theo vùng" ở màn Thử nhanh, cạnh chế độ Đặt tay.
2. **Đặt theo nhóm**: một điểm neo, N thành viên, khoảng cách tối thiểu và tối đa, hướng chung có lệch nhẹ.
3. **Chọn và loại mẫu nguồn** (mục 5.7).
4. **Vật bị che có chủ ý** (`hidden_by`): tìm chỗ sau một vật có sẵn sao cho phần còn thấy nằm trong khoảng yêu cầu, dùng phép che khuất `core.occlude` đã có. Hộp nuScenes có trường `moving`, đủ để nhận ra xe đang đỗ.
5. **Nhóm di chuyển**: mỗi thành viên một `track`, cùng vectơ dịch chuyển.
6. **Thêm mô hình 3D**: vài hình bốn chân tham số hoá khác (chó, dê, hươu) từ `mesh.quadruped`; nhập file `.obj` từ Studio và qua bản mô tả.
7. **Chuyển động trên bộ không có vị trí xe**: không làm trên VF. Reviewer đã kiểm dữ liệu: 24 frame VF cách nhau 2 đến 30 giây, không liên tiếp, nên không có chuyển động nào để nội suy. `validate` của bản mô tả nói rõ lý do này cho AI. Bộ KITTI hoặc zip CVAT có frame liên tiếp thì để sau, khi có người cần.

### 5.9 Ô prompt trong Studio (giai đoạn cuối)

Ở bản chạy trên máy: một ô nhập trong màn Tạo lô. `app.py` gọi API của Claude với cùng tám tool ở trên (gọi thẳng hàm trong tiến trình), hiện bản mô tả cho người dùng xem và sửa trước khi chạy. API key chỉ đọc từ biến môi trường `ANTHROPIC_API_KEY`, không lưu vào file, không gửi xuống trình duyệt. Không có key thì ô prompt ẩn và hiện hướng dẫn kết nối MCP.

## 6. Các giai đoạn

| # | Giai đoạn | Xong khi | Ước lượng |
|---|---|---|---|
| 1 | Bản mô tả cảnh, bộ biên dịch, đặt theo nghĩa, đặt theo nhóm, nhóm di chuyển (5.8 mục 1, 2, 5) | `python3 scenespec.py --spec scenarios/gia-suc-qua-duong.json --preview 3` in ra vật đặt được và lý do loại; có kiểm tự động | 3 ngày |
| 2 | Đường HTTP mới, `mcp_server.py`, 5 bản mẫu (trừ bản 3), trang lô hiện prompt và bản mô tả, `dataset_card.md` | Từ Claude Code, prompt nghiệm thu 1, 2, 4, 5 ở mục 7 đạt | 2 ngày |
| 3 | Trình xem mẫu vật, chọn và loại mẫu | Mở kho, xem một mẫu 3D, đặt bằng đúng mẫu đó, loại một mẫu và mẫu đó không còn được dùng | 2 ngày |
| 4 | Phần còn lại của mục 5.8 (4 và 6), bản mẫu 3 | Prompt nghiệm thu 3 đạt; nhập được một file `.obj` và chèn nó | 2 đến 3 ngày |
| 5 | Ô prompt trong Studio | Gõ prompt trong Studio, xem bản mô tả, bấm chạy | 1 ngày |

Giai đoạn 1 và 2 phải theo thứ tự. Giai đoạn 3 độc lập, làm song song được. Mỗi giai đoạn tự đứng được: dừng sau giai đoạn 2 vẫn có sản phẩm dùng được.

## 7. Nghiệm thu

Năm prompt, gõ nguyên văn trong Claude Code đã kết nối MCP, không gợi ý thêm:

1. "Tạo cho tôi 1 bộ dataset với cảnh trâu bò đi qua đường"
2. "Tạo bộ dataset cảnh mưa trong thành phố"
3. "Tạo 20 cảnh có trẻ em chạy ra từ sau xe đang đỗ"
4. "Tạo cảnh xe tải lật chắn ngang làn của xe mình, trời sương mù"
5. Một prompt nằm ngoài khả năng, ví dụ "cảnh tuyết rơi ban đêm có máy bay hạ cánh": AI phải nói rõ phần nào làm được, phần nào không, không âm thầm bỏ.

Đạt khi: prompt 1 đến 4 ra gói CVAT nhập được; báo cáo cuối có tỉ lệ scene hợp lệ theo `validate.check` và lý do loại; lô hiện trong Studio kèm prompt; không có point cloud nào rời máy.

## 8. Để người xây quyết

- Tên trường và cấu trúc chính xác của bản mô tả cảnh, miễn giữ các ý ở mục 5.1.
- Cách lấy mẫu ô và thứ tự thử trong bộ biên dịch.
- Bố cục chi tiết của bảng Kho mẫu vật (theo phong cách studio chuyên nghiệp đang dùng, không biểu tượng vui nhộn).
- Mô hình Claude dùng cho ô prompt (mặc định bản mới nhất, đổi được bằng biến môi trường).
- Có gửi thông báo tiến độ của giao thức MCP trong lúc `get_status` chờ hay không.

## 9. Những chỗ tôi tự chọn, cần người dùng xem lại

1. MCP là tiến trình stdio mỏng gọi HTTP vào `app.py` (cách A, mục 4), thêm phụ thuộc `mcp`.
2. (Người dùng đã quyết, không còn là lựa chọn của tôi.) Mọi giao diện mới làm ở bản chạy trên máy; bản web không có trong kế hoạch này.
3. Ô prompt trong Studio làm cuối cùng.
4. Sáu bản mẫu ở mục 5.6 và năm prompt nghiệm thu ở mục 7.
5. AI chỉ nhận số liệu tóm tắt và tuỳ chọn một ảnh nhìn từ trên xuống, không nhận point cloud.
6. Chuyển động trên bộ VF xếp cuối và có thể kết thúc bằng "không làm được".
7. Không làm huỷ lô và chạy song song.
8. Các ước lượng thời gian tính cho một người làm cùng Claude, chưa kể thời gian duyệt.
9. Mỗi frame gốc chỉ dùng một lần mỗi lô; thiếu frame thì làm ít hơn số xin và báo hụt (mục 5.1).
10. Cách đếm frame không có vật chèn và luật giữ hay bỏ một đoạn nhiều frame (mục 5.2).
11. `hidden_by` và bản mẫu "người chạy ra từ sau xe đỗ" lùi sang giai đoạn 4; nhóm di chuyển kéo lên giai đoạn 1.

## 10. Ghi chú môi trường

`python3` trên máy phát triển là 3.11; thư viện `mcp` chưa cài.
