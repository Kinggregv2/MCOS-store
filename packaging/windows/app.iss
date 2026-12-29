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
#ifdef Sign
SignTool=mcos
#endif

[Tasks]
#if FileExists(SourcePath + "..\..\data\mcos-signing-root.crt")
#define Trust
Name: "trust"; Description: "Let Windows show ""Verified publisher: MCOS"" for MCOS apps, not ""Unknown"" (it asks for an administrator). This adds the certificate ""MCOS Signing Root"" to this PC. It only counts for programs signed by MCOS, and goes away when you remove the store."
#endif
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
#ifdef Trust
; (only when a person installs it: an update by itself never asks for an administrator)
Filename: "{app}\MCOS Store.exe"; Parameters: "--helper trust add"; Tasks: trust; Flags: skipifsilent; StatusMsg: "Telling Windows who makes the MCOS apps…"
#endif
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

#ifdef Trust
// Take the MCOS signature out of Windows again (before the program that does it is gone).
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Code: Integer;
begin
  if CurUninstallStep <> usUninstall then
    Exit;
  while not (Exec(ExpandConstant('{app}\MCOS Store.exe'), '--helper trust remove', '', SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0)) do
    if SuppressibleMsgBox('Windows still trusts the MCOS signature. Taking it out needs an administrator to say yes. Try again?',
                          mbConfirmation, MB_YESNO, IDNO) <> IDYES then
      Exit;
end;
#endif
