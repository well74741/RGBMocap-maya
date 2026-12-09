@echo off
setlocal DisableDelayedExpansion
set "ERRORLEVEL="
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\team_desktop.ps1" -DistributionRoot "%~dp0."
set "result=%ERRORLEVEL%"
if not "%result%"=="0" (
    echo.
    echo Team RGB MoCap offline setup did not complete. See the message above. No download fallback is used.
    pause
)
exit /b %result%
