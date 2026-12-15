#requires -Version 5.1
[CmdletBinding()]
param(
    [string]$DistributionRoot,
    [string]$LocalDataRoot,
    [switch]$PrepareOnly,
    [switch]$PlanOnly
)

function Get-TeamLongPathPolicy {
    try {
        return [int](Get-ItemProperty -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem' -Name LongPathsEnabled -ErrorAction Stop).LongPathsEnabled
    } catch { return 0 }
}

function Confirm-TeamLongPaths {
    # The installer stages runtimes under .setup\staging\<lock id>, which is
    # about 270 characters deep; Windows refuses those unless the machine allows
    # long paths, and the private Python only honours the machine switch.
    if ((Get-TeamLongPathPolicy) -eq 1) { return }
    Write-Host 'This PC blocks file paths longer than 260 characters, and the RGB MoCap installer creates them.'
    if (![Console]::IsInputRedirected -and [Environment]::UserInteractive) {
        $answer = Read-Host 'Enable Windows long-path support for this PC now? Windows will ask for administrator approval [y/N]'
        if ($answer -imatch '^\s*y(es)?\s*$') {
            $reg = Join-Path $env:SystemRoot 'System32/reg.exe'
            try {
                $null = Start-Process -FilePath $reg -Wait -PassThru -Verb RunAs -ArgumentList @(
                    'add', 'HKLM\SYSTEM\CurrentControlSet\Control\FileSystem',
                    '/v', 'LongPathsEnabled', '/t', 'REG_DWORD', '/d', '1', '/f')
            } catch {
                Write-Warning ('Administrator approval did not complete: ' + $_.Exception.Message)
            }
            if ((Get-TeamLongPathPolicy) -eq 1) {
                Write-Host 'Windows long-path support is now enabled; continuing with this install.'
                return
            }
        }
    }
    throw ('Long paths are still disabled, and the installer creates paths longer than 260 characters. ' +
        'Enable them once in an administrator command prompt, then rerun this entry: ' +
        'reg add "HKLM\SYSTEM\CurrentControlSet\Control\FileSystem" /v LongPathsEnabled /t REG_DWORD /d 1 /f')
}

$ErrorActionPreference = 'Stop'
try {
    if (!$DistributionRoot) { $DistributionRoot = Split-Path -Parent $PSScriptRoot }
    $distribution = [IO.Path]::GetFullPath($DistributionRoot)
    if (!$LocalDataRoot) { $LocalDataRoot = $env:LOCALAPPDATA }
    if (!$LocalDataRoot -or $LocalDataRoot -notmatch '^[a-zA-Z]:[\\/]') {
        throw 'LOCALAPPDATA must be on a writable local drive.'
    }
    $data = [IO.Path]::GetFullPath($LocalDataRoot)
    $offline = Join-Path $data 'RGBMoCapTeam'
    $online = Join-Path $data 'RGBMoCapTeamOnlineGVHMR'
    $body = Join-Path $data 'RGBMoCapTeamGVHMRBody'
    # The launcher may have installed the body edition in a member-chosen folder.
    try {
        $chosen = (Get-Content -LiteralPath (Join-Path $data 'RGBMoCapTeam-location.json') -Raw -Encoding UTF8 | ConvertFrom-Json).gvhmr_body
        if ($chosen -and [IO.Path]::IsPathRooted([string]$chosen)) { $body = [string]$chosen }
    } catch { }
    $bodyLauncher = Join-Path $PSScriptRoot 'team_gvhmr_body.ps1'
    $payload = [IO.Path]::Combine($distribution, 'payload')
    $offlineFiles = @('release.json', 'source.zip', 'seed/offline-seed.json')

    # Existing app paths win, including resumable installs and unexpected files.
    # Their owning installer decides what is safe; do not launch a second app to
    # work around a repair failure, mismatched release or missing model.
    if (Test-Path -LiteralPath (Join-Path $offline 'app')) {
        $mode = 'offline'
    } elseif (Test-Path -LiteralPath (Join-Path $online 'app')) {
        $mode = 'online'
    } elseif (Test-Path -LiteralPath (Join-Path $body 'app')) {
        $mode = 'body'
    } else {
        $missing = @($offlineFiles | Where-Object { ![IO.File]::Exists([IO.Path]::Combine($payload, $_)) })
        if ($missing.Count -eq 0) {
            $mode = 'offline'
        } elseif ([IO.File]::Exists($bodyLauncher) -and [IO.File]::Exists([IO.Path]::Combine($payload, 'body-source.zip'))) {
            $mode = 'body'
        } else {
            $mode = 'online'
        }
    }
    if ($PlanOnly) {
        Write-Host "Team RGB MoCap route: $mode"
        exit 0
    }
    # Only a fresh install writes the deep staging tree; an existing app opens as before.
    $existing = @{
        offline = Join-Path $offline 'app'
        online = Join-Path $online 'app'
        body = Join-Path $body 'app'
    }
    if (!(Test-Path -LiteralPath $existing[$mode])) { Confirm-TeamLongPaths }

    if ($mode -eq 'offline') {
        $launcher = Join-Path $PSScriptRoot 'team_desktop.ps1'
        Write-Host 'Using the strict offline launcher. An offline failure never falls back to downloads.'
        & $launcher -DistributionRoot $distribution -LocalRoot $offline -PrepareOnly:$PrepareOnly
    } elseif ($mode -eq 'body') {
        Write-Host 'Using Team GVHMR Body. New installation uses fewer runtime groups and requires operator approval before any downloads.'
        & $bodyLauncher -DistributionRoot $distribution -LocalRoot $body -PrepareOnly:$PrepareOnly
    } else {
        $launcher = Join-Path $PSScriptRoot 'team_gvhmr_online.ps1'
        Write-Host 'Using the local GVHMR online-first installation. First setup requires operator review; no silent downloads.'
        & $launcher -DistributionRoot $distribution -LocalRoot $online -PrepareOnly:$PrepareOnly
    }
    exit $LASTEXITCODE
} catch {
    [Console]::Error.WriteLine('Team RGB MoCap: ' + $_.Exception.Message)
    exit 1
}
