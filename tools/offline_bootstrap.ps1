param(
    [Parameter(Position=0)][string]$SeedRoot,
    [switch]$CheckOnly
)
$ErrorActionPreference = 'Stop'
if (!$SeedRoot) {
    Write-Host 'Usage: Install_Offline.cmd "D:\path\to\trusted-offline-seed" [-CheckOnly]'
    exit 2
}

function PlainItem([string]$path, [bool]$directory) {
    $item = Get-Item -LiteralPath $path -Force
    if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $item.PSIsContainer -ne $directory) {
        throw ('Expected a regular file or directory: ' + $path)
    }
    return $item
}

function Sha([string]$path) {
    return (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
}

$root = (PlainItem (Split-Path -Parent $PSScriptRoot) $true).FullName
$drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($root))
if ($drive.DriveType -ne [IO.DriveType]::Fixed) {
    throw 'Extract RGBMoCap into a writable directory on a local fixed disk before installing.'
}
$seed = (PlainItem $SeedRoot $true).FullName
$manifestFile = (PlainItem (Join-Path $seed 'offline-seed.json') $false)
if ($manifestFile.Length -gt 16777216) { throw 'Offline seed manifest is too large.' }
$manifestHash = Sha $manifestFile.FullName
$manifest = Get-Content -LiteralPath $manifestFile.FullName -Encoding UTF8 -Raw | ConvertFrom-Json
if ($manifest.schema -ne 1 -or !$manifest.files) { throw 'Unexpected offline seed format.' }
$settings = @{}
foreach ($name in @('installer/runtime-lock.json', 'installer/git-support-lock.json', 'installer/external-assets.json')) {
    $lockPath = Join-Path $root $name
    if ((Sha $lockPath) -ne $manifest.contract.$name) { throw ('The seed is for different installer pins: ' + $name) }
    $settings[$name] = Get-Content -LiteralPath $lockPath -Encoding UTF8 -Raw | ConvertFrom-Json
}
$runtime = $settings['installer/runtime-lock.json']
$support = $settings['installer/git-support-lock.json']
$assets = $settings['installer/external-assets.json']
$pins = @{}
$pins['.setup/bootstrap-git/uv.exe'] = @{sha256=$runtime.uv_sha256; size=$null}
$pins['.setup/bootstrap-git/support-downloads/blender-4.5.0.zip'] = @{sha256=$support.blender.sha256; size=$support.blender.bytes}
$pins['.setup/bootstrap-git/support-downloads/ffmpeg-7.1.1.zip'] = @{sha256=$support.ffmpeg.sha256; size=$support.ffmpeg.bytes}
$homes = @($runtime.groups | ForEach-Object { '.setup/python/cpython-' + $_.python + '-windows-x86_64-none/' } | Sort-Object -Unique)
foreach ($group in $runtime.groups) {
    foreach ($pkg in $group.packages) {
        if ($pkg.url) {
            $key = '.setup/downloads/' + $pkg.sha256 + '/' + $pkg.filename
            $pins[$key] = @{sha256=$pkg.sha256; size=$pkg.bytes}
        }
    }
}
foreach ($asset in $assets.files) {
    $pins['assets/' + $asset.path] = @{sha256=$asset.sha256; size=$asset.bytes}
}

$setup = Join-Path $root '.setup'
$marker = Join-Path $setup 'offline-seed.identity'
$retry = Test-Path -LiteralPath $setup
if (!$CheckOnly -and $retry) {
    PlainItem $setup $true | Out-Null
    if (!(Test-Path -LiteralPath $marker -PathType Leaf) -or
        (Get-Content -LiteralPath (PlainItem $marker $false).FullName -Raw).Trim() -ne $manifestHash) {
        throw 'Existing setup data was preserved. Use a fresh local source directory, or retry with the same offline seed.'
    }
}
if (!$CheckOnly -and !$retry -and (Test-Path -LiteralPath (Join-Path $root 'SETUP_RECEIPT.json'))) {
    throw 'An existing installation was preserved. Use a separate local source directory for the offline install.'
}
if (!$CheckOnly -and !$retry) {
    $cacheBytes = ($manifest.files | Where-Object { $_.path -clike '.setup/*' } | Measure-Object -Property size -Sum).Sum
    if ($drive.AvailableFreeSpace -lt ($runtime.fresh_free_bytes_required + $cacheBytes)) {
        throw 'Insufficient free space for the pinned runtime install and copied cache. Choose another local disk (45 GiB free recommended).'
    }
}

