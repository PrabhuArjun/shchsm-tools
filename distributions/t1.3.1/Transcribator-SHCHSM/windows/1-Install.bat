@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
title Transcribator SHCHSM - install
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -STA -File "%~dp0Install.ps1"
set "RC=%ERRORLEVEL%"
if not "%SHCHSM_AUTOMATED%"=="1" pause
exit /b %RC%
