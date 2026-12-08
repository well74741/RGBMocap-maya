# -*- coding: utf-8 -*-
"""Maya data adapters for the shared CPU preview. No model or preview nodes."""
from maya import cmds
from maya.api import OpenMaya as om


class _WorldPoint(object):
    def __init__(self, dag):
        self.dag = dag
        node = dag.node()
        self.handle = om.MObjectHandle(node)
        self.plug = om.MFnDependencyNode(node).findPlug('worldMatrix', False).elementByLogicalIndex(dag.instanceNumber())

    def point(self, context=None):
        if not self.handle.isValid() or not self.handle.isAlive():
            raise ValueError(u'预览骨架已经移除或替换。请重新导入动作或刷新角色。')
        data = self.plug.asMObject(context) if context is not None else self.plug.asMObject()
        matrix = om.MFnMatrixData(data).matrix()
        return om.MVector(matrix[12], matrix[13], matrix[14])


class SourcePreview(object):
    """Sample imported animation at an alternate DG time, not Maya's playhead."""
    def __init__(self, source, engine):
        self._schema = engine['_helper']('rig_schema')
        self._points = {name: _WorldPoint(engine['_dag'](node)) for name, node in source['nodes'].items()}
        self._front = source['heading'].inverse()
        self._unit = om.MTime.uiUnit()

    def pose(self, frame):
        if self._unit != om.MTime.uiUnit():
            raise ValueError(u'Maya 帧率已改变。请重新导入源动作再预览。')
        context = om.MDGContext(om.MTime(float(frame), self._unit))
        # The heading frame's second axis is Maya's up (including Z-up scenes).
        return self._schema['y_up_points']({name: sample.point(context) * self._front for name, sample in self._points.items()})


class TargetPreview(object):
    """Read the mapped deformation joints in one chosen AS rig, with FK fallback."""
    def __init__(self, row, engine):
        self._engine = engine
        self._schema = engine['_helper']('rig_schema')
        ns, root = row['namespace'], row['root']
        engine['_unchanged']({row['anchor']: row['uuid']})
        joints = cmds.listRelatives(root, allDescendents=True, fullPath=True, type='joint') or []
        transforms = cmds.listRelatives(root, allDescendents=True, fullPath=True, type='transform') or []
        joint_index = engine['_by_leaf'](joints, ns)
        control_index = engine['_by_leaf'](transforms, ns)
        nodes = {}
        used_fk = False
        for name, control, _ in self._schema['CORE']:
            candidates = joint_index.get(self._schema['AS_DEFORM'][name], [])
            if len(candidates) != 1:
                candidates = control_index.get(control, [])
                used_fk = used_fk or len(candidates) == 1
            if len(candidates) == 1:
                nodes[name] = candidates[0]
        if not {'Hips', 'LeftArm', 'RightArm'}.issubset(nodes):
            raise ValueError(u'无法在目标中定位预览骨架。')
        self.label = u'目标姿态 · 含 FK 控制器参照' if used_fk else u'目标姿态 · 当前场景'
        self._points = {name: _WorldPoint(engine['_dag'](node)) for name, node in nodes.items()}
        self._frame_nodes = list(nodes.values())
        self._up = cmds.upAxis(q=True, axis=True)
        initial = self._positions()
        try:
            self._front = engine['_heading'](initial['LeftArm'], initial['RightArm'], engine['_up']()).inverse()
        except ValueError:
            self._front = None

    def _positions(self):
        return {name: sample.point() for name, sample in self._points.items()}

    def pose(self):
        if cmds.upAxis(q=True, axis=True) != self._up:
            raise ValueError(u'Maya 向上轴已改变。请刷新目标。')
        points = self._positions()
        if self._front is not None:
            return self._schema['y_up_points']({name: value * self._front for name, value in points.items()})
        return self._schema['y_up_points'](points, self._up)

    def focus_in_maya(self):
        """Frame existing target nodes only in a visible default perspective view."""
        for sample in self._points.values():
            sample.point()  # Refuse stale nodes from closed/replaced rigs.
        visible = cmds.getPanel(visiblePanels=True) or []
        focused = cmds.getPanel(withFocus=True)
        for panel in [focused] + [name for name in visible if name != focused]:
            if not panel or panel not in visible or cmds.getPanel(typeOf=panel) != 'modelPanel':
                continue
            camera = cmds.modelPanel(panel, q=True, camera=True)
            if camera not in ('persp', '|persp', 'perspShape', '|persp|perspShape'):
                continue
            previous = cmds.ls(sl=True, long=True) or []
            try:
                cmds.select(self._frame_nodes, replace=True, noExpand=True)
                cmds.viewFit(camera, animate=False)
            finally:
                if previous:
                    cmds.select(previous, replace=True, noExpand=True)
                else:
                    cmds.select(clear=True)
            return
        raise ValueError(u'请先切到 Maya 的默认透视视图。不会调整你的镜头相机。')
