# -*- coding: utf-8 -*-
"""A disposable, Maya-native mannequin for an imported RGBMoCap source clip."""
from __future__ import division

from contextlib import contextmanager
import math

from maya import cmds
from maya.api import OpenMaya as om


_XYZ = 'XYZ'
_COMPOUNDS = (
    ('translate', _XYZ), ('rotate', _XYZ), ('rotateAxis', _XYZ), ('scale', _XYZ),
    ('shear', ('XY', 'XZ', 'YZ')), ('rotatePivot', _XYZ), ('rotatePivotTranslate', _XYZ),
    ('scalePivot', _XYZ), ('scalePivotTranslate', _XYZ),
)
_JOINT_COMPOUNDS = (('jointOrient', _XYZ), ('inverseScale', _XYZ))
_FLAGS = ('rotateOrder', 'rotationInterpolation', 'inheritsTransform') + tuple(
    bound + kind + axis + 'Limit' + enabled
    for bound in ('min', 'max') for kind in ('Trans', 'Rot', 'Scale')
    for axis in _XYZ for enabled in ('', 'Enable')
)
_DISPLAY_INPUTS = frozenset((
    'message', 'visibility', 'drawOverride', 'drawStyle', 'drawLabel', 'radius',
    'template', 'lodVisibility', 'hideOnPlayback', 'instObjGroups', 'renderLayerInfo',
    'objectColorRGB', 'useObjectColor', 'outlinerColor', 'useOutlinerColor',
))
_CURVE_TYPES = ('animCurveTA', 'animCurveTL', 'animCurveTU')
_JOINT_SCALE_LINKS = set([('inverseScale', 'scale')] +
                         [('inverseScale' + axis, 'scale' + axis) for axis in _XYZ])
_CLOCK = ':time1.outTime'
_SG = ':initialShadingGroup'
HEAD_SCALE = 1.30  # Match Kimodo's preview; geometry only, not the skeleton.

try:
    _STRINGS = (basestring,)
except NameError:
    _STRINGS = (str,)


def _object(name):
    return om.MSelectionList().add(name).getDependNode(0)


def _attr(plug):
    return plug.partialName(useLongNames=True, includeNonMandatoryIndices=True)


def _namespace(path):
    return path.rsplit('|', 1)[-1].lstrip(':').rpartition(':')[0]


@contextmanager
def _preview_edit(full_names=False):
    # Preview is transient UI state, not an undo step for each drag event.
    undo = cmds.undoInfo(q=True, state=True)
    relative = full_names and cmds.namespace(q=True, relativeNames=True)
    if undo:
        cmds.undoInfo(stateWithoutFlush=False)
    try:
        if relative:
            cmds.namespace(relativeNames=False)
        yield
    finally:
        try:
            if relative:
                cmds.namespace(relativeNames=True)
        finally:
            if undo:
                cmds.undoInfo(stateWithoutFlush=True)


def _channels(path, kind):
    compounds = _COMPOUNDS + (_JOINT_COMPOUNDS if kind == 'joint' else ())
    scalars = _FLAGS + (('segmentScaleCompensate',) if kind == 'joint' else ())
    scalars = tuple(a for a in scalars if cmds.objExists(path + '.' + a))
    return compounds, scalars


