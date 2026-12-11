# Dựng bản cài LiDAR Scene Studio (Windows, macOS, Linux)

App là `app.py` + giao diện `app.html`/`ui/` đóng gói bằng PyInstaller, mở trong cửa sổ pywebview: WebView2 trên Windows, WebKit trên macOS, Qt WebEngine trên Linux. Người dùng không cần cài Python.

## Cần có

- Windows 10/11 64-bit. WebView2 Runtime có sẵn trên Windows 11 và Windows 10 đã cập nhật; máy thiếu thì cài "Evergreen Runtime" của Microsoft. Không có WebView2, app tự mở bằng trình duyệt mặc định.
- macOS: bản dựng trên runner `macos-latest` (Apple Silicon), chạy trên máy cùng kiến trúc.
- Linux: AppImage x86_64 dựng trên Ubuntu 22.04, chạy trên bản phân phối có glibc mới hơn hoặc bằng; cần `libfuse2` để mở AppImage.
- Để build: Python 3.12 (64-bit) trên máy build. Máy chạy app không cần Python. PyInstaller không dựng chéo: bản cho hệ nào phải dựng trên hệ đó.

## Phát hành cả ba bản cài (GitHub Actions)

Workflow `.github/workflows/release-studio.yml` ở gốc repo:

1. Đổi `support.VERSION` (ví dụ `0.3.0`), commit, đẩy lên `main`.
2. Đẩy tag: `git tag studio-v0.3.0 && git push origin studio-v0.3.0`.
3. Ba máy chạy song song (Windows, macOS, Ubuntu): kiểm `support.VERSION` khớp tag, chạy `test_selfcheck.py`, dựng bản cài; job cuối tạo bản phát hành của tag (nếu chưa có) và gắn `…-setup.exe`, `….dmg`, `…-x86_64.AppImage`.

Dựng thử mà không phát hành: tab Actions > "Release LiDAR Scene Studio" > Run workflow, nhập phiên bản; ba file nằm ở mục Artifacts của lần chạy.

Chi phí: repo riêng tư tính phút chạy macOS gấp 10 lần Linux, Windows gấp 2. Workflow chưa chạy lần nào tại thời điểm viết; lần đầu nên dùng Run workflow để xem lỗi trước khi đẩy tag.

Bản cài chưa ký số:

- Windows: SmartScreen có thể hỏi lần đầu ("More info", "Run anyway").
- macOS: Gatekeeper chặn lần mở đầu; chuột phải vào app > Open > Open, hoặc `xattr -dr com.apple.quarantine "/Applications/LiDAR Scene Studio.app"`.
- Linux: `chmod +x LiDAR-Scene-Studio-*.AppImage` rồi mở.

## Build tay trên Windows

