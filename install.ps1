# NetWatch installer (Windows) - ต้องรันแบบ Administrator
param(
    [string]$Dest = "C:\NetWatch",
    [string]$ExePath = "",      # ใช้เมื่อติดตั้งแบบ NetWatch.exe (ไม่ต้องมี Python)
    [switch]$NoCopy,
    [switch]$Quiet
)
$ErrorActionPreference = "Stop"
$TaskName = "NetWatch"
function Say($m, $c = "White") { Write-Host $m -ForegroundColor $c }

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { Say "กรุณาคลิกขวาที่ install.bat แล้วเลือก 'Run as administrator'" Red; exit 1 }

Say "=== ติดตั้ง NetWatch - Internet Down Alert ===" Cyan

# 1) หา Python (กรณีไม่ได้ใช้ exe)
$exe = ""; $arg = ""
if ($ExePath) {
    $exe = $ExePath
} else {
    $pyDir = $null
    $cands = @(@{f = "py"; a = @("-3")}, @{f = "python"; a = @()})
    foreach ($c in $cands) {
        try {
            $a = $c.a
            $out = & $c.f @a -c "import sys,os;print(os.path.dirname(sys.executable))" 2>$null
            if ($LASTEXITCODE -eq 0 -and $out) { $pyDir = ($out | Select-Object -Last 1).Trim(); break }
        } catch {}
    }
    if (-not $pyDir) {
        Say "ไม่พบ Python 3 ในเครื่อง" Red
        Say "ดาวน์โหลดจาก https://www.python.org/downloads/windows/ แล้วติ๊ก 'Install for all users' และ 'Add python.exe to PATH'" Yellow
        exit 1
    }
    if ($pyDir -like "*WindowsApps*") {
        Say "พบ Python จาก Microsoft Store ซึ่งใช้กับบัญชี SYSTEM ไม่ได้" Red
        Say "กรุณาติดตั้ง Python จาก python.org (Install for all users) แล้วรันใหม่" Yellow
        exit 1
    }
    $exe = Join-Path $pyDir "pythonw.exe"
    if (-not (Test-Path $exe)) { Say "ไม่พบ $exe" Red; exit 1 }
    $ver = & (Join-Path $pyDir "python.exe") -c "import sys;print('%d.%d'%sys.version_info[:2])"
    if ([version]$ver -lt [version]"3.8") { Say "ต้องใช้ Python 3.8 ขึ้นไป (พบ $ver)" Red; exit 1 }
    Say "พบ Python $ver : $pyDir" Green
    $arg = "`"$Dest\netwatch.py`""
}

# 2) หยุดตัวเก่า (ถ้ามี)
if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Say "พบการติดตั้งเดิม กำลังหยุดและอัปเดต..." Yellow
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
}
Get-CimInstance Win32_Process | Where-Object {
    ($_.Name -match '^pythonw?\.exe$' -and $_.CommandLine -like '*netwatch.py*') -or $_.Name -eq 'NetWatch.exe'
} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 1

# 3) คัดลอกไฟล์ (config.json เดิมจะไม่ถูกเขียนทับ)
if (-not $NoCopy) {
    New-Item -ItemType Directory -Force -Path $Dest | Out-Null
    $src = Join-Path $PSScriptRoot "app"
    Copy-Item (Join-Path $src "netwatch.py") $Dest -Force
    Copy-Item (Join-Path $src "web") $Dest -Recurse -Force
    foreach ($f in @("uninstall.bat", "uninstall.ps1", "restart.bat", "README_TH.md")) {
        $p = Join-Path $PSScriptRoot $f; if (Test-Path $p) { Copy-Item $p $Dest -Force }
    }
    Say "คัดลอกไฟล์ไปที่ $Dest แล้ว" Green
}

# 4) สร้าง Scheduled Task ให้ทำงานตอนเปิดเครื่อง (บัญชี SYSTEM, รันตลอด, รีสตาร์ทเองถ้าหลุด)
if ($arg) { $action = New-ScheduledTaskAction -Execute $exe -Argument $arg -WorkingDirectory $Dest }
else { $action = New-ScheduledTaskAction -Execute $exe -WorkingDirectory $Dest }
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description "NetWatch - Internet Down Alert monitor" -Force | Out-Null
Say "สร้าง Scheduled Task '$TaskName' (เริ่มอัตโนมัติเมื่อเปิดเครื่อง) แล้ว" Green

# 5) Shortcut ไปที่ Dashboard
$port = 8080
$cfgPath = Join-Path $Dest "config.json"
if (Test-Path $cfgPath) { try { $port = (Get-Content $cfgPath -Raw -Encoding UTF8 | ConvertFrom-Json).dashboard.port } catch {} }
$url = "[InternetShortcut]`r`nURL=http://127.0.0.1:$port/`r`n"
foreach ($d in @([Environment]::GetFolderPath("CommonDesktopDirectory"), (Join-Path $env:ProgramData "Microsoft\Windows\Start Menu\Programs"))) {
    Set-Content -Path (Join-Path $d "NetWatch Dashboard.url") -Value $url -Encoding ASCII
}

# 6) เริ่มทำงาน
Start-ScheduledTask -TaskName $TaskName
Say "เริ่มทำงานแล้ว กำลังเปิด Dashboard..." Green
Start-Sleep -Seconds 6
if (-not $Quiet) { Start-Process "http://127.0.0.1:$port/" }
Say ""
Say "ติดตั้งเสร็จ!  Dashboard: http://127.0.0.1:$port/" Cyan
Say "ขั้นต่อไป: ไปที่แท็บ 'ตั้งค่า' เพื่อใส่ช่องทางแจ้งเตือน (Telegram / Email / LINE / Teams) แล้วกด 'ทดสอบ'" Cyan
