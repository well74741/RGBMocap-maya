"""Frame ruler, editable source clip, and bounded cached contact tracks."""
import math
from PySide6.QtCore import QEvent, Qt, QRectF, QPointF, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QSlider, QSizePolicy, QStyle, QToolTip
from .theme import current_appearance, theme_color, ui_px
from .footlock_editor import BODY_SUMMARY_LABEL, CONTACT_LABELS, FootLockEditor


class TimelineSlider(FootLockEditor,QSlider):
    clip_changed = Signal(int, int)  # Inclusive in, exclusive out, in media frames.
    trim_started = Signal()
    contacts_changed=Signal(object,object)
    contacts_edit_started=Signal()
    contacts_reset=Signal()
    contacts_preview_changed=Signal()

    def __init__(self, orientation=Qt.Horizontal, parent=None):
        super().__init__(orientation, parent)
        self.init_contacts()
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setFocusPolicy(Qt.StrongFocus)
        self.fps = 30.0
        self.has_motion = False
        self.person_color = self.person_name = None
        self.video_track_label = 'Source clip'
        self.view_start = 0.0
        self.view_span = None
        self._cache = None
        self._cache_key = None
        self._pan_origin = None
        self._playhead_drag = None
        self.clip_in, self.clip_out = 0, 1
        self.trim_enabled = True
        self._trim_drag = None
        self._clip_hover = None
        self.setMouseTracking(True)
        self.rangeChanged.connect(self.frame_all)
        self.rangeChanged.connect(self.reset_trim)
        self.valueChanged.connect(self._follow)
        self.refresh_appearance()

    def refresh_appearance(self):
        metrics=self.fontMetrics()
        self.LEFT=max(ui_px(95),max(map(metrics.horizontalAdvance,CONTACT_LABELS))+ui_px(16),
                      metrics.horizontalAdvance(BODY_SUMMARY_LABEL)+ui_px(34))
        self.RIGHT= max(ui_px(14), self.contact_scroll.style().pixelMetric(QStyle.PM_ScrollBarExtent))
        self.TRACK_TOP, self.TRACK_HEIGHT = ui_px(28), ui_px(26)
        self.RULER_HEIGHT = ui_px(25)
        self._cache_key = None
        self._layout_contacts()
        self.update()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self._layout_contacts()

    def frame_all(self, *_):
        self.view_start = float(self.minimum())
        self.view_span = None
        self.update()

    def set_media(self, fps, has_motion=None):
        self.fps = fps
        if has_motion is not None:
            self.has_motion = has_motion
        self.update()

    def minimum_clip_frames(self):
        # Reconstruction prepares at 30 fps and requires at least four frames.
        return min(self.maximum() + 1, max(1, math.ceil(self.fps * 4 / 30)))

    def reset_trim(self, *_):
        self.set_clip(0, self.maximum() + 1)

    def set_clip(self, first, end):
        total, minimum = self.maximum() + 1, self.minimum_clip_frames()
        first = max(0, min(total - minimum, int(first)))
        end = max(first + minimum, min(total, int(end)))
        if (first, end) != (self.clip_in, self.clip_out):
            self.clip_in, self.clip_out = first, end
            self.clip_changed.emit(first, end)
            self.update()

    def clip_edges(self):
        return self.frame_x(self.clip_in), self.frame_x(self.clip_out - 1)

    def _clip_track(self):
        return QRectF(self.LEFT, self.TRACK_TOP + ui_px(2), max(0, self.width() - self.LEFT - self.RIGHT),
                      self.TRACK_HEIGHT - ui_px(5))

    def _clip_geometry(self):
        track = self._clip_track()
        if track.isEmpty():
            return QRectF(), {}
        start, end = self.clip_edges()
        left, right = max(track.left(), start), min(track.right(), end)
        body = QRectF(left, track.top(), max(1, right - left), track.height()) if left <= right else QRectF()
        handles = {}
        if self.trim_enabled:
            width = ui_px(13)
            # Outward tabs keep both grips usable even when their frame edges almost coincide.
            for name, x, offset in (("in", start, -width), ("out", end, 0)):
                if track.left() <= x <= track.right():
                    handles[name] = QRectF(x + offset, track.top(), width, track.height())
        return body, handles

    def _clip_hit(self, point):
        if not self.TRACK_TOP <= point.y() < self.TRACK_TOP + self.TRACK_HEIGHT:
            return None
        body, handles = self._clip_geometry()
        x = point.x()
        for edge, rect in handles.items():
            if rect.left() <= x <= rect.right():
                return edge
        # Accept a rounded boundary pixel without stealing it from the other grip.
        for edge, rect in handles.items():
            if rect.left() - .5 <= x <= rect.right() + .5:
                return edge
        return "body" if body.contains(point) else None

    def _clip_frame_range(self):
        return f"第 {self.clip_in + 1}–{self.clip_out} 帧"

    def event(self, event):
        if event.type() == QEvent.ToolTip:
            hit = self._clip_hit(event.pos())
            if hit:
                body, handles = self._clip_geometry()
                hint = {"in": "拖动调整开始帧", "out": "拖动调整结束帧", "body": "点击预览此帧"}[hit]
                QToolTip.showText(event.globalPos(), f"{self._clip_frame_range()}\n{hint}", self,
                                  handles.get(hit, body).toAlignedRect())
                return True
        return super().event(event)

    def set_trim_edge(self, edge, frame):
        if edge == "in":
            self.set_clip(min(frame, self.clip_out - self.minimum_clip_frames()), self.clip_out)
        else:
            self.set_clip(self.clip_in, max(frame + 1, self.clip_in + self.minimum_clip_frames()))

    def _drag_trim(self, event):
        if not self.trim_enabled:
            return
        edge, pixel, frame, frames_per_pixel = self._trim_drag
        # Move relative to the grab point so a wider grip does not jump on press.
        self.set_trim_edge(edge, round(frame + (event.position().x() - pixel) * frames_per_pixel))
        self.setValue(self.clip_in if edge == "in" else self.clip_out - 1)

    def span(self):
        return self.view_span if self.view_span is not None else max(1, self.maximum() - self.minimum())

    def frame_x(self, frame):
        return self.LEFT + (frame - self.view_start) / self.span() * max(1, self.width() - self.LEFT - self.RIGHT)

    def _position(self, event):
        width = max(1, self.width() - self.LEFT - self.RIGHT)
        value = self.view_start + (event.position().x() - self.LEFT) / width * self.span()
        return max(self.minimum(), min(self.maximum(), round(value)))

    def playhead_rect(self):
        """Share painted and clickable geometry; the line and pointer are inert."""
        width = max(ui_px(25), self.fontMetrics().horizontalAdvance(str(self.value() + 1)) + ui_px(12))
        return QRectF(self.frame_x(self.value()) - width / 2, ui_px(1), width, ui_px(21))

    def _in_ruler(self,event):
        point=event.position()
        return 0 <= point.y() < self.RULER_HEIGHT and self.LEFT <= point.x() <= self.width()-self.RIGHT

    def _drag_playhead(self, event):
        pixel, frame, scale = self._playhead_drag
        value = round(frame + (event.position().x() - pixel) * scale)
        self.setValue(max(self.minimum(), min(self.maximum(), value)))

    def _clamp_view(self):
        self.view_start = max(self.minimum(), min(max(self.minimum(), self.maximum() - self.span()), self.view_start))

    def _follow(self, value):
        if self.view_span is not None and not self.view_start <= value <= self.view_start + self.span():
            self.view_start = value - self.span() * .2
            self._clamp_view()
        self.update()

    def mousePressEvent(self, event):
        if self._foot_press(event):return
        pos=event.position()
        if (self.object_contact_bounds is None and getattr(self,"contacts_supported",True) and event.button()==Qt.LeftButton and self.contact_summary_y()<=pos.y()<self.contact_detail_y()
                and self.LEFT<=pos.x()<=self.width()-self.RIGHT):
            self.setFocus(Qt.MouseFocusReason)
            self.setValue(self._position(event))
            event.accept()
            return
        if event.button() == Qt.MiddleButton:
            self._pan_origin = (event.position().x(), self.view_start)
            event.accept()
        elif event.button() == Qt.LeftButton:
            hit = self._clip_hit(pos)
            on_playhead = self.playhead_rect().contains(pos)
            if hit in ('in', 'out'):
                self.setFocus(Qt.MouseFocusReason)
                frame = self.clip_in if hit == 'in' else self.clip_out - 1
                self._trim_drag = (hit, pos.x(), frame, self.span() / max(1, self.width() - self.LEFT - self.RIGHT))
                self.trim_started.emit()
                self.setCursor(Qt.SizeHorCursor)
                self.update()
            elif on_playhead or self._in_ruler(event):
                self.setFocus(Qt.MouseFocusReason)
                if not on_playhead:
                    self.setValue(self._position(event))
                self._playhead_drag = (pos.x(), self.value(), self.span() / max(1, self.width() - self.LEFT - self.RIGHT))
                self.setSliderDown(True)
                self.setCursor(Qt.ClosedHandCursor)
            elif hit == 'body':
                self.setFocus(Qt.MouseFocusReason)
                self.setValue(max(self.clip_in, min(self.clip_out - 1, self._position(event))))
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._foot_move(event):return
        if self._pan_origin is not None:
            pixel, start = self._pan_origin
            self.view_start = start - (event.position().x() - pixel) * self.span() / max(1, self.width() - self.LEFT - self.RIGHT)
            self._clamp_view()
            self.update()
            event.accept()
        elif self._trim_drag:
            self._drag_trim(event)
            event.accept()
        elif self._playhead_drag is not None:
            self._drag_playhead(event)
            event.accept()
        else:
            self._update_hover(event)
            event.accept()

    def _update_hover(self, event):
        pos = event.position()
        hit = self._clip_hit(pos)
        if hit != self._clip_hover:
            self._clip_hover = hit
            self.update()
        foot = self._contact_row(event)
        if foot is not None and self.contact_edit_enabled and pos.x() >= self.LEFT:
            _, mode = self._contact_hit(foot, event)
            cursor = Qt.SizeHorCursor if mode in ('left', 'right') else Qt.OpenHandCursor if mode == 'move' else Qt.CrossCursor
        elif hit in ('in', 'out'):
            cursor = Qt.SizeHorCursor
        elif self.playhead_rect().contains(pos):
            cursor = Qt.OpenHandCursor
        elif hit == 'body' or self._in_ruler(event):
            cursor = Qt.PointingHandCursor
        else:
            cursor = Qt.ArrowCursor
        self.setCursor(cursor)

    def leaveEvent(self, event):
        if self._clip_hover is not None:
            self._clip_hover = None
            self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._foot_release(event):return
        if event.button() == Qt.MiddleButton:
            self._pan_origin = None
            self._update_hover(event)
            event.accept()
        elif event.button() == Qt.LeftButton:
            if self._trim_drag:
                self._drag_trim(event)
                self._trim_drag = None
                self.update()
            elif self._playhead_drag is not None:
                self._drag_playhead(event)
                self._playhead_drag = None
                self.setSliderDown(False)
            self._update_hover(event)
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def wheelEvent(self, event):
        if (self.contact_scroll.isVisible() and event.position().y()>=self.contact_detail_y()
                and not event.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier)):
            delta=event.pixelDelta().y() or round(event.angleDelta().y()*self.TRACK_HEIGHT/120)
            self.contact_scroll.setValue(self.contact_scroll.value()-delta)
            event.accept()
            return
        old_span = self.span()
        if event.modifiers() & Qt.ShiftModifier:
            self.view_start -= event.angleDelta().y() / 120 * old_span * .12
        else:
            fraction = max(0, min(1, (event.position().x() - self.LEFT) / max(1, self.width() - self.LEFT - self.RIGHT)))
            anchor = self.view_start + fraction * old_span
            total = max(1, self.maximum() - self.minimum())
            self.view_span = max(min(12, total), min(total, old_span * math.exp(-event.angleDelta().y() / 120 * .22)))
            self.view_start = anchor - fraction * self.view_span
        self._clamp_view()
        if self._trim_drag is None and self._playhead_drag is None and self._foot_drag is None:
            self._update_hover(event)
        self.update()
        event.accept()

    def _paint_clip(self, p):
        body, handles = self._clip_geometry()
        p.setPen(QColor(theme_color("#b9d9ff")))
        p.drawText(QRectF(ui_px(8), self.TRACK_TOP, self.LEFT - ui_px(24), self.TRACK_HEIGHT),
                   Qt.AlignVCenter, "视频片段")
        if not body.isEmpty():
            p.fillRect(body, QColor(theme_color("#2b4a70", "#d4e6fa")))
            highlighted = self._clip_hover == 'body' or self._trim_drag is not None
            border = theme_color("#93c5fd", "#245786") if highlighted else theme_color("#6398d8", "#396da7")
            p.setPen(QColor(border))
            if body.width() > 1:
                p.drawRect(body.adjusted(.5, .5, -.5, -.5))
            else:
                p.drawLine(body.topLeft(), body.bottomLeft())
            label = "源片段" if self.video_track_label == "Source clip" else self.video_track_label
            frame_range = self._clip_frame_range()
            text_rect = body.adjusted(ui_px(8), 0, -ui_px(8), 0)
            p.setPen(QColor(theme_color("#edf5ff", "#16375b")))
            for text in (f"{label}  ·  {frame_range}", frame_range):
                if p.fontMetrics().horizontalAdvance(text) <= text_rect.width():
                    p.drawText(text_rect, Qt.AlignVCenter, text)
                    break

        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        active = self._trim_drag[0] if self._trim_drag else None
        for edge, rect in handles.items():
            if edge == active:
                fill = theme_color("#a5cfff", "#103c6c")
            elif active is None and edge == self._clip_hover:
                fill = theme_color("#79b5fa", "#164b85")
            else:
                fill = theme_color("#5a94d6", "#2c66a4")
            p.setBrush(QColor(fill))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(rect, ui_px(3), ui_px(3))
            grip = QPen(QColor(theme_color("#142d4a", "#ffffff")), ui_px(1))
            grip.setCapStyle(Qt.RoundCap)
            p.setPen(grip)
            center = rect.center()
            for dx in (-ui_px(2), ui_px(2)):
                p.drawLine(center + QPointF(dx, -ui_px(5)), center + QPointF(dx, ui_px(5)))
        p.restore()

    def paintEvent(self, _):
        key = (current_appearance(), self.size(), self.devicePixelRatioF(), self.minimum(), self.maximum(), self.view_start,
               self.span(), self.fps, self.has_motion, self.contact_revision, self.contact_edit_enabled, self.contact_track_enabled,
               self.person_color, self.person_name, self.contacts_toggle.isChecked(), self.contact_scroll.value(), self.object_contact_bounds,
               (self._foot_drag['foot'],self._foot_drag['index']) if self._foot_drag else None,self._selected_contact)
        if key != self._cache_key:
            ratio = self.devicePixelRatioF()
            cache = QPixmap(round(self.width() * ratio), round(self.height() * ratio))
            cache.setDevicePixelRatio(ratio)
            cache.fill(QColor(theme_color("#242424")))
            p = QPainter(cache)
            p.setFont(self.font())
            p.fillRect(0, 0, self.width(), self.RULER_HEIGHT, QColor(theme_color("#303030")))
            target = self.span() / max(1, (self.width() - self.LEFT) / ui_px(85))
            power = 10 ** math.floor(math.log10(max(1, target)))
            step = next((v * power for v in (1, 2, 5, 10) if v * power >= target), power * 10)
            first = math.ceil((self.view_start + 1) / step) * step - 1
            row_height = self.TRACK_HEIGHT
            p.fillRect(0, self.TRACK_TOP, self.width(), row_height, QColor(theme_color("#202b3a", "#e9eff7")))
            motion_y = self.TRACK_TOP + row_height
            tint = QColor(self.person_color or "#6aa186") if self.has_motion else QColor(theme_color("#303030"))
            tint.setAlpha(80)
            p.fillRect(QRectF(self.LEFT, motion_y + 2, max(0, self.width() - self.LEFT - self.RIGHT), row_height - 5), tint)
            self.paint_contact_tracks(p)
            # Draw the time grid above the translucent tracks. The visible tick
            # count remains bounded by viewport width, independent of duration.
            p.save()
            p.setClipRect(QRectF(self.LEFT, self.RULER_HEIGHT, max(1,self.width()-self.LEFT-self.RIGHT),self.height()-self.RULER_HEIGHT))
            minor_step = max(1,step//5)
            minor_first = math.ceil((self.view_start+1)/minor_step)*minor_step-1
            p.setPen(QPen(QColor(133,133,133,40),1))
            for frame in range(minor_first,math.ceil(self.view_start+self.span())+1,minor_step):
                x = self.frame_x(frame)
                p.drawLine(QPointF(x, self.RULER_HEIGHT),QPointF(x,self.height()))
            p.setPen(QPen(QColor(115,115,115,145),1))
            for frame in range(first,math.ceil(self.view_start+self.span())+1,step):
                x = self.frame_x(frame)
                p.drawLine(QPointF(x, self.RULER_HEIGHT),QPointF(x,self.height()))
            p.restore()
            p.setPen(QColor(theme_color("#999999")))
            p.drawText(QRectF(ui_px(8), 0, ui_px(40), self.RULER_HEIGHT), Qt.AlignVCenter, "帧")
            p.setPen(QColor(theme_color("#b3b3b3")))
            for frame in range(first,math.ceil(self.view_start+self.span())+1,step):
                x = self.frame_x(frame)
                p.drawText(QRectF(x-ui_px(35), 0, ui_px(70), self.RULER_HEIGHT), Qt.AlignCenter, str(frame+1))
            p.setPen(QColor(theme_color("#aaaaaa")))
            p.drawText(QRectF(ui_px(8), motion_y, self.LEFT - ui_px(12), row_height), Qt.AlignVCenter, "动作")
            p.setPen(QColor(theme_color("#aebeb4")))
            text = (self.person_name or "身体动画") if self.has_motion else "没有动作数据"
            p.drawText(QRectF(self.LEFT + ui_px(12), motion_y,
                              max(0, self.width() - self.LEFT - self.RIGHT - ui_px(24)), row_height), Qt.AlignVCenter, text)
            p.end()
            self._cache, self._cache_key = cache, key
        p = QPainter(self)
        p.setFont(self.font())
        p.drawPixmap(0, 0, self._cache)
        self._paint_clip(p)
        self.paint_contact_selection(p)
        x = self.frame_x(self.value())
        p.setPen(QPen(QColor(theme_color("#74a6e0")), 1.4))
        p.drawLine(QPointF(x, ui_px(23)), QPointF(x, self.height()))
        p.setRenderHint(QPainter.Antialiasing)
        text = str(self.value() + 1)
        head = self.playhead_rect()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme_color("#477bb7")))
        p.drawRoundedRect(head, 3, 3)
        p.drawPolygon(QPolygonF([QPointF(x - ui_px(4), ui_px(21)), QPointF(x + ui_px(4), ui_px(21)), QPointF(x, ui_px(26))]))
        p.setPen(QColor("#ffffff"))
        p.drawText(head, Qt.AlignCenter, text)
