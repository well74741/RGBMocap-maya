# -*- coding: utf-8 -*-
"""Drop target for the desktop "send to Maya" card.

Dragging the card from the RGBMoCap desktop app onto a Maya viewport makes Maya
import this file and call onMayaDroppedPythonFile(). It opens the Connect
receiver from the sibling rgbmocap_maya.py; it does not install anything,
change userSetup.py or open a network port.
"""
import io
import os
import sys


_panel = None


def _show():
    global _panel
    entry = __file__
    if isinstance(entry, bytes):  # Maya 2020 can report an ANSI path.
        entry = entry.decode(sys.getfilesystemencoding() or 'utf-8')
    path = os.path.join(os.path.dirname(os.path.abspath(entry)), 'rgbmocap_maya.py')
    if not os.path.isfile(path):
        from maya import cmds
        cmds.warning(u'找不到 rgbmocap_maya.py。请从 RGBMoCap 桌面端重新拖入卡片。')
        return
    scope = {'__file__': path, '__name__': 'rgbmocap_maya'}
    with io.open(path, 'rb') as stream:
        code = compile(stream.read(), 'rgbmocap_maya.py', 'exec', 0, True)
    eval(code, scope)
    _panel = scope['show']()


def onMayaDroppedPythonFile(*_args):
    from maya import utils
    # Let Maya's drop handler restore its temporary import path first.
    utils.executeDeferred(_show)
    return True