def _driver_plan(source, engine):
    """Accept only direct imported time curves and joint inverseScale wiring."""
    engine['_unchanged'](source['guid'])
    if cmds.getAttr(':time1.enableTimewarp'):
        raise ValueError(u'场景开启了 Time Warp，无法保证源动作预览与烘焙对齐。')
    clock = _object(':time1')
    namespace = _namespace(source['nodes']['Hips'])
    paths = set()
    # Ignore the rest of the FBX, such as meshes, finger joints and bind poses.
    for path in source['nodes'].values():
        while path and path not in paths:
            if not namespace or _namespace(path) != namespace or not path.startswith('|'):
                raise ValueError(u'源骨架必须位于本次 FBX 导入的独立层级内。')
            paths.add(path)
            path = path.rpartition('|')[0]
    result = []
    for path in sorted(paths, key=lambda p: (p.count('|'), p)):
        parent = path.rpartition('|')[0]
        kind = cmds.nodeType(path)
        if kind not in ('transform', 'joint'):
            raise ValueError(u'不支持的源骨架层级：' + path)
        obj = _object(path)
        if om.MFnDagNode(obj).isInstanced(True):
            raise ValueError(u'不能预览实例化的源骨架：' + path)
        fn = om.MFnDependencyNode(obj)
        compounds, scalars = _channels(path, kind)
        animated = set(a + suffix for a, suffixes in compounds for suffix in suffixes)
        animated.update(scalars)
        drivers = {}
        for dest in fn.getConnections():
            if not dest.isDestination:
                continue
            attr = _attr(dest)
            root = dest.partialName(useLongNames=True, useFullAttributePath=True).split('.')[0].split('[')[0]
            if root in _DISPLAY_INPUTS or dest.attribute().hasFn(om.MFn.kMessageAttribute):
                continue
            plug = dest.sourceWithConversion()
            upstream = om.MFnDependencyNode(plug.node())
            p_attr = _attr(plug)
            if (kind == 'joint' and parent and plug.node().hasFn(om.MFn.kDagNode) and
                    om.MFnDagNode(plug.node()).fullPathName() == parent and (attr, p_attr) in _JOINT_SCALE_LINKS):
                drivers[attr] = (False, parent, p_attr)
                continue
            if (attr not in animated or upstream.typeName not in _CURVE_TYPES or p_attr != 'output' or
                    _namespace(upstream.absoluteName()) != namespace):
                raise ValueError(u'不支持的源动作驱动：{0}.{1} ← {2}'.format(path, attr, plug.name()))
            time = upstream.findPlug('input', False).sourceWithConversion()
            if not time.isNull and (time.node() != clock or _attr(time) != 'outTime'):
                raise ValueError(u'源动画曲线使用了非标准时间输入：' + upstream.name())
            # Duplicating a curve must not pull unrelated scene animation along.
            drivers[attr] = (True, upstream.absoluteName(), 'output')
        result.append((path, kind, compounds, scalars, drivers))
    return result


class SourcePose(object):
    """Sample raw FBX at the mapped source frame, even without a viewport proxy."""

    def __init__(self, source, engine):
        self.unit = om.MTime.uiUnit()
        self.up = source['up']
        self.front = source['heading'].inverse()
        self.canonical = engine['_helper']('rig_schema')['y_up_points']
        self.points = {}
        engine['_unchanged'](source['guid'])
        for name, path in source['nodes'].items():
            dag = engine['_dag'](path)
            node = dag.node()
            matrix = om.MFnDependencyNode(node).findPlug('worldMatrix', False).elementByLogicalIndex(dag.instanceNumber())
            self.points[name] = (om.MObjectHandle(node), matrix)

    def pose(self, frame):
        if self.unit != om.MTime.uiUnit() or self.up != cmds.upAxis(q=True, axis=True):
            raise ValueError(u'场景帧率或向上轴已变化。请重新导入源动作。')
        context = om.MDGContext(om.MTime(float(frame), self.unit))
        points = {}
        for name, (handle, plug) in self.points.items():
            if not handle.isValid() or not handle.isAlive():
                raise ValueError(u'源骨架已移除，请重新导入动作。')
            matrix = om.MFnMatrixData(plug.asMObject(context)).matrix()
            points[name] = om.MVector(matrix[12], matrix[13], matrix[14]) * self.front
        # The heading matrix always places the scene's up axis in Y.
        return self.canonical(points)


