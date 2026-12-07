# RGB MoCap 简体中文版

这是 [toyxyz_RGBMocap](https://github.com/toyxyz/toyxyz_RGBMocap) 的简体中文派生版。RGB MoCap 在本地从视频重建人体动作，可预览动作并导出 FBX、BVH 或便携 Blender 项目。英文项目介绍、示例视频和完整功能说明见 [原版 README](README.md) 和[用户指南](docs/USER_GUIDE.md)。

## 本分支的改动

- 汉化工作台、模型管理器、时间轴、模型设置、常用导出窗口及操作提示。模型名、文件名、供应方网页和底层诊断保留原文，便于对照上游文档。
- Google Drive 无法提供 YOLOv8x 权重时，改从 Ultralytics 官方发布获取同一文件，仍按上游指定的 SHA-256 校验。
- 在 GVHMR 工作流中，批量下载会跳过未启用的细化组件；无需为了测试身体动作而下载所有可选模型。

## Windows 快速开始

1. 从 GitHub 克隆或下载此分支。在项目目录运行 `install.cmd`，准备私有运行环境。安装结束后用 `RGBMoCap.cmd` 打开软件；安装选项和硬件要求见[上游说明](README.md)。
2. 在右侧选择 **GVHMR**。首次测试单人身体动作时，可先关闭 **HTD 身体细化**、**FootMR 足部细化** 和 **HandFlow 手指动捕**。
3. 打开 **模型管理器**。基础 GVHMR 需要 YOLO、GVHMR、HMR2、ViTPose 和 SMPL-X v1.1 Neutral。前四项支持自动下载；SMPL-X 需要本人通过[官方站点](https://smpl-x.is.tue.mpg.de/download.php)按提供方条款获取。解压标准 v1.1 的 ZIP 后，在「人体模型／SMPL-X 中性」一行导入 `models/smplx/SMPLX_NEUTRAL.npz`，不要选择 ZIP、`.pkl` 或移除发髻版本。
4. 用 **文件 → 打开视频** 加载一段单人全身可见、镜头固定的短视频，点击 **重建 3D 动作**。重建及预览准备完成后，源人体会出现在三维视口。
5. 需要带到 Maya 时，使用 **文件 → 导出 → FBX**。导入 Maya 得到的是源动作骨架；如果要让现有角色播放该动作，仍需对目标绑定做重定向。Maya 2020 固定启动代码和 AS FK 烘焙步骤见 [Maya 工具说明](maya_tools/README.md)，入口为 `maya_tools/rgbmocap_maya.py`。

## 许可与模型文件

本分支保留上游的 [LICENSE](LICENSE) 和 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。MIT 许可只适用于项目原创代码和文档；第三方代码、模型权重、注册人体模型和衍生数据适用各自条款。务必确认使用和分发权限，尤其是商业用途。请勿把本地 `models/`、`projects/`、运行环境、缓存和处理素材提交到 Git。
