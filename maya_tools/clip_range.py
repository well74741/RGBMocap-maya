# -*- coding: utf-8 -*-
"""Standalone Qt trim strip for Maya Connect (Python 2.7 and 3)."""

import math

try:
    from PySide2 import QtCore, QtGui, QtWidgets
except ImportError:
    from PySide6 import QtCore, QtGui, QtWidgets


_Qt = QtCore.Qt
_Point = QtCore.QPointF
_Rect = QtCore.QRectF
_Color = QtGui.QColor
_HINT = (u'拖动左右手柄裁剪（包含首尾帧），拖动蓝色区域整体移动范围。'
         u'点击轨道或拖动播放头可定位，也可用起始帧和结束帧输入框精确设置。')


def _frame(value):
    value = float(value)
    if math.isnan(value) or math.isinf(value):
        raise ValueError('Frame must be finite')
    return value


def _clamp(value, first, last):
    return min(last, max(first, value))


def _frame_text(value):
    # Display precision only; the stored values and signals use doubles.
    text = u'{0:.6f}'.format(value).rstrip('0').rstrip('.')
    return u'0' if text == u'-0' else text


class _Gesture(object):
    def __init__(self, target, start, selection, track):
        self.target = target
        self.start = start
        self.selection = selection
        self.track = track
        self.dragged = False
        self.last_seek = None


