# -*- coding: utf-8 -*-
"""Standalone, read-only joint preview (Python 2.7/PySide2 or Python 3/PySide6)."""
from __future__ import division

import math
import sys

# Respect the host's existing Qt 5 binding rather than mixing Qt versions.
if sys.version_info[0] == 2 or 'PySide2.QtWidgets' in sys.modules:
    from PySide2 import QtCore, QtGui, QtWidgets
else:
    try:
        from PySide6 import QtCore, QtGui, QtWidgets
    except ImportError:
        from PySide2 import QtCore, QtGui, QtWidgets


_SIDES = ('Left', 'Right')
_JOINTS = ('Hips', 'Spine1', 'Spine2', 'Chest', 'Neck2', 'Head', 'HeadEnd') + tuple(
    side + joint for side in _SIDES
    for joint in ('Shoulder', 'Arm', 'ForeArm', 'Hand', 'Leg', 'Shin', 'Foot', 'ToeBase'))
_MAX_COORD = 1e9
_X, _UP, _Z = (1., 0., 0.), (0., 1., 0.), (0., 0., 1.)
# Chamfered cross section. Broad faces read better than extra tessellation in a dock.
_RING = ((1., .55), (.65, 1.), (-.65, 1.), (-1., .55),
         (-1., -.55), (-.65, -1.), (.65, -1.), (1., -.55))
_QT = QtCore.Qt


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _mul(v, s):
    return (v[0] * s, v[1] * s, v[2] * s)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _length(v):
    return math.sqrt(_dot(v, v))


def _unit(v, fallback):
    size = _length(v)
    return _mul(v, 1. / size) if size > 1e-8 else fallback


def _mix(a, b, t):
    return _add(a, _mul(_sub(b, a), t))


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def _normalized_pose(points):
    """Copy just the canonical joints and remove scene scale and translation."""
    if not isinstance(points, dict):
        return {}
    clean = {}
    for name in _JOINTS:
        value = points.get(name)
        if isinstance(value, (bytes, type(u''))):
            continue
        try:
            x, y, z = value
            xyz = (float(x), float(y), float(z))
        except (TypeError, ValueError, OverflowError):
            continue
        # The comparison also rejects NaN and both infinities on Python 2.7.
        if all(abs(v) <= _MAX_COORD for v in xyz):
            clean[name] = xyz
    if len(clean) < 2:
        return {}
    bounds = [(min(axis), max(axis)) for axis in zip(*clean.values())]
    span = max(hi - lo for lo, hi in bounds)
    if span <= 1e-9:
        return {}
    center = tuple((lo + hi) * .5 for lo, hi in bounds)
    return {name: _mul(_sub(p, center), 1. / span) for name, p in clean.items()}


def _axes(up, hint):
    """Get axes perpendicular to the local up/length axis of a solid."""
    other = min((_X, _UP, _Z), key=lambda v: abs(_dot(up, v)))
    forward = _unit(_cross(hint, up), _unit(_cross(other, up), _Z))
    return _cross(up, forward), forward


def _slices(faces, rings, side, front, tones):
    """Append shaded faces between successive (center, half-width, depth) rings."""
    vertices = [tuple(_add(p, _add(_mul(side, x * w), _mul(front, y * d)))
                      for x, y in _RING) for p, w, d in rings]
    faces.append((vertices[0], tones[0]))
    for lower, upper, tone in zip(vertices, vertices[1:], tones):
        for i in range(len(_RING)):
            j = (i + 1) % len(_RING)
            faces.append(((lower[i], upper[i], upper[j], lower[j]), tone))
    faces.append((vertices[-1][::-1], tones[-1]))


def _limb(faces, a, b, size, radii, tone, across, depth=1.):
    if a is None or b is None:
        return
    delta = _sub(b, a)
    length = _length(delta)
    if length < 1e-6:
        return
    axis = _mul(delta, 1. / length)
    side, front = _axes(axis, across)
    start, middle, end = (r * size for r in radii)
    # Slightly overlap the joints so flexion does not expose a gap.
    overlap = min(.23 * min(start, end), .13 * length)
    rings = [(_sub(a, _mul(axis, overlap)), start * .88, start * .88 * depth),
             (_mix(a, b, .28), middle, middle * depth),
             (_add(b, _mul(axis, overlap)), end, end * depth)]
    _slices(faces, rings, side, front, (tone, tone))


