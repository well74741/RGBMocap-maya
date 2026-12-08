# -*- coding: utf-8 -*-
"""Standalone widget tests. Run this file with QT_QPA_PLATFORM=offscreen."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from rig_preview import RigPreview, QtCore, QtWidgets

if QtCore.qVersion().startswith('5.'):
    from PySide2.QtTest import QTest
else:
    from PySide6.QtTest import QTest


_OPTIONAL = ('Spine1', 'Spine2', 'Neck2', 'HeadEnd', 'LeftShoulder', 'RightShoulder',
             'LeftToeBase', 'RightToeBase')


def _pose():
    pose = {'Hips': (0, 92, 0), 'Spine1': (0, 105, 1), 'Spine2': (0, 123, 1),
            'Chest': (0, 141, 0), 'Neck2': (0, 150, 0), 'Head': (0, 157, 2),
            'HeadEnd': (0, 176, 2)}
    for side, sign in (('Left', 1), ('Right', -1)):
        for name, x, y, z in (('Shoulder', 10, 144, 0), ('Arm', 21, 144, 0),
                              ('ForeArm', 39, 119, 2), ('Hand', 49, 95, 8),
                              ('Leg', 10, 89, 0), ('Shin', 13, 48, 4),
                              ('Foot', 15, 9, 0), ('ToeBase', 16, 4, 13)):
            pose[side + name] = (x * sign, y, z)
    return pose


class _TrackedPreview(RigPreview):
    def __init__(self, *args, **kwargs):
        super(_TrackedPreview, self).__init__(*args, **kwargs)
        self.paints = 0

    def paintEvent(self, event):
        self.paints += 1
        super(_TrackedPreview, self).paintEvent(event)


class RigPreviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Windows Qt 5 offscreen does not locate fonts by default.
        if os.name == 'nt' and os.environ.get('QT_QPA_PLATFORM') == 'offscreen':
            fonts = os.path.join(os.environ.get('WINDIR', 'C:/Windows'), 'Fonts')
            os.environ.setdefault('QT_QPA_FONTDIR', fonts)
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.view = _TrackedPreview()
        self.addCleanup(self.view.close)
        self.view.resize(150, 160)
        self.view.show()
        self.view.setFocus()
        self.app.processEvents()

    def snapshot(self):
        self.app.processEvents()
        return self.view.grab().toImage()

    def test_blank_placeholder_and_clear(self):
        plain = self.snapshot()
        self.view.setEmptyText(u'预览尚未就绪')
        custom = self.snapshot()
        self.assertNotEqual(plain, custom)
        self.view.setPose(_pose())
        self.assertNotEqual(custom, self.snapshot())
        self.view.setPose({})
        self.assertEqual(custom, self.snapshot())
        self.view.setPose(None)
        self.assertEqual(custom, self.snapshot())

    def test_small_pose_is_filled_and_instances_are_independent(self):
        # Look for accent-tinted fill, excluding the focus border and muted grid.
        row_counts = []
        parent = QtWidgets.QWidget()
        self.addCleanup(parent.close)
        layout = QtWidgets.QHBoxLayout(parent)
        layout.setContentsMargins(0, 0, 0, 0)
        blue = RigPreview(parent)
        peach = RigPreview(parent, '#fba180')
        layout.addWidget(blue)
        layout.addWidget(peach)
        parent.resize(306, 160)
        parent.show()
        self.app.processEvents()
        blank = peach.grab().toImage()
        blue.setPose(_pose())
        self.assertEqual(blank, peach.grab().toImage())
        peach.setPose(_pose())
        self.assertEqual(blue.height(), 160)
        self.assertGreaterEqual(blue.width(), 145)
        image = blue.grab().toImage()
        self.assertNotEqual(image, peach.grab().toImage())
        for y in range(2, image.height() - 2):
            count = 0
            for x in range(2, image.width() - 2):
                c = image.pixelColor(x, y)
                if c.blue() > 135 and c.blue() > c.red() + 65:
                    count += 1
            row_counts.append(count)
        self.assertGreater(sum(row_counts), 1750)
        self.assertGreater(sum(n > 8 for n in row_counts), 115)
        self.assertGreater(max(row_counts[35:80]), 35)

    def test_hot_pose_repaints_and_does_not_alias_input(self):
        pose = _pose()
        pose['LeftHand'] = list(pose['LeftHand'])
        self.view.setPose(pose)
        before = self.snapshot()
        pose['LeftHand'][:] = [69, 135, 32]
        self.assertEqual(before, self.snapshot())
        paints = self.view.paints
        self.view.setPose(pose)
        self.app.processEvents()
        self.assertGreater(self.view.paints, paints)
        self.assertNotEqual(before, self.snapshot())
        self.assertEqual(pose['LeftHand'], [69, 135, 32])

    def test_missing_or_invalid_optional_joints_and_degenerate_pose(self):
        blank = self.snapshot()
        pose = {name: p for name, p in _pose().items() if name not in _OPTIONAL}
        self.view.setPose(pose)
        valid = self.snapshot()
        self.assertNotEqual(blank, valid)
        pose.update({'Spine1': (0, float('nan'), 0), 'Spine2': (float('inf'), 0, 0),
                     'Neck2': (0, 3), 'HeadEnd': (0, 1e300, 0), 'LeftToeBase': None,
                     'LeftShoulder': '123', 'RightShoulder': (0, -float('inf'), 0),
                     'RightToeBase': (0, object(), 0),
                     'NotCanonical': (1, 10000, 20000)})
        self.view.setPose(pose)
        self.assertEqual(valid, self.snapshot())
        self.view.setPose(dict.fromkeys(_pose(), (2, 2, 2)))
        self.assertEqual(blank, self.snapshot())

    def test_translation_and_units_do_not_change_thumbnail(self):
        # Binary-exact scaling keeps AA comparisons deterministic.
        pose = _pose()
        self.view.setPose(pose)
        before = self.snapshot()
        self.view.setPose({name: (x * 8 + 512, y * 8 - 256, z * 8 + 1024)
                           for name, (x, y, z) in pose.items()})
        self.assertEqual(before, self.snapshot())

    def test_keyboard_and_mouse_orbit_reset(self):
        qt = QtCore.Qt
        pose = _pose()
        self.view.setPose(pose)
        front = self.snapshot()
        QTest.keyClick(self.view, qt.Key_Left)
        QTest.keyClick(self.view, qt.Key_Up)
        rotated = self.snapshot()
        self.assertNotEqual(front, rotated)
        self.view.setPose(pose)
        self.assertEqual(rotated, self.snapshot())
        QTest.keyClick(self.view, qt.Key_Home)
        self.assertEqual(front, self.snapshot())

        # The QWindow overload dispatches motion reliably on Qt 5 offscreen.
        window = self.view.windowHandle()
        start, end = QtCore.QPoint(70, 70), QtCore.QPoint(110, 83)
        QTest.mousePress(window, qt.LeftButton, pos=start)
        QTest.mouseMove(window, end)
        QTest.mouseRelease(window, qt.LeftButton, pos=end)
        dragged = self.snapshot()
        self.assertNotEqual(front, dragged)
        QTest.mouseMove(window, start)
        self.assertEqual(dragged, self.snapshot())
        QTest.keyClick(self.view, qt.Key_Home)
        self.assertEqual(front, self.snapshot())


if __name__ == '__main__':
    print('RigPreview tests on Qt ' + QtCore.qVersion())
    unittest.main()
