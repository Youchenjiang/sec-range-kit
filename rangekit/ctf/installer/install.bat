@echo off
rem CTF kit - core installer. Double-click. Runs as the current user; UAC appears only when WSL must be enabled.
setlocal
cd /d "%~dp0"
if not exist "%~dp0install.ps1" (
  chcp 65001 >nul
  echo 找不到 install.ps1：請先對 zip 按右鍵「解壓縮全部」，再從解壓縮後的資料夾雙擊 install.bat。
  pause
  exit /b 1
)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
echo.
pause