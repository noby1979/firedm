; FireDM Windows Installer - Inno Setup script
; Built by build_windows_installer.py

[Setup]
AppId=FireDM
AppName=FireDM
AppVersion={#MyAppVersion}
AppVerName=FireDM {#MyAppVersion}
AppPublisher=FireDM
AppPublisherURL=https://github.com/afzl-wtu/firedm
AppSupportURL=https://github.com/afzl-wtu/firedm/issues
AppUpdatesURL=https://github.com/afzl-wtu/firedm/releases
DefaultDirName={localappdata}\Programs\FireDM
DefaultGroupName=FireDM
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir={#MyOutputDir}
OutputBaseFilename=FireDM_Setup_{#MyAppVersion}
SetupIconFile={#MyIconFile}
UninstallDisplayIcon={app}\FireDM.exe
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
MinVersion=10.0

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked

[Files]
; everything produced by cx_Freeze, plus bundled FFmpeg / Deno / ffprobe
Source: "{#MyBuildDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\FireDM"; Filename: "{app}\FireDM.exe"; IconFilename: "{app}\FireDM.exe"; WorkingDir: "{app}"
Name: "{group}\Uninstall FireDM"; Filename: "{uninstallexe}"
Name: "{autodesktop}\FireDM"; Filename: "{app}\FireDM.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\FireDM.exe"; Description: "Launch FireDM"; Flags: nowait postinstall skipifsilent; WorkingDir: "{app}"
