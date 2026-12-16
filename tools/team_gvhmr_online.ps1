#requires -Version 5.1
<#
.SYNOPSIS
    Prepare or launch the separate Team GVHMR online app.
.PARAMETER DistributionRoot
    Share directory containing RGBMoCap-Desktop (or RGBMoCap-Desktop itself).
    Defaults to the parent of the directory containing this script (tools).
    Uses the pinned source ZIP on fresh setup and optionally reuses verified support archives.
.PARAMETER LocalRoot
    Dedicated local fixed-disk QA root; defaults to %LOCALAPPDATA%\RGBMoCapTeamOnlineGVHMR.
    The app lives in its app subdirectory; keep authorized inputs in model-inputs.
.PARAMETER PrepareOnly
    Prepare and validate without opening RGBMoCap or the file picker. Network approval
    is still required on first setup. Supply your own authorized SMPLX_NEUTRAL.npz locally.
#>
[CmdletBinding()]
param([string]$DistributionRoot, [string]$LocalRoot, [switch]$PrepareOnly,
      [switch]$BodyEdition, [string]$ReleaseRevision, [string]$ReleaseSha256,
      [string]$ConsentRecord, [string]$EventLog, [switch]$RefreshSource)
$ErrorActionPreference = 'Stop'

function Write-TeamEvent([string]$Phase, [string]$Message, [long]$Current = 0, [long]$Total = 0) {
    # Optional machine-readable progress for the Team launcher window. The
    # console transcript above stays the authoritative record of this run.
    if (!$EventLog) { return }
    try {
        $record = @{phase = $Phase; message = $Message; current = $Current; total = $Total}
        $line = (ConvertTo-Json -InputObject $record -Compress) + "`n"
        [IO.File]::AppendAllText($EventLog, $line, (New-Object Text.UTF8Encoding($false)))
    } catch { }
}

$script:consentFromLauncher = $false

function Test-ConsentRecord {
    # A short-lived record written by the Team launcher after the member ticks
    # the approval box in that window. It authorizes this run only, and it does
    # not accept any upstream term on the member's behalf.
    if (!$ConsentRecord -or !(Test-Path -LiteralPath $ConsentRecord)) { return $false }
    try {
        $data = Get-Content -LiteralPath $ConsentRecord -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($data.schema -ne 1 -or $data.kind -cne 'team-gvhmr-online-consent') { return $false }
        $entry = (Get-FileHash -LiteralPath $PSCommandPath -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($data.entry_sha256 -cne $entry) { return $false }
        $accepted = [datetimeoffset]::Parse([string]$data.accepted_at, [Globalization.CultureInfo]::InvariantCulture)
        if ([math]::Abs(((Get-Date).ToUniversalTime() - $accepted.UtcDateTime).TotalMinutes) -gt 15) { return $false }
        Write-Host 'Network setup was approved in the Team launcher window.'
        return $true
    } catch { return $false } finally {
        Remove-Item -LiteralPath $ConsentRecord -Force -ErrorAction SilentlyContinue
    }
}

$revision = 'b7ce9960f79711250547faba7b4c7c7a103dd0f2'
$sourceSha = '9d6d858963432f853b4b2b99133026265a9f4a781ea7c10fab2b639859815f3b'
$sourceName = 'source.zip'
if ($BodyEdition) {
    # The trusted release wrapper pins these values independently. Never learn
    # a source digest from the archive or any adjacent payload metadata.
    if ($ReleaseRevision -cnotmatch '\A[0-9a-f]{40}\z' -or $ReleaseSha256 -cnotmatch '\A[0-9a-f]{64}\z') {
        throw 'The maintainer has not pinned an approved GVHMR body edition release.'
    }
    $revision = $ReleaseRevision
    $sourceSha = $ReleaseSha256
    $sourceName = 'body-source.zip'
}
$models = [ordered]@{
    yolo = 'yolo/yolov8x.pt'
    gvhmr = 'gvhmr/gvhmr_siga24_release.ckpt'
    hmr2 = 'hmr2/epoch=10-step=25000.ckpt'
    vitpose = 'vitpose/vitpose-h-multi-coco.pth'
    smplx = 'body_models/smplx/SMPLX_NEUTRAL.npz'
}
$bodyName = 'SMPLX_NEUTRAL.npz'
$bodySite = 'https://smpl-x.is.tue.mpg.de/download.php'

function Get-PlainItem([string]$Path, [bool]$Directory, [switch]$Optional) {
    try { $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop }
    catch [System.Management.Automation.ItemNotFoundException], [System.Management.Automation.DriveNotFoundException] {
        if ($Optional) { return }
        throw "Missing required path: $Path"
    }
    if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $item.PSIsContainer -ne $Directory) {
        throw "Unexpected path type or redirected path: $Path"
    }
    return $item
}

function Confirm-DirectoryPath([string]$Path) {
    $parent = [IO.Path]::GetDirectoryName($Path)
    if ($parent) {
        Confirm-DirectoryPath $parent
        $null = Get-PlainItem $Path $true -Optional
    }
}

