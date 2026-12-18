@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
if exist ".venv\Scripts\python.exe" goto deps
where py >nul 2>&1
if errorlevel 1 (
    python -m venv .venv || goto failed
) else (
    py -3 -m venv .venv || goto failed
)
:deps
fc /b requirements.txt .venv\r3-requirements.txt >nul 2>&1
if not errorlevel 1 goto start
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto failed
copy /y requirements.txt .venv\r3-requirements.txt >nul
:start
".venv\Scripts\python.exe" app.py || goto failed
exit /b 0
:failed
echo Check Python and the installation output above.
pause
exit /b 1
