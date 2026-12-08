#requires -Version 5.1
[CmdletBinding()]
param(
    [string]$DistributionRoot,
    [string]$LocalRoot = (Join-Path $env:LOCALAPPDATA 'RGBMoCapTeam'),
    [switch]$PrepareOnly
)

$ErrorActionPreference = 'Stop'
$ownerFile = '.rgbmocap-team.json'
$runtimeFile = '.rgbmocap-team-runtime.json'
$smplxFile = '.rgbmocap-team-smplx-import.json'
$managedPython = '.setup/python/cpython-3.10.22-windows-x86_64-none/python.exe'
$models = [ordered]@{
    yolo = 'yolo/yolov8x.pt'
    gvhmr = 'gvhmr/gvhmr_siga24_release.ckpt'
    hmr2 = 'hmr2/epoch=10-step=25000.ckpt'
    vitpose = 'vitpose/vitpose-h-multi-coco.pth'
    smplx = 'body_models/smplx/SMPLX_NEUTRAL.npz'
}
$contracts = @{
    lock_sha256 = 'installer/runtime-lock.json'
    registry_sha256 = 'mocap/runtime_registry.py'
    support_sha256 = 'installer/git-support-lock.json'
    assets_sha256 = 'installer/external-assets.json'
}
$sourceFiles = @('app.py', 'launch_source.py', 'cli_boot.py', 'worker_boot.py',
    'tools/source_launch.py', 'tools/offline_bootstrap.ps1', 'tools/git_managed_install.py',
    'tools/prime_offline_body.py', 'mocap/cli.py', 'mocap/cli_tools.py', 'mocap/models.py') + @($contracts.Values)
$groups = @{shared='runtime'; gui='runtime_gui'; flow='runtime_flow'; hand='runtime_hand'; htd='runtime_htd'; exmr='runtime_exmr'}

function Get-PlainItem([string]$Path, [bool]$Directory, [switch]$Optional) {
    try { $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop }
    catch [System.Management.Automation.ItemNotFoundException], [System.Management.Automation.DriveNotFoundException] {
        if ($Optional) { return }
        throw "Missing required path: $Path"
    }
    if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $item.PSIsContainer -ne $Directory) {
        $kind = if ($Directory) { 'directory' } else { 'file' }
        throw "Expected a regular ${kind}: $Path"
    }
    return $item
}

# Check ancestors, not just the leaf, so an existing junction cannot redirect writes.
function Confirm-DirectoryPath([string]$Path) {
    while ($Path -and $Path -ne [IO.Path]::GetPathRoot($Path)) {
        $null = Get-PlainItem $Path $true -Optional
        $Path = [IO.Path]::GetDirectoryName($Path)
    }
}

function Read-JsonFile([string]$Path, [long]$MaxBytes = 65536) {
    $file = Get-PlainItem $Path $false
    if ($file.Length -gt $MaxBytes) { throw "JSON file is too large: $Path" }
    return Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json
}

