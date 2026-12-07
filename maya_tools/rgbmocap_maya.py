# -*- coding: utf-8 -*-
"""Offline RGBMoCap FBX import for Maya 2020 (Python 2.7) and newer Maya."""
from __future__ import division

from contextlib import contextmanager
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
    return {flag: cmds.playbackOptions(q=True, **{flag: True}) for flag in PLAYBACK_FLAGS}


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


def _inspect_source(path, namespace, imported):
    # Transforms include joints and any parent transform carrying root motion.
    transforms = sorted(node for node in (cmds.ls(imported, transforms=True, long=True) or [])
                        if _in_namespace(node, namespace)) if imported else []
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


def import_fbx(path, namespace_prefix=NAMESPACE, include_animation=True):
    """Import into a new root namespace and return a source clip report.

    The active scene is not saved. Existing characters are not keyed or used as
    import targets. Call in Maya's main thread.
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
            return _inspect_source(path, namespace, imported)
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


def show():
    if cmds.window(WINDOW, exists=True):
        cmds.deleteUI(WINDOW, window=True)
    window = cmds.window(WINDOW, title=u'RGBMoCap | 导入与 AS 重定向', widthHeight=(660, 500))
    cmds.columnLayout(adjustableColumn=True, rowSpacing=8)
    cmds.text(label=u'先导入源 FBX；可选烘焙到 AdvancedSkeleton 的独立动画层。不会自动保存。', align='left')
    file_field = cmds.textFieldButtonGrp(label='FBX', buttonLabel=u'浏览…', adjustableColumn=2)
    report_field = cmds.scrollField(editable=False, wordWrap=True, height=170,
                                   text=u'请选择 RGBMoCap 导出的带动画 FBX。')
    state = dict(report=None, target=None, engine=None)

    def engine():
        if state['engine'] is None:
            state['engine'] = _retarget_engine()
        return state['engine']

    def browse(*_args):
        paths = cmds.fileDialog2(fileMode=1, fileFilter='FBX (*.fbx)', caption=u'选取源动作 FBX') or []
        if paths:
            cmds.textFieldButtonGrp(file_field, e=True, text=paths[0])

    def perform_import(*_args):
        state['report'] = None
        cmds.checkBox(reference_flag, e=True, value=False)
        try:
            state['report'] = import_fbx(cmds.textFieldButtonGrp(file_field, q=True, text=True))
            text = _source_text(state['report'])
        except Exception as exc:
            text = u'导入失败：' + _text(exc)
        cmds.scrollField(report_field, e=True, text=text)

    def record_target(*_args):
        state['target'] = None
        try:
            selection = cmds.ls(selection=True, long=True) or []
            state['target'] = engine()['target_pose'](selection)
            message = u'已记录目标 FK T 姿势：' + _text(state['target']['label'])
        except Exception as exc:
            message = u'未能记录目标：' + _text(exc)
        cmds.text(target_status, e=True, label=message)

    def perform_bake(*_args):
        if not state['report'] or state['target'] is None or not cmds.checkBox(reference_flag, q=True, value=True):
            cmds.warning(u'请先导入源动作、确认 T 姿势参考帧，并记录目标角色的 FK T 姿势。')
            return
        try:
            source = engine()['rgbmocap_source_pose'](state['report'])
            start = cmds.floatFieldGrp(bake_start, q=True, value1=True)
            root_motion = cmds.checkBox(root_flag, q=True, value=True)
            yes, no = u'烘焙到新层', u'取消'
            caption = u'目标：{0}\n参考帧 {1:g} 不写入；动作从目标第 {2:g} 帧开始。只写 FK 控制器，不保存场景。'.format(
                state['target']['label'], source['reference_frame'], start)
            if cmds.confirmDialog(title=u'RGBMoCap 重定向', message=caption, button=[yes, no],
                                  defaultButton=no, cancelButton=no, dismissString=no) != yes:
                return
            result = engine()['bake'](source, state['target'], start, root_motion, layer_name='RGBMoCap_AS')
            text = u'已烘焙到 {layer}：{controls} 个控制器，{start:g}–{end:g} 帧。关闭该层可查看原动画。'.format(**result)
            if result['partial']:
                text += u'\n存在锁定或被驱动的轴，仅写入了可用轴。'
        except Exception as exc:
            text = u'重定向失败：' + _text(exc)
        cmds.scrollField(report_field, e=True, text=text)

    cmds.textFieldButtonGrp(file_field, e=True, buttonCommand=browse)
    cmds.button(label=u'导入源动作', height=32, command=perform_import)
    cmds.separator(style='in')
    cmds.text(label=u'重定向到 AS：将四肢和躯干切到 FK，摆成 T 姿势，只选一个目标控制器。', align='left')
    reference_flag = cmds.checkBox(label=u'源 FBX 已在动作之前导出 T 姿势参考帧', value=False)
    cmds.button(label=u'记录所选角色的 FK T 姿势', command=record_target)
    target_status = cmds.text(label=u'尚未记录目标角色。', align='left')
    bake_start = cmds.floatFieldGrp(label=u'目标起始帧', numberOfFields=1, value1=cmds.currentTime(q=True))
    root_flag = cmds.checkBox(label=u'转移整体位移到 RootX_M', value=True)
    cmds.button(label=u'烘焙到新动画层…', height=32, command=perform_bake)
    cmds.showWindow(window)
    return window


def onMayaDroppedPythonFile(*_args):
    return show()
