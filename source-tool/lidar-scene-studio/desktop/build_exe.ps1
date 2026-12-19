# Dựng bản .exe của LiDAR Scene Studio. Chạy trong PowerShell từ bất kỳ đâu:
#   powershell -ExecutionPolicy Bypass -File source-tool\lidar-scene-studio\desktop\build_exe.ps1
# Lần đầu tạo môi trường riêng .venv-build (không đụng Python của máy); các lần sau dùng lại.
# Có Inno Setup 6 thì dựng thêm bộ cài dist\LiDAR-Scene-Studio-<phiên bản>-setup.exe (desktop\installer.iss).
param([string]$Version = "0.8.11")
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
    & $py -m pip install -r desktop\requirements-build.txt
}
& $py test_selfcheck.py
if ($LASTEXITCODE -ne 0) { throw "test_selfcheck.py khong ra OK: sua loi truoc khi build." }
$env:STUDIO_VERSION = $Version
& $py -m PyInstaller --noconfirm --clean desktop\studio.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller loi." }
Write-Host "Xong: $tool\dist\LiDAR Scene Studio\LiDAR Scene Studio.exe"
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { Write-Host "Khong thay Inno Setup 6: bo qua setup.exe (cai: winget install JRSoftware.InnoSetup)"; exit 0 }
& $py desktop\make_wizard.py   # anh line-art cho bo cai (can Edge + Pillow)
if ($LASTEXITCODE -ne 0) { throw "make_wizard.py loi." }
& $iscc "/DAppVersion=$Version" desktop\installer.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup loi." }
Write-Host "Xong: $tool\dist\LiDAR-Scene-Studio-$Version-setup.exe"
