# -*- coding: utf-8 -*-
"""Offline RGBMoCap FBX import for Maya 2020 (Python 2.7) and newer Maya."""
from __future__ import division

from contextlib import contextmanager
import math
import os
import re
import sys

from maya import cmds, mel
from maya.api import OpenMaya as om

try:
    text_type = unicode
except NameError:
    text_type = str

WINDOW = 'rgbMocapOfflineImport'
NAMESPACE = 'rgbmocap'
PLAYBACK_FLAGS = ('minTime', 'maxTime', 'animationStartTime', 'animationEndTime')


def _text(value):
    if isinstance(value, bytes):
        return value.decode(sys.getfilesystemencoding() or 'utf-8', 'replace')
    return text_type(value)


def _path(value):
    if isinstance(value, bytes):
        value = value.decode(sys.getfilesystemencoding() or 'utf-8')
    return os.path.abspath(os.path.expanduser(value))


def _fbx_path(value):
    if not value or not value.strip():
        raise ValueError(u'请先选择 FBX 文件。')
    path = _path(value)
    if os.path.splitext(path)[1].lower() != '.fbx' or not os.path.isfile(path):
        raise ValueError(u'请选择存在的 .fbx 文件。')
    return path.replace('\\', '/')


def _next_namespace(prefix=NAMESPACE):
    if not re.match(r'^[A-Za-z_][A-Za-z0-9_]*\Z', prefix):
        raise ValueError('Invalid source namespace prefix')
    index = 1
    while True:
        name = prefix if index == 1 else '%s_%03d' % (prefix, index)
        if not cmds.namespace(exists=':' + name):
            return name
        index += 1


@contextmanager
def _fbx_settings(include_animation=True):
    if not cmds.pluginInfo('fbxmaya', q=True, loaded=True):
        cmds.loadPlugin('fbxmaya', quiet=True)
    mel.eval('FBXPushSettings;')
    try:
        # Add mode never uses matching names to update existing scene animation.
        mel.eval('FBXImportMode -v add;')
        mel.eval('FBXImportSetMayaFrameRate -v false;')
        mel.eval('FBXImportFillTimeline -v false;')
        mel.eval('FBXProperty "Import|IncludeGrp|Animation" -v %s;' % ('true' if include_animation else 'false'))
        mel.eval('FBXImportCameras -v false;')
        mel.eval('FBXImportLights -v false;')
        mel.eval('FBXImportConstraints -v false;')
        yield
    finally:
        mel.eval('FBXPopSettings;')


def _playback_range():
    # Maya 2020's Python command wrapper expects ASCII byte-string keywords.
    return {str(flag): cmds.playbackOptions(q=True, **{str(flag): True}) for flag in PLAYBACK_FLAGS}


def _restore_scene_view(time_unit, playback, frame, selection):
    if cmds.currentUnit(q=True, time=True) != time_unit:
        cmds.currentUnit(time=time_unit)
    if _playback_range() != playback:
        cmds.playbackOptions(**playback)
    if cmds.currentTime(q=True) != frame:
        cmds.currentTime(frame)
    if (cmds.ls(sl=True, long=True) or []) != selection:
        if selection:
            cmds.select(selection, replace=True, noExpand=True)
        else:
            cmds.select(clear=True)


def _in_namespace(node, namespace):
    leaf = node.rsplit('|', 1)[-1].lstrip(':')
    return leaf.startswith(namespace + ':')


def _has_joint_parent(joint, joints):
    parent = joint.rpartition('|')[0]
    while parent:
        if parent in joints:
            return True
        parent = parent.rpartition('|')[0]
    return False


def _source_transforms(imported, namespace):
    # Include joints and any parent transform carrying root motion.
    return sorted({node for node in (cmds.ls(imported, transforms=True, long=True) or [])
                   if _in_namespace(node, namespace)}) if imported else []


