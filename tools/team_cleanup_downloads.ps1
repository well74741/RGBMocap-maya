#requires -Version 5.1
[CmdletBinding()]
param([string]$LocalDataRoot, [switch]$ListFiles, [switch]$ConfirmInConsole)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

# Only the published legacy FULL online team installation is in scope. No
# recursive delete, repair, environment changes or application execution.
$revision = 'b7ce9960f79711250547faba7b4c7c7a103dd0f2'
$archiveSha = 'ffcb004214e487cb270886b089ec0f69e79e7496141875e5fce050594c6ae125'
$groups = @('shared','gui','flow','hand','htd','exmr')

function Get-PlainItem([string]$Path, [bool]$Directory, [switch]$Optional) {
    try { $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop }
    catch [System.Management.Automation.ItemNotFoundException], [System.Management.Automation.DriveNotFoundException] {
        if ($Optional) { return }
        throw "Missing expected file or folder: $Path"
    }
    if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $item.PSIsContainer -ne $Directory) {
        throw "Unexpected type or redirected path; nothing at this path was changed: $Path"
    }
    return $item
}

function Confirm-PlainDirectories([string]$Path) {
    $drive = [IO.Path]::GetPathRoot($Path)
    for ($part = $Path; $part -and $part -ne $drive; $part = [IO.Path]::GetDirectoryName($part)) {
        $null = Get-PlainItem $part $true -Optional
    }
}

function Load-Json([string]$Path, [long]$Limit = 4MB) {
    $item = Get-PlainItem $Path $false
    if ($item.Length -gt $Limit) { throw "Unexpected JSON size: $Path" }
    return Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json
}

function Test-GvhmrOnlineMarker($Marker, [string]$Kind) {
    return ($Marker.schema -is [int] -and $Marker.schema -eq 1 -and $Marker.kind -ceq $Kind -and
            $Marker.operator_sid -ceq [Security.Principal.WindowsIdentity]::GetCurrent().User.Value -and
            $Marker.revision -ceq $revision -and $Marker.source_sha256 -ceq $archiveSha)
}

function Get-CompletedInstallerPins([string]$App) {
    $setup = Join-Path $App '.setup'
    Confirm-PlainDirectories $setup
    $null = Get-PlainItem $setup $true
    foreach ($name in @('git-sync.pending','git-promotion.json')) {
        if (Get-PlainItem (Join-Path $setup $name) $false -Optional) {
            throw 'The old install or repair is unfinished. Keep these files so it can resume. Nothing was deleted.'
        }
    }
    $owner = Load-Json (Join-Path $App '.rgbmocap-team-gvhmr-online-owner.json') 4096
    if (!(Test-GvhmrOnlineMarker $owner 'owner')) { throw 'Not the supported old Team GVHMR install for this account. Nothing was deleted.' }
    $ready = Join-Path $App '.rgbmocap-team-gvhmr-online-ready.json'
    if (!(Get-PlainItem $ready $false -Optional) -or !(Test-GvhmrOnlineMarker (Load-Json $ready 4096) 'ready')) {
        throw 'The old team install is not marked ready. Keep its downloaded files. Nothing was deleted.'
    }
    $receipt = Load-Json (Join-Path $App 'SETUP_RECEIPT.json')
    if ($receipt.schema -ne 1 -or $receipt.profile -or
        (Compare-Object $groups @($receipt.runtimes.PSObject.Properties.Name))) {
        throw 'Expected the completed legacy full runtime receipt. Nothing was deleted.'
    }
    foreach ($name in @('runtime/python.exe','runtime_exmr/python.exe','runtime_character/blender.exe','tools/bin/ffmpeg.exe')) {
        $file = Join-Path $App $name
        Confirm-PlainDirectories ([IO.Path]::GetDirectoryName($file))
        $null = Get-PlainItem $file $false
    }
    foreach ($name in @('runtime_gui','runtime_flow','runtime_hand','runtime_htd')) {
        $null = Get-PlainItem (Join-Path $App $name) $true
    }
    $state = Load-Json (Join-Path $setup 'git-runtime-state.json') 64MB
    $installer = Join-Path $App 'installer'
    Confirm-PlainDirectories $installer
    $runtimeLock = (Get-PlainItem (Join-Path $installer 'runtime-lock.json') $false).FullName
    $supportLock = (Get-PlainItem (Join-Path $installer 'git-support-lock.json') $false).FullName
    if ((Get-FileHash -LiteralPath $runtimeLock -Algorithm SHA256).Hash -ine $state.lock_sha256 -or
        (Get-FileHash -LiteralPath $supportLock -Algorithm SHA256).Hash -ine $state.support_sha256) {
        throw 'The installed locks do not match the completed setup state. Nothing was deleted.'
    }
    return @{runtime=(Load-Json $runtimeLock); support=(Load-Json $supportLock)}
}

