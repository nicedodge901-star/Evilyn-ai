@echo off
title Evilyn
cd /d "%~dp0"

rem Find Python: the "py" launcher first, then plain "python".
set "PY="
py -3 --version >nul 2>nul && set "PY=py -3"
if not defined PY python --version >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python was not found. Install Python 3.10 or newer and tick "Add Python to PATH" in the installer.
  pause
  exit /b 1
)

rem First run, or after an update: install whatever is missing. Skipped when everything is already there.
%PY% -c "import requests, yaml, pypdf, edge_tts, miniaudio" >nul 2>nul
if errorlevel 1 (
  echo Installing what Evilyn needs. One time only, please wait...
  %PY% -m pip install -r requirements.txt
)

echo.
echo Starting Evilyn. Your browser opens by itself. Close this window to stop her.
echo.
%PY% evilyn.py

echo.
echo Evilyn stopped. If there is an error above, copy it when you ask for help.
pause
