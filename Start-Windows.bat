@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo Python is not installed. Get it from https://www.python.org/downloads/ and run this file again.
  pause
  exit /b
)
echo Installing what the app needs. This can take a few minutes the first time.
py -m pip install -q -r requirements.txt
if errorlevel 1 (
  echo Installation failed. Check your internet connection and try again.
  pause
  exit /b
)
echo Keep this window open while you use the app.
start "" http://localhost:7860
py app.py
pause
