@echo off
setlocal DisableDelayedExpansion
set "ERRORLEVEL="
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -File "%~dp0tools\team_gemx.ps1"
set "result=%ERRORLEVEL%"
if not "%result%"=="0" (
    echo.
    echo Team GEM-X did not complete. See the message above. The offline launcher is unchanged.
    pause
)
exit /b %result%
