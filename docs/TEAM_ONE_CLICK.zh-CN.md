# Windows 团队双击启动（GVHMR 单人身体）

成员只双击 `启动RGBMoCap.cmd`。入口先启动或继续原有团队安装；新电脑若有完整的离线包结构，则调用严格离线安装；否则优先进入已发布的 **GVHMR 身体精简版**联网首装（未发布精简程序包时才用原来的完整版联网首装）。**离线安装失败时不会改走联网。** `离线安装RGBMoCap.cmd` 始终只用离线。

身体精简版首次部署**先检查**使用者本人获准的 `SMPLX_NEUTRAL.npz`，再开始下载。提前放在 `%LOCALAPPDATA%\RGBMoCapTeamGVHMRBody\model-inputs` 可自动识别；否则第一次双击时选一次。没有文件或把压缩包改名成 `.npz` 的情况会提前提示，不必等几 GB 下载完成。程序不代注册或下载 SMPL-X。使用者阅读适用条款并确认一次后，由脚本安装运行时、导入个人模型，再从官方渠道下载并校验 YOLOv8x、GVHMR、HMR2 和 ViTPose。就绪后双击不重装、不重复下载或选文件。不需要手装 Python 或改系统策略。

共享目录只用于分发。精简版安装在 `%LOCALAPPDATA%\RGBMoCapTeamGVHMRBody\app`。原先离线版的 `%LOCALAPPDATA%\RGBMoCapTeam\app` 和完整版联网安装的 `%LOCALAPPDATA%\RGBMoCapTeamOnlineGVHMR\app` 保持不变；不会转换、搬移或覆盖上一版的运行环境、项目、模型或设置。公司应用或联网限制仍由 IT 管理。

## GVHMR 身体精简版减掉了什么

`install.cmd --profile gvhmr-body` 只为新目录安装官方锁中已有的 `shared`、`gui` 两组；不装 ExMR、FlowHMR、HTD、HandFlow 的运行时或 Python 3.12，也不准备可选相机支持。固定远程 Python 轮子从 **7.50 GB 降到 3.68 GB**，少 **3.82 GB（约 51%）**。这是依赖轮子体积，不是整体下载量。仍保留 FFmpeg、Blender 的 Maya 兼容导出、基础模型和原 GVHMR 推理；五个基础模型约 **5.3 GiB**，不会因为精简安装消失。身体版首次安装需为运行环境预留 **24 GiB**，另计模型、视频和工作数据。

精简版用于单人全身重建与身体重定向，不是完整版的无损功能替代。默认关闭不在本版本范围的增强项，不能打开需其他引擎或相应增强运行时的已保存项目。普通 `install.cmd` 仍安装完整版。不要在既有安装目录切换 profile。

维护者从已验收版本制作 `payload/body-source.zip`（ZIP 中只有一个 `RGBMoCap/` 顶层源码目录），并且只在可信发布副本 `tools/team_gvhmr_body.ps1` 填入 **Git 修订号和独立校验过的 SHA-256**。保留原 `payload/source.zip` 和严格离线入口；不替换已安装程序。精简版首次联网仍必须由操作者同意。

## 发布入口和固定程序包

只从可信维护者控制的共享目录运行脚本。`Start_Team_RGBMoCap.cmd` 可改名 `启动RGBMoCap.cmd`，`Start_Team_RGBMoCap_Offline.cmd` 可改名 `离线安装RGBMoCap.cmd`。保留 `tools/team_start.ps1`、`tools/team_desktop.ps1`、`tools/team_gvhmr_online.ps1` 的相对路径。联网首装读取固定发行版的 `payload/source.zip`；它必须通过启动脚本中预置的 SHA-256 校验，不能从共享目录的任意文件重新建立信任。通过供应方渠道取得模型和运行环境，不用把成员机器的缓存搬到共享盘。

## 减少联网首装的重复下载（可选）

维护者可以在 `payload/support-cache` 放获准分发的固定组件：`uv.exe`（0.13.1）、`blender-4.5.0.zip`、`ffmpeg-7.1.1.zip`。联网首装经操作者确认后，若本机还缺对应文件，会按程序包自带锁校验大小与 SHA-256，再放入本机官方安装缓存。不会覆盖已有缓存；缺失或校验失败时仍由官方联网安装器处理。这里不是 wheel 镜像，也不是完整离线包。

身体版还支持同目录中的一个固定 wheel：`torch-2.7.1+cu128-cp310-cp310-win_amd64.whl`。这一份约 **3.27 GB**，占 3.68 GB 运行依赖的约 **89%**。维护者只在核清这一原始 Windows CUDA 发行物（含 CUDA、cuDNN 等随包动态库）的分发条款后置入。它必须和固定程序包 `installer/runtime-lock.json` 里 `shared` 的 PyTorch 条目同名、同大小、同 SHA-256。脚本只在新装或未完成的身体版首装中尝试复制，校验失败或缺文件就继续走官方安装器；不覆盖本机已有完整 wheel。**支持这个目录不等于已发布 wheel，也不会跳过模型下载。**

开源组件并非一概需要另行申请；转发仍须遵循实际发行包的许可。保留原始归属、许可，并按 GPL 等条款提供匹配源码。例如 Blender 4.5.0 有[含库源码](https://download.blender.org/source/blender-with-libraries-4.5.0.tar.xz)，其 Windows 原包里的 Microsoft 运行库要另外核对；Gyan FFmpeg `full_build` 的[核心源码](https://ffmpeg.org/releases/ffmpeg-7.1.1.tar.xz)不等同于该完整 Windows 构建所需的依赖、补丁和脚本。未确认具体发行包转发条件前，继续让官方安装器从原来的上游渠道获取，不转发整份运行缓存或模型。

### 为什么暂不把 GEM-X 改成默认

已验收的 GVHMR 身体版首次从外网取得的锁定 wheels 和四个公开模型约 **9.24 GB**，另计媒体工具等；个人 SMPL-X 约 **109 MB**，不由脚本下载。现有 GEM-X 试用入口还会装完整基础运行时、独立 GEM-X 依赖和九个模型文件，按锁定文件估算约 **18.4 GB**，同样未计媒体工具等；这是体积比较，不是实测安装时长。GEM-X 身体链路不需要 SMPL-X，NVIDIA 的[模型条款](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-open-model-license/)允许满足条件后分发其覆盖的模型；SOMA-X 模型卡标注 Apache-2.0。两者都不是对一整套 Windows 安装包的授权；单独来源的 HumanArt 检测器、运行库等还要分别核对。待真实视频的 Maya 重定向验收通过、整包分发条件齐备，并用空白机器验证首装更快，再考虑替换团队默认。

## 清理旧版的安装下载缓存

`Cleanup_Team_RGBMoCap_Downloads.cmd` 仅适用于**已经完成**的旧团队联网完整版 `%LOCALAPPDATA%\RGBMoCapTeamOnlineGVHMR\app`。双击先查看估计大小，关闭程序和安装窗口，再输入 `CLEAN` 才删除。也可直接调用 `tools/team_cleanup_downloads.ps1` 只预览，`-ListFiles` 显示候选文件名。脚本在锁定安装后只清理与本机已完成安装记录、大小和 SHA-256 吻合的轮子与两份媒体压缩包；不删未完成的下载、运行环境、模型、项目、动作库、其他安装或网络共享文件。未来修复安装可能重新下载这些包。

不要在安装中运行清理，也不要为了换精简版而手动拆掉完整版的运行环境。此脚本只节省磁盘空间，不会加快正在进行的安装或把旧版转换为精简版。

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
