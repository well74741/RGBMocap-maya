#requires -Version 5.1
<#
    Remove local Team RGB MoCap data on this machine.

    Never touches the team share, and never deletes anything outside the known
    per-user install roots. Levels:
      A  download caches only: the install keeps working.
      B  caches and models: the program keeps working; GEM-X re-imports models
         from the share next time it is used.
      C  everything, including projects and scenes in the app folder.
#>
[CmdletBinding()]
param(
    [ValidateSet('A', 'B', 'C')][string]$Level,
    [switch]$Yes,
    [switch]$ListOnly,
    [string[]]$Root
)

$ErrorActionPreference = 'Stop'
# The launcher reads this output from a redirected file; keep it UTF-8.
if ([Console]::IsOutputRedirected) { [Console]::OutputEncoding = New-Object Text.UTF8Encoding($false) }

function Get-SavedBodyRoot {
    # Chosen in the launcher before the first install (RGBMoCapTeam-location.json).
    try {
        $file = Join-Path $env:LOCALAPPDATA 'RGBMoCapTeam-location.json'
        $saved = (Get-Content -LiteralPath $file -Raw -Encoding UTF8 | ConvertFrom-Json).gvhmr_body
        if ($saved -and [IO.Path]::IsPathRooted([string]$saved)) { return [string]$saved }
    } catch { }
    return ''
}

$known = [ordered]@{
    'GEM-X（实时试用版）' = Join-Path $env:LOCALAPPDATA 'RGBMoCapTeamGEMX'
    'GVHMR（身体精简版）' = Join-Path $env:LOCALAPPDATA 'RGBMoCapTeamGVHMRBody'
    'GVHMR（旧版完整安装）' = Join-Path $env:LOCALAPPDATA 'RGBMoCapTeam'
    'GVHMR（旧版联网安装）' = Join-Path $env:LOCALAPPDATA 'RGBMoCapTeamOnlineGVHMR'
}
$chosen = Get-SavedBodyRoot
if ($chosen -and @($known.Values) -notcontains $chosen) { $known['GVHMR（身体精简版·自选位置）'] = $chosen }
try {
    $chosenGemx = (Get-Content -LiteralPath (Join-Path $env:LOCALAPPDATA 'RGBMoCapTeam-location.json') -Raw -Encoding UTF8 | ConvertFrom-Json).gemx
    if ($chosenGemx -and [IO.Path]::IsPathRooted([string]$chosenGemx) -and @($known.Values) -notcontains [string]$chosenGemx) {
        $known['GEM-X（身体精简版·自选位置）'] = [string]$chosenGemx
    }
} catch { }
if (!$Root) { $Root = @($known.Values) }

function Format-Size([double]$bytes) {
    if ($bytes -ge 1GB) { return ('{0:N2} GiB' -f ($bytes / 1GB)) }
    if ($bytes -ge 1MB) { return ('{0:N1} MB' -f ($bytes / 1MB)) }
    return ('{0:N0} KB' -f ($bytes / 1KB))
}

function Measure-Tree([string]$path) {
    if (!(Test-Path -LiteralPath $path)) { return @{Bytes = 0; Files = 0} }
    $sum = (Get-ChildItem -LiteralPath $path -Recurse -File -Force -ErrorAction SilentlyContinue |
        Measure-Object -Property Length -Sum)
    return @{Bytes = [double]($sum.Sum); Files = [int]$sum.Count}
}

function Test-InUse([string]$appRoot, [string]$root) {
    $locks = @()
    $candidates = @((Join-Path $root '.team-gemx.lock'), (Join-Path $root '.team-gvhmr-online.lock'))
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate) { $locks += $candidate }
    }
    $locks += @(Get-ChildItem -LiteralPath $appRoot -Filter '*.lock' -Force -ErrorAction SilentlyContinue |
        ForEach-Object { $_.FullName })
    foreach ($file in $locks) {
        try {
            $stream = [IO.File]::Open($file, 'Open', 'ReadWrite', 'None')
            $stream.Dispose()
        } catch {
            return $file
        }
    }
    return ''
}

function Remove-Tree([string]$path, [string]$label, [ref]$freed) {
    if (!(Test-Path -LiteralPath $path)) { return }
    $size = Measure-Tree $path
    Remove-Item -LiteralPath $path -Recurse -Force
    $freed.Value += $size.Bytes
    Write-Host ('  已删除 {0,-28} {1}' -f $label, (Format-Size $size.Bytes))
}

function Get-Plan([string]$appRoot, [string]$level) {
    # Everything the installers keep only for a reinstall or repair. The app
    # runs from runtime*, models and the source tree, never from these.
    $setupPlan = @(
        @{Rel = '.setup/downloads'; Label = '依赖包缓存'},
        @{Rel = '.setup/bootstrap-git/support-downloads'; Label = '媒体工具原始包'},
        @{Rel = '.setup/bootstrap-git/wheels'; Label = '引导安装包'},
        @{Rel = '.setup/uv-cache'; Label = 'uv 缓存'},
        @{Rel = '.setup/python'; Label = '安装器专用 Python'},
        @{Rel = '.setup/staging'; Label = '安装中转区'},
        @{Rel = '.setup/tmp'; Label = '安装临时目录'},
        @{Rel = '.setup/runtime-verification'; Label = '安装校验记录'},
        @{Rel = '.setup/logs'; Label = '安装日志'}
    )
    $plan = @()
    if ($level -eq 'C') { return $plan }
    foreach ($item in $setupPlan) { $plan += $item }
    if ($level -eq 'B') { $plan += @{Rel = 'models'; Label = '模型'} }
    return $plan
}

