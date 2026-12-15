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
$bodyRoot = Join-Path $env:LOCALAPPDATA 'RGBMoCapTeamGVHMRBody'
$bodyApp = Join-Path $bodyRoot 'app'
$bodyReady = Join-Path $bodyApp '.rgbmocap-team-gvhmr-online-ready.json'
$gemxLocal = Join-Path $env:LOCALAPPDATA 'RGBMoCapTeamGEMX'
$bodyScript = Join-Path $share 'tools/team_gvhmr_body.ps1'
$onlineScript = Join-Path $share 'tools/team_gvhmr_online.ps1'
$cleanupScript = Join-Path $PSScriptRoot 'team_cleanup_install.ps1'
$localRoots = @(
    @{Label = 'GEM-X（实时试用版）'; Path = $gemxLocal},
    @{Label = 'GVHMR（身体精简版）'; Path = $bodyRoot},
    @{Label = 'GVHMR（旧版完整安装）'; Path = (Join-Path $env:LOCALAPPDATA 'RGBMoCapTeam')},
    @{Label = 'GVHMR（旧版联网安装）'; Path = (Join-Path $env:LOCALAPPDATA 'RGBMoCapTeamOnlineGVHMR')}
)
# Older GVHMR installs still open through the console router, which prefers them.
$legacyApps = @(
    (Join-Path $env:LOCALAPPDATA 'RGBMoCapTeam/app'),
    (Join-Path $env:LOCALAPPDATA 'RGBMoCapTeamOnlineGVHMR/app')
)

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
      <Grid>
        <Grid.ColumnDefinitions>
          <ColumnDefinition Width="*"/>
          <ColumnDefinition Width="Auto"/>
        </Grid.ColumnDefinitions>
        <ProgressBar Name="Bar" Grid.Column="0" Height="10" Minimum="0" Maximum="100" Value="0"
                     Background="#232E3D" Foreground="#4EA1FF" BorderThickness="0" VerticalAlignment="Center"/>
        <TextBlock Name="PercentText" Grid.Column="1" Text="" FontSize="12" Foreground="#B7C4D4"
                   Margin="12,0,0,0" MinWidth="40" TextAlignment="Right" VerticalAlignment="Center"/>
      </Grid>
      <TextBlock Name="StepText" Text="" FontSize="11" Foreground="#66758A" Margin="0,6,0,0"/>
      <CheckBox Name="ConsentBox" Margin="0,14,0,0" Foreground="#B7C4D4" FontSize="12"
                Content="我已阅读并接受 GEM-X 源码与权重的 NVIDIA Open Model License、SOMA-X 的 Apache-2.0 等条款（共享盘 gemx-payload\licenses）"/>
    </StackPanel>

    <Grid Grid.Row="4" Margin="0,16,0,0">
      <Grid.RowDefinitions>
        <RowDefinition Height="Auto"/>
        <RowDefinition Height="*"/>
      </Grid.RowDefinitions>
      <Expander Name="MayaGuide" Grid.Row="0" Margin="0,0,0,10" Foreground="#B7C4D4">
        <Expander.Header>
          <TextBlock Text="装好之后：把动作发送到 Maya（点开看这一步的完整操作）" FontSize="12"/>
        </Expander.Header>
        <Border Background="#161C26" CornerRadius="8" Padding="14,12" Margin="0,6,0,0">
          <TextBlock Name="MayaSteps" FontSize="12" Foreground="#B7C4D4" TextWrapping="Wrap" LineHeight="21"/>
        </Border>
      </Expander>
      <Border Grid.Row="1" Background="#0B0F14" CornerRadius="10" Padding="12">
        <ScrollViewer Name="LogScroll" VerticalScrollBarVisibility="Auto">
          <TextBox Name="LogBox" Background="Transparent" BorderThickness="0" Foreground="#8FA0B5"
                   FontFamily="Consolas" FontSize="11" IsReadOnly="True" TextWrapping="NoWrap"
                   HorizontalScrollBarVisibility="Auto" VerticalScrollBarVisibility="Disabled"/>
        </ScrollViewer>
      </Border>
    </Grid>

    <Grid Grid.Row="5" Margin="0,18,0,0">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="Auto"/>
        <ColumnDefinition Width="Auto"/>
      </Grid.ColumnDefinitions>
      <TextBlock Name="NoteText" Grid.Column="0" FontSize="11" Foreground="#66758A" VerticalAlignment="Center" TextWrapping="Wrap"/>
      <StackPanel Grid.Column="1" Orientation="Horizontal" VerticalAlignment="Center">
        <Button Name="CleanupButton" Content="清理本机数据…" Padding="16,9" Margin="0,0,10,0"
                Background="#25303F" Foreground="#DCE6F2" BorderThickness="0" Visibility="Collapsed"/>
        <Button Name="DefaultsButton" Content="关闭缺失的增强项" Padding="16,9" Margin="0,0,10,0"
                Background="#25303F" Foreground="#DCE6F2" BorderThickness="0" Visibility="Collapsed"/>
        <Button Name="FixButton" Content="开启长路径" Padding="16,9" Margin="0,0,10,0"
                Background="#25303F" Foreground="#DCE6F2" BorderThickness="0" Visibility="Collapsed"/>
      </StackPanel>
      <Button Name="PrimaryButton" Grid.Column="2" Content="开始安装" Padding="26,10"
              Background="#4EA1FF" Foreground="#08121F" BorderThickness="0" FontWeight="SemiBold" FontSize="13"/>
    </Grid>
  </Grid>
