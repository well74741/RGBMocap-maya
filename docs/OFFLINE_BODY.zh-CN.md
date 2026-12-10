# Windows 离线安装：GVHMR 单人身体配置

这个入口让**首次安装不必访问外网**，前提是已有匹配当前源码的可信安装素材和本地授权模型。它不是一键绕过模型下载权限的全包。没有素材时，离线安装会报出缺项，而不会改去联网下载。普通的 `install.cmd` 仍保持原行为。

**身体配置**默认选择 GVHMR，并关闭 HTD、FootMR、HandFlow，不要求多人查找或其它模型权重。覆盖四肢、躯干、肩、颈和头部姿态；不做逐指或面部表情。它复用原版 GVHMR 推理和 Maya Connect，不改精度或动作格式。本文的 `Install_Offline.cmd` 仍使用完整的六组固定运行时，不预装任何模型权重。若要为新成员减少首次安装体积，请看[独立 GVHMR 身体精简版](TEAM_ONE_CLICK.zh-CN.md#gvhmr-身体精简版减掉了什么)，不要在现有安装目录切换。

## 维护者：准备安装素材

在同一 Windows 架构的一套**已验证、已获准在本机使用**且依赖锁与本版本相同的安装中，关闭桌面端后运行（替换路径）：

```bat
D:\RGBMoCap\runtime\python.exe -I -B -X utf8 D:\RGBMoCap\tools\make_offline_seed.py --installed-root D:\RGBMoCap --output D:\RGBMoCap-Offline-Seed
```

输出必须是尚不存在的目录。工具只从已锁定输入收集 uv、其管理的基础 Python 文件、固定 wheel 缓存、Blender/FFmpeg 原始下载件及固定辅助文件。**不是复制已安装的 `runtime*`、整份 `.setup`、模型目录、视频、凭证、设置或项目。** 素材按 SHA-256 校验；锁内已有的哈希必须匹配。基础 Python 文件没有独立上游目录哈希，清单记录的是可信来源的完整性，不代表认证来源。只使用由可信维护者生成并验收的素材。

若已有安装丢弃过 wheel 缓存或基础 Python，收集会失败；先由有权取得这些文件的维护者在联网环境用官方安装器补齐，不通过离线入口下载。预计素材约 8 GiB。不要把仅供本人使用的素材目录放入 GitHub 或团队共享盘；组内分发要逐项确认二进制、对应源码义务、辅助数据和模型许可。

## 成员：在自己的电脑离线安装

1. 将**本版本完整源码**解压到短且可写的 Windows 本机目录。别把源码解压到旧安装上，也别从 `W:` 盘运行桌面程序。NVIDIA 驱动、OpenGL 4.3 及 Windows x64 的要求不变；建议本机盘预留至少 45 GiB，个人视频和项目另计。
2. 本机须能读取由维护者提供或本人先前准备的匹配素材，目录根包含 `offline-seed.json`。在源码目录的 CMD 里运行：

   ```bat
   Install_Offline.cmd "D:\RGBMoCap-Offline-Seed" -CheckOnly
   Install_Offline.cmd "D:\RGBMoCap-Offline-Seed"
   ```

   `-CheckOnly` 只校验素材，不安装。正式安装会本机复制并验证所需缓存，重建运行环境并写入安装回执，不访问联网下载路径；跳过可选的相机对齐／FastCam 安装。不需要安装 Git、全局 Python 或系统 CUDA Toolkit。若失败且新目录已准备好缓存，可使用**同一素材**再试；工具不覆盖其它已有安装或已有本机偏好。
3. 用「模型管理器 → 导入」选择下表对应的本人已获授权文件。也可从命令行导入，例如 `RGBMoCapCLI.cmd models import smplx "D:\my_models\SMPLX_NEUTRAL.npz"`。导入不需要网络。**本流程不代注册、不从他人缓存分发模型。**

| 模型键 | 文件 |
| --- | --- |
| `yolo` | `yolov8x.pt` |
| `gvhmr` | `gvhmr_siga24_release.ckpt` |
| `hmr2` | `epoch=10-step=25000.ckpt` |
| `vitpose` | `vitpose-h-multi-coco.pth` |
| `smplx` | 官方标准 SMPL-X v1.1 的 `SMPLX_NEUTRAL.npz` |

首次运行 `RGBMoCap.cmd`，确认选择 **GVHMR** 且三个可选细化开关关闭。不要点「全部下载」。完整模型可用 `RGBMoCapCLI.cmd models list --workflow gvhmr --json` 检查，只需上述五项就绪。既有配置在重装时不会被覆盖。然后载入已授权的本地单人视频，运行「重建 3D 动作」；准备给 Maya 时，使用同机「发送到 Maya」或导出带前置 T 姿势的通用 Maya 兼容 FBX。

示例命令（不启用多人查找、插帧或细化）：

```bat
RGBMoCapCLI.cmd reconstruct "D:\clips\single.mp4" --model gvhmr --no-htd --no-footmr --no-handflow --no-rife --no-correction --project "D:\mocap\single"
```

「离线安装」不等于替你阻止应用中的所有显式网络操作，例如手动点击「下载模型」仍是联网功能。本配置不预装 OSNet、SAM 3.1、手指或其它工作流的权重；后续做多人动捕时，再按需补齐许可、依赖和测试。共享盘上的 Maya Connect 无需改变。

见 [项目许可](../LICENSE)、[第三方声明](../THIRD_PARTY_NOTICES.md)、[GVHMR 模型文件](models/GVHMR.md) 和 [Maya Connect 文档](../maya_tools/README.md)。
