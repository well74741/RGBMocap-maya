# -*- coding: utf-8 -*-
"""Run in an isolated Maya 2020 mayapy session, not a live Maya scene."""
from __future__ import unicode_literals

import os
import sys
import unittest

import maya.standalone
import maya.cmds as cmds

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import layer_edit


def _times(curve):
    return cmds.keyframe(curve, query=True, timeChange=True) or []


def _keys(curve):
    return list(zip(_times(curve), cmds.keyframe(curve, query=True, valueChange=True) or []))


def _direct_curve(plug):
    return cmds.connectionInfo(plug, sourceFromDestination=True).split('.')[0]


def _layer_curve(layer, plug):
    return cmds.animLayer(layer, query=True, findCurveForPlug=plug)[0]


class LayerEditTest(unittest.TestCase):
    def setUp(self):
        cmds.file(new=True, force=True)
        self.rig = cmds.createNode('joint', name='rig')
        self.x = self.rig + '.translateX'
        self.y = self.rig + '.translateY'
        self.r = self.rig + '.rotateZ'

    def _fill(self, plug, layer=None, keys=((1, 2), (3, 7), (5, 11), (6, 13))):
        if layer is not None:
            cmds.animLayer(layer, edit=True, attribute=plug, addRelatedKG=False)
        for frame, value in keys:
            flags = dict(time=frame, value=value, dirtyDG=True)
            if layer is not None:
                flags.update(animLayer=layer, noResolve=True)
            self.assertEqual(cmds.setKeyframe(plug, **flags), 1)
        return _layer_curve(layer, plug) if layer else _direct_curve(plug)

    def test_selection_none_root_selected_and_preferred(self):
        self.assertIsNone(layer_edit.current_layer())
        self.assertEqual(layer_edit.layer_label(None), 'BaseAnimation')
        self.assertIsInstance(layer_edit.layer_label(None), type(''))
        cmds.delete(cmds.animLayer('Temporary'))
        root = cmds.animLayer(query=True, root=True)
        self.assertEqual(layer_edit.current_layer(), root)
        a = cmds.animLayer('A')
        b = cmds.animLayer('B')
        with self.assertRaises(RuntimeError):
            layer_edit.current_layer()
        cmds.animLayer(root, edit=True, selected=True)
        self.assertEqual(layer_edit.current_layer(), root)
        cmds.animLayer(a, edit=True, selected=True)
        with self.assertRaises(RuntimeError):
            layer_edit.current_layer()
        cmds.animLayer(a, edit=True, preferred=True)
        self.assertEqual(layer_edit.current_layer(), a)
        cmds.animLayer(root, edit=True, selected=False)
        cmds.animLayer(a, edit=True, selected=False)
        self.assertEqual(layer_edit.current_layer(), a)
        cmds.animLayer(b, edit=True, selected=True)
        self.assertEqual(layer_edit.current_layer(), b)

    def test_insert_direct_base_keeps_foreign_and_fixed_tangents(self):
        curve = self._fill(self.x)
        y_curve = self._fill(self.y)
        y_keys = _keys(y_curve)
        cmds.keyTangent(curve, edit=True, weightedTangents=True)
        cmds.keyTangent(curve, edit=True, time=(3, 3), lock=False, weightLock=False)
        cmds.keyTangent(curve, edit=True, time=(3, 3), inTangentType='fixed', outTangentType='fixed',
                        inAngle=30, outAngle=22, inWeight=1.2, outWeight=0.9)
        cmds.keyframe(curve, edit=True, time=(3, 3), breakdown=True)
        flags = ['inTangentType', 'outTangentType', 'inAngle', 'outAngle',
                 'inWeight', 'outWeight', 'lock', 'weightLock']
        def tangents(frame):
            return [cmds.keyTangent(curve, query=True, time=(frame, frame),
                                    **{str(flag): True})[0] for flag in flags]
        saved = tangents(3)
        layer_edit.prepare(None, [self.x], 3, 5, 'insert')
        # A key at 3 must move to 6, even when a later key already occupies 6.
        self.assertEqual(_keys(curve), [(1, 2), (6, 7), (8, 11), (9, 13)])
        self.assertEqual(_keys(y_curve), y_keys)
        self.assertEqual(cmds.keyframe(curve, query=True, breakdown=True, timeChange=True), [6])
        moved = tangents(6)
        self.assertEqual(moved[:2] + moved[6:], saved[:2] + saved[6:])
        for before, after in zip(saved[2:6], moved[2:6]):
            self.assertAlmostEqual(before, after, places=6)
        layer_edit.key(None, self.rig, 'translateX', 3, 32)
        self.assertAlmostEqual(cmds.getAttr(self.x, time=3), 32)
        self.assertEqual(cmds.ls(type='animLayer'), [])

    def test_explicit_base_can_key_direct_and_layered_plugs(self):
        x_base = self._fill(self.x)
        edit = cmds.animLayer('Other')
        root = cmds.animLayer(query=True, root=True)
        x_other = self._fill(self.x, edit, ((1, 4), (6, 4)))
        other_keys = _keys(x_other)
        cmds.animLayer(edit, edit=True, selected=True, preferred=True)
        layer_edit.prepare(root, ['|' + self.rig + '.tx', self.y], 3, 5, 'overwrite')
        self.assertEqual(_keys(x_base), [(1, 2), (6, 13)])
        layer_edit.key(root, '|' + self.rig, 'tx', 4, 42)
        layer_edit.key(root, self.rig, 'translateY', 4, 31)
        self.assertEqual(_keys(x_base), [(1, 2), (4, 38), (6, 13)])
        self.assertEqual(_keys(_direct_curve(self.y)), [(4, 31)])
        self.assertAlmostEqual(cmds.getAttr(self.x, time=4), 42)
        self.assertAlmostEqual(cmds.getAttr(self.y, time=4), 31)
        self.assertEqual(_keys(x_other), other_keys)
        self.assertEqual(cmds.animLayer(edit, query=True, attribute=True), [self.x])

    def test_nonbase_replace_resolves_weight_and_adds_only_mapped_membership(self):
        base_curve = self._fill(self.x)
        base_keys = _keys(base_curve)
        edit = cmds.animLayer('Edit')
        # An unaffected channel on the very same layer counts as foreign, too.
        foreign = self._fill(self.y, edit)
        original_foreign = _keys(foreign)
        editing = self._fill(self.x, edit)
        other = cmds.animLayer('Preferred')
        other_curve = self._fill(self.x, other, ((1, 3), (6, 3)))
        other_keys = _keys(other_curve)
        cmds.animLayer(other, edit=True, preferred=True, selected=True)
        cmds.animLayer(edit, edit=True, weight=0.35)
        layer_edit.prepare(edit, [self.x, self.r], 3, 4, 'replace')
        self.assertFalse(cmds.objExists(editing))
        self.assertEqual(set(cmds.animLayer(edit, query=True, attribute=True)), {self.x, self.y, self.r})
        cmds.currentTime(1)
        for frame, desired in ((3, 42), (4, 17), (5, 35)):
            layer_edit.key(edit, self.rig, 'translateX', frame, desired)
            layer_edit.key(edit, self.rig, 'rotateZ', frame, desired)
            self.assertAlmostEqual(cmds.getAttr(self.x, time=frame), desired, places=5)
            self.assertAlmostEqual(cmds.getAttr(self.r, time=frame), desired, places=5)
        self.assertEqual(cmds.currentTime(query=True), 1)
        self.assertEqual(_times(_layer_curve(edit, self.x)), [3, 4, 5])
        self.assertEqual(_times(_layer_curve(edit, self.r)), [3, 4, 5])
        self.assertEqual(_keys(base_curve), base_keys)
        self.assertEqual(_keys(foreign), original_foreign)
        self.assertEqual(_keys(other_curve), other_keys)

    def test_passthrough_override_resolves_on_either_side(self):
        base = self._fill(self.x)
        override = cmds.animLayer('Override', override=True)
        root = cmds.animLayer(query=True, root=True)
        curve = self._fill(self.x, override, ((1, 4), (6, 4)))
        cmds.animLayer(override, edit=True, weight=0.3)
        cmds.animLayer(root, edit=True, lock=True)
        base_keys = _keys(base)
        layer_edit.prepare(override, [self.x], 3, 3, 'overwrite')
        layer_edit.key(override, self.rig, 'translateX', 3, 28)
        self.assertAlmostEqual(cmds.getAttr(self.x, time=3), 28)
        self.assertEqual(_keys(base), base_keys)
        cmds.animLayer(root, edit=True, lock=False)
        override_keys = _keys(curve)
        layer_edit.prepare(root, [self.x], 4, 4, 'overwrite')
        layer_edit.key(root, self.rig, 'translateX', 4, 36)
        self.assertAlmostEqual(cmds.getAttr(self.x, time=4), 36)
        self.assertEqual(_keys(curve), override_keys)

    def test_rotation_blend_uses_per_axis_values_and_refuses_by_layer(self):
        edit = cmds.animLayer('Edit')
        cmds.animLayer(edit, edit=True, attribute=self.rig + '.rotate')
        plugs = [self.rig + '.rotate' + axis for axis in 'XYZ']
        layer_edit.prepare(edit, plugs, 2, 2, 'overwrite')
        for plug, value in zip(plugs, (45, 53, 16)):
            layer_edit.key(edit, self.rig, plug.split('.')[-1], 2, value)
        for plug, value in zip(plugs, (45, 53, 16)):
            self.assertAlmostEqual(cmds.getAttr(plug, time=2), value)
        curve = _layer_curve(edit, self.r)
        saved = _keys(curve)
        cmds.setAttr(edit + '.rotationAccumulationMode', 1)
        with self.assertRaises(RuntimeError):
            layer_edit.prepare(edit, plugs, 2, 2, 'replace')
        self.assertEqual(_keys(curve), saved)

    def test_cuts_do_not_replace_key_clipboard(self):
        donor_plug = self.rig + '.translateZ'
        donor = self._fill(donor_plug, keys=((8, 80), (10, 100)))
        cmds.copyKey(donor, animation='objects')
        for mode, plug in (('overwrite', self.x), ('replace', self.y)):
            curve = self._fill(plug)
            layer_edit.prepare(None, [plug], 3, 5, mode)
            if mode == 'overwrite':
                self.assertEqual(_keys(curve), [(1, 2), (6, 13)])
            else:
                self.assertFalse(cmds.objExists(curve))
            target = cmds.createNode('transform', name='clipboardTarget') + '.translateX'
            self.assertEqual(cmds.pasteKey(target, animation='objects', time=(20,), option='merge'), 1)
            self.assertEqual(_keys(_direct_curve(target)), [(20, 80), (22, 100)])

    def test_caller_chunk_undo_restores_membership_and_curves(self):
        edit = cmds.animLayer('Edit')
        curve = self._fill(self.x, edit)
        original = _keys(curve)
        foreign = self._fill(self.y)
        original_foreign = _keys(foreign)
        cmds.undoInfo(openChunk=True, chunkName='RetargetTest')
        try:
            layer_edit.prepare(edit, [self.x, self.r], 3, 4, 'insert')
            self.assertEqual(_times(curve), [1, 5, 7, 8])
            layer_edit.key(edit, self.rig, 'translateX', 3, 16)
            layer_edit.key(edit, self.rig, 'rotateZ', 3, 25)
            with self.assertRaises(RuntimeError):
                layer_edit.key(edit, self.rig, 'translateY', 3, 8)
        finally:
            cmds.undoInfo(closeChunk=True)
        cmds.undo()
        self.assertEqual(_keys(curve), original)
        self.assertEqual(_keys(foreign), original_foreign)
        self.assertEqual(cmds.animLayer(edit, query=True, attribute=True), [self.x])
        self.assertEqual(cmds.connectionInfo(self.r, sourceFromDestination=True), '')

    def test_unsafe_layers_and_channels_are_refused(self):
        base = self._fill(self.x)
        edit = cmds.animLayer('Edit')
        root = cmds.animLayer(query=True, root=True)
        original = _keys(base)
        for flag, value, default in [('lock', True, False), ('mute', True, False), ('weight', 0.0, 1.0)]:
            cmds.animLayer(edit, edit=True, **{str(flag): value})
            with self.assertRaises(RuntimeError):
                layer_edit.prepare(edit, [self.x], 1, 6, 'replace')
            cmds.animLayer(edit, edit=True, **{str(flag): default})
        mask = cmds.animLayer('Mask', override=True)
        cmds.animLayer(mask, edit=True, attribute=self.x)
        with self.assertRaises(RuntimeError):
            layer_edit.prepare(root, [self.x], 1, 6, 'replace')
        self.assertEqual(_keys(base), original)
        self.assertFalse(cmds.animLayer(edit, query=True, attribute=True))
        driver = cmds.createNode('transform', name='Driver')
        cmds.connectAttr(driver + '.rotate', self.rig + '.rotate')
        with self.assertRaises(RuntimeError):
            layer_edit.prepare(edit, [self.r], 1, 6, 'replace')
        self.assertEqual(cmds.connectionInfo(self.r, sourceFromDestination=True), driver + '.rotate')
        cmds.connectAttr(base + '.output', driver + '.translateX')
        cmds.animLayer(mask, edit=True, mute=True)
        with self.assertRaises(RuntimeError):
            layer_edit.prepare(root, [self.x], 1, 6, 'replace')
        self.assertEqual(_keys(base), original)


def setUpModule():
    maya.standalone.initialize(name='python')


def tearDownModule():
    maya.standalone.uninitialize()


if __name__ == '__main__':
    unittest.main(verbosity=2)
