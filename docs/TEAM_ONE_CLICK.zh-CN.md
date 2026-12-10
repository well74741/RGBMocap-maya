# Windows 团队双击启动（GVHMR 单人身体）

成员只双击 `启动RGBMoCap.cmd`。入口会先走已有团队安装；新电脑若有完整的离线包结构，则调用严格离线安装；否则进入清楚标明联网的 GVHMR 首装。**离线安装失败时不会改走联网。** 单独的 `离线安装RGBMoCap.cmd` 始终只用离线，适用于不能连接外网的电脑。

联网首装需要使用者阅读适用条款并确认一次。随后自动安装运行环境，从官方渠道下载并校验 YOLOv8x、GVHMR、HMR2 和 ViTPose。SMPL-X 不代注册或下载：已有本人获准的 `SMPLX_NEUTRAL.npz` 会后台导入；还没预置时，使用者取得后选择一次文件即可。就绪后直接打开带身体配置的桌面端，后续双击不重装、不重复下载和导入。不需要手装 Python 或改系统策略。

共享目录只用于分发。离线安装在 `%LOCALAPPDATA%\RGBMoCapTeam\app`，联网首装在 `%LOCALAPPDATA%\RGBMoCapTeamOnlineGVHMR\app`；已有完整版、项目、模型、缓存和设置不会被覆盖。已有团队安装仍按原版本启动，换共享包不会强制升级本机安装。建议预留约 **50 GiB** 本机空间（视频与项目另计）；公司应用或联网限制仍由 IT 管理。

## 发布入口和固定程序包

只从可信维护者控制的共享目录运行脚本。`Start_Team_RGBMoCap.cmd` 可改名 `启动RGBMoCap.cmd`，`Start_Team_RGBMoCap_Offline.cmd` 可改名 `离线安装RGBMoCap.cmd`。保留 `tools/team_start.ps1`、`tools/team_desktop.ps1`、`tools/team_gvhmr_online.ps1` 的相对路径。联网首装读取固定发行版的 `payload/source.zip`；它必须通过启动脚本中预置的 SHA-256 校验，不能从共享目录的任意文件重新建立信任。通过供应方渠道取得模型和运行环境，不用把成员机器的缓存搬到共享盘。

## 减少联网首装的重复下载（可选）

维护者可以在 `payload/support-cache` 放获准分发的固定组件：`uv.exe`（0.13.1）、`blender-4.5.0.zip`、`ffmpeg-7.1.1.zip`。联网首装经操作者确认后，若本机还缺对应文件，会按程序包自带锁校验大小与 SHA-256，再放入本机官方安装缓存。不会覆盖已有缓存；缺失或校验失败时仍由官方联网安装器处理。这里不是 wheel 镜像，也不是完整离线包。

开源组件并非一概需要另行申请；转发仍须遵循实际发行包的许可。保留原始归属、许可，并按 GPL 等条款提供匹配源码。例如 Blender 4.5.0 有[含库源码](https://download.blender.org/source/blender-with-libraries-4.5.0.tar.xz)，其 Windows 原包里的 Microsoft 运行库要另外核对；Gyan FFmpeg `full_build` 的[核心源码](https://ffmpeg.org/releases/ffmpeg-7.1.1.tar.xz)不等同于该完整 Windows 构建所需的依赖、补丁和脚本。未确认具体发行包转发条件前，继续让官方安装器从原来的上游渠道获取，不转发整份运行缓存或模型。

## 额外配置严格离线包（可选）

需要首次也不访问外网时，再按以下结构补齐**已获授权分发**的素材：

```text
目录/
  启动RGBMoCap.cmd
  离线安装RGBMoCap.cmd
  tools/team_start.ps1
  tools/team_desktop.ps1
  tools/team_gvhmr_online.ps1
  payload/
    release.json
    source.zip
    seed/
      offline-seed.json
      .setup/...
      assets/...
    models/
      yolov8x.pt
      gvhmr_siga24_release.ckpt
      epoch=10-step=25000.ckpt
      vitpose-h-multi-coco.pth
      SMPLX_NEUTRAL.npz
```

- **源码**：使用含 `Install_Offline.cmd` 的已验收提交。准备 ZIP 时，应为**单个 `RGBMoCap/` 顶层目录**，例如 `git archive --format=zip --prefix=RGBMoCap/ --output=source.zip <已验收提交的完整哈希>`。不要把安装后的目录、`.git`、本地数据、模型或缓存塞进源码 ZIP。
- **运行素材**：使用[现有离线安装流程](OFFLINE_BODY.zh-CN.md)生成与源码锁相符、已获授权的 seed。运行环境仍使用官方六组固定依赖；模型范围仅为身体配置，不是把运行环境裁剪到单一引擎。
- **模型**：只放获准分发的五项基础文件。厂商仅授权本人使用的文件（如适用的 SMPL-X）不要放共享盘。可以把成员**本人已获准使用**的文件提前放在其本机 `%LOCALAPPDATA%\RGBMoCapTeam\model-inputs`，文件名必为 `SMPLX_NEUTRAL.npz`。严格离线从这些已备好的文件导入；联网首装也会查这个个人入口，或使用 `%LOCALAPPDATA%\RGBMoCapTeamOnlineGVHMR\model-inputs`。程序不代注册、接受条款或扫描他人的目录。

最后在 `payload` 中生成发布清单。把示例里的修订号换成实际源码 ZIP 对应的完整提交哈希。先用空白本机目录验收，再发布清单和素材；组员需要对发布目录有读取权限，写权限建议只给维护者。

```powershell
$revision = 'b7ce9960f79711250547faba7b4c7c7a103dd0f2'
[ordered]@{
    schema = 1
    revision = $revision
    source_sha256 = (Get-FileHash -LiteralPath .\source.zip -Algorithm SHA256).Hash.ToLowerInvariant()
    seed_sha256 = (Get-FileHash -LiteralPath .\seed\offline-seed.json -Algorithm SHA256).Hash.ToLowerInvariant()
} | ConvertTo-Json | Set-Content -LiteralPath .\release.json -Encoding ASCII
```

## 使用与验收

- **就绪后**：双击直接启动。不换现有安装路径，不覆盖已就绪模型和偏好。
- **严格离线缺素材**：列出缺项并停止，绝不改走联网。如果明确要用联网首装，应从尚未安装的成员本机目录走统一入口，而不是绕过旧安装的修复检查。
- **验收**：维护者可在发布目录运行 `powershell -NoProfile -STA -ExecutionPolicy Bypass -File .\tools\team_start.ps1 -LocalDataRoot "D:\RGBMoCap-Team-QA" -PlanOnly`，只看会走哪条路线。用独立目录并改为 `-PrepareOnly` 可验证安装和模型就绪而不打开桌面端；如果走联网分支，真实首次联网仍需要操作者在控制台确认。

仅看到入口、说明和清单，**并不意味着运行环境和模型已获准分发或已经上传**。内网共享不替代各项许可；没有经审核的完整素材时，任何成员都不能靠这个入口直接完成首次离线部署。
