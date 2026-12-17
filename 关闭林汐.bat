@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv\Scripts\python.exe" exit /b 0
".venv\Scripts\python.exe" run.py --stop
if errorlevel 1 pause