class ClipRangeBar(QtWidgets.QWidget):
    """Inclusive trim endpoints; no scene or playback side effects.

    Grip drags emit rangeEdited as the trim changes; body drags commit on release.
    Track clicks and playhead drags emit seekRequested without editing the trim.
    The host can echo updates through the silent setSelection and setPlayhead.
    """

    rangeEdited = QtCore.Signal(float, float)
    seekRequested = QtCore.Signal(float)

    _PADDING = 12
    _GRIP_WIDTH = 24.0
    _GRIP_GAP = 2.0  # On each side of the exact endpoint, even if both coincide.
    _GRIP_HEIGHT = 30.0
    _TRACK_HEIGHT = 18.0
    _BAND_HEIGHT = 42.0
    _PLAYHEAD_HEIGHT = 36.0
    _LEFT, _RIGHT, _BODY = 'left', 'right', 'body'
    _TRACK, _PLAYHEAD = 'track', 'playhead'

    def __init__(self, parent=None):
        super(ClipRangeBar, self).__init__(parent)
        self._bounds = None
        self._selection = None
        self._playhead = None
        self._snap_to_frames = False
        self._gesture = None
        self._hover = None
        self.setMouseTracking(True)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.setAccessibleName(u'动作裁剪范围')
        self._update_description()

    def setRange(self, first, last):
        """Set full motion bounds; keep a custom trim clamped to the new span."""
        bounds = tuple(sorted((_frame(first), _frame(last))))
        if bounds == self._bounds:
            return
        self._cancel_interaction()
        if self._selection is None or self._selection == self._bounds:
            self._selection = bounds
        else:
            self._selection = tuple(_clamp(value, *bounds) for value in self._selection)
        self._bounds = bounds
        self._update_description()
        self.update()

    def setSelection(self, first, last):
        """Set the inclusive trim silently, clamping to the loaded motion span."""
        if self._bounds is not None:
            selection = tuple(sorted((_frame(first), _frame(last))))
            if self._gesture is not None and self._gesture.target == self._BODY:
                self._cancel_interaction()
            self._set_selection(tuple(_clamp(value, *self._bounds) for value in selection))

    def setSnapToFrames(self, enabled):
        """Snap mouse edits/seeks to whole frames; leave setter values untouched.

        Supply whole-frame trim endpoints for a body move to snap both ends
        while preserving the width.
        """
        enabled = bool(enabled)
        if enabled != self._snap_to_frames:
            self._cancel_interaction()
            self._snap_to_frames = enabled

    def setPlayhead(self, value):
        """Show the current frame; None or a frame outside the span hides it."""
        self._playhead = None if value is None else _frame(value)
        self.update()

    def clear(self):
        """Return to the noninteractive empty state without emitting signals."""
        self._cancel_interaction()
        self._bounds = self._selection = self._playhead = None
        self._update_description()
        self.update()

    def _set_selection(self, selection):
        if selection == self._selection:
            return False
        self._selection = selection
        self._update_description()
        self.update()
        return True

    def _update_description(self):
        if self._selection is None:
            self.setAccessibleDescription(u'未载入动作。导入动作后可裁剪。')
            self.setToolTip(u'导入动作后可裁剪')
        else:
            self.setAccessibleDescription(
                u'已选 {0}。{1}'.format(self._selection_text(), _HINT))
            self.setToolTip(_HINT)

    def _selection_text(self):
        return u'{0} – {1} 帧'.format(*map(_frame_text, self._selection))

    def minimumSizeHint(self):
        return QtCore.QSize(188, int(self._BAND_HEIGHT) + 2 * self._text_height() + 12)

    def sizeHint(self):
        return QtCore.QSize(340, self.minimumSizeHint().height())

    def _text_height(self):
        return self.fontMetrics().height() + 2

    def _track_rect(self):
        inset = self._PADDING + self._GRIP_WIDTH + self._GRIP_GAP
        return _Rect(inset, (self.height() - self._TRACK_HEIGHT) / 2.0,
                     max(1.0, self.width() - 2.0 * inset), self._TRACK_HEIGHT)

    def _frame_x(self, value, track):
        first, last = self._bounds
        if first == last:
            return track.center().x()
        return track.left() + (value - first) / (last - first) * track.width()

    def _x_frame(self, x, track):
        first, last = self._bounds
        if x <= track.left():
            return first
        if x >= track.right():
            return last
        return first + (x - track.left()) / track.width() * (last - first)

    def _grip_rect(self, side, track):
        left = side == self._LEFT
        endpoint = self._frame_x(self._selection[0 if left else 1], track)
        x = endpoint - self._GRIP_GAP - self._GRIP_WIDTH if left else endpoint + self._GRIP_GAP
        return _Rect(x, track.center().y() - self._GRIP_HEIGHT / 2.0,
                     self._GRIP_WIDTH, self._GRIP_HEIGHT)

    def _playhead_x(self, track):
        if self._playhead is not None and self._bounds[0] <= self._playhead <= self._bounds[1]:
            return self._frame_x(self._playhead, track)
        return None

    def _hit(self, pos):
        if self._bounds is None or not self.isEnabled():
            return None
        track = self._track_rect()
        dy = abs(pos.y() - track.center().y())
        if dy <= self._BAND_HEIGHT / 2.0:
            left = self._grip_rect(self._LEFT, track)
            right = self._grip_rect(self._RIGHT, track)
            if left.contains(pos):
                return self._LEFT
            if right.contains(pos):
                return self._RIGHT
            head = self._playhead_x(track)
            if head is not None and dy <= self._PLAYHEAD_HEIGHT / 2.0 and abs(pos.x() - head) <= 5.0:
                return self._PLAYHEAD
            # Expand the handle targets without stealing visible playhead clicks.
            if left.adjusted(-4, -6, self._GRIP_GAP, 6).contains(pos):
                return self._LEFT
            if right.adjusted(-self._GRIP_GAP, -6, 4, 6).contains(pos):
                return self._RIGHT
        if track.adjusted(0, -6, 0, 6).contains(pos):
            first, last = [self._frame_x(value, track) for value in self._selection]
            if first <= pos.x() <= last:
                return self._BODY
            return self._TRACK
        return None

    def _set_hover(self, target, force=False):
        if not force and target == self._hover:
            return
        self._hover = target
        if target in (self._LEFT, self._RIGHT, self._PLAYHEAD):
            self.setCursor(_Qt.SizeHorCursor)
        elif target == self._BODY:
            dragging = self._gesture is not None and self._gesture.dragged
            self.setCursor(_Qt.ClosedHandCursor if dragging else _Qt.OpenHandCursor)
        elif target == self._TRACK:
            self.setCursor(_Qt.PointingHandCursor)
        else:
            self.unsetCursor()
        self.update()

    def _cancel_interaction(self):
        gesture = self._gesture
        self._gesture = None
        if gesture is not None and gesture.target == self._BODY and gesture.dragged:
            self._set_selection(gesture.selection)
        self._set_hover(None)

    def changeEvent(self, event):
        if event.type() == QtCore.QEvent.EnabledChange:
            self._cancel_interaction()
            self.update()
        super(ClipRangeBar, self).changeEvent(event)

    def hideEvent(self, event):
        self._cancel_interaction()
        super(ClipRangeBar, self).hideEvent(event)

    def leaveEvent(self, event):
        if self._gesture is None:
            self._set_hover(None)
        super(ClipRangeBar, self).leaveEvent(event)

    @staticmethod
    def _position(event):
        return event.position() if hasattr(event, 'position') else event.localPos()

    def mousePressEvent(self, event):
        pos = self._position(event)
        target = self._hit(pos)
        if event.button() != _Qt.LeftButton or target is None:
            event.ignore()
            return
        self._gesture = _Gesture(target, pos, self._selection, self._track_rect())
        self._set_hover(target)
        self.update()
        event.accept()

    def _user_frame(self, value, first, last):
        if self._snap_to_frames:
            first, last = math.ceil(first), math.floor(last)
            if first > last:
                return None  # No whole frame in the allowed span.
            value = math.floor(value + 0.5)
        return _clamp(value, first, last)

    def _update_grip(self, gesture, pos):
        left = gesture.target == self._LEFT
        anchor = gesture.selection[0 if left else 1]
        track = gesture.track
        # Use distance from the press so grabbing a wide grip does not jump.
        dx = pos.x() - gesture.start.x()
        if not dx and not gesture.dragged:
            return
        gesture.dragged = True
        first, last = self._selection
        value = anchor if not dx else self._x_frame(self._frame_x(anchor, track) + dx, track)
        low, high = (self._bounds[0], last) if left else (first, self._bounds[1])
        value = self._user_frame(value, low, high)
        if value is None:
            return
        selection = (value, last) if left else (first, value)
        if self._set_selection(selection):
            self.rangeEdited.emit(*selection)

    def _update_body(self, gesture, pos):
        if not gesture.dragged:
            if self._within_click(gesture.start, pos):
                return
            gesture.dragged = True
            if self._gesture is gesture:
                self._set_hover(self._BODY, force=True)
        first, last = gesture.selection
        dx = pos.x() - gesture.start.x()
        if not dx:
            self._set_selection(gesture.selection)
            return
        low, high = self._bounds
        width = last - first
        value = first + dx / gesture.track.width() * (high - low)
        start = self._user_frame(value, low, max(low, high - width))
        if start is not None:
            self._set_selection((start, min(high, start + width)))

    def _seek(self, gesture, pos):
        value = self._user_frame(self._x_frame(pos.x(), gesture.track), *self._bounds)
        if value is not None and value != gesture.last_seek:
            gesture.last_seek = value
            self.seekRequested.emit(value)

    def _within_click(self, start, pos):
        delta = pos - start
        return delta.manhattanLength() < QtWidgets.QApplication.startDragDistance()

    def mouseMoveEvent(self, event):
        pos = self._position(event)
        gesture = self._gesture
        if gesture is None:
            self._set_hover(self._hit(pos))
        elif gesture.target == self._BODY:
            self._update_body(gesture, pos)
        elif gesture.target == self._PLAYHEAD:
            self._seek(gesture, pos)
        elif gesture.target == self._TRACK:
            if not self._within_click(gesture.start, pos):
                gesture.dragged = True
        else:
            self._update_grip(gesture, pos)
        event.accept()

    def mouseReleaseEvent(self, event):
        gesture = self._gesture
        if event.button() != _Qt.LeftButton or gesture is None:
            event.ignore()
            return
        self._gesture = None
        pos = self._position(event)
        if gesture.target == self._BODY:
            self._update_body(gesture, pos)
            if gesture.dragged and gesture.selection != self._selection:
                self.rangeEdited.emit(*self._selection)
        elif gesture.target in (self._LEFT, self._RIGHT):
            self._update_grip(gesture, pos)
        if gesture.target == self._PLAYHEAD or (
                gesture.target in (self._BODY, self._TRACK) and not gesture.dragged
                and self._within_click(gesture.start, pos)
                and self._hit(pos) in (self._BODY, self._TRACK, self._PLAYHEAD)):
            self._seek(gesture, pos)
        self._set_hover(self._hit(pos), force=True)
        event.accept()

    @staticmethod
    def _rounded(painter, rect, radius, fill, border=None):
        painter.setPen(_Qt.NoPen if border is None else _Color(border))
        painter.setBrush(_Color(fill))
        painter.drawRoundedRect(rect, radius, radius)

    def _paint_track(self, painter, track):
        has_clip = self._bounds is not None
        live = has_clip and self.isEnabled()
        rail = QtGui.QPainterPath()
        rail.addRoundedRect(track, 6.0, 6.0)
        painter.fillPath(rail, _Color('#10141B' if has_clip else '#141820'))
        if has_clip:
            left, right = [self._frame_x(value, track) for value in self._selection]
            if self._bounds[0] == self._bounds[1]:
                left, right = track.left(), track.right()
            painter.save()
            painter.setClipPath(rail)
            moving = self._gesture is not None and self._gesture.target == self._BODY and self._gesture.dragged
            blue = _Color(('#56A5FF' if moving else '#2789FA') if live else '#345A86')
            # A point trim still has a visible marker; this does not widen its values.
            painter.fillRect(_Rect(left, track.top(), max(2.0, right - left), track.height()), blue)
            if left == right == track.right():
                painter.fillRect(_Rect(right - 2, track.top(), 2, track.height()), blue)
            painter.restore()
        line = '#789CC4' if live and self._hover in (self._BODY, self._TRACK) else '#424C5D'
        painter.strokePath(rail, QtGui.QPen(_Color(line if has_clip else '#323B4A')))
        if not has_clip:
            return
        for side in (self._LEFT, self._RIGHT):
            self._paint_grip(painter, side, track, live)
        head = self._playhead_x(track)
        if head is not None:
            self._paint_playhead(painter, head, track.center().y(), live)

    def _paint_grip(self, painter, side, track, live):
        rect = self._grip_rect(side, track)
        active = self._gesture is not None and self._gesture.target == side
        hover = self._hover == side
        if not live:
            fill, border, glyph = '#344B65', '#596E86', '#A6B4C7'
        elif active or hover:
            fill, border, glyph = ('#91CEFF' if active else '#64B7FF'), '#D9F0FF', '#102942'
        else:
            fill, border, glyph = '#1864B4', '#73BAFF', '#F1F8FF'
        self._rounded(painter, rect, 6.0, fill, border)
        x, y = rect.center().x(), rect.center().y()
        direction = 1 if side == self._LEFT else -1
        painter.setPen(QtGui.QPen(_Color(glyph), 2.0, _Qt.SolidLine, _Qt.RoundCap, _Qt.RoundJoin))
        painter.drawPolyline(QtGui.QPolygonF([_Point(x - 2 * direction, y - 4),
                                               _Point(x + 2 * direction, y),
                                               _Point(x - 2 * direction, y + 4)]))

    def _paint_playhead(self, painter, x, y, live):
        top, bottom = y - self._PLAYHEAD_HEIGHT / 2.0, y + self._PLAYHEAD_HEIGHT / 2.0
        hover = self._hover == self._PLAYHEAD
        color = _Color(('#FFFFFF' if hover else '#FFF0BF') if live else '#C8C0A7')
        painter.setPen(QtGui.QPen(_Color('#10141B'), 3.5))
        painter.drawLine(_Point(x, top), _Point(x, bottom))
        painter.setPen(QtGui.QPen(color, 1.5))
        painter.drawLine(_Point(x, top), _Point(x, bottom))
        painter.setPen(_Qt.NoPen)
        painter.setBrush(color)
        painter.drawPolygon(QtGui.QPolygonF([_Point(x - 4, top), _Point(x + 4, top), _Point(x, top + 5)]))

    def _paint_labels(self, painter):
        h = self._text_height()
        width = max(0, self.width() - 2 * self._PADDING)
        header = _Rect(self._PADDING, 6, width, h)
        footer = _Rect(self._PADDING, self.height() - h - 6, width, h)
        live = self.isEnabled() and self._bounds is not None
        base_font = painter.font()
        title_font = QtGui.QFont(base_font)
        title_font.setBold(True)
        painter.setFont(title_font)
        painter.setPen(_Color('#E7EDF7' if live else '#ADB8CB'))
        painter.drawText(header, _Qt.AlignLeft | _Qt.AlignVCenter, u'裁剪范围')
        title_width = painter.fontMetrics().boundingRect(u'裁剪范围').width()
        painter.setFont(base_font)
        metrics = painter.fontMetrics()
        value = u'未载入动作' if self._selection is None else self._selection_text()
        painter.setPen(_Color('#ADE0FF' if live else '#A2AEC2'))
        value_rect = header.adjusted(title_width + 12, 0, 0, 0)
        painter.drawText(value_rect, _Qt.AlignRight | _Qt.AlignVCenter,
                         metrics.elidedText(value, _Qt.ElideMiddle, max(0, int(value_rect.width()))))
        painter.setPen(_Color('#B3BFD1' if live else '#96A2B5'))
        if self._bounds is None:
            painter.drawText(footer, _Qt.AlignCenter, u'导入动作后可裁剪')
            return
        first, last = [u'{0} 帧'.format(_frame_text(value)) for value in self._bounds]
        left_width = metrics.boundingRect(first).width()
        right_width = metrics.boundingRect(last).width()
        half = max(0, int(footer.width() / 2.0 - 4))
        painter.drawText(footer, _Qt.AlignLeft | _Qt.AlignVCenter, metrics.elidedText(first, _Qt.ElideMiddle, half))
        painter.drawText(footer, _Qt.AlignRight | _Qt.AlignVCenter, metrics.elidedText(last, _Qt.ElideMiddle, half))
        hint = u'手柄裁剪 · 拖动蓝色范围 · 点击定位'
        if live and footer.width() > 2 * max(left_width, right_width) + metrics.boundingRect(hint).width() + 16:
            painter.setPen(_Color('#A2AEC2'))
            painter.drawText(footer, _Qt.AlignCenter, hint)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        try:
            painter.setRenderHint(QtGui.QPainter.Antialiasing)
            self._rounded(painter, _Rect(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5),
                          9.0, '#1D222C', '#343E4F')
            self._paint_track(painter, self._track_rect())
            self._paint_labels(painter)
        finally:
            painter.end()
