# -*- coding: utf-8 -*-
"""Maya entry for the team share: open the Maya Connect receiver.

Maya Connect only needs Maya's own Python, Qt and FBX plug-in, so the panel
opens right away on any machine. The desktop app (which does the video capture)
is installed separately from the share's graphical launcher; nothing here opens
a console window, installs software or changes userSetup.py.
"""
from __future__ import division

import os
import sys

try:
    text_type = unicode
except NameError:
    text_type = str

DESKTOP_APPS = (
    ('RGBMoCapTeamGVHMRBody', '.rgbmocap-team-gvhmr-online-ready.json'),
    ('RGBMoCapTeamGEMX', '.rgbmocap-team-gemx-ready.json'),
)


def _text(value):
    if isinstance(value, bytes):
        return value.decode(sys.getfilesystemencoding() or 'utf-8', 'replace')
    return text_type(value)


def share_root():
    """<share>/RGBMoCap/maya_tools/<this file>"""
    return os.path.dirname(os.path.dirname(os.path.abspath(_text(__file__))))


def desktop_launcher(share=None):
    return os.path.join(os.path.dirname(share or share_root()), 'RGBMoCap-Desktop', u'启动RGBMoCap.exe')


def _chosen_roots(base):
    # Chosen in the desktop launcher before the first install.
    try:
        import io, json
        with io.open(os.path.join(base, 'RGBMoCapTeam-location.json'), 'r', encoding='utf-8') as stream:
            value = json.load(stream)
        return dict((key, _text(value.get(key) or '')) for key in ('gvhmr_body', 'gemx'))
    except (IOError, OSError, ValueError, AttributeError):
        return {}


def desktop_installed():
    base = os.environ.get('LOCALAPPDATA')
    if not base:
        return False
    base = _text(base)
    chosen = _chosen_roots(base)
    for key, (folder, ready) in zip(('gvhmr_body', 'gemx'), DESKTOP_APPS):
        root = chosen.get(key)
        if root and os.path.isfile(os.path.join(root, 'app', ready)):
            return True
    return any(os.path.isfile(os.path.join(base, folder, 'app', ready)) for folder, ready in DESKTOP_APPS)


def _connect_module():
    directory = os.path.dirname(os.path.abspath(_text(__file__)))
    if directory not in sys.path:
        sys.path.insert(0, directory)
    import rgbmocap_maya
    return rgbmocap_maya


def open_connect():
    return _connect_module().show()


def show():
    panel = open_connect()
    if not desktop_installed():
        try:
            from maya import cmds
            cmds.inViewMessage(
                amg=(u'Maya Connect 已打开。生成动作还需要桌面端：'
                     u'双击共享盘 RGBMoCap-Desktop\启动RGBMoCap.exe 安装。'),
                pos='topCenter', fade=True, fadeStayTime=6000)
        except Exception:
            pass
    return panel
