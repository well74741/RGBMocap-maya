# -*- coding: utf-8 -*-
"""Standalone QTest coverage. Use QT_QPA_PLATFORM=offscreen for headless runs."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from clip_range import ClipRangeBar, QtCore, QtWidgets

if QtCore.qVersion().startswith('5.'):
    from PySide2.QtTest import QTest
else:
    from PySide6.QtTest import QTest


class ClipRangeBarTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.bar = ClipRangeBar()
        self.addCleanup(self.bar.close)
        self.edits, self.seeks = [], []
        self.bar.rangeEdited.connect(lambda first, last: self.edits.append((first, last)))
        self.bar.seekRequested.connect(lambda frame: self.seeks.append(frame))
        self.bar.resize(420, self.bar.sizeHint().height())
        self.bar.show()
        self.app.processEvents()
        self.track = self.bar._track_rect()
        # QWindow overloads deliver pointer motion directly even on Qt 5's
        # offscreen backend, where QWidget mouseMove moves only the OS cursor.
        self.window = self.bar.windowHandle()

    def point(self, x):
        return QtCore.QPoint(int(round(x)), int(round(self.track.center().y())))

    def grip(self, side):
        return self.point(self.bar._grip_rect(side, self.track).center().x())

    def drag(self, start, end):
        QTest.mousePress(self.window, QtCore.Qt.LeftButton, pos=start)
        QTest.mouseMove(self.window, end)
        QTest.mouseRelease(self.window, QtCore.Qt.LeftButton, pos=end)

    def click(self, point):
        QTest.mouseClick(self.window, QtCore.Qt.LeftButton, pos=point)

    def test_drag_emits_during_move_and_preserves_grab_offset_and_fraction(self):
        lo, hi = -8000.123456789, 4150.987654321
        first, last = -3456.1123581321, 2345.9876543219
        self.bar.setRange(lo, hi)
        self.bar.setSelection(first, last)
        # Match the panel echoing the numeric values without killing a live drag.
        self.bar.rangeEdited.connect(self.bar.setSelection)
        start = self.grip('left')
        self.click(start)
        self.assertEqual(self.edits, [])
        self.assertEqual(self.seeks, [])
        QTest.mousePress(self.window, QtCore.Qt.LeftButton, pos=start)
        self.assertEqual(self.edits, [])
        for dx in (20, 35):
            end = start + QtCore.QPoint(dx, 0)
            QTest.mouseMove(self.window, end)
            self.assertAlmostEqual(self.edits[-1][0], first + dx * (hi - lo) / self.track.width(), places=9)
            self.assertEqual(self.edits[-1][1], last)
        count = len(self.edits)
        QTest.mouseRelease(self.window, QtCore.Qt.LeftButton, pos=end)
        self.assertEqual(len(self.edits), count)
        new_first = self.edits[-1][0]
        start = self.grip('right')
        self.drag(start, start + QtCore.QPoint(-26, 0))
        self.assertEqual(self.edits[-1][0], new_first)
        self.assertAlmostEqual(self.edits[-1][1], last - 26 * (hi - lo) / self.track.width(), places=9)
        self.assertEqual(self.seeks, [])

    def test_drag_clamps_to_bounds_and_collapsed_grips_can_each_reopen(self):
        lo, hi, frame = -4.125789, 91.456123, 43.555555555
        self.bar.setRange(lo, hi)
        self.bar.setSelection(12.125, frame)
        left = self.grip('left')
        self.drag(left, self.point(self.track.right() - 5))
        self.assertEqual(self.edits[-1], (frame, frame))
        self.assertLess(self.grip('left').x(), self.grip('right').x())
        self.drag(self.grip('left'), self.point(1))
        self.assertEqual(self.edits[-1], (lo, frame))
        self.bar.setSelection(frame, frame)
        self.drag(self.grip('right'), self.point(self.bar.width() - 2))
        self.assertEqual(self.edits[-1], (frame, hi))
        self.assertEqual(self.seeks, [])

    def test_track_click_seeks_within_full_motion_not_just_selection(self):
        lo, hi = -456.123456789, 2850.76543219
        self.bar.setRange(lo, hi)
        self.bar.setSelection(650.125, 2100.75)
        for t in (0.15, 0.6):
            pos = self.point(self.track.left() + t * self.track.width())
            count = len(self.seeks)
            QTest.mousePress(self.window, QtCore.Qt.LeftButton, pos=pos)
            self.assertEqual(len(self.seeks), count)
            QTest.mouseRelease(self.window, QtCore.Qt.LeftButton, pos=pos)
            expected = lo + (pos.x() - self.track.left()) / self.track.width() * (hi - lo)
            self.assertAlmostEqual(self.seeks[-1], expected, places=10)
        self.assertEqual(len(self.seeks), 2)
        self.drag(self.point(self.track.left() + 40), self.point(self.track.center().x()))
        self.assertEqual(len(self.seeks), 2)
        self.assertEqual(self.edits, [])

    def test_playhead_drags_continuously_and_snaps_without_editing(self):
        self.bar.setRange(0, 100)
        self.bar.setSelection(20, 80)
        self.bar.setSnapToFrames(True)
        self.bar.setPlayhead(30)
        self.bar.seekRequested.connect(self.bar.setPlayhead)
        start = self.point(self.bar._frame_x(30, self.track))
        QTest.mousePress(self.window, QtCore.Qt.LeftButton, pos=start)
        for frame in (48, 67):
            end = self.point(self.bar._frame_x(frame, self.track))
            QTest.mouseMove(self.window, end)
            self.assertEqual(self.seeks[-1], frame)
        QTest.mouseRelease(self.window, QtCore.Qt.LeftButton, pos=end)
        self.assertEqual(self.seeks, [48, 67])
        self.assertEqual(self.edits, [])
        self.assertEqual(self.bar._selection, (20, 80))

    def test_dragging_blue_range_keeps_the_length(self):
        self.bar.setRange(0, 100)
        self.bar.setSelection(20, 60)
        self.bar.setSnapToFrames(True)
        self.drag(self.point(self.bar._frame_x(35, self.track)), self.point(self.bar._frame_x(50, self.track)))
        self.assertEqual(self.edits, [(35, 75)])
        self.assertEqual(self.seeks, [])

    def test_setters_bounds_changes_and_show_are_silent(self):
        lo, hi = -2.987654321, 20.3456789123
        self.bar.setRange(lo, hi)
        self.assertEqual(self.bar._selection, (lo, hi))
        first, last = 3.12345678, 19.654321987
        self.bar.setSelection(first, last)
        self.assertEqual(self.bar._selection, (first, last))
        self.bar.setPlayhead(13.8989898989)
        self.bar.setRange(lo, 18.11111111111)
        self.assertEqual(self.bar._selection, (first, 18.11111111111))
        self.bar.hide()
        self.bar.show()
        self.app.processEvents()
        self.assertFalse(self.bar.grab().isNull())
        self.assertEqual(self.edits, [])
        self.assertEqual(self.seeks, [])

    def test_disabled_and_cleared_strip_ignore_pointer_and_cancel_drag(self):
        self.bar.setRange(-1.67, 110.123)
        self.bar.setSelection(40.765, 80.2345)
        start = self.grip('left')
        body = self.point(self.track.center().x())
        QTest.mousePress(self.window, QtCore.Qt.LeftButton, pos=start)
        self.bar.setEnabled(False)
        QTest.mouseRelease(self.window, QtCore.Qt.LeftButton, pos=body)
        self.drag(start, body)
        self.click(body)
        self.bar.setEnabled(True)
        QTest.mousePress(self.window, QtCore.Qt.LeftButton, pos=start)
        self.bar.clear()
        QTest.mouseRelease(self.window, QtCore.Qt.LeftButton, pos=body)
        self.drag(start, body)
        self.click(body)
        self.app.processEvents()
        self.assertTrue(self.bar.isEnabled())
        self.assertIn(u'未载入动作', self.bar.accessibleDescription())
        self.assertEqual(self.edits, [])
        self.assertEqual(self.seeks, [])
        self.bar.setRange(4.12, 5.87)
        self.assertEqual(self.bar._selection, (4.12, 5.87))
        self.click(body)
        self.assertEqual(len(self.seeks), 1)

    def test_single_frame_motion_has_no_editable_width(self):
        only = -9.123456789
        self.bar.setRange(only, only)
        self.bar.setSelection(-40.3, 12.6)
        self.assertEqual(self.bar._selection, (only, only))
        self.drag(self.grip('left'), self.point(self.track.left()))
        self.click(self.point(self.track.right() - 10))
        self.assertEqual(self.seeks, [only])
        self.assertEqual(self.edits, [])


if __name__ == '__main__':
    unittest.main()
