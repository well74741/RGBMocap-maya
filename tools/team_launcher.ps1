#requires -Version 5.1
<#
    Team RGB MoCap launcher.

    One window for both routes: check the machine, run the installer with live
    progress, then open the program. The console entries stay as they are, so a
    member who already knows them is not asked to change anything.
#>
[CmdletBinding()]
param(
    [switch]$SelfTest,
    [string]$PreviewImage
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase

$share = Split-Path -Parent $PSScriptRoot
$gemxRoot = @(Get-ChildItem -LiteralPath $share -Directory -Filter 'GEM-X-*' | Select-Object -First 1)
if ($gemxRoot) { $gemxRoot = $gemxRoot[0].FullName } else { $gemxRoot = '' }
$gemxScript = if ($gemxRoot) { Join-Path $gemxRoot 'tools/team_gemx.ps1' } else { '' }
$gvhmrScript = Join-Path $share 'tools/team_start.ps1'
$localApp = Join-Path $env:LOCALAPPDATA 'RGBMoCapTeamGEMX/app'
$gemxReady = Join-Path $localApp '.rgbmocap-team-gemx-ready.json'
$bodyApp = Join-Path $env:LOCALAPPDATA 'RGBMoCapTeamGVHMRBody/app'

function Get-LongPathPolicy {
    try {
        return [int](Get-ItemProperty -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem' -Name LongPathsEnabled -ErrorAction Stop).LongPathsEnabled
    } catch { return 0 }
}

function Get-FreeGib {
    try { return [math]::Round([IO.DriveInfo]::new([IO.Path]::GetPathRoot($env:LOCALAPPDATA)).AvailableFreeSpace / 1GB, 1) }
    catch { return 0 }
}

function Get-GpuInfo {
    $smi = Join-Path $env:SystemRoot 'System32/nvidia-smi.exe'
    if (!(Test-Path -LiteralPath $smi)) { return $null }
    try {
        $line = (& $smi --query-gpu=name,driver_version --format=csv,noheader 2>$null | Select-Object -First 1)
        if (!$line) { return $null }
        $parts = @($line -split ',' | ForEach-Object { $_.Trim() })
        return @{Name = $parts[0]; Driver = $parts[1]}
    } catch { return $null }
}

$xaml = @'
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="RGBMoCap 团队启动器" Height="640" Width="860"
        WindowStartupLocation="CenterScreen" Background="#0F1319"
        FontFamily="Microsoft YaHei UI" Foreground="#E6EDF5">
  <Grid Margin="26,22,26,20">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>

    <StackPanel Grid.Row="0">
      <TextBlock Text="RGBMoCap" FontSize="30" FontWeight="SemiBold" Foreground="#FFFFFF"/>
      <TextBlock Text="视频动捕 · 团队免安装版" FontSize="13" Foreground="#7F8EA3" Margin="0,2,0,0"/>
    </StackPanel>

    <Border Grid.Row="1" Background="#161C26" CornerRadius="10" Padding="14" Margin="0,18,0,0">
      <StackPanel>
        <TextBlock Text="选择要使用的能力" FontSize="12" Foreground="#7F8EA3" Margin="2,0,0,8"/>
        <StackPanel Orientation="Horizontal">
          <RadioButton Name="RouteGvhmr" GroupName="route" IsChecked="True" Foreground="#E6EDF5" FontSize="13">
            <StackPanel Margin="4,0,26,0">
              <TextBlock Text="GVHMR（推荐）" FontWeight="SemiBold"/>
              <TextBlock Text="体积小，效果稳定；首次准备 SMPL-X 和 4 个模型" FontSize="11" Foreground="#7F8EA3"/>
            </StackPanel>
          </RadioButton>
          <RadioButton Name="RouteGemx" GroupName="route" Foreground="#E6EDF5" FontSize="13">
            <StackPanel Margin="4,0,0,0">
              <TextBlock Text="GEM-X（暂不启用）" FontWeight="SemiBold"/>
              <TextBlock Text="占空间大，试用中；等 GVHMR 流程稳定后再评估" FontSize="11" Foreground="#7F8EA3"/>
            </StackPanel>
          </RadioButton>
        </StackPanel>
      </StackPanel>
    </Border>

    <StackPanel Grid.Row="2" Orientation="Horizontal" Margin="0,16,0,0">
      <Border Background="#161C26" CornerRadius="8" Padding="12,7" Margin="0,0,10,0">
        <TextBlock Name="ChipLong" FontSize="12"/>
      </Border>
      <Border Background="#161C26" CornerRadius="8" Padding="12,7" Margin="0,0,10,0">
        <TextBlock Name="ChipGpu" FontSize="12"/>
      </Border>
      <Border Background="#161C26" CornerRadius="8" Padding="12,7">
        <TextBlock Name="ChipDisk" FontSize="12"/>
      </Border>
    </StackPanel>

    <StackPanel Grid.Row="3" Margin="0,18,0,0">
      <TextBlock Name="StageText" Text="准备中" FontSize="15" FontWeight="SemiBold"/>
      <TextBlock Name="DetailText" Text="" FontSize="12" Foreground="#7F8EA3" Margin="0,3,0,10" TextTrimming="CharacterEllipsis"/>
      <ProgressBar Name="Bar" Height="10" Minimum="0" Maximum="100" Value="0" Background="#232E3D" Foreground="#4EA1FF" BorderThickness="0"/>
      <CheckBox Name="ConsentBox" Margin="0,14,0,0" Foreground="#B7C4D4" FontSize="12"
                Content="我已阅读并接受 GEM-X 源码与权重的 NVIDIA Open Model License、SOMA-X 的 Apache-2.0 等条款（共享盘 gemx-payload\licenses）"/>
    </StackPanel>

    <Border Grid.Row="4" Background="#0B0F14" CornerRadius="10" Margin="0,16,0,0" Padding="12">
      <ScrollViewer Name="LogScroll" VerticalScrollBarVisibility="Auto">
        <TextBox Name="LogBox" Background="Transparent" BorderThickness="0" Foreground="#8FA0B5"
                 FontFamily="Consolas" FontSize="11" IsReadOnly="True" TextWrapping="NoWrap"
                 HorizontalScrollBarVisibility="Auto" VerticalScrollBarVisibility="Disabled"/>
      </ScrollViewer>
    </Border>

    <Grid Grid.Row="5" Margin="0,18,0,0">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="Auto"/>
        <ColumnDefinition Width="Auto"/>
      </Grid.ColumnDefinitions>
      <TextBlock Name="NoteText" Grid.Column="0" FontSize="11" Foreground="#66758A" VerticalAlignment="Center" TextWrapping="Wrap"/>
      <Button Name="DefaultsButton" Grid.Column="1" Content="关闭缺失的增强项" Padding="18,9" Margin="0,0,10,0"
              Background="#25303F" Foreground="#DCE6F2" BorderThickness="0" Visibility="Collapsed"/>
      <Button Name="FixButton" Grid.Column="1" Content="开启长路径" Padding="18,9" Margin="0,0,10,0"
              Background="#25303F" Foreground="#DCE6F2" BorderThickness="0" Visibility="Collapsed"/>
      <Button Name="PrimaryButton" Grid.Column="2" Content="开始安装" Padding="26,10"
              Background="#4EA1FF" Foreground="#08121F" BorderThickness="0" FontWeight="SemiBold" FontSize="13"/>
    </Grid>
  </Grid>
</Window>
'@

$reader = New-Object Xml.XmlNodeReader ([xml]$xaml)
$window = [Windows.Markup.XamlReader]::Load($reader)
foreach ($name in 'RouteGemx','RouteGvhmr','ChipLong','ChipGpu','ChipDisk','StageText','DetailText','Bar',
                  'ConsentBox','LogScroll','LogBox','NoteText','FixButton','DefaultsButton','PrimaryButton') {
    $window | Add-Member -MemberType NoteProperty -Name $name -Value ($window.FindName($name)) -Force
}

$script:child = $null
$script:outFile = ''
$script:errFile = ''
$script:outOffset = 0
$script:errOffset = 0
$script:logLines = New-Object System.Collections.Generic.List[string]
$script:counter = 0
$script:stage = ''

function Add-Log([string]$text) {
    if (!$text) { return }
    foreach ($line in ($text -split "`r?`n")) {
        if (!$line) { continue }
        $script:logLines.Add($line)
    }
    while ($script:logLines.Count -gt 600) { $script:logLines.RemoveAt(0) }
    $window.LogBox.Text = ($script:logLines -join "`r`n")
    $window.LogScroll.ScrollToEnd()
}

function Read-New($path, [ref]$offset) {
    if (!(Test-Path -LiteralPath $path)) { return '' }
    try {
        $stream = [IO.File]::Open($path, 'Open', 'Read', 'ReadWrite')
        try {
            if ($stream.Length -le $offset.Value) { return '' }
            $null = $stream.Seek($offset.Value, 'Begin')
            $buffer = New-Object byte[] ($stream.Length - $offset.Value)
            $read = $stream.Read($buffer, 0, $buffer.Length)
            $offset.Value += $read
            return [Text.Encoding]::UTF8.GetString($buffer, 0, $read)
        } finally { $stream.Dispose() }
    } catch { return '' }
}

function Set-Progress([double]$value, [string]$stage, [string]$detail) {
    $window.Bar.Value = [math]::Max(0, [math]::Min(100, $value))
    if ($stage) { $window.StageText.Text = $stage }
    if ($null -ne $detail) { $window.DetailText.Text = $detail }
}

function Get-PhaseStage([string]$phase) {
    switch ($phase) {
        'check'   { '检查共享盘与磁盘空间' }
        'cache'   { '从共享盘复制运行依赖' }
        'install' { '安装基础运行环境' }
        'engine'  { '准备 GEM-X 引擎' }
        'models'  { '导入模型' }
        'ready'   { '安装完成' }
        default   { $phase }
    }
}

function Update-FromLine([string]$line) {
    if ($line.StartsWith('@@TEAM@@')) {
        try { $e = $line.Substring(8) | ConvertFrom-Json } catch { return }
        $phase = [string]$e.phase
        $script:stage = $phase
        switch ($phase) {
            'check'   { Set-Progress 2 (Get-PhaseStage $phase) '' }
            'cache'   {
                $share = if ([double]$e.total -gt 0) { [double]$e.current / [double]$e.total } else { 0 }
                Set-Progress (2 + 26 * $share) '从共享盘复制运行依赖' ([string]$e.message)
            }
            'install' { Set-Progress 30 (Get-PhaseStage $phase) '官方安装器正在校验并解包' }
            'engine'  { Set-Progress 93 (Get-PhaseStage $phase) '' }
            'models'  {
                $share = if ([double]$e.total -gt 0) { [double]$e.current / [double]$e.total } else { 0 }
                Set-Progress (96 + 3.5 * $share) '导入模型' ([string]$e.message)
            }
            'ready'   { Set-Progress 100 '安装完成' '' }
        }
        return
    }
    if ($line.StartsWith('@@SETUP@@')) {
        try { $e = $line.Substring(9) | ConvertFrom-Json } catch { return }
        $phase = [string]$e.phase
        $current = [double]$e.current
        $total = [double]$e.total
        $share = if ($total -gt 0) { [math]::Min(1, $current / $total) } else { 0 }
        switch ($phase) {
            'python'   { Set-Progress 31 '准备私有 Python' ([string]$e.message) }
            'download' { Set-Progress (33 + 27 * $share) '校验安装包' ([string]$e.message) }
            'install'  { Set-Progress (60 + 32 * $share) '安装运行环境' ([string]$e.message) }
            'verify'   { Set-Progress (60 + 32 * $share) '校验运行环境' ([string]$e.message) }
            'commit'   { Set-Progress 92 '写入运行环境' ([string]$e.message) }
            default    { if ($e.message) { Set-Progress $window.Bar.Value (Get-PhaseStage $script:stage) ([string]$e.message) } }
        }
    }
}

function Update-Chips {
    $longPath = (Get-LongPathPolicy) -eq 1
    $gpu = Get-GpuInfo
    $free = Get-FreeGib
    $window.ChipLong.Text = if ($longPath) { '长路径支持  ✓' } else { '长路径支持  ✗' }
    $window.ChipLong.Foreground = if ($longPath) { '#5DD39E' } else { '#FF8A7A' }
    $window.ChipGpu.Text = if ($gpu) { ($gpu.Name + '  ' + $gpu.Driver) } else { '未检测到 NVIDIA 显卡' }
    $window.ChipGpu.Foreground = if ($gpu) { '#B7C4D4' } else { '#FFCF6B' }
    $window.ChipDisk.Text = ('可用空间 ' + $free + ' GiB')
    $window.ChipDisk.Foreground = if ($free -ge 55) { '#B7C4D4' } else { '#FFCF6B' }
    $window.FixButton.Visibility = if ($longPath) { 'Collapsed' } else { 'Visible' }
    return @{Long = $longPath; Gpu = $gpu; Free = $free}
}

function Get-BodyAddons {
    # Which of the three optional add-ons are still enabled in the saved defaults.
    $config = Join-Path $bodyApp 'config/local.json'
    if (!(Test-Path -LiteralPath $config)) { return @() }
    try {
        Add-Type -AssemblyName System.Web.Extensions
        $serializer = New-Object System.Web.Script.Serialization.JavaScriptSerializer
        $data = $serializer.DeserializeObject([IO.File]::ReadAllText($config))
        $options = $data['default_settings']['gvhmr_options']
        if ($options -isnot [System.Collections.IDictionary]) { return @() }
        $enabled = @()
        foreach ($key in 'htd', 'footmr', 'handflow') { if ($options[$key] -eq $true) { $enabled += $key } }
        return $enabled
    } catch { return @() }
}

function Get-State {
    $gemx = Test-Path -LiteralPath $gemxReady
    $body = Test-Path -LiteralPath (Join-Path $bodyApp 'RGBMoCap.cmd')
    return @{Gemx = $gemx; Body = $body}
}

function Show-Idle([bool]$resetBar) {
    if ($script:logLines.Count -eq 0) {
        Add-Log '安装进度会显示在这里；如果失败，最后几行就是原因。'
        Add-Log '已装好的机器直接点「打开 RGBMoCap」即可。'
    }
    $state = Get-State
    $selected = if ($window.RouteGvhmr.IsChecked) { 'body' } else { 'gemx' }
    $installed = if ($selected -eq 'gemx') { $state.Gemx } else { $state.Body }
    if ($resetBar) { Set-Progress 0 '准备就绪' ''; $window.Bar.Value = if ($installed) { 100 } else { 0 } }
    if ($installed) {
        $window.PrimaryButton.Content = '打开 RGBMoCap'
        $window.StageText.Text = '已安装，可以直接打开'
        $window.DetailText.Text = '双击开始安装的条目也可以，效果相同。'
        $window.ConsentBox.Visibility = 'Collapsed'
    } else {
        $window.PrimaryButton.Content = '开始安装'
        $window.StageText.Text = '尚未安装'
        $window.DetailText.Text = if ($selected -eq 'gemx') {
            '点「开始安装」，全部从共享盘完成，本机不需要联网。'
        } else {
            '点「开始安装」会打开命令行窗口：先选一次本人获准的 SMPL-X，确认后下载运行环境。'
        }
        $window.ConsentBox.Visibility = if ($selected -eq 'gemx') { 'Visible' } else { 'Collapsed' }
    }
    $window.PrimaryButton.IsEnabled = $true
    $addons = if ($selected -eq 'body' -and $installed) { @(Get-BodyAddons) } else { @() }
    $window.DefaultsButton.Visibility = if ($addons.Count) { 'Visible' } else { 'Collapsed' }
    if ($addons.Count) {
        $window.DetailText.Text = ('HTD / FootMR / HandFlow 仍处于开启，但它们的模型没有准备好；' +
            '先关掉这三项才能重建。点右边的按钮一次即可。')
    }
    $window.NoteText.Text = if ($selected -eq 'gemx') {
        'GEM-X 需要 Turing 或更新的 NVIDIA 显卡、R580 以上驱动；首次约 55 GiB 空间。'
    } else {
        'GVHMR 首次需要外网下载，并准备本人获准的 SMPLX_NEUTRAL.npz；会在命令行窗口继续。'
    }
}

function Start-CompanyInstall([string]$route) {
    if ($route -eq 'body') {
        # The GVHMR flow asks for SMPL-X and consent on a console; keep it there.
        $window.Hide()
        Start-Process -FilePath (Join-Path $env:SystemRoot 'System32/cmd.exe') -WorkingDirectory $share -ArgumentList '/c', '启动RGBMoCap-GVHMR.cmd'
        $window.Close()
        return
    }
    if (!$gemxScript -or !(Test-Path -LiteralPath $gemxScript)) {
        [System.Windows.MessageBox]::Show('共享盘上找不到 GEM-X 安装入口。', 'RGBMoCap') | Out-Null
        return
    }
    $stamp = Join-Path $env:TEMP ('rgmocap-consent-' + [guid]::NewGuid().ToString('N') + '.json')
    $record = @{
        schema = 1
        kind = 'team-gemx-terms'
        accepted_at = (Get-Date).ToUniversalTime().ToString('o')
        entry_sha256 = (Get-FileHash -LiteralPath $gemxScript -Algorithm SHA256).Hash.ToLowerInvariant()
    }
    [IO.File]::WriteAllText($stamp, (ConvertTo-Json -InputObject $record -Compress), (New-Object Text.UTF8Encoding($false)))
    $script:eventFile = Join-Path $env:TEMP ('rgmocap-events-' + [guid]::NewGuid().ToString('N') + '.jsonl')
    $script:outFile = Join-Path $env:TEMP ('rgmocap-run-' + [guid]::NewGuid().ToString('N') + '.log')
    $script:errFile = Join-Path $env:TEMP ('rgmocap-err-' + [guid]::NewGuid().ToString('N') + '.log')
    $script:outOffset = 0
    $script:errOffset = 0
    $script:eventOffset = 0

    $window.PrimaryButton.IsEnabled = $false
    $window.FixButton.IsEnabled = $false
    $window.LogBox.Text = ''
    Set-Progress 1 '开始安装' '正在检查共享盘'
    $argument = '-NoLogo -NoProfile -ExecutionPolicy Bypass -File "' + $gemxScript + '" -ConsentRecord "' +
        $stamp + '" -EventLog "' + $script:eventFile + '"'
    $script:child = Start-Process -FilePath (Join-Path $env:SystemRoot 'System32/WindowsPowerShell/v1.0/powershell.exe') `
        -ArgumentList $argument -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $script:outFile -RedirectStandardError $script:errFile

    $script:timer = New-Object Windows.Threading.DispatcherTimer
    $script:timer.Interval = [TimeSpan]::FromMilliseconds(300)
    $script:timer.Add_Tick({
        $out = Read-New $script:outFile ([ref]$script:outOffset)
        $err = Read-New $script:errFile ([ref]$script:errOffset)
        $events = Read-New $script:eventFile ([ref]$script:eventOffset)
        foreach ($chunk in @($out, $err)) {
            if (!$chunk) { continue }
            foreach ($line in ($chunk -split "`r?`n")) {
                if ($line) { Update-FromLine $line }
            }
            Add-Log $chunk
        }
        if ($events) { foreach ($line in ($events -split "`r?`n")) { if ($line) { Update-FromLine ('@@TEAM@@' + $line) } } }

        $script:child.Refresh()
        if (!$script:child.HasExited) { return }
        $script:timer.Stop()
        $code = $script:child.ExitCode
        $window.FixButton.IsEnabled = $true
        $window.PrimaryButton.IsEnabled = $true
        if ($code -eq 0 -and (Test-Path -LiteralPath $gemxReady)) {
            Set-Progress 100 '安装完成' '正在打开 RGBMoCap'
            Show-Idle $false
            $window.StageText.Text = '安装完成'
            $window.PrimaryButton.Content = '打开 RGBMoCap'
        } else {
            Set-Progress $window.Bar.Value '安装没有完成' '下面的日志是失败原因；把最后几行发回给维护者。'
            $window.PrimaryButton.Content = '重试安装'
            $window.ConsentBox.Visibility = 'Visible'
        }
    })
    $script:timer.Start()
}

function Start-Detached([string]$app) {
    # Run the program itself, not RGBMoCap.cmd: the batch file always owns a
    # console window. A hidden console Python still writes its output to a log,
    # so a failed start can be shown instead of vanishing.
    $python = Join-Path $app 'runtime/python.exe'
    if (!(Test-Path -LiteralPath $python)) {
        Start-Process -FilePath (Join-Path $env:SystemRoot 'System32/cmd.exe') -WorkingDirectory $app -ArgumentList '/c', 'RGBMoCap.cmd'
        return $true
    }
    $logDir = Join-Path $app '.setup/logs'
    $null = [IO.Directory]::CreateDirectory($logDir)
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $out = Join-Path $logDir ('app-' + $stamp + '.log')
    $err = Join-Path $logDir ('app-' + $stamp + '.err.log')
    $process = Start-Process -FilePath $python -WorkingDirectory $app -WindowStyle Hidden -PassThru `
        -ArgumentList @('-I', '-X', 'utf8', '-u', '-B', 'launch_source.py') `
        -RedirectStandardOutput $out -RedirectStandardError $err
    $null = $process.WaitForExit(2500)
    $process.Refresh()
    if ($process.HasExited) {
        Write-Host ''
        Write-Host '程序启动后立刻退出了，日志：'
        $printed = $false
        foreach ($line in (Get-Content -LiteralPath $out -ErrorAction SilentlyContinue | Select-Object -Last 12)) { Write-Host $line; $printed = $true }
        foreach ($line in (Get-Content -LiteralPath $err -ErrorAction SilentlyContinue | Select-Object -Last 12)) { Write-Host $line; $printed = $true }
        if (!$printed) { Write-Host ('（没有输出；日志：' + $out + '）') }
        return $false
    }
    return $true
}

function Open-Installed([string]$route) {
    $app = if ($route -eq 'body') { $bodyApp } else { $localApp }
    if (Test-Path -LiteralPath (Join-Path $app 'runtime/python.exe')) {
        # Keep the window open when the program dies at start, so its log stays readable.
        if (!(Start-Detached $app)) { return }
    } elseif ($route -eq 'body') {
        Start-Process -FilePath (Join-Path $env:SystemRoot 'System32/cmd.exe') -WorkingDirectory $share -ArgumentList '/c', '启动RGBMoCap-GVHMR.cmd'
    } else {
        Start-Process -FilePath (Join-Path $env:SystemRoot 'System32/cmd.exe') -WorkingDirectory $share -ArgumentList '/c', '启动RGBMoCap-GEMX.cmd'
    }
    $window.Close()
}

$window.RouteGemx.Add_Checked({ Show-Idle $true })
$window.RouteGvhmr.Add_Checked({ Show-Idle $true })
$window.DefaultsButton.Add_Click({
    $script = Join-Path $PSScriptRoot 'team_body_defaults.ps1'
    if (!(Test-Path -LiteralPath $script)) {
        $window.NoteText.Text = '共享盘上缺少 tools\team_body_defaults.ps1。'
        return
    }
    try {
        $out = & (Join-Path $env:SystemRoot 'System32/WindowsPowerShell/v1.0/powershell.exe') `
            -NoLogo -NoProfile -ExecutionPolicy Bypass -File $script -AppRoot $bodyApp 2>&1
        foreach ($line in @($out)) { Add-Log ([string]$line) }
    } catch {
        Add-Log ('无法修改默认设置：' + $_.Exception.Message)
    }
    Show-Idle $false
})

