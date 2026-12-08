# -*- coding: utf-8 -*-
"""mayapy -B test_scene_preview.py MAYA_TOOLS COMPATIBLE_SYNTHETIC_FBX"""
from __future__ import division, print_function
import os
import sys


def run(project, fbx):
    from maya import cmds, mel
    p = os.path.join(project, 'rgbmocap_maya.py')
    api = {'__file__': p, '__name__': 'preview_test'}
    with open(p, 'rb') as stream:
        eval(compile(stream.read(), p, 'exec', 0, True), api)
    e = api['_retarget_engine']()
    a = api['_load_sibling']('scene_preview')
    cmds.file(new=True, force=True)
    cmds.currentUnit(time='film', linear='cm')
    mel.eval('source "currentTimeUnitToDisplayFPSString.mel";')
    source = e['rgbmocap_source_pose'](api['import_fbx'](fbx))
    sampler = a['SourcePreview'](source, e)
    before_time = cmds.currentTime(q=True)
    before = set(cmds.ls(uuid=True) or [])
    start, end = source['frames']
    first, last = sampler.pose(start), sampler.pose(end)
    assert first['Hips'] != last['Hips'], (first['Hips'], last['Hips'])
    assert cmds.currentTime(q=True) == before_time
    assert set(cmds.ls(uuid=True) or []) == before
    # Compare the alternate-time sample to native evaluation on our test scene.
    for frame, sample in ((start, first), (end, last)):
        cmds.currentTime(frame, edit=True)
        world = e['_positions_and_axes'](source['nodes'])[0]
        canon = e['_helper']('rig_schema')['y_up_points']({key: point * source['heading'].inverse() for key, point in world.items()})
        assert all(max(abs(a-b) for a,b in zip(point, canon[key])) < 1e-4 for key, point in sample.items())

    root = cmds.createNode('transform', name='PreviewTestRig')
    for name, fk, required in e['CORE']:
        if not required:
            continue
        point = source['pos'][name]
        ctrl = cmds.createNode('transform', name=fk, parent=root)
        cmds.xform(ctrl, ws=True, t=(point.x, point.y, point.z+50))
        joint = cmds.createNode('joint', name=fk[2:], parent=root)
        cmds.xform(joint, ws=True, t=(point.x, point.y, point.z))
    row, = e['target_candidates']()
    target = a['TargetPreview'](row, e)
    assert 'FK' not in target.label
    before = set(cmds.ls(uuid=True) or [])
    tgt = target.pose()
    cmds.setAttr('|' + root + '|Root_M.translateZ', 10)
    changed = target.pose()
    assert tgt['Hips'] != changed['Hips'] and tgt['LeftArm'] == changed['LeftArm']
    assert set(cmds.ls(uuid=True) or []) == before
    cmds.delete(root)
    try:
        target.pose()
    except ValueError:
        pass
    else:
        raise AssertionError('Stale preview rig must be rejected')
    print('PASS: alternate-time source preview, native orientation match, deformed joint priority and no extra nodes.')


if __name__ == '__main__':
    import maya.standalone
    maya.standalone.initialize(name='python')
    try:
        run(*sys.argv[1:3])
    finally:
        maya.standalone.uninitialize()
