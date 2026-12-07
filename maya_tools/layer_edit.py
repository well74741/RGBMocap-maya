# -*- coding: utf-8 -*-
"""Animation-layer key policy for the retargeter's caller-owned undo chunk."""
from __future__ import unicode_literals

import math

import maya.cmds as cmds
from maya.api import OpenMaya as om

try:
    _text = unicode
except NameError:
    _text = str

_EPSILON = 1e-8
_CURVE_TYPES = ('animCurveTA', 'animCurveTL', 'animCurveTU')
_SCALAR_TYPES = ('doubleAngle', 'doubleLinear', 'double', 'float')


def current_layer():
    """Return the explicit editor target; never guess among non-base layers."""
    layers = cmds.ls(type='animLayer') or []
    if not layers:
        return None
    root = cmds.animLayer(query=True, root=True)
    if root not in layers:
        raise RuntimeError('Cannot identify the root animation layer.')
    if len(layers) == 1:
        return root
    selected = [name for name in layers if cmds.animLayer(name, query=True, selected=True)]
    if len(selected) == 1:
        return selected[0]
    preferred = [name for name in (selected or layers)
                 if cmds.animLayer(name, query=True, preferred=True)]
    if len(preferred) == 1:
        return preferred[0]
    raise RuntimeError('Select exactly one animation layer (or BaseAnimation) before retargeting.')


def layer_label(layer):
    return _text(layer) if layer is not None else 'BaseAnimation'


def _finite(value):
    value = float(value)
    if math.isnan(value) or math.isinf(value):
        raise ValueError('Frame numbers and key values must be finite.')
    return value


def _value(plug, frame):
    return cmds.getAttr(plug, time=frame)


def _has_weight(weight):
    return weight > _EPSILON and not math.isinf(weight)


def _check_layer(layer, frame):
    root = cmds.animLayer(query=True, root=True)
    if layer is None:
        if root or cmds.ls(type='animLayer'):
            raise RuntimeError('Animation layers exist; specify an explicit layer.')
    else:
        if not root or not cmds.animLayer(layer, query=True, exists=True):
            raise RuntimeError('Animation layer no longer exists: {}'.format(layer))
        visited = set()
        name = layer
        while name:
            if name in visited:
                raise RuntimeError('Cannot resolve animation layer ancestry: {}'.format(layer))
            visited.add(name)
            # Locking BaseAnimation protects its keys, not editable child layers.
            check_lock = name != root or name == layer
            if ((check_lock and cmds.animLayer(name, query=True, lock=True)) or
                    cmds.animLayer(name, query=True, mute=True)):
                raise RuntimeError('Animation layer is locked or muted: {}'.format(name))
            if name == root:
                break
            name = cmds.animLayer(name, query=True, parent=True)
        if name != root:
            raise RuntimeError('Cannot resolve animation layer ancestry: {}'.format(layer))
        if (not _has_weight(_value(layer + '.weight', frame)) or
                not _has_weight(_value(layer + '.foregroundWeight', frame))):
            raise RuntimeError('Animation layer has no effective weight at frame {}: {}'.format(frame, layer))
    if cmds.objExists('time1.enableTimewarp') and cmds.getAttr('time1.enableTimewarp'):
        raise RuntimeError('Cannot edit animation keys with a global time warp enabled.')
    return root


def _plug_id(plug):
    return om.MSelectionList().add(plug).getPlug(0)


def _source(plug):
    source = cmds.connectionInfo(plug, sourceFromDestination=True)
    if source and not cmds.connectionInfo(plug, isExactDestination=True):
        raise RuntimeError('Cannot safely edit a compound-driven channel: {}'.format(plug))
    return source


def _sole_destination(source, destination):
    outputs = cmds.connectionInfo(source, destinationFromSource=True) or []
    if len(outputs) != 1 or _plug_id(outputs[0]) != _plug_id(destination):
        raise RuntimeError('Cannot safely edit a shared animation output: {}'.format(source))


