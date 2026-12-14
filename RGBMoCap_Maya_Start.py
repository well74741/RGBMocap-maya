# -*- coding: utf-8 -*-
"""Drag this file from the team RGBMoCap folder onto a Maya viewport."""
import io
import os
import sys


_launch_window = None


def _show():
    global _launch_window
    entry = __file__
    if isinstance(entry, bytes):  # Maya 2020 can report an ANSI path.
        entry = entry.decode(sys.getfilesystemencoding() or 'utf-8')
    launcher = os.path.join(os.path.dirname(os.path.abspath(entry)),
                            'maya_tools', 'rgbmocap_team_launch.py')
    if not os.path.isfile(launcher):
        from maya import cmds
        cmds.warning(u'找不到 RGBMoCap 团队启动器。请从共享盘的 RGBMoCap 目录拖入此脚本，不要单独复制。')
        return
    scope = {'__file__': launcher, '__name__': 'rgbmocap_team_launch'}
    with io.open(launcher, 'rb') as stream:
        code = compile(stream.read(), 'rgbmocap_team_launch.py', 'exec', 0, True)
    eval(code, scope)
    _launch_window = scope['show']()


def onMayaDroppedPythonFile(*_args):
    from maya import utils
    # Wait for Maya's drop handler to finish restoring its temporary import path.
    utils.executeDeferred(_show)
    return True


if __name__ == '__main__':
    onMayaDroppedPythonFile()
