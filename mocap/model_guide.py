"""Chinese model comparison; measurements retain the upstream test conditions."""
from PySide6.QtGui import QDesktopServices, QTextOption
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QHBoxLayout, QPushButton, QTextBrowser, QVBoxLayout
from .motion_tools import MOTION_TOOLS
from .theme import appearance_style, set_appearance_style

BENCHMARKS = {
    'gvhmr': ('7 秒<br>1 段视频', '2 分 01 秒', '5.08', '12.47'),
    'flowhmr': ('7 秒<br>1 段视频', '2 分 49 秒', '14.89', '22.19'),
    'exmr': ('7 秒<br>1 段视频', '1 分 08 秒', '11.32', '19.31'),
    'mamma': ('13.8 秒<br>3 段视频<br>2 人', '11 分 52 秒', '6.47', '9.11'),
    'prompthmr': ('14.1 秒<br>1 段视频<br>2 人', '3 分 56 秒', '4.61', '8.74'),
    'gemx': ('9.8 秒<br>1 段视频<br>1 人', '1 分 44 秒', '3.48', '—'),
}
PROJECT_URLS = {
    'vidihand2': 'https://github.com/NTUYWANG103/ViDiHand',
    'prompthmr': 'https://github.com/yufu-wang/PromptHMR',
    'mamma': 'https://mamma.is.tue.mpg.de/',
    'gvhmr': 'https://github.com/zju3dv/GVHMR',
    'flowhmr': 'https://github.com/flowhmr/flowhmr',
    'exmr': 'https://github.com/twehrbein/ExMR',
    'gemx': 'https://github.com/NVlabs/GEM-X',
}
DESCRIPTIONS = {
    'vidihand2': '从第一人称视频跟踪双手和手指，并依据相机运动确定手、头在三维空间的位置。详见 docs/FIRST_PERSON_ARMS.md。',
    'prompthmr': ('从单段视频联合重建多人，有时更能还原相对位置及互动，但仍可能接触不准、深度有误或相互穿插。默认固定相机，也可单独安装移动相机所需组件。'
                  '默认处理两人，设为 0 可自动检测，最多八人。使用 SMPL-X，不跟踪手指。需运行 Setup_PromptHMR.cmd 并准备权重，适用非商用科研许可。详见 docs/models/PROMPTHMR.md。'),
    'mamma': ('使用两段或更多同步固定机位视频，适合不同视角相互补充的拍摄。自动检测人物，使用 SAM 2.1 遮罩；自动相机结合 VGGT-Omega 与 GeoCalib，'
              '也可手动标定。支持身体和手指；保留原始和接触校正结果。需单独运行 Setup_MAMMA.cmd 及获取限制用途的模型。详见 docs/MAMMA.md。'),
    'gvhmr': ('适合先验证单人身体动作流程。在原项目的主观测试中整体质量相对较低，但有时更适合后空翻等特殊动作。'
              '可加选 HTD、FootMR 或 HandFlow，分别细化身体、脚踝、手指；会增加重量和处理时间。'),
    'flowhmr': ('在原项目的主观测试中动作质量较好，但处理较慢。可直接追踪身体和手指。快速 SAM 提供自适应批处理、GPU 手部裁剪，以及每 4 帧采样手部。'
                '每 4 帧插值可节省时间和显存，但可能改变手指精度、身体／手腕动作和自动接触时机。HaMeR 可进一步细化手指，默认关闭，需额外的 HaMeR 和 MANO 文件。详见 docs/models/FLOWHMR.md。'),
    'exmr': ('在原项目测试中通常较快，整体动作质量较好，直接跟踪身体和手指。可选的相机旋转细化只改变相机显示，不改变源动作。'
             '需要准备受访问限制的 SAM 3D Body 及注册的人体和手部文件。'),
    'gemx': ('处理较快，原项目的主观测试中整体动作质量相对较低。在 Windows 上使用一段最多 60 秒的固定镜头，自动选一个主要人物。'
             '30 fps 重建 SOMA Native77 身体与手部，可校正接触和导出 FBX、BVH 或 Blender。需运行 Setup_GEMX.cmd，源动作不使用 SMPL。详见 docs/models/GEMX.md。'),
}