class NativePreview(object):
    """Own only the proxy DAG and its native curves. Does not alter source or timeline."""

    def __init__(self, source, engine):
        self._owned = []
        self._allowed = []
        self._root = self._offset_node = None
        self._offset = None
        unit = om.MTime.uiUnit()
        fps = 1.0 / om.MTime(1, unit).asUnits(om.MTime.kSeconds)
        if abs(fps - source['fps']) > 1e-6 or source['up'] != cmds.upAxis(q=True, axis=True):
            raise ValueError(u'场景帧率或向上轴已变化。请重新导入源动作。')
        self._time_unit, self._up = unit, source['up']
        with _preview_edit(full_names=True):
            plan = _driver_plan(source, engine)
            selection = om.MGlobal.getActiveSelectionList()
            try:
                self._root = self._own('|' + cmds.createNode('transform', name=':RGBMoCapPreview#', skipSelect=True))
                self._build(source, plan)
            except Exception:
                self._delete()
                raise
            finally:
                if om.MGlobal.getActiveSelectionList() != selection:
                    om.MGlobal.setActiveSelectionList(selection)

    @property
    def group(self):
        """Full, current DAG path; None if the preview is closed or no longer in the scene."""
        if self._root is not None and self._root.isValid():
            return om.MFnDagNode(self._root.object()).fullPathName()
        return None

    def _own(self, node):
        obj = _object(node) if isinstance(node, _STRINGS) else node
        handle = om.MObjectHandle(obj)
        self._owned.append(handle)
        return handle

    def _external(self, plug, expected):
        """Record only the built-in clock/material edge this preview creates."""
        for other in plug.connectedTo(True, True):
            if other.node() == expected:
                self._allowed.append((plug, other))

    def _connect(self, src, dst, raw_units=False):
        cmds.connectAttr(src, dst)
        dest = om.MSelectionList().add(dst).getPlug(0)
        actual = dest.sourceWithConversion()
        if actual != om.MSelectionList().add(src).getPlug(0):
            # connectAttr can insert a unitConversion, e.g. around a distance
            # plug in a meter-unit scene. It belongs to this new connection.
            fn = om.MFnDependencyNode(actual.node())
            if fn.typeName != 'unitConversion':
                raise RuntimeError(u'无法连接源动作预览：' + dst)
            self._own(actual.node())
            if raw_units:
                cmds.setAttr(fn.absoluteName() + '.conversionFactor', 1.0)

    def _retime(self):
        # These explicit stock DG conversions preserve Maya's internal time ticks.
        # A double addition is affine for the whole timeline, not just an animCurveTT
        # key span (Maya 2020's TT curves clamp past the end, even with linear infinity).
        def create(kind):
            node = ':' + cmds.createNode(kind, name=':RGBMoCapPreviewTime#', skipSelect=True)
            self._own(node)
            return node

        before = create('timeToUnitConversion')
        add = create('addDoubleLinear')
        after = create('unitToTimeConversion')
        for node in (before, after):
            cmds.setAttr(node + '.conversionFactor', 1.0)
        self._connect(_CLOCK, before + '.input')
        self._external(om.MFnDependencyNode(_object(before)).findPlug('input', False), _object(':time1'))
        self._connect(before + '.output', add + '.input1', raw_units=True)
        self._connect(add + '.output', after + '.input', raw_units=True)
        self._offset_node = om.MObjectHandle(_object(add))
        self._offset = 0.0
        return after + '.output'

    def _build(self, source, plan):
        output = self._retime()
        frame = source['reference_frame']
        clones, curves = {}, {}
        for raw, kind, compounds, scalars, drivers in plan:
            parent = clones.get(raw.rpartition('|')[0], self.group)
            name = raw.rsplit(':', 1)[-1]
            clone = parent + '|' + cmds.createNode(kind, name=':' + name, parent=parent,
                                                   skipSelect=True).rsplit('|', 1)[-1]
            self._own(clone)
            clones[raw] = clone
            if kind == 'joint':
                cmds.setAttr(clone + '.drawStyle', 2)
                # createNode can connect inverseScale depending on Maya's joint
                # parenting behavior. Replicate only the source's actual inputs.
                dest = clone + '.inverseScale'
                upstream = cmds.connectionInfo(dest, sourceFromDestination=True)
                if upstream:
                    cmds.disconnectAttr(upstream, dest)
            for attr, _ in compounds:
                value = cmds.getAttr(raw + '.' + attr, time=frame)[0]
                cmds.setAttr(clone + '.' + attr, *value, type='double3')
            for attr in scalars:
                cmds.setAttr(clone + '.' + attr, cmds.getAttr(raw + '.' + attr, time=frame))
            matrix = '.offsetParentMatrix'
            if cmds.objExists(raw + matrix):
                cmds.setAttr(clone + matrix, *cmds.getAttr(raw + matrix, time=frame), type='matrix')
            for attr, (is_curve, driver, channel) in sorted(drivers.items()):
                if is_curve:
                    if driver not in curves:
                        dup = ':' + cmds.duplicate(driver, name=':RGBMoCapPreviewCurve#')[0]
                        self._own(dup)
                        self._connect(output, dup + '.input')
                        curves[driver] = dup
                    duplicate = curves[driver]
                else:
                    duplicate = clones[driver]
                self._connect(duplicate + '.' + channel, clone + '.' + attr)

        joints = dict((key, clones[raw]) for key, raw in source['nodes'].items())
        local = dict((key, om.MMatrix(cmds.getAttr(raw + '.worldMatrix[0]', time=frame)).inverse())
                     for key, raw in source['nodes'].items())
        for name, joint, axis, bearing, rings, color in _body(source):
            self._mesh(joints[joint], local[joint], name, axis, bearing, rings, color)

    def _mesh(self, parent, local, name, axis, bearing, rings, tone):
        # A capped tube in the reference world pose, transformed to its own joint.
        across = axis ^ bearing
        if across.length() < 1e-6:
            fallback = min((om.MVector(1, 0, 0), om.MVector(0, 1, 0), om.MVector(0, 0, 1)),
                           key=lambda basis: abs(axis * basis))
            across = axis ^ fallback
        across = across.normal()
        profile = across ^ axis
        points, faces = [], []
        sides = 8
        for center, width, depth in rings:
            for n in range(sides):
                angle = (n + 0.5) * 2 * math.pi / sides
                point = center + across * (width * math.cos(angle)) + profile * (depth * math.sin(angle))
                points.append(om.MPoint(point) * local)
        faces.append(list(range(sides)))
        for ring in range(len(rings) - 1):
            start = sides * ring
            for n in range(sides):
                a, b = start + n, start + (n + 1) % sides
                faces.append((a, a + sides, b + sides, b))
        faces.append(list(reversed(range(len(points) - sides, len(points)))))
        mesh = om.MFnMesh()
        obj = mesh.create(points, list(map(len, faces)), [i for face in faces for i in face], parent=_object(parent))
        self._own(obj)
        mesh.setName(name + 'Shape')
        shape = mesh.fullPathName()
        cmds.sets(shape, edit=True, forceElement=_SG)
        inst = om.MFnDependencyNode(obj).findPlug('instObjGroups', False).elementByLogicalIndex(0)
        self._external(inst, _object(_SG))
        mesh.setEdgeSmoothings(list(range(mesh.numEdges)), [False] * mesh.numEdges)
        mesh.cleanupEdgeSmoothing()
        # Color is local to the mesh; do not edit the shared default shader.
        cmds.polyColorSet(shape, create=True, colorSet='RGBMoCapSage', representation='RGB')
        cmds.polyColorPerVertex(shape, rgb=tone, colorDisplayOption=True)

    def align(self, offset):
        """Set timelineFrame - sourceFrame in current Maya frames, in constant time."""
        offset = float(offset)
        if math.isnan(offset) or math.isinf(offset):
            raise ValueError(u'无效的源动作预览偏移。')
        if (self.group is None or self._offset_node is None or not self._offset_node.isValid()):
            raise RuntimeError(u'源动作预览已不存在。')
        if self._time_unit != om.MTime.uiUnit() or self._up != cmds.upAxis(q=True, axis=True):
            raise ValueError(u'场景帧率或向上轴已变化。请重新导入源动作。')
        if cmds.getAttr(':time1.enableTimewarp'):
            raise ValueError(u'场景开启了 Time Warp，无法保证源动作预览与烘焙对齐。')
        if offset != self._offset:
            node = om.MFnDependencyNode(self._offset_node.object()).absoluteName()
            ticks = om.MTime(-offset, self._time_unit).asUnits(om.MTime.k6000FPS)
            # addDoubleLinear stores a double as internal cm. Set its raw double
            # consistently even if the user changes scene linear units.
            with _preview_edit():
                cmds.setAttr(node + '.input2', om.MDistance.internalToUI(ticks))
            self._offset = offset

    def close(self):
        """Remove only this preview; refuse if a user attached anything external."""
        with _preview_edit(full_names=True):
            self._delete()

    def _delete(self):
        live = [handle for handle in self._owned if handle.isValid()]
        owners = {}
        for handle in live:
            owners.setdefault(handle.hashCode(), []).append(handle.object())

        def owned(obj):
            return any(obj == item for item in owners.get(om.MObjectHandle(obj).hashCode(), ()))

        def refuse(label):
            raise RuntimeError(u'预览已连接到其他场景节点，未删除：' + label)

        roots, dg = [], []
        for handle in live:
            obj = handle.object()
            fn = om.MFnDependencyNode(obj)
            if obj.hasFn(om.MFn.kDagNode):
                dag = om.MFnDagNode(obj)
                if dag.isInstanced(True) or any(not owned(dag.child(i)) for i in range(dag.childCount())):
                    refuse(dag.fullPathName())
                parent = dag.parent(0)
                if self._root is not None and self._root.isValid() and obj == self._root.object():
                    if not parent.hasFn(om.MFn.kWorld):
                        refuse(dag.fullPathName())
                    roots.append(dag.fullPathName())
                elif not owned(parent):
                    refuse(dag.fullPathName())
            else:
                dg.append(fn.absoluteName())
            for plug in fn.getConnections():
                for other in plug.connectedTo(True, True):
                    if not owned(other.node()) and not any(plug == a and other == b for a, b in self._allowed):
                        refuse(plug.name())
        if live:
            cmds.delete(roots + dg)
        self._owned, self._allowed = [], []
        self._root = self._offset_node = None


