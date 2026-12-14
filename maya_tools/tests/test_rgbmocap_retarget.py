# -*- coding: utf-8 -*-
"""Isolated Maya 2020 test: real RGBMoCap exporter fixture and a user-supplied AS rig.

Usage: mayapy -B test_rgbmocap_retarget.py PROJECT FBX RIG
The production scene is read only. Shading diagnostics are not geometry tests.
"""
from __future__ import print_function

import os
import sys


def module(project, filename):
    path = os.path.join(project, filename)
    scope = {'__file__': path, '__name__': filename[:-3]}
    with open(path, 'rb') as stream:
        eval(compile(stream.read(), filename, 'exec'), scope)
    return scope


def run(project, fbx, rig):
    from maya import cmds, mel
    from maya.api import OpenMaya as om
    tool = module(project, 'rgbmocap_maya.py')
    retarget = tool['_retarget_engine']()
    mel.eval('source "currentTimeUnitToDisplayFPSString.mel";')
    cmds.undoInfo(state=True)
    try:
        cmds.file(rig, open=True, executeScriptNodes=False, loadReferenceDepth='none', prompt=False)
    except RuntimeError as exc:
        detail = [line for line in str(exc).splitlines() if line.strip() and line.strip() != 'Error reading file.']
        allowed = ('cgfx', 'Cg profiles', 'initialShadingGroup', 'initialParticleSE', '.ai_')
        if not detail or any(not any(marker in line for marker in allowed) for line in detail):
            raise
        print('Headless shading warnings only:', len(detail))
    assert cmds.objExists('Main') and cmds.objExists('Wrist_L')
    for switch in retarget['SWITCHES']:
        prop = switch + '.FKIKBlend'
        if cmds.objExists(prop):
            cmds.setAttr(prop, 0)
    controls = cmds.ls('FKShoulder_L', 'FKElbow_L', 'FKWrist_L', 'FKShoulder_R', 'FKElbow_R', 'FKWrist_R', long=True)
    neutral, _axes = retarget['_positions_and_axes']({node.rsplit('|',1)[-1]: node for node in controls}, pivot=True)
    arms = (('FKShoulder_L','FKElbow_L','FKWrist_L'),('FKShoulder_R','FKElbow_R','FKWrist_R'))
    up = retarget['_up']()
    # Bring a nonhorizontal saved pose to T-pose in this temporary scene only.
    for shoulder, elbow, wrist in arms:
        s = neutral[shoulder]
        upper = neutral[elbow] - s
        lower = neutral[wrist] - neutral[elbow]
        side = upper - up * (upper * up)
        world = retarget['_axes'](retarget['_dag'](shoulder).inclusiveMatrix())
        swing = upper.rotateTo(side).asMatrix()
        if not retarget['_pose_is_neutral'](neutral, (shoulder, elbow, wrist), (shoulder, elbow, wrist), up):
            # Use the same axis conversion as the actual bake, which handles mirrored controls.
            dag = retarget['_dag'](shoulder)
            prev = om.MFnTransform(dag).rotation()
            vals = retarget['_vals'](shoulder, dag, world * swing, [prev.x, prev.y, prev.z])
            for attr, val in zip(retarget['ROT'], vals):
                plug = shoulder + '.' + attr
                if cmds.getAttr(plug, settable=True):
                    cmds.setAttr(plug, om.MAngle(val).asDegrees())
    target = retarget['target_pose'](cmds.ls('Main', long=True))
    frame_before = cmds.currentTime(q=True)
    time_unit = cmds.currentUnit(q=True, time=True)
    clip = tool['import_fbx'](fbx)
    source = retarget['rgbmocap_source_pose'](clip)
    assert len(clip['joints']) >= 52 and abs(source['frames'][0] - source['reference_frame'] - 0.8) < 0.02
    assert abs(source['frames'][1] - source['frames'][0] - 8.0) < 0.02
    baseline = cmds.xform('Wrist_L', query=True, worldSpace=True, rotatePivot=True)
    result = retarget['bake'](source, target, 110., True, layer_name='RGBMoCap_AS')
    assert result['layer'] == 'RGBMoCap_AS' and result['controls'] >= 18, result
    assert cmds.currentTime(q=True) == frame_before and cmds.currentUnit(q=True, time=True) == time_unit
    layer = result['layer']
    end = result['end']

    def sample(node, f):
        cmds.currentTime(f, edit=True)
        return om.MVector(cmds.xform(node, query=True, worldSpace=True, rotatePivot=True))

    original = om.MVector(*baseline)
    moved = sample('Wrist_L', end)
    assert (moved - original).length() > 2
    root_travel = (sample('RootX_M', end) - sample('RootX_M', 110.)).length()
    assert abs(root_travel - 34. * result['root_scale']) < 0.08, root_travel
    cmds.namespace(removeNamespace=':' + clip['namespace'], deleteNamespaceContent=True)
    assert (sample('Wrist_L', end) - moved).length() < 0.05
    cmds.animLayer(layer, edit=True, mute=True)
    assert (sample('Wrist_L', end) - original).length() < 0.08
    print('PASS: real AS rig, RGBMoCap source format, %d FK controls, %.2f cm root travel, independent animation layer.' %
          (result['controls'], root_travel))


if __name__ == '__main__':
    import maya.standalone
    maya.standalone.initialize(name='python')
    try:
        run(*sys.argv[1:4])
    finally:
        maya.standalone.uninitialize()
