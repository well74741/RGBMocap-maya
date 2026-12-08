# -*- coding: utf-8 -*-
"""Run with Maya mayapy; no user scene or FBX is opened by these tests."""
from __future__ import print_function

import os
import shutil
import tempfile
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
        if not cmds.about(batch=True):
            panel = getattr(cmds, '_rgbmocap_qt_panel', None)
            if panel is not None:
                panel.close()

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
            self.assertTrue(panel.isWindow())
            self.assertFalse(cmds.workspaceControl('rgbMocapConnectWorkspaceControl', exists=True))
        self.assertEqual(set(cmds.ls(uuid=True) or []), nodes)

    def test_shelf_code_reads_from_unicode_deployment_folder(self):
        temp = tempfile.mkdtemp(prefix='rgbmocap-launcher-')
        try:
            folder = os.path.join(temp, u'共享工具', u'动作预览')
            os.makedirs(folder)
            for name in ('rgbmocap_maya.py', 'as_fk_retarget.py', 'rig_schema.py', 'layer_edit.py',
                         'motion_library.py', 'connect_queue.py'):
                shutil.copyfile(os.path.join(TOOLS, name), os.path.join(folder, name))
            path = os.path.join(folder, 'rgbmocap_maya.py')
            command = load_tool()['_shelf_command'](path)
            scope = {}
            # Exercise exactly the Shelf reader without opening a GUI in mayapy.
            eval(compile(command.rsplit('\n', 1)[0], '<test shelf>', 'exec'), scope)
            loaded = scope['s']
            self.assertEqual(loaded['__file__'], path.replace('\\', '/'))
            self.assertTrue(loaded['_retarget_engine']()['_helper']('layer_edit'))
            self.assertTrue(callable(loaded['_load_sibling']('motion_library')['list_entries']))
        finally:
            shutil.rmtree(temp)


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