def _inspect_source(path, namespace, imported):
    transforms = _source_transforms(imported, namespace)
    if not transforms:
        raise RuntimeError(u'FBX 没有导入可用的变换节点。')
    joints = sorted(cmds.ls(transforms, exactType='joint', long=True) or [])
    joint_set = set(joints)
    roots = [joint for joint in joints if not _has_joint_parent(joint, joint_set)]
    key_times = cmds.keyframe(transforms, query=True, timeChange=True) or []
    frame_range = (min(key_times), max(key_times)) if key_times else None
    scene_fps = 1.0 / om.MTime(1.0, om.MTime.uiUnit()).asUnits(om.MTime.kSeconds)
    warnings = []
    if not joints:
        warnings.append(u'没有检测到骨骼，不能作为人体重定向输入。')
    if not frame_range or frame_range[0] == frame_range[1]:
        warnings.append(u'没有检测到跨帧的变换动画。请检查 FBX 是否导出了动作。')
    if len(roots) > 1:
        warnings.append(u'检测到多个骨架根，后续重定向需要选定源骨架。')
    return dict(path=path, namespace=namespace, joints=joints, joint_roots=roots,
                frame_range=frame_range, scene_fps=scene_fps,
                scene_up=cmds.upAxis(q=True, axis=True),
                scene_linear_unit=cmds.currentUnit(q=True, linear=True), warnings=warnings)


def _normalize_source_forward(report, imported):
    """Rotate only this import, about the scene's vertical axis at world origin."""
    report['forward_yaw_degrees'] = None
    try:
        source = _retarget_engine()['rgbmocap_source_pose'](report)
        y_up = report['scene_up'] == 'y'
        up = om.MVector(0, 1, 0) if y_up else om.MVector(0, 0, 1)
        target = om.MVector(0, 0, 1) if y_up else om.MVector(0, -1, 0)
        # The third row of the T-reference heading matrix is signed forward.
        heading = source['heading']
        forward = om.MVector(heading[8], heading[9], heading[10])
        yaw = math.atan2((forward ^ target) * up, forward * target)
        if math.isnan(yaw):
            raise ValueError(u'源参考帧的朝向无效。')
        if abs(yaw) < 1e-6:
            report['forward_yaw_degrees'] = 0.0
            return None

        namespace = report['namespace']
        transforms = _source_transforms(imported, namespace)
        roots = {node for node in transforms if node.count('|') == 1}
        if not roots or any('|' + node.split('|', 2)[1] not in roots for node in transforms):
            raise ValueError(u'源变换不完全位于本次导入的独立层级内。')
        owned = set(cmds.ls(imported, long=True) or [])
        for root in roots:
            descendants = cmds.listRelatives(root, allDescendents=True, fullPath=True) or []
            if any(node not in owned or not _in_namespace(node, namespace) for node in descendants):
                raise ValueError(u'不旋转包含本次 FBX 之外节点的层级。')
        for node in transforms:
            dag = om.MSelectionList().add(node).getDagPath(0)
            inherits = node + '.inheritsTransform'
            if (om.MFnDagNode(dag).isInstanced(True) or not cmds.getAttr(inherits) or
                    cmds.connectionInfo(inherits, isDestination=True)):
                raise ValueError(u'源变换包含实例或无法持续继承父级变换的节点。')
    except ValueError as exc:
        report['warnings'].append(u'未统一源朝向：' + _text(exc))
        return None

    # Relative parenting under an identity transform leaves original channels,
    # pivots and joint orientation alone. Do not wire new joint inverse scales.
    group = cmds.createNode('transform', name=':' + namespace + ':Forward#', skipSelect=True)
    wrapper = '|' + group.rsplit('|', 1)[-1].lstrip(':')
    cmds.parent(sorted(roots), wrapper, relative=True, noInvScale=True)
    children = set(cmds.listRelatives(wrapper, children=True, fullPath=True) or [])
    if children != {wrapper + root for root in roots}:
        raise RuntimeError(u'无法完整归组本次 FBX 的源层级。')
    attr = '.rotateY' if y_up else '.rotateZ'
    cmds.setAttr(wrapper + attr, om.MAngle(yaw, om.MAngle.kRadians).asUnits(om.MAngle.uiUnit()))
    # Only top paths changed; all joints are below the world roots just parented.
    for key in ('joints', 'joint_roots'):
        report[key] = [wrapper + node for node in report[key]]
    report['forward_yaw_degrees'] = math.degrees(yaw)
    return wrapper


