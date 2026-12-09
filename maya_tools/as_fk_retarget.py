# -*- coding: utf-8 -*-
"""RGBMoCap/SOMA -> AdvancedSkeleton FK utilities, for Maya Python 2.7+."""
from __future__ import division

import math
import os
from uuid import uuid4

from maya import cmds
from maya.api import OpenMaya as om

ROT = ('rotateX', 'rotateY', 'rotateZ')
POS = ('translateX', 'translateY', 'translateZ')
_HELPERS = {}


def _helper(name):
    if name not in _HELPERS:
        path = os.path.join(os.path.dirname(__file__), name + '.py')
        env = {'__file__': path, '__name__': name}
        with open(path, 'rb') as stream:
            # Maya 2020's Python 2 cannot compile with a non-ASCII filename.
            eval(compile(stream.read(), name + '.py', 'exec'), env)
        _HELPERS[name] = env
    return _HELPERS[name]


_SCHEMA = _helper('rig_schema')
CORE = _SCHEMA['CORE']
SWITCHES = _SCHEMA['SWITCHES']


def _native77_parents():
    # GEM-X drops the SOMA-X Root before Generic export; match the remaining
    # SOMA77 topology, including joints that will never be previewed or baked.
    parents = {'Hips': None}

    def add_chain(parent, names):
        for name in names:
            parents[name] = parent
            parent = name

    add_chain('Hips', ('Spine1', 'Spine2', 'Chest', 'Neck1', 'Neck2', 'Head'))
    parents.update(HeadEnd='Head', Jaw='Head', LeftEye='Head', RightEye='Head')
    for side in ('Left', 'Right'):
        add_chain('Chest', (side + stem for stem in ('Shoulder', 'Arm', 'ForeArm', 'Hand')))
        add_chain('Hips', (side + stem for stem in ('Leg', 'Shin', 'Foot', 'ToeBase', 'ToeEnd')))
        for digit in ('Thumb', 'Index', 'Middle', 'Ring', 'Pinky'):
            stem = side + 'Hand' + digit
            count = 3 if digit == 'Thumb' else 4
            add_chain(side + 'Hand', [stem + str(i) for i in range(1, count + 1)] + [stem + 'End'])
    return parents


_NATIVE77 = _native77_parents()
# Both the direct writer and the compatibility pass may add display-only tips.
_NATIVE_TIPS = {name + '_end': name for name in set(_NATIVE77) - set(_NATIVE77.values())}
_NATIVE_SIGNATURE_ERROR = u'不是受支持的 RGBMoCap 单人通用身体 FBX（SMPL 或 GEM-X SOMA Native77）。'
_NATIVE_REFERENCE_ERROR = u'无法验证 GEM-X 前置 T 姿势。请选通用 / Blender、Maya 兼容模式、T-pose，并开启「在动作前添加 T 姿势」。'


def _leaf(node):
    return node.rsplit('|', 1)[-1].lstrip(':')


def _by_leaf(nodes, namespace=None):
    result = {}
    for node in nodes:
        ns, _, leaf = _leaf(node).rpartition(':')
        if namespace is None or ns == namespace:
            result.setdefault(leaf, []).append(node)
    return result


def _one(index, name, required=True):
    found = index.get(name, [])
    if len(found) > 1 or (required and not found):
        raise ValueError(u'找不到唯一的节点：' + name)
    return found[0] if found else None


def _dag(node):
    sel = om.MSelectionList()
    sel.add(node)
    return sel.getDagPath(0)


def _axes(matrix):
    # Keep reflection (mirrored FK offsets) instead of forcing a quaternion.
    rows = [om.MVector(*(matrix[i * 4 + j] for j in range(3))) for i in range(3)]
    if min(row.length() for row in rows) < 1e-8:
        raise ValueError(u'遇到零缩放，不能重定向。')
    rows = [row.normal() for row in rows]
    if max(abs(rows[i] * rows[j]) for i, j in ((0, 1), (0, 2), (1, 2))) > 0.002:
        raise ValueError(u'遇到剪切或非均匀缩放造成的斜轴，不能安全重定向。')
    return _matrix(rows)


def _matrix(rows):
    return om.MMatrix([v for row in rows for v in (row.x, row.y, row.z, 0.0)] + [0, 0, 0, 1])


def _position(dag):
    matrix = dag.inclusiveMatrix()
    return om.MVector(matrix[12], matrix[13], matrix[14])


def _pivot(dag):
    return om.MVector(om.MFnTransform(dag).rotatePivot(om.MSpace.kWorld))


def _up():
    return om.MVector(0, 1, 0) if cmds.upAxis(q=True, axis=True) == 'y' else om.MVector(0, 0, 1)


def _heading(left, right, up):
    side = left - right
    side -= up * (side * up)
    if side.length() < 1e-5:
        raise ValueError(u'无法根据左右肩确定角色朝向。')
    side = side.normal()
    return _matrix((side, up, (side ^ up).normal()))


def _guid(node):
    return (cmds.ls(node, uuid=True) or [None])[0]


def _unchanged(identities):
    if not all(cmds.objExists(node) and _guid(node) == uid for node, uid in identities.items()):
        raise ValueError(u'场景节点已改变。请重新导入源动作或记录目标中立姿势。')