def _body(source):
    """Faceted rigid body volumes fitted to the source's T-pose in internal cm."""
    p = source['pos']
    up = om.MVector(0, 1, 0) if source['up'] == 'y' else om.MVector(0, 0, 1)
    front = om.MVector(source['heading'][8], source['heading'][9], source['heading'][10])
    hips, chest, head = (p[n] for n in ('Hips', 'Chest', 'Head'))
    sides = ('Left', 'Right')
    floor = min(p.get(s + 'ToeBase', p[s + 'Foot']) * up for s in sides)
    h = (head * up - floor) / .91
    if h <= 1e-5 or math.isnan(h) or math.isinf(h):
        raise ValueError(u'无法根据源骨架参考姿势确定人偶身高。')
    sage, dark = (.50, .61, .56), (.39, .49, .46)
    pieces = []

    def tube(name, joint, start, end, rings, tone=sage, bearing=front):
        delta = end - start
        if delta.length() < h * 1e-5:
            raise ValueError(u'源骨架参考姿势有重合关节：' + joint)
        pieces.append((name, joint, delta.normal(), bearing,
                       [(start + t * delta, width * h, depth * h) for t, width, depth in rings], tone))

    shoulders = (p['LeftArm'] + p['RightArm']) * .5
    waist = p.get('Spine1', hips + .30 * (chest - hips))
    neck = p.get('Neck2', chest + .56 * (head - chest))
    tube('Pelvis', 'Hips', hips - up * (.046 * h), waist + up * (.011 * h),
         ((0, .071, .044), (.32, .095, .059), (.68, .090, .057), (1, .062, .044)), dark)
    tube('Abdomen', 'Spine1' if 'Spine1' in p else 'Hips', waist - up * (.008 * h), chest,
         ((0, .063, .045), (.45, .069, .050), (1, .091, .054)))
    tube('Chest', 'Chest', chest - up * (.025 * h), shoulders + up * (.028 * h),
         ((0, .082, .049), (.48, .110, .063), (.76, .120, .054), (1, .098, .040)))
    tube('Neck', 'Neck2' if 'Neck2' in p else 'Chest', neck - up * (.012 * h), head + up * (.012 * h),
         ((0, .031, .031), (1, .026, .026)), dark)
    head_rings = ((0, .026, .030), (.20, .039, .042), (.56, .047, .047), (.83, .040, .041), (1, .027, .028))
    tube('Head', 'Head', head - up * (.014 * h * HEAD_SCALE), head + up * (.096 * h * HEAD_SCALE),
         tuple((t, width * HEAD_SCALE, depth * HEAD_SCALE) for t, width, depth in head_rings))

    for side in sides:
        arm, elbow, wrist, hip, knee, ankle = [p[side + n] for n in ('Arm', 'ForeArm', 'Hand', 'Leg', 'Shin', 'Foot')]
        tube(side + 'UpperArm', side + 'Arm', arm, elbow,
             ((-.17, .027, .029), (.01, .039, .039), (.29, .036, .036), (.86, .024, .025), (1.08, .021, .022)))
        tube(side + 'Forearm', side + 'ForeArm', elbow, wrist,
             ((-.07, .022, .024), (.20, .028, .029), (.52, .023, .025), (1.08, .014, .016)))
        hand = wrist + (wrist - elbow).normal() * (.092 * h)
        tube(side + 'Hand', side + 'Hand', wrist, hand,
             ((-.08, .017, .015), (.20, .026, .017), (.63, .024, .014), (1, .015, .009)), dark)
        tube(side + 'Thigh', side + 'Leg', hip, knee,
             ((-.08, .046, .050), (.16, .052, .056), (.63, .040, .044), (1.05, .026, .027)))
        tube(side + 'Calf', side + 'Shin', knee, ankle,
             ((-.07, .025, .028), (.23, .037, .042), (.49, .031, .032), (1.04, .019, .020)))
        toe = p.get(side + 'ToeBase', ankle + .085 * h * front - .030 * h * up)
        bearing = toe - ankle
        bearing = (bearing - up * (bearing * up)).normal()
        if bearing.length() < 1e-6:
            bearing = front
        heel = ankle - .024 * h * bearing
        heel += up * ((toe - heel) * up + .009 * h)
        ball = toe + up * (.006 * h)
        tube(side + 'Foot', side + 'Foot', heel, ball,
             ((0, .020, .018), (.23, .027, .033), (.51, .025, .027), (1.04, .032, .016)), dark, up)
        tube(side + 'Toe', side + ('ToeBase' if side + 'ToeBase' in p else 'Foot'),
             ball, ball + bearing * (.033 * h), ((-.10, .031, .016), (.56, .030, .014), (1, .024, .010)), dark, up)
    return pieces
