@echo off
rem Research Desk: start it and open a browser tab that connects by itself. Closing this window stops it.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install.ps1" -FromStart
  if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -m desk start
if errorlevel 1 goto failed
exit /b 0

:failed
pause
exit /b 1
