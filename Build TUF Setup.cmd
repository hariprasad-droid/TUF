@echo off
title Building TUF setup
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Build-TUF.ps1"
if errorlevel 1 (
  echo.
  echo The build failed. Details are in build-log.txt
  pause
) else (
  echo.
  echo Done: dist\TUF-Setup.exe
  explorer.exe "%~dp0dist"
  timeout /t 4 >nul
)
