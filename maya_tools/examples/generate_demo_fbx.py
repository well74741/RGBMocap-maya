# -*- coding: utf-8 -*-
"""Generate a synthetic walking skeleton for import tests, not a retargeting fixture.

Run with mayapy in a separate process. Pass a fresh output FBX path in an ASCII
scratch directory and the project directory to verify the exported asset.
"""
from __future__ import print_function

import math
import os
import sys


def generate(cmds, mel, path):
    if os.path.exists(path) or not path.lower().endswith('.fbx'):
        raise ValueError('Specify a new .fbx file in the scratch directory.')
    cmds.file(new=True, force=True)
    cmds.currentUnit(linear='cm', time='ntsc')
    cmds.upAxis(axis='y')

    def joint(name, parent, xyz):
        node = cmds.createNode('joint', name=name, parent=parent)
        cmds.setAttr(node + '.translate', *xyz, type='double3')
        return node

    root = cmds.createNode('transform', name='DemoMotion')
    pelvis = joint('Pelvis', root, (0, 91, 0))
    spine = joint('Spine', pelvis, (0, 20, 0))
    chest = joint('Chest', spine, (0, 20, 0))
    neck = joint('Neck', chest, (0, 9, 0))
    head = joint('Head', neck, (0, 12, 0))
    joint('HeadTip', head, (0, 9, 0))
    chains = []
    for side, sign in [('L', 1), ('R', -1)]:
        clavicle = joint(side + '_Clavicle', chest, (7 * sign, 1, 0))
        shoulder = joint(side + '_UpperArm', clavicle, (12 * sign, 0, 0))
        elbow = joint(side + '_ForeArm', shoulder, (5 * sign, -24, 0))
        joint(side + '_Hand', elbow, (0, -21, 0))
        hip = joint(side + '_Thigh', pelvis, (10 * sign, 0, 0))
        knee = joint(side + '_Shin', hip, (0, -42, 0))
        ankle = joint(side + '_Foot', knee, (0, -42, 0))
        joint(side + '_Toe', ankle, (0, -7, 13))
        chains.append((sign, shoulder, elbow, hip, knee, ankle))

    def key(node, channel, frame, value):
        cmds.setKeyframe(node, attribute=channel, time=frame, value=value,
                         inTangentType='linear', outTangentType='linear')

    # Two stride cycles, 60 frames of elapsed time at 30 fps.
    for f in range(1, 62, 2):
        phase = (f - 1) * math.pi / 15
        key(root, 'translateZ', f, (f - 1) * 2.1)
        key(pelvis, 'translateY', f, 89.5 + 1.5 * math.cos(2 * phase))
        key(pelvis, 'translateX', f, 1.9 * math.sin(phase))
        key(pelvis, 'rotateY', f, 5 * math.sin(phase))
        key(chest, 'rotateY', f, -9 * math.sin(phase))
        for side, shoulder, elbow, hip, knee, ankle in chains:
            swing = side * math.sin(phase)
            recovery = max(0, side * math.cos(phase))
            key(hip, 'rotateX', f, -23 * swing - 7 * recovery)
            key(knee, 'rotateX', f, 5 + 35 * recovery ** 2)
            key(ankle, 'rotateX', f, 9 * swing - 9 * recovery)
            key(shoulder, 'rotateX', f, 17 * swing)
            key(elbow, 'rotateX', f, -13 + 5 * swing)

    cmds.loadPlugin('fbxmaya', quiet=True)
    cmds.select(root, replace=True)
    mel.eval('FBXExport -f "%s" -s;' % path.replace('\\', '/').replace('"', '\\"'))
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        raise RuntimeError('FBX export did not produce a file.')


def verify(cmds, mel, path, project):
    mel.eval('source "currentTimeUnitToDisplayFPSString.mel";')
    sys.path.insert(0, project)
    import rgbmocap_maya

    cmds.file(new=True, force=True)
    cmds.currentUnit(linear='cm', time='ntsc')
    report = rgbmocap_maya.import_fbx(path)
    if len(report['joints']) != 22 or len(report['joint_roots']) != 1 or report['warnings']:
        raise RuntimeError('Unexpected demo skeleton: %r' % report)
    first, last = report['frame_range']
    if abs(first - 1.0) > 0.01 or abs(last - 61.0) > 0.01:
        raise RuntimeError('Unexpected demo key range: %r' % (report['frame_range'],))
    root = report['namespace'] + ':DemoMotion'
    distance = cmds.getAttr(root + '.translateZ', time=last) - cmds.getAttr(root + '.translateZ', time=first)
    if abs(distance - 126) > 0.01:
        raise RuntimeError('Unexpected demo root motion: %r' % distance)
    print('PASS Maya {}: {} joints, {}-{} frames at {} fps, {} cm root travel'.format(
        cmds.about(version=True), len(report['joints']), first, last, report['scene_fps'], distance))


if __name__ == '__main__':
    import maya.standalone
    maya.standalone.initialize(name='python')
    try:
        from maya import cmds, mel
        target, project_root = sys.argv[1:3]
        generate(cmds, mel, target)
        verify(cmds, mel, target, project_root)
    finally:
        maya.standalone.uninitialize()