def _positions_and_axes(nodes, pivot=False):
    dags = {name: _dag(node) for name, node in nodes.items()}
    return ({name: (_pivot(dag) if pivot else _position(dag)) for name, dag in dags.items()},
            {name: _axes(dag.inclusiveMatrix()) for name, dag in dags.items()})


def _pose_is_neutral(pos, left, right, up):
    for arm, fore, hand in (left, right):
        upper, lower = pos[fore] - pos[arm], pos[hand] - pos[fore]
        if (min(upper.length(), lower.length()) < 1e-5 or
                abs(upper.normal() * up) > 0.38 or upper.normal() * lower.normal() < 0.82):
            return False
    return True


def source_pose(report, import_fbx):
    """Read matching source/rest FBX, remove only the temporary neutral copy."""
    path = os.path.splitext(report['path'])[0] + '.rest.fbx'
    if not os.path.isfile(path):
        raise ValueError(u'这份 FBX 没有配套的 .rest.fbx。请用新版面板重新转换原始 SOMA BVH。')
    if not report['frame_range'] or report['frame_range'][0] >= report['frame_range'][1]:
        raise ValueError(u'源 FBX 没有可重定向的动作帧。')
    index = _by_leaf(report['joints'])
    source = {name: _one(index, name, required) for name, _, required in CORE}
    source = {name: node for name, node in source.items() if node}
    if len(report['joint_roots']) != 1:
        raise ValueError(u'请使用单一 SOMA 骨架。')
    neutral = import_fbx(path, namespace_prefix='kimodoNeutralTmp', include_animation=False)
    try:
        rest_idx = _by_leaf(neutral['joints'])
        rest = {name: _one(rest_idx, name) for name in source}
        if set(rest_idx) != set(index):
            raise ValueError(u'源动作和中立姿势的骨骼列表不匹配。')
        pos, axes = _positions_and_axes(rest)
    finally:
        cmds.namespace(removeNamespace=':' + neutral['namespace'], deleteNamespaceContent=True)
    up = _up()
    arms = [('LeftArm', 'LeftForeArm', 'LeftHand'), ('RightArm', 'RightForeArm', 'RightHand')]
    if not _pose_is_neutral(pos, arms[0], arms[1], up):
        raise ValueError(u'源动作的中立姿势不是近似 T 姿势。请从 Kimodo 勾选 Standard T-pose 重新下载 BVH。')
    return dict(nodes=source, guid={node: _guid(node) for node in source.values()},
                pos=pos, axes=axes, heading=_heading(pos['LeftArm'], pos['RightArm'], up),
                frames=report['frame_range'], fps=report['scene_fps'], up=cmds.upAxis(q=True, axis=True))


def _native77_body(report, index):
    """Require the full Generic SOMA skeleton, but expose only canonical body roles."""
    leaves = set(index)
    native_names = set(_NATIVE77)
    if (not native_names <= leaves or leaves - native_names - set(_NATIVE_TIPS) or
            any(len(nodes) != 1 for nodes in index.values())):
        raise ValueError(_NATIVE_SIGNATURE_ERROR)
    nodes = {name: paths[0] for name, paths in index.items()}
    parents = _NATIVE77.copy()
    parents.update(_NATIVE_TIPS)
    namespace = report['namespace']
    for name, path in nodes.items():
        parent = parents[name]
        if (_leaf(path).rpartition(':')[0] != namespace or
                (parent and path.rpartition('|')[0] != nodes[parent])):
            raise ValueError(_NATIVE_SIGNATURE_ERROR)
    hips = nodes['Hips']
    if hips != report['joint_roots'][0]:
        raise ValueError(_NATIVE_SIGNATURE_ERROR)
    # Generic exports contain the armature and its joints. Maya 2020 can
    # render the armature Null as a locator. Our static forward wrapper may
    # also be present above them when Connect analyzes the imported report.
    allowed = set(nodes.values())
    branch = hips
    while branch.rpartition('|')[0]:
        parent = branch.rpartition('|')[0]
        if _leaf(parent).rpartition(':')[0] != namespace or cmds.nodeType(parent) != 'transform':
            raise ValueError(_NATIVE_SIGNATURE_ERROR)
        if branch == hips:
            allowed.update(cmds.listRelatives(parent, shapes=True, type='locator', fullPath=True) or [])
        allowed.add(parent)
        branch = parent
    imported = set(cmds.ls(':' + namespace + ':*', dagObjects=True, long=True) or [])
    if imported != allowed or set(cmds.listRelatives(branch, allDescendents=True, fullPath=True) or []) != allowed - {branch}:
        raise ValueError(_NATIVE_SIGNATURE_ERROR)
    return {name: nodes[name] for name, _, _ in CORE}


def _key_times(node, attributes):
    return sorted(set(cmds.keyframe(node, q=True, attribute=attributes, timeChange=True) or []))


def _native77_reference_times(report, source, times):
    """Check the 30-fps Generic take in the scene's (possibly fractional) frames."""
    first, last = report['frame_range']
    step = report['scene_fps'] / 30.
    if (abs(times[-1] - last) > 1e-4 or
            any(abs(t - (first + i*step)) > 1e-4 for i, t in enumerate(times)) or
            _key_times(source['Hips'], POS) != times or
            any(_key_times(source[n], ROT) != times for n in source if n != 'Hips')):
        raise ValueError(_NATIVE_REFERENCE_ERROR)