$window.FixButton.Add_Click({
    $reg = Join-Path $env:SystemRoot 'System32/reg.exe'
    try {
        $null = Start-Process -FilePath $reg -Wait -PassThru -Verb RunAs -ArgumentList @(
            'add', 'HKLM\SYSTEM\CurrentControlSet\Control\FileSystem',
            '/v', 'LongPathsEnabled', '/t', 'REG_DWORD', '/d', '1', '/f')
    } catch {
        $window.NoteText.Text = '没有获得管理员授权，长路径没有改动。'
    }
    $state = Update-Chips
    if (!$state.Long) { $window.NoteText.Text = '长路径仍未开启；需要管理员权限或联系 IT。' }
})
$window.PrimaryButton.Add_Click({
    if ($script:child -and !$script:child.HasExited) { return }
    $route = if ($window.RouteGvhmr.IsChecked) { 'body' } else { 'gemx' }
    $state = Get-State
    $installed = if ($route -eq 'gemx') { $state.Gemx } else { $state.Body }
    if ($installed) { Open-Installed $route; return }
    $chips = Update-Chips
    if ($route -eq 'gemx') {
        if (!$chips.Gpu) {
            $script:logLines.Clear()
            Add-Log 'GEM-X 需要 Turing 或更新的 NVIDIA 显卡，这台机器没有检测到。'
            Add-Log '可以先选 GVHMR 路线，或确认显卡与驱动后再试。'
            return
        }
        if (!$chips.Long) {
            $window.NoteText.Text = '请先点右边的「开启长路径」，或者手动用管理员权限开启。'
            return
        }
        if (!$window.ConsentBox.IsChecked) {
            $window.NoteText.Text = '请先勾选上面的条款确认。'
            return
        }
    }
    Start-CompanyInstall $route
})

