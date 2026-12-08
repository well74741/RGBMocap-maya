# -*- coding: utf-8 -*-
"""Isolated regression: mayapy -B test_canonical_forward.py MAYA_TOOLS COMPATIBLE_TEST_FBX."""
from __future__ import print_function

import math
import os
import shutil
import sys
import tempfile


def make_variant(app, cmds, mel, fbx, scratch, yaw, reference=True):
    """Give the public synthetic fixture an off-axis heading and a moving parent."""
    cmds.file(new=True, force=True)
    if cmds.upAxis(q=True, axis=True) != 'y':
        cmds.upAxis(axis='y')
    cmds.currentUnit(time='ntsc', linear='cm', angle='deg')
    report = app.import_fbx(fbx)
    namespace = report['namespace']
    cmds.namespace(removeNamespace=':' + namespace, mergeNamespaceWithRoot=True)
    container = '|' + report['joint_roots'][0].split('|')[1].split(':')[-1]
    for t, turn, travel in ((0, 0, 4), (1, 23, 7), (9, -35, 19)):
        cmds.setKeyframe(container, at='rotateY', t=t, v=turn)
        cmds.setKeyframe(container, at='translateX', t=t, v=travel)
    if not reference:
        # Drop the left arm at frame 0 far enough to fail the existing T check.
        left_arm = [node for node in cmds.ls(type='joint', long=True) if node.endswith('|LeftArm')][0]
        cmds.currentTime(0)
        # The two joints have Maya's FBX bone axes, so set the rotation in world space.
        cmds.rotate(0, 0, -55, left_arm, worldSpace=True, relative=True)
        cmds.setKeyframe(left_arm, at=('rotateX', 'rotateY', 'rotateZ'), t=0)
    group = cmds.createNode('transform', name='TestYaw')
    cmds.parent(container, group, relative=True)
    cmds.setAttr(group + '.rotateY', yaw)
    marker = cmds.polyCube(name='YawMarker', constructionHistory=False)[0]
    cmds.setKeyframe(marker, at='translateZ', t=0, v=19)
    cmds.setKeyframe(marker, at='translateZ', t=11, v=40)
    fbx_out = os.path.join(scratch, '%s_%s.fbx' % (yaw, reference)).replace('\\', '/')
    cmds.select(group, marker, replace=True)
    mel.eval('FBXExport -f "%s" -s;' % fbx_out)
    assert os.path.isfile(fbx_out), fbx_out
    if not reference:
        # A separate non-SMPL file must import as-is with a diagnostic.
        cmds.select(marker, replace=True)
        unsupported = os.path.join(scratch, 'unsupported.fbx').replace('\\', '/')
        mel.eval('FBXExport -f "%s" -s;' % unsupported)
    return fbx_out