function Get-DownloadPlan([string]$App, $Pins) {
    $expected = @{}
    foreach ($group in $Pins.runtime.groups) {
        foreach ($package in $group.packages) {
            if (!$package.url) { continue } # Locally assembled wheels are not part of this cleanup.
            if ($package.filename -cnotmatch '\A[a-zA-Z0-9_.+-]+\.whl\z' -or
                $package.sha256 -cnotmatch '\A[0-9a-f]{64}\z' -or $package.bytes -le 0) {
                throw 'Unexpected installer wheel pin. Nothing was deleted.'
            }
            $relative = ".setup/downloads/$($package.sha256)/$($package.filename)"
            if ($expected.ContainsKey($relative) -and $expected[$relative].bytes -ne $package.bytes) {
                throw 'Conflicting wheel pin. Nothing was deleted.'
            }
            $expected[$relative] = $package
        }
    }
    $expected['.setup/bootstrap-git/support-downloads/blender-4.5.0.zip'] = $Pins.support.blender
    $expected['.setup/bootstrap-git/support-downloads/ffmpeg-7.1.1.zip'] = $Pins.support.ffmpeg
    foreach ($relative in ($expected.Keys | Sort-Object)) {
        $pin = $expected[$relative]
        if (!$pin -or $pin.sha256 -cnotmatch '\A[0-9a-f]{64}\z' -or $pin.bytes -le 0) {
            throw 'Unexpected media or wheel pin. Nothing was deleted.'
        }
        $path = Join-Path $App $relative
        Confirm-PlainDirectories ([IO.Path]::GetDirectoryName($path))
        $file = Get-PlainItem $path $false -Optional
        if (!$file -or $file.Length -ne $pin.bytes) { continue }
        [pscustomobject]@{Relative=$relative; Path=$file.FullName; Bytes=$file.Length;
                         Ticks=$file.LastWriteTimeUtc.Ticks; Sha256=$pin.sha256}
    }
}

function Remove-VerifiedDownloads($Plan) {
    $removed=0; $bytes=0L; $kept=0
    foreach ($row in $Plan) {
        try {
            Confirm-PlainDirectories ([IO.Path]::GetDirectoryName($row.Path))
            $before = Get-PlainItem $row.Path $false
            if ($before.Length -ne $row.Bytes -or $before.LastWriteTimeUtc.Ticks -ne $row.Ticks -or
                (Get-FileHash -LiteralPath $row.Path -Algorithm SHA256).Hash -ine $row.Sha256) {
                throw 'File changed or did not match the official hash.'
            }
            $after = Get-PlainItem $row.Path $false
            if ($after.Length -ne $row.Bytes -or $after.LastWriteTimeUtc.Ticks -ne $row.Ticks) { throw 'File changed during validation.' }
            [IO.File]::Delete($row.Path) # A single exact file, never a directory or recursive delete.
            if (Test-Path -LiteralPath $row.Path) { throw 'File still exists.' }
            $removed++; $bytes += $row.Bytes
        } catch {
            $kept++
            Write-Warning ('Skipped ' + $row.Relative + ': ' + $_.Exception.Message)
        }
    }
    return @{Removed=$removed; Bytes=$bytes; Kept=$kept}
}

