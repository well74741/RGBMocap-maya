# RGB MoCap 简体中文版

这是 [toyxyz_RGBMocap](https://github.com/toyxyz/toyxyz_RGBMocap) 的简体中文派生版。RGB MoCap 在本地从视频重建人体动作，可预览动作并导出 FBX、BVH 或便携 Blender 项目。英文项目介绍、示例视频和完整功能说明见 [原版 README](README.md) 和[用户指南](docs/USER_GUIDE.md)。

## 本分支的改动

- 汉化工作台、模型管理器、时间轴、模型设置、常用导出窗口及操作提示。模型名、文件名、供应方网页和底层诊断保留原文，便于对照上游文档。
- Google Drive 无法提供 YOLOv8x 权重时，改从 Ultralytics 官方发布获取同一文件，仍按上游指定的 SHA-256 校验。
- 在 GVHMR 工作流中，批量下载会跳过未启用的细化组件；无需为了测试身体动作而下载所有可选模型。

## Windows 快速开始

需要在不接入外网的电脑上首次安装时，使用[GVHMR 单人身体离线安装](docs/OFFLINE_BODY.zh-CN.md)。它需要匹配版本的可信本地安装素材和单独取得的五项模型，不会联网兜底。维护者备齐获准分发的素材后，可用[团队双击启动入口](docs/TEAM_ONE_CLICK.zh-CN.md)自动离线安装和导入模型。如果目标是免 SMPL-X 注册，可选用独立的 [GEM-X 团队试用入口](docs/TEAM_GEMX.zh-CN.md)，明确首次联网并由操作者阅读供应方条款，不改变原离线版。

1. 从 GitHub 克隆或下载此分支。在项目目录运行 `install.cmd`，准备私有运行环境。安装结束后用 `RGBMoCap.cmd` 打开软件；安装选项和硬件要求见[上游说明](README.md)。
2. 在右侧选择 **GVHMR**。首次测试单人身体动作时，可先关闭 **HTD 身体细化**、**FootMR 足部细化** 和 **HandFlow 手指动捕**。
3. 打开 **模型管理器**。基础 GVHMR 需要 YOLO、GVHMR、HMR2、ViTPose 和 SMPL-X v1.1 Neutral。前四项支持自动下载；SMPL-X 需要本人通过[官方站点](https://smpl-x.is.tue.mpg.de/download.php)按提供方条款获取。解压标准 v1.1 的 ZIP 后，在「人体模型／SMPL-X 中性」一行导入 `models/smplx/SMPLX_NEUTRAL.npz`，不要选择 ZIP、`.pkl` 或移除发髻版本。
4. 用 **文件 → 打开视频** 加载一段单人全身可见、镜头固定的短视频，点击 **重建 3D 动作**。重建及预览准备完成后，源人体会出现在三维视口。
5. 需要带到 Maya 时，先打开 [Maya Connect](maya_tools/README.md) 面板，再点 RGBMoCap 的 **发送到 Maya…**。在 Maya 里接收后可手动切换多个 AS 目标角色、裁剪源动作入点／出点，按目标 FK/IK 状态插入、覆盖或替换当前动画层的关键帧。仍可用 **文件 → 导出 → FBX** 的离线路线。Maya 入口为 `maya_tools/rgbmocap_maya.py`，面板可添加工具架快捷按钮，不需要每次粘贴代码。

## 工作台与片段裁剪

- 用顶部 **界面设置…** 切换深色／浅色主题及界面缩放。工作台把跟踪列表、源视频、三维视口、时间轴和动捕设置分开，分隔线可拖动调整空间。视频帧率、跟踪模型、插帧和隐私集中在 **视频选项**，三维叠加内容在 **显示选项**。
- 打开视频后，时间轴 **视频片段** 轨上的蓝色条表示当前保留范围。拖动左右手柄裁剪首尾，点击条内可跳转预览。也可直接输入 **首帧／尾帧**，或用当前播放头设置边界（`[` / `]`）。尾帧包含在片段内；点 **重置裁剪** 恢复整个视频。
- 裁剪不改变速度，不覆盖原视频。播放和下一次重建使用这个范围；已有动作不会被自动重建或改写。Maya Connect 的源动作裁剪在 Maya 浮动面板进行，以整数帧裁剪，低模预览与 Maya 时间轴和实际写入区间对齐。

## 许可与模型文件

本分支保留上游的 [LICENSE](LICENSE) 和 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。MIT 许可只适用于项目原创代码和文档；第三方代码、模型权重、注册人体模型和衍生数据适用各自条款。务必确认使用和分发权限，尤其是商业用途。请勿把本地 `models/`、`projects/`、运行环境、缓存和处理素材提交到 Git。
