@echo off
title Downloading qwen3.5:2b
set "OLL=ollama"
if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" set "OLL=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
echo Downloading qwen3.5:2b (about 2.7 GB): a smarter small model that can also see images.
echo.
"%OLL%" pull qwen3.5:2b
echo exit=%errorlevel% > "%~dp0qwen35-log.txt"
"%OLL%" list >> "%~dp0qwen35-log.txt" 2>&1
"%OLL%" --version >> "%~dp0qwen35-log.txt" 2>&1
echo.
echo Done. You can close this window.
timeout /t 15 >nul