def _native77_t_pose(pos, up, heading, arms):
    # Horizontal is not enough: reject forward-reaching and inward-folded
    # arms and a tilted/crouched reference. Work in the detected side axis so
    # both pre-normalization and post-wrapper captures use the same check.
    side = om.MVector(heading[0], heading[1], heading[2])
    torso = pos['Chest'] - pos['Hips']
    if torso.length() < 1e-5 or torso.normal() * up < 0.90:
        return False
    for (arm, fore, hand), sign in zip(arms, (1., -1.)):
        # rest_pose='t' makes each upper arm horizontal in the writer.
        if abs((pos[fore] - pos[arm]).normal() * up) > 0.10:
            return False
        for a, b in ((arm, fore), (fore, hand)):
            if (pos[b] - pos[a]).normal() * side * sign < 0.88:
                return False
        stem = 'Left' if sign > 0. else 'Right'
        for a, b in (('Leg', 'Shin'), ('Shin', 'Foot')):
            bone = pos[stem+a] - pos[stem+b]
            if bone.length() < 1e-5 or bone.normal() * up < 0.85:
                return False
    return True


def rgbmocap_source_pose(report):
    """Capture the caller-declared prepended T-pose of a Generic RGBMoCap source FBX."""
    if len(report['joint_roots']) != 1 or not report['frame_range']:
        raise ValueError(u'请选择单人 RGBMoCap 源骨架 FBX，并包含动画。')
    index = _by_leaf(report['joints'])
    native = 'Neck1' in index and ('LeftShin' in index or 'RightShin' in index)
    # Reports contain absolute DAG paths, even if the caller has enabled
    # relative namespace lookup for a target. Leave legacy SMPL lookup alone.
    relative = native and cmds.namespace(q=True, relativeNames=True)
    if relative:
        cmds.namespace(relativeNames=False)
    try:
        return _rgbmocap_source_pose(report, index, native)
    finally:
        if relative:
            cmds.namespace(relativeNames=True)


def _rgbmocap_source_pose(report, index, native):
    if native:
        source = _native77_body(report, index)
    elif 'LeftUpLeg' in index and 'RightUpLeg' in index:
        names = _SCHEMA['SMPL_SOURCE']
        source = {name: _one(index, names.get(name, name), required) for name, _, required in CORE}
        source = {name: node for name, node in source.items() if node}
    else:
        raise ValueError(_NATIVE_SIGNATURE_ERROR)
    if source['Hips'] != report['joint_roots'][0]:
        raise ValueError(u'源骨架需要以 Hips 为根。')
    first, last = report['frame_range']
    times = _key_times(source['Hips'], ROT)
    if len(times) < 2 or abs(times[0] - first) > 1e-4 or times[1] - first <= 1e-4:
        raise ValueError(u'无法识别参考帧与动作的分界。请导出通用 FBX，并开启「在动作前添加 T 姿势」。')
    if native:
        _native77_reference_times(report, source, times)
    old_time = cmds.currentTime(q=True)
    try:
        cmds.currentTime(first, edit=True)
        pos, axes = _positions_and_axes(source)
        if native:
            # The writer prepends the bind pose at the first motion frame's
            # pelvis position. The compatibility pass doesn't retain a flag
            # proving prepending, so combine this check with the declaration.
            cmds.currentTime(times[1], edit=True)
            if (_position(_dag(source['Hips'])) - pos['Hips']).length() > 0.02:  # internal cm
                raise ValueError(_NATIVE_REFERENCE_ERROR)
    finally:
        cmds.currentTime(old_time, edit=True)
    up = _up()
    arms = [('LeftArm', 'LeftForeArm', 'LeftHand'), ('RightArm', 'RightForeArm', 'RightHand')]
    if not _pose_is_neutral(pos, arms[0], arms[1], up):
        raise ValueError(_NATIVE_REFERENCE_ERROR if native else
                         u'源 FBX 首帧不是近似 T 姿势。请重新导出并开启「在动作前添加 T 姿势」。')
    heading = _heading(pos['LeftArm'], pos['RightArm'], up)
    if native and not _native77_t_pose(pos, up, heading, arms):
        raise ValueError(_NATIVE_REFERENCE_ERROR)
    return dict(nodes=source, guid={node: _guid(node) for node in source.values()}, pos=pos, axes=axes,
                heading=heading, frames=(times[1], last), fps=report['scene_fps'],
                up=report['scene_up'], reference_frame=first)


def target_candidates():
    """Find AS rigs by full DAG subtree, not namespace alone (read-only)."""
    transforms = cmds.ls(type='transform', long=True) or []
    required = set(name for _, name, required in CORE if required)
    rows = []
    for anchor in transforms:
        ns, _, name = _leaf(anchor).rpartition(':')
        if name != 'FKRoot_M':
            continue
        parent = anchor.rpartition('|')[0]
        best = None
        while parent:
            subtree = [node for node in transforms if node == parent or node.startswith(parent + '|')]
            index = _by_leaf(subtree, ns)
            if len(index.get('FKRoot_M', [])) > 1:
                break
            if all(len(index.get(name, [])) == 1 for name in required):
                # Take the largest unique rig subtree so mode switches and
                # RootX siblings are included. Stop before a second same-ns rig.
                if any(len(index.get(name, [])) > 1 for _, name, _ in CORE):
                    break
                identity = _guid(anchor)
                best = dict(key=(identity, anchor), uuid=identity, root=parent, anchor=anchor, namespace=ns,
                            label=(ns or u'无命名空间') + u' · ' + parent)
            parent = parent.rpartition('|')[0]
        if best:
            rows.append(best)
    return sorted(rows, key=lambda row: row['label'])


