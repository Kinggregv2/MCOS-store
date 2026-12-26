; Inno Setup: the Windows installer of MCOS Store (built by build.ps1 in CI).
; Installs for the person who runs it, so Windows doesn't ask for an administrator.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

#ifdef Arm64
  #define Arch "arm64"
  #define Suffix "-windows-arm64-setup"
#else
  #define Arch "x64compatible"
  #define Suffix "-windows-setup"
#endif

[Setup]
AppId={{365ED275-47AC-55DC-9BDA-AD95264F1637}
AppName=MCOS Store
AppVersion={#AppVersion}
AppPublisher=MC OS
AppPublisherURL=https://github.com/Kinggregv2/MCOS-store
DefaultDirName={autopf}\MCOS Store
DisableProgramGroupPage=yes
DisableDirPage=auto
OutputDir=..\..\out
OutputBaseFilename=mcos-store-{#AppVersion}{#Suffix}
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed={#Arch}
ArchitecturesInstallIn64BitMode={#Arch}
PrivilegesRequired=lowest
WizardStyle=modern
UninstallDisplayName=MCOS Store
CloseApplications=force
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Put MCOS Store on the desktop"; Flags: unchecked

[InstallDelete]
; an update must not leave the older version's files behind
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\..\dist\MCOS Store\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\MCOS Store"; Filename: "{app}\MCOS Store.exe"
Name: "{autodesktop}\MCOS Store"; Filename: "{app}\MCOS Store.exe"; Tasks: desktopicon

[Run]
; looks for updates every hour (and installs them, unless that's turned off in the store)
Filename: "{sys}\schtasks.exe"; Parameters: "/Create /F /SC HOURLY /TN ""MCOS Store updates"" /TR ""\""{app}\MCOS Store.exe\"" --check"""; Flags: runhidden
; the store updated itself: open it again
Filename: "{app}\MCOS Store.exe"; Flags: nowait; Check: Relaunch
Filename: "{app}\MCOS Store.exe"; Description: "Open MCOS Store"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\schtasks.exe"; Parameters: "/Delete /F /TN ""MCOS Store updates"""; Flags: runhidden; RunOnceId: "updates"

[Code]
function Relaunch(): Boolean;
begin
  Result := ExpandConstant('{param:RELAUNCH|0}') = '1';
end;
