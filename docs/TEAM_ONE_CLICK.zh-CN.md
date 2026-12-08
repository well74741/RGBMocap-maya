# Windows 团队双击启动（GVHMR 身体离线版）

首轮目标是单人全身动捕。在发布素材齐备时，成员只双击 `启动RGBMoCap.cmd`：第一次在本机离线安装固定运行环境，后台导入五个基础模型，随后打开桌面端。第二次直接打开已装好的本机版本，不重新安装、不重复导入已就绪模型。无需手装全局 Python，也不需要用管理员身份改系统设置。

共享目录只用于分发。组员的运行环境、模型、视频、项目和设置都在 `%LOCALAPPDATA%\RGBMoCapTeam\app`；Maya Connect 的动作库和传输回执仍各自在本机。建议本机预留约 **50 GiB** 的空闲空间（项目另计）。既有 RGBMoCap 完整版不属于这个目录，启动器不会覆盖它。已有团队安装固定在原版本；更换共享发布包不会自动重装或迁移成员数据。

## 维护者一次性准备

只从可信维护者控制的目录运行脚本。把 `Start_Team_RGBMoCap.cmd`（可改名 `启动RGBMoCap.cmd`）和 `tools/team_desktop.ps1` 保持相对位置，按下列结构准备**已获授权分发**的素材：

```text
目录/
  启动RGBMoCap.cmd
  tools/team_desktop.ps1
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
- **模型**：只放这五份文件。厂商仅授权本人使用的文件（如适用的 SMPL-X）不要放共享盘。对单个成员，管理员可以把成员**本人已获准使用**的文件提前放在 `%LOCALAPPDATA%\RGBMoCapTeam\model-inputs`，文件名保持不变。启动器优先读取该成员本机的文件，其余从 `payload/models` 取。不会代注册、接受条款、抓取外网权重或扫描其他用户目录。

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

- **素材齐全**：双击启动。首次会显示安装进度，耗时取决于本机磁盘和共享盘读取速度。后台只补齐缺少的基础模型，使用官方 CLI 校验和导入，不覆盖已就绪模型。
- **缺素材**：启动器显示缺少的路径或模型，不静默联网，也不会在未完成安装时启动桌面端。找组内维护者补齐获准的素材，再点同一个入口。
- **验收**：维护者可在发布目录运行 `powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\team_desktop.ps1 -LocalRoot "D:\RGBMoCap-Team-QA" -PrepareOnly`，测试安装和模型导入而不弹出桌面端。使用独立本机目录，不用成员的工作目录。之后再次运行同一命令，应复用本机环境，已就绪的五项不再导入。

仅看到入口、说明和清单，**并不意味着运行环境和模型已获准分发或已经上传**。内网共享不替代各项许可；没有经审核的完整素材时，任何成员都不能靠这个入口直接完成首次离线部署。
