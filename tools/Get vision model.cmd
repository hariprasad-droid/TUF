@echo off
title Downloading TUF vision model
set "OLL=ollama"
if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" set "OLL=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
echo Downloading qwen3-vl:2b-instruct (about 1.9 GB) so TUF can see the screen.
echo.
"%OLL%" pull qwen3-vl:2b-instruct
echo exit=%errorlevel% > "%~dp0vision-model-log.txt"
"%OLL%" list >> "%~dp0vision-model-log.txt" 2>&1
echo.
echo Done. You can close this window.
timeout /t 15 >nul
