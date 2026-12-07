; Bộ cài LiDAR Scene Studio (Inno Setup 6). build_exe.ps1 gọi file này sau PyInstaller:
;   ISCC.exe /DAppVersion=0.1.0 desktop\installer.iss
; Cài cho riêng người dùng (không cần quyền admin) vào %LOCALAPPDATA%\Programs; có lối tắt Start menu, tuỳ chọn lối tắt
; desktop, gỡ được trong Settings > Apps. Gỡ cài đặt không xoá dữ liệu người dùng ở %LOCALAPPDATA%\LiDAR Scene Studio.
; File lưu UTF-8 có BOM: Inno Setup 6 chỉ đọc UTF-8 khi có BOM.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "LiDAR Scene Studio"
#define AppExe "LiDAR Scene Studio.exe"

[Setup]
AppId={{944A1022-1751-41F9-B9E9-08BDA6BBF8B0}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Nhóm N3-08C
AppPublisherURL=https://github.com/AI20K-Build-Phase-Cohort-5/A-001
DefaultDirName={autopf}\{#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=LiDAR-Scene-Studio-{#AppVersion}-setup
SetupIconFile=..\ui\brand\studio.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
; app đang mở thì báo đóng trước khi cài đè hoặc gỡ
CloseApplications=yes

[Languages]
; Inno Setup không kèm tiếng Việt: dùng tiếng Anh cho các bước của bộ cài
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
; cả thư mục PyInstaller: file .exe cần _internal\ bên cạnh
Source: "..\dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; cài đè bản mới: xoá thư viện cũ để không lẫn phiên bản numpy, scipy
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
