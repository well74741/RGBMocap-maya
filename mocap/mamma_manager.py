"""Runtime readiness and setup instructions for the MAMMA model manager."""
from pathlib import Path
from html import escape
import json
from .theme import set_appearance_style
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication,QDialog,QHBoxLayout,QLabel,QPushButton,QTextBrowser,QVBoxLayout,QWidget
from .paths import ROOT


def runtime_panel(parent):
    panel=QWidget();box=QHBoxLayout(panel);box.setContentsMargins(0,0,0,0)
    label=QLabel();label.setWordWrap(True);label.setTextFormat(Qt.PlainText)
    try:
        from .mamma_runtime import configuration
        cfg=configuration()
        label.setText('MAMMA 环境：已就绪' if cfg.get('version')==3 else 'MAMMA 环境：单独配置')
        label.setToolTip('Python：'+cfg['python']+'\n处理引擎：'+cfg['engine']+'\n此环境与单视频模型隔离。')
    except (OSError,RuntimeError,ValueError) as error:
        label.setText('MAMMA 环境：需要安装');label.setToolTip('MAMMA 运行环境未就绪：'+str(error));set_appearance_style(label, 'color:#ffb45c')
    button=QPushButton('安装运行环境…')
    button.setToolTip('查看 MAMMA 环境的安装步骤、磁盘空间及许可要求。模型权重在下表准备。')
    button.clicked.connect(lambda:setup_instructions(parent))
    box.addWidget(label,1);box.addWidget(button)
    return panel


def setup_instructions(parent):
    dialog=QDialog(parent);dialog.setWindowTitle('MAMMA 环境安装');dialog.resize(690,530)
    layout=QVBoxLayout(dialog);text=QTextBrowser();text.setOpenExternalLinks(True)
    text.document().setDefaultStyleSheet('a { color: #8ed2ff; text-decoration: underline; }')
    report={}
    try:report=json.loads((ROOT/'.setup/mamma-install-report.json').read_text(encoding='utf-8'))
    except (OSError,ValueError):pass
    size=report.get('installed_bytes',0)
    measured=(f'本机占用 {size/1024**3:.2f} GiB' if size else '约 6–8 GiB')
    text.setHtml(f'''<h3>MAMMA 独立运行环境</h3>
<p>安装大小：<b>{measured}</b>，不含模型权重和开发工具。安装时请预留约 <b>18 GiB</b> 可用空间供下载和编译。此过程不会更改其他模型的运行环境。</p>
<ol><li>安装 <a href="https://visualstudio.microsoft.com/downloads/">Visual Studio 2022 Build Tools</a>，并选择
<b>使用 C++ 的桌面开发</b>和 Windows SDK。</li>
<li>安装 <a href="https://developer.nvidia.com/cuda-12-8-0-download-archive">NVIDIA CUDA Toolkit 12.8</a>。仅安装显卡驱动不包含编译器。</li>
<li>保存工作并退出 RGB MoCap，然后在应用目录中运行 <b>Setup_MAMMA.cmd</b>。</li>
<li>阅读上游项目的许可提示。安装程序会下载指定版本的 Python、软件包和官方源代码，针对本机 GPU 编译 SAM 2 和 SDF，并在启用环境前测试 CUDA 内核。</li>
<li>重新打开应用，选择 MAMMA，并在模型管理器中准备所需文件。</li></ol>
<p><a href="https://github.com/cuevhv/mamma/blob/main/LICENSE">MAMMA</a> 和
<a href="https://github.com/cuevhv/pytorch_sdf/blob/main/LICENSE">pytorch_sdf</a> 采用有限制的非商业许可。RGB MoCap 不分发其源代码或编译模块；它们会在本机下载和编译。编译工具还可能占用大量额外磁盘空间。</p>
<p>需注册后手动下载 MAMMA 检查点、对应关系数据，以及三个锁头版 SMPL-X 人体模型文件。
要获取 MAMMA 检查点和表面标记点，请打开 <a href="https://mamma.is.tue.mpg.de/">MAMMA 官方网站</a>，点击 <b>Data</b>，按需注册，阅读并接受提供方条款，再登录下载。
返回模型管理器，在对应行点击<b>导入</b>。锁头版人体模型文件来自单独的 SMPL-X 网站。
表格中提供下载说明和导入时的 SHA-256 校验，也可在其中下载公开的辅助权重。</p>
<p>安装日志：<code>.setup/logs/mamma-*.log</code>。<br>详细说明：<code>docs/MAMMA.md</code>。</p>''')
    layout.addWidget(text);buttons=QHBoxLayout()
    copy=QPushButton('复制安装命令');copy.setToolTip('复制命令，供退出 RGB MoCap 后运行。')
    copy.clicked.connect(lambda:QApplication.clipboard().setText('cd /d "'+str(ROOT)+'"\r\nSetup_MAMMA.cmd'))
    close=QPushButton('关闭');close.clicked.connect(dialog.accept)
    buttons.addWidget(copy);buttons.addStretch();buttons.addWidget(close);layout.addLayout(buttons)
    dialog.exec();dialog.deleteLater()