def candidate_for_selection(selection, candidates=None):
    if len(selection) != 1:
        raise ValueError(u'请只选目标角色的一个控制器，或在目标列表里选择。')
    paths = cmds.ls(selection[0], long=True) or []
    if len(paths) != 1 or cmds.nodeType(paths[0]) != 'transform':
        raise ValueError(u'所选控制器不唯一或不是变换节点。')
    picked = paths[0]
    ns = _leaf(picked).rpartition(':')[0]
    rows = target_candidates() if candidates is None else candidates
    matches = [row for row in rows if row['namespace'] == ns and
               (picked == row['root'] or picked.startswith(row['root'] + '|') or
                row['root'].startswith(picked + '|'))]
    if len(matches) != 1:
        raise ValueError(u'无法唯一确定目标角色。请选角色内部的 FK 控制器，不要选多个绑定的公共组。')
    return matches[0]


def _arm_segments(positions, names):
    shoulder, elbow, wrist = (positions[name] for name in names)
    upper, fore = elbow - shoulder, wrist - elbow
    if min(upper.length(), fore.length()) < 1e-5:
        raise ValueError(u'肩肘腕控制器的位置重合，无法校准手臂。')
    return upper.normal(), fore.normal()


def _target_reference_kind(positions, heading, up):
    """Recognize a neutral, outward A/T stance from FK pivots, not Euler axes."""
    torso = positions['FKChest_M'] - positions['FKRoot_M']
    if torso.length() < 1e-5 or torso.normal() * up < 0.85:
        raise ValueError(u'目标未处于站立中立姿势。请切到角色本身的 FK A-pose 或 T-pose 所在帧。')
    to_local = heading.inverse()
    arms, drops = [], []
    for side, sign in (('_L', 1), ('_R', -1)):
        upper, fore = _arm_segments(positions, tuple('FK' + name + side for name in ('Shoulder', 'Elbow', 'Wrist')))
        u, f = upper * to_local, fore * to_local
        # +X outward on both sides after mirroring for comparison. Reject arms
        # at the sides, overhead, folded inward, or reaching far forward.
        u, f = om.MVector(u.x * sign, u.y, u.z), om.MVector(f.x * sign, f.y, f.z)
        if (u.x < 0.28 or f.x < 0.15 or u.y > 0.38 or f.y > 0.50 or
                abs(u.z) > 0.45 or abs(f.z) > 0.60 or u * f < 0.65):
            raise ValueError(u'当前双臂不像中立 A/T-pose。请切到站立参考帧，双臂向两侧展开（A-pose 可自然向下）。')
        arms.append((u, f))
        drops.append(math.degrees(math.asin(max(-1.0, min(1.0, -u.y)))))
    if any(left * right < 0.90 for left, right in zip(*arms)):
        raise ValueError(u'当前双臂不够对称，不能作为自动校准参考。请选择站立 A-pose 或 T-pose 所在帧。')
    kind = 'T' if max(abs(value) for value in drops) <= 18.0 else 'A'
    return kind, tuple(drops)


def target_pose(selection, reference='current'):
    """Read the FK controls as a neutral reference, irrespective of limb IK state."""
    if reference not in ('current', 'zero'):
        raise ValueError(u'未知的目标校准来源。')
    candidate = candidate_for_selection(selection)
    ns = candidate['namespace']
    root_path = candidate['root']
    subtree = [node for node in (cmds.ls(type='transform', long=True) or [])
               if node == root_path or node.startswith(root_path + '|')]
    idx = _by_leaf(subtree, ns)
    nodes = {name: _one(idx, name, required) for _, name, required in CORE}
    nodes = {name: node for name, node in nodes.items() if node}
    picked = selection[0]
    picked_name = _leaf(picked).rpartition(':')[2]
    if (picked not in nodes.values() and picked_name not in ('RootX_M', 'Main', 'world_ctrl') and
            not cmds.listRelatives(picked, shapes=True, type='nurbsCurve')):
        raise ValueError(u'选中的节点不像角色控制器。请选 Main 或一个 FK 控制器。')
    modes = {}
    for name in SWITCHES:
        node = _one(idx, name, False)
        if node and cmds.objExists(node + '.FKIKBlend'):
            modes[name[4:]] = node + '.FKIKBlend'
    joints = [node for node in (cmds.ls(type='joint', long=True) or []) if node.startswith(root_path + '|')]
    jindex = _by_leaf(joints, ns)
    handles = [node for node in (cmds.ls(type='ikHandle', long=True) or []) if node.startswith(root_path + '|')]
    hindex = _by_leaf(handles, ns)
    ik = {}
    for side, suffix in (('Left', '_L'), ('Right', '_R')):
        for limb, stems, src_stems in (('Leg', ('Hip','Knee','Ankle','Toes'), ('Leg','Shin','Foot')),
                                      ('Arm', ('Shoulder','Elbow','Wrist'), ('Arm','ForeArm','Hand'))):
            key = limb + suffix
            ik[key] = dict(control=_one(idx, 'IK'+key, False), pole=_one(idx, 'Pole'+key, False),
                           joints=[_one(jindex, 'IKX'+name+suffix, False) for name in stems[:3]],
                           handle=_one(hindex, 'IK'+limb+'Handle'+suffix, False),
                           fk=tuple('FK'+name+suffix for name in stems), src=tuple(side+name for name in src_stems))
    root = _one(idx, 'RootX_M', False)
    if root:
        nodes['RootX_M'] = root
    reference_nodes = dict(nodes)
    reference_nodes.update({key: chain['control'] for key, chain in ik.items() if chain['control']})
    if reference == 'zero':
        pos, matrices = _helper('zero_reference')['capture'](reference_nodes)
        axes = {name: _axes(matrix) for name, matrix in matrices.items()}
    else:
        pos, axes = _positions_and_axes(reference_nodes, pivot=True)
    up = _up()
    heading = _heading(pos['FKShoulder_L'], pos['FKShoulder_R'], up)
    kind, drops = _target_reference_kind(pos, heading, up)
    identifiers = list(reference_nodes.values()) + [plug.split('.')[0] for plug in modes.values()]
    for chain in ik.values():
        identifiers.extend(node for node in chain['joints'] + [chain['pole'], chain['handle']] if node)
    return dict(nodes=nodes, guid={node: _guid(node) for node in identifiers}, ik=ik, modes=modes,
                pos=pos, axes=axes, root=root, switches=[modes[name[4:]] for name in SWITCHES if name[4:] in modes],
                heading=heading, label=candidate['label'], key=candidate['key'], rig_root=root_path,
                pose_kind=kind, arm_drops=drops, reference=reference, calibration_frame=cmds.currentTime(q=True),
                up=cmds.upAxis(q=True, axis=True))