$initial = Get-State
if (!$initial.Gemx -and $initial.Body) { $window.RouteGvhmr.IsChecked = $true }
$state = Update-Chips
Show-Idle $true

if ($SelfTest) {
    $found = @('RouteGemx','RouteGvhmr','ChipLong','ChipGpu','ChipDisk','StageText','DetailText','Bar',
               'ConsentBox','LogBox','NoteText','FixButton','DefaultsButton','PrimaryButton') |
        Where-Object { $window.FindName($_) }
    Write-Host ('controls=' + ($found -join ','))
    Write-Host ('longPath=' + $state.Long + ' free=' + $state.Free)
    $window.Close()
    exit 0
}

if ($PreviewImage) {
    $window.Show()
    $window.Dispatcher.Invoke([Action]{}, 'Background')
    $bitmap = New-Object Windows.Media.Imaging.RenderTargetBitmap (
        [int]$window.ActualWidth, [int]$window.ActualHeight, 96, 96, [Windows.Media.PixelFormats]::Pbgra32)
    $bitmap.Render($window)
    $encoder = New-Object Windows.Media.Imaging.PngBitmapEncoder
    $encoder.Frames.Add([Windows.Media.Imaging.BitmapFrame]::Create($bitmap))
    $file = [IO.File]::Create($PreviewImage)
    try { $encoder.Save($file) } finally { $file.Dispose() }
    $window.Close()
    exit 0
}

$null = $window.ShowDialog()
