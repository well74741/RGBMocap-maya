#requires -Version 5.1
<#
    Turn the GVHMR add-ons off in an installed app's saved defaults.

    HTD, FootMR and HandFlow each need their own model downloads. Until those
    are provisioned, leaving them enabled makes every reconstruction stop with
    missing files, so the team baseline is off. Every other saved setting is
    preserved, and the file is replaced atomically.
#>
[CmdletBinding()]
param(
    [string]$AppRoot,
    [switch]$Check
)

$ErrorActionPreference = 'Stop'
function Get-SavedBodyRoot {
    # Chosen in the launcher before the first install (RGBMoCapTeam-location.json).
    try {
        $file = Join-Path $env:LOCALAPPDATA 'RGBMoCapTeam-location.json'
        $saved = (Get-Content -LiteralPath $file -Raw -Encoding UTF8 | ConvertFrom-Json).gvhmr_body
        if ($saved -and [IO.Path]::IsPathRooted([string]$saved)) { return [string]$saved }
    } catch { }
    return ''
}

if (!$AppRoot) {
    $root = Get-SavedBodyRoot
    if (!$root) { $root = Join-Path $env:LOCALAPPDATA 'RGBMoCapTeamGVHMRBody' }
    $AppRoot = Join-Path $root 'app'
}
Add-Type -AssemblyName System.Web.Extensions
$config = Join-Path $AppRoot 'config/local.json'
$serializer = New-Object System.Web.Script.Serialization.JavaScriptSerializer
$serializer.MaxJsonLength = 4MB

function Get-Dict($value) {
    if ($value -is [System.Collections.IDictionary]) { return $value }
    return $null
}

$settings = @{}
if (Test-Path -LiteralPath $config) {
    $item = Get-Item -LiteralPath $config -Force
    if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $item.Length -gt 1MB) {
        throw 'Local settings are a link or unexpectedly large; nothing was changed.'
    }
    try { $parsed = $serializer.DeserializeObject([IO.File]::ReadAllText($config)) }
    catch { throw ('Local settings are not readable JSON; nothing was changed: ' + $_.Exception.Message) }
    $settings = Get-Dict $parsed
    if (!$settings) { throw 'Local settings are not an object; nothing was changed.' }
}

$defaults = Get-Dict $settings['default_settings']
if (!$defaults) { $defaults = @{} }
$options = Get-Dict $defaults['gvhmr_options']
if (!$options) { $options = @{} }

$enabled = @()
foreach ($key in 'htd', 'footmr', 'handflow') {
    if ($options[$key] -eq $true) { $enabled += $key }
}

if ($Check) {
    if ($enabled.Count) { Write-Host ('已开启：' + ($enabled -join ', ')); exit 1 }
    Write-Host '三项增强都已关闭。'
    exit 0
}

if (!$enabled.Count) {
    Write-Host '三项增强本来就已关闭，未做修改。'
    exit 0
}

foreach ($key in 'htd', 'footmr', 'handflow') { $options[$key] = $false }
$defaults['gvhmr_options'] = $options
$settings['default_settings'] = $defaults

$parent = Split-Path -Parent $config
if (!(Test-Path -LiteralPath $parent)) { $null = [IO.Directory]::CreateDirectory($parent) }
$temp = Join-Path $parent ('.local-' + [Guid]::NewGuid().ToString('N') + '.tmp')
try {
    [IO.File]::WriteAllText($temp, $serializer.Serialize($settings) + "`n", (New-Object Text.UTF8Encoding($false)))
    if (Test-Path -LiteralPath $config) {
        $backup = $config + '.replaced'
        [IO.File]::Replace($temp, $config, $backup)
        Remove-Item -LiteralPath $backup -Force -ErrorAction SilentlyContinue
    } else {
        [IO.File]::Move($temp, $config)
    }
} finally {
    if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Force }
}
Write-Host ('已关闭：' + ($enabled -join ', ') + '。其他保存的设置保持不变。')