# Only copy the exact manifest allowlist from a trusted seed; no directories are
# mirrored. Official wheels, uv and archives additionally match the source pins.
$seen = @{}
$dirs = @{}
$files = @()
$stage = $null
try {
    foreach ($row in $manifest.files) {
        $name = [string]$row.path
        if ($name -notmatch '^[a-zA-Z0-9_.+/() -]+$' -or $name.StartsWith('/') -or
            @($name.Split('/') | Where-Object { $_ -in @('', '.', '..') -or $_ -match '[. ]$' }).Count -or
            $seen.ContainsKey($name) -or $row.sha256 -cnotmatch '^[0-9a-f]{64}$' -or $row.size -lt 0) {
            throw ('Invalid offline input: ' + $name)
        }
        $matchingHomes = @($homes | Where-Object { $name.StartsWith($_, [StringComparison]::Ordinal) })
        if ($pins.ContainsKey($name)) {
            $pin = $pins[$name]
            if ($row.sha256 -cne $pin.sha256 -or ($null -ne $pin.size -and $row.size -ne $pin.size)) {
                throw ('The seed disagrees with the locked input: ' + $name)
            }
        } elseif (!$matchingHomes.Count) {
            throw ('Unexpected file in the offline seed: ' + $name)
        }
        $seen[$name] = $true
        $files += $row
    }
    foreach ($name in @($pins.Keys) + @($homes | ForEach-Object { $_ + 'python.exe' })) {
        if (!$seen.ContainsKey($name)) { throw ('Missing offline seed entry (no download fallback): ' + $name) }
    }
    if (!$CheckOnly -and !$retry) {
        $stage = Join-Path $root ('.offline-stage-' + [Guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $stage | Out-Null
    }
    Write-Host ('Checking ' + $files.Count + ' offline inputs; no internet requests are made.')
    foreach ($row in $files) {
        $name = [string]$row.path
        $cached = $name.StartsWith('.setup/', [StringComparison]::Ordinal)
        $origin = if ($retry -and !$CheckOnly -and $cached) { $root } else { $seed }
        $source = Join-Path $origin $name
        $parent = Split-Path -Parent $source
        while ($parent -ne $origin) {
            if ($dirs.ContainsKey($parent)) { break }
            PlainItem $parent $true | Out-Null
            $dirs[$parent] = $true
            $parent = Split-Path -Parent $parent
        }
        $inputFile = PlainItem $source $false
        if ($inputFile.Length -ne $row.size) { throw ('Offline file size mismatch: ' + $name) }
        if ($stage -and $cached) {
            $target = Join-Path $stage $name
            [IO.Directory]::CreateDirectory((Split-Path -Parent $target)) | Out-Null
            [IO.File]::Copy($source, $target, $false)
        } else { $target = $source }
        if ((Sha $target) -cne $row.sha256) { throw ('Offline file hash mismatch: ' + $name) }
    }
    if ($CheckOnly) {
        Write-Host 'PASS: all offline seed inputs verify. No installation was performed.'
        exit 0
    }
    if ($stage) {
        Set-Content -LiteralPath (Join-Path $stage '.setup/offline-seed.identity') -Value $manifestHash -Encoding ASCII
        [IO.Directory]::Move((Join-Path $stage '.setup'), $setup)
    }
} finally {
    if ($stage -and (Test-Path -LiteralPath $stage)) {
        $directory = PlainItem $stage $true
        if ($directory.Parent.FullName -eq $root -and $directory.Name -match '^\.offline-stage-[a-f0-9]{32}$') {
            Remove-Item -LiteralPath $stage -Recurse -Force
        }
    }
}

$managed = '.setup/python/cpython-3.10.22-windows-x86_64-none/python.exe'
if (!$seen.ContainsKey($managed)) { throw 'Expected the pinned bootstrap Python in the offline seed.' }
$python = Join-Path $root $managed
$env:UV_OFFLINE = '1'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
& $python -I -X utf8 -B (Join-Path $root 'tools/git_managed_install.py') --offline --assets-root (Join-Path $seed 'assets')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $python -I -X utf8 -B (Join-Path $root 'tools/prime_offline_body.py')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host 'Offline runtime installed. Import the five authorized GVHMR body files locally, then open RGBMoCap.cmd.'
exit 0
