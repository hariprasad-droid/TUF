@echo off
title Testing TUF web access
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0test-web.ps1"
