# NetWatch uninstaller
param([string]$Dest = "C:\NetWatch")
$TaskName = "NetWatch"
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { Write-Host "กรุณารันแบบ Administrator" -ForegroundColor Red; exit 1 }
Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process | Where-Object {
    ($_.Name -match '^pythonw?\.exe$' -and $_.CommandLine -like '*netwatch.py*') -or $_.Name -eq 'NetWatch.exe'
} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
foreach ($d in @([Environment]::GetFolderPath("CommonDesktopDirectory"), (Join-Path $env:ProgramData "Microsoft\Windows\Start Menu\Programs"))) {
    Remove-Item (Join-Path $d "NetWatch Dashboard.url") -ErrorAction SilentlyContinue
}
Write-Host "ลบ Scheduled Task และหยุดโปรแกรมแล้ว" -ForegroundColor Green
$ans = Read-Host "ต้องการลบโฟลเดอร์ $Dest (รวม config และ log) ด้วยหรือไม่? (y/N)"
if ($ans -match '^[yY]') {
    Set-Location $env:TEMP
    Remove-Item $Dest -Recurse -Force -ErrorAction SilentlyContinue
    Write-Host "ลบโฟลเดอร์แล้ว" -ForegroundColor Green
} else { Write-Host "เก็บโฟลเดอร์ $Dest ไว้ (config.json / logs)" }
