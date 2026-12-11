#requires -Version 5.1
[CmdletBinding()]
param([switch]$PrepareOnly, [string]$ConsentRecord, [string]$EventLog)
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
$distribution = Split-Path -Parent $PSScriptRoot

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

function Test-Stamp([string]$Path, [string]$Kind) {
    $item = Get-PlainItem $Path $false -Optional
    if (!$item) { return $false }
    if ($item.Length -gt 4096) { throw "Invalid Team GEM-X record: $Path" }
    $record = Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($record.schema -isnot [int] -or $record.schema -ne 1 -or $record.kind -cne $Kind -or
        $record.operator_sid -cne $operatorSid -or $record.source_sha256 -ine $approvedSourceSha256) {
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
    $payload = Join-Path $distribution 'gemx-payload'
    $null = Get-PlainItem $payload $true
    $zipPath = Join-Path $payload 'source.zip'
    $null = Get-PlainItem $zipPath $false
    $zip = [IO.File]::Open($zipPath, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read)
    $stage = $null
    try {
        if ($zip.Length -gt 2GB -or (Get-FileHash -InputStream $zip -Algorithm SHA256).Hash -ine $approvedSourceSha256) {
            throw 'Maintainer source.zip does not match the approved SHA-256 or exceeds the size limit. Nothing was installed.'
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
    Write-Host 'Close RGB MoCap before proceeding. Allow about 55 GiB of local free space for the runtime, the share cache and the models; projects and cache are extra.'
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

function Install-GemxPythonHome([string]$Name, [string]$Version, [string]$Digest, [long]$Bytes) {
    # One verified archive per private build: quick over the network, unpacked
    # locally so no member runs an interpreter that another machine can change.
    $seed = Join-Path $distribution 'gemx-payload/offline-seed'
    $setup = Join-Path $app '.setup'
    $target = Join-Path $setup ('python/' + $Name)
    $archive = $null
    $staging = $null
    try {
        if ($Bytes -le 0 -or $Digest -cnotmatch '\A[0-9a-f]{64}\z') { return $false }
        Confirm-DirectoryPath ([IO.Path]::GetDirectoryName($target))
        if (Get-PlainItem $target $true -Optional) { return $true }
        $source = Join-Path $seed ('python/' + $Name + '.zip')
        Confirm-DirectoryPath ([IO.Path]::GetDirectoryName($source))
        $file = Get-PlainItem $source $false -Optional
        if (!$file) { return $false }
        if ($file.Length -ne $Bytes) { throw 'Shared Python archive size does not match the release pin.' }
        $drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($target))
        if ($drive.AvailableFreeSpace -lt ($Bytes * 6)) { throw 'Not enough disk headroom for the private Python build.' }
        $null = [IO.Directory]::CreateDirectory((Join-Path $setup 'python'))
        $archive = Join-Path $setup ('python/.gemx-python-' + [Guid]::NewGuid().ToString('N') + '.zip')
        [IO.File]::Copy($file.FullName, $archive, $false)
        if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ine $Digest) {
            throw 'Shared Python archive SHA-256 did not match the release pin.'
        }
        $staging = $target + '.gemx-partial'
        if ([IO.Directory]::Exists($staging)) { [IO.Directory]::Delete($staging, $true) }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory($archive, $staging)
        $reported = [string](& (Join-Path $staging 'python.exe') -I -c "import sys; print('%d.%d.%d' % sys.version_info[:3])")
        if ($LASTEXITCODE -ne 0 -or $reported.Trim() -cne $Version) { throw 'The unpacked private Python build did not run.' }
        [IO.Directory]::Move($staging, $target)
        Write-Host ('Seeded private Python ' + $Version + ' from the team share.')
        return $true
    } catch {
        Write-Warning ('Cannot seed private Python ' + $Version + '; upstream setup handles it: ' + $_.Exception.Message)
        return $false
    } finally {
        if ($archive -and [IO.File]::Exists($archive)) {
            try { [IO.File]::Delete($archive) } catch { Write-Warning 'Temporary Python archive could not be removed.' }
        }
        if ($staging -and [IO.Directory]::Exists($staging)) {
            try { [IO.Directory]::Delete($staging, $true) } catch { Write-Warning 'Temporary Python copy could not be removed.' }
        }
    }
}
function Assert-GemxDiskHeadroom([string]$Stage, [long]$CacheBytes) {
    # One aggregate check with real numbers. Reserving the whole fresh-install
    # estimate for every single copy rejected drives that could finish the job.
    $name = if ($Stage -ceq 'base') { 'runtime-lock.json' } else { 'gemx-runtime-lock.json' }
    $lock = Read-GemxInstallerLock $name
    $estimate = if ($lock.fresh_free_bytes_required) { [long]$lock.fresh_free_bytes_required } else { [long](12GB) }
    $need = $estimate + $CacheBytes
    $drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($app))
    if ($drive.AvailableFreeSpace -lt $need) {
        throw ('Not enough free space on ' + $drive.Name + ': ' + [math]::Round($need / 1GB, 1) + ' GiB needed (' +
            [math]::Round($estimate / 1GB, 1) + ' GiB for the installed runtime + ' +
            [math]::Round($CacheBytes / 1GB, 1) + ' GiB copied from the share), ' +
            [math]::Round($drive.AvailableFreeSpace / 1GB, 1) + ' GiB free. Free up space and rerun; nothing was installed.')
    }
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

function Use-GemxRuntimeCache([ValidateSet('base','gemx')][string]$Stage) {
    # $true means every pinned input is now local, so the official installer can
    # run with no network access at all.
    $share = Join-Path $distribution 'gemx-payload/runtime-cache'
    $setup = Join-Path $app '.setup'
    $ok = $true
    $files = @{}
    $work = @()
    if ($Stage -ceq 'base') {
        $pin = Read-GemxInstallerLock 'runtime-lock.json'
        if ($pin.uv_version -ceq '0.13.1') {
            $uv = Join-Path (Split-Path -Parent $distribution) 'payload/support-cache/uv.exe'
            $work += @{Source=$uv; Target=(Join-Path $setup 'bootstrap-git/uv.exe'); Bytes=[long]32095024; Sha=$pin.uv_sha256}
        } else { $ok = $false }
        $media = Read-GemxInstallerLock 'git-support-lock.json'
        foreach ($entry in @(@('blender','blender-4.5.0.zip'), @('ffmpeg','ffmpeg-7.1.1.zip'))) {
            $row = $media.($entry[0]); $name = $entry[1]
            $work += @{Source=(Join-Path $share "support/$name"); Target=(Join-Path $setup "bootstrap-git/support-downloads/$name"); Bytes=[long]$row.bytes; Sha=$row.sha256}
        }
        foreach ($name in $approvedPythonBuilds.Keys) {
            $row = $approvedPythonBuilds[$name]
            $ok = (Install-GemxPythonHome $name $row.version $row.sha256 $row.bytes) -and $ok
        }
        $packages = @($pin.groups | ForEach-Object { $_.packages })
    } else {
        $pin = Read-GemxInstallerLock 'gemx-runtime-lock.json'
        if ($pin.source.commit -cmatch '\A[0-9a-f]{40}\z') {
            $name = 'gem-x-' + $pin.source.commit + '.zip'
            $work += @{Source=(Join-Path $share "source/$name"); Target=(Join-Path $setup "gemx-downloads/$name"); Bytes=[long]$pin.source.bytes; Sha=$pin.source.sha256}
        } else { $ok = $false }
        $packages = @($pin.packages)
    }
    $wheelRoot = Join-Path $share 'wheels'
    try {
        Confirm-DirectoryPath ([IO.Path]::GetDirectoryName($wheelRoot))
        if (!(Get-PlainItem $wheelRoot $true -Optional)) { return $false }
        foreach ($item in (Get-ChildItem -LiteralPath $wheelRoot -Directory)) {
            if ($item.Name -cmatch '\A[0-9a-f]{64}\z') { $files[$item.Name] = $true }
        }
    } catch {
        Write-Warning ('Shared wheel cache unavailable: ' + $_.Exception.Message)
        return $false
    }
    $seen = @{}
    foreach ($row in $packages) {
        if (!$row.url) { continue } # Locally assembled wheels travel inside the release itself.
        if ($row.sha256 -cnotmatch '\A[0-9a-f]{64}\z' -or !$files.ContainsKey($row.sha256) -or
            $row.filename -cnotmatch '\A[a-zA-Z0-9_.+-]+\.whl\z') {
            Write-Warning ('Not in the team share; the official installer fetches it: ' + $row.filename)
            $ok = $false
            continue
        }
        $relative = $row.sha256 + '/' + $row.filename
        if ($seen.ContainsKey($relative)) { continue }; $seen[$relative] = $true
        $local = if ($Stage -ceq 'base') { 'downloads/' + $relative } else { 'gemx-downloads/' + $row.filename }
        $work += @{Source=(Join-Path $wheelRoot $relative); Target=(Join-Path $setup $local); Bytes=[long]$row.bytes; Sha=$row.sha256}
    }
    # Space is checked once, for what still has to be copied, instead of
    # reserving the full estimate against every individual file.
    $need = 0
    foreach ($item in $work) { if (![IO.File]::Exists($item.Target)) { $need += [long]$item.Bytes } }
    if ($need -gt 0) { Assert-GemxDiskHeadroom $Stage $need }
    $done = 0
    foreach ($item in $work) {
        $copied = ![IO.File]::Exists($item.Target)
        $ok = (Copy-GemxRuntimeCacheFile $item.Source $item.Target $item.Bytes $item.Sha) -and $ok
        if ($copied) {
            $done += [long]$item.Bytes
            Write-TeamEvent 'cache' ([IO.Path]::GetFileName($item.Target)) $done $need
        }
    }
    return $ok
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
        Write-Host 'Copying the pre-built GEM-X engine from the team share...'
        [IO.File]::Copy($file.FullName, $temporary, $false)
        if ((Get-FileHash -LiteralPath $temporary -Algorithm SHA256).Hash -ine $pin.sha256) {
            throw 'Shared engine archive SHA-256 did not match the release pin.'
        }
        $staging = Join-Path $parent ('.unpack-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory($temporary, $staging)
        $sharedBytes = Repair-GemxVenv $staging $AppRoot
        [IO.Directory]::Move($staging, $folder)

        $verify = Join-Path $AppRoot 'installer/verify_gemx.py'
        $lockPath = Join-Path $AppRoot 'installer/gemx-runtime-lock.json'
        $report = Join-Path $AppRoot ('.setup/logs/gemx-verification.json')
        $null = [IO.Directory]::CreateDirectory((Split-Path $report))
        $run = Invoke-AppProcess (Join-Path $folder 'Scripts/python.exe') ('-I -B -X utf8 "{0}" "{1}" "{2}" "{3}"' -f $verify, $folder, $lockPath, $report) -Capture
        if ($run.Code -ne 0) { throw ('The shared engine failed verification: ' + $run.Out) }
        $result = Get-Content -LiteralPath $report -Raw -Encoding UTF8 | ConvertFrom-Json
        Write-NewJson (Join-Path $AppRoot '.setup/gemx-runtime.json') ([ordered]@{
            generation = $generation; identity = $identity; shared_bytes = $sharedBytes
            torch = $result.torch; gpu = $result.gpu; cuda = @($result.cuda) })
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
    if ($env:LOCALAPPDATA -notmatch '^[a-z]:[\\/]' -or $env:LOCALAPPDATA -match '^W:|["*?]') {
        throw 'LOCALAPPDATA must be on a writable local fixed disk (never W:).'
    }
    $localRoot = [IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA 'RGBMoCapTeamGEMX'))
    if ([IO.DriveInfo]::new([IO.Path]::GetPathRoot($localRoot)).DriveType -ne [IO.DriveType]::Fixed -or $localRoot.Length -gt 75) {
        throw 'Team GEM-X needs a short LOCALAPPDATA path on a writable local fixed disk.'
    }
    if (($distribution.TrimEnd('\') + '\').StartsWith($localRoot + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Keep the Team GEM-X distribution outside the installed local app directory.'
    }
    $operatorSid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    Confirm-DirectoryPath $localRoot
    $null = [IO.Directory]::CreateDirectory($localRoot)
    $lockPath = Join-Path $localRoot '.team-gemx.lock'
    $null = Get-PlainItem $lockPath $false -Optional
    try { $lock = [IO.File]::Open($lockPath, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None) }
    catch [IO.IOException] { throw 'Another Team GEM-X session may be running. Close it and retry.' }

    $app = Join-Path $localRoot 'app'
    $owner = Join-Path $app '.rgbmocap-team-gemx-owner.json'
    if (!(Get-PlainItem $app $true -Optional)) { Install-ApprovedSource }
    if (!(Test-Stamp $owner 'team-gemx-owner')) { throw "Not a Team GEM-X-managed app: $app. Existing files were preserved." }
    $terms = Join-Path $app '.rgbmocap-team-gemx-terms.json'
    $ready = Join-Path $app '.rgbmocap-team-gemx-ready.json'
    $tempDir = Join-Path $localRoot 'tmp'
    $null = Get-PlainItem $tempDir $true -Optional
    $null = [IO.Directory]::CreateDirectory($tempDir)
    foreach ($relative in @('.setup', 'runtime', 'runtime_exmr', 'runtime_gemx', 'config', 'models', 'models/gemx',
            'cache', 'cache/gemx-downloads', 'projects', 'character_scenes')) {
        $null = Get-PlainItem (Join-Path $app $relative) $true -Optional
    }
    $python = Join-Path $app 'runtime/python.exe'
    $termsReviewed = Test-Stamp $terms 'team-gemx-terms'
    if (!(Test-Stamp $ready 'team-gemx-ready')) {
        if (!$termsReviewed) {
            Confirm-GemxTerms
            Write-Stamp $terms 'team-gemx-terms'
        }
        $basePending = Get-PlainItem (Join-Path $app '.setup/git-sync.pending') $false -Optional
        $baseState = Get-PlainItem (Join-Path $app '.setup/git-runtime-state.json') $false -Optional
        if (!(Get-PlainItem $python $false -Optional) -or $basePending -or !$baseState) {
            Write-TeamEvent 'check' 'share and disk'
            Assert-GemxLongPaths
            # This entry installs only from the share. A partial cache stops here;
            # it never turns into a quiet download from the public network.
            if (!(Use-GemxRuntimeCache 'base')) {
                throw 'The team share is missing pinned GEM-X inputs (see the warnings above). This entry installs only from the share; nothing was installed. Ask the maintainer to republish it.'
            }
            $assetsRoot = Join-Path $distribution 'gemx-payload/offline-seed/assets'
            $null = Get-PlainItem $assetsRoot $true
            Write-Host 'Installing the base runtime entirely from the team share (no internet access needed)...'
            Write-TeamEvent 'install' 'base runtime' 0 1
            if ($EventLog) {
                # The launcher owns this process's output, so inherit it and let
                # the official progress lines stream straight through.
                $run = Invoke-AppBatch 'install.cmd' ('--offline --assets-root "' + $assetsRoot + '"') -Offline
                if ($run.Code -ne 0 -or !(Get-PlainItem $python $false -Optional)) {
                    throw "Official install.cmd did not complete (exit $($run.Code)). Read the launcher log for the failing step."
                }
            } else {
            $run = Invoke-AppBatch 'install.cmd' ('--offline --assets-root "' + $assetsRoot + '"') -Offline -Capture
            $logFolder = Join-Path $app '.setup/logs'
            $null = [IO.Directory]::CreateDirectory($logFolder)
            $log = Join-Path $logFolder ('install-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.log')
            $output = $run.Out + "`r`n" + $run.Err
            [IO.File]::WriteAllText($log, $output, (New-Object Text.UTF8Encoding($false)))
            if ($run.Code -ne 0 -or !(Get-PlainItem $python $false -Optional)) {
                $tail = @($output -split "`r?`n" | Where-Object { $_.Trim() }) | Select-Object -Last 20
                if ($tail) {
                    Write-Host ''
                    Write-Host '--- install.cmd output (last 20 lines) ---'
                    foreach ($line in $tail) { Write-Host $line }
                    Write-Host '------------------------------------------'
                }
                throw "Official install.cmd did not complete (exit $($run.Code)). Full log: $log"
            }
            }
        }

        $runtimeCheck = '-I -X utf8 -B -c "import os, sys; sys.path.insert(0, os.getcwd()); from mocap.gemx_runtime import configuration; configuration()"'
        $runtime = Get-PlainItem (Join-Path $app '.setup/gemx-runtime.json') $false -Optional
        if (!$runtime -or (Invoke-AppProcess $python $runtimeCheck).Code -ne 0) {
            $null = Use-GemxEngineCache $distribution $app
            if ((Invoke-AppProcess $python $runtimeCheck).Code -ne 0) {
                # No usable pre-built engine: build one locally from the pinned inputs.
                if (!(Use-GemxRuntimeCache 'gemx')) {
                    throw 'The team share is missing pinned GEM-X inputs for the engine (see the warnings above). This entry does not download them.'
                }
                $null = Get-PlainItem (Join-Path $app 'tools/setup_gemx.py') $false
                $setup = Invoke-AppProcess $python '-I -X utf8 -B tools/setup_gemx.py'
                if ($setup.Code -ne 0 -or (Invoke-AppProcess $python $runtimeCheck).Code -ne 0) {
                    throw "Official GEM-X setup did not complete (exit $($setup.Code)). Check $app\.setup\logs\gemx-*.log and rerun this launcher."
                }
            }
        }

        Write-TeamEvent 'engine' 'engine' 0 1
        $missing = @(Get-MissingGemxModels)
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
            if (Import-SharedGemxModel $key $modelPins[$key] $target) { continue }
            Write-Host "Downloading GEM-X model from its pinned upstream source: $key"
            $result = Invoke-ModelCli "download $key"
            if ($result.key -cne $key) { throw "Model CLI did not confirm download of $key." }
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