$teamLock=$null; $appLock=$null
try {
    if (!$LocalDataRoot) { $LocalDataRoot=$env:LOCALAPPDATA }
    if (!$LocalDataRoot -or $LocalDataRoot -notmatch '^[a-zA-Z]:[\\/]' -or $LocalDataRoot -match '^W:|~[0-9]+(?:\.|[\\/]|$)') { throw 'Expected an ordinary local user data path.' }
    $team = Join-Path ([IO.Path]::GetFullPath($LocalDataRoot)) 'RGBMoCapTeamOnlineGVHMR'
    $app = Join-Path $team 'app'
    Confirm-PlainDirectories $app
    if (!(Get-PlainItem $app $true -Optional)) {
        Write-Host 'No supported old Team GVHMR Online installation found. Nothing was deleted.'
        exit 0
    }
    $plan = @(Get-DownloadPlan $app (Get-CompletedInstallerPins $app))
    $total=0L
    foreach($row in $plan){$total += $row.Bytes}
    Write-Host ('Old Team GVHMR Online installation: ' + $app)
    Write-Host ('Preview: {0} installer archives, about {1:N2} GiB. Exact hashes are verified before deletion.' -f $plan.Count,($total / 1GB))
    Write-Host 'Installed runtimes, models, projects, previews and setup records are NOT removed. Reinstall or repair may download these archives again.'
    if ($ListFiles) { foreach ($row in $plan) { Write-Host ('  ' + $row.Relative) } }
    if (!$ConfirmInConsole -or !$plan.Count) {
        Write-Host 'Preview only. Nothing was deleted.'
        exit 0
    }
    if ([Console]::IsInputRedirected -or ![Environment]::UserInteractive) { throw 'Cleanup requires an interactive review. Nothing was deleted.' }
    $reply = [string](Read-Host 'Close RGB MoCap and any install/update, then type CLEAN to remove only these downloaded archives')
    if (![string]::Equals($reply.Trim(),'CLEAN',[StringComparison]::OrdinalIgnoreCase)) {
        Write-Host 'Cancelled. Nothing was deleted.'
        exit 0
    }
    try {
        $teamPath=(Get-PlainItem (Join-Path $team '.team-gvhmr-online.lock') $false).FullName
        $teamLock=[IO.File]::Open($teamPath,[IO.FileMode]::Open,[IO.FileAccess]::ReadWrite,[IO.FileShare]::None)
        $appPath=(Get-PlainItem (Join-Path $app '.setup/app.lock') $false).FullName
        $appLock=[IO.File]::Open($appPath,[IO.FileMode]::Open,[IO.FileAccess]::ReadWrite,[IO.FileShare]::None)
    } catch {
        throw 'Could not lock the finished installation. Close RGB MoCap or its installer and retry. Nothing was deleted.'
    }
    $fresh = @(Get-DownloadPlan $app (Get-CompletedInstallerPins $app))
    if ($fresh.Count -ne $plan.Count -or (Compare-Object $plan $fresh -Property Relative,Bytes,Ticks,Sha256 -CaseSensitive)) {
        throw 'The cache changed after preview; run the tool again. Nothing was deleted.'
    }
    $result = Remove-VerifiedDownloads $fresh
    Write-Host ('Removed {0} archives ({1:N2} GiB of file data); skipped {2}.' -f $result.Removed,($result.Bytes / 1GB),$result.Kept)
    if ($result.Kept -gt 0) { exit 1 }
    exit 0
} catch {
    [Console]::Error.WriteLine('Team download cleanup: ' + $_.Exception.Message)
    exit 1
} finally {
    if ($appLock) { $appLock.Dispose() }
    if ($teamLock) { $teamLock.Dispose() }
}