function Write-NewJson([string]$Path, $Value) {
    $temp = "$Path.$([Guid]::NewGuid().ToString('N')).tmp"
    try {
        $content = ConvertTo-Json -InputObject $Value -Depth 6 -Compress
        $file = [IO.File]::Open($temp, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
        try {
            $bytes = [Text.Encoding]::UTF8.GetBytes($content)
            $file.Write($bytes, 0, $bytes.Length)
            $file.Flush($true)
        } finally { $file.Dispose() }
        [IO.File]::Move($temp, $Path)
    } finally {
        if ([IO.File]::Exists($temp)) { [IO.File]::Delete($temp) }
    }
}

function Get-Sha256([string]$Path) {
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Test-Hex($Value, [int]$Length) {
    return ($Value -is [string] -and $Value -match ('\A[0-9a-f]{' + $Length + '}\z'))
}

function Test-VersionOne($Value) {
    return (($Value -is [int] -or $Value -is [long]) -and $Value -eq 1)
}

function Test-Release($Release) {
    return ((Test-VersionOne $Release.schema) -and (Test-Hex $Release.revision 40) -and
        (Test-Hex $Release.source_sha256 64) -and (Test-Hex $Release.seed_sha256 64))
}

function Assert-RelativeName([string]$Name) {
    if (!$Name -or $Name -match '[\\<>:"|?*\x00-\x1f]') { throw 'Unsafe relative path in the offline package.' }
    foreach ($part in $Name.Split('/')) {
        if (!$part -or $part -match '[. ]$|~[0-9]+(?:\.|$)' -or
            $part -match '^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9\xB9\xB2\xB3]) *(\.|$)') {
            throw 'Unsafe relative path in the offline package.'
        }
    }
}

function Get-ModelInputs([string[]]$Keys, [string]$PackageRoot) {
    $locations = @{}
    foreach ($key in $Keys) {
        $name = [IO.Path]::GetFileName($models[$key])
        $folders = @(Join-Path $LocalRoot 'model-inputs')
        if ($PackageRoot) { $folders += [IO.Path]::Combine($PackageRoot, 'models') }
        foreach ($folder in $folders) {
            $null = Get-PlainItem $folder $true -Optional
            $file = Get-PlainItem ([IO.Path]::Combine($folder, $name)) $false -Optional
            if ($file -and $file.Name -ceq $name -and $file.Length -gt 0) {
                $locations[$key] = $file.FullName
                break
            }
        }
    }
    return $locations
}

function Assert-PackageFiles([string]$PackageRoot, [string[]]$Files, [string[]]$Keys, $ModelInputs) {
    $missing = @()
    foreach ($name in $Files) {
        $path = [IO.Path]::GetFullPath([IO.Path]::Combine($PackageRoot, $name))
        $parent = [IO.Path]::GetDirectoryName($path)
        if ($parent -ne $PackageRoot) { $null = Get-PlainItem $parent $true -Optional }
        $file = Get-PlainItem $path $false -Optional
        if (!$file -or $file.Length -eq 0) { $missing += "payload/$name" }
    }
    foreach ($key in $Keys) {
        if (!$ModelInputs.ContainsKey($key)) {
            $name = [IO.Path]::GetFileName($models[$key])
            $missing += "payload/models/$name or local model-inputs/$name"
        }
    }
    if ($missing.Count) { throw ('Offline package incomplete; missing: ' + ($missing -join ', ') + '. No downloads will be attempted.') }
}

function Open-VerifiedInput([string]$Path, [string]$Sha256) {
    $null = Get-PlainItem $Path $false
    $file = [IO.File]::Open($Path, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read)
    try {
        if ((Get-FileHash -InputStream $file -Algorithm SHA256).Hash -ne $Sha256) { throw "Offline package SHA-256 mismatch: $Path" }
        $file.Position = 0
        return $file
    } catch {
        $file.Dispose()
        throw
    }
}

function Expand-TeamSource([IO.Stream]$InputFile, [string]$Stage) {
    Add-Type -AssemblyName System.IO.Compression
    $zip = [IO.Compression.ZipArchive]::new($InputFile, [IO.Compression.ZipArchiveMode]::Read, $true)
    try {
        if ($zip.Entries.Count -gt 20000) { throw 'source.zip has too many entries.' }
        $seen = [Collections.Generic.Dictionary[string,object]]::new([StringComparer]::OrdinalIgnoreCase)
        $plan = [Collections.Generic.List[object]]::new()
        $total = 0L
        foreach ($entry in $zip.Entries) {
            $raw = $entry.FullName
            $directory = $raw.EndsWith('/')
            $name = if ($directory) { $raw.Substring(0, $raw.Length - 1) } else { $raw }
            Assert-RelativeName $name
            if ($name -cne 'RGBMoCap' -and !$name.StartsWith('RGBMoCap/', [StringComparison]::Ordinal)) {
                throw 'source.zip must contain only the RGBMoCap/ source directory.'
            }
            if (!$directory -and $name -ceq 'RGBMoCap') { throw 'RGBMoCap/ must be a directory in source.zip.' }
            $mode = ($entry.ExternalAttributes -shr 16) -band 0xf000
            if (($entry.ExternalAttributes -band 0x400) -or ($mode -ne 0 -and
                $mode -ne $(if ($directory) { 0x4000 } else { 0x8000 }))) {
                throw 'source.zip contains a link or unsupported entry type.'
            }
            if ($name -match '^RGBMoCap/(?:\.git|\.setup|runtime(?:_[^/]+)?|config|cache|models|projects|character_scenes|model-inputs|SETUP_RECEIPT\.json|\.rgbmocap-team[^/]*)(?:/|$)') {
                throw 'source.zip must not contain installed runtimes, models, settings or user data.'
            }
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
                $lastSlash = $parent.LastIndexOf('/')
                $parent = if ($lastSlash -ge 0) { $parent.Substring(0, $lastSlash) } else { '' }
                $explicit = $false
            }
            $target = [IO.Path]::GetFullPath((Join-Path $Stage $name))
            if (!$target.StartsWith($Stage + '\', [StringComparison]::OrdinalIgnoreCase)) { throw 'source.zip path escapes local staging.' }
            $plan.Add(@{Entry=$entry; Path=$target; Directory=$directory})
        }
        foreach ($source in $sourceFiles) {
            $required = 'RGBMoCap/' + $source
            if (!$seen.ContainsKey($required) -or $seen[$required].Directory -or $seen[$required].Name -cne $required) {
                throw "source.zip is missing RGBMoCap/$source."
            }
        }
        foreach ($row in $plan) {
            if ($row.Directory) { $null = [IO.Directory]::CreateDirectory($row.Path); continue }
            $null = [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($row.Path))
            $output = [IO.File]::Open($row.Path, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
            try {
                $inputStream = $row.Entry.Open()
                try {
                    $buffer = New-Object byte[] 65536
                    $left = $row.Entry.Length
                    while (($count = $inputStream.Read($buffer, 0, $buffer.Length)) -gt 0) {
                        $left -= $count
                        if ($left -lt 0) { throw 'source.zip contains an entry of unexpected length.' }
                        $output.Write($buffer, 0, $count)
                    }
                    if ($left -ne 0) { throw 'source.zip contains a truncated entry.' }
                } finally { $inputStream.Dispose() }
            } finally { $output.Dispose() }
        }
    } finally { $zip.Dispose() }
}

# Check for missing seed files before setup copies caches. The official offline
# bootstrap also verifies every file hash and enforces its dependency allowlist.
function Get-SeedPythonHash([string]$SeedRoot, [IO.Stream]$Manifest) {
    if ($Manifest.Length -gt 16MB) { throw 'offline-seed.json is too large.' }
    $reader = [IO.StreamReader]::new($Manifest, [Text.Encoding]::UTF8, $true, 4096, $true)
    try { $seed = $reader.ReadToEnd() | ConvertFrom-Json } finally { $reader.Dispose() }
    if (!(Test-VersionOne $seed.schema) -or !$seed.files) { throw 'Invalid offline-seed.json.' }
    $parents = @{}
    $bootstrap = $null
    foreach ($row in $seed.files) {
        $name = $row.path
        if ($name -isnot [string] -or $name -cnotmatch '\A(?:\.setup|assets)/[a-zA-Z0-9_.+/() -]+\z') { throw 'Invalid offline seed path.' }
        Assert-RelativeName $name
        $path = Join-Path $SeedRoot $name
        $parent = [IO.Path]::GetDirectoryName($path)
        while (!$parents.ContainsKey($parent) -and $parent -ne $SeedRoot) {
            if (!(Get-PlainItem $parent $true -Optional)) { throw "Offline package incomplete; missing a directory for seed/$name." }
            $parents[$parent] = $true
            $parent = [IO.Path]::GetDirectoryName($parent)
        }
        $file = Get-PlainItem $path $false -Optional
        if (!$file) { throw "Offline package incomplete; missing: seed/$name." }
        if ($file.Length -ne $row.size) { throw "Offline seed file size mismatch: seed/$name." }
        if ($name -ceq $managedPython) {
            if ($bootstrap -or !(Test-Hex $row.sha256 64)) { throw 'Invalid offline seed pin for the managed Python.' }
            $bootstrap = $row.sha256
        }
    }
    if (!$bootstrap) { throw "Offline package incomplete; missing seed entry: $managedPython." }
    return $bootstrap
}

function Confirm-OwnedApp($Owner) {
    if ($Owner.application -cne 'RGBMoCapTeam' -or !(Test-Release $Owner) -or !(Test-Hex $Owner.python_sha256 64)) {
        throw 'Local app ownership could not be verified. Existing files were preserved.'
    }
    foreach ($relative in $sourceFiles) {
        $path = Join-Path $app $relative
        Confirm-DirectoryPath ([IO.Path]::GetDirectoryName($path))
        $null = Get-PlainItem $path $false
        $property = $Owner.sources.PSObject.Properties[$relative]
        if (!$property -or !(Test-Hex $property.Value 64) -or (Get-Sha256 $path) -ne $property.Value) {
            throw "The pinned local source changed: $relative. Existing files were preserved."
        }
    }
}

function Get-RuntimeProof($Owner) {
    $setup = Join-Path $app '.setup'
    if (!(Get-PlainItem $setup $true -Optional)) { return }
    foreach ($name in @('git-sync.pending', 'git-promotion.json')) {
        if (Get-PlainItem (Join-Path $setup $name) $false -Optional) { return }
    }
    $seedId = Get-PlainItem (Join-Path $setup 'offline-seed.identity') $false -Optional
    $state = Get-PlainItem (Join-Path $setup 'git-runtime-state.json') $false -Optional
    $receipt = Get-PlainItem (Join-Path $app 'SETUP_RECEIPT.json') $false -Optional
    if (!$seedId -or !$state -or !$receipt) { return }
    if ($seedId.Length -gt 128 -or (Get-Content -LiteralPath $seedId.FullName -Raw).Trim() -ne $Owner.seed_sha256) {
        throw 'The local runtime was not installed from the pinned offline seed.'
    }
    $pins = Read-JsonFile (Join-Path $app 'installer/runtime-lock.json') 16MB
    $bootstrap = Join-Path $setup 'bootstrap-git'
    $null = Get-PlainItem $bootstrap $true
    $derivedPath = Join-Path $bootstrap 'runtime-lock.json'
    $derived = Read-JsonFile $derivedPath 16MB
    $proof = Read-JsonFile $receipt.FullName
    $status = Read-JsonFile $state.FullName 64MB
    # The installer rebuilds its bundled wheels and derives a new lock ID.
    if (!(Test-VersionOne $proof.schema) -or !(Test-Hex $derived.id 64) -or $proof.id -cne $derived.id -or
        $proof.version -cne $pins.version -or $derived.version -cne $pins.version -or
        $proof.models_included -isnot [bool] -or $proof.models_included -or !$status.support_inventory.Count) {
        throw 'The local managed runtime receipt is not valid.'
    }
    foreach ($key in $contracts.Keys) {
        if ($status.$key -cne $Owner.sources.PSObject.Properties[$contracts[$key]].Value) {
            throw 'The local runtime does not match the pinned source dependencies.'
        }
    }
    foreach ($key in $groups.Keys) {
        $null = Get-PlainItem (Join-Path $app $groups[$key]) $true
        if (!(Test-Hex $proof.group_ids.$key 64) -or $proof.runtimes.$key.profile -cne $key -or
            $proof.runtimes.$key.checked_files -le 0) { throw "The local runtime was not verified: $key." }
    }
    $null = Get-PlainItem (Join-Path $app 'runtime_character') $true
    $null = Get-PlainItem $python $false
    if ((Get-Sha256 $python) -ne $Owner.python_sha256) { throw 'The local Python does not match the pinned offline runtime.' }
    return @{schema=1; revision=$Owner.revision; receipt_sha256=(Get-Sha256 $receipt.FullName);
        state_sha256=(Get-Sha256 $state.FullName); derived_lock_sha256=(Get-Sha256 $derivedPath)}
}

function Invoke-FixedProcess([string]$Executable, [string[]]$Arguments, [switch]$Capture) {
    # All argument values are fixed tokens or absolute filenames (never end in a backslash).
    # Build an explicit Windows argv string to avoid PowerShell 5.1 native argument rewriting.
    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = $Executable
    $start.Arguments = ($Arguments | ForEach-Object { '"' + $_ + '"' }) -join ' '
    $start.WorkingDirectory = $app
    $start.UseShellExecute = $false
    if ($Capture) {
        $start.RedirectStandardOutput = $true
        $start.RedirectStandardError = $true
        $start.StandardOutputEncoding = [Text.Encoding]::UTF8
        $start.StandardErrorEncoding = [Text.Encoding]::UTF8
        $start.CreateNoWindow = $true
        $start.EnvironmentVariables['UV_OFFLINE'] = '1'
        $start.EnvironmentVariables['HF_HUB_OFFLINE'] = '1'
        $start.EnvironmentVariables['TRANSFORMERS_OFFLINE'] = '1'
    }
    $process = [Diagnostics.Process]::Start($start)
    try {
        if ($Capture) {
            $out = $process.StandardOutput.ReadToEndAsync()
            $err = $process.StandardError.ReadToEndAsync()
        }
        $process.WaitForExit()
        if ($Capture) { return @{Code=$process.ExitCode; Out=$out.Result; Err=$err.Result} }
        return $process.ExitCode
    } finally { $process.Dispose() }
}

function Invoke-ModelCli([string[]]$Arguments) {
    $run = Invoke-FixedProcess $python (@('-I', '-X', 'utf8', '-u', '-B', (Join-Path $app 'cli_boot.py'), 'models') + $Arguments + '--json') -Capture
    try { $result = $run.Out | ConvertFrom-Json } catch { $result = $null }
    if ($run.Code -ne 0 -or !(Test-VersionOne $result.schema_version) -or $result.ok -isnot [bool] -or !$result.ok) {
        $detail = if ($result.error) { $result.error } elseif ($run.Err) { $run.Err.Trim() } else { "exit $($run.Code)" }
        throw ('RGB MoCap model CLI failed: ' + $detail)
    }
    return $result
}

function Get-MissingModels {
    $result = Invoke-ModelCli @('list', '--workflow', 'gvhmr')
    foreach ($key in $models.Keys) {
        $rows = @($result.models | Where-Object { $_.key -ceq $key })
        if ($rows.Count -ne 1 -or $rows[0].ready -isnot [bool]) { throw "Invalid model status for GVHMR input: $key." }
        if (!$rows[0].ready) { $key }
    }
}

function Resolve-PendingSmplx {
    $journal = Join-Path $app $smplxFile
    if (!(Get-PlainItem $journal $false -Optional)) { return }
    $record = Read-JsonFile $journal
    if (!(Test-VersionOne $record.schema) -or !(Test-Hex $record.sha256 64)) { throw 'Invalid SMPL-X import record; files were preserved.' }
    $target = Join-Path $app ('models/' + $models['smplx'])
    Confirm-DirectoryPath ([IO.Path]::GetDirectoryName($target))
    $file = Get-PlainItem $target $false -Optional
    if ($file -and (Get-Sha256 $file.FullName) -ne $record.sha256) {
        throw "SMPL-X import was interrupted. Move the incomplete file aside yourself, then retry: $target"
    }
    [IO.File]::Delete($journal)
}

function Add-BodyModels([string[]]$Keys, $Inputs) {
    foreach ($key in $Keys) {
        $target = Join-Path $app ('models/' + $models[$key])
        $parent = [IO.Path]::GetDirectoryName($target)
        Confirm-DirectoryPath $parent
        # The upstream CLI refuses an already-ready model without --replace, but
        # may overwrite an unready file; also protect its receipt/license paths.
        foreach ($path in @($target, ($target + '.receipt.json'))) {
            if (Get-PlainItem $path $false -Optional) { throw "Existing model data was preserved. Move it aside yourself and retry: $path" }
        }
        if ($key -ne 'smplx') {
            $license = Get-PlainItem (Join-Path $parent 'LICENSE.txt') $false -Optional
            $inputLicense = Get-PlainItem (Join-Path ([IO.Path]::GetDirectoryName($Inputs[$key])) 'LICENSE.txt') $false -Optional
            if ($license -and $inputLicense) { throw "Existing model license was preserved: $($license.FullName)" }
        }
    }
    foreach ($key in $Keys) {
        $file = $Inputs[$key]
        Write-Host "Importing authorized GVHMR input: $([IO.Path]::GetFileName($file))"
        if ($key -eq 'smplx') {
            # Unlike the four pinned checkpoints, upstream copies SMPL-X directly
            # to its final name. Do not accept a partial copy on an interrupted run.
            Write-NewJson (Join-Path $app $smplxFile) @{schema=1; sha256=(Get-Sha256 $file)}
        }
        $result = Invoke-ModelCli @('import', $key, $file)
        if ($result.key -cne $key) { throw "RGB MoCap CLI did not confirm import: $key." }
        if ($key -eq 'smplx') { Resolve-PendingSmplx }
    }
}

$lock = $null
$seedStream = $null
$stage = $null
try {
    if (!$DistributionRoot) { $DistributionRoot = Split-Path -Parent $PSScriptRoot }
    if ($LocalRoot -notmatch '^[a-zA-Z]:[\\/]' -or $LocalRoot -match '["*?]') { throw 'LocalRoot must be an absolute path on a local fixed disk.' }
    $LocalRoot = [IO.Path]::GetFullPath($LocalRoot).TrimEnd('\')
    $driveRoot = [IO.Path]::GetPathRoot($LocalRoot + '\')
    if ($LocalRoot + '\' -eq $driveRoot -or [IO.DriveInfo]::new($driveRoot).DriveType -ne [IO.DriveType]::Fixed) {
        throw 'Choose an app directory on a local fixed disk, not a disk root or a share.'
    }
    Confirm-DirectoryPath $LocalRoot
    $app = Join-Path $LocalRoot 'app'
    $python = Join-Path $app 'runtime/python.exe'
    $payload = [IO.Path]::Combine([IO.Path]::GetFullPath($DistributionRoot), 'payload')
    if ($LocalRoot -eq $payload -or $LocalRoot.StartsWith($payload + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw 'The local installation must not be inside the distribution payload.'
    }

    # Missing first-run inputs must not create an app or local root. Re-check app
    # ownership after locking, as another launcher may have just installed it.
    if (!(Get-PlainItem $app $true -Optional)) {
        $null = Get-PlainItem $payload $true -Optional
        $inputs = Get-ModelInputs @($models.Keys) $payload
        Assert-PackageFiles $payload @('release.json', 'source.zip', 'seed/offline-seed.json') @($models.Keys) $inputs
    }
    $null = [IO.Directory]::CreateDirectory($LocalRoot)
    $lockPath = Join-Path $LocalRoot '.team-launch.lock'
    $null = Get-PlainItem $lockPath $false -Optional
    try { $lock = [IO.File]::Open($lockPath, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None) }
    catch [IO.IOException] { throw 'Another Team RGB MoCap launcher is working, or the local lock cannot be opened. Try again after it finishes.' }

    $ownerPath = Join-Path $app $ownerFile
    $completionPath = Join-Path $app $runtimeFile
    # These are only strings; a ready install must not resolve/access an
    # unavailable share or mapped drive to locate its offline seed.
    $seedRoot = [IO.Path]::Combine($payload, 'seed')
    $seedPath = [IO.Path]::Combine($seedRoot, 'offline-seed.json')
    if (!(Get-PlainItem $app $true -Optional)) {
        $release = Read-JsonFile (Join-Path $payload 'release.json')
        if (!(Test-Release $release)) { throw 'Invalid payload/release.json: expected schema 1, a 40-digit revision and two SHA-256 hashes.' }
        $seedStream = Open-VerifiedInput $seedPath $release.seed_sha256
        $pythonHash = Get-SeedPythonHash $seedRoot $seedStream
        $sourceZip = Open-VerifiedInput (Join-Path $payload 'source.zip') $release.source_sha256
        try {
            $stage = Join-Path $LocalRoot ('.team-stage-' + [Guid]::NewGuid().ToString('N'))
            $null = [IO.Directory]::CreateDirectory($stage)
            Expand-TeamSource $sourceZip $stage
        } finally { $sourceZip.Dispose() }
        $stagedApp = Join-Path $stage 'RGBMoCap'
        $sourceHashes = @{}
        foreach ($name in $sourceFiles) { $sourceHashes[$name] = Get-Sha256 (Join-Path $stagedApp $name) }
        Write-NewJson (Join-Path $stagedApp $ownerFile) @{
            schema=1; application='RGBMoCapTeam'; revision=$release.revision; source_sha256=$release.source_sha256
            seed_sha256=$release.seed_sha256; python_sha256=$pythonHash; sources=$sourceHashes
        }
        [IO.Directory]::Move($stagedApp, $app)
    }
    if (!(Get-PlainItem $ownerPath $false -Optional)) {
        throw "Existing app does not belong to the Team launcher; it was not changed: $app"
    }
    $owner = Read-JsonFile $ownerPath
    Confirm-OwnedApp $owner
    $completion = if (Get-PlainItem $completionPath $false -Optional) { Read-JsonFile $completionPath }
    $proof = Get-RuntimeProof $owner
    if ($completion) {
        if (!$proof -or !(Test-VersionOne $completion.schema) -or $completion.revision -ne $owner.revision -or
            $completion.receipt_sha256 -cne $proof.receipt_sha256 -or $completion.state_sha256 -cne $proof.state_sha256 -or
            $completion.derived_lock_sha256 -cne $proof.derived_lock_sha256) {
            throw 'The pinned local runtime is incomplete or changed. Ask the team maintainer for offline repair; existing data was preserved.'
        }
    } else {
        if (!$proof) {
            if (!$seedStream) {
                $null = Get-PlainItem $payload $true -Optional
                $inputs = Get-ModelInputs @($models.Keys) $payload
                Assert-PackageFiles $payload @('release.json', 'seed/offline-seed.json') @($models.Keys) $inputs
                $release = Read-JsonFile (Join-Path $payload 'release.json')
                if (!(Test-Release $release) -or $release.revision -ne $owner.revision -or
                    $release.source_sha256 -ne $owner.source_sha256 -or $release.seed_sha256 -ne $owner.seed_sha256) {
                    throw 'Use the original approved offline bundle to resume this pinned local install. A new release will not overwrite it.'
                }
                $seedStream = Open-VerifiedInput $seedPath $owner.seed_sha256
                $null = Get-SeedPythonHash $seedRoot $seedStream
            }
            Write-Host "Installing pinned RGB MoCap revision $($owner.revision) offline. This can take a while."
            $installer = Join-Path $app 'tools/offline_bootstrap.ps1'
            $windowsPowerShell = Join-Path $env:SystemRoot 'System32/WindowsPowerShell/v1.0/powershell.exe'
            $code = Invoke-FixedProcess $windowsPowerShell @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $installer, $seedRoot)
            if ($code -ne 0) { throw "Offline setup failed (exit $code). See the message above; retry with the same approved bundle." }
            $proof = Get-RuntimeProof $owner
            if (!$proof) { throw 'Offline setup did not produce a completed managed runtime.' }
        } else {
            # Covers an interruption after installer commit but before first-launch
            # preferences were created. The original helper uses exclusive creation.
            $code = Invoke-FixedProcess $python @('-I', '-X', 'utf8', '-B', (Join-Path $app 'tools/prime_offline_body.py'))
            if ($code -ne 0) { throw 'Could not prepare the GVHMR defaults. Existing settings were not replaced.' }
        }
        Write-NewJson $completionPath $proof
    }

    foreach ($key in $models.Keys) {
        $target = Join-Path $app ('models/' + $models[$key])
        Confirm-DirectoryPath ([IO.Path]::GetDirectoryName($target))
        $null = Get-PlainItem $target $false -Optional
    }
    Resolve-PendingSmplx
    $missing = @(Get-MissingModels)
    if ($missing.Count) {
        # Prefer authorized personal inputs for an existing app without requiring
        # a share visit. Never use weights from a mismatched release to repair it.
        $inputs = Get-ModelInputs $missing ''
        if ($inputs.Count -lt $missing.Count) {
            $null = Get-PlainItem $payload $true -Optional
            Assert-PackageFiles $payload @('release.json') @() @{}
            $release = Read-JsonFile (Join-Path $payload 'release.json')
            if (!(Test-Release $release) -or $release.revision -ne $owner.revision -or
                $release.source_sha256 -ne $owner.source_sha256 -or $release.seed_sha256 -ne $owner.seed_sha256) {
                throw 'Supply the missing authorized weights in local model-inputs, or use the original approved bundle for this pinned app.'
            }
            $inputs = Get-ModelInputs $missing $payload
        }
        Assert-PackageFiles $payload @() $missing $inputs
        Add-BodyModels $missing $inputs
        $missing = @(Get-MissingModels)
        if ($missing.Count) { throw ('GVHMR body inputs not ready: ' + ($missing -join ', ')) }
    }
    Write-Host 'READY: GVHMR body models (5/5).'
} catch {
    [Console]::Error.WriteLine('Team RGB MoCap: ' + $_.Exception.Message)
    exit 1
} finally {
    if ($seedStream) { $seedStream.Dispose() }
    if ($stage -and [IO.Directory]::Exists($stage)) {
        try { [IO.Directory]::Delete($stage, $true) } catch { Write-Warning 'Could not remove this run''s temporary source stage.' }
    }
    if ($lock) { $lock.Dispose() }
}

if (!$PrepareOnly) {
    try {
        # Match RGBMoCap.cmd: the managed registry expects python.exe, not pythonw.exe.
        exit (Invoke-FixedProcess $python @('-I', '-X', 'utf8', '-u', '-B', (Join-Path $app 'launch_source.py')))
    } catch {
        [Console]::Error.WriteLine('Team RGB MoCap could not launch: ' + $_.Exception.Message)
        exit 1
    }
}
exit 0
