; Angel Engine's Windows installer (Inno Setup 6): one Setup.exe holding the whole program (tools/build_portable.py's folder).
; The AI models (10 GB) and her files are too big for one installer: the first start downloads them, checked and resumable.
;   iscc /DVersion=1.0.0 /DVariant=CPU /DSource="dist\windows-x64-cpu\Angel Engine" /DIcon=angel.ico /O. tools\installer_windows.iss
; Two versions: CPU (any PC) and GPU (adds llama.cpp's CUDA build; the first start fetches torch's CUDA build on an NVIDIA PC).
; Installs for the current user (no administrator prompt). The user's files (%LOCALAPPDATA%\Angel Engine: chats, settings, characters,
; downloaded models) are never touched by an install or an upgrade. The uninstaller asks: delete them too (everything), or keep them
; (only the program goes; installing again finds them). A silent uninstall keeps them.
#ifndef Version
  #error pass /DVersion=...
#endif
#ifndef Variant
  #define Variant "CPU"
#endif

[Setup]
AppId=app.angelengine.AngelEngine
AppName=Angel Engine
AppVersion={#Version}
AppPublisher=helloimkennybro
AppPublisherURL=https://github.com/helloimkennybro/angel-engine
DefaultDirName={localappdata}\Programs\Angel Engine
DefaultGroupName=Angel Engine
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputBaseFilename=AngelEngine-windows-x64-{#Variant}-Setup
SetupIconFile={#Icon}
UninstallDisplayIcon={app}\AngelEngine.ico
Compression=lzma2/normal
SolidCompression=yes
LZMANumBlockThreads=4
WizardStyle=modern
CloseApplications=yes

[Tasks]
Name: desktopicon; Description: "Create a desktop shortcut"

[InstallDelete]
; an upgrade replaces the program completely (no leftovers of an older version's libraries)
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\app"

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "{#Icon}"; DestDir: "{app}"; DestName: "AngelEngine.ico"; Flags: ignoreversion

[Icons]
Name: "{group}\Angel Engine"; Filename: "{app}\AngelEngine.exe"; IconFilename: "{app}\AngelEngine.ico"
Name: "{autodesktop}\Angel Engine"; Filename: "{app}\AngelEngine.exe"; IconFilename: "{app}\AngelEngine.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\AngelEngine.exe"; Description: "Start Angel Engine"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\app"

[Code]
var
  DeleteUserFiles: Boolean;

function UserFiles(): String;
begin
  Result := ExpandConstant('{localappdata}\Angel Engine');
end;

function MovedFiles(): String;
{ Her files moved to another folder (Settings > Advanced): the standard folder keeps place.txt, one line with where they went. }
var
  Lines: TArrayOfString;
  P: String;
begin
  Result := '';
  if LoadStringsFromFile(UserFiles() + '\place.txt', Lines) and (GetArrayLength(Lines) > 0) then
  begin
    P := Trim(Lines[0]);
    if (ExtractFileName(P) = 'Angel Engine') and DirExists(P) then
      Result := P;
  end;
end;

function WhereFiles(): String;
begin
  Result := UserFiles();
  if MovedFiles() <> '' then
    Result := Result + ' and ' + MovedFiles();
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
  begin
    DeleteUserFiles := UninstallSilent() and (ExpandConstant('{param:DeleteUserFiles|no}') = 'yes');   { unins000.exe /VERYSILENT /DeleteUserFiles=yes }
    if DirExists(UserFiles()) and not UninstallSilent() then
      DeleteUserFiles := MsgBox('Also delete your Angel Engine files?' + #13#10#13#10 +
        'Yes: delete everything, including your chats, settings, characters and the downloaded models (' + WhereFiles() + ').' + #13#10#13#10 +
        'No: remove only the program and keep your files, so installing it again finds them.',
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
  end;
  if (CurUninstallStep = usPostUninstall) and DeleteUserFiles then
  begin
    if MovedFiles() <> '' then
      DelTree(MovedFiles(), True, True, True);
    DelTree(UserFiles(), True, True, True);
  end;
end;
