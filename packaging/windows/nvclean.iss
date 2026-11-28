; SPDX-License-Identifier: GPL-3.0-or-later
#ifndef AppVersion
  #error AppVersion is required
#endif
#ifndef StageDir
  #error StageDir is required
#endif
#ifndef DistDir
  #error DistDir is required
#endif

[Setup]
AppId={{6B958817-A4C6-47EE-81E7-41E775B229A0}
AppName=nvclean
AppVersion={#AppVersion}
AppPublisher=nvclean contributors
DefaultDirName={localappdata}\Programs\nvclean
DefaultGroupName=nvclean
PrivilegesRequired=lowest
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
; Allows package testing on Server 2022 CI. Product target remains Windows 11
; x64, not a claim of validated support on earlier systems or Server.
MinVersion=10.0.17763
DisableProgramGroupPage=yes
OutputDir={#DistDir}
OutputBaseFilename=nvclean-{#AppVersion}-windows-x64-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
LicenseFile={#StageDir}\licenses\nvclean-GPL-3.0.txt
UninstallDisplayIcon={app}\nvclean-app.exe
CloseApplications=yes
RestartApplications=no
SetupLogging=yes
; No SignTool: this build intentionally produces an UNSIGNED EXE.
; No [Run], services, driver, machine PATH or autostart entries.

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\nvclean"; Filename: "{app}\nvclean-app.exe"; WorkingDir: "{app}"
Name: "{group}\Desinstalar nvclean"; Filename: "{uninstallexe}"

; Only installed files and our shortcut are removed. No deletion of config,
; %LOCALAPPDATA%\nvclean, VB-CABLE, registry entries or devices belonging to others.
