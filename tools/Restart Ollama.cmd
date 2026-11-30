@echo off
title Restarting Ollama
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0restart-ollama.ps1"