def _mode_at(plug, frame):
    value = cmds.getAttr(plug, time=frame)
    if abs(value) <= 1e-3:
        return 'FK'
    if abs(value - 10.) <= 1e-3:
        return 'IK'
    raise ValueError(u'第 {0:g} 帧的 FK/IK 为混合状态，无法安全烘焙：{1}。'.format(frame, plug))


def _modes_for_span(target, frames):
    start, end = frames[0], frames[-1]
    result = {name[4:]: 'FK' for name in SWITCHES}
    for key, plug in target.get('modes', {}).items():
        mode = _mode_at(plug, start)
        keys = cmds.keyframe(plug, q=True, time=(start, end), timeChange=True) or []
        # Sample the output frames, the switch's keys and midpoints; do not
        # silently overwrite the switch or bake dormant controllers.
        checks = set(frames) | set(keys)
        checks.update((a+b)*.5 for a,b in zip(frames, frames[1:]))
        if any(_mode_at(plug, frame) != mode for frame in sorted(checks)):
            raise ValueError(u'目标范围内有 FK/IK 切换，请在切换处拆段应用：' + plug)
        result[key] = mode
    if result['Spine_M'] != 'FK':
        raise ValueError(u'当前支持四肢 FK/IK，躯干需保持 FK。工具不会修改切换开关。')
    return result


def describe_application(source, target, start, edit_mode):
    if edit_mode not in ('insert', 'overwrite', 'replace'):
        raise ValueError(u'未知的动画写入模式。')
    samples = _span(source, start)
    modes = _modes_for_span(target, [t for _, t in samples])
    layers = _helper('layer_edit')
    layer = layers['current_layer']()
    return dict(layer=layer, layer_label=layers['layer_label'](layer),
                modes=u'双臂 {0}/{1} · 双腿 {2}/{3}（左／右）'.format(
                    modes['Arm_L'], modes['Arm_R'], modes['Leg_L'], modes['Leg_R']))


def _incoming_animation_only(plug):
    for node in cmds.listConnections(plug, s=True, d=False, skipConversionNodes=True) or []:
        kind = cmds.nodeType(node)
        if not kind.startswith(('animCurveT', 'animBlendNode')):
            return False
    return True


def _writable(node, attrs):
    return [attr for attr in attrs if cmds.getAttr(node + '.' + attr, keyable=True)
            and not cmds.getAttr(node + '.' + attr, lock=True)
            and _incoming_animation_only(node + '.' + attr)]


def _parent(dag, _node):
    # The effective parent matrix already includes offsetParentMatrix in
    # Maya 2020+ (and honours inheritsTransform). Do not multiply it twice.
    return dag.exclusiveMatrix()


def _near(e, prev):
    def fix(candidate):
        vals = [x + 2 * math.pi * round((y - x) / (2 * math.pi)) for x, y in zip(candidate, prev)]
        return sum((x-y)**2 for x,y in zip(vals, prev)), vals
    return min(fix(e), fix(e.alternateSolution()))[1]


def _vals(node, dag, desired, prev):
    scale = cmds.getAttr(node + '.scale')[0]
    signs = [1 if s >= 0 else -1 for s in scale]
    refl = _matrix([om.MVector(signs[0], 0, 0), om.MVector(0, signs[1], 0), om.MVector(0, 0, signs[2])])
    rotation = refl * desired * _axes(_parent(dag, node)).inverse()
    if rotation.det3x3() < 0:
        raise ValueError(u'控制器的镜像或父级缩放与记录时不一致：' + node)
    axis = om.MFnTransform(dag).rotateOrientation(om.MSpace.kTransform).asMatrix()
    e = om.MTransformationMatrix(axis.inverse() * rotation).rotation()
    e.reorderIt(cmds.getAttr(node + '.rotateOrder'))
    return _near(e, prev)


