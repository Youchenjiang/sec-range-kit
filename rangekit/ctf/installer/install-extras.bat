@echo off
rem CTF kit - optional tier (heavy tools, Docker, Sage). Can run later or in the background; failures never touch the core.
setlocal
cd /d "%~dp0"
if not exist "%~dp0install.ps1" (
  chcp 65001 >nul
  echo 找不到 install.ps1：請先把整個 zip 解壓縮。
  pause
  exit /b 1
)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" -ExtrasOnly %*
echo.
pause