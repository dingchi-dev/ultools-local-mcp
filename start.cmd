@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0install.ps1"
    if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -m ultools desktop
if not errorlevel 1 exit /b 0
:failed
echo Please see README.md for installation and troubleshooting.
pause
exit /b 1
