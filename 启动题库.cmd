@echo off
cd /d "%~dp0"
python -c "import aiohttp, win32job, win32crypt" >nul 2>&1
if errorlevel 1 (
  python -m pip install -r requirements.txt
  if errorlevel 1 goto error
)
python app.py --open
if errorlevel 1 goto error
exit /b
:error
pause