def trimmed_source(source, first, last):
    """Trim animation samples without changing its calibration pose or playback speed."""
    lo, hi = source['frames']
    first, last = float(first), float(last)
    if any(math.isnan(value) or math.isinf(value) for value in (first, last)):
        raise ValueError(u'源动作入点和出点必须是有限帧数。')
    if first < lo - 1e-5 or last > hi + 1e-5 or first > last:
        raise ValueError(u'源范围无效。可用动作范围为 {0:g}–{1:g} 帧（不包含 T 姿势）。'.format(lo, hi))
    result = dict(source)
    result['frames'] = (max(first, lo), min(last, hi))
    return result


def _span(source, start):
    first, last = source['frames']
    if any(math.isnan(value) or math.isinf(value) for value in (first, last)) or last < first:
        raise ValueError(u'源动作帧段无效。')
    fps = 1.0 / om.MTime(1.0, om.MTime.uiUnit()).asUnits(om.MTime.kSeconds)
    if abs(fps - source['fps']) > 1e-6 or source['up'] != cmds.upAxis(q=True, axis=True):
        raise ValueError(u'场景帧率或向上轴已变化。请重新导入源动作。')
    if math.isnan(start) or math.isinf(start):
        raise ValueError(u'无效的起始帧。')
    duration = last - first
    count = int(math.ceil(duration - 1e-5))
    if count > 3600:
        raise ValueError(u'第一版最多烘焙 3601 帧，先裁短源动作。')
    offsets = [float(i) for i in range(count)] + [duration]
    return [(first + offset, start + offset) for offset in offsets]


def _root_scale(source, target):
    def length(pos, names):
        a, b, c = [pos[name] for name in names]
        return (b-a).length() + (c-b).length()
    src = sum(length(source['pos'], tuple(side+n for n in ('Leg','Shin','Foot'))) for side in ('Left','Right'))
    dst = sum(length(target['pos'], tuple(n+side for n in ('FKHip','FKKnee','FKAnkle'))) for side in ('_L','_R'))
    if min(src, dst) < 1e-5:
        raise ValueError(u'腿长异常，无法计算根位移比例。')
    return dst/src


def _arm_reference_axes(source, target, alignment):
    """Virtually align each target arm segment to the source reference.

    The old raw reference delta kept A-pose arms lowered by the rest angle even
    when the source lifted them. Swing the captured world axes instead of
    posing the Maya rig. Carry forearm swing to the wrist, without inferring
    twist from a single direction or forcing locked controls to move.
    """
    axes = dict(target['axes'])
    if target.get('pose_kind') not in ('A', 'T'):
        return axes
    for side, suffix in (('Left', '_L'), ('Right', '_R')):
        src_names = tuple(side + name for name in ('Arm', 'ForeArm', 'Hand'))
        dst_names = tuple('FK' + name + suffix for name in ('Shoulder', 'Elbow', 'Wrist'))
        src_upper, src_fore = _arm_segments(source['pos'], src_names)
        dst_upper, dst_fore = _arm_segments(target['pos'], dst_names)
        upper_swing = dst_upper.rotateTo(src_upper * alignment).asMatrix()
        fore_swing = dst_fore.rotateTo(src_fore * alignment).asMatrix()
        for name, swing in zip(dst_names, (upper_swing, fore_swing, fore_swing)):
            axes[name] = axes[name] * swing
    return axes


def _ik_plan(source, target, modes, alignment):
    plan = []
    skipped_fk = set()
    for key, mode in sorted(modes.items()):
        if mode != 'IK':
            continue
        chain = target['ik'][key]
        controller, pole = chain['control'], chain['pole']
        if (not controller or not pole or not chain['handle'] or not all(chain['joints']) or
                any(name not in source['nodes'] for name in chain['src'])):
            raise ValueError(u'找不到标准 AS IK 控制器、极向量、求解链或手柄：' + key)
        if _writable(controller, POS+ROT) != list(POS+ROT) or _writable(pole, POS) != list(POS):
            raise ValueError(u'IK 控制器或极向量所需通道被锁定／约束：' + key)
        offset = target['axes'][key] * (source['axes'][chain['src'][-1]] * alignment).inverse()
        plan.append(dict(key=key, control=controller, ctrl_dag=_dag(controller), pole=pole, pole_dag=_dag(pole),
                         joints=[_dag(node) for node in chain['joints']], handle=_dag(chain['handle']),
                         src=chain['src'], offset=offset))
        skipped_fk.update(chain['fk'])
    return plan, skipped_fk


def _write_position(write, node, dag, frame, desired, pivot=False):
    point = _pivot(dag) if pivot else _position(dag)
    diff = (desired - point) * _parent(dag, node).inverse()
    for attr, value, delta in zip(POS, cmds.getAttr(node+'.translate')[0], diff):
        write(node, attr, frame, value + om.MDistance.internalToUI(delta))
    cmds.dgdirty(node)


def _initialize_ik(plan):
    for chain in plan:
        base, middle, end = (_position(dag) for dag in chain['joints'])
        lengths = (middle-base).length(), (end-middle).length()
        if min(lengths) < 1e-5:
            raise ValueError(u'IK 求解链长度异常：' + chain['key'])
        chain['lengths'] = lengths
        # Store the existing pole direction as a fallback for straight frames.
        chain['bend'] = _pivot(chain['pole_dag']) - middle
        chain['pole_distance'] = max(0.5*sum(lengths), min(chain['bend'].length(), 3.*sum(lengths)))