def import_fbx(path, namespace_prefix=NAMESPACE, include_animation=True, hide_source=False,
               canonical_forward=False):
    """Import into a new root namespace and return a source clip report.

    Opt in to aligning a verified prepended RGBMoCap T-reference to Y-up +Z
    (Z-up -Y). The static yaw affects the whole source, not its keys or Maya's
    scene axes. Unsupported sources keep their imported heading with a warning.
    When used as a viewport preview's data source, hide only the FBX's newly
    imported top-level transforms. The scene is not saved. Call in Maya's main thread.
    """
    path = _fbx_path(path)
    namespace = _next_namespace(namespace_prefix)
    absolute = ':' + namespace
    time_unit = cmds.currentUnit(q=True, time=True)
    playback = _playback_range()
    frame = cmds.currentTime(q=True)
    previous_ns = cmds.namespaceInfo(currentNamespace=True, absoluteName=True)
    relative = cmds.namespace(q=True, relativeNames=True)
    created = False
    try:
        if relative:
            cmds.namespace(relativeNames=False)
        if previous_ns != ':':
            cmds.namespace(set=':')
        selection = cmds.ls(sl=True, long=True) or []
        try:
            with _fbx_settings(include_animation):
                cmds.namespace(add=namespace, parent=':')
                created = True
                imported = cmds.file(path, i=True, type='FBX', namespace=absolute,
                                     mergeNamespacesOnClash=True, returnNewNodes=True,
                                     executeScriptNodes=False)
            report = _inspect_source(path, namespace, imported)
            wrapper = _normalize_source_forward(report, imported) if canonical_forward else None
            if hide_source:
                if wrapper:
                    roots = [wrapper]
                else:
                    transforms = set(_source_transforms(imported, namespace))
                    roots = sorted(node for node in transforms if node.rpartition('|')[0] not in transforms)
                for node in roots:
                    # lodVisibility is independent of FBX visibility curves
                    # and leaves scale, joint radius and animation untouched.
                    cmds.setAttr(node + '.lodVisibility', False)
            return report
        except Exception as exc:
            # In Maya 2020 the FBX plug-in's node creation does not reliably undo.
            # Clean up only the new namespace reserved for this failed import.
            if created and cmds.namespace(exists=absolute):
                try:
                    cmds.namespace(set=':')
                    cmds.namespace(removeNamespace=absolute, deleteNamespaceContent=True)
                except Exception as cleanup:
                    raise RuntimeError(u'{0}\n未能清理本次导入的 {1}：{2}'.format(
                        _text(exc), absolute, _text(cleanup)))
            raise
        finally:
            _restore_scene_view(time_unit, playback, frame, selection)
    finally:
        try:
            if cmds.namespaceInfo(currentNamespace=True, absoluteName=True) != previous_ns:
                cmds.namespace(set=previous_ns)
        finally:
            if relative:
                cmds.namespace(relativeNames=True)


def _source_text(report):
    span = report['frame_range']
    lines = [u'已导入：' + _text(report['path']), u'命名空间：:' + report['namespace'],
             u'Maya 场景：{0:g} fps / {1} 向上 / {2}'.format(
                 report['scene_fps'], report['scene_up'].upper(), report['scene_linear_unit']),
             u'源轨关键帧（按场景帧率）：' + (u'{0:g} 至 {1:g}'.format(*span) if span else u'无'),
             u'骨骼：{0} 根（共 {1} 个骨架根）'.format(len(report['joints']), len(report['joint_roots']))]
    lines.extend(u'  ' + _text(j) for j in report['joint_roots'])
    if report.get('forward_yaw_degrees') is not None:
        lines.append(u'源参考姿势朝前：' + (u'+Z' if report['scene_up'] == 'y' else u'−Y'))
    lines.extend(u'注意：' + warning for warning in report['warnings'])
    lines.append(u'未向目标角色写入关键帧。Maya 2020 的 FBX 导入不能可靠撤销，请在测试场景试用。')
    return u'\n'.join(lines)


