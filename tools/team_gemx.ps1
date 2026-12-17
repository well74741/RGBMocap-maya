#requires -Version 5.1
[CmdletBinding()]
param([string]$DistributionRoot, [string]$LocalRoot, [switch]$PrepareOnly, [string]$ConsentRecord, [string]$EventLog,
      [switch]$RefreshSource)
$ErrorActionPreference = 'Stop'
$script:entryPath = $PSCommandPath
if ([Console]::IsOutputRedirected) { try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { } }

function Write-TeamEvent([string]$Phase, [string]$Message = '', [long]$Current = 0, [long]$Total = 0) {
    # One line per step for the launcher window; a console run stays unchanged.
    if (!$EventLog) { return }
    $line = ConvertTo-Json -Compress -InputObject @{phase=$Phase; message=$Message; current=$Current; total=$Total}
    [IO.File]::AppendAllText($EventLog, $line + "`n", (New-Object Text.UTF8Encoding($false)))
}

# Release engineering: embed the independently approved SHA-256 in this trusted
# launcher before distribution. Do not calculate the pin from a member's ZIP or
# trust a checksum file next to it. Empty is intentionally not a release.
$approvedSourceSha256 = ''
# A team cache release pins the unmodified notices alongside the assets it serves.
$approvedModelNotices = @{}
# Same discipline for the private CPython archives served by the team cache.
$approvedPythonBuilds = @{}
# A pre-built engine archive served by the team cache, verified on the member PC.
$approvedEngine = @{}
# $desktop is the share's RGBMoCap-Desktop folder (payload/, GEM-X-*);
# $distribution is that folder's GEM-X payload folder (gemx-payload/).
$script:desktop = if ($DistributionRoot) { [IO.Path]::GetFullPath($DistributionRoot).TrimEnd('\') } else { Split-Path -Parent (Split-Path -Parent $PSScriptRoot) }
if ([IO.Path]::GetFileName($script:desktop) -ine 'RGBMoCap-Desktop') { $script:desktop += '\RGBMoCap-Desktop' }
$gemxDirs = @(Get-ChildItem -LiteralPath $script:desktop -Directory -Filter 'GEM-X-*' -ErrorAction SilentlyContinue | Select-Object -First 1)
$distribution = if ($gemxDirs.Count) { $gemxDirs[0].FullName } elseif (!$DistributionRoot) { Split-Path -Parent $PSScriptRoot } else { '' }
$desktop = $script:desktop

# Exact public GEM-X allowlist. The official workflow listing can include RIFE.
$models = [ordered]@{
    gemx_pose = 'gemx/body_s240000.ckpt'
    gemx_observations = 'gemx/vitpose.pth'
    gemx_motion = 'gemx/motion_native77_e774_s292175.ckpt'
    gemx_stats = 'gemx/motion_stats_raw.npz'
    gemx_soma_neutral = 'gemx/SOMA_neutral.npz'
    gemx_soma_rig = 'gemx/SOMA_template_rig.usda'
    gemx_soma_transforms = 'gemx/SOMA_procedural_transforms.json'
    gemx_soma_correctives = 'gemx/correctives_model.pt'
    gemx_detector = 'gemx/yolox_humanart.onnx'
}
$requiredSource = @('install.cmd', 'RGBMoCap.cmd', 'Setup_GEMX.cmd', 'launch_source.py', 'cli_boot.py',
    'tools/git_bootstrap.ps1', 'tools/git_managed_install.py', 'tools/setup_gemx.py', 'tools/source_launch.py',
    'installer/runtime-lock.json', 'installer/gemx-runtime-lock.json', 'installer/gemx-models.json',
    'installer/verify_gemx.py', 'mocap/gemx_runtime.py', 'mocap/cli_tools.py')

# Adapted from team_desktop.ps1. Do not load that script: it has a separate entry point and state.
function Get-PlainItem([string]$Path, [bool]$Directory, [switch]$Optional) {
    try { $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop }
    catch [System.Management.Automation.ItemNotFoundException] {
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

function Write-NewJson([string]$Path, $Value) {
    $temp = "$Path.$([Guid]::NewGuid().ToString('N').Substring(0, 8)).tmp"
    $file = [IO.File]::Open($temp, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
    try {
        try {
            $bytes = [Text.Encoding]::UTF8.GetBytes((ConvertTo-Json -InputObject $Value -Compress))
            $file.Write($bytes, 0, $bytes.Length)
            $file.Flush($true)
        } finally { $file.Dispose() }
        [IO.File]::Move($temp, $Path) # Never replace another file.
    } finally { [IO.File]::Delete($temp) }
}

function Test-Stamp([string]$Path, [string]$Kind, [switch]$AnyRelease) {
    # -AnyRelease accepts a record from an earlier approved program package;
    # only the in-place program update uses it.
    $item = Get-PlainItem $Path $false -Optional
    if (!$item) { return $false }
    if ($item.Length -gt 4096) { throw "Invalid Team GEM-X record: $Path" }
    $record = Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($record.schema -isnot [int] -or $record.schema -ne 1 -or $record.kind -cne $Kind -or
        $record.operator_sid -cne $operatorSid -or [string]$record.source_sha256 -cnotmatch '\A[0-9a-f]{64}\z' -or
        (!$AnyRelease -and $record.source_sha256 -ine $approvedSourceSha256)) {
        throw "Team GEM-X record does not match this operator and approved release: $Path. Existing app and data were preserved."
    }
    return $true
}

function Write-Stamp([string]$Path, [string]$Kind) {
    Write-NewJson $Path @{schema=1; kind=$Kind; operator_sid=$operatorSid; source_sha256=$approvedSourceSha256.ToLowerInvariant()}
}

function Expand-ApprovedSource([IO.Stream]$InputFile, [string]$Stage) {
    Add-Type -AssemblyName System.IO.Compression
    $archive = [IO.Compression.ZipArchive]::new($InputFile, [IO.Compression.ZipArchiveMode]::Read, $true)
    try {
        if ($archive.Entries.Count -gt 20000) { throw 'source.zip contains too many entries.' }
        $seen = [Collections.Generic.Dictionary[string,object]]::new([StringComparer]::OrdinalIgnoreCase)
        $total = 0L
        $buffer = New-Object byte[] 65536
        foreach ($entry in $archive.Entries) {
            $raw = $entry.FullName
            $dir = $raw.EndsWith('/')
            $name = if ($dir) { $raw.Substring(0, $raw.Length - 1) } else { $raw }
            if (($name -cne 'RGBMoCap' -or !$dir) -and !$name.StartsWith('RGBMoCap/', [StringComparison]::Ordinal)) {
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
                $mode -ne $(if ($dir) { 0x4000 } else { 0x8000 }))) { throw 'Unexpected link or special entry in source.zip.' }
            $total += $entry.Length
            if (($dir -and $entry.Length -ne 0) -or $total -gt 2GB) { throw 'Invalid or oversized source.zip.' }

            $parent = $name
            $explicit = $true
            while ($parent) {
                $isDir = $dir -or !$explicit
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
            if (!$target.StartsWith($Stage + '\', [StringComparison]::OrdinalIgnoreCase)) { throw 'Source path escapes staging.' }
            if ($target.Length -ge 260 -or [IO.Path]::GetDirectoryName($target).Length -ge 248) {
                throw 'The local source staging path is too long. Ask the maintainer for help; no Windows settings were changed.'
            }
            if ($dir) { $null = [IO.Directory]::CreateDirectory($target); continue }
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
        foreach ($relative in $requiredSource) {
            $name = 'RGBMoCap/' + $relative
            if (!$seen.ContainsKey($name) -or $seen[$name].Directory -or $seen[$name].Name -cne $name) {
                throw "source.zip is missing $name."
            }
        }
    } finally { $archive.Dispose() }
}

function Get-GemxModelPins([string]$StagedApp) {
    # A change to the pinned model catalog must be reviewed before publishing a new launcher.
    $path = Join-Path $StagedApp 'installer/gemx-models.json'
    Confirm-DirectoryPath ([IO.Path]::GetDirectoryName($path))
    $null = Get-PlainItem $path $false
    $manifest = Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json
    if (@($manifest.models).Count -ne $models.Count) { throw 'Unexpected GEM-X model manifest; ask the maintainer to review this release.' }
    $pins = @{}
    foreach ($key in $models.Keys) {
        $rows = @($manifest.models | Where-Object { $_.key -ceq $key })
        if ($rows.Count -ne 1 -or $rows[0].relative -cne $models[$key] -or $rows[0].minimum_bytes -le 0 -or
            $rows[0].expected_sha256 -cnotmatch '\A[0-9a-f]{64}\z' -or $rows[0].download_url -notmatch '^https://') {
            throw "Unexpected GEM-X model contract for $key; ask the maintainer to review this release."
        }
        $pins[$key] = $rows[0]
    }
    return $pins
}

function Install-ApprovedSource {
    # The same pinned program package the body edition installs: it carries the
    # GEM-X files plus the latest launcher-side fixes (progress events, resume).
    $payload = Join-Path $desktop 'payload'
    $zipPath = Join-Path $payload 'body-source.zip'
    $null = Get-PlainItem $zipPath $false
    $zip = [IO.File]::Open($zipPath, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read)
    $stage = $null
    try {
        if ($zip.Length -gt 2GB -or (Get-FileHash -InputStream $zip -Algorithm SHA256).Hash -ine $approvedSourceSha256) {
            throw 'Maintainer body-source.zip does not match the approved SHA-256 or exceeds the size limit. Nothing was installed.'
        }
        $zip.Position = 0
        $stage = (New-Item -ItemType Directory -Path (Join-Path $localRoot ('.s' + [Guid]::NewGuid().ToString('N').Substring(0, 8)))).FullName
        Expand-ApprovedSource $zip $stage
        $stagedApp = Join-Path $stage 'RGBMoCap'
        $null = Get-GemxModelPins $stagedApp
        Write-Stamp (Join-Path $stagedApp '.rgbmocap-team-gemx-owner.json') 'team-gemx-owner'
        [IO.Directory]::Move($stagedApp, $app)
    } finally {
        $zip.Dispose()
        if ($stage) { [IO.Directory]::Delete($stage, $true) }
    }
}

function Update-ApprovedSource {
    # Replace the program files of a finished install with the approved
    # package. Runtimes, models, settings, projects and .setup stay; a release
    # that changes the runtime pins is refused so the working version stays.
    $records = @(@($owner, 'team-gemx-owner'), @($terms, 'team-gemx-terms'), @($ready, 'team-gemx-ready'))
    foreach ($pair in $records) {
        if (!(Test-Stamp $pair[0] $pair[1] -AnyRelease)) { throw 'This install is not finished; it cannot be updated in place.' }
    }
    $current = (Get-Content -LiteralPath $ready -Raw -Encoding UTF8 | ConvertFrom-Json).source_sha256
    if ($current -ieq $approvedSourceSha256) {
        Write-Host 'Already on the approved release.'
        return
    }
    $zipPath = Join-Path $desktop 'payload/body-source.zip'
    $null = Get-PlainItem $zipPath $false
    Write-TeamEvent 'update' '校验程序包' 0 4
    $zip = [IO.File]::Open($zipPath, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read)
    $stage = $null
    $backup = $null
    $moved = New-Object System.Collections.Generic.List[string]
    $move = {
        param([string]$From, [string]$To)
        if ([IO.Directory]::Exists($From)) { [IO.Directory]::Move($From, $To) } else { [IO.File]::Move($From, $To) }
    }
    try {
        if ($zip.Length -gt 2GB -or (Get-FileHash -InputStream $zip -Algorithm SHA256).Hash -ine $approvedSourceSha256) {
            throw 'The program package on the share does not match the approved SHA-256. Nothing was changed.'
        }
        $zip.Position = 0
        $stage = (New-Item -ItemType Directory -Path (Join-Path $LocalRoot ('.u' + [Guid]::NewGuid().ToString('N').Substring(0, 8)))).FullName
        Write-TeamEvent 'update' '解压新版本' 1 4
        Expand-ApprovedSource $zip $stage
        $staged = Join-Path $stage 'RGBMoCap'
        $null = Get-GemxModelPins $staged
        foreach ($rel in 'installer/runtime-lock.json', 'mocap/runtime_registry.py', 'installer/git-support-lock.json',
                         'installer/external-assets.json', 'installer/gemx-runtime-lock.json') {
            $old = Join-Path $app $rel
            $new = Join-Path $staged $rel
            if (!(Test-Path -LiteralPath $old) -or (Get-FileHash -LiteralPath $old).Hash -cne (Get-FileHash -LiteralPath $new).Hash) {
                throw "This release changes the runtime ($rel). Keep using the installed version, or reinstall it from the launcher."
            }
        }
        Write-TeamEvent 'update' '替换程序文件' 2 4
        $backup = Join-Path $LocalRoot ('.b' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
        $null = [IO.Directory]::CreateDirectory($backup)
        foreach ($entry in [IO.Directory]::GetFileSystemEntries($staged)) {
            $name = [IO.Path]::GetFileName($entry)
            if ($name -like '.rgbmocap-team*') { continue }
            $live = Join-Path $app $name
            if ([IO.Directory]::Exists($live) -or [IO.File]::Exists($live)) {
                $null = Get-PlainItem $live ([IO.Directory]::Exists($live))
                & $move $live (Join-Path $backup $name)
            }
            $moved.Add($name)
            & $move $entry $live
        }
        # Write-Stamp never overwrites; the old records go to the backup first
        # and come back with everything else if writing the new ones fails.
        foreach ($pair in $records) {
            $name = [IO.Path]::GetFileName($pair[0])
            [IO.File]::Move($pair[0], (Join-Path $backup $name))
            $moved.Add($name)
            Write-Stamp $pair[0] $pair[1]
        }
        Write-TeamEvent 'update' '恢复视频工具' 3 4
        Write-Host 'Updated the program files to the approved release.'
    } catch {
        for ($index = $moved.Count - 1; $index -ge 0; $index--) {
            $name = $moved[$index]
            $live = Join-Path $app $name
            $saved = if ($backup) { Join-Path $backup $name } else { '' }
            try {
                if ([IO.Directory]::Exists($live)) { [IO.Directory]::Delete($live, $true) }
                elseif ([IO.File]::Exists($live)) { [IO.File]::Delete($live) }
                if ($saved -and ([IO.Directory]::Exists($saved) -or [IO.File]::Exists($saved))) { & $move $saved $live }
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

function Confirm-GemxTerms {
    if ($ConsentRecord) {
        # The launcher window collected the same operator decision and recorded
        # it against this exact script build; anything else is not consent.
        $record = Get-Content -LiteralPath $ConsentRecord -Raw -Encoding UTF8 | ConvertFrom-Json
        $entry = if ($script:entryPath) { (Get-FileHash -LiteralPath $script:entryPath -Algorithm SHA256).Hash.ToLowerInvariant() } else { '' }
        $accepted = $null
        try { $accepted = [datetime]::Parse(([string]$record.accepted_at), [Globalization.CultureInfo]::InvariantCulture) } catch { }
        if ($record.schema -ne 1 -or $record.kind -cne 'team-gemx-terms' -or
            ([string]$record.entry_sha256) -ine $entry -or !$accepted -or
            [math]::Abs(((Get-Date).ToUniversalTime() - $accepted.ToUniversalTime()).TotalMinutes) -gt 15) {
            throw 'The launcher consent record does not match this release or has expired. Nothing was installed.'
        }
        [IO.File]::Delete($ConsentRecord)
        Write-Host 'Terms reviewed in the launcher window.'
        return
    }
    Write-Host 'Team GEM-X installs entirely from this team share: runtime, engine, models. No internet is used.'
    Write-Host 'Close RGB MoCap before proceeding. Allow about 25 GB of local free space for the runtime and the models; projects and cache are extra.'
    Write-Host 'GEM-X requires a Turing or newer NVIDIA GPU and R580-series or newer driver.'
    Write-Host 'Review the same GEM-X source and weights, SOMA-X and detector terms as Setup_GEMX.cmd:'
    Write-Host 'https://github.com/NVlabs/GEM-X/blob/4aef1452e5df171deff4f293c08e643eb450981e/LICENSE'
    Write-Host 'https://huggingface.co/nvidia/GEM-X'
    Write-Host 'https://huggingface.co/nvidia/SOMA-X'
    Write-Host 'https://github.com/open-mmlab/mmpose/tree/main/projects/rtmpose'
    Write-Host ('Copies of the team-cached model agreements and notices: ' + (Join-Path $distribution 'gemx-payload/licenses'))
    if ([Console]::IsInputRedirected -or ![Environment]::UserInteractive) { throw 'Run the GEM-X entry from the share interactively to review the terms; redirected consent is not accepted.' }
    if ((Read-Host 'After reviewing, type YES to install from the team share') -ine 'YES') {
        throw 'Operator did not confirm review. Nothing was installed.'
    }
}

function Invoke-AppProcess([string]$Executable, [string]$Arguments, [switch]$Capture, [switch]$Offline) {
    $start = [Diagnostics.ProcessStartInfo]::new($Executable, $Arguments)
    $start.WorkingDirectory = $app
    $start.UseShellExecute = $false
    $start.RedirectStandardOutput = $Capture.IsPresent
    $start.RedirectStandardError = $Capture.IsPresent
    if ($Capture) {
        $start.StandardOutputEncoding = [Text.Encoding]::UTF8
        $start.StandardErrorEncoding = [Text.Encoding]::UTF8
    }
    $start.EnvironmentVariables['TEMP'] = $tempDir
    $start.EnvironmentVariables['TMP'] = $tempDir
    $start.EnvironmentVariables.Remove('ERRORLEVEL')
    if ($Offline) {
        # The shipped bootstrap still runs "uv python install"; the seeded build is
        # already in place, so forbid uv from reaching the network for it.
        $start.EnvironmentVariables['UV_OFFLINE'] = '1'
    }
    $process = [Diagnostics.Process]::Start($start)
    try {
        if ($Capture) {
            # Both streams must be drained while the child runs; reading one to
            # the end first deadlocks once the other pipe fills.
            $output = $process.StandardOutput.ReadToEndAsync()
            $errors = $process.StandardError.ReadToEndAsync()
            $process.WaitForExit()
            return @{Code=$process.ExitCode; Out=$output.Result; Err=$errors.Result}
        }
        $process.WaitForExit()
        return @{Code=$process.ExitCode; Out=''; Err=''}
    } finally { $process.Dispose() }
}

function Invoke-AppBatch([string]$Name, [string]$Arguments = '', [switch]$Offline, [switch]$Capture) {
    $null = Get-PlainItem (Join-Path $app $Name) $false
    # Fixed command tokens only, with a local working directory (no CALL or path re-parsing).
    return (Invoke-AppProcess (Join-Path $env:SystemRoot 'System32/cmd.exe') "/d /c .\$Name $Arguments" -Capture:$Capture -Offline:$Offline)
}

function Invoke-ModelCli([string]$Arguments) {
    $null = Get-PlainItem (Join-Path $app 'cli_boot.py') $false
    $run = Invoke-AppProcess $python "-I -X utf8 -u -B cli_boot.py models $Arguments --json" -Capture
    try { $result = $run.Out | ConvertFrom-Json } catch { $result = $null }
    if ($run.Code -ne 0 -or $result.schema_version -isnot [int] -or $result.schema_version -ne 1 -or
        $result.ok -isnot [bool] -or !$result.ok) {
        $detail = if ($result.error) { $result.error } else { 'invalid result (exit ' + $run.Code + ')' }
        throw "Model CLI ($Arguments) failed: $detail"
    }
    return $result
}

function Copy-GemxRuntimeCacheFile([string]$Source, [string]$Target, [long]$Bytes, [string]$Digest, [long]$KeepFree = 0) {
    # All paths and hashes come from the release-pinned installer, never from
    # files or checksums written into the share by a client.
    $temporary = $null
    try {
        if ($Bytes -le 0 -or $Digest -cnotmatch '\A[0-9a-f]{64}\z') { throw 'Invalid runtime cache pin.' }
        Confirm-DirectoryPath ([IO.Path]::GetDirectoryName($Source))
        $file = Get-PlainItem $Source $false -Optional
        if (!$file) { return $false }
        Confirm-DirectoryPath ([IO.Path]::GetDirectoryName($Target))
        if (Get-PlainItem $Target $false -Optional) { return $true }
        if ($file.Length -ne $Bytes) {
            # A damaged share entry is a share problem: report it and let the
            # caller decide, never mistake it for a local disk failure.
            Write-Warning ('Shared file size does not match the release pin: ' + $file.Name)
            return $false
        }
        $drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($Target))
        if ($drive.AvailableFreeSpace -lt ($Bytes + $KeepFree)) {
            throw ('Not enough free space to copy ' + $file.Name + ': ' + [math]::Round(($Bytes + $KeepFree) / 1GB, 1) +
                ' GiB needed, ' + [math]::Round($drive.AvailableFreeSpace / 1GB, 1) + ' GiB free on ' + $drive.Name + '.')
        }
    } catch {
        # Anything else is local (redirected path, permissions, disk). Name it
        # instead of pretending the share is incomplete.
        throw ('Cannot copy the team runtime file ' + [IO.Path]::GetFileName($Target) + ': ' + $_.Exception.Message)
    }
    try {
        $folder = [IO.Path]::GetDirectoryName($Target)
        $null = [IO.Directory]::CreateDirectory($folder)
        $temporary = Join-Path $folder ('.gemx-share-' + [Guid]::NewGuid().ToString('N') + '.tmp')
        [IO.File]::Copy($file.FullName, $temporary, $false)
        if ((Get-Item -LiteralPath $temporary).Length -ne $Bytes -or
            (Get-FileHash -LiteralPath $temporary -Algorithm SHA256).Hash -ine $Digest) {
            Write-Warning ('Shared file SHA-256 did not match the release pin: ' + $file.Name)
            return $false
        }
        [IO.File]::Move($temporary, $Target)
        Write-Host ('Using verified team runtime file: ' + $file.Name)
        return $true
    } finally {
        if ($temporary -and [IO.File]::Exists($temporary)) {
            try { [IO.File]::Delete($temporary) } catch { Write-Warning 'Temporary runtime copy could not be removed.' }
        }
    }
}

function Read-GemxInstallerLock([string]$Name) {
    $path = Join-Path $app ('installer/' + $Name)
    Confirm-DirectoryPath ([IO.Path]::GetDirectoryName($path))
    $null = Get-PlainItem $path $false
    return (Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json)
}

function Get-GemxLongPathPolicy {
    try {
        return [int](Get-ItemProperty -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem' -Name LongPathsEnabled -ErrorAction Stop).LongPathsEnabled
    } catch { return 0 }
}

function Assert-GemxLongPaths {
    # The pinned installer writes paths of about 270 characters under
    # .setup\staging\<lock id>; the private Python honours the machine switch,
    # so without it the run dies deleting a file it has already written.
    if ((Get-GemxLongPathPolicy) -eq 1) { return }
    Write-Host 'This PC blocks file paths longer than 260 characters, and the GEM-X installer creates them.'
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
            if ((Get-GemxLongPathPolicy) -eq 1) {
                Write-Host 'Windows long-path support is now enabled; continuing with this install.'
                return
            }
        }
    }
    throw ('Long paths are still disabled, and the GEM-X installer creates paths longer than 260 characters. ' +
        'Enable them once in an administrator command prompt, then rerun this entry: ' +
        'reg add "HKLM\SYSTEM\CurrentControlSet\Control\FileSystem" /v LongPathsEnabled /t REG_DWORD /d 1 /f')
}

function Get-GemxIdentity([string]$AppRoot) {
    # Mirrors mocap/gemx_runtime.identity(): the three setup files, in order.
    $parts = @('installer/gemx-runtime-lock.json', 'tools/setup_gemx.py', 'installer/verify_gemx.py')
    $text = ''
    foreach ($name in $parts) {
        $path = Join-Path $AppRoot $name
        Confirm-DirectoryPath ([IO.Path]::GetDirectoryName($path))
        $null = Get-PlainItem $path $false
        $text += (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
    }
    $bytes = [Text.Encoding]::ASCII.GetBytes($text)
    $hasher = [Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($hasher.ComputeHash($bytes))).Replace('-', '').ToLowerInvariant() }
    finally { $hasher.Dispose() }
}

function Test-Inside([string]$Path, [string]$Parent) {
    return ($Path.TrimEnd('\') + '\').StartsWith($Parent.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)
}

function Use-PrebuiltRuntime([string]$Desktop, [string]$AppRoot) {
    # runtime/ and runtime_gui/ built from an approved install: extracting and
    # verifying replaces the official install.cmd base build.
    $zipPath = [IO.Path]::Combine($Desktop, 'payload', 'body-runtime.zip')
    $source = Get-PlainItem $zipPath $false -Optional
    if (!$source) { return $false }
    if ((Get-PlainItem (Join-Path $AppRoot 'runtime') $true -Optional) -and (Get-PlainItem (Join-Path $AppRoot 'runtime_gui') $true -Optional) -and
        (Get-PlainItem (Join-Path $AppRoot 'SETUP_RECEIPT.json') $false -Optional) -and (Get-PlainItem (Join-Path $AppRoot '.setup/git-runtime-state.json') $false -Optional)) {
        Write-TeamEvent 'install' '预构建运行时已就位' 4 4
        return $true
    }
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
                throw ('The program package and the prebuilt runtime on the share come from different releases (' + $pair[1] + '). Ask the maintainer to republish them together.')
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
    # FFmpeg/ffprobe and the motion-correction module, from the exact pinned
    # archives in the share caches.
    $tool = Join-Path $app 'tools/team_support.py'
    $null = Get-PlainItem $tool $false
    Write-TeamEvent 'support' '安装视频工具' 0 0
    $sources = @(
        [IO.Path]::Combine($Desktop, 'payload', 'support-cache'),
        [IO.Path]::Combine($distribution, 'gemx-payload', 'runtime-cache', 'support')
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
    if ($run.Code -ne 0) { throw "Video tools did not install (exit $($run.Code)). $($run.Err.Trim())" }
}

function Install-GemxBaseRuntime([string]$Desktop, [string]$AppRoot) {
    # The GEM-X engine borrows only the CPython 3.12 interpreter and the 24
    # pinned CUDA DLLs from the ExMR runtime. Build exactly that instead of
    # pip-installing the whole ExMR group.
    $base = Join-Path $AppRoot 'runtime_exmr'
    $lock = Read-GemxInstallerLock 'gemx-runtime-lock.json'
    $name = 'cpython-3.12.10-windows-x86_64-none'
    $build = $approvedPythonBuilds[$name]
    if (!$build) { throw 'The verified Python build for GEM-X is not pinned in this launcher.' }
    $seed = Join-Path $distribution ('gemx-payload/offline-seed/python/' + $name + '.zip')
    $file = Get-PlainItem $seed $false -Optional
    if (!$file) { throw ('The team share is missing the CPython archive: ' + $name) }
    if ($file.Length -ne [long]$build.bytes -or (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash -ine $build.sha256) {
        throw 'Shared CPython archive does not match the release pin.'
    }
    $runtimeLock = Read-GemxInstallerLock 'runtime-lock.json'
    $group = @($runtimeLock.groups | Where-Object { $_.key -ceq 'exmr' })
    $torch = @()
    if ($group.Count -eq 1) { $torch = @($group[0].packages | Where-Object { $_.name -ceq 'torch' }) }
    if ($torch.Count -ne 1 -or $torch[0].sha256 -cnotmatch '\A[0-9a-f]{64}\z' -or $torch[0].filename -cnotmatch '\A[\w.+-]+\.whl\z') {
        throw 'Unexpected ExMR runtime lock; cannot locate the CUDA DLLs.'
    }
    $wheel = Join-Path $distribution ('gemx-payload/runtime-cache/wheels/' + $torch[0].sha256 + '/' + $torch[0].filename)
    $wheelFile = Get-PlainItem $wheel $false -Optional
    if (!$wheelFile) { throw 'The team share is missing the ExMR torch wheel that carries the CUDA DLLs.' }
    if ($wheelFile.Length -ne [long]$torch[0].bytes) { throw 'Shared torch wheel size does not match the release pin.' }
    Assert-GemxLongPaths
    $drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($AppRoot))
    if ($drive.AvailableFreeSpace -lt 6GB) { throw ('Not enough free space on ' + $drive.Name + ' for the GEM-X base runtime (about 4 GB needed).') }
    $stage = Join-Path $AppRoot ('runtime_exmr.partial-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
    Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
    try {
        $null = [IO.Directory]::CreateDirectory($stage)
        Write-TeamEvent 'base' '解压 Python 3.12 解释器' 1 3
        $archive = [IO.Compression.ZipFile]::OpenRead($file.FullName)
        try {
            foreach ($entry in $archive.Entries) {
                $entryName = $entry.FullName
                if (!$entryName -or $entryName.EndsWith('/')) { continue }
                if ($entryName.StartsWith('Lib/site-packages/', [StringComparison]::OrdinalIgnoreCase)) { continue } # pip is not needed
                if ($entryName -cnotmatch '^(BUILD|LICENSE\.txt|pythonw?\.exe|python3\.dll|python312\.dll|vcruntime140(?:_1)?\.dll|DLLs/[^/]+|include/.+|libs/[^/]+|Lib/.+|tcl/.+|Scripts/.+)$') {
                    throw ('Unexpected entry in the CPython archive: ' + $entryName)
                }
                $target = [IO.Path]::GetFullPath((Join-Path $stage $entryName))
                if (!(Test-Inside $target $stage)) { throw 'CPython archive path escapes its folder.' }
                $null = [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target))
                [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $target, $false)
            }
        } finally { $archive.Dispose() }
        $version = [string](& (Join-Path $stage 'python.exe') -I -B -c "import sys; print('%d.%d.%d' % sys.version_info[:3])")
        if ($LASTEXITCODE -ne 0 -or $version.Trim() -cne [string]$build.version) { throw ('The extracted Python is not the pinned build: ' + $version) }
        Write-TeamEvent 'base' '提取 CUDA 运行库（24 个）' 2 3
        $dllFolder = Join-Path $stage 'Lib/site-packages/torch/lib'
        $null = [IO.Directory]::CreateDirectory($dllFolder)
        $wheelZip = [IO.Compression.ZipFile]::OpenRead($wheelFile.FullName)
        try {
            $members = @{}
            foreach ($entry in $wheelZip.Entries) {
                if ($entry.FullName.StartsWith('torch/lib/', [StringComparison]::Ordinal) -and $entry.FullName.IndexOf('/', 10) -lt 0) {
                    $members[$entry.FullName.Substring(10)] = $entry
                }
            }
            foreach ($row in $lock.shared_cuda_dlls) {
                if ($row.name -cnotmatch '\A[\w.-]+\.dll\z' -or $row.sha256 -cnotmatch '\A[0-9a-f]{64}\z' -or $row.bytes -le 0) { throw 'Unexpected CUDA DLL pin.' }
                $member = $members[$row.name]
                if (!$member -or $member.Length -ne [long]$row.bytes) { throw ('The shared torch wheel does not carry the pinned DLL: ' + $row.name) }
                $out = Join-Path $dllFolder $row.name
                [IO.Compression.ZipFileExtensions]::ExtractToFile($member, $out, $false)
                if ((Get-FileHash -LiteralPath $out -Algorithm SHA256).Hash -ine $row.sha256) { throw ('Extracted DLL did not match its pin: ' + $row.name) }
            }
        } finally { $wheelZip.Dispose() }
        Write-TeamEvent 'base' '校验 GEM-X 基础' 3 3
        if (Get-PlainItem $base $true -Optional) { throw "An existing base runtime was preserved: $base" }
        [IO.Directory]::Move($stage, $base)
    } finally {
        if ([IO.Directory]::Exists($stage)) {
            try { [IO.Directory]::Delete($stage, $true) } catch { Write-Warning ('Leftover folder: ' + $stage) }
        }
    }
}

function Repair-GemxVenv([string]$Folder, [string]$AppRoot) {
    # The archive was built elsewhere, so rebind the venv to this installation
    # and restore the CUDA DLLs that the build hard-linked into place.
    $base = Join-Path $AppRoot 'runtime_exmr'
    $venv = Join-Path $Folder 'pyvenv.cfg'
    $lines = @(Get-Content -LiteralPath $venv -Encoding UTF8)
    $seen = @{}
    $rebuilt = foreach ($line in $lines) {
        $key = ($line -split '=', 2)[0].Trim()
        switch -CaseSensitive ($key) {
            'home' { $seen['home'] = $true; "home = $base" }
            'executable' { $seen['executable'] = $true; "executable = $(Join-Path $base 'python.exe')" }
            default { $line }
        }
    }
    if (!$seen.ContainsKey('home') -or !$seen.ContainsKey('executable')) { throw 'Unexpected pyvenv.cfg in the shared engine.' }
    [IO.File]::WriteAllLines($venv, $rebuilt, (New-Object Text.UTF8Encoding($false)))

    $lock = Read-GemxInstallerLock 'gemx-runtime-lock.json'
    $source = Join-Path $base 'Lib/site-packages/torch/lib'
    $target = Join-Path $Folder 'Lib/site-packages/torch/lib'
    $shared = 0L
    foreach ($row in $lock.shared_cuda_dlls) {
        if ($row.name -cnotmatch '\A[\w.-]+\.dll\z') { throw 'Unexpected CUDA DLL pin.' }
        $sourceFile = Join-Path $source $row.name
        $targetFile = Join-Path $target $row.name
        Confirm-DirectoryPath ([IO.Path]::GetDirectoryName($sourceFile))
        $existing = Get-PlainItem $sourceFile $false -Optional
        if (!$existing) { throw ('The base runtime is missing ' + $row.name) }
        Confirm-DirectoryPath ([IO.Path]::GetDirectoryName($targetFile))
        if (Get-PlainItem $targetFile $false -Optional) { continue }
        $null = [IO.Directory]::CreateDirectory($target)
        try { $null = New-Item -ItemType HardLink -Path $targetFile -Target $sourceFile -ErrorAction Stop }
        catch { [IO.File]::Copy($sourceFile, $targetFile, $false) }
        if ((Get-Item $targetFile).Length -ne $row.bytes) { throw ('Restored DLL has the wrong size: ' + $row.name) }
        $shared += $row.bytes
    }
    return $shared
}

function Use-GemxEngineCache([string]$Desktop, [string]$AppRoot) {
    # A pre-built engine is extracted and verified here; no pip install is run.
    $name = $approvedEngine['name']
    $pin = $approvedEngine
    $temporary = $null
    $staging = $null
    try {
        if (!$name -or $pin.bytes -le 0 -or $pin.sha256 -cnotmatch '\A[0-9a-f]{64}\z') { return $false }
        $source = Join-Path $Desktop ('gemx-payload/engine/' + $name)
        Confirm-DirectoryPath ([IO.Path]::GetDirectoryName($source))
        $file = Get-PlainItem $source $false -Optional
        if (!$file) { return $false }
        if ($file.Length -ne $pin.bytes) { throw 'Shared engine archive size does not match the release pin.' }

        $identity = Get-GemxIdentity $AppRoot
        $parent = Join-Path $AppRoot 'runtime_gemx'
        $generation = $identity.Substring(0, 12) + '-' + [Guid]::NewGuid().ToString('N').Substring(0, 8)
        $folder = Join-Path $parent $generation
        $null = [IO.Directory]::CreateDirectory($parent)

        $work = Join-Path $AppRoot ('.setup/engine-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
        $null = [IO.Directory]::CreateDirectory($work)
        $temporary = Join-Path $work $name
        Write-TeamEvent 'engine' '复制预构建引擎' 0 3
        Write-Host 'Copying the pre-built GEM-X engine from the team share...'
        [IO.File]::Copy($file.FullName, $temporary, $false)
        if ((Get-FileHash -LiteralPath $temporary -Algorithm SHA256).Hash -ine $pin.sha256) {
            throw 'Shared engine archive SHA-256 did not match the release pin.'
        }
        $staging = Join-Path $parent ('.unpack-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
        Write-TeamEvent 'engine' '解压预构建引擎' 1 3
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory($temporary, $staging)
        $sharedBytes = Repair-GemxVenv $staging $AppRoot
        [IO.Directory]::Move($staging, $folder)

        $verify = Join-Path $AppRoot 'installer/verify_gemx.py'
        $lockPath = Join-Path $AppRoot 'installer/gemx-runtime-lock.json'
        Write-TeamEvent 'engine' '在本机校验引擎' 2 3
        $report = Join-Path $AppRoot ('.setup/logs/gemx-verification.json')
        $null = [IO.Directory]::CreateDirectory((Split-Path $report))
        $run = Invoke-AppProcess (Join-Path $folder 'Scripts/python.exe') ('-I -B -X utf8 "{0}" "{1}" "{2}" "{3}"' -f $verify, $folder, $lockPath, $report) -Capture
        if ($run.Code -ne 0) { throw ('The shared engine failed verification: ' + $run.Out) }
        $result = Get-Content -LiteralPath $report -Raw -Encoding UTF8 | ConvertFrom-Json
        Write-NewJson (Join-Path $AppRoot '.setup/gemx-runtime.json') ([ordered]@{
            generation = $generation; identity = $identity; shared_bytes = $sharedBytes
            torch = $result.torch; gpu = $result.gpu; cuda = @($result.cuda) })
        Write-TeamEvent 'engine' '引擎已就绪' 3 3
        Write-Host ('Pre-built GEM-X engine ready and verified on: ' + $result.gpu)
        return $true
    } catch {
        Write-Warning ('Cannot use the pre-built GEM-X engine; the official setup will build one: ' + $_.Exception.Message)
        return $false
    } finally {
        foreach ($path in @($temporary, $staging)) {
            if ($path -and (Test-Path -LiteralPath $path)) {
                try { Remove-Item -LiteralPath $path -Recurse -Force } catch { Write-Warning 'Temporary engine files could not be removed.' }
            }
        }
        if ($work -and (Test-Path -LiteralPath $work)) { try { Remove-Item -LiteralPath $work -Recurse -Force } catch { } }
    }
}

function Install-GemxNotices([string]$Key) {
    $names = switch -CaseSensitive ($Key) {
        { $_ -cin @('gemx_pose','gemx_motion','gemx_stats','gemx_observations') } { 'GEM-X-NVIDIA-Open-Model-License.txt'; 'Notice.txt' }
        { $_ -cin @('gemx_soma_neutral','gemx_soma_rig','gemx_soma_transforms','gemx_soma_correctives') } { 'SOMA-X-LICENSE.txt' }
        'gemx_detector' { 'YOLOX-HumanArt-LICENSE-Apache-2.0.txt'; 'YOLOX-HumanArt-NOTICE.txt' }
        default { return $false }
    }
    foreach ($name in $names) {
        $pin = $approvedModelNotices[$name]
        if (!$pin -or $pin.bytes -le 0 -or $pin.bytes -gt 1MB -or $pin.sha256 -cnotmatch '\A[0-9a-f]{64}\z') { return $false }
        $source = Join-Path $distribution ('gemx-payload/licenses/' + $name)
        $local = Join-Path $app ('.setup/team-gemx-notices/' + $name)
        if (!(Copy-GemxRuntimeCacheFile $source $local $pin.bytes $pin.sha256)) { return $false }
        Confirm-DirectoryPath ([IO.Path]::GetDirectoryName($local))
        $file = Get-PlainItem $local $false -Optional
        if (!$file -or $file.Length -ne $pin.bytes -or
            (Get-FileHash -LiteralPath $local -Algorithm SHA256).Hash -ine $pin.sha256) { return $false }
    }
    return $true
}

function Import-SharedGemxModel([string]$Key, $Pin, [string]$Target) {
    $path = Join-Path $distribution ('gemx-payload/model-cache/' + [IO.Path]::GetFileName($models[$Key]))
    try {
        Confirm-DirectoryPath ([IO.Path]::GetDirectoryName($path))
        $file = Get-PlainItem $path $false -Optional
        if (!$file) { return $false }
        if ($file.Length -ne $Pin.minimum_bytes) { throw 'Shared file does not match the release size.' }
        if (!(Install-GemxNotices $Key)) { throw 'Provider notices for this shared file are not pinned or available.' }
        if (Get-PlainItem (Join-Path $file.DirectoryName 'LICENSE.txt') $false -Optional) {
            # The generic model importer copies an adjacent LICENSE.txt into the
            # model directory. Different providers have separate notices here.
            throw 'Put provider licenses under gemx-payload/licenses, not beside model weights.'
        }
        Write-Host "Importing $Key from the team share (copy and SHA-256 check)..."
        $result = Invoke-ModelCli ('import {0} "{1}"' -f $Key, $file.FullName)
        if ($result.key -cne $Key) { throw 'Model CLI did not confirm import.' }
        return $true
    } catch {
        if ((Get-PlainItem $Target $false -Optional) -or (Get-PlainItem ($Target + '.receipt.json') $false -Optional)) {
            throw "Import left local state that will not be overwritten: $Target. $($_.Exception.Message)"
        }
        Write-Warning ("Cannot use shared $Key; trying its pinned upstream source: " + $_.Exception.Message)
        return $false
    }
}

function Get-MissingGemxModels {
    $status = Invoke-ModelCli 'list --workflow gemx'
    foreach ($key in $models.Keys) {
        $rows = @($status.models | Where-Object { $_.key -ceq $key })
        if ($rows.Count -ne 1 -or $rows[0].ready -isnot [bool] -or
            $rows[0].automatically_downloadable -isnot [bool] -or !$rows[0].automatically_downloadable) {
            throw "Invalid GEM-X model status for $key. Ask the maintainer to check this release."
        }
        if (!$rows[0].ready) { $key }
    }
}

$lock = $null
try {
    if ($approvedSourceSha256 -notmatch '\A[0-9a-fA-F]{64}\z') {
        throw 'No maintainer-approved source ZIP SHA-256 is pinned in this launcher. Ask the maintainer for an approved Team GEM-X release.'
    }
    if (!$distribution) { throw 'The team share layout is incomplete: the GEM-X payload folder was not found next to payload.' }
    if (!$LocalRoot) { $LocalRoot = Join-Path $env:LOCALAPPDATA 'RGBMoCapTeamGEMX' }
    if ($LocalRoot -notmatch '^[a-z]:[\\/]' -or $LocalRoot -match '^W:|["*?]|~[0-9]+(?:\.|[\\/]|$)') {
        throw 'LocalRoot must be a dedicated absolute path on a local fixed disk (not W: or a short alias).'
    }
    $LocalRoot = [IO.Path]::GetFullPath($LocalRoot).TrimEnd('\')
    $disk = [IO.Path]::GetPathRoot($LocalRoot + '\')
    if ($LocalRoot + '\' -eq $disk -or [IO.DriveInfo]::new($disk).DriveType -ne [IO.DriveType]::Fixed) {
        throw 'Team GEM-X must be installed in a folder on a local fixed disk, not the disk root or a share.'
    }
    if ((Test-Inside $LocalRoot $desktop) -or (Test-Inside $desktop $LocalRoot)) { throw 'Keep the local app separate from the distribution.' }
    for ($folder = $LocalRoot; $folder -and $folder -ne $disk; $folder = [IO.Path]::GetDirectoryName($folder)) {
        if ([IO.File]::Exists([IO.Path]::Combine($folder, 'RGBMoCap.cmd'))) { throw "LocalRoot is inside another RGB MoCap app: $folder" }
    }
    $operatorSid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    Confirm-DirectoryPath $LocalRoot
    $null = [IO.Directory]::CreateDirectory($LocalRoot)
    $lockPath = Join-Path $LocalRoot '.team-gemx.lock'
    $null = Get-PlainItem $lockPath $false -Optional
    try { $lock = [IO.File]::Open($lockPath, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None) }
    catch [IO.IOException] { throw 'Another Team GEM-X session may be running. Close it and retry.' }

    $app = Join-Path $LocalRoot 'app'
    $owner = Join-Path $app '.rgbmocap-team-gemx-owner.json'
    $terms = Join-Path $app '.rgbmocap-team-gemx-terms.json'
    $ready = Join-Path $app '.rgbmocap-team-gemx-ready.json'
    if ($RefreshSource) {
        if (!(Get-PlainItem $app $true -Optional)) { throw 'Nothing is installed here to update.' }
        Write-TeamEvent 'update' '检查已安装版本' 0 4
        Update-ApprovedSource
        # The new tools/ and third_party/ folders replace the old ones, which
        # held FFmpeg and the motion-correction module; put them back.
        $tempDir = Join-Path $LocalRoot 'tmp'
        $null = [IO.Directory]::CreateDirectory($tempDir)
        $python = Join-Path $app 'runtime/python.exe'
        $null = Get-PlainItem $python $false
        Install-SupportComponents $desktop
        Write-TeamEvent 'update' '完成' 4 4
        exit 0
    }
    if (!(Get-PlainItem $app $true -Optional)) { Install-ApprovedSource }
    if (!(Test-Stamp $owner 'team-gemx-owner')) { throw "Not a Team GEM-X-managed app: $app. Existing files were preserved." }
    $tempDir = Join-Path $LocalRoot 'tmp'
    $null = Get-PlainItem $tempDir $true -Optional
    $null = [IO.Directory]::CreateDirectory($tempDir)
    foreach ($relative in @('.setup', 'config', 'models', 'models/gemx', 'cache', 'cache/gemx-downloads', 'projects', 'character_scenes')) {
        $null = Get-PlainItem (Join-Path $app $relative) $true -Optional
    }
    $python = Join-Path $app 'runtime/python.exe'
    $termsReviewed = Test-Stamp $terms 'team-gemx-terms'
    if (!(Test-Stamp $ready 'team-gemx-ready')) {
        if (!$termsReviewed) {
            Confirm-GemxTerms
            Write-Stamp $terms 'team-gemx-terms'
        }
        # 1. shared + GUI runtime, extracted and verified from the prebuilt package.
        if (!(Get-PlainItem $python $false -Optional)) {
            Assert-GemxLongPaths
            Write-TeamEvent 'check' '检查共享盘与磁盘空间' 0 0
            if (!(Use-PrebuiltRuntime $desktop $app)) {
                throw 'The team share has no usable prebuilt runtime (payload/body-runtime.zip). This entry installs only from the share; ask the maintainer to republish it.'
            }
        }
        # 2. FFmpeg and the motion-correction module.
        Install-SupportComponents $desktop

        # 3. trimmed ExMR base and the prebuilt engine. The check is the app's own.
        $runtimeCheck = '-I -X utf8 -B -c "import os, sys; sys.path.insert(0, os.getcwd()); from mocap.gemx_runtime import configuration; configuration()"'
        if ((Invoke-AppProcess $python $runtimeCheck).Code -ne 0) {
            if (!(Get-PlainItem (Join-Path $app 'runtime_exmr') $true -Optional)) {
                Write-TeamEvent 'base' '准备 GEM-X 基础运行时' 0 3
                Install-GemxBaseRuntime $desktop $app
            }
            $null = [IO.Directory]::CreateDirectory($tempDir)
            if (!(Use-GemxEngineCache $distribution $app)) {
                throw "The prebuilt GEM-X engine on the share could not be prepared. Check $app\.setup\logs and rerun the Team launcher."
            }
            if ((Invoke-AppProcess $python $runtimeCheck).Code -ne 0) {
                throw "GEM-X runtime is not ready after installation. Check $app\.setup\logs and rerun the Team launcher."
            }
        }

        # 4. models, imported from the share only.
        $missing = @(Get-MissingGemxModels)
        Write-TeamEvent 'models' '导入模型' 0 ([Math]::Max(1, $missing.Count))
        foreach ($key in $models.Keys) {
            $target = Join-Path $app ('models/' + $models[$key])
            $file = Get-PlainItem $target $false -Optional
            $receipt = Get-PlainItem ($target + '.receipt.json') $false -Optional
            if (($file -or $receipt) -and $key -cin $missing) {
                throw "Existing GEM-X file or receipt is not ready and will not be replaced: $target. Verify/import it with the official Model Manager, or move it aside yourself and retry."
            }
        }
        $modelPins = Get-GemxModelPins $app
        $modelIndex = 0
        foreach ($key in $missing) {
            $modelIndex++
            Write-TeamEvent 'models' $key $modelIndex $missing.Count
            $target = Join-Path $app ('models/' + $models[$key])
            if (!(Import-SharedGemxModel $key $modelPins[$key] $target)) {
                throw "The team share is missing the pinned GEM-X model: $key. This entry installs only from the share; nothing was downloaded."
            }
        }
        if ($missing.Count -and @(Get-MissingGemxModels).Count) { throw 'Not all nine GEM-X models passed readiness checks. Rerun this launcher.' }

        if (!(Get-PlainItem (Join-Path $app 'config/local.json') $false -Optional)) {
            $null = [IO.Directory]::CreateDirectory((Join-Path $app 'config'))
            Write-NewJson (Join-Path $app 'config/local.json') @{motion_model='gemx'}
        }
        Write-Stamp $ready 'team-gemx-ready'
        Write-TeamEvent 'ready' 'ready' 1 1
    } elseif (!$termsReviewed) {
        throw 'The local completion record has no matching operator terms review. Ask the maintainer; no downloads were attempted.'
    }
    # Once provisioned, defer to the normal launcher; do not consult the ZIP or run a downloader.
    $null = Get-PlainItem $python $false
    if ($PrepareOnly) { Write-Host "Team GEM-X is ready: $app"; exit 0 }
    # The desktop app runs until the operator closes it, so its console is not
    # captured; only the exit code matters here.
    exit ((Invoke-AppBatch 'RGBMoCap.cmd').Code)
} catch {
    Write-Host ('Team GEM-X: ' + $_.Exception.Message) -ForegroundColor Red
    exit 1
} finally {
    if ($lock) { $lock.Dispose() }
}
