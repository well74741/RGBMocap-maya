@echo off
setlocal
rem Rebuild the windowless launcher entry with the desktop app logo as its icon.
rem Requires the .NET Framework C# compiler that ships with Windows.
set "HERE=%~dp0"
set "CSC=%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
"%CSC%" /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 ^
  "/out:%HERE%RGBMoCapLauncher.exe" "/win32icon:%HERE%launcher.ico" ^
  /r:System.Windows.Forms.dll "%HERE%RGBMoCapLauncher.cs"
exit /b %ERRORLEVEL%
