@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    py -3.13 -m venv .venv
    if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -X utf8 bootstrap.py
if errorlevel 1 goto failed
echo Setup complete. See README.md for tunnel setup and local tests.
pause
exit /b 0
:failed
echo Setup failed. Check Python 3.13, Git, and pip.
pause
exit /b 1
