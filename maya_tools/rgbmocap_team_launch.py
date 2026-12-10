# -*- coding: utf-8 -*-
"""One Maya entry: deploy the team package from the share on first use, then open Connect."""
from __future__ import division

import os
import subprocess
import sys

try:
    text_type = unicode
except NameError:
    text_type = str

APP_FOLDER = 'RGBMoCapTeamGEMX'
READY = '.rgbmocap-team-gemx-ready.json'


def _text(value):
    if isinstance(value, bytes):
        return value.decode(sys.getfilesystemencoding() or 'utf-8', 'replace')
    return text_type(value)


def share_root():
    """<share>/RGBMoCap/maya_tools/<this file>"""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def distribution_root(share=None):
    return os.path.dirname(share or share_root())


def launcher_path(share=None):
    return os.path.join(distribution_root(share), 'RGBMoCap-Desktop', u'GEM-X-试用',
                        'tools', 'team_gemx.ps1')


def app_root():
    base = os.environ.get('LOCALAPPDATA')
    return os.path.join(base, APP_FOLDER, 'app') if base else ''


def is_deployed():
    root = app_root()
    return bool(root) and os.path.isfile(os.path.join(root, READY))


def start_deployment(share=None):
    """Launch the team installer in its own console so the operator can confirm once."""
    path = launcher_path(share)
    if not os.path.isfile(path):
        raise RuntimeError(u'找不到团队安装入口：' + _text(path))
    command = ['cmd', '/c', 'start', '', 'powershell.exe', '-NoLogo', '-NoProfile', '-STA',
               '-ExecutionPolicy', 'Bypass', '-File', path]
    subprocess.Popen(command, close_fds=True)
    return path


def _connect_module():
    directory = os.path.dirname(os.path.abspath(__file__))
    if directory not in sys.path:
        sys.path.insert(0, directory)
    import rgbmocap_maya
    return rgbmocap_maya


def open_connect():
    return _connect_module().show()


def show():
    """Deploy when needed, then open the panel; polls until the install is ready."""
    if is_deployed():
        return open_connect()
    start_deployment()

    try:
        from PySide2 import QtCore, QtWidgets
    except ImportError:
        from PySide6 import QtCore, QtWidgets
    window = QtWidgets.QWidget()
    window.setWindowTitle(u'RGBMoCap · 首次部署')
    window.setMinimumWidth(460)
    layout = QtWidgets.QVBoxLayout(window)
    status = QtWidgets.QLabel(u'正在从共享盘部署。'
                              u'请在弹出的窗口里阅读并确认一次条款。')
    status.setWordWrap(True)
    layout.addWidget(status)
    detail = QtWidgets.QLabel(u'部署完成后面板会自动打开。')
    detail.setWordWrap(True)
    layout.addWidget(detail)
    buttons = QtWidgets.QHBoxLayout()
    retry = QtWidgets.QPushButton(u'重新打开安装窗口')
    retry.clicked.connect(lambda: start_deployment())
    close = QtWidgets.QPushButton(u'关闭')
    close.clicked.connect(window.close)
    buttons.addWidget(retry)
    buttons.addStretch(1)
    buttons.addWidget(close)
    layout.addLayout(buttons)
    window.show()

    timer = QtCore.QTimer(window)
    timer.setInterval(3000)

    def poll():
        if not is_deployed():
            return
        timer.stop()
        window.close()
        open_connect()

    timer.timeout.connect(poll)
    timer.start()
    return window
