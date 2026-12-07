# -*- coding: utf-8 -*-
"""Run with mayapy -B test_zero_reference.py (no scene or assets needed)."""
from __future__ import print_function

import math
import os
import sys
import unittest

from maya import cmds
from maya.api import OpenMaya as om

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from zero_reference import capture


def transform(name, parent=None, **attrs):
    node = (cmds.createNode('transform', name=name, parent=parent) if parent else
            cmds.createNode('transform', name=name))
    node = cmds.ls(node, long=True)[0]
    for attr, value in attrs.items():
        if isinstance(value, tuple):
            cmds.setAttr(node + '.' + attr, *value)
        else:
            cmds.setAttr(node + '.' + attr, value)
    return node


def offset(node, angles, shift):
    values = list(om.MEulerRotation(*[math.radians(v) for v in angles]).asMatrix())
    values[12:15] = shift
    cmds.setAttr(node + '.offsetParentMatrix', *values, type='matrix')


def measured(nodes):
    return ({key: cmds.xform(node, q=True, ws=True, rotatePivot=True) for key, node in nodes.items()},
            {key: cmds.xform(node, q=True, ws=True, matrix=True) for key, node in nodes.items()})


class ZeroReferenceTest(unittest.TestCase):
    def setUp(self):
        cmds.file(new=True, force=True)
        cmds.currentUnit(linear='cm', angle='deg')

    def assertMatches(self, virtual, expected):
        for actual_by_name, expected_by_name in zip(virtual, expected):
            self.assertEqual(set(actual_by_name), set(expected_by_name))
            for name, actual in actual_by_name.items():
                error = max(abs(a - b) for a, b in zip(actual, expected_by_name[name]))
                self.assertLess(error, 1.0e-8, (name, list(actual), expected_by_name[name]))

    def test_virtual_matches_measured_reset(self):
        cmds.namespace(add='hero')
        scene = transform('ScenePlacement', t=(23, 4, -9), r=(-5, 29, 8))
        main = transform('hero:Main', scene, t=(16, 0, 10), r=(8, 22, -15), s=(1.8, 1.8, 1.8))
        root = transform('hero:RootX_M', main, t=(-4, 12, 7), r=(-4, 13, 7))
        shoulder_offset = transform('hero:FKOffsetShoulder_R', root, t=(-17, 35, 2),
                                    r=(7, 15, 31), s=(-1, 1, 1))
        shoulder = transform('hero:FKShoulder_R', shoulder_offset, t=(0, 2.8, 0), r=(0, 0, 16),
                             rotateOrder=5, rotateAxis=(17, -38, 24),
                             rotatePivot=(3, 2, -3), rotatePivotTranslate=(0.1, 0.5, -0.25),
                             scalePivot=(1, 0.8, -1), scalePivotTranslate=(-0.2, 0.3, 0.8),
                             s=(1.2, 0.8, 0.9), shear=(0.4, -0.2, 0.1))
        cmds.setAttr(shoulder + '.ty', lock=True)
        cmds.setAttr(shoulder + '.rz', lock=True)
        offset(shoulder, (23, 34, -12), (0.2, 4, -1))
        elbow_offset = transform('hero:FKOffsetElbow_R', shoulder, t=(22, -6, 4),
                                 r=(0, 0, 13), rotateAxis=(17, 29, -3))
        driver = transform('ExternalDriver', r=(3, -5, 1), t=(2, 0, 1))
        cmds.connectAttr(driver + '.worldMatrix[0]', elbow_offset + '.offsetParentMatrix')
        elbow = transform('hero:FKElbow_R', elbow_offset, rotateOrder=4, rotateAxis=(14, -5, 28),
                          rotatePivot=(-3, 1, 0), rotatePivotTranslate=(0.3, -0.2, 0.2))
        elbow_twist = transform('hero:TwistOffset', elbow, r=(10, -8, 7), t=(1, 8, 0))
        offset(elbow_twist, (-12, 2, 7), (7, 0, 1))
        wrist = transform('hero:FKWrist_R', elbow_twist, t=(0, 0, 2), rotateOrder=2)
        cmds.setAttr(wrist + '.tz', keyable=False, channelBox=False)
        cmds.setAttr(wrist + '.tx', keyable=False, channelBox=True)
        ik = transform('hero:IKArm_R', wrist, t=(6, 4, 7), r=(21, 5, 16), rotatePivot=(3, 0, 0))
        detached = transform('hero:DetachedAttachment', elbow, inheritsTransform=False,
                             t=(8, 3, 1), r=(20, 3, 1), rotatePivot=(0.4, 0.8, 0.2))
        offset(detached, (9, 3, 0), (7, 8, 9))
        nodes = {'shoulder': shoulder, 'elbow': elbow, 'wrist': wrist, 'ik': ik,
                 'main': main, 'root_motion': root, 'detached': detached}
        neutral = measured(nodes)

        moved = {shoulder: {'tx': 3.2, 'tz': -1.7, 'rx': 63., 'ry': -24.},
                 elbow: {'translate': (9., -4., 1.), 'rotate': (-31., 21., -47.)},
                 wrist: {'tx': 1.7, 'ty': 3.8, 'rotate': (73., -19., 14.)}}
        for node, changes in moved.items():
            for attr, value in changes.items():
                cmds.setAttr(node + '.' + attr, *(value if isinstance(value, tuple) else (value,)))
        cmds.select(elbow, replace=True)
        cmds.currentTime(9)
        posed = measured(nodes)
        self.assertGreater(sum(abs(a-b) for a, b in zip(posed[0]['wrist'], neutral[0]['wrist'])), 10.)
        uuids = set(cmds.ls(uuid=True))
        cmds.file(modified=False)
        virtual = capture(nodes)
        self.assertIsInstance(virtual[0]['wrist'], om.MVector)
        self.assertIsInstance(virtual[1]['wrist'], om.MMatrix)
        self.assertFalse(cmds.file(q=True, modified=True))
        self.assertEqual(set(cmds.ls(uuid=True)), uuids)
        self.assertEqual(cmds.ls(selection=True, long=True), [elbow])
        self.assertEqual(cmds.currentTime(q=True), 9)
        self.assertEqual(posed, measured(nodes))

        # Real scene reset, on this synthetic fixture only, measured with xform.
        for node, changes in moved.items():
            for attr, value in changes.items():
                cmds.setAttr(node + '.' + attr, *((0.,) * (3 if isinstance(value, tuple) else 1)))
        self.assertMatches(virtual, measured(nodes))
        self.assertMatches(virtual, neutral)

    def test_animation_is_read_without_mutation(self):
        shoulder = transform('FKShoulder_L', rotateAxis=(11, 5, 6), rotateOrder=3)
        elbow = transform('ElbowOffset', shoulder, t=(19, -12, 1))
        wrist = transform('FKWrist_L', elbow, t=(0, 0, 0))
        # Internal Maya units are cm/radians irrespective of these UI units.
        cmds.currentUnit(linear='m', angle='rad')
        # Maya xform in API units is not guaranteed; use world API for this test.
        neutral = capture({'wrist': wrist})
        for attr, value in (('rx', 1.2), ('ty', 0.45)):
            cmds.setKeyframe(shoulder, attribute=attr, time=1, value=0.)
            cmds.setKeyframe(shoulder, attribute=attr, time=10, value=value)
        cmds.currentTime(10)
        curves = cmds.listConnections(shoulder, source=True, destination=False, type='animCurve')
        before = {curve: cmds.keyframe(curve, q=True, valueChange=True) for curve in curves}
        self.assertEqual(len(before), 2)
        self.assertGreater((capture({'wrist': wrist})[0]['wrist'] - neutral[0]['wrist']).length(), 5.)
        virtual = capture({'shoulder': shoulder, 'wrist': wrist})
        self.assertMatches(({'wrist': virtual[0]['wrist']}, {'wrist': virtual[1]['wrist']}), neutral)
        self.assertEqual(cmds.currentTime(q=True), 10)
        self.assertEqual({curve: cmds.keyframe(curve, q=True, valueChange=True) for curve in curves}, before)
        cmds.currentTime(1)
        self.assertMatches(virtual, capture({'shoulder': shoulder, 'wrist': wrist}))

    def test_ik_end_rotation_only(self):
        parent = transform('IKSpace', t=(31, 8, 6), r=(30, -20, 11))
        end = transform('IKLeg_L', parent, t=(4, 5, 12), rotateAxis=(14, -17, 23),
                        rotateOrder=1, rotatePivot=(3, 2, 4))
        offset(end, (7, 9, 2), (-1, 2, -3))
        nodes = {'Leg_L': end, 'parent': parent}
        cmds.setAttr(end + '.rotate', 24, 38, -12)
        cmds.setAttr(end + '.translate', 5, 9, 18)
        posed = measured(nodes)
        self.assertMatches(capture({'aux': end}), measured({'aux': end}))
        virtual = capture(nodes)
        self.assertEqual(posed, measured(nodes))
        self.assertGreater(max(abs(a-b) for a, b in zip(posed[1]['Leg_L'], virtual[1]['Leg_L'])), 0.3)
        cmds.setAttr(end + '.rotate', 0., 0., 0.)
        self.assertMatches(virtual, measured(nodes))

    def test_refuses_cross_link_indirectly_driven_by_fk_ancestry(self):
        shoulder = transform('FKShoulder_L', ry=50)
        proxy = transform('DriverBelowShoulder', shoulder, tx=3)
        driver = cmds.createNode('decomposeMatrix')
        offset_group = transform('ElbowOffset')
        elbow = transform('FKElbow_L', offset_group)
        cmds.connectAttr(proxy + '.worldMatrix[0]', driver + '.inputMatrix')
        cmds.connectAttr(driver + '.outputTranslate', offset_group + '.translate')
        with self.assertRaises(ValueError) as error:
            capture({'shoulder': shoulder, 'elbow': elbow})
        self.assertIn('ElbowOffset.translate:', str(error.exception))
        self.assertIn('depends on a control being reset', str(error.exception))

    def test_joint_driver_is_readable_at_zero_but_cannot_be_recomputed(self):
        joint = cmds.createNode('joint', name='SolverDrivenJoint')
        shoulder = transform('FKShoulder_L')
        cmds.connectAttr(joint + '.worldMatrix[0]', shoulder + '.offsetParentMatrix')
        self.assertMatches(capture({'shoulder': shoulder}), measured({'shoulder': shoulder}))
        cmds.setAttr(shoulder + '.rotateY', 20.)
        with self.assertRaises(ValueError) as error:
            capture({'shoulder': shoulder})
        self.assertIn('Cannot verify the driver', str(error.exception))

    def test_refuses_non_animation_driver_on_reset_channel(self):
        shoulder = transform('FKShoulder_L')
        driver = transform('Driver', rx=37)
        cmds.connectAttr(driver + '.rx', shoulder + '.ry')
        with self.assertRaises(ValueError) as error:
            capture({'shoulder': shoulder})
        self.assertIn('non-animation-driven channel: |FKShoulder_L.rotateY', str(error.exception))


if __name__ == '__main__':
    import maya.standalone
    maya.standalone.initialize(name='python')
    try:
        result = unittest.main(exit=False).result
    finally:
        maya.standalone.uninitialize()
    sys.exit(0 if result.wasSuccessful() else 1)
