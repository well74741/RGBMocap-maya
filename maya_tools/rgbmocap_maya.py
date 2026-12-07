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


def _load_sibling(name):
    path = os.path.join(os.path.dirname(_path(__file__)), name + '.py')
    scope = {'__file__': path, '__name__': name}
    with open(path, 'rb') as stream:
        eval(compile(stream.read(), name + '.py', 'exec'), scope)
    return scope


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
    path = _path(__file__).replace('\\', '/')
    command = "p = {0!r}\ns = {{'__file__': p, '__name__': 'rgbmocap_maya'}}\nwith open(p, 'rb') as f:\n    eval(compile(f.read(), p, 'exec'), s)\ns['show']()".format(path)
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
    # All Maya callbacks and imports run on the GUI main thread. The receiver
    # only advertises availability and reads JSON; arrival never edits a scene.
    previous = getattr(cmds, '_rgbmocap_connect_panel', None)
    if previous:
        previous['cleanup']()
    dock = WINDOW + 'Dock'
    if cmds.dockControl(dock, exists=True):
        cmds.deleteUI(dock)
    if cmds.window(WINDOW, exists=True):
        cmds.deleteUI(WINDOW, window=True)
    window = cmds.window(WINDOW, title=u'RGBMoCap | 导入与 AS 重定向', widthHeight=(660, 720))
    cmds.scrollLayout(childResizable=True)
    column = cmds.columnLayout(adjustableColumn=True, rowSpacing=7)
    cmds.text(label=u'Maya Connect：接收动作 → 选目标 → 裁剪 → 写入当前层。不会自动保存。', align='left')
    cmds.button(label=u'添加／更新工具架快捷入口', command=install_shelf)
    receive_status = cmds.text(label=u'本机接收器尚未启动。', align='left')
    cmds.text(label=u'收到的动作（不会自动导入或应用）', align='left')
    inbox = cmds.textScrollList(numberOfRows=3, allowMultiSelection=False, height=64)
    cmds.button(label=u'导入选中收到的动作', command=lambda *_: receive_selected())
    cmds.separator(style='in')
    file_field = cmds.textFieldButtonGrp(label='FBX', buttonLabel=u'浏览…', adjustableColumn=2)
    reference_flag = cmds.checkBox(label=u'源 FBX 含动作前置 T 姿势参考帧（Connect 自动保证）', value=False)
    report_field = cmds.scrollField(editable=False, wordWrap=True, height=85, text=u'请选择本地 FBX，或等待 RGBMoCap 发送。')
    state = dict(report=None, source=None, engine=None, targets=[], jobs=[], busy=False,
                 receiver=None, timer=None, alive=True, callbacks=[], last_jobs=None)
    # References are scene-local and tied to UUIDs, not a rig filename. They are
    # discarded on scene new/open and validated again immediately before baking.
    profiles = getattr(cmds, '_rgbmocap_target_profiles', None)
    if profiles is None:
        profiles = {}
        cmds._rgbmocap_target_profiles = profiles

    def engine():
        if state['engine'] is None:
            state['engine'] = _retarget_engine()
        return state['engine']

    def output(message):
        cmds.scrollField(report_field, e=True, text=message)

    def active_target():
        index = cmds.optionMenu(target_menu, q=True, select=True) - 1
        if not state['targets'] or not 0 <= index < len(state['targets']):
            raise ValueError(u'请先选择目标绑定角色。')
        row = state['targets'][index]
        engine()['_unchanged']({row['anchor']: row['uuid']})
        return row

    def profile_description(profile):
        origin = (u'控制器归零基准（未实际归零）' if profile['reference'] == 'zero' else
                  u'当前姿势 · 第 {0:g} 帧'.format(profile['calibration_frame']))
        return u'{0}-pose · {1}（上臂下垂：左 {2:.0f}° / 右 {3:.0f}°）'.format(
            profile['pose_kind'], origin, *profile['arm_drops'])

    def refresh_target_status(*_args):
        try:
            row = active_target()
            profile = profiles.get(row['key'])
            if profile and profile.get('reference'):
                engine()['_unchanged'](profile['guid'])
                summary = profile_description(profile)
            else:
                summary = u'首次应用会读取控制器归零基准，不会真正归零角色'
            message = u'目标：' + _text(row['label']) + u'\n' + summary
        except Exception as exc:
            message = _text(exc)
        cmds.text(target_status, e=True, label=message)

    def refresh_targets(*_args):
        selected = None
        try:
            selected = active_target()['key']
        except ValueError:
            pass
        state['targets'] = engine()['target_candidates']()
        for item in cmds.optionMenu(target_menu, q=True, itemListLong=True) or []:
            cmds.deleteUI(item)
        if not state['targets']:
            cmds.menuItem(parent=target_menu, label=u'没有检测到完整 AS FK 绑定')
        for row in state['targets']:
            cmds.menuItem(parent=target_menu, label=row['label'])
        if selected:
            for i, row in enumerate(state['targets']):
                if row['key'] == selected:
                    cmds.optionMenu(target_menu, e=True, select=i + 1)
                    break
        refresh_target_status()

    def use_selection(*_args):
        try:
            selection = cmds.ls(selection=True, long=True) or []
            refresh_targets()
            row = engine()['candidate_for_selection'](selection, state['targets'])
            index = next(i for i, item in enumerate(state['targets']) if item['key'] == row['key'])
            cmds.optionMenu(target_menu, e=True, select=index + 1)
            refresh_target_status()
        except Exception as exc:
            output(u'无法选择目标：' + _text(exc))

    def browse(*_args):
        paths = cmds.fileDialog2(fileMode=1, fileFilter='FBX (*.fbx)', caption=u'选取源动作 FBX') or []
        if paths:
            cmds.textFieldButtonGrp(file_field, e=True, text=paths[0])

    def update_duration(*_args):
        first = cmds.floatFieldGrp(trim_first, q=True, value1=True)
        last = cmds.floatFieldGrp(trim_last, q=True, value1=True)
        start = cmds.floatFieldGrp(bake_start, q=True, value1=True)
        fps = state['report']['scene_fps'] if state['report'] else 0
        if fps and first <= last:
            label = u'保留 {0:g}–{1:g}（含端点），时长 {2:.3f} 秒；目标 {3:g}–{4:g} 帧。速度不变。'.format(
                first, last, (last-first)/fps, start, start+last-first)
        else:
            label = u'导入并确认参考帧后设置源入点、出点；此操作裁剪动作，不拉伸时间。'
        cmds.text(duration_label, e=True, label=label)

    def analyze_source(*_args):
        state['source'] = None
        if state['report'] is None or not cmds.checkBox(reference_flag, q=True, value=True):
            return
        try:
            state['source'] = engine()['rgbmocap_source_pose'](state['report'])
            first, last = state['source']['frames']
            cmds.floatFieldGrp(trim_first, e=True, value1=first)
            cmds.floatFieldGrp(trim_last, e=True, value1=last)
            update_duration()
            output(_source_text(state['report']) + u'\n参考帧已识别；下面设置动作入点和出点。')
        except Exception as exc:
            output(u'参考帧检查失败：' + _text(exc))

    def perform_import(*_args):
        state['report'] = None
        state['source'] = None
        cmds.checkBox(reference_flag, e=True, value=False)
        state['busy'] = True
        try:
            state['report'] = import_fbx(cmds.textFieldButtonGrp(file_field, q=True, text=True))
            first, last = state['report']['frame_range'] or (0, 0)
            cmds.floatFieldGrp(trim_first, e=True, value1=first)
            cmds.floatFieldGrp(trim_last, e=True, value1=last)
            output(_source_text(state['report']))
            update_duration()
        except Exception as exc:
            output(u'导入失败：' + _text(exc))
        finally:
            state['busy'] = False

    def receive_selected():
        indexes = cmds.textScrollList(inbox, q=True, selectIndexedItem=True) or []
        if not indexes:
            output(u'请先在收到的动作列表中选择一项。')
            return
        try:
            job = state['jobs'][indexes[0] - 1]
            # Validate the addressed manifest again when the user imports it.
            current = state['queue']['pending'](state['receiver'].id)
            job = next(row for row in current if row['id'] == job['id'])
            cmds.textFieldButtonGrp(file_field, e=True, text=job['fbx_path'])
            perform_import()
            if state['report']:
                cmds.checkBox(reference_flag, e=True, value=True)
                analyze_source()
                state['queue']['acknowledge'](state['receiver'].id, job['id'])
                poll()
        except Exception as exc:
            output(u'接收失败：' + _text(exc))

    def target_profile(row, recalibrate=False, reference='zero'):
        profile = profiles.get(row['key'])
        if recalibrate or not profile or not profile.get('reference'):
            try:
                profile = engine()['target_pose']([row['anchor']], reference=reference)
            except ValueError as exc:
                if reference == 'zero':
                    raise ValueError(u'不能安全推算归零姿态。请切到角色的站立 A/T-pose，再点「使用当前姿势（备用）」。\n' + _text(exc))
                raise
            profiles[row['key']] = profile
            refresh_target_status()
        else:
            engine()['_unchanged'](profile['guid'])
        return profile

    def record_target(reference='zero'):
        try:
            profile = target_profile(active_target(), recalibrate=True, reference=reference)
            output(u'已校准：' + profile_description(profile) + u'。未移动角色或写入关键帧。')
        except Exception as exc:
            output(u'未能校准目标（已有校准不变）：' + _text(exc))

    def trim_at_current(field):
        cmds.floatFieldGrp(field, e=True, value1=cmds.currentTime(q=True))
        update_duration()

    def preview_trim(*_args):
        try:
            source = require_source()
            cmds.playbackOptions(minTime=source['frames'][0], maxTime=source['frames'][1])
            cmds.currentTime(source['frames'][0])
        except Exception as exc:
            output(u'无法预览裁剪：' + _text(exc))

    def require_source():
        if state['source'] is None:
            raise ValueError(u'请先导入源动作，并勾选、检查前置 T 姿势参考帧。')
        return engine()['trimmed_source'](state['source'],
            cmds.floatFieldGrp(trim_first, q=True, value1=True),
            cmds.floatFieldGrp(trim_last, q=True, value1=True))

    edit_modes = (
        ('insert', u'插入', u'仅向后移动当前层这些通道在起始帧及其后的关键帧；不移动其他通道。'),
        ('overwrite', u'覆盖', u'仅清除当前层这些通道在目标帧段内的关键帧。保留范围外关键帧。'),
        ('replace', u'全部替换', u'删除当前层这些通道的所有旧关键帧，含片段之外。其他通道、角色和层不动。'),
    )

    def perform_bake(*_args):
        if state['busy']:
            return
        try:
            row = active_target()
            source = require_source()
            profile = target_profile(row)
            start = cmds.floatFieldGrp(bake_start, q=True, value1=True)
            root_motion = cmds.checkBox(root_flag, q=True, value=True)
            mode, label, impact = edit_modes[cmds.optionMenu(mode_field, q=True, select=True) - 1]
            plan = engine()['describe_application'](source, profile, start, mode)
            first, last = source['frames']
            message = u'目标：{0}\n校准：{1}\n绑定模式：{2}\n源动作：{3:g}–{4:g}\n目标范围：{5:g}–{6:g}\n当前动画层：{7}\n写入：{8}\n{9}\n可撤销；不会保存场景。'.format(
                row['label'], profile_description(profile), plan['modes'], first, last, start, start+last-first,
                plan['layer_label'], label, impact)
            yes, no = (u'确认替换关键帧' if mode == 'replace' else u'应用到当前层'), u'取消'
            if cmds.confirmDialog(title=u'RGBMoCap 重定向确认', message=message, button=[yes, no],
                                  defaultButton=no, cancelButton=no, dismissString=no) != yes:
                return
            state['busy'] = True
            result = engine()['bake'](source, profile, start, root_motion, edit_mode=mode, target_layer=plan['layer'])
            output(u'已{0}到 '.format(label) + u'{layer_label}：{controls} 个控制器，{start:g}–{end:g} 帧。可用 Maya 撤销。'.format(**result) +
                   (u'\n部分轴被锁定，仅写入可用轴。' if result['partial'] else ''))
        except Exception as exc:
            output(u'重定向失败：' + _text(exc))
        finally:
            state['busy'] = False

    cmds.textFieldButtonGrp(file_field, e=True, buttonCommand=browse)
    cmds.checkBox(reference_flag, e=True, changeCommand=analyze_source)
    cmds.button(label=u'导入本地源 FBX', height=28, command=perform_import)
    cmds.separator(style='in')
    target_menu = cmds.optionMenu(label=u'目标绑定', changeCommand=refresh_target_status)
    cmds.rowLayout(numberOfColumns=2, adjustableColumn=2)
    cmds.button(label=u'刷新场景角色', command=refresh_targets)
    cmds.button(label=u'使用当前选中控制器所属角色', command=use_selection)
    cmds.setParent(column)
    target_status = cmds.text(label=u'尚未选择目标。', align='left')
    cmds.text(label=u'默认自动读取归零基准（A/T-pose），不归零角色。\n按目标起始帧的四肢 FK/IK 写入；不切换开关。躯干需为 FK。',
              align='left', wordWrap=True)
    cmds.rowLayout(numberOfColumns=2, adjustableColumn=2)
    cmds.button(label=u'重算归零基准', command=lambda *_: record_target('zero'))
    cmds.button(label=u'使用当前姿势（备用）', command=lambda *_: record_target('current'))
    cmds.setParent(column)
    cmds.separator(style='in')
    trim_first = cmds.floatFieldGrp(label=u'源动作入点', numberOfFields=1, precision=3, value1=0, changeCommand=update_duration)
    trim_last = cmds.floatFieldGrp(label=u'源动作出点', numberOfFields=1, precision=3, value1=0, changeCommand=update_duration)
    cmds.rowLayout(numberOfColumns=3, adjustableColumn=3)
    cmds.button(label=u'当前帧设为入点', command=lambda *_: trim_at_current(trim_first))
    cmds.button(label=u'当前帧设为出点', command=lambda *_: trim_at_current(trim_last))
    cmds.button(label=u'预览裁剪帧段', command=preview_trim)
    cmds.setParent(column)
    bake_start = cmds.floatFieldGrp(label=u'目标起始帧', numberOfFields=1, precision=3,
                                  value1=cmds.currentTime(q=True), changeCommand=update_duration)
    duration_label = cmds.text(label='', align='left', wordWrap=True)
    root_flag = cmds.checkBox(label=u'转移整体位移到 RootX_M（裁剪后的首帧为位移零点）', value=True)
    mode_field = cmds.optionMenu(label=u'当前动画层写入方式')
    for _, label, _ in edit_modes:
        cmds.menuItem(parent=mode_field, label=label)
    cmds.optionMenu(mode_field, edit=True, select=2)
    cmds.button(label=u'应用到当前动画层…', height=32, command=perform_bake)
    # dockControl reparents layouts; their old full UI paths then become stale.
    # Maya-generated leaf names are globally unique and survive the reparent.
    (file_field, reference_flag, report_field, receive_status, inbox, target_menu,
     target_status, trim_first, trim_last, bake_start, duration_label, root_flag, mode_field) = [
        control.rsplit('|', 1)[-1] for control in (
            file_field, reference_flag, report_field, receive_status, inbox, target_menu,
            target_status, trim_first, trim_last, bake_start, duration_label, root_flag, mode_field)]

    def poll():
        if not state['alive'] or state['busy'] or state['receiver'] is None:
            return
        try:
            scene = cmds.file(q=True, sceneName=True) or u'未保存场景'
            state['receiver'].heartbeat(scene=scene)
            jobs = state['queue']['pending'](state['receiver'].id)
            marker = tuple((job['id'], job['label']) for job in jobs)
            if marker != state['last_jobs']:
                state['jobs'] = jobs
                cmds.textScrollList(inbox, e=True, removeAll=True)
                for job in jobs:
                    cmds.textScrollList(inbox, e=True, append=_text(job['label']) + u' · ' + job['id'][:8])
                state['last_jobs'] = marker
            cmds.text(receive_status, e=True, label=u'已连接本机 RGBMoCap · 接收器 ' + state['receiver'].id[:8] + u' · 等待发送')
        except Exception as exc:
            cmds.text(receive_status, e=True, label=u'接收器错误：' + _text(exc))

    def scene_changed(*_args):
        profiles.clear()
        state['report'] = None
        state['source'] = None
        cmds.checkBox(reference_flag, e=True, value=False)
        refresh_targets()
        update_duration()

    def cleanup(*_args):
        if not state['alive']:
            return
        state['alive'] = False
        if state['timer'] is not None:
            state['timer'].stop()
            state['timer'].deleteLater()
        if state['receiver'] is not None:
            state['receiver'].close()
        for callback in state['callbacks']:
            if cmds.scriptJob(exists=callback):
                cmds.scriptJob(kill=callback, force=True)
        state['callbacks'] = []

    state['cleanup'] = cleanup
    state['ui'] = dict(inbox=inbox, target=target_menu, reference=reference_flag, first=trim_first,
                       last=trim_last, start=bake_start, target_status=target_status, report=report_field)
    state['actions'] = dict(refresh_targets=refresh_targets, use_selection=use_selection,
                            record_target=record_target, receive_selected=receive_selected,
                            analyze_source=analyze_source, update_duration=update_duration,
                            require_source=require_source, poll=poll)
    cmds._rgbmocap_connect_panel = state
    refresh_targets()
    update_duration()
    cmds.window(window, e=True, closeCommand=cleanup)
    if not cmds.about(batch=True):
        try:
            try:
                from PySide2 import QtCore
            except ImportError:
                from PySide6 import QtCore
            queue = _load_sibling('connect_queue')
            state['queue'] = queue
            state['receiver'] = queue['Receiver'](u'Maya ' + cmds.about(version=True) + u' · PID ' + str(os.getpid()),
                scene=cmds.file(q=True, sceneName=True) or u'未保存场景')
            state['timer'] = QtCore.QTimer()
            state['timer'].setInterval(3000)
            state['timer'].timeout.connect(poll)
            state['timer'].start()
            poll()
        except Exception as exc:
            cmds.text(receive_status, e=True, label=u'接收器未启用，本地 FBX 仍可使用：' + _text(exc))
        for event in ('NewSceneOpened', 'SceneOpened'):
            state['callbacks'].append(cmds.scriptJob(event=[event, scene_changed], protected=True))
        cmds.dockControl(dock, label=u'RGBMoCap Maya Connect', area='right', allowedArea=['left', 'right'],
                         content=window, width=660, closeCommand=cleanup)
        state['callbacks'].append(cmds.scriptJob(uiDeleted=[dock, cleanup], runOnce=True))
    else:
        cmds.showWindow(window)
    return window


def onMayaDroppedPythonFile(*_args):
    return show()
