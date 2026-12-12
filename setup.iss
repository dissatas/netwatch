; Inno Setup script - สร้าง NetWatch-Setup.exe (ต้องรัน build_exe.bat ก่อนเพื่อให้มี dist\NetWatch.exe)
#define AppName "NetWatch"
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{6E1B3C52-8D7A-4B7E-9C0B-6A1F2D3E4B5C}
AppName={#AppName} - Internet Down Alert
AppVersion={#AppVersion}
AppPublisher=Roctec IT
DefaultDirName=C:\NetWatch
DisableProgramGroupPage=yes
PrivilegesRequired=admin
OutputBaseFilename=NetWatch-Setup
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
UninstallDisplayName={#AppName} - Internet Down Alert
ArchitecturesInstallIn64BitMode=x64compatible

[Files]
Source: "dist\NetWatch.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "install.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "restart.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "README_TH.md"; DestDir: "{app}"; Flags: ignoreversion

[Run]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\install.ps1"" -Dest ""{app}"" -ExePath ""{app}\NetWatch.exe"" -NoCopy"; StatusMsg: "กำลังลงทะเบียน NetWatch ให้เริ่มทำงานอัตโนมัติ..."; Flags: runhidden waituntilterminated

[UninstallRun]
Filename: "powershell.exe"; Parameters: "-NoProfile -Command ""Stop-ScheduledTask -TaskName NetWatch -EA 0; Unregister-ScheduledTask -TaskName NetWatch -Confirm:$false -EA 0; Stop-Process -Name NetWatch -Force -EA 0; Remove-Item ([Environment]::GetFolderPath('CommonDesktopDirectory') + '\NetWatch Dashboard.url') -EA 0; Remove-Item ($env:ProgramData + '\Microsoft\Windows\Start Menu\Programs\NetWatch Dashboard.url') -EA 0"""; Flags: runhidden; RunOnceId: "RemoveTask"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\logs"
