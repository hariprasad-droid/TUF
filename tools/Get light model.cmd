@echo off
title Downloading TUF light model
set "OLL=ollama"
if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" set "OLL=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
echo Downloading qwen3:1.7b (about 1.4 GB). TUF switches to it by itself when this finishes.
echo.
"%OLL%" pull qwen3:1.7b
echo exit=%errorlevel% > "%~dp0light-model-log.txt"
"%OLL%" list >> "%~dp0light-model-log.txt" 2>&1
echo.
echo Done. You can close this window.
timeout /t 20 >nul
