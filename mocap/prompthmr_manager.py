"""PromptHMR optional-runtime readiness and concise installation guidance."""
from .theme import set_appearance_style
from PySide6.QtWidgets import QWidget,QHBoxLayout,QLabel,QPushButton,QDialog,QVBoxLayout,QTextBrowser,QApplication
from .paths import ROOT
import json


def runtime_panel(parent):
    panel=QWidget();layout=QHBoxLayout(panel);layout.setContentsMargins(0,0,0,0);label=QLabel();label.setWordWrap(True)
    try:
        from .prompthmr_runtime import configuration
        cfg=configuration();label.setText('PromptHMR 环境：已就绪');label.setToolTip('独立 Python：'+cfg['python'])
        try:
            from .prompthmr_camera_runtime import configuration as camera_configuration
            camera_configuration();label.setText(label.text()+'\n移动相机：已就绪')
        except (OSError,ValueError,RuntimeError):label.setText(label.text()+'\n移动相机：可选安装')
        label.setText(label.text()+'\nGeoCalib 模式使用共用的场景重力文件，不需要 SPEC CamCalib。')
    except (OSError,ValueError,RuntimeError) as error:
        label.setText('PromptHMR 环境：需要安装');label.setToolTip('PromptHMR 运行环境未就绪：'+str(error));set_appearance_style(label, 'color:#ffb45c')
    button=QPushButton('安装运行环境…');button.setToolTip('查看独立环境的安装说明、磁盘和许可要求。在下表准备模型权重。')
    button.clicked.connect(lambda:setup_instructions(parent));layout.addWidget(label,1);layout.addWidget(button);return panel


def setup_instructions(parent):
    dialog=QDialog(parent);dialog.setWindowTitle('PromptHMR 环境安装');dialog.resize(720,530);layout=QVBoxLayout(dialog)
    browser=QTextBrowser();browser.setOpenExternalLinks(True);browser.document().setDefaultStyleSheet('a { color:#8ed2ff; text-decoration:underline; }')
    size='约 6–8 GiB'
    try:
        report=json.loads((ROOT/'.setup/prompthmr-install-report.json').read_text(encoding='utf8'));size=f"本机占用 {report['installed_bytes']/2**30:.2f} GiB"
    except (OSError,ValueError,KeyError):pass
    browser.setHtml(f'''<h3>PromptHMR 独立 Windows 运行环境</h3>
<p>运行环境安装大小：<b>{size}</b>，不含权重和编译工具。安装时请预留约 <b>18 GiB</b> 可用空间。此过程不会更改其他模型的运行环境。</p>
<ol><li>运行 <b>install.cmd</b> 安装基础应用。</li>
<li>安装 <a href="https://visualstudio.microsoft.com/downloads/">Visual Studio 2022 Build Tools</a>，并选择<b>使用 C++ 的桌面开发</b>和 Windows SDK；另需安装 <a href="https://developer.nvidia.com/cuda-12-8-0-download-archive">CUDA Toolkit 12.8</a>。</li>
<li>退出 RGB MoCap，运行 <b>Setup_PromptHMR.cmd</b>，并阅读官方许可提示。安装程序会下载指定版本的源代码和软件包，针对本机 GPU 编译 SAM2，并验证 CUDA 运算。要安装可选的移动相机支持，请在相机提示处选择 <b>Y</b>，以额外编译 DroidCalib/LieTorch（AGPL/BSD，请阅读各自许可）。相机支持复用此处的 Python/Torch，编译时需要额外预留约 6 GiB 的空间，相机权重另占 1.55 GiB。固定相机模式不需要这些额外组件。</li>
<li>重新打开应用，在模型管理器中下载或导入所有必需文件。可复用现有的标准 SMPL-X Neutral 和 SMPL Neutral 人体模型文件；MAMMA 的锁头版人体模型不同。</li></ol>
<p><a href="https://github.com/yufu-wang/PromptHMR/blob/main/LICENSE">PromptHMR 仅限非商业科研用途</a>。RGB MoCap 不分发其源代码、权重或需注册的人体模型数据。其他组件遵循各自的许可。</p>
<p>Python 3.11 / Torch 2.7.1 CUDA 12.8 / timm 0.9.0。Torch 版本与其他环境有重合，但 Python ABI 和软件包版本不同。已安装的软件包彼此隔离；校验一致的下载存档可复用。不需要 MAMMA/SDF。</p>
<p>目前支持单段固定相机视频或选配的移动相机跟踪、自动跟踪最多八人、在同一世界空间中定位、可选互动提示、动作校正以及 FBX 导出。移动相机选项通过 DroidCalib + Metric3D 跟踪相机运动；不推断手指动画。详细说明：<code>docs/models/PROMPTHMR.md</code>。日志：<code>.setup/logs/prompthmr-*.log</code>。</p>''')
    layout.addWidget(browser);buttons=QHBoxLayout();copy=QPushButton('复制安装命令');copy.setToolTip('复制命令，供退出 RGB MoCap 后运行。');copy.clicked.connect(lambda:QApplication.clipboard().setText('cd /d "'+str(ROOT)+'"\r\nSetup_PromptHMR.cmd'));close=QPushButton('关闭');close.clicked.connect(dialog.accept)
    buttons.addWidget(copy);buttons.addStretch();buttons.addWidget(close);layout.addLayout(buttons);dialog.exec();dialog.deleteLater()