def _bake_ik(chain, frame, points, angles, alignment, write, prev, to_angle, from_angle):
    a, b, c = (points[name] for name in chain['src'])
    upper, lower = b-a, c-b
    if min(upper.length(), lower.length()) < 1e-5:
        raise ValueError(u'源骨架相邻关节重合，不能定位 IK：' + chain['key'])
    start = _position(chain['joints'][0])
    length1, length2 = chain['lengths']
    middle = start + (upper.normal()*alignment)*length1
    end = middle + (lower.normal()*alignment)*length2
    ab = end - start
    if ab.length() < 1e-5:
        raise ValueError(u'源四肢折叠导致极向量不确定：' + chain['key'])
    axis = ab.normal()
    bend = middle - start - axis * ((middle-start)*axis)
    if bend.length() < 0.015*min(length1, length2):
        bend = chain['bend'] - axis * (chain['bend']*axis)
        if bend.length() < 1e-5:
            basis = min((om.MVector(1,0,0), om.MVector(0,1,0), om.MVector(0,0,1)), key=lambda v: abs(v*axis))
            bend = basis - axis*(basis*axis)
    bend = bend.normal()
    chain['bend'] = bend

    ctrl, dag = chain['control'], chain['ctrl_dag']
    desired = chain['offset'] * angles[chain['src'][-1]] * alignment
    for attr, value in zip(ROT, _vals(ctrl, dag, desired, prev[ctrl])):
        write(ctrl, attr, frame, to_angle(value))
    cmds.dgdirty(ctrl)
    prev[ctrl] = [from_angle(v) for v in cmds.getAttr(ctrl+'.rotate')[0]]
    if not _axes(dag.inclusiveMatrix()).isEquivalent(desired, 0.006):
        raise RuntimeError(u'IK 控制器写入后旋转与预期不符：' + ctrl)
    # Move the control by the handle's positional error. An unreachable
    # solver ankle is not a reliable end-effector translation reference.
    shift = end - _position(chain['handle'])
    _write_position(write, ctrl, dag, frame, _position(dag)+shift)
    _write_position(write, chain['pole'], chain['pole_dag'], frame,
                    middle + bend*chain['pole_distance'], pivot=True)
    residual = (_position(chain['joints'][-1]) - end).length()
    if residual > max(0.15, 0.02*sum(chain['lengths'])):
        raise RuntimeError(u'第 {0:g} 帧 IK 末端误差 {1:.2f} cm：{2}。请检查脚掌滚动、拉伸或 IK 空间。'.format(
            frame, residual, chain['key']))