def run(project, fbx, scratch):
    from maya import cmds, mel
    from maya.api import OpenMaya as om
    sys.path.insert(0, project)
    import rgbmocap_maya as app
    engine = app._retarget_engine()
    preview_api = app._load_sibling('native_preview')
    mel.eval('source "currentTimeUnitToDisplayFPSString.mel";')

    def world(path):
        return engine['_dag'](path).inclusiveMatrix()

    def settings():
        return (cmds.currentTime(q=True), app._playback_range(), cmds.ls(sl=True, long=True),
                cmds.namespaceInfo(currentNamespace=True, absoluteName=True),
                cmds.namespace(q=True, relativeNames=True), cmds.upAxis(q=True, axis=True),
                tuple(cmds.currentUnit(q=True, **{flag: True}) for flag in ('linear', 'angle', 'time')))

    def curves(namespace):
        types = ('animCurveTA', 'animCurveTL', 'animCurveTU')
        return {node.split(':', 1)[1]: (cmds.keyframe(node, q=True, timeChange=True),
                    cmds.keyframe(node, q=True, valueChange=True),
                    cmds.keyTangent(node, q=True, inTangentType=True),
                    cmds.keyTangent(node, q=True, outTangentType=True))
                for node in cmds.ls(namespace + ':*', type=types)}

    def forward(source):
        matrix = source['heading']
        return om.MVector(matrix[8], matrix[9], matrix[10])

    def position(matrix):
        return om.MVector(matrix[12], matrix[13], matrix[14])

    variants = (
        ('y', 'cm', 'deg', 67, make_variant(app, cmds, mel, fbx, scratch, 67)),
        ('z', 'm', 'rad', -123, make_variant(app, cmds, mel, fbx, scratch, -123)),
    )
    no_reference = make_variant(app, cmds, mel, fbx, scratch, 91, reference=False)
    for up, linear, angle, yaw, path in variants:
        cmds.file(new=True, force=True)
        if cmds.upAxis(q=True, axis=True) != up:
            cmds.upAxis(axis=up)
        cmds.currentUnit(time='film', linear=linear, angle=angle)
        cmds.playbackOptions(minTime=101, maxTime=126, animationStartTime=98, animationEndTime=130)
        cmds.currentTime(107.25)
        neighbour = cmds.createNode('transform', name='YawMarker')
        cmds.setAttr(neighbour + '.translate', 3, 4, 5, type='double3')
        cmds.setKeyframe(neighbour, at='rotateX', t=70, v=0.2)
        cmds.namespace(add='target')
        cmds.namespace(add='nested', parent=':target')
        target = '|' + cmds.createNode('transform', name=':target:nested:FKRoot_M')
        cmds.setAttr(target + '.translateX', 2)
        neighbours = ('|YawMarker', target, '|persp', '|front', '|side', '|top')
        before = {node: world(node) for node in neighbours}
        cmds.select(target, replace=True)
        cmds.namespace(set=':target:nested')
        cmds.namespace(relativeNames=True)
        state = settings()
        baseline = app.import_fbx(path)
        assert settings() == state
        report = app.import_fbx(path, hide_source=True, canonical_forward=True)
        assert settings() == state
        cmds.namespace(relativeNames=False)
        cmds.namespace(set=':')
        assert all(world(node).isEquivalent(mtx, 1e-8) for node, mtx in before.items())
        assert report['scene_up'] == up and report['scene_linear_unit'] == linear and report['scene_fps'] == 24.0
        assert 'forward_yaw_degrees' not in baseline
        assert abs(report['forward_yaw_degrees'] + yaw) < 1e-4, report
        assert not report['warnings'], report
        assert report['frame_range'] == baseline['frame_range']
        assert len(report['joints']) == len(baseline['joints'])
        source = engine['rgbmocap_source_pose'](report)
        raw = engine['rgbmocap_source_pose'](baseline)
        assert source['frames'] == raw['frames'] and source['reference_frame'] == raw['reference_frame']
        target_forward = om.MVector(0, 0, 1) if up == 'y' else om.MVector(0, -1, 0)
        vertical = om.MVector(0, 1, 0) if up == 'y' else om.MVector(0, 0, 1)
        undo_yaw = om.MQuaternion(math.radians(-yaw), vertical).asMatrix()
        assert (forward(raw) * undo_yaw).isEquivalent(target_forward, 2e-5)
        assert forward(source).isEquivalent(target_forward, 2e-5)
        wrapper = '|' + report['joint_roots'][0].split('|')[1]
        namespace, old_ns = report['namespace'], baseline['namespace']
        assert wrapper.startswith('|' + namespace + ':') and not cmds.getAttr(wrapper + '.lodVisibility')
        assert world(wrapper).isEquivalent(undo_yaw, 2e-5)
        assert not cmds.keyframe(wrapper, q=True, keyframeCount=True)
        assert all(cmds.objExists(joint) for joint in report['joints'])
        for old, new in zip(baseline['joints'], report['joints']):
            assert new == wrapper + old.replace(old_ns + ':', namespace + ':')
            assert cmds.getAttr(new + '.radius') == cmds.getAttr(old + '.radius')
        assert curves(namespace) == curves(old_ns) and curves(namespace)

        # Check original FBX scene nodes and previews, including fractional frames
        # and a separate animated top-level mesh from the same FBX.
        preview = preview_api['NativePreview'](source, engine)
        sampler = preview_api['SourcePose'](source, engine)
        old_sampler = preview_api['SourcePose'](raw, engine)
        clip_start, clip_end = source['frames']
        offset = 100 - clip_start
        preview.align(offset)
        raw_marker = '|' + old_ns + ':YawMarker'
        marker = wrapper + '|' + namespace + ':YawMarker'
        assert cmds.listRelatives(marker, shapes=True, fullPath=True, type='mesh')
        root_positions, root_axes = [], []
        for frame in (source['reference_frame'], clip_start, clip_start + 0.625, clip_end):
            cmds.currentTime(frame)
            expected = {name: world(path) for name, path in source['nodes'].items()}
            root_positions.append(position(expected['Hips']))
            root_axes.append(engine['_axes'](expected['Hips']))
            assert world(marker).isEquivalent(world(raw_marker) * undo_yaw, 5e-4)
            for name, value in expected.items():
                assert value.isEquivalent(world(raw['nodes'][name]) * undo_yaw, 5e-4), (up, frame, name)
            # The existing retarget/pose sampler's heading-relative coordinates
            # must still match, not double-rotate motion or the root trajectory.
            points, raw_points = sampler.pose(frame), old_sampler.pose(frame)
            for name in points:
                assert om.MVector(*points[name]).isEquivalent(om.MVector(*raw_points[name]), 5e-4)
            cmds.currentTime(frame + offset)
            for name, value in expected.items():
                clone = preview.group + source['nodes'][name].replace(namespace + ':', '')
                assert world(clone).isEquivalent(value, 5e-4), (up, frame, name)
        assert (root_positions[-1] - root_positions[1]).length() > 2.0
        assert not root_axes[-1].isEquivalent(root_axes[1], 1e-3)
        preview.close()
        cmds.currentTime(state[0])
        assert all(world(node).isEquivalent(mtx, 1e-8) for node, mtx in before.items())
        assert cmds.keyframe(neighbour, q=True, timeChange=True) == [70.0]
        assert curves(namespace) == curves(old_ns)

        # The standard fixture is already aligned in both scene coordinate bases.
        aligned = app.import_fbx(fbx, canonical_forward=True)
        assert aligned['forward_yaw_degrees'] == 0.0
        assert aligned['joint_roots'][0].count('|') == 2 and not aligned['warnings']
        assert forward(engine['rgbmocap_source_pose'](aligned)).isEquivalent(target_forward, 2e-5)

    cmds.file(new=True, force=True)
    cmds.upAxis(axis='y')
    cmds.currentUnit(time='film', linear='cm', angle='deg')
    raw = app.import_fbx(no_reference)
    report = app.import_fbx(no_reference, canonical_forward=True)
    assert report['forward_yaw_degrees'] is None and u'未统一源朝向' in app._source_text(report), report
    assert report['joint_roots'][0].count('|') == 3
    cmds.currentTime(report['frame_range'][0])
    assert world(report['joint_roots'][0]).isEquivalent(world(raw['joint_roots'][0]), 1e-8)
    assert curves(report['namespace']) == curves(raw['namespace'])
    report = app.import_fbx(os.path.join(scratch, 'unsupported.fbx'), canonical_forward=True)
    assert report['forward_yaw_degrees'] is None and not report['joint_roots'] and report['warnings']
    assert cmds.objExists('|' + report['namespace'] + ':YawMarker')
    # An unexpected failure after reparenting is not silently accepted. Only
    # this new import is removed, with the already imported clips left alone.
    before, state = set(cmds.ls(long=True)), settings()
    next_namespace = app._next_namespace()
    real_set_attr = cmds.setAttr

    def fail_yaw(attr, *args, **kwargs):
        if attr.startswith('|' + next_namespace + ':Forward') and attr.endswith('.rotateY'):
            assert cmds.listRelatives(attr.split('.')[0], children=True)
            raise RuntimeError('synthetic yaw failure')
        return real_set_attr(attr, *args, **kwargs)

    try:
        cmds.setAttr = fail_yaw
        try:
            app.import_fbx(variants[0][4], canonical_forward=True)
        except RuntimeError as exc:
            assert str(exc) == 'synthetic yaw failure', repr(exc)
        else:
            raise AssertionError('Expected normalization failure')
    finally:
        cmds.setAttr = real_set_attr
    assert not cmds.namespace(exists=':' + next_namespace)
    assert set(cmds.ls(long=True)) == before and settings() == state
    print('PASS: +Z / -Y source and native preview, signed rigid yaw and timing, unchanged scene, scoped fallback and cleanup.')


if __name__ == '__main__':
    import maya.standalone
    scratch = tempfile.mkdtemp(prefix='rgbmocap-forward-test-')
    try:
        maya.standalone.initialize(name='python')
        try:
            run(os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), scratch)
        finally:
            maya.standalone.uninitialize()
    finally:
        shutil.rmtree(scratch)
