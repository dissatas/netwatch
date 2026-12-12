@echo off
:: รีสตาร์ท NetWatch (ใช้หลังเปลี่ยน Port / Bind ของ Dashboard)
net session >nul 2>&1
if %errorlevel% neq 0 (
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
powershell -NoProfile -Command "Stop-ScheduledTask -TaskName NetWatch; Get-CimInstance Win32_Process | ? { ($_.Name -match '^pythonw?\.exe$' -and $_.CommandLine -like '*netwatch.py*') -or $_.Name -eq 'NetWatch.exe' } | %% { Stop-Process -Id $_.ProcessId -Force }; Start-Sleep 2; Start-ScheduledTask -TaskName NetWatch"
echo NetWatch restarted.
timeout /t 3 >nul
