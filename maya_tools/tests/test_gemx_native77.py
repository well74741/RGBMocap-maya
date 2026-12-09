# -*- coding: utf-8 -*-
"""Generate synthetic fixtures with RGBMoCap's Python 3 runtime, then test Maya 2020.

  python -I -B test_gemx_native77.py generate NEW_FIXTURE_DIR
  mayapy -B test_gemx_native77.py check FIXTURE_DIR

Use a fresh MAYA_APP_DIR with an empty 2020/Maya.env (prevents copying the user's
Maya.env) and MAYA_SKIP_USERSETUP_PY=1. Generation needs numpy, scipy and the
existing Blender 4.5 RGBMoCap compatibility runtime; no GEM-X/SOMA-X packages,
checkpoints, motion data or production rigs are used.
"""
from __future__ import division, print_function

import os
import sys

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(TOOLS)


def generate(folder):
    from pathlib import Path
    import shutil

    sys.path.insert(0, ROOT)
    import numpy as np
    from scipy.spatial.transform import Rotation
    from mocap.blend_support import build
    from mocap.bone_overlay import reference_frame
    from mocap.fbx_writer import _arm_bind, write
    from mocap.gemx_retarget import BODY
    from mocap.gemx_result import JOINT_COUNT, FPS

    # Independent profile from the Native77 bone graph (not the Maya validator).
    joints = [
        ('Hips', None, (0., .95, 0.)), ('Spine1', 'Hips', (0., 1.04, -.018)),
        ('Spine2', 'Spine1', (0., 1.18, -.02)), ('Chest', 'Spine2', (0., 1.32, -.014)),
        ('Neck1', 'Chest', (0., 1.47, 0.)), ('Neck2', 'Neck1', (0., 1.51, .016)),
        ('Head', 'Neck2', (0., 1.59, .02)), ('HeadEnd', 'Head', (0., 1.77, .016)),
        ('Jaw', 'Head', (0., 1.59, .076)), ('LeftEye', 'Head', (.034, 1.67, .084)),
        ('RightEye', 'Head', (-.034, 1.67, .084)),
    ]
    hand_basis_y = 1.405
    for side, sign in (('Left', 1), ('Right', -1)):
        for chain in (
            [('Shoulder', 'Chest', (.078, 1.449, -.015)), ('Arm', 'Shoulder', (.185, 1.447, -.01)),
             ('ForeArm', 'Arm', (.46, 1.410, -.015)), ('Hand', 'ForeArm', (.709, hand_basis_y, 0.))],
            [('Leg', 'Hips', (.091, .924, -.002)), ('Shin', 'Leg', (.106, .491, .043)),
             ('Foot', 'Shin', (.101, .082, -.023)), ('ToeBase', 'Foot', (.102, .025, .123)),
             ('ToeEnd', 'ToeBase', (.101, .019, .186))],
        ):
            joints.extend((side + name, side + parent if parent not in ('Chest', 'Hips') else parent,
                           (sign*x, y, z)) for name, parent, (x, y, z) in chain)
        for finger, z, stride, count in (('Thumb', .039, .019, 3), ('Index', .029, .027, 4),
                                          ('Middle', .006, .031, 4), ('Ring', -.017, .028, 4),
                                          ('Pinky', -.037, .024, 4)):
            stem = side + 'Hand' + finger
            parent = side + 'Hand'
            for i in range(1, count + 2):
                name = stem + (str(i) if i <= count else 'End')
                joints.append((name, parent, (sign*(.714 + i*stride), hand_basis_y - .002*i,
                                               z + (.005*i if finger == 'Thumb' else 0.))))
                parent = name

    names, parent_names, rest = zip(*joints)
    assert len(names) == JOINT_COUNT == 77 and set(BODY) <= set(names)
    ids = {name: i for i, name in enumerate(names)}
    parents = np.array([ids[p] if p else -1 for p in parent_names])
    rest = np.array(rest)
    directions = np.array([.35*(p-rest[parents[j]]) if j else (0., .02, 0.) for j, p in enumerate(rest)])
    for j, name in enumerate(names):
        children = np.flatnonzero(parents == j)
        if len(children):
            primary = {'Hips': 'Spine1', 'Head': 'HeadEnd'}.get(name)
            directions[j] = (rest[ids[primary]] if primary else rest[children].mean(axis=0)) - rest[j]
    display = np.stack([reference_frame(direction) for direction in directions])
    tips = np.einsum('nji,nj->ni', display, directions)

    frames = np.tile(np.eye(4), (11, len(rest), 1, 1))
    for i in range(len(frames)):
        turns = {'Hips': ('y', 12+3*i), 'LeftArm': ('z', -50+3*i), 'LeftForeArm': ('y', -8-3*i),
                 'RightArm': ('z', 38-2*i), 'LeftLeg': ('x', 12+i), 'RightShin': ('x', 3*i),
                 'Neck1': ('x', i), 'Neck2': ('y', -2*i), 'LeftHandIndex2': ('z', -12-4*i)}
        for j, name in enumerate(names):
            p = parents[j]
            local = np.eye(4)
            local[:3, 3] = rest[j] + [.31 + .02*i, .004*i, -.21 + .032*i] if p < 0 else rest[j] - rest[p]
            if name in turns:
                axis, angle = turns[name]
                local[:3, :3] = Rotation.from_euler(axis, angle, degrees=True).as_matrix()
            frames[i, j] = local if p < 0 else np.dot(frames[i, p], local)
    yaw = np.eye(4)
    yaw[:3, :3] = Rotation.from_euler('y', 57., degrees=True).as_matrix()
    out = Path(folder).resolve()
    out.mkdir()
    for label, rest_pose, prepend in (('native77', 't', True), ('no_reference', 't', False),
                                      ('moving_t', 't', False), ('a_reference', 'a', True),
                                      ('wrong_signature', 't', True)):
        work = out / label
        work.mkdir()
        variant = tuple('LeftHandIndex5' if label == 'wrong_signature' and n == 'LeftHandIndex4' else n
                        for n in names)
        motion = frames
        if label == 'moving_t':
            # An actual T first motion sample, but no prepended key.
            motion = frames.copy()
            bind_pos, bind_axes, _ = _arm_bind(names, parents, rest, display, 't')
            motion[0, :, :3, 3] = bind_pos + [.31, 0., -.21]
            motion[0, :, :3, :3] = np.einsum('nij,nkj->nik', bind_axes, display)
        write(work / 'source.fbx', variant, parents, rest, display, display, tips, motion, FPS,
              transform=yaw, rest_pose=rest_pose, prepend_tpose=prepend, expected_bones=JOINT_COUNT,
              rig_name='SyntheticSOMA')
        build(work, 'fbx_compatibility_scene.py', lambda *a, **kw: None, 'save_fbx')
        shutil.move(str(work / 'compatible.fbx'), str(out / (label + '.fbx')))


