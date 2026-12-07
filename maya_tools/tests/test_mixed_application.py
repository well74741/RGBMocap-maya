# -*- coding: utf-8 -*-
"""mayapy -B test_mixed_application.py MAYA_TOOLS TEST_FBX AS_TEST_RIG.

The supplied local fixture should open in neutral with FK arms and IK legs.
All edits are in memory; this test never saves the rig or changes its source.
"""
from __future__ import print_function

import os
import sys


def run(project, fbx, rig):
    from maya import cmds, mel
    path = os.path.join(project, 'rgbmocap_maya.py')
    scope = {'__file__': path, '__name__': 'mixed_test'}
    with open(path, 'rb') as stream:
        eval(compile(stream.read(), path, 'exec'), scope)
    e = scope['_retarget_engine']()
    try:
        cmds.file(rig, open=True, executeScriptNodes=False, loadReferenceDepth='none', prompt=False)
    except RuntimeError as exc:
        shading = ('cgfx', 'Cg profiles', 'initialShadingGroup', 'initialParticleSE', '.ai_', 'Error reading file.')
        if not all(any(marker in line for marker in shading) for line in str(exc).splitlines() if line.strip()):
            raise
    mel.eval('source "currentTimeUnitToDisplayFPSString.mel";')
    cmds.undoInfo(state=True)
    main = cmds.ls('Main', long=True)
    before = set(cmds.ls(uuid=True))
    profile = e['target_pose'](main, reference='zero')
    assert profile['reference'] == 'zero' and profile['pose_kind'] == 'A'
    assert set(cmds.ls(uuid=True)) == before
    source = e['rgbmocap_source_pose'](scope['import_fbx'](fbx))
    start = 110.
    plan = e['describe_application'](source, profile, start, 'overwrite')
    assert plan['layer'] is None, plan
    shoulder = profile['nodes']['FKShoulder_L']+'.rotateX'
    fk_leg = profile['nodes']['FKHip_L']+'.rotateX'
    foot = profile['ik']['Leg_L']['control']+'.translateZ'
    pole = profile['ik']['Leg_L']['pole']+'.translateX'
    unrelated = cmds.createNode('transform', name='UnrelatedTestControl')+'.translateX'
    for t in (80., 113., 151.):
        cmds.setKeyframe(shoulder, time=t, value=t/10.)
        cmds.setKeyframe(unrelated, time=t, value=t/2.)

    def keys(plug):
        return cmds.keyframe(plug, query=True, timeChange=True) or []

    for mode in ('insert', 'overwrite', 'replace'):
        result = e['bake'](source, profile, start, True, edit_mode=mode, target_layer=None)
        end = result['end']
        modes = result['modes']
        assert all(modes['Arm_'+side] == 'FK' and modes['Leg_'+side] == 'IK' for side in ('L', 'R'))
        assert not cmds.ls(type='animLayer')
        assert keys(foot) and keys(pole) and keys(fk_leg) == []
        assert keys(unrelated) == [80., 113., 151.]
        retained = [time for time in keys(shoulder) if not start <= time <= end]
        if mode == 'insert':
            assert retained == [80., 113.+end-start+1., 151.+end-start+1.], retained
        elif mode == 'overwrite':
            assert retained == [80., 151.], retained
        else:
            assert not retained, retained
        cmds.undo()
        assert keys(shoulder) == [80., 113., 151.] and not keys(foot) and not keys(pole)

    # A runtime key failure must restore already-deleted base keys.
    layer_tools = e['_helper']('layer_edit')
    original_key = layer_tools['key']
    count = [0]

    def fail_mid_bake(*args):
        count[0] += 1
        if count[0] == 10:
            raise RuntimeError('simulated failure after edits')
        return original_key(*args)

    try:
        layer_tools['key'] = fail_mid_bake
        try:
            e['bake'](source, profile, start, True, edit_mode='replace', target_layer=None)
        except RuntimeError as exc:
            assert str(exc) == 'simulated failure after edits'
        else:
            raise AssertionError('The runtime failure must propagate')
    finally:
        layer_tools['key'] = original_key
    assert keys(shoulder) == [80., 113., 151.] and not keys(foot) and not keys(pole)

    # An explicit existing layer receives the bake; BaseAnimation stays intact.
    layer = cmds.animLayer('ExistingMocap', override=True, passthrough=True)
    root_layer = cmds.animLayer(query=True, root=True)
    cmds.animLayer(root_layer, edit=True, selected=False, preferred=False)
    cmds.animLayer(layer, edit=True, selected=True, preferred=True)
    plan = e['describe_application'](source, profile, start, 'overwrite')
    assert plan['layer'] == layer, plan
    result = e['bake'](source, profile, start, True, edit_mode='overwrite', target_layer=layer)
    assert result['layer'] == layer and sorted(cmds.ls(type='animLayer')) == sorted([root_layer, layer])
    base_curve = cmds.animLayer(root_layer, query=True, findCurveForPlug=shoulder)
    assert base_curve and keys(base_curve) == [80., 113., 151.]
    assert cmds.animLayer(layer, query=True, findCurveForPlug=foot)
    cmds.undo()
    assert not cmds.animLayer(layer, query=True, findCurveForPlug=foot)

    switch = profile['modes']['Leg_L']
    cmds.setKeyframe(switch, time=start, value=10.)
    cmds.setKeyframe(switch, time=start+3., value=0.)
    try:
        e['describe_application'](source, profile, start, 'overwrite')
    except ValueError:
        pass
    else:
        raise AssertionError('Do not edit through a limb mode change')
    assert keys(unrelated) == [80., 113., 151.]
    print('PASS: real mixed-mode rig, automatic zero pose, all three base policies, selected existing layer, undo/rollback and switch preflight.')


if __name__ == '__main__':
    import maya.standalone
    maya.standalone.initialize(name='python')
    try:
        run(*sys.argv[1:4])
    finally:
        maya.standalone.uninitialize()
