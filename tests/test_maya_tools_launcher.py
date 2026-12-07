# -*- coding: utf-8 -*-
"""Run with Maya mayapy; no user scene or FBX is opened by these tests."""
from __future__ import print_function

import os
import unittest

try:
    from maya import cmds
except ImportError:
    cmds = None

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(os.path.dirname(HERE), 'maya_tools')


def load_tool():
    path = os.path.join(TOOLS, 'rgbmocap_maya.py')
    scope = {'__file__': path, '__name__': 'rgbmocap_launcher_test'}
    with open(path, 'rb') as stream:
        eval(compile(stream.read(), path, 'exec'), scope)
    return scope


@unittest.skipIf(cmds is None, 'Requires Maya Python')
class MayaToolsLauncherTests(unittest.TestCase):
    def tearDown(self):
        if not cmds.about(batch=True) and cmds.workspaceControl('rgbMocapConnectWorkspaceControl', exists=True):
            cmds.deleteUI('rgbMocapConnectWorkspaceControl')

    def test_repeated_load_reads_sibling_and_leaves_scene_unchanged(self):
        nodes = set(cmds.ls(uuid=True) or [])
        first = load_tool()
        engine = first['_retarget_engine']()
        self.assertEqual(os.path.basename(engine['__file__']), 'as_fk_retarget.py')
        self.assertTrue(callable(engine['rgbmocap_source_pose']))
        self.assertTrue(callable(engine['target_pose']))
        second = load_tool()
        self.assertIsNot(first['show'], second['show'])
        if cmds.about(batch=True):
            with self.assertRaises(RuntimeError):
                first['show']()
        else:
            old = first['show']()
            panel = second['show']()
            self.assertFalse(old.alive)
            self.assertEqual(panel.windowTitle(), u'RGBMoCap · Maya Connect')
            self.assertTrue(cmds.workspaceControl('rgbMocapConnectWorkspaceControl', exists=True))
        self.assertEqual(set(cmds.ls(uuid=True) or []), nodes)


if __name__ == '__main__':
    if cmds is not None:
        import maya.standalone
        maya.standalone.initialize(name='python')
        try:
            result = unittest.TextTestRunner(verbosity=2).run(
                unittest.defaultTestLoader.loadTestsFromTestCase(MayaToolsLauncherTests))
        finally:
            maya.standalone.uninitialize()
        if not result.wasSuccessful():
            raise SystemExit(1)
    else:
        unittest.main()