def check(folder):
    from maya import cmds, mel
    from maya.api import OpenMaya as om
    sys.path.insert(0, TOOLS)
    import rgbmocap_maya as app

    engine = app._retarget_engine()
    api = app._load_sibling('native_preview')
    mel.eval('source "currentTimeUnitToDisplayFPSString.mel";')

    def path(name):
        return os.path.join(folder, name + '.fbx')

    def curves(report):
        return {n.split(':', 1)[1]: (cmds.keyframe(n, q=True, timeChange=True),
                                     cmds.keyframe(n, q=True, valueChange=True))
                for n in cmds.ls(report['namespace'] + ':*', type=('animCurveTA', 'animCurveTL', 'animCurveTU'))}

    def axes(node):
        return engine['_axes'](engine['_dag'](node).inclusiveMatrix())

    def state():
        return (cmds.currentTime(q=True), app._playback_range(), cmds.ls(sl=True, long=True),
                cmds.upAxis(q=True, axis=True), cmds.currentUnit(q=True, time=True))

    def rejected(report, diagnostic=None):
        view = state()
        try:
            engine['rgbmocap_source_pose'](report)
        except ValueError as exc:
            if diagnostic:
                assert diagnostic in exc.args[0], exc.args[0]
        else:
            raise AssertionError('Unsupported source was accepted: ' + report['path'])
        assert view == state()

    for up, unit, fps, forward in (('y', 'film', 24., (0., 0., 1.)), ('z', 'ntsc', 30., (0., -1., 0.))):
        cmds.file(new=True, force=True)
        if cmds.upAxis(q=True, axis=True) != up:
            cmds.upAxis(axis=up)
        cmds.currentUnit(time=unit, linear='cm', angle='deg')
        cmds.undoInfo(state=True)
        marker = cmds.createNode('transform', name='OtherSceneNode')
        cmds.select(marker, replace=True)
        cmds.playbackOptions(minTime=91, maxTime=116, animationStartTime=90, animationEndTime=130)
        cmds.currentTime(107.25)
        before = state()
        raw = app.import_fbx(path('native77'))
        report = app.import_fbx(path('native77'), hide_source=True, canonical_forward=True)
        assert state() == before
        assert len(report['joints']) == 93 and len(report['joint_roots']) == 1
        assert abs(report['forward_yaw_degrees'] + 57.) < 0.001, report['warnings']
        orig = curves(raw)
        assert orig == curves(report)
        assert set(orig) and any('LeftHandIndex2' in n for n in orig)
        if up == 'z':
            cmds.namespace(add='actor')
            cmds.namespace(set=':actor')
            cmds.namespace(relativeNames=True)
        source = engine['rgbmocap_source_pose'](report)
        if up == 'z':
            assert cmds.namespaceInfo(currentNamespace=True, absoluteName=True) == ':actor'
            assert cmds.namespace(q=True, relativeNames=True)
            cmds.namespace(relativeNames=False)
            cmds.namespace(set=':')
        assert state() == before
        assert set(source) == set(('nodes', 'guid', 'pos', 'axes', 'heading', 'frames', 'fps', 'up', 'reference_frame'))
        body = set(name for name, _, _ in engine['CORE'])
        for table in ('nodes', 'pos', 'axes'):
            assert set(source[table]) == body
        assert all(node.endswith(':' + name) for name, node in source['nodes'].items())
        assert source['up'] == up and source['fps'] == fps and source['reference_frame'] == 0.0
        step = fps / 30.
        assert abs(source['frames'][0] - step) < 1e-7 and abs(source['frames'][1] - 11.*step) < 1e-7
        front = om.MVector(*[source['heading'][i] for i in (8, 9, 10)])
        assert front.isEquivalent(om.MVector(*forward), 1e-6), front
        assert abs((source['pos']['LeftArm'] - source['pos']['LeftForeArm']).length() - 27.75) < 0.01
        assert not cmds.getAttr('|' + source['nodes']['Hips'].split('|')[1] + '.lodVisibility')

        clip = engine['trimmed_source'](source, 2, 7)
        assert clip['axes'] is source['axes'] and clip['reference_frame'] == 0.0
        pairs = engine['_span'](clip, 120.)
        assert pairs[0] == (2., 120.) and pairs[-1] == (7., 125.)
        try:
            engine['trimmed_source'](source, source['reference_frame'], 7)
        except ValueError:
            pass
        else:
            raise AssertionError('Trim exposed the leading T calibration frame')

        sampler = api['SourcePose'](source, engine)
        preview = api['NativePreview'](source, engine)
        try:
            preview.align(118.)
            assert state() == before
            for i in (0, 4, 10):
                frame = (i + 1)*step
                sample = sampler.pose(frame)
                assert set(sample) == body and state() == before
                assert om.MVector(*sample['Hips']).isEquivalent(
                    om.MVector(31. + 2.*i, 95. + .4*i, -21. + 3.2*i), 0.001), sample['Hips']
            for raw_t, scene_t in (pairs[0], pairs[-1]):
                cmds.currentTime(raw_t)
                expected = {n: engine['_dag'](p).inclusiveMatrix() for n, p in source['nodes'].items()}
                cmds.currentTime(scene_t)
                for n, p in source['nodes'].items():
                    clone = preview.group + p.replace(report['namespace'] + ':', '')
                    assert engine['_dag'](clone).inclusiveMatrix().isEquivalent(expected[n], 2e-5), n
            assert not any('HandIndex' in n or 'Eye' in n for n in
                           cmds.listRelatives(preview.group, ad=True, fullPath=True, type='joint'))
        finally:
            preview.close()
        assert curves(report) == orig

        if up == 'y':
            bake_synthetic_fk(cmds, om, engine, source, clip, pairs, axes)
            assert curves(report) == orig  # Includes the moving source finger.

    for label, diagnostic in (('a_reference', u'前置 T'), ('no_reference', u'前置 T'),
                              ('moving_t', u'前置 T'), ('wrong_signature', 'Native77')):
        report = app.import_fbx(path(label), canonical_forward=True)
        assert len(report['joints']) == 93 and len(report['joint_roots']) == 1
        assert report['forward_yaw_degrees'] is None and report['warnings']
        rejected(report, diagnostic)

    # Full Native77 name set, but wrong direct parent inside the hand.
    report = app.import_fbx(path('native77'))
    idx = engine['_by_leaf'](report['joints'])
    index_tip = idx['LeftHandIndexEnd_end'][0]
    parent = idx['LeftHandMiddleEnd'][0]
    moved = cmds.parent(index_tip, parent, relative=True)[0].split('|')[-1]
    report['joints'] = [parent + '|' + moved if n == index_tip else n for n in report['joints']]
    rejected(report, 'Native77')

    print('PASS: Native77 signature, prepended T, +Z/-Y, fractional timing, body previews and body-only trimmed AS bake')