Từ thư mục gốc repo, trong PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File source-tool\lidar-scene-studio\desktop\build_exe.ps1
```

Script làm theo thứ tự:

1. Lần đầu tạo môi trường riêng `.venv-build` trong thư mục công cụ và cài các gói trong `desktop/requirements-build.txt` (không đụng Python của máy). Các lần sau dùng lại.
2. Chạy `test_selfcheck.py`; không ra `OK` thì dừng.
3. Chạy `pyinstaller desktop\studio.spec`.
4. Máy có Inno Setup 6 thì dựng thêm bộ cài từ `desktop\installer.iss`.

Kết quả, trong `source-tool\lidar-scene-studio\dist\` (đã nằm trong `.gitignore`):

- `LiDAR-Scene-Studio-<phiên bản>-setup.exe`: bộ cài, một file, để gửi cho người dùng.
- `LiDAR Scene Studio\`: bản chạy thẳng không cần cài; file chạy là `LiDAR Scene Studio.exe`, phải đi cùng thư mục `_internal\` bên cạnh.

Phiên bản ghi vào bộ cài: `build_exe.ps1 -Version 0.3.1` (mặc định 0.3.0). Nhớ đổi cả `support.VERSION`: app so số này với tag `studio-v*` của bản phát hành để báo có bản mới.

## Build tay trên macOS, Linux

Từ thư mục công cụ:

```sh
sh desktop/build_unix.sh 0.3.0
```

Script tạo `.venv-build`, cài gói (Linux thêm `pywebview[qt]`), chạy `test_selfcheck.py`, chạy PyInstaller, rồi:

- macOS: đóng `LiDAR Scene Studio.app` cùng lối tắt tới Applications vào `dist/LiDAR-Scene-Studio-<phiên bản>.dmg` (`hdiutil`, có sẵn).
- Linux: dựng `dist/AppDir` (AppRun, file .desktop, icon `ui/brand/logo-256.png`) rồi `appimagetool` ra `dist/LiDAR-Scene-Studio-<phiên bản>-x86_64.AppImage`; cần `appimagetool` trong PATH.

Không có trình gỡ cài đặt riêng: macOS kéo app vào Thùng rác, Linux xoá file AppImage. Dữ liệu người dùng giữ lại như trên Windows. Lời chào tạm biệt khi gỡ chỉ có ở bộ cài Windows.

## Bộ cài Windows (setup.exe)

Cài Inno Setup 6 một lần: `winget install JRSoftware.InnoSetup`. Không có nó, script vẫn dựng bản .exe và bỏ qua bộ cài.

Bộ cài:

- cài cho riêng người dùng, không cần quyền admin, vào `%LOCALAPPDATA%\Programs\LiDAR Scene Studio`;
- tạo lối tắt ở Start menu, tuỳ chọn lối tắt desktop;
- gỡ được trong Settings > Apps; khi gỡ hiện hộp thoại "Rất tiếc khi thấy bạn rời đi" (nói rõ dữ liệu được giữ, có nút "Giữ lại app"); gỡ im lặng (`/SILENT`) thì bỏ qua hộp thoại;
- trang kết thúc cảm ơn người dùng đã chọn app;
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

## Bản đóng gói ghi gì, ở đâu

Windows `%LOCALAPPDATA%\LiDAR Scene Studio\`, macOS `~/Library/Application Support/LiDAR Scene Studio/`, Linux `~/.local/share/lidar-scene-studio/` (hoặc `$XDG_DATA_HOME`):

| Thư mục, file | Nội dung |
| --- | --- |
| `data/` | bộ dữ liệu đã thêm (`<tên>.json`), kho bản đồ |
| `runs/` | các lô, file xuất CVAT, nhật ký MCP |
| `meshes/` | mô hình 3D .obj nhập thêm |
| `settings.json` | địa chỉ CVAT, token phiên CVAT online, lựa chọn AI (nhà cung cấp, model, mức suy nghĩ), khoá API Claude/OpenAI/Gemini/nhà cung cấp khác, token GitHub nếu đã lưu |
| `logs/errors.jsonl` | nhật ký lỗi (tiếng Anh), xem trong app ở Nhật ký lỗi |
| `exports/` | file zip báo lỗi đã xuất |
| `updates/` | bộ cài bản mới đã tải |
| `cvat/` | mã CVAT tải về khi cài CVAT trên máy bằng Docker |
| `webview/` | bộ nhớ của cửa sổ: giao diện đã chọn, phím tắt đã đổi, phiên đăng nhập CVAT |
| `matplotlib/` | bộ đệm font của matplotlib, dựng ở lần mở đầu tiên |
| `app.log` | lỗi và thông báo của server, đọc khi app báo lỗi |
| `runs/p1p2_state/`, `p1p2_bank/` | P1–P2: ảnh camera, snapshot duyệt vật 3D |
| `blender/`, `assets/`, `p1p2_source/` | Thành phần bổ sung tải về (xem P1–P2 trong bản cài) |

Bộ dữ liệu lưu đường dẫn tuyệt đối tới thư mục nuScenes, nên đừng đổi chỗ thư mục nuScenes sau khi thêm.

## P1–P2 trong bản cài

Bộ cài có sẵn mã P1–P2 (`p1_p2/`) nhưng không kèm ba thành phần nặng (`components.py`):

| Thành phần | Dung lượng | Nguồn tải | Đặt vào (thư mục dữ liệu) |
|---|---|---|---|
| Blender 5.3.1 (bản zip, chỉ Windows) | 406 MB | download.blender.org | `blender/` |
| Asset 3D: 73 GLB mà P1–P2 dùng, kèm file giấy phép | 1,8 GB | bản phát hành `p1p2-data-v1` của repo | `assets/` |
| Kho ảnh mẫu (mask xe cắt từ nuScenes, CC BY-NC-SA: chỉ dùng trong nhóm) | 14 MB | bản phát hành `p1p2-data-v1` | `p1p2_source/` |

- Bộ cài có trang "Thành phần bổ sung": mục được tích ghi vào `studio.ini` (`components=`), lần mở đầu app mở bảng tải với các mục đó.
- Tải lại lúc nào cũng được ở Cài đặt > Chung > Thành phần bổ sung. File kiểm SHA-256 rồi mới giải nén; asset và kho ảnh mẫu cần token GitHub đọc được repo (cùng token với mục Cập nhật).
- Máy đã có Blender (`C:\Program Files\Blender Foundation\Blender*`, PATH) hoặc thư mục asset riêng: chỉ chỗ ở Cài đặt > Chung, không cần tải.
- Tải xong bấm "Mở lại app": Blender + asset 3D bật vật 3D từ GLB và ảnh camera dựng bằng Blender; kho ảnh mẫu bật ảnh ghép từ ảnh thật. Ảnh ghép chạy ngay trong file .exe (`--p2-render`), không cần torch: torch chỉ dùng khi tạo kho ảnh mẫu mới (`p1_p2/generate_source_bank.py`, chạy từ mã nguồn).
- Đổi asset hay kho ảnh mẫu: đóng gói lại zip, đăng bản phát hành dữ liệu mới, sửa `DATA_TAG` và mã SHA-256 trong `components.py`.

## Lưu ý

- Tìm bản mới (Cài đặt > Cập nhật): Windows tải và chạy bộ cài; macOS mở file .dmg đã tải; Linux tải AppImage mới vào `updates/` và mở thư mục đó để người dùng thay file cũ.
- App dùng cổng 8932 trên 127.0.0.1; cổng bận thì lấy cổng trống khác. Mở app lần hai khi lần một còn chạy: dùng lại server đang chạy.
- `mcp_server.py` (Claude Code, Codex) gọi Studio ở cổng 8932. Muốn nó thấy cùng lô với bản đóng gói thì chạy nó với `STUDIO_HOME` trỏ tới thư mục dữ liệu ở trên.
- Lần mở đầu tiên mất 1–2 phút (matplotlib dựng bộ đệm font); cửa sổ hiện ngay với màn chờ ghi "Lần đầu mở mất 1 - 2 phút, bạn đợi chút nhé!". Các lần sau nhanh hơn. Sau khi mở, app dựng sẵn kho vật của bộ dữ liệu đang chọn (khoảng 90 giây với nuScenes mini, chạy nền) để câu lệnh đầu tiên ở AI Prompter không phải chờ.
- Kích thước thư mục khoảng vài trăm MB, chủ yếu là numpy, scipy, matplotlib.
