# Maya 2020：固定入口和离线重定向

本目录是 RGBMoCap Maya 导入工具的正式维护位置。运行时只需要 Maya 自带的 Python 和 `fbxmaya` 插件，不依赖 Dbpose、Kimodo 安装或额外 Python 包。请将两个 `.py` 文件一起保留，不要只复制入口脚本。

## 固定工具架按钮

假设仓库位于 `D:/RGBMoCap`，在 Maya Script Editor 的 **Python** 页执行以下代码；也可将其保存为 Python 工具架按钮：

```python
import os

path = "D:/RGBMoCap/maya_tools/rgbmocap_maya.py"
if not os.path.isfile(path):
    raise IOError("Maya tool not found: " + path)

scope = {"__file__": path, "__name__": "rgbmocap_maya"}
with open(path, "rb") as stream:
    eval(compile(stream.read(), path, "exec"), scope)

scope["show"]()
```

仓库在其他目录时，只改 `path`。建议使用短的英文路径。每次点击都会重读本地脚本，不依赖 import 缓存；拉取 GitHub 更新或修改本地文件后，再点按钮即可。按钮不会自行联网更新代码。重新打开面板会清除面板中的源动作选择和目标 T 姿势记录，需要重新导入并记录。

## 导入与烘焙

1. 从 RGBMoCap 导出单人 **通用 / Blender FBX**，启用 **FBX 兼容模式 (Maya)**，选择 **T-pose** 并开启「在动作前添加 T 姿势」。当前不适配 UE5、GEM-X 或已重定向的目标角色导出。
2. 在目标角色的测试场景中运行上面的入口，选择源 FBX，点击「导入源动作」。Maya 2020 的 FBX 导入不能保证完整撤销，先另存测试副本。
3. 目标四肢和躯干须为 FK，参考帧处于站立 T 姿势；只选目标的一个控制器（如 `Main`），点击「记录所选角色的 FK T 姿势」。工具不会自行切换 IK/FK。
4. 确认源 FBX 包含 T 姿势参考帧，设置目标起始帧，再点击「烘焙到新动画层…」确认。参考帧不进入目标动作；结果写入独立的 `RGBMoCap_AS` 层，关闭该层可对照原动画。根位移按腿长比例写入 `RootX_M`。

此工具不保存场景，不直接写蒙皮关节，不上传角色资产。暂不处理手指、面部、脚部锁定、IK 极向量或非标准 AS 命名。源码中的 SOMA 辅助函数是共享 FK 内核的一部分，不表示本目录需要安装或运行 Kimodo。

## 验证范围

启动回归验证 Maya 2020 能从本目录读取两份脚本并重复打开面板，且打开面板本身不增添场景节点。重定向算法之前在 Maya 2020 中使用 RGBMoCap 格式合成动画和本地测试绑定验证过；这不等于对任意角色或任意视频动作的质量保证。