</Window>
'@

$reader = New-Object Xml.XmlNodeReader ([xml]$xaml)
$window = [Windows.Markup.XamlReader]::Load($reader)
foreach ($name in 'RouteGemx','RouteGvhmr','ChipLong','ChipGpu','ChipDisk','StageText','DetailText','Bar',
                  'ConsentBox','LogScroll','LogBox','NoteText','FixButton','DefaultsButton','CleanupButton',
                  'MayaGuide','MayaSteps','PrimaryButton','PercentText','StepText') {
    $window | Add-Member -MemberType NoteProperty -Name $name -Value ($window.FindName($name)) -Force
}

# Written once; the panel is collapsed until a member opens it.
$window.MayaSteps.Text = @'
第 1 步  打开 Maya 和你的角色场景（建议先另存一份测试副本）。Maya 先开后开都可以。

第 2 步  桌面端载入视频，重建 3D 动作，选中要用的片段，点右侧「发送到 Maya…」。
         Maya 里还没开接收面板时会弹出一张卡片：按住卡片拖进 Maya 的 3D 视口松开，
         Maya 打开「RGBMoCap · Maya Connect」面板，桌面端自动接着发送。面板已经开着就直接发送。

第 3 步  Maya 面板里：把播放头放到准备写入的起始帧，选中收到的动作，点「导入所选动作」。
         先在视口里看简模，不合适就拖首尾裁剪。

第 4 步  在视口选中角色，目标下拉选角色（或点「使用选中角色」），
         再点「应用到当前动画层…」，选 插入 / 覆盖 / 全部替换，确认后写入。

说明：一次只发送一个片段；「已提交到 Maya」只代表进了队列，是否导入成功要在 Maya 里确认。
不在同一台电脑时：用桌面端「文件 → 导出」存 FBX，拷过去后在 Maya 面板「高级选项」里点「导入本地 FBX」（勾选含前置 T 姿势参考帧）。
'@

$script:child = $null
$script:bodyCopied = $null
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
    $value = [math]::Max(0, [math]::Min(100, $value))
    # Within one run the bar only moves forward; a repeated event never jumps it back.
    if ($script:running -and $value -lt $window.Bar.Value) { $value = $window.Bar.Value }
    $window.Bar.Value = $value
    $window.PercentText.Text = if ($value -gt 0) { ('{0:N0}%' -f $value) } else { '' }
    if ($stage) { $window.StageText.Text = $stage }
    if ($null -ne $detail) { $window.DetailText.Text = $detail }
}

function Set-Step([int]$index, [string]$name) {
    # The member sees where they are in the whole flow, not only the bar.
    $steps = if ($script:updating) { @('检查', '校验程序包', '替换程序文件', '打开') }
             else { @('检查', '复制共享依赖', '下载运行环境', '安装运行环境', '下载模型', '打开') }
    $parts = for ($i = 0; $i -lt $steps.Count; $i++) {
        if ($i -lt $index) { '✓ ' + $steps[$i] } elseif ($i -eq $index) { '● ' + $steps[$i] } else { '○ ' + $steps[$i] }
    }
    $window.StepText.Text = ($parts -join '   ')
}

