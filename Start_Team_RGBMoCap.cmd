@echo off
setlocal DisableDelayedExpansion
set "ERRORLEVEL="
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -STA -ExecutionPolicy Bypass -File "%~dp0tools\team_start.ps1" -DistributionRoot "%~dp0."
set "result=%ERRORLEVEL%"
if not "%result%"=="0" (
    echo.
    echo Team RGB MoCap did not complete. See the message above. Offline failures never switch to downloads.
    pause
)
exit /b %result%
