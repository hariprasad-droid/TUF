@echo off
title Testing TUF memory use
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0test-memory.ps1"
