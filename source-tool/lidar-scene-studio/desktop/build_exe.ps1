# Dựng bản .exe của LiDAR Scene Studio. Chạy trong PowerShell từ bất kỳ đâu:
#   powershell -ExecutionPolicy Bypass -File source-tool\lidar-scene-studio\desktop\build_exe.ps1
# Lần đầu tạo môi trường riêng .venv-build (không đụng Python của máy); các lần sau dùng lại.
$ErrorActionPreference = "Stop"
$env:PYTHONIOENCODING = "utf-8"   # in tiếng Việt ra console không lỗi
# (chuỗi in ra để không dấu: PowerShell 5.1 đọc file .ps1 không BOM theo mã ANSI)
$tool = Split-Path -Parent $PSScriptRoot
Set-Location $tool
$py = Join-Path $tool ".venv-build\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Host "Tao moi truong build .venv-build..."
    python -m venv .venv-build
    & $py -m pip install --upgrade pip
    & $py -m pip install numpy scipy matplotlib pywebview pyinstaller
}
& $py test_selfcheck.py
if ($LASTEXITCODE -ne 0) { throw "test_selfcheck.py khong ra OK: sua loi truoc khi build." }
& $py -m PyInstaller --noconfirm --clean desktop\studio.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller loi." }
Write-Host "Xong: $tool\dist\LiDAR Scene Studio\LiDAR Scene Studio.exe"
