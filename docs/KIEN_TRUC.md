# Sơ đồ kiến trúc: LiDAR Scene Studio

*Cập nhật 12/12/2026. Mã nguồn: [`source-tool/lidar-scene-studio/`](../source-tool/lidar-scene-studio/).*

## 1. Tổng thể

Mọi giao diện dùng chung một nhân thuật toán viết bằng Python và numpy. Bản desktop nhập thẳng các module của nhân; bản web chạy bản chép của nhân trong trình duyệt; phần AI (MCP, Prompter) gọi vào bản desktop. Mọi bước đọc và ghi cùng định dạng `dataset.json`, nên đầu ra của bước này là đầu vào của bước sau.

```mermaid
flowchart TB
    subgraph SRC[Dữ liệu nguồn]
        NUS[nuScenes<br/>LiDAR + nhãn + bản đồ + lidarseg]
        VF[Bộ VF<br/>LiDAR + nhãn, không bản đồ]
        MESH[Mô hình 3D<br/>mesh.py BUILTIN, meshes/*.obj, GLB]
    end

    ADP[adapters.py<br/>chuẩn hoá về dataset.json]
    NUS --> ADP
    VF --> ADP

    subgraph CORE[Nhân thuật toán: numpy, dùng chung]
        INS[insert.py<br/>kho vật nguồn, đặt vật B0/P1, đặt tay, quỹ đạo]
        GEO[core.py + maps.py<br/>mặt đất, vùng lái được, z-buffer che khuất]
        MSH[mesh.py<br/>bắn tia của scene vào lưới tam giác]
        WX[weather.py<br/>mưa, sương, bụi nước, lỗi cảm biến]
        VAL[validate.py<br/>checker E1–E5, W5–W8, bẫy]
        CV[cvatio.py<br/>xuất CVAT 3D]
    end

    ADP --> INS
    MESH --> MSH --> INS
    INS --> GEO
    INS --> WX --> VAL
    INS --> VAL
    VAL --> OUT[Lô dữ liệu đầu ra<br/>.bin + dataset.json + manifest.jsonl + checks.csv]
    OUT --> CV --> CVAT[CVAT: duyệt nhãn]

    subgraph UI[Giao diện]
        DESK[Bản desktop<br/>desktop.py pywebview + app.py máy chủ HTTP :8932 + app.html/ui]
        WEB[Bản web tĩnh<br/>web/index.html + app.js + worker.js<br/>Pyodide chạy nhân ngay trong trình duyệt]
    end

    DESK --> CORE
    WEB -->|bản chép web/py/ do sync.sh tạo| CORE

    subgraph AI[Tạo cảnh hiếm bằng câu lệnh]
        PR[AI Prompter<br/>prompter.py + assistant.py<br/>Claude Messages API]
        MCP[mcp_server.py<br/>Claude Code / Codex]
        SPEC[scenespec.py<br/>scenarios/*.json → vị trí đặt]
    end

    PR --> SPEC
    MCP -->|HTTP| DESK
    SPEC --> INS
```

## 2. Các thành phần

| Thành phần | File chính | Việc |
|---|---|---|
| Chuẩn hoá dữ liệu | `adapters.py` | Đọc nuScenes (kể cả bản đồ, lidarseg) hoặc VF, ghi `dataset.json`: đường dẫn `.bin` và danh sách cuboid |
| Chèn vật | `insert.py`, `core.py`, `maps.py` | Chọn vật nguồn và vị trí; bám mặt đất; kiểm vùng lái được và hướng làn; z-buffer hai chiều |
| Vật từ mô hình 3D | `mesh.py` | Trâu, bò, chó, xe hàng rong, xe máy chở hàng, lốp, cành cây…: bắn đúng chùm tia của scene vào lưới tam giác |
| Thời tiết | `weather.py` | Mưa (đường ướt, giọt gần cảm biến, suy hao), sương (suy giảm theo khoảng cách), bụi nước sau xe, lỗi cảm biến; bỏ nhãn còn 0 điểm |
| Kiểm tra hợp lệ | `validate.py` | Mã chặn E1–E5 và cảnh báo W5–W8; sinh scene bẫy để đo checker |
| Xuất nhãn | `cvatio.py`, `tools.py cvat` | Gói task CVAT 3D và nhãn Datumaro |
| Bản desktop | `desktop.py`, `app.py`, `app.html`, `ui/` | Cửa sổ pywebview bọc máy chủ HTTP nội bộ (cổng 8932). Đóng gói exe bằng PyInstaller (`desktop/studio.spec`) và bộ cài Inno Setup |
| Bản web | `web/` (`index.html`, `app.js`, `worker.js`, `py/`) | Trang tĩnh. Pyodide chạy nhân trong Web Worker, không có code phía máy chủ. Triển khai lên Cloudflare Workers (`wrangler.jsonc`) |
| Cảnh hiếm từ câu lệnh | `prompter.py`, `assistant.py`, `scenespec.py`, `scenarios/*.json`, `mcp_server.py` | Câu mô tả → bản mô tả cảnh JSON → vị trí đặt → lô dữ liệu |
| Đo lường và kiểm chứng | `tools.py`, `verify.py`, `detcheck.py`, `rarity.py`, `calib_rain.py`, `docs/fog-validation/` | Báo cáo B0/P1, duyệt mù, độ chính xác khi không có bản đồ, detector độc lập, độ hiếm, hiệu chỉnh mưa, đối chiếu sương |
| Chèn đồng bộ ảnh camera (thử nghiệm) | [`p1_p2/`](../p1_p2/) | Ghép vật chèn lên 6 ảnh camera; launcher riêng ở cổng 8941, vá giao diện lúc chạy, không sửa file của Studio |

## 3. Luồng một lô dữ liệu

```mermaid
sequenceDiagram
    actor U as Người dùng
    participant S as Studio (desktop/web)
    participant I as insert.py
    participant W as weather.py
    participant V as validate.py
    participant C as CVAT
    U->>S: chọn bộ dữ liệu, vật, số lượng, thời tiết (hoặc gõ câu lệnh)
    S->>I: chèn vật vào từng frame
    I-->>S: điểm + cuboid mới, lý do loại từng vị trí
    S->>W: phủ mưa/sương (tuỳ chọn)
    W-->>S: point cloud sau thời tiết, nhãn 0 điểm bị bỏ
    S->>V: chấm E1–E5, W5–W8
    V-->>S: checks.csv, tỉ lệ scene hợp lệ
    S-->>U: xem 3D, bảng kết quả, tải lô
    U->>C: đẩy sang CVAT để duyệt (tuỳ chọn)
```

## 4. Ràng buộc thiết kế

- **Một nhân, hai bản.** Chỉ sửa thuật toán ở các file gốc rồi chạy `sh web/sync.sh`. `test_selfcheck.py` báo lỗi nếu `web/py/` lệch với nhân.
- **Nhân chỉ dùng numpy**, vì Pyodide không nạp scipy; `nd.py` thay cho `scipy.ndimage`. scipy chỉ dùng ở phần desktop và công cụ đo.
- **Không có framework học máy trong nhân.** Detector (`pillarnet.py`, MMDetection3D) chỉ dùng để đánh giá, chạy trong môi trường riêng.
- **Truy vết được.** Mỗi vật chèn ghi nguồn gốc (frame, vật nguồn, phép biến đổi) vào `manifest.jsonl`.
