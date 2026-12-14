# -*- coding: utf-8 -*-
"""Standalone integration test. Pass the project directory and a private scratch directory."""
from __future__ import print_function

import os
import shutil
import sys


def make_fbx(cmds, mel, scratch):
    fbx = os.path.join(scratch, 'motion.fbx').replace('\\', '/')
    cmds.file(new=True, force=True)
    cmds.currentUnit(time='ntsc', linear='cm')
    cmds.select(clear=True)
    pelvis = cmds.joint(n='pelvis', p=(0, 10, 0))
    knee = cmds.joint(n='knee', p=(0, 5, -1))
    cmds.joint(n='ankle', p=(0, 0, 0))
    armature = cmds.group(pelvis, name='armature')
    cmds.setKeyframe(armature, at='translateX', t=0, v=0)
    cmds.setKeyframe(armature, at='translateX', t=30, v=10)
    cmds.setKeyframe(knee, at='rotateZ', t=5, v=0)
    cmds.setKeyframe(knee, at='rotateZ', t=25, v=25)
    cmds.loadPlugin('fbxmaya', quiet=True)
    cmds.select(armature, replace=True)
    mel.eval('FBXExport -f "{}" -s;'.format(fbx.replace('"', '\\"')))
    assert os.path.isfile(fbx)
    unicode_path = os.path.join(scratch, u'测试 动作.FBX')
    shutil.copyfile(fbx, unicode_path)
    return unicode_path


def make_rig_stub(cmds, ns):
    cmds.namespace(add=ns)
    shoulder = cmds.createNode('transform', n=ns + ':FKShoulder_L')
    elbow = cmds.createNode('transform', n=ns + ':FKElbow_L', p=shoulder)
    wrist = cmds.createNode('transform', n=ns + ':FKWrist_L', p=elbow)
    cmds.setAttr(elbow + '.translateX', 4)
    cmds.setAttr(wrist + '.translate', 4, 1, 0, type='double3')
    return shoulder


def run(cmds, mel, clip, project):
    sys.path.insert(0, project)
    import rgbmocap_maya as app

    cmds.file(new=True, force=True)
    cmds.currentUnit(time='film', linear='cm')
    cmds.playbackOptions(minTime=101, maxTime=126, animationStartTime=98, animationEndTime=130)
    cmds.currentTime(107)
    target_a = make_rig_stub(cmds, 'heroA')
    make_rig_stub(cmds, 'heroB')
    # Verify that FBX nodes with the same name do not update existing nodes or keys.
    existing = cmds.createNode('transform', name='armature')
    cmds.setKeyframe(existing, at='translateX', t=70, v=42)
    cmds.select(target_a, replace=True)
    cmds.namespace(set=':heroA')
    before_range = app._playback_range()
    before_sel = cmds.ls(sl=True, long=True)
    assert before_sel
    before_unit = cmds.currentUnit(q=True, time=True)
    before_time = cmds.currentTime(q=True)
    before_mode = mel.eval('FBXImportMode -q;')
    before_namespace = cmds.namespaceInfo(currentNamespace=True, absoluteName=True)
    report = app.import_fbx(clip)
    assert report['namespace'] == 'rgbmocap', report
    assert len(report['joints']) == 3, report
    assert len(report['joint_roots']) == 1 and report['joint_roots'][0].endswith(':pelvis'), report
    assert report['frame_range'] is not None, report
    start, end = report['frame_range']
    assert abs(start) < 0.01 and abs(end - 24.0) < 0.01, report
    assert report['scene_fps'] == 24.0 and not report['warnings'], report
    assert app._playback_range() == before_range
    assert cmds.currentUnit(q=True, time=True) == before_unit
    assert cmds.currentTime(q=True) == before_time
    assert cmds.namespaceInfo(currentNamespace=True, absoluteName=True) == before_namespace
    assert cmds.ls(sl=True, long=True) == before_sel
    assert mel.eval('FBXImportMode -q;') == before_mode
    assert cmds.keyframe(':armature', at='translateX', q=True, tc=True) == [70.0]
    assert cmds.keyframe(':armature', at='translateX', q=True, vc=True) == [42.0]
    assert not cmds.keyframe(':heroA:FKShoulder_L', q=True, kc=True)
    assert not cmds.keyframe(':heroB:FKShoulder_L', q=True, kc=True)
    assert app._source_text(report)

    cmds.namespace(relativeNames=True)
    second = app.import_fbx(clip)
    assert second['namespace'] == 'rgbmocap_002', second
    assert cmds.namespace(q=True, relativeNames=True)
    assert cmds.namespaceInfo(currentNamespace=True, absoluteName=True) == before_namespace
    cmds.namespace(relativeNames=False)
    assert all(cmds.objExists(j) for j in report['joints'] + second['joints'])
    old_inspect = app._inspect_source

    def fail_inspection(*args):
        raise RuntimeError('synthetic post-import failure')

    try:
        app._inspect_source = fail_inspection
        try:
            app.import_fbx(clip)
        except RuntimeError as exc:
            assert str(exc) == 'synthetic post-import failure', repr(exc)
        else:
            raise AssertionError('Expected inspection failure')
    finally:
        app._inspect_source = old_inspect
    assert not cmds.namespace(exists=':rgbmocap_003')
    assert all(cmds.objExists(j) for j in report['joints'] + second['joints'])
    try:
        app.import_fbx(clip + '.missing')
    except ValueError:
        pass
    else:
        raise AssertionError('Missing or non-FBX path must fail fast')
    assert not cmds.namespace(exists=':rgbmocap_003')
    print('PASS: Maya %s | Unicode FBX, 30 -> 24 fps duration, existing rig untouched, namespace isolation, settings, failure cleanup' % cmds.about(version=True))


if __name__ == '__main__':
    import maya.standalone
    maya.standalone.initialize(name='python')
    try:
        from maya import cmds, mel
        # FBX's frame-rate warning expects this Maya startup procedure in GUI sessions.
        mel.eval('source "currentTimeUnitToDisplayFPSString.mel";')
        project, scratch = sys.argv[1:3]
        run(cmds, mel, make_fbx(cmds, mel, scratch), project)
    finally:
        maya.standalone.uninitialize()