function Test-Inside([string]$Path, [string]$Parent) {
    return ($Path.TrimEnd('\') + '\').StartsWith($Parent.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)
}

function Write-State([string]$Path, [string]$Kind, [string]$InputSha) {
    $record = @{schema=1; kind=$Kind; operator_sid=$operatorSid; revision=$revision; source_sha256=$sourceSha}
    if ($InputSha) { $record.input_sha256 = $InputSha }
    $temp = "$Path.$([Guid]::NewGuid().ToString('N').Substring(0, 8)).tmp"
    $stream = [IO.File]::Open($temp, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
    try {
        try {
            $bytes = [Text.Encoding]::UTF8.GetBytes((ConvertTo-Json -InputObject $record -Compress))
            $stream.Write($bytes, 0, $bytes.Length)
            $stream.Flush($true)
        } finally { $stream.Dispose() }
        [IO.File]::Move($temp, $Path)
    } finally { [IO.File]::Delete($temp) }
}

function Read-State([string]$Path, [string]$Kind, [switch]$AllowOlder) {
    $item = Get-PlainItem $Path $false -Optional
    if (!$item) { return }
    if ($item.Length -gt 4096) { throw "Invalid Team GVHMR Online record: $Path" }
    $record = Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($record.schema -isnot [int] -or $record.schema -ne 1 -or $record.kind -cne $Kind -or
        $record.operator_sid -cne $operatorSid) {
        throw "Record does not belong to this operator and kind: $Path. Existing data was preserved."
    }
    if ($record.revision -cne $revision -or $record.source_sha256 -cne $sourceSha) {
        # A working install from an earlier team release keeps working. It is
        # never upgraded in place; the cleanup tool reinstalls the current one.
        if (!$AllowOlder) { throw "Record does not match this pinned release: $Path. Existing data was preserved." }
    }
    return $record
}

# Extract the already verified stream into a new private staging directory. Do not
# adopt installed data from the ZIP, even under a syntactically valid path.
function Expand-PinnedSource([IO.Stream]$InputFile, [string]$Stage) {
    Add-Type -AssemblyName System.IO.Compression
    $archive = [IO.Compression.ZipArchive]::new($InputFile, [IO.Compression.ZipArchiveMode]::Read, $true)
    try {
        if ($archive.Entries.Count -gt 20000) { throw 'source.zip contains too many entries.' }
        $seen = [Collections.Generic.Dictionary[string,object]]::new([StringComparer]::OrdinalIgnoreCase)
        $total = 0L
        $buffer = New-Object byte[] 65536
        foreach ($entry in $archive.Entries) {
            $raw = $entry.FullName
            $directory = $raw.EndsWith('/')
            $name = if ($directory) { $raw.Substring(0, $raw.Length - 1) } else { $raw }
            if (($name -cne 'RGBMoCap' -or !$directory) -and !$name.StartsWith('RGBMoCap/', [StringComparison]::Ordinal)) {
                throw 'source.zip must contain only the RGBMoCap/ source directory.'
            }
            foreach ($part in $name.Split('/')) {
                if (!$part -or $part -match '[\\<>:"|?*\x00-\x1f]|[. ]$|~[0-9]+(?:\.|$)' -or
                    $part -match '^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9\xB9\xB2\xB3]) *(\.|$)') {
                    throw 'Unsafe path in source.zip.'
                }
            }
            if ($name -match '^RGBMoCap/(?:\.git|\.setup|\.cache|runtime(?:_[^/]+)?|config|cache|models|projects|character_scenes|model-inputs|SETUP_RECEIPT\.json|\.rgbmocap-team[^/]*)(?:/|$)') {
                throw 'source.zip must not contain installed runtimes, models, settings or user data.'
            }
            $mode = ($entry.ExternalAttributes -shr 16) -band 0xf000
            if (($entry.ExternalAttributes -band 0x400) -or ($mode -ne 0 -and
                $mode -ne $(if ($directory) { 0x4000 } else { 0x8000 }))) { throw 'Unexpected link or special entry in source.zip.' }
            $total += $entry.Length
            if (($directory -and $entry.Length -ne 0) -or $total -gt 2GB) { throw 'Invalid or oversized source.zip.' }
            $parent = $name
            $explicit = $true
            while ($parent) {
                $isDir = $directory -or !$explicit
                if ($seen.ContainsKey($parent)) {
                    $previous = $seen[$parent]
                    if ($previous.Name -cne $parent -or $previous.Directory -ne $isDir -or ($explicit -and $previous.Explicit)) {
                        throw 'source.zip contains conflicting or duplicate paths.'
                    }
                    if ($explicit) { $previous.Explicit = $true }
                } else { $seen.Add($parent, @{Name=$parent; Directory=$isDir; Explicit=$explicit}) }
                $parent = [IO.Path]::GetDirectoryName($parent).Replace('\', '/')
                $explicit = $false
            }
            $target = [IO.Path]::GetFullPath((Join-Path $Stage $name))
            if (!(Test-Inside $target $Stage)) { throw 'Source path escapes staging.' }
            if ($target.Length -ge 260 -or [IO.Path]::GetDirectoryName($target).Length -ge 248) {
                throw 'Source staging path is too long. Use a shorter local root; no Windows settings were changed.'
            }
            if ($directory) { $null = [IO.Directory]::CreateDirectory($target); continue }
            $null = [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target))
            $output = [IO.File]::Open($target, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
            try {
                $inputStream = $entry.Open()
                try {
                    $left = $entry.Length
                    while (($count = $inputStream.Read($buffer, 0, $buffer.Length)) -gt 0) {
                        $left -= $count
                        if ($left -lt 0) { throw 'source.zip entry exceeds its declared length.' }
                        $output.Write($buffer, 0, $count)
                    }
                    if ($left -ne 0) { throw 'Truncated entry in source.zip.' }
                } finally { $inputStream.Dispose() }
            } finally { $output.Dispose() }
        }
        foreach ($file in @('install.cmd', 'RGBMoCap.cmd', 'cli_boot.py', 'launch_source.py', 'tools/git_bootstrap.ps1',
                'tools/prime_offline_body.py', 'tools/git_managed_install.py', 'installer/runtime-lock.json', 'mocap/models.py')) {
            $null = Get-PlainItem (Join-Path $Stage "RGBMoCap/$file") $false
        }
    } finally { $archive.Dispose() }
}

function Test-OnlineApproval([string]$Reply) {
    return [string]::Equals(([string]$Reply).Trim(), 'YES', [StringComparison]::OrdinalIgnoreCase)
}

function Confirm-OnlineSetup {
    Write-Host 'Team GVHMR Online: initial setup WILL use the network for the original runtime installer and four public checkpoints.'
    if ($BodyEdition) {
        Write-Host 'Body edition: installs only the GVHMR + desktop runtime groups and Maya FBX support. Body checkpoints are still required.'
    } else {
        Write-Host 'Allow at least 32.4 GiB for the runtime installer, plus room for models and projects.'
    }
    Write-Host 'Review the upstream terms yourself before continuing:'
    Write-Host 'GVHMR: https://github.com/zju3dv/GVHMR/blob/main/LICENSE'
    Write-Host 'GVHMR checkpoints: https://github.com/zju3dv/GVHMR/blob/main/docs/INSTALL.md'
    Write-Host 'SMPL-X: https://smpl-x.is.tue.mpg.de/modellicense.html'
    Write-Host "SMPL-X v1.1 is not downloaded here. Obtain your own authorized $bodyName from $bodySite; it can be added after the install."
    Write-Host 'YES authorizes network setup in this local app (including retries); it does not accept any upstream terms.'
    if (!$script:consentFromLauncher -and (Test-ConsentRecord)) { $script:consentFromLauncher = $true }
    if ($ConsentRecord) {
        if (!$script:consentFromLauncher) {
            throw 'The launcher approval record is stale or does not match this installer. Reopen the launcher window and start again.'
        }
        return
    }
    if ([Console]::IsInputRedirected -or ![Environment]::UserInteractive) {
        throw 'Start the Team launcher in an interactive console; redirected approval is not accepted.'
    }
    if (!(Test-OnlineApproval (Read-Host 'After reviewing, type YES or yes to authorize online setup'))) {
        throw 'Network setup was not approved. No installer or download was started.'
    }
}

function Get-TeamDesktopRoot {
    $parent = if ($DistributionRoot) { $DistributionRoot } else { [IO.Path]::GetDirectoryName($PSScriptRoot) }
    $desktop = [IO.Path]::GetFullPath($parent).TrimEnd('\')
    if ([IO.Path]::GetFileName($desktop) -ine 'RGBMoCap-Desktop') { $desktop += '\RGBMoCap-Desktop' }
    return $desktop
}

function Use-SharedSupportCache([string]$Desktop, [string]$AppRoot) {
    # Optional to an already approved online setup; never used by the strict
    # offline launcher. Accept only uv and the two original media archive names.
    try {
        $null = Get-PlainItem $Desktop $true
        $payload = [IO.Path]::Combine($Desktop, 'payload')
        if (!(Get-PlainItem $payload $true -Optional)) { return }
        $shared = [IO.Path]::Combine($payload, 'support-cache')
        if (!(Get-PlainItem $shared $true -Optional)) { return }
    } catch {
        Write-Warning ('Shared support cache unavailable; using the official installer: ' + $_.Exception.Message)
        return
    }

    $names = [ordered]@{uv='uv.exe'; blender='blender-4.5.0.zip'; ffmpeg='ffmpeg-7.1.1.zip'}
    Write-TeamEvent 'cache' '检查共享盘上的运行依赖' 0 4
    $step = 0
    foreach ($key in $names.Keys) {
        $file = $names[$key]
        $step++
        $temporary = $null
        try {
            $source = Get-PlainItem (Join-Path $shared $file) $false -Optional
            if (!$source) { continue }
            if ($key -eq 'uv') {
                $pinFile = Get-PlainItem (Join-Path $AppRoot 'installer/runtime-lock.json') $false
                $lock = Get-Content -LiteralPath $pinFile.FullName -Raw -Encoding UTF8 | ConvertFrom-Json
                if ($lock.uv_version -ne '0.13.1') { throw 'This cache only supplies uv 0.13.1.' }
                $pin = @{sha256=$lock.uv_sha256; bytes=32095024}
                $local = Join-Path $AppRoot '.setup/bootstrap-git'
            } else {
                $pinFile = Get-PlainItem (Join-Path $AppRoot 'installer/git-support-lock.json') $false
                $lock = Get-Content -LiteralPath $pinFile.FullName -Raw -Encoding UTF8 | ConvertFrom-Json
                $pin = $lock.$key
                $local = Join-Path $AppRoot '.setup/bootstrap-git/support-downloads'
            }
            if ($pin.sha256 -notmatch '\A[0-9a-f]{64}\z' -or $pin.bytes -le 0 -or $source.Length -ne $pin.bytes) {
                throw 'Archive does not match the pinned size or digest format.'
            }
            Confirm-DirectoryPath $local
            $target = Join-Path $local $file
            if (Get-PlainItem $target $false -Optional) { continue } # Never overwrite an existing local cache file.
            $null = [IO.Directory]::CreateDirectory($local)
            $temporary = Join-Path $local ('.shared-support-' + [Guid]::NewGuid().ToString('N') + '.tmp')
            [IO.File]::Copy($source.FullName, $temporary, $false)
            if ((Get-Item -LiteralPath $temporary).Length -ne $pin.bytes -or
                (Get-FileHash -LiteralPath $temporary -Algorithm SHA256).Hash -ine $pin.sha256) {
                throw 'Copied archive did not match the pinned SHA-256.'
            }
            [IO.File]::Move($temporary, $target) # No replace on a concurrent arrival.
            Write-Host "Using verified team support file: $file (no internet download for this file)."
            Write-TeamEvent 'cache' ("复制 " + $file) $step 4
        } catch {
            Write-Warning ("Cannot use shared $file; the official installer will handle this component: " + $_.Exception.Message)
        } finally {
            if ($temporary -and [IO.File]::Exists($temporary)) { [IO.File]::Delete($temporary) }
        }
    }
}

function Use-SharedBodyTorchWheel([string]$Desktop, [string]$AppRoot) {
    # This is one release-specific installer artifact, not a wheel mirror or a
    # mechanism for importing models. A maintainer provisions it only if cleared.
    $name = 'torch-2.7.1+cu128-cp310-cp310-win_amd64.whl'
    $temporary = $null
    try {
        $shared = Join-Path $Desktop 'payload/support-cache'
        Confirm-DirectoryPath $shared
        if (!(Get-PlainItem $shared $true -Optional)) { return }
        $source = Get-PlainItem (Join-Path $shared $name) $false -Optional
        if (!$source) { return }
        $lockPath = Join-Path $AppRoot 'installer/runtime-lock.json'
        Confirm-DirectoryPath ([IO.Path]::GetDirectoryName($lockPath))
        $null = Get-PlainItem $lockPath $false
        $contract = Get-Content -LiteralPath $lockPath -Raw -Encoding UTF8 | ConvertFrom-Json
        $pins = @($contract.groups | Where-Object { $_.key -ceq 'shared' } |
            ForEach-Object { $_.packages } | Where-Object { $_.name -ceq 'torch' -and $_.filename -ceq $name })
        if ($pins.Count -ne 1) { throw 'Wheel is not declared by this body runtime release.' }
        $pin = $pins[0]
        if ($pin.sha256 -cnotmatch '\A[0-9a-f]{64}\z' -or $pin.bytes -le 0 -or $source.Length -ne $pin.bytes) {
            throw 'Wheel does not match the pinned size or digest format.'
        }
        $local = Join-Path $AppRoot ('.setup/downloads/' + $pin.sha256)
        Confirm-DirectoryPath $local
        $null = Get-PlainItem $local $true -Optional
        $target = Join-Path $local $name
        if (Get-PlainItem $target $false -Optional) { return } # The installer verifies any existing file.
        # Leave the existing body runtime free-space precheck satisfied after seeding.
        $drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($AppRoot))
        if ($drive.AvailableFreeSpace -lt (24GB + $pin.bytes)) {
            throw 'Not enough free space to preseed the wheel before the installer disk check.'
        }
        $null = [IO.Directory]::CreateDirectory($local)
        $temporary = Join-Path $local ('.team-wheel-' + [Guid]::NewGuid().ToString('N') + '.tmp')
        Write-Host "Copying the pinned PyTorch wheel from the team share (not from the internet): $name"
        Write-TeamEvent 'cache' '复制 PyTorch 运行包' 4 4
        [IO.File]::Copy($source.FullName, $temporary, $false)
        if ((Get-Item -LiteralPath $temporary).Length -ne $pin.bytes -or
            (Get-FileHash -LiteralPath $temporary -Algorithm SHA256).Hash -cne $pin.sha256.ToUpperInvariant()) {
            throw 'Copied wheel did not match the pinned SHA-256.'
        }
        [IO.File]::Move($temporary, $target)
        Write-Host 'Using the verified team PyTorch wheel. The installer still verifies it before use.'
    } catch {
        Write-Warning ('Cannot use the optional team PyTorch cache; the official installer will handle it: ' + $_.Exception.Message)
    } finally {
        if ($temporary -and [IO.File]::Exists($temporary)) {
            try { [IO.File]::Delete($temporary) }
            catch { Write-Warning ('Could not remove the temporary team wheel: ' + $_.Exception.Message) }
        }
    }
}

function Install-PinnedSource {
    $desktop = Get-TeamDesktopRoot
    if ((Test-Inside $LocalRoot $desktop) -or (Test-Inside $desktop $LocalRoot)) {
        throw 'Keep the local app separate from the distribution.'
    }
    $payload = [IO.Path]::Combine($desktop, 'payload')
    $null = Get-PlainItem $desktop $true
    $null = Get-PlainItem $payload $true
    $zipPath = [IO.Path]::Combine($payload, $sourceName)
    $null = Get-PlainItem $zipPath $false
    Write-Host "Verifying maintainer source ($revision): $zipPath"
    Write-TeamEvent 'check' '校验并解压程序包（约 1 分钟）' 0 0
    $zip = [IO.File]::Open($zipPath, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read)
    $stage = $null
    try {
        if ($zip.Length -gt 2GB -or (Get-FileHash -InputStream $zip -Algorithm SHA256).Hash -ine $sourceSha) {
            throw 'Maintainer source.zip does not match the pinned SHA-256 or exceeds the size limit. No app was staged.'
        }
        $zip.Position = 0
        $stage = (New-Item -ItemType Directory -Path (Join-Path $LocalRoot ('.s' + [Guid]::NewGuid().ToString('N').Substring(0, 8)))).FullName
        Expand-PinnedSource $zip $stage
        $stagedApp = Join-Path $stage 'RGBMoCap'
        Write-State (Join-Path $stagedApp $ownerName) 'owner'
        Write-State (Join-Path $stagedApp $approvalName) 'network-approved'
        [IO.Directory]::Move($stagedApp, $app) # Never replace an existing app.
    } finally {
        $zip.Dispose()
        if ($stage) { [IO.Directory]::Delete($stage, $true) }
    }
}

function Update-PinnedSource {
    # Replace the program files of a finished install with the pinned release.
    # Only allowed when the installed runtimes match the new release exactly;
    # otherwise the member keeps the working version. Settings, models,
    # projects, runtimes and .setup are never part of the package.
    $readyRecord = Read-State $ready 'ready' -AllowOlder
    if (!$readyRecord) { throw 'This install is not finished; it cannot be updated in place.' }
    if ($readyRecord.revision -ceq $revision -and $readyRecord.source_sha256 -ceq $sourceSha) {
        Write-Host 'Already on the pinned release.'
        return
    }
    $desktop = Get-TeamDesktopRoot
    $zipPath = [IO.Path]::Combine($desktop, 'payload', $sourceName)
    $null = Get-PlainItem $zipPath $false
    Write-TeamEvent 'update' '校验程序包' 0 4
    $zip = [IO.File]::Open($zipPath, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read)
    $stage = $null
    $backup = $null
    $moved = New-Object System.Collections.Generic.List[string]
    try {
        if ($zip.Length -gt 2GB -or (Get-FileHash -InputStream $zip -Algorithm SHA256).Hash -ine $sourceSha) {
            throw 'The program package on the share does not match the pinned SHA-256. Nothing was changed.'
        }
        $zip.Position = 0
        $stage = (New-Item -ItemType Directory -Path (Join-Path $LocalRoot ('.u' + [Guid]::NewGuid().ToString('N').Substring(0, 8)))).FullName
        Write-TeamEvent 'update' '解压新版本' 1 4
        Expand-PinnedSource $zip $stage
        $staged = Join-Path $stage 'RGBMoCap'
        # The runtimes were built for these four files; a change needs a reinstall.
        foreach ($rel in 'installer/runtime-lock.json', 'mocap/runtime_registry.py', 'installer/git-support-lock.json', 'installer/external-assets.json') {
            $old = Join-Path $app $rel
            $new = Join-Path $staged $rel
            if (!(Test-Path -LiteralPath $old) -or (Get-FileHash -LiteralPath $old).Hash -cne (Get-FileHash -LiteralPath $new).Hash) {
                throw "This release changes the runtime ($rel). Keep using the installed version, or reinstall it from the launcher."
            }
        }
        Write-TeamEvent 'update' '替换程序文件' 2 4
        $backup = Join-Path $LocalRoot ('.b' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
        # Directory.Move only moves folders; single files need File.Move.
        $move = {
            param([string]$From, [string]$To)
            if ([IO.Directory]::Exists($From)) { [IO.Directory]::Move($From, $To) } else { [IO.File]::Move($From, $To) }
        }
        $script:moveEntry = $move
        $null = [IO.Directory]::CreateDirectory($backup)
        foreach ($entry in [IO.Directory]::GetFileSystemEntries($staged)) {
            $name = [IO.Path]::GetFileName($entry)
            if ($name -like '.rgbmocap-team*') { continue }
            $current = Join-Path $app $name
            if ([IO.Directory]::Exists($current) -or [IO.File]::Exists($current)) {
                $null = Get-PlainItem $current ([IO.Directory]::Exists($current))
                & $move $current (Join-Path $backup $name)
            }
            $moved.Add($name)
            & $move $entry $current
        }
        # Write-State never overwrites; move the old records aside first. They
        # are restored with everything else if writing the new ones fails.
        foreach ($pair in @(@($ready, 'ready'), @((Join-Path $app $ownerName), 'owner'), @($approval, 'network-approved'))) {
            $name = [IO.Path]::GetFileName($pair[0])
            [IO.File]::Move($pair[0], (Join-Path $backup $name))
            $moved.Add($name)
            Write-State $pair[0] $pair[1]
        }
        Write-TeamEvent 'update' '完成' 4 4
        Write-Host "Updated the program files to $revision."
    } catch {
        # Put back what was replaced, newest first, and keep the old version usable.
        for ($index = $moved.Count - 1; $index -ge 0; $index--) {
            $name = $moved[$index]
            $current = Join-Path $app $name
            $saved = if ($backup) { Join-Path $backup $name } else { '' }
            try {
                if ([IO.Directory]::Exists($current)) { [IO.Directory]::Delete($current, $true) }
                elseif ([IO.File]::Exists($current)) { [IO.File]::Delete($current) }
                if ($saved -and ([IO.Directory]::Exists($saved) -or [IO.File]::Exists($saved))) { & $script:moveEntry $saved $current }
            } catch { Write-Warning ('Could not restore ' + $name + ': ' + $_.Exception.Message) }
        }
        throw
    } finally {
        $zip.Dispose()
        foreach ($folder in @($stage, $backup)) {
            if ($folder -and [IO.Directory]::Exists($folder)) {
                try { [IO.Directory]::Delete($folder, $true) } catch { Write-Warning ('Leftover folder: ' + $folder) }
            }
        }
    }
}

function Use-PrebuiltRuntime([string]$Desktop, [string]$AppRoot) {
    # A verified package of runtime/ + runtime_gui/ built from an approved
    # install. Extracting and verifying replaces downloading and pip-installing.
    # The package only carries files the installer's own verifier checks, and
    # the member's app source tree is left untouched.
    $zipPath = [IO.Path]::Combine($Desktop, 'payload', 'body-runtime.zip')
    $source = Get-PlainItem $zipPath $false -Optional
    if (!$source) { return $false }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    Write-TeamEvent 'install' '读取预构建运行时' 0 4
    $work = Join-Path $AppRoot ('.setup/runtime-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
    $null = [IO.Directory]::CreateDirectory($work)
    try {
        $archive = [IO.Compression.ZipFile]::OpenRead($source.FullName)
        try {
            if ($archive.Entries.Count -gt 60000) { throw 'Prebuilt runtime package has too many entries.' }
            Write-TeamEvent 'install' ('解压预构建运行时（{0:N2} GB）' -f ($source.Length / 1GB)) 1 4
            $prefix = 'RGBMoCap/'
            foreach ($entry in $archive.Entries) {
                $name = $entry.FullName
                if (!$name.StartsWith($prefix, [StringComparison]::Ordinal)) { throw 'Unexpected entry in the runtime package.' }
                $relative = $name.Substring($prefix.Length)
                if (!$relative) { continue }
                foreach ($part in $relative.Split('/')) {
                    if (!$part -or $part -match '[\\<>:"|?*\x00-\x1f]|[. ]$') { throw 'Unsafe path in the runtime package.' }
                }
                if ($relative -match '^(runtime|runtime_gui|SETUP_RECEIPT\.json|installer/runtime-lock\.json|installer/git-support-lock\.json|installer/external-assets\.json|mocap/runtime_registry\.py|\.setup/runtime-verification|\.setup/git-runtime-state\.json)(/|$)') {
                    $target = [IO.Path]::GetFullPath((Join-Path $work $relative))
                    if (!(Test-Inside $target $work)) { throw 'Runtime package path escapes its folder.' }
                    $null = [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target))
                    [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $target, $false)
                }
            }
        } finally { $archive.Dispose() }
        # The app's startup check compares these four files with its state file.
        $state = Get-Content -LiteralPath (Join-Path $work '.setup/git-runtime-state.json') -Raw -Encoding UTF8 | ConvertFrom-Json
        foreach ($pair in @(@('lock_sha256', 'installer/runtime-lock.json'), @('registry_sha256', 'mocap/runtime_registry.py'),
                            @('support_sha256', 'installer/git-support-lock.json'), @('assets_sha256', 'installer/external-assets.json'))) {
            $file = Join-Path $AppRoot $pair[1]
            if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -cne ([string]$state.($pair[0])).ToUpperInvariant()) {
                Write-Host 'The app sources on the share do not match this runtime package; using the installer.'
                return $false
            }
        }
        Write-TeamEvent 'install' '校验预构建运行时' 3 4
        foreach ($name in 'runtime', 'runtime_gui') {
            $staged = Join-Path $work $name
            $live = Join-Path $AppRoot $name
            if (Get-PlainItem $live $true -Optional) { throw "An existing runtime was preserved: $live" }
            [IO.Directory]::Move($staged, $live)
        }
        Copy-Item -LiteralPath (Join-Path $work 'SETUP_RECEIPT.json') -Destination (Join-Path $AppRoot 'SETUP_RECEIPT.json')
        $verify = Join-Path $work '.setup/runtime-verification'
        if (Test-Path -LiteralPath $verify) {
            $null = [IO.Directory]::CreateDirectory((Join-Path $AppRoot '.setup'))
            [IO.Directory]::Move($verify, (Join-Path $AppRoot '.setup/runtime-verification'))
        }
        $stateLive = Join-Path $AppRoot '.setup/git-runtime-state.json'
        if (!(Test-Path -LiteralPath $stateLive)) {
            Copy-Item -LiteralPath (Join-Path $work '.setup/git-runtime-state.json') -Destination $stateLive
        }
        Write-TeamEvent 'install' '预构建运行时已就位' 4 4
        Write-Host 'Used the prebuilt team runtime; no packages were installed.'
        return $true
    } finally {
        if ([IO.Directory]::Exists($work)) {
            try { [IO.Directory]::Delete($work, $true) } catch { Write-Warning ('Leftover folder: ' + $work) }
        }
    }
}

function Install-SupportComponents([string]$Desktop) {
    # Blender (Maya-compatible FBX), FFmpeg/ffprobe and the motion-correction
    # module, from the exact pinned archives. Taken from the team share when it
    # carries them, downloaded otherwise. Never replaces a present component.
    $tool = Join-Path $app 'tools/team_support.py'
    $null = Get-PlainItem $tool $false
    $sources = @(
        [IO.Path]::Combine($Desktop, 'payload', 'support-cache'),
        [IO.Path]::Combine($Desktop, 'GEM-X-试用', 'gemx-payload', 'runtime-cache', 'support')
    ) | Where-Object { Test-Path -LiteralPath $_ }
    $arguments = '-I -X utf8 -B "' + $tool + '" "' + $app + '"'
    foreach ($source in $sources) { $arguments += ' "' + $source + '"' }
    $run = Invoke-AppProcess $python $arguments -Capture
    foreach ($line in ($run.Out -split "`r?`n")) {
        if ($line.StartsWith('@@TEAM@@')) {
            try {
                $event = $line.Substring(8) | ConvertFrom-Json
                Write-TeamEvent 'support' ([string]$event.message) ([long]$event.current) ([long]$event.total)
            } catch { }
        } elseif ($line.Trim()) { Write-Host $line }
    }
    if ($run.Code -ne 0) { throw "Blender and video tools did not install (exit $($run.Code))." }
}

function Invoke-AppProcess([string]$Executable, [string]$Arguments, [switch]$Capture, [string]$TempDir) {
    $start = [Diagnostics.ProcessStartInfo]::new($Executable, $Arguments)
    $start.WorkingDirectory = $app
    $start.UseShellExecute = $false
    $start.RedirectStandardOutput = $Capture.IsPresent
    if ($Capture) { $start.StandardOutputEncoding = [Text.Encoding]::UTF8 }
    $start.EnvironmentVariables.Remove('ERRORLEVEL')
    if ($TempDir) {
        $start.EnvironmentVariables['TEMP'] = $TempDir
        $start.EnvironmentVariables['TMP'] = $TempDir
    }
    $process = [Diagnostics.Process]::Start($start)
    try {
        $output = if ($Capture) { $process.StandardOutput.ReadToEnd() }
        $process.WaitForExit()
        return @{Code=$process.ExitCode; Out=$output}
    } finally { $process.Dispose() }
}

function Invoke-AppBatch([string]$Name, [string]$Arguments, [string]$TempDir) {
    $null = Get-PlainItem (Join-Path $app $Name) $false
    # Fixed tokens, local working directory, and no CALL or interpolated shell paths.
    return (Invoke-AppProcess (Join-Path $env:SystemRoot 'System32/cmd.exe') "/d /c .\$Name $Arguments" -TempDir $TempDir).Code
}

function Test-RuntimeReady {
    $null = Get-PlainItem (Join-Path $app 'runtime') $true -Optional
    $null = Get-PlainItem (Join-Path $app '.setup') $true -Optional
    foreach ($file in @('git-sync.pending', 'git-promotion.json')) {
        if (Get-PlainItem (Join-Path $app ".setup/$file") $false -Optional) { return $false }
    }
    $receipt = Get-PlainItem (Join-Path $app 'SETUP_RECEIPT.json') $false -Optional
    $complete = [bool]((Get-PlainItem $python $false -Optional) -and
        (Get-PlainItem (Join-Path $app '.setup/git-runtime-state.json') $false -Optional) -and $receipt)
    if ($complete -and $BodyEdition) {
        $state = Get-Content -LiteralPath $receipt.FullName -Raw -Encoding UTF8 | ConvertFrom-Json
        return ($state.profile -ceq 'gvhmr-body')
    }
    return $complete
}

$modelBytes = @{yolo = 136867539; gvhmr = 163508011; hmr2 = 2709494041; vitpose = 2549075546}

function Invoke-ModelDownload([string]$Key, [int]$Step, [int]$Total, [long]$DoneBytes, [long]$AllBytes) {
    # Same command as Invoke-ModelCli, but stderr is read line by line so each
    # byte-progress event from the downloader reaches the launcher as it happens.
    $null = Get-PlainItem (Join-Path $app 'cli_boot.py') $false
    $start = [Diagnostics.ProcessStartInfo]::new($python, "-I -X utf8 -u -B cli_boot.py models download $Key --json")
    $start.WorkingDirectory = $app
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    $start.StandardOutputEncoding = [Text.Encoding]::UTF8
    $start.StandardErrorEncoding = [Text.Encoding]::UTF8
    $start.EnvironmentVariables.Remove('ERRORLEVEL')
    $start.EnvironmentVariables['RGB_MOCAP_PROGRESS_EVENTS'] = '1'
    $process = [Diagnostics.Process]::Start($start)
    try {
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $label = $Key.ToUpperInvariant()
        $last = [DateTime]::MinValue
        while ($null -ne ($line = $process.StandardError.ReadLine())) {
            if (!$line.StartsWith('@@MOCAP@@')) { if ($line.Trim()) { Write-Host $line }; continue }
            try { $event = $line.Substring(9) | ConvertFrom-Json } catch { continue }
            $current = [long]$event.current
            $size = [long]$event.total
            if ($size -le 0) { $size = [long]$modelBytes[$Key] }
            if ($size -le 0) { continue }
            $now = [DateTime]::UtcNow
            if (($now - $last).TotalMilliseconds -lt 400 -and $current -lt $size) { continue }
            $last = $now
            $amount = if ($size -ge 1GB) { '{0:N2} / {1:N2} GB' -f ($current / 1GB), ($size / 1GB) }
                      else { '{0:N0} / {1:N0} MB' -f ($current / 1MB), ($size / 1MB) }
            $message = '下载模型 {0}（{1}/{2}）· {3}' -f $label, $Step, $Total, $amount
            Write-TeamEvent 'models' $message ($DoneBytes + [math]::Min($current, $size)) $AllBytes
        }
        $process.WaitForExit()
        $output = $stdout.Result
        $exit = $process.ExitCode
    } finally { $process.Dispose() }
    try { $result = $output | ConvertFrom-Json } catch { $result = $null }
    if ($exit -ne 0 -or $result.schema_version -ne 1 -or !$result.ok) {
        $detail = if ($result.error) { $result.error } else { "invalid result (exit $exit)" }
        throw "Model CLI failed: $detail"
    }
    return $result
}

function Invoke-ModelCli([string]$Arguments) {
    $null = Get-PlainItem (Join-Path $app 'cli_boot.py') $false
    $run = Invoke-AppProcess $python "-I -X utf8 -u -B cli_boot.py models $Arguments --json" -Capture
    try { $result = $run.Out | ConvertFrom-Json } catch { $result = $null }
    if ($run.Code -ne 0 -or $result.schema_version -isnot [int] -or $result.schema_version -ne 1 -or
        $result.ok -isnot [bool] -or !$result.ok) {
        $detail = if ($result.error) { $result.error } else { "invalid result (exit $($run.Code))" }
        throw "Model CLI failed: $detail"
    }
    return $result
}

function Get-MissingModels {
    $status = Invoke-ModelCli 'list --workflow gvhmr'
    foreach ($key in $models.Keys) {
        $rows = @($status.models | Where-Object { $_.key -ceq $key })
        if ($rows.Count -ne 1 -or $rows[0].ready -isnot [bool] -or
            $rows[0].automatically_downloadable -isnot [bool] -or $rows[0].automatically_downloadable -ne ($key -cne 'smplx')) {
            throw "Unexpected model status for $key. Ask the maintainer to check this release."
        }
        if (!$rows[0].ready) { $key }
    }
}

function Find-BodyInput {
    # The member's own file, if it has been placed already. Never prompts.
    $inputRoots = @($LocalRoot, $offlineRoot)
    if ($BodyEdition) { $inputRoots += $legacyOnlineRoot }
    foreach ($root in $inputRoots) {
        $folder = Join-Path $root 'model-inputs'
        Confirm-DirectoryPath $folder
        $item = Get-PlainItem (Join-Path $folder $bodyName) $false -Optional
        if ($item) { return $item.FullName }
    }
    return $null
}

function Find-AuthorizedBody {
    $inputRoots = @($LocalRoot, $offlineRoot)
    if ($BodyEdition) { $inputRoots += $legacyOnlineRoot }
    foreach ($root in $inputRoots) {
        $folder = Join-Path $root 'model-inputs'
        Confirm-DirectoryPath $folder
        $item = Get-PlainItem (Join-Path $folder $bodyName) $false -Optional
        if ($item) { return $item.FullName }
    }
    Write-Host "Obtain your own authorized neutral SMPL-X v1.1 NPZ from $bodySite"
    if (!$PrepareOnly -and ![Console]::IsInputRedirected -and [Environment]::UserInteractive -and
        [Threading.Thread]::CurrentThread.GetApartmentState() -eq 'STA') {
        Write-Host "Select your authorized $bodyName in the file picker; no browser or sign-in will be opened."
        Add-Type -AssemblyName System.Windows.Forms
        $dialog = [Windows.Forms.OpenFileDialog]::new()
        try {
            $dialog.Title = "Select your authorized $bodyName"
            $dialog.Filter = "$bodyName|$bodyName"
            $dialog.CheckFileExists = $true
            $dialog.RestoreDirectory = $true
            if ($dialog.ShowDialog() -eq [Windows.Forms.DialogResult]::OK) {
                $path = $dialog.FileName
                if ([IO.Path]::GetFileName($path) -ine $bodyName) { throw "Select the extracted $bodyName from $bodySite" }
                $picked = (Get-PlainItem $path $false).FullName
                Confirm-BodyInput $picked
                return (Save-BodyInput $picked)
            }
        } finally { $dialog.Dispose() }
    }
    throw "SMPL-X was not imported. Put your authorized file at $LocalRoot\model-inputs\$bodyName and retry. Official download: $bodySite"
}

function Save-BodyInput([string]$Path) {
    # Keep the member's own file next to this install so a resumed setup reuses
    # it. A local copy for this user only; nothing is published or shared.
    $folder = Join-Path $LocalRoot 'model-inputs'
    Confirm-DirectoryPath $folder
    $target = Join-Path $folder $bodyName
    if (Get-PlainItem $target $false -Optional) { return $target }
    $null = [IO.Directory]::CreateDirectory($folder)
    $temporary = Join-Path $folder ('.smplx-' + [Guid]::NewGuid().ToString('N') + '.tmp')
    try {
        [IO.File]::Copy($Path, $temporary, $false)
        [IO.File]::Move($temporary, $target)
    } catch {
        Write-Warning ('Could not keep a copy of the selected SMPL-X; a retry will ask again: ' + $_.Exception.Message)
        return $Path
    } finally {
        if ([IO.File]::Exists($temporary)) { [IO.File]::Delete($temporary) }
    }
    Write-Host "Saved your SMPL-X selection for this install: $target"
    return $target
}

function Confirm-BodyInput([string]$Path) {
    # Quick format check before a multi-GiB install, not a license check or a
    # replacement for the model importer's validation. Never extract or load arrays.
    Confirm-DirectoryPath ([IO.Path]::GetDirectoryName($Path))
    $item = Get-PlainItem $Path $false
    if ($item.Name -ine $bodyName -or $item.Length -lt 1000000 -or $item.Length -gt 512MB) {
        throw "Select the extracted neutral $bodyName (v1.1) from $bodySite. No new download was started."
    }
    Add-Type -AssemblyName System.IO.Compression
    $inputFile = [IO.File]::Open($item.FullName, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read)
    try {
        try {
            $archive = [IO.Compression.ZipArchive]::new($inputFile, [IO.Compression.ZipArchiveMode]::Read, $true)
            try {
                foreach ($key in @('v_template', 'shapedirs', 'posedirs', 'kintree_table')) {
                    $entry = $archive.GetEntry($key + '.npy')
                    if (!$entry -or !$entry.Length) { throw "Missing array: $key" }
                }
            } finally { $archive.Dispose() }
        } catch {
            throw "The file is not in the expected neutral SMPL-X NPZ format: $Path. No new download was started."
        }
    } finally { $inputFile.Dispose() }
}

function Resolve-BodyImport {
    $record = Read-State $bodyJournal 'smplx-import-pending'
    if (!$record) { return }
    if ($record.input_sha256 -cnotmatch '\A[0-9A-F]{64}\z') { throw "Invalid SMPL-X import record: $bodyJournal" }
    $file = Get-PlainItem $bodyTarget $false -Optional
    if ($file -and (Get-FileHash -LiteralPath $bodyTarget -Algorithm SHA256).Hash -cne $record.input_sha256) {
        throw "SMPL-X import was interrupted or the file changed. Move it aside yourself, then retry: $bodyTarget"
    }
    [IO.File]::Delete($bodyJournal)
}

$lock = $null
try {
    if ($env:LOCALAPPDATA -notmatch '^[a-z]:[\\/]') { throw 'LOCALAPPDATA must be an absolute local path.' }
    $offlineRoot = [IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA 'RGBMoCapTeam'))
    $gemxRoot = [IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA 'RGBMoCapTeamGEMX'))
    $legacyOnlineRoot = [IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA 'RGBMoCapTeamOnlineGVHMR'))
    $bodyOnlineRoot = [IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA 'RGBMoCapTeamGVHMRBody'))
    if (!$LocalRoot) { $LocalRoot = if ($BodyEdition) { $bodyOnlineRoot } else { $legacyOnlineRoot } }
    if ($LocalRoot -notmatch '^[a-z]:[\\/]' -or $LocalRoot -match '^W:|["*?]|~[0-9]+(?:\.|[\\/]|$)') {
        throw 'LocalRoot must be a dedicated absolute path on a local fixed disk (not W: or a short alias).'
    }
    $LocalRoot = [IO.Path]::GetFullPath($LocalRoot).TrimEnd('\')
    $disk = [IO.Path]::GetPathRoot($LocalRoot + '\')
    if ($LocalRoot + '\' -eq $disk -or [IO.DriveInfo]::new($disk).DriveType -ne [IO.DriveType]::Fixed) {
        throw 'LocalRoot must be a dedicated folder on a local fixed disk, not the disk root or a share.'
    }
    $otherEdition = if ($BodyEdition) { $legacyOnlineRoot } else { $bodyOnlineRoot }
    foreach ($protected in @($offlineRoot, $gemxRoot, $PSScriptRoot, $otherEdition)) {
        if ((Test-Inside $LocalRoot $protected) -or (Test-Inside $protected $LocalRoot)) {
            throw "Use a separate online app root; LocalRoot overlaps $protected"
        }
    }
    Confirm-DirectoryPath $LocalRoot
    for ($folder = $LocalRoot; $folder -and $folder -ne $disk; $folder = [IO.Path]::GetDirectoryName($folder)) {
        if ([IO.File]::Exists([IO.Path]::Combine($folder, 'RGBMoCap.cmd'))) {
            throw "LocalRoot is inside an existing RGB MoCap app: $folder"
        }
    }
    $operatorSid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $null = [IO.Directory]::CreateDirectory($LocalRoot)
    $lockPath = Join-Path $LocalRoot '.team-gvhmr-online.lock'
    $null = Get-PlainItem $lockPath $false -Optional
    try { $lock = [IO.File]::Open($lockPath, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None) }
    catch [IO.IOException] { throw 'Another Team GVHMR Online instance may be running, or the local lock cannot be opened.' }

    $app = Join-Path $LocalRoot 'app'
    Write-TeamEvent 'check' '检查本机与共享盘' 0 0
    $ownerName = '.rgbmocap-team-gvhmr-online-owner.json'
    $approvalName = '.rgbmocap-team-gvhmr-online-approved.json'
    $approval = Join-Path $app $approvalName
    $ready = Join-Path $app '.rgbmocap-team-gvhmr-online-ready.json'
    $python = Join-Path $app 'runtime/python.exe'
    $preflightBody = $null
    if ($RefreshSource) {
        if (!(Get-PlainItem $app $true -Optional)) { throw 'Nothing is installed here to update.' }
        if (!(Read-State (Join-Path $app $ownerName) 'owner' -AllowOlder)) {
            throw "Not a Team GVHMR Online-managed app: $app. Existing files were preserved."
        }
        Write-TeamEvent 'update' '检查已安装版本' 0 4
        Update-PinnedSource
        Install-SupportComponents (Get-TeamDesktopRoot)
        exit 0
    }
    if (!(Get-PlainItem $app $true -Optional)) {
        if ($BodyEdition) {
            # SMPL-X is the member's own download and often comes later; check
            # it now only if it is already in place, so a bad file fails early.
            $preflightBody = Find-BodyInput
            if ($preflightBody) { Confirm-BodyInput $preflightBody }
        }
        Confirm-OnlineSetup
        Install-PinnedSource
    }
    $ownerRecord = Read-State (Join-Path $app $ownerName) 'owner' -AllowOlder
    if (!$ownerRecord) {
        throw "Not a Team GVHMR Online-managed app: $app. Existing files were preserved."
    }
    $approved = Read-State $approval 'network-approved' -AllowOlder
    if (Read-State $ready 'ready' -AllowOlder) {
        if (!$approved -or !(Test-RuntimeReady)) {
            throw "The prepared app has incomplete local state: $app. Ask the maintainer; no repair downloads were attempted."
        }
    } else {
        if (!$approved) {
            Confirm-OnlineSetup
            Write-State $approval 'network-approved'
        }
        $bodyJournal = Join-Path $app '.rgbmocap-team-gvhmr-online-smplx-pending.json'
        $bodyTarget = Join-Path $app ('models/' + $models['smplx'])
        foreach ($key in $models.Keys) {
            $target = Join-Path $app ('models/' + $models[$key])
            Confirm-DirectoryPath ([IO.Path]::GetDirectoryName($target))
            foreach ($path in @($target, ($target + '.receipt.json'), ($target + '.part'))) {
                $null = Get-PlainItem $path $false -Optional
            }
        }
        Resolve-BodyImport
        if (!(Test-RuntimeReady)) {
            if ($BodyEdition -and !$preflightBody) {
                if (Get-PlainItem $bodyTarget $false -Optional) {
                    Confirm-BodyInput $bodyTarget
                } else {
                    $preflightBody = Find-BodyInput
                    if ($preflightBody) { Confirm-BodyInput $preflightBody }
                }
            }
            $tempDir = Join-Path $LocalRoot 'tmp'
            $null = Get-PlainItem $tempDir $true -Optional
            $null = [IO.Directory]::CreateDirectory($tempDir)
            $desktop = Get-TeamDesktopRoot
            $prebuilt = $BodyEdition -and (Use-PrebuiltRuntime $desktop $app)
            if (!$prebuilt) {
                Write-Host 'No usable prebuilt runtime; using the official installer (downloads and may install Blender).'
                Use-SharedSupportCache $desktop $app
                if ($BodyEdition) { Use-SharedBodyTorchWheel $desktop $app }
                $installArgs = if ($BodyEdition) { '--verify-all --profile gvhmr-body' } else { '--verify-all' }
                $edition = if ($BodyEdition) { 'GVHMR body' } else { 'original base' }
                Write-Host "Installing the $edition runtime online (not downloading any body model)..."
                Write-TeamEvent 'install' '下载并安装运行环境（官方安装器）' 0 0
                $code = Invoke-AppBatch 'install.cmd' $installArgs $tempDir
            } else {
                $code = 0
            }
            if ($code -ne 0 -or !(Test-RuntimeReady)) {
                throw "install.cmd did not complete (exit $code). Check $app\.setup\logs and rerun the Team launcher."
            }
        }
        # A prebuilt runtime carries no Blender or FFmpeg; an older prebuilt
        # install may also lack them. Both are needed to send motion to Maya.
        Install-SupportComponents (Get-TeamDesktopRoot)
        $defaultTool = 'tools/prime_offline_body.py'
        $null = Get-PlainItem (Join-Path $app $defaultTool) $false
        $config = Join-Path $app 'config'
        $null = Get-PlainItem $config $true -Optional
        if (!(Get-PlainItem (Join-Path $config 'local.json') $false -Optional)) {
            $code = (Invoke-AppProcess $python "-I -X utf8 -B $defaultTool").Code
            if ($code -ne 0) { throw "Could not initialize GVHMR body defaults (exit $code)." }
        }

        $missing = @(Get-MissingModels)
        $bodyPending = $false
        if ($missing -ccontains 'smplx') {
            # The four public models come first; SMPL-X is imported last, and
            # only when the member has placed their own file.
            $missing = @($missing | Where-Object { $_ -cne 'smplx' })
            if ($preflightBody -or ($preflightBody = Find-BodyInput)) {
                Confirm-BodyInput $preflightBody
                $missing += 'smplx'
            } else {
                $bodyPending = $true
            }
        }
        foreach ($key in $missing) {
            $target = Join-Path $app ('models/' + $models[$key])
            if ((Get-PlainItem $target $false -Optional) -or (Get-PlainItem ($target + '.receipt.json') $false -Optional)) {
                throw "Existing model or receipt was preserved: $target. Verify it in Model Manager or move it aside yourself and retry."
            }
        }
        $total = [math]::Max(1, $missing.Count)
        $step = 0
        $allBytes = [long]0
        foreach ($key in $missing) { $allBytes += [long]$(if ($modelBytes[$key]) { $modelBytes[$key] } else { 1MB }) }
        $doneBytes = [long]0
        foreach ($key in $missing) {
            $step++
            if ($key -ceq 'smplx') {
                $file = if ($preflightBody) { $preflightBody } else { Find-BodyInput }
                if (!$file) { throw "SMPL-X is not in $LocalRoot\model-inputs." }
                if ($BodyEdition) { Confirm-BodyInput $file }
                # The pinned CLI copies SMPL-X directly to its final name. Detect an
                # interrupted copy rather than treating a large partial file as ready.
                Write-State $bodyJournal 'smplx-import-pending' (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash
                Write-Host 'Importing your authorized SMPL-X file locally...'
                Write-TeamEvent 'models' ('导入本人获准的 SMPL-X（{0}/{1}）' -f $step, $total) $doneBytes $allBytes
                $result = Invoke-ModelCli ('import smplx "{0}"' -f $file)
                if ($result.key -cne $key -or !(Get-PlainItem $bodyTarget $false -Optional)) { throw 'SMPL-X import was not confirmed.' }
                Resolve-BodyImport
                $doneBytes += 1MB
            } else {
                Write-Host "Downloading public GVHMR model: $key"
                Write-TeamEvent 'models' ('下载模型 {0}（{1}/{2}）' -f $key.ToUpperInvariant(), $step, $total) $doneBytes $allBytes
                $result = Invoke-ModelDownload $key $step $total $doneBytes $allBytes
                if ($result.key -cne $key) { throw "Download was not confirmed: $key" }
                $doneBytes += [long]$(if ($modelBytes[$key]) { $modelBytes[$key] } else { 1MB })
            }
        }
        if ($bodyPending) {
            # Everything else is installed. Not marked ready: the launcher shows
            # the SMPL-X step and resumes from here once the file is placed.
            Write-TeamEvent 'needs-smplx' '运行环境和 4 个公开模型已装好，只差 SMPL-X' 1 1
            Write-Host "Everything except SMPL-X is installed. Place your own $bodyName in $LocalRoot\model-inputs and continue."
            exit 3
        }
        if ($missing.Count -and @(Get-MissingModels).Count) { throw 'Not all five GVHMR body inputs are ready. Rerun the Team launcher.' }
        # Record the version these files came from. A resumed older install then
        # still reads as older, so the launcher offers the in-place update.
        & { $revision = $ownerRecord.revision; $sourceSha = $ownerRecord.source_sha256; Write-State $ready 'ready' }
        Write-TeamEvent 'ready' '安装完成' $total $total
    }
    if ($PrepareOnly) { Write-Host "Team GVHMR Online is ready: $app"; exit 0 }
    Write-Host "Launching Team GVHMR Online: $app"
    exit (Invoke-AppBatch 'RGBMoCap.cmd')
} catch {
    Write-Host ('Team GVHMR Online: ' + $_.Exception.Message) -ForegroundColor Red
    exit 1
} finally {
    if ($lock) { $lock.Dispose() }
}