def _curve(source, destination, owned):
    if not source:
        return None
    curve, attr = source.split('.', 1)
    if attr != 'output' or cmds.nodeType(curve) not in _CURVE_TYPES:
        raise RuntimeError('Cannot safely edit a driven channel: {}'.format(destination))
    if owned:
        _sole_destination(source, destination)
        if (cmds.connectionInfo(curve + '.input', isDestination=True) or
                cmds.connectionInfo(curve + '.keyTimeValue', getLockedAncestor=True) or
                any(cmds.lockNode(curve, query=True, lock=True) or [])):
            raise RuntimeError('Cannot edit a locked or retimed animation curve: {}'.format(curve))
    return curve


def _target(layer, root, plug, frame):
    """Trace the real blend chain; agree with Maya before editing an owned curve.

    Returns (curve or None, needs membership). Maya's root query does not list
    direct curves on plugs that are not yet on an animation blend stack.
    """
    if (cmds.getAttr(plug, type=True) not in _SCALAR_TYPES or
            not cmds.getAttr(plug, keyable=True) or
            cmds.connectionInfo(plug, getLockedAncestor=True)):
        raise RuntimeError('Not an editable scalar channel: {}'.format(plug))
    is_base = layer == root
    desired = None if is_base else cmds.animLayer(layer, query=True, layeredPlug=plug)
    desired = _plug_id(desired) if desired else None
    dest = plug
    target_input = None
    visited = set()
    while True:
        source = _source(dest)
        if not source:
            break
        node, out = source.split('.', 1)
        if 'animBlendNodeBase' not in cmds.nodeType(node, inherited=True):
            break
        if out not in ('output', 'outputX', 'outputY', 'outputZ') or node in visited:
            raise RuntimeError('Cannot identify the animation blend path for {}'.format(plug))
        visited.add(node)
        _sole_destination(source, dest)
        fg = _source(node + '.weightB').rsplit('.', 1)
        if (len(fg) != 2 or fg[1] != 'foregroundWeight' or
                cmds.nodeType(fg[0]) != 'animLayer' or
                _source(node + '.weightA') != fg[0] + '.backgroundWeight'):
            raise RuntimeError('Cannot verify the animation blend owner for {}'.format(plug))
        suffix = out[len('output'):]
        input_b = node + '.inputB' + suffix
        if target_input is None:
            target_here = desired is not None and desired == _plug_id(input_b)
            if target_here and fg[0] != layer:
                raise RuntimeError('Cannot verify the animation layer input owner for {}'.format(plug))
            weight = node + ('.weightB' if target_here else '.weightA')
            # If not a member yet, Maya may add the target above this blend.
            if (is_base or desired) and not _has_weight(_value(weight, frame)):
                raise RuntimeError('Animation layer is masked at frame {} for {}'.format(frame, plug))
            if suffix and cmds.objExists(node + '.accumulationMode') and _value(node + '.accumulationMode', frame):
                raise RuntimeError('Cannot safely key individual axes with By Layer rotation: {}'.format(plug))
            if target_here:
                target_input = input_b
        dest = node + '.inputA' + suffix
    base_curve = _curve(source, dest, is_base)
    if is_base:
        target_input = dest
        curve = base_curve
    elif not desired:
        return None, True
    elif target_input:
        curve = _curve(_source(target_input), target_input, True)
    else:
        raise RuntimeError('Cannot identify the animation layer input for {}'.format(plug))
    if cmds.connectionInfo(target_input, getLockedAncestor=True):
        raise RuntimeError('Animation layer input is locked: {}'.format(target_input))
    if layer is not None and (visited or not is_base):
        reported = cmds.animLayer(layer, query=True, findCurveForPlug=plug) or []
        if reported != ([curve] if curve else []):
            raise RuntimeError('Cannot verify the owner of the animation curve for {}'.format(plug))
    return curve, False


