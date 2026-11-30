@echo off
title Downloading qwen3.5:2b (4-bit)
set "OLL=ollama"
if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" set "OLL=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
echo Downloading the 4-bit qwen3.5:2b, which fits fully on the graphics card.
echo.
"%OLL%" pull qwen3.5:2b-q4_K_M
echo exit=%errorlevel% > "%~dp0qwen35q4-log.txt"
"%OLL%" list >> "%~dp0qwen35q4-log.txt" 2>&1
"%OLL%" show qwen3.5:2b-q4_K_M >> "%~dp0qwen35q4-log.txt" 2>&1
echo.
echo Done. You can close this window.
timeout /t 15 >nul
