; Bộ cài LiDAR Scene Studio (Inno Setup 6.7+). build_exe.ps1 gọi file này sau PyInstaller và make_wizard.py:
;   ISCC.exe /DAppVersion=0.2.0 desktop\installer.iss
; Cài cho riêng người dùng (không cần quyền admin) vào %LOCALAPPDATA%\Programs; có lối tắt Start menu, tuỳ chọn lối tắt
; desktop, gỡ được trong Settings > Apps. Gỡ cài đặt không xoá dữ liệu người dùng ở %LOCALAPPDATA%\LiDAR Scene Studio.
; Hỏi ngôn ngữ (Tiếng Việt / English) khi mở; ngôn ngữ đã chọn ghi vào {app}\studio.ini để app mở lần đầu bằng ngôn ngữ đó.
; Ảnh trang chào là hình Hairline "scan" theo token màu của app, bản sáng và tối theo giao diện Windows (desktop\make_wizard.py).
; File lưu UTF-8 có BOM: Inno Setup 6 chỉ đọc UTF-8 khi có BOM (Vietnamese.isl cũng vậy).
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
; theo giao diện sáng/tối của Windows; ảnh không kéo giãn, phần dư lấp bằng màu nền giấy của app
WizardStyle=modern dynamic
WizardImageFile=wizard\large.bmp,wizard\large@2x.bmp
WizardImageFileDynamicDark=wizard\large-dark.bmp,wizard\large@2x-dark.bmp
WizardSmallImageFile=wizard\small.bmp,wizard\small@2x.bmp
WizardSmallImageFileDynamicDark=wizard\small-dark.bmp,wizard\small@2x-dark.bmp
WizardImageStretch=no
WizardImageBackColor=#f0f4f6
WizardImageBackColorDynamicDark=#04090c
WizardSmallImageBackColor=#f0f4f6
WizardSmallImageBackColorDynamicDark=#04090c
ShowLanguageDialog=yes
; Inno 6 mặc định ẩn trang chào: bật lại để có ảnh line-art và lời giới thiệu
DisableWelcomePage=no
; app đang mở thì báo đóng trước khi cài đè hoặc gỡ
CloseApplications=yes

[Languages]
; tiếng Việt đứng đầu: máy không khớp ngôn ngữ nào thì chọn sẵn tiếng Việt.
; Vietnamese.isl lấy từ kho bản dịch không chính thức của Inno Setup (jrsoftware.org/files/istrans), giữ nguyên ghi công người dịch.
Name: "vi"; MessagesFile: "Vietnamese.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Messages]
vi.SelectLanguageLabel=Chọn ngôn ngữ cho bộ cài. App cũng sẽ mở bằng ngôn ngữ này.
en.SelectLanguageLabel=Choose the setup language. The app will open in this language too.
vi.WelcomeLabel1=Chào mừng đến với [name]
en.WelcomeLabel1=Welcome to [name]
vi.WelcomeLabel2=Bộ cài sẽ đặt [name/ver] vào máy bạn.%n%nỨng dụng lấy vật thể có nhãn (kèm cuboid) từ scene LiDAR này chèn sang scene khác, thêm mưa hoặc sương mù, rồi tự kiểm tra scene còn hợp lệ không.%n%nKhông cần quyền admin, không cần cài Python. Docker chỉ cần khi bạn muốn bật CVAT ngay trên máy.
en.WelcomeLabel2=Setup will install [name/ver] on your computer.%n%nThe app takes labelled objects (with their cuboids) from one LiDAR scene, inserts them into another, adds rain or fog, then checks whether each scene is still valid.%n%nNo admin rights and no Python needed. Docker is only needed if you want to run CVAT on this machine.
vi.FinishedLabelNoIcons=Đã cài xong [name].%n%nLần đầu mở, app hỏi ngôn ngữ và giao diện sáng/tối rồi dẫn bạn qua từng bước. Gặp lỗi: mở Nhật ký lỗi trong app để sao chép hoặc xuất file gửi nhóm phát triển.
en.FinishedLabelNoIcons=[name] is installed.%n%nOn first start the app asks for your language and light or dark theme, then walks you through each step. If something goes wrong, open the Error log in the app to copy it or export a file for the developers.
vi.FinishedLabel=Đã cài xong [name]. Mở app từ Start menu hoặc lối tắt vừa tạo.%n%nLần đầu mở, app hỏi ngôn ngữ và giao diện sáng/tối rồi dẫn bạn qua từng bước. Gặp lỗi: mở Nhật ký lỗi trong app để sao chép hoặc xuất file gửi nhóm phát triển.
en.FinishedLabel=[name] is installed. Open it from the Start menu or the shortcut just created.%n%nOn first start the app asks for your language and light or dark theme, then walks you through each step. If something goes wrong, open the Error log in the app to copy it or export a file for the developers.
vi.BeveledLabel=LiDAR Scene Studio {#AppVersion}
en.BeveledLabel=LiDAR Scene Studio {#AppVersion}

[CustomMessages]
vi.DataNote=Dữ liệu của bạn (bộ dữ liệu, lô đã tạo, nhật ký) nằm ở %1 và được giữ lại khi gỡ hoặc cài bản mới.
en.DataNote=Your data (datasets, batches, logs) lives in %1 and is kept when you uninstall or install a new version.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
; cả thư mục PyInstaller: file .exe cần _internal\ bên cạnh
Source: "..\dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[INI]
; app.install_lang() đọc dòng lang=vi|en; màn chào lần đầu chọn sẵn ngôn ngữ này
Filename: "{app}\studio.ini"; Section: "studio"; Key: "lang"; String: "vi"; Languages: vi
Filename: "{app}\studio.ini"; Section: "studio"; Key: "lang"; String: "en"; Languages: en

[InstallDelete]
; cài đè bản mới: xoá thư viện cũ để không lẫn phiên bản numpy, scipy
Type: filesandordirs; Name: "{app}\_internal"

[UninstallDelete]
Type: files; Name: "{app}\studio.ini"

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Code]
// Trang "Sẵn sàng cài": thêm một dòng nói dữ liệu người dùng được giữ lại
function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo, MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := MemoDirInfo + NewLine + NewLine;
  if MemoTasksInfo <> '' then Result := Result + MemoTasksInfo + NewLine + NewLine;
  Result := Result + FmtMessage(CustomMessage('DataNote'), [ExpandConstant('{localappdata}\{#AppName}')]);
end;