def _targets(layer, root, plugs, start, end):
    curves, missing = set(), []
    for plug in plugs:
        curve, needs_membership = _target(layer, root, plug, start)
        if end != start:
            _target(layer, root, plug, end)
        if curve:
            curves.add(curve)
        if needs_membership:
            missing.append(plug)
    return curves, missing


def prepare(layer, plugs, start, end, mode):
    """Apply the requested key policy to mapped plugs inside the caller's undo chunk."""
    start, end = _finite(start), _finite(end)
    if end < start or mode not in ('insert', 'overwrite', 'replace'):
        raise ValueError('Expected start <= end and insert, overwrite, or replace mode.')
    offset = _finite(end - start + 1) if mode == 'insert' else None
    root = _check_layer(layer, start)
    if end != start:
        _check_layer(layer, end)
    plugs = list(plugs)
    curves, missing = _targets(layer, root, plugs, start, end)
    if missing:
        for plug in missing:
            # Recheck aliases/duplicates before editing the layer's membership.
            if not cmds.animLayer(layer, query=True, layeredPlug=plug):
                cmds.animLayer(layer, edit=True, attribute=plug, addRelatedKG=False)
        # Adding membership can rewire the blend graph. Verify ownership again.
        curves, missing = _targets(layer, root, plugs, start, end)
        if missing:
            raise RuntimeError('Could not add {} to {}'.format(missing[0], layer))

    for curve in sorted(curves):
        if mode == 'insert':
            times = cmds.keyframe(curve, query=True, timeChange=True) or []
            if times and times[-1] >= start:
                # Move the existing keys in one operation, retaining their tangent types,
                # fixed tangent values/weights, and key metadata. Maya recomputes auto tangents.
                moved = cmds.keyframe(curve, edit=True, animation='objects', time=(start, times[-1]),
                                      relative=True, timeChange=offset, option='over')
                if moved != 1:
                    raise RuntimeError('Maya did not move the keys on {}'.format(curve))
        else:
            flags = dict(time=(start, end)) if mode == 'overwrite' else {}
            cmds.cutKey(curve, animation='objects', clear=True, option='keys', **flags)
            if cmds.objExists(curve) and cmds.keyframe(curve, query=True, keyframeCount=True, **flags):
                raise RuntimeError('Maya did not clear the requested keys on {}'.format(curve))


def key(layer, node, attr, t, value):
    """Key a desired evaluated value or raise so the caller can roll back."""
    t, value = _finite(t), _finite(value)
    plug = node + '.' + attr
    root = _check_layer(layer, t)
    previous, missing = _target(layer, root, plug, t)
    if missing:
        raise RuntimeError('Channel is not on {}: {}'.format(layer, plug))
    flags = dict(time=t, value=value, insertBlend=False, dirtyDG=True)
    # Maya resolves the scene-space value against base/other contributions and
    # layer weights. Verify: Maya 2020 does not resolve every blend configuration.
    if layer is None:
        count = cmds.setKeyframe(plug, **flags)
    else:
        count = cmds.setKeyframe(plug, animLayer=layer, **flags)
    if count != 1:
        raise RuntimeError('Maya did not key {} on {}'.format(plug, layer_label(layer)))
    curve, missing = _target(layer, root, plug, t)
    if (missing or not curve or (previous and previous != curve) or
            cmds.keyframe(curve, query=True, keyframeCount=True, time=(t, t)) != 1):
        raise RuntimeError('Could not verify key ownership for {} on {}'.format(plug, layer_label(layer)))
    actual = _value(plug, t)
    # Maya may round tiny values on resolved layers (e.g. 1.7e-6 degrees
    # to zero). This is far below the smallest meaningful bake precision.
    if not abs(actual - value) <= 1e-5 + abs(value) * 1e-8:
        raise RuntimeError('Maya did not resolve {} on {} at frame {} (wanted {}, evaluated {}).'.format(
            plug, layer_label(layer), t, value, actual))
