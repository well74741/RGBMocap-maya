# -*- coding: utf-8 -*-
"""Shared humanoid conventions for the RGBMoCap and Kimodo Maya tools.

This is a data contract, not a Maya retargeting or inference dependency.
Canonical body names follow SOMA. Preserve the order (trunk, proximal limbs,
then distal joints) when applying FK. Source-specific names are aliases only.
Vendored copies in the two tools must stay byte-identical at the same revision.
"""
from __future__ import division

import math

VERSION = 1
SIDES = (('Left', '_L'), ('Right', '_R'))
CORE = (
    ('Hips', 'FKRoot_M', True), ('Spine1', 'FKSpine1_M', False),
    ('Spine2', 'FKSpine2_M', False), ('Chest', 'FKChest_M', True),
    ('Neck2', 'FKNeck_M', False), ('Head', 'FKHead_M', True),
) + tuple((side + src, 'FK' + dst + suffix, required)
          for side, suffix in SIDES
          for src, dst, required in (
              ('Shoulder', 'Scapula', False), ('Arm', 'Shoulder', True),
              ('ForeArm', 'Elbow', True), ('Hand', 'Wrist', True),
              ('Leg', 'Hip', True), ('Shin', 'Knee', True),
              ('Foot', 'Ankle', True), ('ToeBase', 'Toes', False)))
SWITCHES = tuple('FKIK%s%s' % (limb, suffix) for limb in ('Arm', 'Leg')
                 for _, suffix in SIDES) + ('FKIKSpine_M',)
AS_DEFORM = {name: control[2:] for name, control, _ in CORE}
NAMES = frozenset(name for name, _, _ in CORE) | frozenset(('HeadEnd',))
SMPL_SOURCE = dict((name, name) for name, _, _ in CORE)
SMPL_SOURCE.update(Spine1='Spine', Spine2='Spine1', Chest='Spine2', Neck2='Neck',
                   LeftLeg='LeftUpLeg', RightLeg='RightUpLeg', LeftShin='LeftLeg', RightShin='RightLeg')


def y_up_points(positions, up='y'):
    """Return finite canonical xyz tuples in Y-up, without scaling or editing Maya."""
    if up not in ('y', 'z'):
        raise ValueError('Expected a Maya Y- or Z-up axis.')
    result = {}
    for name, position in positions.items():
        if name not in NAMES:
            continue
        x, y, z = (float(position[i]) for i in range(3))
        if all(not (math.isnan(value) or math.isinf(value)) for value in (x, y, z)):
            result[name] = (x, y, z) if up == 'y' else (x, z, -y)
    return result
