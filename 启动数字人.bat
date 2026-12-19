@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
set OPENBLAS_NUM_THREADS=1
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 goto problem
)
".venv\Scripts\python.exe" -c "import fastapi,uvicorn,httpx,numpy,av,pyworld,parselmouth,mcp,yaml,qrcode,cryptography,pysilk,PIL,multipart,websockets,win32crypt,deepseek_harness; from digitalhuman.dsh import CLIENT_VERSION; from importlib.metadata import version; raise SystemExit(any(version(k)!=v for k,v in [('deepseek-harness-sdk',CLIENT_VERSION),('gepa','0.1.4'),('fsrs','6.3.4'),('rapidfuzz','3.14.7')]))" >nul 2>&1
if errorlevel 1 (
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 goto problem
)
".venv\Scripts\python.exe" run.py --open
if errorlevel 1 goto problem
exit /b 0
:problem
echo Please check the message above and README.md.
pause
exit /b 1