function Format-Bytes([double]$bytes) {
    if ($bytes -ge 1GB) { return ('{0:N2} GB' -f ($bytes / 1GB)) }
    return ('{0:N0} MB' -f ($bytes / 1MB))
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
        $part = if ([double]$e.total -gt 0) { [math]::Min(1.0, [double]$e.current / [double]$e.total) } else { 0 }
        switch ($phase) {
            'check'   {
                Set-Step 0 ''
                $title = if ($script:updating) { '更新桌面端程序' } else { '检查共享盘和本机' }
                Set-Progress 2 $title ([string]$e.message)
            }
            'cache'   { Set-Step 1 ''; Set-Progress (3 + 7 * $part) '从共享盘复制依赖' ([string]$e.message) }
            'install' { Set-Step 2 ''; Set-Progress 10 '下载运行环境' ([string]$e.message) }
            'engine'  { Set-Progress 93 '准备 GEM-X 引擎' '' }
            'models'  { Set-Step 4 ''; Set-Progress (62 + 35 * $part) '下载模型' ([string]$e.message) }
            'update'  {
                $index = if ($part -ge 1) { 3 } elseif ($part -ge .5) { 2 } elseif ($part -gt 0) { 1 } else { 0 }
                Set-Step $index ''
                Set-Progress (5 + 85 * $part) '更新桌面端程序' ([string]$e.message)
            }
            'ready'   { Set-Step 5 ''; Set-Progress 97 '安装完成' '' }
        }
        return
    }
    if ($line.StartsWith('@@SETUP@@')) {
        try { $e = $line.Substring(9) | ConvertFrom-Json } catch { return }
        $phase = [string]$e.phase
        $current = [double]$e.current
        $total = [double]$e.total
        $part = if ($total -gt 0) { [math]::Min(1.0, $current / $total) } else { 0 }
        switch ($phase) {
            'python'   { Set-Step 2 ''; Set-Progress 10 '准备私有 Python' ([string]$e.message) }
            'download' {
                Set-Step 2 ''
                $detail = if ($total -gt 0) { '已下载 ' + (Format-Bytes $current) + ' / ' + (Format-Bytes $total) } else { [string]$e.message }
                Set-Progress (10 + 35 * $part) '下载运行环境' $detail
            }
            'install'  { Set-Step 3 ''; Set-Progress (45 + 17 * $part) '安装运行环境' ([string]$e.message) }
            'verify'   { Set-Step 3 ''; Set-Progress (45 + 17 * $part) '校验运行环境' ([string]$e.message) }
            'commit'   { Set-Step 3 ''; Set-Progress 62 '写入运行环境' ([string]$e.message) }
            default    { if ($e.message) { Set-Progress $window.Bar.Value $window.StageText.Text ([string]$e.message) } }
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

function Test-BodyUpdate {
    # True when the share pins a newer GVHMR body release than the installed one.
    if ($script:skipUpdate) { return $false }
    try {
        # Single quotes: in a double-quoted string PowerShell would expand $bodyRevision.
        $pin = [regex]::Match([IO.File]::ReadAllText($bodyScript), '(?m)^\$bodyRevision = ''([0-9a-f]{40})''')
        if (!$pin.Success) { return $false }
        $record = Get-Content -LiteralPath $bodyReady -Raw -Encoding UTF8 | ConvertFrom-Json
        return ([string]$record.revision -cne $pin.Groups[1].Value)
    } catch { return $false }
}

function Get-LocalRoots {
    # Roots that hold an install; a lone lock file is not worth a hint.
    # Sizes are measured inside the cleanup panel.
    return @($localRoots | Where-Object { Test-Path -LiteralPath (Join-Path $_.Path 'app') })
}

function Get-State {
    # Ready flags, not app folders: an interrupted install leaves the folder.
    $gemx = Test-Path -LiteralPath $gemxReady
    $body = Test-Path -LiteralPath $bodyReady
    $partial = @{
        gemx = (!$gemx -and (Test-Path -LiteralPath $localApp))
        body = (!$body -and (Test-Path -LiteralPath $bodyApp))
    }
    $legacy = @($legacyApps | Where-Object { Test-Path -LiteralPath (Join-Path $_ 'RGBMoCap.cmd') } | Select-Object -First 1)
    $legacy = if ($legacy.Count) { $legacy[0] } else { '' }
    return @{Gemx = $gemx; Body = $body; Partial = $partial; Legacy = $legacy}
}

function Show-Idle([bool]$resetBar) {
    if ($script:logLines.Count -eq 0) {
        Add-Log '安装进度会显示在这里；如果失败，最后几行就是原因。'
        Add-Log '已装好的机器直接点「打开 RGBMoCap」即可。'
    }
    $state = Get-State
    $selected = if ($window.RouteGvhmr.IsChecked) { 'body' } else { 'gemx' }
    $installed = if ($selected -eq 'gemx') { $state.Gemx } else { $state.Body -or [bool]$state.Legacy }
    if ($resetBar) { Set-Progress 0 '准备就绪' ''; $window.Bar.Value = if ($installed) { 100 } else { 0 } }
    $window.ConsentBox.Content = if ($selected -eq 'gemx') {
        '我已阅读并接受 GEM-X 源码与权重的 NVIDIA Open Model License、SOMA-X 的 Apache-2.0 等条款（共享盘 gemx-payload\licenses）'
    } else {
        '我已阅读 GVHMR、SMPL-X 与四个公开模型的许可条款，并授权本次联网安装（启动器不会代你接受任何第三方条款）'
    }
    if ($installed) {
        $window.PrimaryButton.Content = '打开 RGBMoCap'
        $window.StageText.Text = '已安装，可以直接打开'
        $window.DetailText.Text = '装好之后展开上面的「发送到 Maya」，照着五步就能接到角色上。'
        $window.ConsentBox.Visibility = 'Collapsed'
    } elseif ($state.Partial[$selected]) {
        $window.PrimaryButton.Content = '继续安装'
        $window.StageText.Text = '上次安装没有完成'
        $window.DetailText.Text = ('点「继续安装」会接着上次的进度，已经下载、校验过的文件不重下。' +
            '想从头来，先点「清理本机数据」选「全部删除」。')
        $window.ConsentBox.Visibility = 'Visible'
    } else {
        $window.PrimaryButton.Content = '开始安装'
        $window.StageText.Text = '尚未安装'
        $window.DetailText.Text = if ($selected -eq 'gemx') {
            '点「开始安装」，全部从共享盘完成，本机不需要联网。'
        } else {
            '点「开始安装」：先选一次本人获准的 SMPL-X，勾上条款，下载和安装都在这个窗口里走。'
        }
        $window.ConsentBox.Visibility = 'Visible'
    }
    $window.PrimaryButton.IsEnabled = $true
    if ($selected -eq 'body' -and $state.Body -and (Test-BodyUpdate)) {
        $window.PrimaryButton.Content = '更新并打开'
        $window.StageText.Text = '共享盘有新版本'
        $window.DetailText.Text = '点「更新并打开」：只替换程序文件，约 1 分钟，不重新下载运行环境和模型。'
    }
    $addons = if ($selected -eq 'body' -and $installed) { @(Get-BodyAddons) } else { @() }
    $window.DefaultsButton.Visibility = if ($addons.Count) { 'Visible' } else { 'Collapsed' }
    if ($addons.Count) {
        $window.DetailText.Text = ('HTD / FootMR / HandFlow 仍处于开启，但它们的模型没有准备好；' +
            '先关掉这三项才能重建。点右边的按钮一次即可。')
    }
    $old = @(Get-LocalRoots)
    $window.CleanupButton.Visibility = if ($old.Count) { 'Visible' } else { 'Collapsed' }
    $current = if ($selected -eq 'gemx') { $gemxLocal } else { $bodyRoot }
    if ($selected -eq 'body' -and !$state.Body -and $state.Legacy) {
        $current = Split-Path -Parent $state.Legacy
        $window.DetailText.Text = ('这台电脑用的是旧版 GVHMR 安装，照常打开即可，不会再装一份。' +
            '想换成精简版：先「清理本机数据 → 全部删除」，再回来安装。')
    }
    $others = @($old | Where-Object { $_.Path -ne $current })
    $note = if ($selected -eq 'gemx') {
        'GEM-X 需要 Turing 或更新的 NVIDIA 显卡、R580 以上驱动；首次约 55 GiB 空间。'
    } else {
        'GVHMR 首次需要外网下载，并准备本人获准的 SMPLX_NEUTRAL.npz；安装与模型都在本窗口内完成。'
    }
    if ($others.Count) {
        $note += (' 本机还留着 ' + (($others | ForEach-Object { $_.Label }) -join '、') +
            '，占着磁盘，可点「清理本机数据」释放。')
    }
    $window.NoteText.Text = $note
}

function Get-BodyFile {
    # The member supplies their own authorized SMPL-X. Nothing is downloaded and
    # no upstream term is accepted here; the installer still validates the file.
    $target = Join-Path (Join-Path $bodyRoot 'model-inputs') 'SMPLX_NEUTRAL.npz'
    if (Test-Path -LiteralPath $target) { return $true }
    # A resumed install may already hold the imported copy.
    if (Test-Path -LiteralPath (Join-Path $bodyApp 'models/body_models/smplx/SMPLX_NEUTRAL.npz')) { return $true }
    Add-Type -AssemblyName System.Windows.Forms
    $dialog = New-Object System.Windows.Forms.OpenFileDialog
    try {
        $dialog.Title = '选择本人获准的 SMPLX_NEUTRAL.npz（SMPL-X v1.1 中性模型）'
        $dialog.Filter = 'SMPLX_NEUTRAL.npz|SMPLX_NEUTRAL.npz'
        $dialog.CheckFileExists = $true
        if ($dialog.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { return $false }
        $source = $dialog.FileName
    } finally { $dialog.Dispose() }
    $info = Get-Item -LiteralPath $source -ErrorAction SilentlyContinue
    if (!$info -or $info.Name -ine 'SMPLX_NEUTRAL.npz' -or $info.Length -lt 1000000 -or $info.Length -gt 512MB) {
        [System.Windows.MessageBox]::Show('这个文件不像 SMPL-X 中性模型（约 100 MB 的 SMPLX_NEUTRAL.npz）。没有开始安装。', 'RGBMoCap') | Out-Null
        return $false
    }
    $folder = Join-Path $bodyRoot 'model-inputs'
    $null = [IO.Directory]::CreateDirectory($folder)
    $temporary = Join-Path $folder ('.smplx-' + [Guid]::NewGuid().ToString('N') + '.tmp')
    try {
        [IO.File]::Copy($source, $temporary, $false)
        [IO.File]::Move($temporary, $target)
    } finally {
        if ([IO.File]::Exists($temporary)) { Remove-Item -LiteralPath $temporary -Force -ErrorAction SilentlyContinue }
    }
    Add-Log ('已放入本人获准的 SMPL-X：' + $target)
    $script:bodyCopied = $target
    return $true
}

function Start-Install([string]$route, [switch]$Update) {
    $script:readyFlag = if ($route -eq 'gemx') { $gemxReady } else { $bodyReady }
    $script:updating = [bool]$Update
    $script:running = $true
    $window.Bar.Value = 0
    $window.ConsentBox.Visibility = 'Collapsed'
    $window.PrimaryButton.Content = if ($Update) { '正在更新…' } else { '正在安装…' }
    Set-Step 0 ''
    # The approval record names the script that checks it; the body wrapper
    # supplies the pinned release and forwards the record to that script.
    $entry = if ($route -eq 'gemx') { $gemxScript } else { $onlineScript }
    $launch = if ($route -eq 'gemx') { $gemxScript } else { $bodyScript }
    $stamp = Join-Path $env:TEMP ('rgmocap-consent-' + [guid]::NewGuid().ToString('N') + '.json')
    $record = @{
        schema = 1
        kind = $(if ($route -eq 'gemx') { 'team-gemx-terms' } else { 'team-gvhmr-online-consent' })
        accepted_at = (Get-Date).ToUniversalTime().ToString('o')
        entry_sha256 = (Get-FileHash -LiteralPath $entry -Algorithm SHA256).Hash.ToLowerInvariant()
    }
    if ($Update) { $stamp = '' }
    else { [IO.File]::WriteAllText($stamp, (ConvertTo-Json -InputObject $record -Compress), (New-Object Text.UTF8Encoding($false))) }
    $script:stampFile = $stamp
    $script:eventFile = Join-Path $env:TEMP ('rgmocap-events-' + [guid]::NewGuid().ToString('N') + '.jsonl')
    $script:outFile = Join-Path $env:TEMP ('rgmocap-run-' + [guid]::NewGuid().ToString('N') + '.log')
    $script:errFile = Join-Path $env:TEMP ('rgmocap-err-' + [guid]::NewGuid().ToString('N') + '.log')
    $script:outOffset = 0
    $script:errOffset = 0
    $script:eventOffset = 0

    $window.PrimaryButton.IsEnabled = $false
    $window.FixButton.IsEnabled = $false
    $window.CleanupButton.IsEnabled = $false
    $window.LogBox.Text = ''
    if ($Update) { Set-Progress 1 '更新桌面端程序' '只替换程序文件，不重新下载运行环境和模型' }
    else { Set-Progress 1 '开始安装' '正在检查共享盘和本机状态' }

    $argument = '-NoLogo -NoProfile -ExecutionPolicy Bypass -File "' + $launch + '"'
    if ($route -eq 'body') {
        $argument += ' -DistributionRoot "' + $share.TrimEnd('\') + '" -LocalRoot "' + $bodyRoot + '" -PrepareOnly'
    }
    if ($Update) { $argument = $argument.Replace(' -PrepareOnly', ' -RefreshSource') }
    else { $argument += ' -ConsentRecord "' + $stamp + '"' }
    $argument += ' -EventLog "' + $script:eventFile + '"'
    $script:child = Start-Process -FilePath (Join-Path $env:SystemRoot 'System32/WindowsPowerShell/v1.0/powershell.exe') `
        -ArgumentList $argument -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $script:outFile -RedirectStandardError $script:errFile
    # Touch the handle now: Start-Process -PassThru only keeps the exit code
    # readable after exit if the process handle was opened while it ran.
    $null = $script:child.Handle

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
        $script:running = $false
        $code = $script:child.ExitCode
        # A resumed install that was already approved never reads the record.
        # The log lines are already in the window and in the app's own logs.
        $succeeded = ($code -eq 0 -and (Test-Path -LiteralPath $script:readyFlag))
        if ($script:updating) {
            foreach ($file in @($script:eventFile, $script:outFile, $script:errFile)) {
                if ($file) { Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue }
            }
            $window.FixButton.IsEnabled = $true
            $window.PrimaryButton.IsEnabled = $true
            $window.CleanupButton.IsEnabled = $true
            $script:skipUpdate = $true
            if ($code -eq 0) {
                Set-Progress 100 '已更新到最新版' '正在打开 RGBMoCap'
                Open-Installed 'body'
            } else {
                Set-Progress 100 '这次没有更新' '当前版本照常可用，点「打开 RGBMoCap」先用着；原因在下面的日志里。'
                $window.PrimaryButton.Content = '打开 RGBMoCap'
            }
            return
        }
        $drop = @($script:stampFile, $script:eventFile)
        if ($succeeded) { $drop += @($script:outFile, $script:errFile) }
        foreach ($file in $drop) {
            if ($file) { Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue }
        }
        $window.FixButton.IsEnabled = $true
        $window.PrimaryButton.IsEnabled = $true
        $window.CleanupButton.IsEnabled = $true
        if ($succeeded) {
            Set-Progress 100 '安装完成' '正在打开 RGBMoCap'
            Show-Idle $false
            $window.StageText.Text = '安装完成'
            $window.DetailText.Text = '展开上面的「发送到 Maya」，照着五步就能接到角色上。'
            $window.ConsentBox.Visibility = 'Collapsed'
            $window.PrimaryButton.Content = '打开 RGBMoCap'
        } else {
            Set-Progress $window.Bar.Value '安装没有完成' '下面的日志是失败原因；把最后几行发回给维护者。'
            $window.PrimaryButton.Content = '重试安装'
            $window.ConsentBox.Visibility = 'Visible'
            Add-Log ('完整日志：' + $script:outFile)
            $rejected = ($script:logLines | Where-Object { $_ -match 'expected neutral SMPL-X NPZ format|Select the extracted neutral' })
            if ($rejected -and $script:bodyCopied -and (Test-Path -LiteralPath $script:bodyCopied)) {
                # Only the copy this window made; a file the member placed by hand stays.
                Remove-Item -LiteralPath $script:bodyCopied -Force -ErrorAction SilentlyContinue
                $script:bodyCopied = $null
                $window.DetailText.Text = '选的文件不是 SMPL-X v1.1 中性模型，已移除这份副本；重试时会让你重新选择。'
            } elseif ($rejected) {
                $window.DetailText.Text = ('SMPL-X 文件格式不对。换一份正确的文件放到 ' +
                    (Join-Path $bodyRoot 'model-inputs') + ' 再重试。')
            }
        }
    })
    $script:timer.Start()
}

function Start-Detached([string]$app) {
    # Run the program itself, not RGBMoCap.cmd: the batch file always owns a
    # console window. A windowless cmd host owns the log redirection, so the
    # app window shows normally and its output still lands in a log.
    $python = Join-Path $app 'runtime/python.exe'
    if (!$app -or !(Test-Path -LiteralPath $python)) {
        Set-Progress $window.Bar.Value '程序没有打开' '这台电脑的安装不完整。'
        Add-Log ('没有找到运行环境：' + $python)
        Add-Log '点「清理本机数据」选「全部删除」，再回来重新安装。'
        return $false
    }
    $logDir = Join-Path $app '.setup/logs'
    $null = [IO.Directory]::CreateDirectory($logDir)
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $out = Join-Path $logDir ('app-' + $stamp + '.log')
    $err = Join-Path $logDir ('app-' + $stamp + '.err.log')
    $progress = Join-Path $logDir ('startup-' + $stamp + '.jsonl')
    $command = '/d /c ""' + $python + '" -I -X utf8 -u -B launch_source.py 1>"' + $out + '" 2>"' + $err + '""'
    $start = New-Object Diagnostics.ProcessStartInfo ((Join-Path $env:SystemRoot 'System32\cmd.exe'), $command)
    $start.UseShellExecute = $false
    $start.CreateNoWindow = $true
    $start.WorkingDirectory = $app
    $start.EnvironmentVariables['RGB_MOCAP_STARTUP_PROGRESS'] = $progress
    $script:openStarted = Get-Date
    $script:openApp = $app
    $script:openOut = $out
    $script:openErr = $err
    $script:openProgress = $progress
    $script:openOffset = 0
    $script:openShown = $false
    $script:updating = $false
    $script:running = $true
    $window.Bar.Value = 0
    Set-Step 5 ''
    Set-Progress 5 '正在打开 RGBMoCap' '启动程序'
    $window.PrimaryButton.IsEnabled = $false
    $script:openProcess = [Diagnostics.Process]::Start($start)
    $script:openTimer = New-Object Windows.Threading.DispatcherTimer
    $script:openTimer.Interval = [TimeSpan]::FromMilliseconds(250)
    $script:openTimer.Add_Tick({ Update-OpenProgress })
    $script:openTimer.Start()
    return $true
}

function Update-OpenProgress {
    # Startup stages written by the app (tools/source_launch.py, app.py). The
    # window closes once the desktop window is actually on screen.
    $chunk = Read-New $script:openProgress ([ref]$script:openOffset)
    foreach ($line in ($chunk -split "`r?`n")) {
        if (!$line) { continue }
        try { $e = $line | ConvertFrom-Json } catch { continue }
        switch ([string]$e.stage) {
            'verify'  { Set-Progress 15 '正在打开 RGBMoCap' '校验运行环境' }
            'runtime' { Set-Progress 30 '正在打开 RGBMoCap' '加载运行环境' }
            'qt'      { Set-Progress 50 '正在打开 RGBMoCap' '加载界面组件' }
            'window'  { Set-Progress 75 '正在打开 RGBMoCap' '创建主窗口' }
            'shown'   { $script:openShown = $true; Set-Progress 100 'RGBMoCap 已打开' '桌面端窗口已经出现，这个窗口马上关闭。' }
        }
    }
    $elapsed = ((Get-Date) - $script:openStarted).TotalSeconds
    # Between signals, creep forward so a slow first start never looks frozen.
    if (!$script:openShown -and $window.Bar.Value -lt 95) {
        Set-Progress ([math]::Min(95, $window.Bar.Value + 0.15)) $window.StageText.Text $window.DetailText.Text
    }
    $script:openProcess.Refresh()
    if ($script:openProcess.HasExited -and !$script:openShown) {
        $script:openTimer.Stop()
        $script:running = $false
        $window.PrimaryButton.IsEnabled = $true
        Set-Progress $window.Bar.Value '程序没有打开' '启动后退出了，原因在下面的日志里。'
        $printed = $false
        foreach ($file in @($script:openOut, $script:openErr)) {
            foreach ($text in (Get-Content -LiteralPath $file -Encoding UTF8 -ErrorAction SilentlyContinue | Select-Object -Last 12)) {
                Add-Log $text; $printed = $true
            }
        }
        if (!$printed) { Add-Log '（程序没有输出）' }
        Add-Log ('完整日志：' + $script:openOut)
        return
    }
    if ($script:openShown -and $elapsed -gt 0) {
        $script:openTimer.Stop()
        $script:running = $false
        $script:openProcess.Dispose()
        Remove-Item -LiteralPath $script:openProgress -Force -ErrorAction SilentlyContinue
        $closer = New-Object Windows.Threading.DispatcherTimer
        $closer.Interval = [TimeSpan]::FromMilliseconds(900)
        $closer.Add_Tick({ $this.Stop(); $window.Close() })
        $closer.Start()
        return
    }
    if (!$script:openShown -and $elapsed -gt 180) {
        # The app is still running; it may just be slow. Leave it, and say so.
        $script:openTimer.Stop()
        $script:running = $false
        $window.PrimaryButton.IsEnabled = $true
        Set-Progress 95 '桌面端还在加载' '已经等了 3 分钟。程序仍在运行，窗口应该很快出现；可以关掉这个启动器。'
    }
}

function Open-Installed([string]$route) {
    $app = switch ($route) { 'body' { $bodyApp } 'legacy' { (Get-State).Legacy } default { $localApp } }
    # The window stays up with progress until the desktop window appears.
    $null = Start-Detached $app
}

function Show-Cleanup {
    if (!(Test-Path -LiteralPath $cleanupScript)) {
        [System.Windows.MessageBox]::Show('共享盘上缺少 tools\team_cleanup_install.ps1，无法清理。', 'RGBMoCap') | Out-Null
        return
    }
    if ($script:child -and !$script:child.HasExited) {
        [System.Windows.MessageBox]::Show('安装还在进行，等它结束再清理。', 'RGBMoCap') | Out-Null
        return
    }
    $xaml = @'
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="清理本机数据" Height="560" Width="740"
        WindowStartupLocation="CenterOwner" Background="#0F1319"
        FontFamily="Microsoft YaHei UI" Foreground="#E6EDF5">
  <Grid Margin="24,20">
    <Grid.RowDefinitions>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="*"/>
      <RowDefinition Height="Auto"/>
      <RowDefinition Height="Auto"/>
    </Grid.RowDefinitions>
    <StackPanel Grid.Row="0">
      <TextBlock Text="清理本机数据" FontSize="20" FontWeight="SemiBold" Foreground="#FFFFFF"/>
      <TextBlock Name="CleanSummary" Text="正在统计占用，几秒到半分钟…" FontSize="12"
                 Foreground="#7F8EA3" Margin="0,6,0,0" TextWrapping="Wrap"/>
    </StackPanel>
    <TextBlock Grid.Row="1" FontSize="11" Foreground="#66758A" Margin="0,10,0,0" TextWrapping="Wrap"
               Text="只处理本机 %LOCALAPPDATA% 下的安装目录。共享盘、Maya 的动作收藏和发送队列都不会被删除。"/>
    <Border Grid.Row="2" Background="#0B0F14" CornerRadius="10" Margin="0,12,0,0" Padding="12">
      <ScrollViewer VerticalScrollBarVisibility="Auto">
        <TextBox Name="CleanOut" Background="Transparent" BorderThickness="0" Foreground="#8FA0B5"
                 FontFamily="Consolas" FontSize="11" IsReadOnly="True" TextWrapping="NoWrap"
                 HorizontalScrollBarVisibility="Auto" VerticalScrollBarVisibility="Disabled"/>
      </ScrollViewer>
    </Border>
    <StackPanel Grid.Row="3" Margin="0,14,0,0">
      <RadioButton Name="CleanA" GroupName="level" IsChecked="True" Foreground="#DCE6F2" FontSize="12"
                   Content="只清下载缓存：安装照常能用，一般能腾出最多空间"/>
      <RadioButton Name="CleanB" GroupName="level" Foreground="#DCE6F2" FontSize="12" Margin="0,7,0,0"
                   Content="清缓存和模型：程序还能打开，下次用到时重新导入或下载模型"/>
      <RadioButton Name="CleanC" GroupName="level" Foreground="#DCE6F2" FontSize="12" Margin="0,7,0,0"
                   Content="全部删除：连安装目录里的工程和场景一起删，会再确认一次"/>
    </StackPanel>
    <Grid Grid.Row="4" Margin="0,16,0,0">
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="*"/>
        <ColumnDefinition Width="Auto"/>
        <ColumnDefinition Width="Auto"/>
      </Grid.ColumnDefinitions>
      <TextBlock Name="CleanNote" Grid.Column="0" FontSize="11" Foreground="#66758A"
                 VerticalAlignment="Center" TextWrapping="Wrap"/>
      <Button Name="CleanCancel" Grid.Column="1" Content="关闭" Padding="18,9" Margin="0,0,10,0"
              Background="#25303F" Foreground="#DCE6F2" BorderThickness="0"/>
      <Button Name="CleanRun" Grid.Column="2" Content="开始清理" Padding="24,10"
              Background="#FF8A7A" Foreground="#1A0F0C" BorderThickness="0" FontWeight="SemiBold" IsEnabled="False"/>
    </Grid>
  </Grid>
</Window>
'@
    $clean = [Windows.Markup.XamlReader]::Load((New-Object Xml.XmlNodeReader ([xml]$xaml)))
    foreach ($name in 'CleanSummary','CleanOut','CleanA','CleanB','CleanC','CleanNote','CleanCancel','CleanRun') {
        $script:cleanWindow = $clean
        $clean | Add-Member -MemberType NoteProperty -Name $name -Value ($clean.FindName($name)) -Force
    }
    $clean.Owner = $window
    $script:cleanLines = New-Object System.Collections.Generic.List[string]
    $script:cleanPhase = 'list'
    $script:cleanProc = $null
    $script:cleanOut = ''
    $script:cleanErr = ''
    $script:cleanOffset = 0
    $script:cleanErrOffset = 0
    $script:cleanTimer = New-Object Windows.Threading.DispatcherTimer
    $script:cleanTimer.Interval = [TimeSpan]::FromMilliseconds(400)

    $script:startClean = {
        param([string]$Arguments)
        $script:cleanOut = Join-Path $env:TEMP ('rgmocap-clean-' + [guid]::NewGuid().ToString('N') + '.log')
        $script:cleanErr = $script:cleanOut + '.err.log'
        $script:cleanOffset = 0
        $script:cleanErrOffset = 0
        $script:cleanLines.Clear()
        $script:cleanWindow.CleanOut.Text = ''
        $script:cleanProc = Start-Process -FilePath (Join-Path $env:SystemRoot 'System32/WindowsPowerShell/v1.0/powershell.exe') `
            -ArgumentList $Arguments -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput $script:cleanOut -RedirectStandardError $script:cleanErr
        $script:cleanTimer.Start()
    }

    $script:cleanTimer.Add_Tick({
        $out = Read-New $script:cleanOut ([ref]$script:cleanOffset)
        $err = Read-New $script:cleanErr ([ref]$script:cleanErrOffset)
        foreach ($chunk in @($out, $err)) {
            if (!$chunk) { continue }
            foreach ($line in ($chunk -split "`r?`n")) { if ($line) { $script:cleanLines.Add($line) } }
        }
        if ($out -or $err) {
            $script:cleanWindow.CleanOut.Text = ($script:cleanLines -join "`r`n")
            $script:cleanWindow.CleanOut.ScrollToEnd()
        }
        if (!$script:cleanProc) { return }
        $script:cleanProc.Refresh()
        if (!$script:cleanProc.HasExited) { return }
        $script:cleanTimer.Stop()
        foreach ($file in @($script:cleanOut, $script:cleanErr)) {
            Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue
        }
        $script:cleanWindow.CleanRun.IsEnabled = $true
        if ($script:cleanPhase -eq 'list') {
            $script:cleanWindow.CleanSummary.Text = '统计完成。选一种清理方式，再点「开始清理」。'
        } else {
            $script:cleanWindow.CleanSummary.Text = '清理结束。'
            $script:cleanWindow.CleanNote.Text = '本机状态已刷新；需要的话可以再清一次。'
            $null = Update-Chips
            Show-Idle $false
        }
    })

    $clean.CleanCancel.Add_Click({ $script:cleanWindow.Close() })
    $clean.CleanRun.Add_Click({
        if ($script:cleanPhase -ne 'list') { return }
        if (!$script:cleanProc -or !$script:cleanProc.HasExited) { return }
        $level = if ($script:cleanWindow.CleanC.IsChecked) { 'C' } elseif ($script:cleanWindow.CleanB.IsChecked) { 'B' } else { 'A' }
        if ($level -eq 'C') {
            $message = "全部删除会连同安装目录里的工程和场景一起删掉：`n`n" +
                (Join-Path $env:LOCALAPPDATA 'RGBMoCapTeam*\app\projects') +
                "`n`n要保留的工程先复制出去。继续吗？"
            $answer = [System.Windows.MessageBox]::Show($message, 'RGBMoCap', 'OKCancel', 'Warning')
            if ($answer -ne 'OK') { return }
        }
        $script:cleanPhase = 'run'
        $script:cleanWindow.CleanRun.IsEnabled = $false
        $script:cleanWindow.CleanNote.Text = '正在清理，别关这个窗口…'
        $script:cleanWindow.CleanSummary.Text = '正在清理…'
        $argument = '-NoLogo -NoProfile -ExecutionPolicy Bypass -File "' + $cleanupScript + '" -Level ' + $level + ' -Yes'
        & $script:startClean $argument
    })

    $argument = '-NoLogo -NoProfile -ExecutionPolicy Bypass -File "' + $cleanupScript + '" -ListOnly'
    & $script:startClean $argument
    $null = $clean.ShowDialog()
    $script:cleanTimer.Stop()
    if ($script:cleanProc -and !$script:cleanProc.HasExited) {
        try { Stop-Process -Id $script:cleanProc.Id -Force -ErrorAction SilentlyContinue } catch { }
    }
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

$window.CleanupButton.Add_Click({ Show-Cleanup })

$window.FixButton.Add_Click({
    $reg = Join-Path $env:SystemRoot 'System32/reg.exe'
    try {
        $null = Start-Process -FilePath $reg -Wait -PassThru -Verb RunAs -WindowStyle Hidden -ArgumentList @(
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
    if ($route -eq 'body' -and !$state.Body -and $state.Legacy) { Open-Installed 'legacy'; return }
    $installed = if ($route -eq 'gemx') { $state.Gemx } else { $state.Body }
    if ($installed -and $route -eq 'body' -and (Test-BodyUpdate)) { Start-Install 'body' -Update; return }
    if ($installed) { Open-Installed $route; return }
    $chips = Update-Chips
    if ($route -eq 'gemx' -and !$chips.Gpu) {
        $script:logLines.Clear()
        Add-Log 'GEM-X 需要 Turing 或更新的 NVIDIA 显卡，这台机器没有检测到。'
        Add-Log '可以先选 GVHMR 路线，或确认显卡与驱动后再试。'
        return
    }
    if (!$chips.Long) {
        $window.NoteText.Text = '先点右边的「开启长路径」；安装器会创建超过 260 字符的路径。'
        return
    }
    if (!$window.ConsentBox.IsChecked) {
        $window.NoteText.Text = '请先勾选上面的条款确认。'
        return
    }
    if ($route -eq 'body') {
        if (!(Test-Path -LiteralPath $bodyScript) -or !(Test-Path -LiteralPath $onlineScript)) {
            [System.Windows.MessageBox]::Show('共享盘上缺少 GVHMR 安装脚本，请联系维护者。', 'RGBMoCap') | Out-Null
            return
        }
        if (!(Get-BodyFile)) {
            $window.NoteText.Text = '没有选定 SMPL-X，安装没有开始。'
            return
        }
    }
    Start-Install $route
})

$initial = Get-State
if (!$initial.Gemx -and $initial.Body) { $window.RouteGvhmr.IsChecked = $true }
$state = Update-Chips
Show-Idle $true

if ($SelfTest) {
    $found = @('RouteGemx','RouteGvhmr','ChipLong','ChipGpu','ChipDisk','StageText','DetailText','Bar',
               'ConsentBox','LogBox','NoteText','FixButton','DefaultsButton','CleanupButton',
               'MayaGuide','MayaSteps','PrimaryButton') |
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