def _retarget_engine():
    project = os.path.dirname(_path(__file__))
    path = os.path.join(project, 'as_fk_retarget.py')
    scope = {'__file__': path, '__name__': 'rgbmocap_fk_engine'}
    with open(path, 'rb') as stream:
        eval(compile(stream.read(), 'as_fk_retarget.py', 'exec'), scope)
    return scope


def _load_sibling(name):
    path = os.path.join(os.path.dirname(_path(__file__)), name + '.py')
    scope = {'__file__': path, '__name__': name}
    with open(path, 'rb') as stream:
        eval(compile(stream.read(), name + '.py', 'exec'), scope)
    return scope


def _shelf_command(path):
    normalized = _path(path).replace('\\', '/')
    # Keep the Unicode filesystem path for open(), but a short ASCII compile
    # label for Maya 2020 / Python 2, which rejects Unicode path components.
    return ("p = {0!r}\ns = {{'__file__': p, '__name__': 'rgbmocap_maya'}}\n"
            "with open(p, 'rb') as f:\n    eval(compile(f.read(), 'rgbmocap_maya.py', 'exec', 0, True), s)\n"
            "s['show']()").format(normalized)


def install_shelf(*_args):
    """Explicitly add/update our own Shelf button; never change userSetup.py."""
    choice = cmds.confirmDialog(title=u'安装 RGBMoCap 工具架入口',
        message=u'在当前工具架添加一个从仓库重读脚本的按钮？不修改启动脚本。',
        button=[u'添加按钮', u'取消'], defaultButton=u'取消', cancelButton=u'取消', dismissString=u'取消')
    if choice != u'添加按钮':
        return
    top = mel.eval('$rgbShelf = $gShelfTopLevel')
    shelf = cmds.tabLayout(top, q=True, selectTab=True)
    if not shelf:
        raise RuntimeError(u'请先选择一个 Maya 工具架标签。')
    tag = 'RGBMoCapConnectLauncher'
    command = _shelf_command(__file__)
    buttons = [node for node in (cmds.shelfLayout(shelf, q=True, childArray=True) or [])
               if cmds.objectTypeUI(node) == 'shelfButton' and cmds.shelfButton(node, q=True, docTag=True) == tag]
    if buttons:
        cmds.shelfButton(buttons[0], e=True, command=command, sourceType='python')
    else:
        cmds.shelfButton(parent=shelf, label='RGBMoCap', annotation=u'RGBMoCap Maya Connect',
                         image='pythonFamily.png', imageOverlayLabel='MoCap', docTag=tag,
                         command=command, sourceType='python')
    cmds.inViewMessage(amg=u'RGBMoCap 入口已添加到当前工具架。', pos='topCenter', fade=True)


def show():
    if cmds.about(batch=True):
        raise RuntimeError(u'请在 Maya 图形界面中打开 Connect。mayapy 仅用于测试导入和烘焙 API。')
    # Close only our retired cmds panel when a Shelf reload upgrades the UI.
    previous = getattr(cmds, '_rgbmocap_connect_panel', None)
    if previous:
        previous['cleanup']()
        cmds._rgbmocap_connect_panel = None
    legacy_dock = WINDOW + 'Dock'
    if cmds.dockControl(legacy_dock, exists=True):
        cmds.deleteUI(legacy_dock)
    if cmds.window(WINDOW, exists=True):
        cmds.deleteUI(WINDOW, window=True)
    return _load_sibling('connect_panel')['open_panel'](globals())


def onMayaDroppedPythonFile(*_args):
    return show()