def _mesh(p, head_scale=1.0):
    """Build display volumes, not a skinned mesh or a retargeting skeleton."""
    get = p.get
    la, ra, ll, rl = (get(n) for n in ('LeftArm', 'RightArm', 'LeftLeg', 'RightLeg'))
    hip_mid = _mix(ll, rl, .5) if ll is not None and rl is not None else None
    arm_mid = _mix(la, ra, .5) if la is not None and ra is not None else None
    hips = get('Hips') or hip_mid
    chest = get('Chest') or get('Spine2') or arm_mid or get('Spine1')
    head, neck = get('Head'), get('Neck2')
    # Use limb/trunk lengths for thickness, rather than the spread of outstretched hands.
    estimates = []
    if hips is not None and chest is not None:
        estimates.append(_length(_sub(chest, hips)) / .29)
    for side in _SIDES:
        leg = [get(side + n) for n in ('Leg', 'Shin', 'Foot')]
        if all(v is not None for v in leg):
            estimates.append(sum(_length(_sub(b, a)) for a, b in zip(leg, leg[1:])) / .46)
    estimates = [v for v in estimates if v > .06]
    size = _clamp(sum(estimates) / len(estimates), .25, 2.5) if estimates else 1.
    up = _unit(_sub(chest, hips), _UP) if hips is not None and chest is not None else _UP
    hint = (_sub(la, ra) if arm_mid is not None else
            _sub(ll, rl) if hip_mid is not None else _X)
    across, forward = _axes(up, hint)

    faces = []
    if hips is not None and chest is not None and _length(_sub(chest, hips)) > .015 * size:
        hip_width = .083 if hip_mid is None else _clamp(_length(_sub(ll, rl)) / (2 * size) + .027, .066, .14)
        chest_width = .103 if arm_mid is None else _clamp(_length(_sub(la, ra)) / (2 * size) - .014, .075, .16)
        bottom = _sub(hip_mid or hips, _mul(up, .037 * size))
        waist, ribs = get('Spine1'), get('Spine2')
        # A spine joint may coincide with (or serve as) a torso endpoint.
        if waist in (None, hips, chest):
            waist = _mix(hips, chest, .36)
        if ribs in (None, hips, waist, chest):
            ribs = _mix(waist, chest, .56)
        collar = _add(_mix(chest, arm_mid or chest, .45), _mul(up, .032 * size))
        rings = [(bottom, hip_width * .73, .041), (hips, hip_width, .053),
                 (waist, hip_width * .80, .043), (ribs, chest_width * .89, .052),
                 (chest, chest_width, .054), (collar, chest_width * .60, .035)]
        _slices(faces, [(v, w * size, d * size) for v, w, d in rings],
                across, forward, (.88, .88, 1.02, 1.05, 1.05))

    if head is not None:
        _limb(faces, chest, neck or head, size, (.033, .029, .024), .91, across)
        _limb(faces, neck, head, size, (.024, .024, .023), .96, across)
        tip = get('HeadEnd')
        head_up, height = up, .115
        if tip is not None:
            offset = _sub(tip, head)
            head_up = _unit(offset, up)
            if _length(offset) > 1e-6:
                height = _clamp(_length(offset) / size, .085, .155)
        elif neck is not None:
            head_up = _unit(_sub(head, neck), up)
        side, front = _axes(head_up, across)
        rings = [(_add(head, _add(_mul(head_up, t * height * size * head_scale), _mul(front, z * size * head_scale))),
                  w * size * head_scale, d * size * head_scale)
                 for t, z, w, d in ((-.08, .012, .025, .028), (.26, .010, .044, .037),
                                    (.73, .004, .045, .040), (1., .0, .030, .027))]
        _slices(faces, rings, side, front, (1., 1.12, 1.13))

    for side in _SIDES:
        shoulder, arm, elbow, wrist, hip, knee, ankle, toe = (
            get(side + n) for n in ('Shoulder', 'Arm', 'ForeArm', 'Hand', 'Leg', 'Shin', 'Foot', 'ToeBase'))
        _limb(faces, chest, shoulder or arm, size, (.032, .032, .033), 1.0, across)
        _limb(faces, shoulder, arm, size, (.033, .035, .036), 1.0, across)
        _limb(faces, arm, elbow, size, (.037, .035, .023), .98, across)
        _limb(faces, elbow, wrist, size, (.024, .026, .015), .94, across)
        if wrist is not None and elbow is not None:
            aim = _unit(_sub(wrist, elbow), _mul(up, -1.))
            _limb(faces, wrist, _add(wrist, _mul(aim, .068 * size)), size,
                  (.017, .023, .014), 1.05, across, .72)
        _limb(faces, hip or hips, knee, size, (.044, .048, .029), .90, across)
        _limb(faces, knee, ankle, size, (.029, .035, .018), .97, across)
        if ankle is not None:
            # The ankle is above the sole; ToeBase (if present) gives the foot pitch.
            if toe is None:
                toe = _add(ankle, _mul(_sub(_mul(forward, .075), _mul(_UP, .028)), size))
            aim = _unit(_sub(toe, ankle), forward)
            heel = _sub(ankle, _mul(_add(_mul(aim, .028), _mul(_UP, .018)), size))
            _limb(faces, heel, _add(toe, _mul(aim, .022 * size)), size,
                  (.024, .033, .023), .91, across, .65)
    return faces, size


