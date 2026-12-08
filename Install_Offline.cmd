@echo off
setlocal DisableDelayedExpansion
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\offline_bootstrap.ps1" %*
set "result=%ERRORLEVEL%"
if not "%result%"=="0" echo Offline setup failed. Nothing will be downloaded. See the message above.
if "%~1"=="" pause
exit /b %result%
