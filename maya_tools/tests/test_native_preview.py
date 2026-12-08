# -*- coding: utf-8 -*-
"""Standalone Maya 2020 regression. Use mayapy -B test_native_preview.py PROJECT FBX."""
from __future__ import print_function

import os
import sys


def run(project, fbx):
    from maya import cmds, mel
    from maya.api import OpenMaya as om
    sys.path.insert(0, project)
    from rgbmocap_maya import _load_sibling, _playback_range, _retarget_engine, import_fbx
    preview_api = _load_sibling('native_preview')
    preview_type = preview_api['NativePreview']
    engine = _retarget_engine()
    assert preview_api['HEAD_SCALE'] == 1.30
    mel.eval('source "currentTimeUnitToDisplayFPSString.mel";')

    def world(path):
        return engine['_dag'](path).inclusiveMatrix()

    def snapshot(curves):
        return [(node, cmds.ls(node, uuid=True), cmds.keyframe(node, q=True, timeChange=True),
                 cmds.keyframe(node, q=True, valueChange=True), cmds.listConnections(node, p=True, c=True))
                for node in curves]

    def blocked(preview, external):
        try:
            preview.close()
        except RuntimeError:
            assert cmds.objExists(preview.group) and cmds.objExists(external)
        else:
            raise AssertionError('Close removed a preview connected to another scene node')

    for up, linear, angle in (('y', 'cm', 'deg'), ('z', 'm', 'rad')):
        cmds.file(new=True, force=True)
        if cmds.upAxis(q=True, axis=True) != up:
            cmds.upAxis(axis=up)
        cmds.currentUnit(linear=linear, angle=angle, time='film')
        cmds.undoInfo(state=True)
        report = import_fbx(fbx)
        namespace = report['namespace']
        curves = sorted(cmds.ls(namespace + ':*', type=('animCurveTA', 'animCurveTL', 'animCurveTU')))
        source = engine['rgbmocap_source_pose'](report)
        raw_root = '|' + source['nodes']['Hips'].split('|')[1]
        # The FBX container can carry real transform animation as well as visibility.
        cmds.namespace(set=':' + namespace)
        cmds.setKeyframe(raw_root, attribute='translateX', t=0, v=0)
        cmds.setKeyframe(raw_root, attribute='translateX', t=8, v=om.MDistance.internalToUI(19.0))
        cmds.namespace(set=':')
        cmds.setAttr(raw_root + '.visibility', False)
        curves = snapshot(curves + list(cmds.listConnections(raw_root + '.translateX', s=True, d=False)))
        before = set(cmds.ls(long=True))
        sibling = cmds.createNode('transform', name='UnrelatedPreviewNeighbour')
        cmds.currentTime(16)
        keep_range = _playback_range()
        keep_selection = cmds.ls(sl=True, long=True)
        # Creation/cleanup work even from a nested current namespace.
        cmds.namespace(add='other')
        cmds.namespace(add='nested', parent=':other')
        cmds.namespace(set=':other:nested')
        cmds.namespace(relativeNames=True)
        preview = preview_type(source, engine)
        preview.align(12)
        assert cmds.namespace(q=True, relativeNames=True)
        assert cmds.namespaceInfo(currentNamespace=True, absoluteName=True) == ':other:nested'
        cmds.namespace(relativeNames=False)
        assert keep_selection == cmds.ls(sl=True, long=True)
        assert cmds.currentTime(q=True) == 16 and _playback_range() == keep_range
        assert cmds.undoInfo(q=True, state=True)
        cmds.namespace(set=':')

        group = preview.group
        clones = {name: group + '|' + path.lstrip('|').replace(namespace + ':', '')
                  for name, path in source['nodes'].items()}
        shapes = cmds.listRelatives(group, allDescendents=True, fullPath=True, type='mesh')
        assert len(shapes) >= 15
        assert all(cmds.getAttr(n + '.displayColors') for n in shapes)
        assert all(cmds.getAttr(n + '.drawStyle') == 2 for n in clones.values())
        cmds.currentTime(12)
        bbox = cmds.exactWorldBoundingBox(group, ignoreInvisible=True)
        vertical = 1 if up == 'y' else 2
        height_cm = om.MDistance.uiToInternal(bbox[vertical + 3] - bbox[vertical])
        assert 165 < height_cm < 195, height_cm
        assert not cmds.getAttr(raw_root + '.visibility')

        sampler = preview_api['SourcePose'](source, engine)
        # Use the bake engine's exact frame pairing, including the non-integer tail.
        shifted = dict(source, frames=(2.0, source['frames'][1]))
        for start in (102.0, -400.0, 48600.25, 6.0):
            pairs = engine['_span'](shifted, start)
            preview.align(start - pairs[0][0])
            for raw_frame, timeline_frame in pairs:
                cmds.currentTime(raw_frame)
                expected = {name: world(path) for name, path in source['nodes'].items()}
                cmds.currentTime(timeline_frame)
                sample = sampler.pose(raw_frame)
                assert abs(cmds.currentTime(q=True) - timeline_frame) < 1e-6
                for name, path in clones.items():
                    actual = world(path)
                    assert actual.isEquivalent(expected[name], 2e-5), (up, raw_frame, timeline_frame, name)
                    mtx = expected[name]
                    x, y, z = sample[name]
                    assert (om.MVector(x, y, z) - om.MVector(mtx[12], mtx[13], mtx[14]) * sampler.front).length() < 2e-5
        assert snapshot([row[0] for row in curves]) == curves
        engine['_unchanged'](source['guid'])

        # Refuse to delete unrelated DAG descendants or outgoing/incoming DG connections.
        child = cmds.createNode('transform', name='ExternalChild', parent=group)
        blocked(preview, child)
        cmds.delete(child)
        matrix = cmds.createNode('multMatrix', name='ExternalMatrix')
        cmds.connectAttr(group + '.worldMatrix[0]', matrix + '.matrixIn[0]')
        blocked(preview, matrix)
        cmds.delete(matrix)
        cmds.connectAttr(sibling + '.translateX', group + '.translateX')
        blocked(preview, sibling)
        cmds.disconnectAttr(sibling + '.translateX', group + '.translateX')

        # No original animation/geometry dependencies: remove the raw import and
        # confirm that even when the clip is aligned the proxy still plays.
        preview.align(40)
        cmds.currentTime(41)
        wrist_before = world(clones['LeftHand'])
        cmds.namespace(removeNamespace=':' + namespace, deleteNamespaceContent=True)
        assert world(clones['LeftHand']).isEquivalent(wrist_before, 2e-5)
        cmds.currentTime(48)
        assert not world(clones['LeftHand']).isEquivalent(wrist_before, 1e-3)
        preview.close()
        preview.close()
        assert preview.group is None and not cmds.objExists(group) and cmds.objExists(sibling)
        added = set(cmds.ls(long=True)) - before
        assert added == set(cmds.ls(sibling, long=True)), added

    # Reject unsupported motion drivers before creating a single preview node.
    report = import_fbx(fbx)
    source = engine['rgbmocap_source_pose'](report)

    def cannot_build(candidate):
        before = set(cmds.ls(long=True))
        try:
            preview_type(candidate, engine)
        except ValueError:
            pass
        else:
            raise AssertionError('An invalid preview source was accepted')
        assert set(cmds.ls(long=True)) == before

    # A late build failure after duplicating curves must also leave no nodes.
    bad_pos = dict(source['pos'], Head=source['pos']['LeftFoot'] - om.MVector(0, 0, 20))
    cannot_build(dict(source, pos=bad_pos))
    driver = cmds.createNode('multiplyDivide', name='UnsupportedMotionDriver')
    cmds.connectAttr(driver + '.outputX', source['nodes']['Hips'] + '.scaleX', force=True)
    cannot_build(source)
    print('PASS: Maya-native geometry, exact retarget frame pairing, cm/Y-up and meter/Z-up, independent curves and safe teardown.')


if __name__ == '__main__':
    import maya.standalone
    maya.standalone.initialize(name='python')
    try:
        run(*(os.path.abspath(p) for p in sys.argv[1:3]))
    finally:
        maya.standalone.uninitialize()
