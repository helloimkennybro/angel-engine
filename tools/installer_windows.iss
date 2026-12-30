; Angel Engine's Windows installer (Inno Setup 6): one Setup.exe holding the whole program (tools/build_portable.py's folder).
; The AI models (10 GB) and her files are too big for one installer: the first start downloads them, checked and resumable.
;   iscc /DVersion=1.0.0-alpha.2 /DSource="dist\windows-x64\Angel Engine" /DIcon=angel.ico /O. tools\installer_windows.iss
; Installs for the current user (no administrator prompt). The user's files (%LOCALAPPDATA%\Angel Engine) are never touched, not
; even by the uninstaller.
#ifndef Version
  #error pass /DVersion=...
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
OutputBaseFilename=AngelEngine-windows-x64-Setup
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
