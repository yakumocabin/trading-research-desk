@echo off
rem Research Desk: set up its Python packages and check the programs it uses (scripts\install.ps1).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install.ps1"
pause