def bake(source, target, start, root_motion=True, layer_name='Kimodo_AS', edit_mode=None, target_layer=None):
    """Apply one clip to the requested animation layer, with legacy new-layer API."""
    _unchanged(source['guid'])
    _unchanged(target['guid'])
    if source['up'] != target['up'] or not cmds.undoInfo(q=True, state=True):
        raise ValueError(u'请保持场景向上轴不变，并启用 Maya 撤销后再烘焙。')
    editing = edit_mode is not None
    layers = _helper('layer_edit') if editing else None
    if editing and layers['current_layer']() != target_layer:
        raise ValueError(u'当前动画层已改变，请重新确认后应用。')
    samples = _span(source, start)
    end = samples[-1][1]
    modes = _modes_for_span(target, [t for _, t in samples])
    alignment = source['heading'].inverse() * target['heading']
    ik, skipped_fk = _ik_plan(source, target, modes, alignment)
    reference_axes = _arm_reference_axes(source, target, alignment)
    items = []
    missing = []
    for s, name, _required in CORE:
        if name in skipped_fk:
            continue
        node = target['nodes'].get(name)
        if not node or s not in source['nodes']:
            missing.append(name)
            continue
        attrs = _writable(node, ROT)
        if not attrs:
            raise ValueError(u'旋转通道不可写：' + node)
        offset = reference_axes[name] * (source['axes'][s] * alignment).inverse()
        items.append((s, node, _dag(node), attrs, offset))
    # Order by rig semantics (spine before arms, proximal before distal).
    # Reject a custom DAG that inverts a mapped dependency instead of silently mis-baking.
    for i, (_s, node, _d, _a, _o) in enumerate(items):
        if any(node.startswith(later[1] + '|') for later in items[i+1:]):
            raise ValueError(u'目标控制器层级与标准 FK 链不一致：' + node)
    root = target['root'] if root_motion else None
    if root_motion and (not root or _writable(root, POS) != list(POS)):
        raise ValueError(u'找不到可写的 RootX_M 位移。可取消「转移根位移」后仅烘焙旋转。')
    scale = _root_scale(source, target) if root else None
    root_dag = _dag(root) if root else None
    source_names = {s for s, _, _, _, _ in items} | {'Hips'}
    for chain in ik:
        source_names.update(chain['src'])
    source_dags = {s: _dag(source['nodes'][s]) for s in source_names}
    plugs = [node+'.'+attr for _, node, _, attrs, _ in items for attr in attrs]
    plugs.extend(root+'.'+attr for attr in POS if root)
    for chain in ik:
        plugs.extend(chain['control']+'.'+attr for attr in POS+ROT)
        plugs.extend(chain['pole']+'.'+attr for attr in POS)
    old_time = cmds.currentTime(q=True)
    auto = cmds.autoKeyframe(q=True, state=True)
    angle_degrees = cmds.currentUnit(q=True, angle=True) in ('deg', 'degree')
    to_angle = math.degrees if angle_degrees else float
    from_angle = math.radians if angle_degrees else float
    layer = None
    eval_mode = (cmds.evaluationManager(q=True, mode=True) or ['off'])[0]
    current_layers = cmds.ls(type='animLayer') or []
    layer_prefs = {l: (cmds.animLayer(l, q=True, selected=True), cmds.animLayer(l, q=True, preferred=True))
                   for l in current_layers}
    partial = [node for _, node, _, attrs, _ in items if len(attrs) != 3]
    chunk = 'RGBMoCap_apply_' + uuid4().hex
    cmds.undoInfo(openChunk=True, chunkName=chunk)
    try:
        cmds.autoKeyframe(state=False)
        # Re-evaluate edited keys synchronously, including constrained FK parents.
        if eval_mode != 'off':
            cmds.evaluationManager(mode='off')
        # Sample all source transforms before creating target curves.
        poses = []
        for s, _ in samples:
            cmds.currentTime(s, edit=True)
            poses.append(({k: _axes(d.inclusiveMatrix()) for k,d in source_dags.items()},
                          {k: _position(d) for k,d in source_dags.items()}))
        src_first = poses[0][1]['Hips']
        cmds.currentTime(start, edit=True)
        dst_first = _position(root_dag) if root else None
        _initialize_ik(ik)
        rotates = [node for _, node, _, _, _ in items] + [chain['control'] for chain in ik]
        prev = {node: [from_angle(v) for v in cmds.getAttr(node + '.rotate')[0]] for node in rotates}
        if editing:
            layer = target_layer
            layers['prepare'](layer, plugs, start, end, edit_mode)
            writer = layers['key']
        else:
            layer = cmds.animLayer(layer_name, override=True, passthrough=True)
            for plug in plugs:
                cmds.animLayer(layer, edit=True, attribute=plug)
            for t, weight in ((start - 0.001, 0), (start, 1), (end, 1), (end + 0.001, 0)):
                cmds.setKeyframe(layer, attribute='weight', time=t, value=weight, outTangentType='step')
            writer = _key

        def write(node, attr, frame, value):
            writer(layer, node, attr, frame, value)

        for (_, t), (angles, points) in zip(samples, poses):
            cmds.currentTime(t, edit=True)
            if root:
                req = dst_first + ((points['Hips'] - src_first) * alignment) * scale
                _write_position(write, root, root_dag, t, req)
                residual = (_position(root_dag) - req).length()
                if residual > 0.05:
                    raise RuntimeError(u'RootX_M 在第 {0:g} 帧的位移误差为 {1:.3g} cm；请检查动画层或自定义空间开关。'.format(t, residual))
            for s, node, dag, attrs, offset in items:
                desired = offset * angles[s] * alignment
                values = _vals(node, dag, desired, prev[node])
                for attr, value in zip(ROT, values):
                    if attr in attrs:
                        write(node, attr, t, to_angle(value))
                cmds.dgdirty(node)
                prev[node] = [from_angle(v) for v in cmds.getAttr(node + '.rotate')[0]]
                if len(attrs) == 3 and not _axes(dag.inclusiveMatrix()).isEquivalent(desired, 0.006):
                    raise RuntimeError(u'写入后控制器姿势与预期不符：{0}，帧 {1:g}'.format(node, t))
            for chain in ik:
                _bake_ik(chain, t, points, angles, alignment, write, prev, to_angle, from_angle)
        label = layers['layer_label'](layer) if editing else layer
        result = dict(layer=layer, layer_label=label, controls=len(items)+2*len(ik)+int(bool(root)),
                      start=start, end=end, partial=partial, missing=missing, modes=modes,
                      root_scale=scale, target=target['label'])
    except Exception:
        try:
            cmds.currentTime(old_time, edit=True)
            cmds.autoKeyframe(state=auto)
            if eval_mode != 'off':
                cmds.evaluationManager(mode=eval_mode)
        finally:
            cmds.undoInfo(closeChunk=True)
        # Also roll back a partially edited base layer (layer == None).
        if cmds.undoInfo(q=True, undoName=True) == chunk:
            cmds.undo()
        raise
    else:
        try:
            cmds.currentTime(old_time, edit=True)
            cmds.autoKeyframe(state=auto)
            if eval_mode != 'off':
                cmds.evaluationManager(mode=eval_mode)
            if not editing:
                cmds.animLayer(layer, e=True, selected=False, preferred=False)
                for l, (selected, preferred) in layer_prefs.items():
                    cmds.animLayer(l, e=True, selected=selected, preferred=preferred)
        finally:
            cmds.undoInfo(closeChunk=True)
        return result


def _key(layer, node, attr, t, value):
    count = cmds.setKeyframe(node, attribute=attr, time=t, value=value, animLayer=layer,
                             noResolve=True, inTangentType='linear', outTangentType='linear')
    plug = node + '.' + attr
    curve = cmds.animLayer(layer, query=True, findCurveForPlug=plug) if count else None
    if not curve:
        raise RuntimeError(u'无法在新动画层写入：' + plug)
    # Maya 2020 setKeyframe(value=...) leaves the current evaluated value stale.
    cmds.dgdirty(curve)
