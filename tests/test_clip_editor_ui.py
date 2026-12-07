"""Exercise source-clip trimming and seeking through real Qt mouse events."""
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication

from mocap.theme import configure_application, current_appearance
from mocap.timeline_editor import TimelineSlider


APP = QApplication.instance() or QApplication([])


class ClipEditorUiTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(configure_application, APP, *current_appearance())
        configure_application(APP)
        self.timeline = timeline = TimelineSlider()
        self.addCleanup(timeline.close)
        timeline.resize(900, timeline.minimumHeight())
        timeline.set_media(60)
        timeline.setRange(0, 119)
        timeline.set_clip(20, 90)
        timeline.show()
        APP.processEvents()
        self.trim_starts = QSignalSpy(timeline.trim_started)
        self.clip_changes = QSignalSpy(timeline.clip_changed)

    def clip(self):
        return self.timeline.clip_in, self.timeline.clip_out

    def grip(self, edge):
        _, handles = self.timeline._clip_geometry()
        rect = handles[edge]
        # Grab well inside the painted tab, farther from the actual trim edge
        # than the old narrow trim target allowed.
        return rect.center().toPoint() + QPoint(-3 if edge == 'in' else 3, 0)

    def drag_grip(self, edge, frame_delta, *, preview=None):
        timeline = self.timeline
        start = self.grip(edge)
        pixels = round(timeline.frame_x(frame_delta) - timeline.frame_x(0))
        end = start + QPoint(pixels, 0)
        QTest.mouseMove(timeline, start)
        self.assertEqual(timeline.cursor().shape(), Qt.SizeHorCursor)
        QTest.mousePress(timeline, Qt.LeftButton, pos=start)
        QTest.mouseMove(timeline, end)
        if preview is not None:
            self.assertEqual(self.clip(), preview)
        QTest.mouseRelease(timeline, Qt.LeftButton, pos=end)

    def test_wide_grips_drag_independently_without_jumping(self):
        timeline = self.timeline
        QTest.mouseClick(timeline, Qt.LeftButton, pos=self.grip('in'))
        self.assertEqual(self.clip(), (20, 90))
        self.assertEqual(self.clip_changes.count(), 0)

        self.drag_grip('in', 9, preview=(29, 90))
        self.assertEqual(self.clip(), (29, 90))
        self.assertEqual(timeline.value(), 29)
        self.drag_grip('out', -12, preview=(29, 78))
        self.assertEqual(self.clip(), (29, 78))
        self.assertEqual(timeline.value(), 77)
        self.assertEqual(self.trim_starts.count(), 3)
        self.assertEqual(self.clip_changes.count(), 2)

    def test_both_edges_keep_the_minimum_at_non_integer_fps(self):
        timeline = self.timeline
        timeline.set_media(120000 / 1001)
        self.drag_grip('in', 66)
        self.assertEqual(self.clip(), (74, 90))
        self.assertEqual(timeline.value(), 74)

        timeline.set_clip(20, 90)
        self.drag_grip('out', -66)
        self.assertEqual(self.clip(), (20, 36))
        self.assertEqual(timeline.value(), 35)

    def test_grips_remain_separate_when_clip_is_narrower_than_a_pixel(self):
        timeline = self.timeline
        timeline.setRange(0, 11_999)
        timeline.set_clip(3000, 3008)
        head, tail = timeline.clip_edges()
        self.assertLess(tail - head, 1)

        self.drag_grip('in', -300)
        self.assertLess(timeline.clip_in, 3000)
        self.assertEqual(timeline.clip_out, 3008)
        timeline.set_clip(3000, 3008)
        self.drag_grip('out', 300)
        self.assertEqual(timeline.clip_in, 3000)
        self.assertGreater(timeline.clip_out, 3008)

    def test_body_click_seeks_without_trimming_and_ruler_still_scrubs(self):
        timeline = self.timeline
        body = QPoint(round(timeline.frame_x(50)), round(timeline._clip_track().center().y()))
        QTest.mouseMove(timeline, body)
        self.assertEqual(timeline.cursor().shape(), Qt.PointingHandCursor)
        QTest.mouseClick(timeline, Qt.LeftButton, pos=body)
        self.assertEqual(timeline.value(), 50)
        self.assertFalse(timeline.isSliderDown())

        y = timeline.RULER_HEIGHT // 2
        start = QPoint(round(timeline.frame_x(9)), y)
        end = QPoint(round(timeline.frame_x(13)), y)
        QTest.mousePress(timeline, Qt.LeftButton, pos=start)
        self.assertTrue(timeline.isSliderDown())
        self.assertEqual(timeline.value(), 9)
        QTest.mouseMove(timeline, end)
        QTest.mouseRelease(timeline, Qt.LeftButton, pos=end)
        self.assertFalse(timeline.isSliderDown())
        self.assertEqual(timeline.value(), 13)
        self.assertEqual(self.clip(), (20, 90))
        self.assertEqual(self.trim_starts.count(), 0)
        self.assertEqual(self.clip_changes.count(), 0)

    def test_frame_number_drag_keeps_its_grab_offset(self):
        timeline = self.timeline
        timeline.setValue(42)
        start = timeline.playhead_rect().center().toPoint() + QPoint(5, 0)
        end = start + QPoint(round(timeline.frame_x(45) - timeline.frame_x(42)), 0)
        QTest.mouseMove(timeline, start)
        self.assertEqual(timeline.cursor().shape(), Qt.OpenHandCursor)
        QTest.mousePress(timeline, Qt.LeftButton, pos=start)
        self.assertEqual(timeline.value(), 42)
        QTest.mouseMove(timeline, end)
        QTest.mouseRelease(timeline, Qt.LeftButton, pos=end)
        self.assertEqual(timeline.value(), 45)
        self.assertEqual(self.clip(), (20, 90))
        self.assertEqual(self.trim_starts.count(), 0)

    def test_grip_hover_and_press_repaint_in_both_themes(self):
        timeline = self.timeline
        for theme, scale in (('dark', 100), ('light', 125)):
            with self.subTest(theme=theme):
                configure_application(APP, theme, scale)
                timeline.refresh_appearance()
                grip = self.grip('out')

                def fill_at_grip():
                    image = timeline.grab().toImage()
                    pixel = grip * image.devicePixelRatio()
                    return image.pixelColor(pixel.x(), pixel.y())

                QTest.mouseMove(timeline, QPoint(5, 5))
                idle = fill_at_grip()
                QTest.mouseMove(timeline, grip)
                hover = fill_at_grip()
                QTest.mousePress(timeline, Qt.LeftButton, pos=grip)
                pressed = fill_at_grip()
                QTest.mouseRelease(timeline, Qt.LeftButton, pos=grip)
                self.assertEqual(len({idle.name(), hover.name(), pressed.name()}), 3)
                self.assertEqual(fill_at_grip(), hover)

    def test_disabled_trim_leaves_clip_body_seekable(self):
        timeline = self.timeline
        former_grip = self.grip('out')
        timeline.trim_enabled = False
        QTest.mousePress(timeline, Qt.LeftButton, pos=former_grip)
        QTest.mouseMove(timeline, former_grip - QPoint(40, 0))
        QTest.mouseRelease(timeline, Qt.LeftButton, pos=former_grip - QPoint(40, 0))
        self.assertEqual(timeline.value(), 0)
        self.assertEqual(self.clip(), (20, 90))
        self.assertEqual(self.trim_starts.count(), 0)

        body = QPoint(round(timeline.frame_x(42)), former_grip.y())
        QTest.mouseClick(timeline, Qt.LeftButton, pos=body)
        self.assertEqual(timeline.value(), 42)
        self.assertEqual(self.clip_changes.count(), 0)
