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
AppPublisher=Nhóm Labelking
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
vi.FinishedLabelNoIcons=Cảm ơn bạn đã chọn sử dụng [name]!%n%nLần đầu mở, app hỏi ngôn ngữ và giao diện sáng/tối rồi dẫn bạn qua từng bước. Gặp lỗi: mở Nhật ký lỗi trong app để sao chép hoặc xuất file gửi nhóm phát triển.
en.FinishedLabelNoIcons=Thanks for choosing [name]!%n%nOn first start the app asks for your language and light or dark theme, then walks you through each step. If something goes wrong, open the Error log in the app to copy it or export a file for the developers.
vi.FinishedLabel=Cảm ơn bạn đã chọn sử dụng [name]! Mở app từ Start menu hoặc lối tắt vừa tạo.%n%nLần đầu mở, app hỏi ngôn ngữ và giao diện sáng/tối rồi dẫn bạn qua từng bước. Gặp lỗi: mở Nhật ký lỗi trong app để sao chép hoặc xuất file gửi nhóm phát triển.
en.FinishedLabel=Thanks for choosing [name]! Open it from the Start menu or the shortcut just created.%n%nOn first start the app asks for your language and light or dark theme, then walks you through each step. If something goes wrong, open the Error log in the app to copy it or export a file for the developers.
vi.ConfirmUninstall=Gỡ %1 khỏi máy này?
en.ConfirmUninstall=Remove %1 from this computer?
vi.UninstalledAll=Đã gỡ %1. Cảm ơn bạn đã dùng thử, hẹn gặp lại!
en.UninstalledAll=%1 was removed. Thanks for trying it, hope to see you again!
vi.BeveledLabel=LiDAR Scene Studio {#AppVersion}
en.BeveledLabel=LiDAR Scene Studio {#AppVersion}

[CustomMessages]
vi.DataNote=Dữ liệu của bạn (bộ dữ liệu, lô đã tạo, nhật ký) nằm ở %1 và được giữ lại khi gỡ hoặc cài bản mới.
en.DataNote=Your data (datasets, batches, logs) lives in %1 and is kept when you uninstall or install a new version.

vi.CompTitle=Dữ liệu và thành phần bổ sung
en.CompTitle=Data and add-ons
vi.CompDesc=Chọn phần nặng muốn tải thêm sau khi cài
en.CompDesc=Choose the large parts to download after setup
vi.CompSub=Bộ cài không kèm các phần dưới đây để file cài nhẹ. Mục được tích sẽ được app hỏi tải ngay lần mở đầu (cần mạng; riêng kho ảnh mẫu cần token GitHub của nhóm). Mục máy đã có thì bộ cài bỏ tích sẵn. Có thể tải sau ở Cài đặt > Chung > Thành phần bổ sung.
en.CompSub=Setup leaves out the parts below to stay small. Ticked items are offered for download the first time the app opens (needs internet; only the photo source bank needs the team's GitHub token). Items already on this computer are unticked. You can also download them later in Settings > General > Add-ons.
vi.CompBlender=Blender 5.3.1: dựng vật 3D và ảnh camera (khoảng 406 MB, từ blender.org)
en.CompBlender=Blender 5.3.1: renders 3D objects and camera images (about 406 MB, from blender.org)
vi.CompAssets=Asset 3D: 137 mô hình GLB (tải khoảng 3,8 GB, chiếm 4,8 GB)
en.CompAssets=3D assets: 137 GLB models (about 3.8 GB to download, 4.8 GB on disk)
vi.CompBank=Kho ảnh mẫu để ghép xe từ ảnh thật (khoảng 14 MB)
en.CompBank=Photo source bank for real-photo compositing (about 14 MB)
vi.CompData=Bộ dữ liệu đầu vào: 7 bộ nuScenes mini và trainval06 (tải khoảng 2 GB, chiếm 3,4 GB; chỉ dùng trong nhóm)
en.CompData=Input datasets: 7 nuScenes mini and trainval06 sets (about 2 GB to download, 3.4 GB on disk; team use only)

vi.CompHave= (máy đã có, bỏ tích sẵn)
en.CompHave= (already on this computer, left unticked)
vi.CompSome= (máy đã có %1/7 bộ; tải thêm sẽ giữ nguyên bộ đã có)
en.CompSome= (this computer has %1 of 7; downloading keeps the ones already here)

vi.ByeTitle=Rất tiếc khi thấy bạn rời đi
en.ByeTitle=Sorry to see you go
vi.ByeBody=Gỡ cài đặt sẽ xoá ứng dụng khỏi máy. Dữ liệu của bạn (bộ dữ liệu, lô đã tạo, nhật ký) vẫn nằm ở %1; cài lại là dùng tiếp được.%n%nNếu app có gì chưa ổn, nhóm rất muốn được nghe: mở Nhật ký lỗi trong app để gửi góp ý trước khi gỡ.
en.ByeBody=Uninstalling removes the app from this computer. Your data (datasets, batches, logs) stays in %1, so a reinstall picks up where you left off.%n%nIf something did not work for you, the team would love to hear about it: open the Error log in the app to send feedback before you go.
vi.ByeGo=Tiếp tục gỡ
en.ByeGo=Uninstall
vi.ByeStay=Giữ lại app
en.ByeStay=Keep the app

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
; cả thư mục PyInstaller: file .exe cần _internal\ bên cạnh
Source: "..\dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

; ảnh cho hộp thoại tạm biệt khi gỡ (cùng hình ở trang chào bộ cài)
Source: "wizard\large.bmp"; DestDir: "{app}\uninstall"; DestName: "bye.bmp"; Flags: ignoreversion
Source: "wizard\large-dark.bmp"; DestDir: "{app}\uninstall"; DestName: "bye-dark.bmp"; Flags: ignoreversion

[INI]
; app.install_lang() đọc dòng lang=vi|en; màn chào lần đầu chọn sẵn ngôn ngữ này
Filename: "{app}\studio.ini"; Section: "studio"; Key: "lang"; String: "vi"; Languages: vi
Filename: "{app}\studio.ini"; Section: "studio"; Key: "lang"; String: "en"; Languages: en
; app.install_components() đọc danh sách thành phần bổ sung đã tích (trang CompPage) để hỏi tải lần mở đầu
Filename: "{app}\studio.ini"; Section: "studio"; Key: "components"; String: "{code:CompList}"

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
var
  CompPage: TInputOptionWizardPage;

// Trang "Thành phần bổ sung": Blender, asset 3D, kho ảnh mẫu, bộ dữ liệu đầu vào không nằm trong bộ cài; mục đã tích thì app hỏi tải lần mở đầu.
// Tích sẵn mục máy chưa có (cùng chỗ components.py tìm).
procedure InitializeWizard();
var
  Data, Sets: String; Has: array[0..3] of Boolean; I, N, P: Integer;
begin
  Data := ExpandConstant('{localappdata}\{#AppName}');
  // quét máy: cùng chỗ components.scan() tìm; bộ dữ liệu đếm theo 7 tên trong desktop/pack_data.py SETS
  Has[0] := DirExists(ExpandConstant('{commonpf64}\Blender Foundation')) or DirExists(Data + '\blender');
  Has[1] := DirExists(Data + '\assets\truck') or ((GetEnv('P1P2_ASSETS') <> '') and DirExists(GetEnv('P1P2_ASSETS') + '\truck'));
  Has[2] := FileExists(Data + '\p1p2_source\generation.json');
  Sets := 'nusc,nusc_plus,nusc_tv06,nusc_tv06_extra,nusc_tv06_map,rare_test,rare_train,';
  N := 0;
  repeat
    P := Pos(',', Sets);
    if FileExists(Data + '\data\' + Copy(Sets, 1, P - 1) + '.json') then N := N + 1;
    Delete(Sets, 1, P);
  until Sets = '';
  Has[3] := FileExists(Data + '\data\sources\.lss-datasets-v1') or (N = 7);
  CompPage := CreateInputOptionPage(wpSelectTasks, CustomMessage('CompTitle'), CustomMessage('CompDesc'), CustomMessage('CompSub'), False, False);
  CompPage.Add(CustomMessage('CompBlender'));
  CompPage.Add(CustomMessage('CompAssets'));
  CompPage.Add(CustomMessage('CompBank'));
  CompPage.Add(CustomMessage('CompData'));
  for I := 0 to 3 do begin
    CompPage.Values[I] := not Has[I];
    if Has[I] then CompPage.CheckListBox.ItemCaption[I] := CompPage.CheckListBox.ItemCaption[I] + CustomMessage('CompHave');
  end;
  if (N > 0) and not Has[3] then CompPage.CheckListBox.ItemCaption[3] := CompPage.CheckListBox.ItemCaption[3] + FmtMessage(CustomMessage('CompSome'), [IntToStr(N)]);
end;

function CompList(Param: String): String;
begin
  Result := '';
  if CompPage.Values[0] then Result := Result + 'blender,';
  if CompPage.Values[1] then Result := Result + 'assets,';
  if CompPage.Values[2] then Result := Result + 'bank,';
  if CompPage.Values[3] then Result := Result + 'datasets,';
end;

// Trang "Sẵn sàng cài": thêm một dòng nói dữ liệu người dùng được giữ lại
function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo, MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := MemoDirInfo + NewLine + NewLine;
  if MemoTasksInfo <> '' then Result := Result + MemoTasksInfo + NewLine + NewLine;
  Result := Result + FmtMessage(CustomMessage('DataNote'), [ExpandConstant('{localappdata}\{#AppName}')]);
end;

// Gỡ cài đặt: hộp thoại tạm biệt có hình line-art, nói rõ dữ liệu được giữ, cho chọn "Giữ lại app". Gỡ im lặng thì bỏ qua.
function InitializeUninstall(): Boolean;
var
  F: TSetupForm; Img: TBitmapImage; Head, Body: TNewStaticText; Go, Stay: TNewButton; Pic: String; Pad, Left: Integer;
begin
  Result := True;
  if UninstallSilent then Exit;
  F := CreateCustomForm(ScaleX(560), ScaleY(314), False, False);
  try
    F.Caption := '{#AppName}';
    Pad := ScaleX(20); Left := ScaleX(164) + Pad;
    Img := TBitmapImage.Create(F); Img.Parent := F;
    Img.SetBounds(0, 0, ScaleX(164), F.ClientHeight); Img.Center := True;
    // màu nền giấy của app (BGR), để phần thừa quanh ảnh liền với ảnh
    if IsDarkInstallMode then begin Pic := 'bye-dark.bmp'; Img.BackColor := $0C0904; end
    else begin Pic := 'bye.bmp'; Img.BackColor := $F6F4F0; end;
    if FileExists(ExpandConstant('{app}\uninstall\') + Pic) then Img.Bitmap.LoadFromFile(ExpandConstant('{app}\uninstall\') + Pic);
    Head := TNewStaticText.Create(F); Head.Parent := F; Head.Caption := CustomMessage('ByeTitle');
    Head.Font.Size := 13; Head.Font.Style := [fsBold]; Head.SetBounds(Left, Pad, F.ClientWidth - Left - Pad, ScaleY(28));
    Body := TNewStaticText.Create(F); Body.Parent := F; Body.AutoSize := False; Body.WordWrap := True;
    Body.SetBounds(Left, Head.Top + ScaleY(40), F.ClientWidth - Left - Pad, ScaleY(170));
    Body.Caption := FmtMessage(CustomMessage('ByeBody'), [ExpandConstant('{localappdata}\{#AppName}')]);
    Stay := TNewButton.Create(F); Stay.Parent := F; Stay.Caption := CustomMessage('ByeStay');
    Stay.ModalResult := mrCancel; Stay.Cancel := True; Stay.Default := True;
    Stay.SetBounds(F.ClientWidth - Pad - ScaleX(120), F.ClientHeight - Pad - ScaleY(26), ScaleX(120), ScaleY(26));
    Go := TNewButton.Create(F); Go.Parent := F; Go.Caption := CustomMessage('ByeGo'); Go.ModalResult := mrOk;
    Go.SetBounds(Stay.Left - ScaleX(10) - ScaleX(120), Stay.Top, ScaleX(120), ScaleY(26));
    Result := F.ShowModal = mrOk;
  finally
    F.Free;
  end;
end;