def guide_html(selected):
    descriptions = ''.join(
        f'<p><b>{tool.label}</b> &nbsp; <a href="{PROJECT_URLS[key]}">原始项目</a><br>'
        f'{DESCRIPTIONS[key]}</p>' for key, tool in MOTION_TOOLS.items())
    rows = ''.join(
        ('<tr bgcolor="#303f50">' if key == selected else '<tr>') +
        f'<td><b>{MOTION_TOOLS[key].label}</b></td>' +
        ''.join(f'<td>{value}</td>' for value in values) + '</tr>'
        for key, values in BENCHMARKS.items())
    html = """<html><head><style>
body { font-size:12px; } h3 { margin-top:15px; } a { color:#8ed2ff; }
th { text-align:left; background-color:#333333; } td, th { padding:7px; }
</style></head><body>
<h3>选择动捕模型</h3>
<p>如需实时跟踪，可查看 <a href="https://github.com/toyxyz/rgbmocap_live">RGB MoCap Live</a>。</p>
<p>下面是项目方的测试观察，不是普遍排名或准确性基准。遇到个别动作表现不佳时，可尝试另一种模型。</p>""" + descriptions + """
<p>ExMR、FlowHMR 和 GVHMR 的人物查找可选用 SAM 3.1。运行 Setup_SAM31.cmd 并在模型管理器准备权重。默认提示词为 <code>person</code>，可在预览中点击想保留的人物。</p>
<p>从「文件 → 导出」可将 SMPL 源动作导出为 FBX、BVH 或便携 Blender 项目。MAMMA 可打包全场景；GEM-X 可导出 Native77。请保持导出的视频和网格目录在一起。</p>
<p>资源保护默认开启，保留内存余量检查和显存分配限制；关闭后仍使用自适应批处理及实际内存分配错误处理。偏好独立于项目，详见 docs/PERFORMANCE.md。</p>
<h3>实测耗时与内存</h3>
<table width="98%" border="0" cellspacing="1" cellpadding="7">
<tr><th>模型</th><th>输入</th><th>处理时间</th><th>峰值显存（GiB）</th><th>峰值内存（GiB）</th></tr>""" + rows + """</table>
<p>测试设备：RTX 5090 32 GB · Ryzen 9 9950X · 96 GB 内存。</p>
<p>GVHMR、FlowHMR、ExMR 使用同一段 7 秒视频，不含跟踪、软件校正和预览／导出耗时；GVHMR 开启 HTD、FootMR 和 HandFlow，FlowHMR 使用原版 SAM。MAMMA、PromptHMR 和 GEM-X 的输入和统计范围各不相同，不能直接比较速度。</p>
<p>显存为 PyTorch 峰值分配量，不是 GPU 总用量。此表不是最低配置；数据随输入与硬件而异。完整验证条件见 docs/PERFORMANCE.md 和 docs/VALIDATION.md。</p>
<p>离线重建可用动作校正处理手脚接触，以减少姿态估计后的滑动。</p></body></html>"""
    return appearance_style(html)


class ModelGuideDialog(QDialog):
    def __init__(self, parent, selected):
        super().__init__(parent)
        self.setWindowTitle('动捕模型指南')
        self.setMinimumSize(360, 260)
        area = self.screen().availableGeometry()
        self.resize(min(740, max(360, area.width()-80)),
                    min(540, max(260, area.height()-100)))
        layout = QVBoxLayout(self)
        self.browser = QTextBrowser()
        self.browser.setAccessibleName('动捕模型说明和短片段测试结果')
        set_appearance_style(self.browser, 'QTextBrowser { font-family:"' + QApplication.font().family() + '"; font-size:12px; padding:6px; }')
        self.browser.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.browser.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.browser.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.browser.setOpenLinks(False)
        self.browser.setOpenExternalLinks(False)
        self.browser.anchorClicked.connect(QDesktopServices.openUrl)
        self.browser.setHtml(guide_html(selected))
        layout.addWidget(self.browser)
        actions = QHBoxLayout(); actions.addStretch()
        close = QPushButton('关闭'); close.clicked.connect(self.accept)
        close.setToolTip('关闭模型指南。')
        actions.addWidget(close); layout.addLayout(actions)
