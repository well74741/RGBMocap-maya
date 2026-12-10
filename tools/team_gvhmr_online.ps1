#requires -Version 5.1
<#
.SYNOPSIS
    Prepare or launch the separate Team GVHMR online app.
.PARAMETER DistributionRoot
    Share directory containing RGBMoCap-Desktop (or RGBMoCap-Desktop itself).
    Defaults to the parent of the directory containing this script (tools).
    The only payload used is RGBMoCap-Desktop/payload/source.zip, on fresh setup.
.PARAMETER LocalRoot
    Dedicated local fixed-disk QA root; defaults to %LOCALAPPDATA%\RGBMoCapTeamOnlineGVHMR.
    The app lives in its app subdirectory; keep authorized inputs in model-inputs.
.PARAMETER PrepareOnly
    Prepare and validate without opening RGBMoCap or the file picker. Network approval
    is still required on first setup. Supply your own authorized SMPLX_NEUTRAL.npz locally.
#>
[CmdletBinding()]
param([string]$DistributionRoot, [string]$LocalRoot, [switch]$PrepareOnly,
      [switch]$BodyEdition, [string]$ReleaseRevision, [string]$ReleaseSha256)
$ErrorActionPreference = 'Stop'

$revision = 'b7ce9960f79711250547faba7b4c7c7a103dd0f2'
$sourceSha = 'ffcb004214e487cb270886b089ec0f69e79e7496141875e5fce050594c6ae125'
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

function Read-State([string]$Path, [string]$Kind) {
    $item = Get-PlainItem $Path $false -Optional
    if (!$item) { return }
    if ($item.Length -gt 4096) { throw "Invalid Team GVHMR Online record: $Path" }
    $record = Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($record.schema -isnot [int] -or $record.schema -ne 1 -or $record.kind -cne $Kind -or
        $record.operator_sid -cne $operatorSid -or $record.revision -cne $revision -or $record.source_sha256 -cne $sourceSha) {
        throw "Record does not match this operator and pinned release: $Path. Existing data was preserved."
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
    Write-Host "SMPL-X v1.1 is not downloaded here. Obtain your own authorized $bodyName from $bodySite"
    Write-Host 'YES authorizes network setup in this local app (including retries); it does not accept any upstream terms.'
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
    foreach ($key in $names.Keys) {
        $file = $names[$key]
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
        } catch {
            Write-Warning ("Cannot use shared $file; the official installer will handle this component: " + $_.Exception.Message)
        } finally {
            if ($temporary -and [IO.File]::Exists($temporary)) { [IO.File]::Delete($temporary) }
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
                return (Get-PlainItem $path $false).FullName
            }
        } finally { $dialog.Dispose() }
    }
    throw "SMPL-X was not imported. Put your authorized file at $LocalRoot\model-inputs\$bodyName and retry. Official download: $bodySite"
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
    $ownerName = '.rgbmocap-team-gvhmr-online-owner.json'
    $approvalName = '.rgbmocap-team-gvhmr-online-approved.json'
    $approval = Join-Path $app $approvalName
    $ready = Join-Path $app '.rgbmocap-team-gvhmr-online-ready.json'
    $python = Join-Path $app 'runtime/python.exe'
    if (!(Get-PlainItem $app $true -Optional)) {
        Confirm-OnlineSetup
        Install-PinnedSource
    }
    if (!(Read-State (Join-Path $app $ownerName) 'owner')) {
        throw "Not a Team GVHMR Online-managed app: $app. Existing files were preserved."
    }
    $approved = Read-State $approval 'network-approved'
    if (Read-State $ready 'ready') {
        if (!$approved -or !(Test-RuntimeReady)) {
            throw "The prepared app has incomplete local state: $app. Ask the maintainer; no repair downloads were attempted."
        }
    } else {
        if (!$approved) {
            Confirm-OnlineSetup
            Write-State $approval 'network-approved'
        }
        if (!(Test-RuntimeReady)) {
            $tempDir = Join-Path $LocalRoot 'tmp'
            $null = Get-PlainItem $tempDir $true -Optional
            $null = [IO.Directory]::CreateDirectory($tempDir)
            Use-SharedSupportCache (Get-TeamDesktopRoot) $app
            $installArgs = if ($BodyEdition) { '--verify-all --profile gvhmr-body' } else { '--verify-all' }
            $edition = if ($BodyEdition) { 'GVHMR body' } else { 'original base' }
            Write-Host "Installing the $edition runtime online (not downloading any body model)..."
            $code = Invoke-AppBatch 'install.cmd' $installArgs $tempDir
            if ($code -ne 0 -or !(Test-RuntimeReady)) {
                throw "install.cmd did not complete (exit $code). Check $app\.setup\logs and rerun the Team launcher."
            }
        }
        $defaultTool = 'tools/prime_offline_body.py'
        $null = Get-PlainItem (Join-Path $app $defaultTool) $false
        $config = Join-Path $app 'config'
        $null = Get-PlainItem $config $true -Optional
        if (!(Get-PlainItem (Join-Path $config 'local.json') $false -Optional)) {
            $code = (Invoke-AppProcess $python "-I -X utf8 -B $defaultTool").Code
            if ($code -ne 0) { throw "Could not initialize GVHMR body defaults (exit $code)." }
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
        $missing = @(Get-MissingModels)
        foreach ($key in $missing) {
            $target = Join-Path $app ('models/' + $models[$key])
            if ((Get-PlainItem $target $false -Optional) -or (Get-PlainItem ($target + '.receipt.json') $false -Optional)) {
                throw "Existing model or receipt was preserved: $target. Verify it in Model Manager or move it aside yourself and retry."
            }
        }
        foreach ($key in $missing) {
            if ($key -ceq 'smplx') {
                $file = Find-AuthorizedBody
                # The pinned CLI copies SMPL-X directly to its final name. Detect an
                # interrupted copy rather than treating a large partial file as ready.
                Write-State $bodyJournal 'smplx-import-pending' (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash
                Write-Host 'Importing your authorized SMPL-X file locally...'
                $result = Invoke-ModelCli ('import smplx "{0}"' -f $file)
                if ($result.key -cne $key -or !(Get-PlainItem $bodyTarget $false -Optional)) { throw 'SMPL-X import was not confirmed.' }
                Resolve-BodyImport
            } else {
                Write-Host "Downloading public GVHMR model: $key"
                $result = Invoke-ModelCli "download $key"
                if ($result.key -cne $key) { throw "Download was not confirmed: $key" }
            }
        }
        if ($missing.Count -and @(Get-MissingModels).Count) { throw 'Not all five GVHMR body inputs are ready. Rerun the Team launcher.' }
        Write-State $ready 'ready'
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