$targets = @()
foreach ($root in $Root) {
    if (!(Test-Path -LiteralPath $root)) { continue }
    $full = [IO.Path]::GetFullPath($root)
    $app = Join-Path $full 'app'
    $targets += [pscustomobject]@{Root = $full; App = $app; Total = (Measure-Tree $full)}
}

if (!$targets.Count) {
    Write-Host '这台机器上没有找到团队安装目录，不需要清理。'
    exit 0
}

Write-Host 'Team RGB MoCap 本机数据'
Write-Host ''
foreach ($target in $targets) {
    $label = ($known.GetEnumerator() | Where-Object { $_.Value -eq $target.Root } | Select-Object -First 1).Key
    if (!$label) { $label = $target.Root }
    Write-Host ('  {0}  {1}  {2} 个文件' -f $label, (Format-Size $target.Total.Bytes), $target.Total.Files)
    Write-Host ('    {0}' -f $target.Root)
    foreach ($item in (Get-Plan $target.App 'B')) {
        $size = Measure-Tree (Join-Path $target.App $item.Rel)
        if ($size.Bytes -gt 0) { Write-Host ('      {0,-14} {1}' -f $item.Label, (Format-Size $size.Bytes)) }
    }
}
Write-Host ''

if ($ListOnly) { exit 0 }

if (!$Level) {
    Write-Host '清理选项：'
    Write-Host '  A  只清下载缓存（约 8 GB），安装照常可用'
    Write-Host '  B  清缓存和模型（约 15 GB），下次用 GEM-X 会从共享盘重新导入'
    Write-Host '  C  完全卸载，包括工程和场景数据'
    Write-Host '  0  退出'
    $choice = (Read-Host '输入 A / B / C / 0').Trim().ToUpperInvariant()
    if ($choice -eq '0' -or !$choice) { exit 0 }
    if ($choice -notin 'A', 'B', 'C') { Write-Host '没有识别，未做任何修改。'; exit 1 }
    $Level = $choice
}

foreach ($target in $targets) {
    $label = ($known.GetEnumerator() | Where-Object { $_.Value -eq $target.Root } | Select-Object -First 1).Key
    if (!$label) { $label = $target.Root }
    Write-Host ('--- {0}' -f $label)
    Write-Host ('    {0}' -f $target.Root)
    $busy = Test-InUse $target.App $target.Root
    if ($busy) {
        Write-Host ('    正在使用中（{0} 被占用），跳过。请先关闭 RGB MoCap 和安装窗口。' -f $busy)
        continue
    }
    if ($Level -eq 'C' -and !$Yes) {
        $projects = Join-Path $target.App 'projects'
        if (Test-Path -LiteralPath $projects) {
            $size = Measure-Tree $projects
            if ($size.Bytes -gt 0) {
                Write-Host ('    注意：{0} 下有你自己的工程（{1}）。' -f $projects, (Format-Size $size.Bytes))
                Write-Host ('    需要的话先把它复制出去：{0}' -f $projects)
            }
        }
        $answer = (Read-Host '    确认删除这台机器上的全部团队安装？输入 YES 继续').Trim()
        if ($answer -cne 'YES') { Write-Host '    已跳过。'; continue }
    }
    $freed = 0.0
    if ($Level -eq 'C') {
        Write-Host '  正在关闭可能残留的程序进程...'
        Get-Process -ErrorAction SilentlyContinue |
            Where-Object { $_.Path -and $_.Path.StartsWith($target.Root, [StringComparison]::OrdinalIgnoreCase) } |
            ForEach-Object { Write-Host ('    结束 {0} (PID {1})' -f $_.ProcessName, $_.Id); Stop-Process -Id $_.Id -Force }
        Remove-Tree $target.Root '整个安装目录' ([ref]$freed)
    } else {
        $ref = [ref]$freed
        foreach ($item in (Get-Plan $target.App $Level)) { Remove-Tree (Join-Path $target.App $item.Rel) $item.Label $ref }
        $tmp = Join-Path $target.Root 'tmp'
        Remove-Tree $tmp '临时目录' ([ref]$freed)
        foreach ($left in @(Get-ChildItem -LiteralPath $target.Root -Directory -Force -ErrorAction SilentlyContinue |
                Where-Object { $_.Name -match '^\.[sub][0-9a-f]{8}$' })) {
            Remove-Tree $left.FullName ('中断留下的临时目录 ' + $left.Name) ([ref]$freed)
        }
        # Downloads that never finished.
        foreach ($part in @(Get-ChildItem -LiteralPath (Join-Path $target.App 'models') -Recurse -File -Force -Filter '*.part' -ErrorAction SilentlyContinue)) {
            $size = $part.Length
            Remove-Item -LiteralPath $part.FullName -Force
            $freed += $size
            Write-Host ('  已删除 未下载完的模型 {0}' -f $part.Name)
        }
    }
    Write-Host ('  释放 {0}' -f (Format-Size $freed))
}

Write-Host ''
Write-Host '完成。没有改动共享盘；本机 Maya 的动作收藏和发送队列（%LOCALAPPDATA%\RGBMoCapMayaLibrary、RGBMoCapMayaConnect）未删除。'
