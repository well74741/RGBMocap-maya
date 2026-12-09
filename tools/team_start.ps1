#requires -Version 5.1
[CmdletBinding()]
param(
    [string]$DistributionRoot,
    [string]$LocalDataRoot,
    [switch]$PrepareOnly,
    [switch]$PlanOnly
)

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
    $payload = [IO.Path]::Combine($distribution, 'payload')
    $offlineFiles = @('release.json', 'source.zip', 'seed/offline-seed.json')

    # Existing app paths win, including resumable installs and unexpected files.
    # Their owning installer decides what is safe; do not launch a second app to
    # work around a repair failure, mismatched release or missing model.
    if (Test-Path -LiteralPath (Join-Path $offline 'app')) {
        $mode = 'offline'
    } elseif (Test-Path -LiteralPath (Join-Path $online 'app')) {
        $mode = 'online'
    } else {
        $missing = @($offlineFiles | Where-Object { ![IO.File]::Exists([IO.Path]::Combine($payload, $_)) })
        $mode = if ($missing.Count -eq 0) { 'offline' } else { 'online' }
    }
    if ($PlanOnly) {
        Write-Host "Team RGB MoCap route: $mode"
        exit 0
    }

    if ($mode -eq 'offline') {
        $launcher = Join-Path $PSScriptRoot 'team_desktop.ps1'
        Write-Host 'Using the strict offline launcher. An offline failure never falls back to downloads.'
        & $launcher -DistributionRoot $distribution -LocalRoot $offline -PrepareOnly:$PrepareOnly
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