class RigPreview(QtWidgets.QWidget):
    """Orthographic pose thumbnail. Drag or use arrow keys; Home resets the view."""

    def __init__(self, parent=None, accent='#7db7ff', head_scale=1.0):
        super(RigPreview, self).__init__(parent)
        self._head_scale = head_scale
        self._accent = QtGui.QColor(accent)
        if not self._accent.isValid():
            self._accent = QtGui.QColor('#7db7ff')
        self._empty_text = 'No pose'
        self._drag = None
        self._faces = []
        self._size = 1.
        self._yaw, self._pitch = .32, .26
        self.setFocusPolicy(_QT.StrongFocus)
        self.setAccessibleName('Rig preview')
        controls = 'Drag or use the arrow keys to orbit. Home resets the view.'
        self.setToolTip(controls)
        self.setAccessibleDescription(controls)

    def sizeHint(self):
        return QtCore.QSize(150, 160)

    def minimumSizeHint(self):
        return QtCore.QSize(84, 96)

    def setPose(self, points):
        """Display a canonical Y-up {joint: (x, y, z)} snapshot, or clear with {} / None.

        Unknown names and malformed/nonfinite points or coordinates outside
        +/-1e9 are ignored. Geometry that cannot form a display volume is blank.
        Replacing the pose does not reset the camera.
        """
        pose = _normalized_pose(points)
        self._faces, self._size = _mesh(pose, self._head_scale) if pose else ([], 1.)
        if not self._faces:
            self._drag = None
            self.unsetCursor()
        elif self._drag is None:
            self.setCursor(_QT.OpenHandCursor)
        self.update()

    def setEmptyText(self, text):
        """Set the plain-text placeholder shown when no pose can be drawn."""
        self._empty_text = text if text is not None else ''
        self.update()

    def _orbit(self, yaw, pitch):
        self._yaw = (self._yaw + yaw + math.pi) % (2 * math.pi) - math.pi
        self._pitch = _clamp(self._pitch + pitch, -1.25, 1.25)
        self.update()

    def mousePressEvent(self, event):
        if event.button() == _QT.LeftButton and self._faces:
            self._drag = event.position() if hasattr(event, 'position') else event.localPos()
            self.setCursor(_QT.ClosedHandCursor)
            event.accept()
        else:
            super(RigPreview, self).mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag is None:
            return super(RigPreview, self).mouseMoveEvent(event)
        pos = event.position() if hasattr(event, 'position') else event.localPos()
        delta = pos - self._drag
        self._drag = pos
        self._orbit(-delta.x() * .012, delta.y() * .012)
        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == _QT.LeftButton and self._drag is not None:
            self._drag = None
            self.setCursor(_QT.OpenHandCursor)
            event.accept()
        else:
            super(RigPreview, self).mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        turns = {_QT.Key_Left: (.18, 0.), _QT.Key_Right: (-.18, 0.),
                 _QT.Key_Up: (0., .14), _QT.Key_Down: (0., -.14)}
        key = event.key()
        if key == _QT.Key_Home:
            self._yaw, self._pitch = .32, .26
            self.update()
        elif key in turns and self._faces:
            self._orbit(*turns[key])
        else:
            return super(RigPreview, self).keyPressEvent(event)
        event.accept()

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        try:
            painter.setRenderHint(QtGui.QPainter.Antialiasing)
            rect = QtCore.QRectF(self.rect())
            background = QtGui.QLinearGradient(0., 0., 0., rect.height())
            background.setColorAt(0., QtGui.QColor('#181d25'))
            background.setColorAt(1., QtGui.QColor('#242e3b'))
            painter.fillRect(rect, QtGui.QBrush(background))
            if self._faces:
                self._draw_pose(painter, rect)
            else:
                painter.setPen(QtGui.QColor('#aeb9c8'))
                painter.drawText(rect.adjusted(8., 6., -8., -6.),
                                 _QT.AlignCenter | _QT.TextWordWrap, self._empty_text)
            painter.setBrush(_QT.NoBrush)
            painter.setPen(self._accent if self.hasFocus() else QtGui.QColor('#394557'))
            painter.drawRect(rect.adjusted(.5, .5, -.5, -.5))
        finally:
            painter.end()

    def _draw_pose(self, painter, rect):
        sy, cy = math.sin(self._yaw), math.cos(self._yaw)
        sp, cp = math.sin(self._pitch), math.cos(self._pitch)
        horizontal, vertical, view = (cy, 0., -sy), (-sy * sp, cp, -cy * sp), (sy * cp, sp, cy * cp)

        def project(v):
            return (_dot(v, horizontal), -_dot(v, vertical), _dot(v, view))

        vertices = {v: project(v) for face, _ in self._faces for v in face}
        xs, ys, _ = zip(*vertices.values())
        xlo, xhi, ylo, yhi = min(xs), max(xs), min(ys), max(ys)
        scale = min(max(1., rect.width() - 20.) / max(xhi - xlo, .05),
                    max(1., rect.height() - 20.) / max(yhi - ylo, .05))
        ox = rect.center().x() - (xhi + xlo) * .5 * scale
        oy = rect.center().y() - (yhi + ylo) * .5 * scale - 2.

        def pixel(x, y, _depth):
            return QtCore.QPointF(ox + x * scale, oy + y * scale)

        ground = min(v[1] for v in vertices)
        step = self._size * .145
        extent = 5 * step
        for i in range(-5, 6):
            painter.setPen(QtGui.QColor('#465467' if i == 0 else '#34404f'))
            offset = i * step
            for a, b in (((offset, ground, -extent), (offset, ground, extent)),
                         ((-extent, ground, offset), (extent, ground, offset))):
                painter.drawLine(pixel(*project(a)), pixel(*project(b)))

        visible = []
        light = (-.42, .74, .52)
        for face, tone in self._faces:
            normal = _unit(_cross(_sub(face[1], face[0]), _sub(face[2], face[0])), (0., 0., 0.))
            if _dot(normal, view) <= 0.:
                continue
            projected = [vertices[v] for v in face]
            depth = sum(v[2] for v in projected) / len(projected)
            shade = tone * (.79 + .31 * max(0., _dot(normal, light)))
            visible.append((depth, shade, projected))
        for _, shade, projected in sorted(visible, key=lambda face: face[0]):
            rgb = (min(255, int(c * shade)) for c in (self._accent.red(), self._accent.green(), self._accent.blue()))
            color = QtGui.QColor(*rgb)
            painter.setBrush(color)
            painter.setPen(QtGui.QPen(color, .65, _QT.SolidLine, _QT.RoundCap, _QT.RoundJoin))
            painter.drawPolygon(QtGui.QPolygonF([pixel(*v) for v in projected]))
