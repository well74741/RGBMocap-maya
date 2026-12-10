@echo off
setlocal DisableDelayedExpansion
set "ERRORLEVEL="
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\team_cleanup_downloads.ps1" -ConfirmInConsole
set "result=%ERRORLEVEL%"
pause
exit /b %result%
