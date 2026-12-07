# Dựng bản .exe của LiDAR Scene Studio

Bản .exe là `app.py` + giao diện `app.html`/`ui/` đóng gói bằng PyInstaller, mở trong cửa sổ WebView2 (pywebview). Người dùng không cần cài Python.

## Cần có

- Windows 10/11 64-bit. WebView2 Runtime có sẵn trên Windows 11 và Windows 10 đã cập nhật; máy thiếu thì cài "Evergreen Runtime" của Microsoft. Không có WebView2, app tự mở bằng trình duyệt mặc định.
- Để build: Python 3.12 (64-bit) trên máy build. Máy chạy bản .exe không cần Python.

## Build

Từ thư mục gốc repo, trong PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File source-tool\lidar-scene-studio\desktop\build_exe.ps1
```

Script làm theo thứ tự:

1. Lần đầu tạo môi trường riêng `.venv-build` trong thư mục công cụ và cài `numpy scipy matplotlib pywebview pyinstaller` (không đụng Python của máy). Các lần sau dùng lại.
2. Chạy `test_selfcheck.py`; không ra `OK` thì dừng.
3. Chạy `pyinstaller desktop\studio.spec`.
4. Máy có Inno Setup 6 thì dựng thêm bộ cài từ `desktop\installer.iss`.

Kết quả, trong `source-tool\lidar-scene-studio\dist\` (đã nằm trong `.gitignore`):

- `LiDAR-Scene-Studio-<phiên bản>-setup.exe`: bộ cài, một file, để gửi cho người dùng.
- `LiDAR Scene Studio\`: bản chạy thẳng không cần cài; file chạy là `LiDAR Scene Studio.exe`, phải đi cùng thư mục `_internal\` bên cạnh.

Phiên bản ghi vào bộ cài: `build_exe.ps1 -Version 0.2.1` (mặc định 0.2.0). Nhớ đổi cả `support.VERSION`: app so số này với tag `studio-v*` của bản phát hành để báo có bản mới.

## Bộ cài (setup.exe)

Cài Inno Setup 6 một lần: `winget install JRSoftware.InnoSetup`. Không có nó, script vẫn dựng bản .exe và bỏ qua bộ cài.

Bộ cài:

- cài cho riêng người dùng, không cần quyền admin, vào `%LOCALAPPDATA%\Programs\LiDAR Scene Studio`;
- tạo lối tắt ở Start menu, tuỳ chọn lối tắt desktop;
- gỡ được trong Settings > Apps;
- cài bản mới đè lên bản cũ được; gỡ cài đặt **không** xoá dữ liệu người dùng (bộ dữ liệu, lô) ở `%LOCALAPPDATA%\LiDAR Scene Studio`;
- hỏi ngôn ngữ khi mở (Tiếng Việt / English); ngôn ngữ đã chọn ghi vào `studio.ini` cạnh file .exe để app mở lần đầu bằng ngôn ngữ đó. Bản dịch tiếng Việt `desktop/Vietnamese.isl` lấy từ kho bản dịch không chính thức của Inno Setup (jrsoftware.org/files/istrans), giữ ghi công người dịch; các câu chào, câu kết thúc viết riêng trong `[Messages]` của `installer.iss`;
- theo giao diện sáng/tối của Windows (`WizardStyle=modern dynamic`, cần Inno Setup 6.6 trở lên); ảnh ở trang chào là hình Hairline "scan" theo token màu của app, dựng lại mỗi lần build bằng `desktop/make_wizard.py` (cần Edge và Pillow) vào `desktop/wizard/` (gitignore).

Đổi giao diện hoặc mã Python thì build lại. Biểu tượng `ui/brand/studio.ico` dựng từ `ui/brand/logo.svg` và `logo-small.svg` bằng `python desktop/make_icon.py` (cần Microsoft Edge).

## Chạy thử từ mã nguồn, không build

```powershell
pip install pywebview
python desktop.py
```

Giống bản .exe nhưng dữ liệu ở thư mục công cụ (`data/`, `runs/`) như khi chạy `app.py`.

## Bản .exe ghi gì, ở đâu

`%LOCALAPPDATA%\LiDAR Scene Studio\`:

| Thư mục, file | Nội dung |
| --- | --- |
| `data/` | bộ dữ liệu đã thêm (`<tên>.json`), kho bản đồ |
| `runs/` | các lô, file xuất CVAT, nhật ký MCP |
| `meshes/` | mô hình 3D .obj nhập thêm |
| `settings.json` | địa chỉ CVAT, token phiên CVAT online, khoá Claude API, token GitHub nếu đã lưu |
| `logs/errors.jsonl` | nhật ký lỗi (tiếng Anh), xem trong app ở Nhật ký lỗi |
| `exports/` | file zip báo lỗi đã xuất |
| `updates/` | bộ cài bản mới đã tải |
| `cvat/` | mã CVAT tải về khi cài CVAT trên máy bằng Docker |
| `webview/` | bộ nhớ của cửa sổ: giao diện đã chọn, phiên đăng nhập CVAT |
| `matplotlib/` | bộ đệm font của matplotlib, dựng ở lần mở đầu tiên |
| `app.log` | lỗi và thông báo của server, đọc khi app báo lỗi |

Bộ dữ liệu lưu đường dẫn tuyệt đối tới thư mục nuScenes, nên đừng đổi chỗ thư mục nuScenes sau khi thêm.

## Lưu ý

- App dùng cổng 8932 trên 127.0.0.1; cổng bận thì lấy cổng trống khác. Mở app lần hai khi lần một còn chạy: dùng lại server đang chạy.
- `mcp_server.py` (Claude Code, Codex) gọi Studio ở cổng 8932. Muốn nó thấy cùng lô với bản .exe thì chạy nó với `STUDIO_HOME` trỏ tới `%LOCALAPPDATA%\LiDAR Scene Studio`.
- Bản .exe và bộ cài chưa ký số: SmartScreen có thể hỏi lần đầu ("More info", "Run anyway").
- Lần mở đầu tiên mất khoảng một phút (matplotlib dựng bộ đệm font); cửa sổ hiện ngay với màn chờ. Các lần sau nhanh hơn.
- Kích thước thư mục khoảng vài trăm MB, chủ yếu là numpy, scipy, matplotlib.
