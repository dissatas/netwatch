@echo off
chcp 65001 >nul
:: สร้าง NetWatch.exe (ไม่ต้องลง Python ในเครื่องปลายทาง) แล้วสร้างตัวติดตั้ง Setup.exe ด้วย Inno Setup
:: ต้องรันบนเครื่องที่มี Python 3.8+
cd /d "%~dp0"
python -m pip install --upgrade pyinstaller || goto :err
python -m PyInstaller --noconfirm --onefile --noconsole --name NetWatch ^
  --add-data "app\web;web" app\netwatch.py || goto :err
echo.
echo สร้าง dist\NetWatch.exe สำเร็จ
set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ISCC%" (
  "%ISCC%" setup.iss && echo สร้าง Output\NetWatch-Setup.exe สำเร็จ
) else (
  echo ถ้าต้องการไฟล์ Setup.exe ให้ติดตั้ง Inno Setup 6 จาก https://jrsoftware.org/isdl.php แล้วรันไฟล์นี้อีกครั้ง
)
pause
exit /b 0
:err
echo เกิดข้อผิดพลาด
pause
exit /b 1