def bake_synthetic_fk(cmds, om, engine, source, clip, pairs, axes):
    main = '|' + cmds.createNode('transform', name='SyntheticAS')
    cmds.createNode('transform', name='Main', parent=main)
    main += '|Main'
    cmds.createNode('transform', name='RootX_M', parent=main)
    root = main + '|RootX_M'
    nodes = {}
    for name, ctrl, _ in engine['CORE']:
        parent = nodes.get('FKRoot_M', root)
        cmds.createNode('transform', name=ctrl, parent=parent)
        nodes[ctrl] = parent + '|' + ctrl
        cmds.xform(nodes[ctrl], ws=True, t=tuple(source['pos'][name]*1.25))
    cmds.createNode('transform', name='FKIndexFinger1_L', parent=nodes['FKWrist_L'])
    finger = nodes['FKWrist_L'] + '|FKIndexFinger1_L'
    cmds.setKeyframe(finger, at='rotateZ', t=121, v=37)
    cmds.setKeyframe(finger, at='rotateZ', t=129, v=24)
    finger_values = cmds.keyframe(finger, at='rotateZ', q=True, valueChange=True)
    target = engine['target_pose']([main])
    assert target['pose_kind'] == 'T'
    src_motion = {}
    for src_t, dst_t in (pairs[0], pairs[-1]):
        cmds.currentTime(src_t)
        hips = engine['_position'](engine['_dag'](source['nodes']['Hips']))
        src_motion[dst_t] = (hips, axes(source['nodes']['LeftForeArm']))
    result = engine['bake'](clip, target, 120., edit_mode='overwrite', target_layer=None)
    assert result['start'] == 120. and result['end'] == 125. and not result['missing'], result
    assert result['controls'] == len(source['nodes']) + 1 and abs(result['root_scale'] - 1.25) < 1e-6
    assert cmds.keyframe(finger, at='rotateZ', q=True, timeChange=True) == [121., 129.]
    assert cmds.keyframe(finger, at='rotateZ', q=True, valueChange=True) == finger_values
    for frame, (hips, elbow) in src_motion.items():
        cmds.currentTime(frame)
        move = (hips - src_motion[120.][0]) * result['root_scale']
        assert engine['_position'](engine['_dag'](root)).isEquivalent(move, 1e-4)
        ctrl = nodes['FKElbow_L']
        assert axes(ctrl).isEquivalent(source['axes']['LeftForeArm'].inverse() * elbow, 1e-5)
    assert (src_motion[125.][0] - src_motion[120.][0]).length() > 15.0


if __name__ == '__main__':
    action, folder = sys.argv[1:]
    if action == 'generate':
        generate(folder)
    elif action == 'check':
        import maya.standalone
        maya.standalone.initialize(name='python')
        try:
            check(folder)
        finally:
            maya.standalone.uninitialize()
    else:
        raise ValueError('Use generate or check')
