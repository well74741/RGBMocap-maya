# GEM-X 团队试用：共享盘优先，免 SMPL-X 注册

独立入口 `Start_Team_GEMX.cmd`（共享盘 `首次联网启动-GEMX.cmd`）首次安装**整套取自团队共享盘**：程序、两个私有 Python、全部固定安装包、媒体工具、GEM-X 上游源码、模型和辅助数据，逐份校验大小与 SHA-256。缺任何一项就明确报错停止，**不会静默改用外网**。它不修改原有 GVHMR 入口、开发副本或个人数据。

## 成员怎样用

1. 双击配好的 GEM-X 试用入口。首次需要能读共享盘并访问尚未预置项的官方来源。程序安装在成员自己的 `%LOCALAPPDATA%\RGBMoCapTeamGEMX\app`，不在共享盘运行。使用者自行阅读条款并确认后，脚本先校验并复制已预置的安装依赖和模型，缺项才从上游补齐。**无须注册或导入 SMPL-X、SMPL-H、MANO；不会代替操作者接受条款。**
2. 就绪后自动打开桌面端。以后双击同一入口打开已就绪的本机程序，不重复复制、安装或确认。成员项目、缓存和模型留在本机。共享盘读不到时会明确报错，不会改用外网；公司设备管控联系 IT，脚本不修改系统策略。
3. 使用固定镜头、单个主要人物、无遮挡的短视频，选择 **GEM-X → 重建 3D 动作**。与 SMPL-X 的受注册人体模板不同，GEM-X 使用 SOMA Native77。它有自己的适用范围和模型条款。**这不是多人或移动镜头版。**
4. 使用支持 Native77 的新版 **Maya Connect**。点桌面端的「发送到 Maya」，或者导出 **通用、Maya 兼容、T-pose 并添加前置 T 姿势**的 Native77 FBX 后从 Maya 面板导入。选择 AdvancedSkeleton 角色与目标层，再应用。重定向仍只处理身体控制器，不自动给手指写键。发送限定同机、同一用户；跨机请交付兼容 FBX。

需要 Windows x64、Turing 或更新的 NVIDIA GPU、R580 或以上驱动和兼容 OpenGL。**还要求这台机器已开启长路径支持**：安装器会在 `.setup\staging` 下生成约 270 个字符的路径，Windows 默认拒绝，会在安装中途以「系统找不到指定的路径」失败。管理员执行一次 `reg add "HKLM\SYSTEM\CurrentControlSet\Control\FileSystem" /v LongPathsEnabled /t REG_DWORD /d 1 /f`，不用重启；入口会在复制任何文件前先检查这一项并给出该命令。初始化桌面端和 GEM-X 需要额外磁盘空间（基础环境约 32.4 GiB 预检，GEM-X 准备需要另留空间，模型约 7.1 GiB；项目和缓存另计），建议预留 **60 GiB** 以上。

## Maya 内一键

共享盘 `RGBMoCap/Maya启动代码.txt` 现在直接调用 `maya_tools/rgbmocap_team_launch.py`：已部署的机器打开面板；未部署的机器自动拉起共享盘上的安装入口，装好后面板自动打开。首次仍需操作者在安装窗口里自行确认一次上游条款。

引擎可以预构建（`gemx-payload/engine/gemx-engine-*.zip`）：启动器把它解压到本机、按本机路径重写 `pyvenv.cfg`、从 `runtime_exmr` 补回同源 CUDA DLL，再运行官方 `installer/verify_gemx.py` 校验后才登记。校验不过就回退到本机安装。成员不执行 pip。

## 维护者打包

- **只预置原始发行文件，不发布个人模型、已安装运行环境、整份缓存或凭证。** `gemx-payload/model-cache/` 使用模型在 `installer/gemx-models.json` 中规定的文件名；入口只按这份清单接收文件，不按目录里出现的任意文件名导入。九份文件全部来自固定版本的上游发行：四份 NVIDIA GEM-X（含 ViTPose）与四份 SOMA-X 按各自许可声明，HumanArt 检测器附 OpenMMLab 的 Apache-2.0 许可与来源说明。
- `gemx-payload/licenses/` 附上 GEM-X 的 [NVIDIA Open Model License](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-open-model-license/) 完整文本与 `Notice.txt`、SOMA-X 的原始 Apache-2.0 许可及已分发轮子的适用通知。维护者固定每份许可文件的字节数和 SHA-256（`$approvedModelNotices`）。只有适用许可一起验证并在本机留档，入口才从共享盘导入对应的模型。
- 启动器可复用相邻 GVHMR 批准的 `uv.exe`。原始 wheel 可放在 `gemx-payload/runtime-cache/wheels/<sha256>/<精确文件名>`，由基础或 GEM-X 的固定锁校验；潜在的媒体 `support/` 与上游引擎 `source/` 缓存也要求精确官方原包和独立分发核查。未预置的 Python、CUDA/PyTorch、媒体工具和含示例素材的上游 GEM-X ZIP 保持上游获取。能校验某个文件不代表可以发它。
- 发布目录使用 `Start_Team_GEMX.cmd`、`tools/team_gemx.ps1`、`gemx-payload/source.zip` 和文档。ZIP 只能含一个 `RGBMoCap/` 源码顶层目录；不应包含安装好的运行时、`.setup`、模型或成员数据。保持原始许可和归属。
- 将经独立检验的程序 ZIP SHA-256 写入**发布副本** `team_gemx.ps1` 的 `$approvedSourceSha256`。源码模板默认空值，不会运行未固定发行包。不要从同目录任意校验文件自动建立信任；发布目录应只让维护者写入。只更新外层缓存启动器时，可保留已经固定的程序 ZIP，使已有就绪安装无需迁移。
- 先做试点验收：从全新成员本机目录验证实际首次安装、公开文件取得、真实视频重建、发送及 Maya 写入，确认后再推给组内日常使用。若只完成合成动作或模拟安装测试，应明确标为试用，不能把它称为完整端到端实机验收。

原 GVHMR 离线部署方式见 [离线引导](OFFLINE_BODY.zh-CN.md)，GEM-X 模型与条款见 [GEM-X 指南](models/GEMX.md)。
