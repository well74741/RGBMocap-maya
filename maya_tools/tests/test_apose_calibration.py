# -*- coding: utf-8 -*-
"""mayapy -B test_apose_calibration.py MAYA_TOOLS COMPATIBLE_TEST_FBX."""
from __future__ import print_function

import math
import os
import sys


def load(path):
    scope = {'__file__': path, '__name__': 'apose_test'}
    with open(path, 'rb') as stream:
        eval(compile(stream.read(), path, 'exec'), scope)
    return scope


def run(project, fbx):
    from maya import cmds, mel
    from maya.api import OpenMaya as om
    panel = load(os.path.join(project, 'rgbmocap_maya.py'))
    engine = panel['_retarget_engine']()
    cmds.file(new=True, force=True)
    cmds.upAxis(axis='y')
    cmds.currentUnit(linear='cm', angle='deg', time='film')
    cmds.undoInfo(state=True)
    mel.eval('source "currentTimeUnitToDisplayFPSString.mel";')
    report = panel['import_fbx'](fbx)
    source = engine['rgbmocap_source_pose'](report)

    def make_rig(group, drops, shift):
        # Real DAG chains with differing frame axes, different segment lengths,
        # a rotated root, and a reflected right-arm parent. No test asset needed.
        top = cmds.createNode('transform', name=group)
        yaw = om.MEulerRotation(0, math.radians(33), 0).asMatrix()
        local = {name: v * source['heading'].inverse() for name, v in source['pos'].items()}
        cmds.setAttr(top + '.rotateY', 33)
        main = cmds.createNode('transform', name='Main', parent=top)
        root = cmds.createNode('transform', name='RootX_M', parent=main)
        root = cmds.ls(root, long=True)[0]
        nodes = {}
        for (side, sign), (u_drop, f_drop) in zip((('Left', 1), ('Right', -1)), drops):
            for name, previous, length, angle in (('ForeArm', 'Arm', 32., u_drop),
                                                  ('Hand', 'ForeArm', 25., f_drop)):
                angle = math.radians(angle)
                local[side+name] = local[side+previous] + om.MVector(sign*math.cos(angle), -math.sin(angle), 0) * length
        for i, (src, name, _) in enumerate(engine['CORE']):
            if src not in local:
                continue
            if src == 'Hips':
                parent = root
            elif src.endswith('ForeArm'):
                parent = nodes['FKShoulder_' + ('L' if src.startswith('Left') else 'R')]
            elif src in ('LeftHand', 'RightHand'):
                parent = nodes['FKElbow_' + ('L' if src.startswith('Left') else 'R')]
            else:
                parent = nodes['FKRoot_M']
            cmds.createNode('transform', name=name, parent=parent)
            node = parent+'|'+name
            nodes[name] = node
            cmds.setAttr(node+'.rotateOrder', i % 6)
            cmds.setAttr(node+'.rotate', (i % 5) * 7, (i % 7) * 3, (i % 3) * -8)
            if name == 'FKShoulder_R':
                cmds.setAttr(node+'.scaleX', -1)
            p = local[src]*yaw + om.MVector(shift, 0, 0)
            cmds.xform(node, worldSpace=True, translation=(p.x, p.y, p.z))
        return nodes

    dst = make_rig('APoseRig', ((48, 61), (54, 50)), 260.)
    other = make_rig('TPoseRig', ((0, 0), (0, 0)), -260.)
    bad = make_rig('MotionNotNeutral', ((3, 5), (58, 65)), -520.)
    before_nodes = set(cmds.ls(uuid=True))
    before_pose = {node: tuple(cmds.getAttr(node+'.rotate')[0]) for node in dst.values()}
    before_time = cmds.currentTime(q=True)
    a = engine['target_pose']([dst['FKRoot_M']])
    t = engine['target_pose']([other['FKRoot_M']])
    assert a['pose_kind'] == 'A' and t['pose_kind'] == 'T'
    assert all(abs(value-want) < 0.01 for value, want in zip(a['arm_drops'], (48, 54)))
    assert not cmds.ls(type='animLayer')
    try:
        engine['target_pose']([bad['FKRoot_M']])
    except ValueError:
        pass
    else:
        raise AssertionError('An asymmetrical action pose must not be auto-calibrated')
    assert cmds.currentTime(q=True) == before_time and set(cmds.ls(uuid=True)) == before_nodes
    assert all(tuple(cmds.getAttr(node+'.rotate')[0]) == rot for node, rot in before_pose.items())

    # Test actual baked anatomical directions, not just controller Euler values.
    # Without A-pose correction these assertions fail by about 48–61 degrees.
    clip = engine['trimmed_source'](source, source['frames'][0]+1.6, source['frames'][1]-1.6)
    result = engine['bake'](clip, a, 100., False, layer_name='APoseTest')
    align = source['heading'].inverse() * a['heading']
    for offset in (0, 2, result['end']-100.):
        cmds.currentTime(clip['frames'][0] + offset)
        p = engine['_positions_and_axes'](source['nodes'])[0]
        cmds.currentTime(100. + offset)
        q = engine['_positions_and_axes'](a['nodes'], pivot=True)[0]
        for side, suffix in (('Left', '_L'), ('Right', '_R')):
            src_names = tuple(side + name for name in ('Arm', 'ForeArm', 'Hand'))
            dst_names = tuple('FK' + name + suffix for name in ('Shoulder', 'Elbow', 'Wrist'))
            src_dirs = engine['_arm_segments'](p, src_names)
            dst_dirs = engine['_arm_segments'](q, dst_names)
            assert all((src_dir * align) * dst_dir > .999 for src_dir, dst_dir in zip(src_dirs, dst_dirs)), (side, offset)
    cmds.animLayer(result['layer'], edit=True, mute=True)
    assert all(max(abs(x-y) for x,y in zip(cmds.getAttr(node+'.rotate')[0], rot)) < .005
               for node, rot in before_pose.items())
    print('PASS: Maya 2020 A/T recognition, rejection of an action pose, no calibration edits, mirrored two-segment direction correction, and bounded layer.')


if __name__ == '__main__':
    import maya.standalone
    maya.standalone.initialize(name='python')
    try:
        run(*sys.argv[1:3])
    finally:
        maya.standalone.uninitialize()
