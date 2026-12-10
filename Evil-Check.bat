@echo off
title Evilyn - offline check
cd /d "%~dp0"
set "PY="
py -3 --version >nul 2>nul && set "PY=py -3"
if not defined PY python --version >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python was not found.
  pause
  exit /b 1
)
echo Running the offline check. It uses no keys and no quota.
echo.
%PY% tests\test_failover.py
echo.
echo Done. The last line should say ALL GOOD.
pause
