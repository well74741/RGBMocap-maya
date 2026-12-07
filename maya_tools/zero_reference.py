# -*- coding: utf-8 -*-
"""Read-only virtual zero reference for AdvancedSkeleton FK controls."""

from maya.api import OpenMaya as om


# Inputs to a standard transform that are retained, not reset to defaults.
_STRUCTURAL = ('scale', 'shear', 'rotateOrder', 'rotateAxis', 'rotatePivot',
               'rotatePivotTranslate', 'scalePivot', 'scalePivotTranslate',
               'offsetParentMatrix', 'inheritsTransform')
_TRANSFORM = om.MSpace.kTransform
# The retargeter also samples the four standard IK end-control orientations.
_IK_ENDS = {'Arm_L': 'IKArm_L', 'Arm_R': 'IKArm_R', 'Leg_L': 'IKLeg_L', 'Leg_R': 'IKLeg_R'}


def _dag(node):
    selection = om.MSelectionList()
    try:
        if node.startswith('|'):
            selection.add(node)
            dag = selection.getDagPath(0)
            if dag.fullPathName() == node:
                return dag
    except (AttributeError, RuntimeError, TypeError, ValueError):
        pass
    raise ValueError(u'Expected a full Maya transform path: %s' % node)


def _id(fn):
    return fn.uuid().asString()


def _inputs(plug):
    # A compound connection need not appear on its individual child plugs.
    yield plug
    if plug.isCompound:
        for i in range(plug.numChildren()):
            for child in _inputs(plug.child(i)):
                yield child


def _plan(fn, path, reset, retained):
    for name in _STRUCTURAL:
        if fn.hasAttribute(name):
            for plug in _inputs(fn.findPlug(name, False)):
                if plug.isDestination:
                    retained.append((path + '.' + name, plug.sourceWithConversion()))

    edits = {}
    for name, default_unit in (('rotate', 'asRadians'), ('translate', 'asCentimeters')):
        parent = fn.findPlug(name, False)
        if parent.isDestination:
            retained.append((path + '.' + name, parent.sourceWithConversion()))
        values = {}
        for i in range(3):
            plug = parent.child(i)
            if (name in reset and not parent.isLocked and not plug.isLocked and
                    (plug.isKeyable or plug.isChannelBox)):
                driven = plug if plug.isDestination else parent
                if driven.isDestination:
                    kind = om.MFnDependencyNode(driven.source().node()).typeName
                    if not kind.startswith(('animCurveT', 'animBlendNode')):
                        raise ValueError(u'Cannot reset a non-animation-driven channel: %s.%s%s' %
                                         (path, name, 'XYZ'[i]))
                default = om.MFnUnitAttribute(plug.attribute()).default
                values[i] = getattr(default, default_unit)()
            elif plug.isDestination:
                retained.append((path + '.' + name + 'XYZ'[i], plug.sourceWithConversion()))
        if values:
            edits[name] = values
    return edits


def _check_dependencies(retained, reset_ids):
    if not reset_ids:
        return
    safe = set()
    for dest, source in retained:
        todo = [source.node()]
        visited = set()
        while todo:
            obj = todo.pop()
            fn = om.MFnDependencyNode(obj)
            uid = _id(fn)
            if uid in visited or uid in safe:
                continue
            visited.add(uid)
            if uid in reset_ids:
                raise ValueError(u'Cannot reconstruct %s: %s depends on a control being reset.' %
                                 (dest, source.name()))
            # IK evaluation can change a joint through solver relationships
            # that are not visible to this explicit connection walk.
            opaque = ('expression', 'joint', 'ikHandle', 'ikEffector', 'unknown', 'unknownDag', 'unknownTransform')
            if fn.pluginName or fn.typeName in opaque:
                raise ValueError(u'Cannot verify the driver of %s: %s (%s).' % (dest, fn.name(), fn.typeName))
            for plug in fn.getConnections():
                if plug.isDestination and not plug.attribute().hasFn(om.MFn.kMessageAttribute):
                    todo.append(plug.sourceWithConversion().node())
            # Explicit DG links do not include implicit inheritance by DAG children.
            if obj.hasFn(om.MFn.kDagNode):
                for dag in om.MDagPath.getAllPathsTo(obj):
                    if dag.length() > 1:
                        dag.pop()
                        todo.append(dag.node())
        safe.update(visited)


def _substitute(current, defaults):
    return [defaults.get(i, current[i]) for i in range(3)]


def _offset(fn):
    if fn.hasAttribute('offsetParentMatrix'):
        data = fn.findPlug('offsetParentMatrix', False).asMObject()
        return om.MFnMatrixData(data).matrix()
    return om.MMatrix()


def capture(nodes):
    """Return ``(world rotate-pivot MVectors, world MMatrices)`` by semantic key.

    On supplied AS ``FK*`` transforms (namespace ignored), unlocked rotate and
    translate axes that are keyable or shown in the channel box use Maya's
    defaults. When an AS IK end control is supplied with its matching semantic
    key (``Arm_L``, ``Arm_R``, ``Leg_L`` or ``Leg_R``), only its eligible rotate
    axes reset. Main, RootX_M, all unlisted nodes and other supplied nodes keep
    their current local channels. Locked/hidden axes are always preserved.
    Structural rest offsets must live in e.g. offset groups, OPM or locked axes,
    not non-default values on animator channels; that distinction cannot be inferred.

    This computes over standard Maya transform ancestry, not a second DG
    evaluation. Independent drivers are sampled at the current frame. A retained
    transform input with an upstream path to a reset control (including through
    DAG ancestry) is rejected conservatively, even if the specific source output
    might not change. Drivers with opaque dependencies (including expressions,
    plug-ins and IK solver relationships) and non-animation drivers of reset
    channels are unsupported. Use a manually posed current reference if this
    raises ValueError or the rig does not conform to these assumptions.
    """
    requested = {name: _dag(path) for name, path in nodes.items()}
    reset_paths = {}
    for name, dag in requested.items():
        path = dag.fullPathName()
        leaf = path.rsplit('|', 1)[-1].rsplit(':', 1)[-1]
        if leaf.startswith('FK'):
            reset_paths[path] = ('rotate', 'translate')
        elif leaf == _IK_ENDS.get(name):
            reset_paths[path] = ('rotate',)
    # If no animator channel would change, sampling the live pose is the
    # exact zero reference even on AS rigs with constrained joint ancestors.
    changes = False
    for name, dag in requested.items():
        path = dag.fullPathName()
        flags = reset_paths.get(path, ())
        if not flags:
            continue
        fn = om.MFnTransform(dag)
        for channel, values in _plan(fn, path, flags, []).items():
            plug = fn.findPlug(channel, False)
            if channel == 'rotate':
                current = {i: plug.child(i).asMAngle().asRadians() for i in values}
            else:
                current = {i: plug.child(i).asMDistance().asCentimeters() for i in values}
            if any(abs(current[i] - value) > 1e-7 for i,value in values.items()):
                changes = True
                break
        if changes:
            break
    if not changes:
        return ({name: om.MVector(om.MFnTransform(dag).rotatePivot(om.MSpace.kWorld))
                 for name, dag in requested.items()},
                {name: dag.inclusiveMatrix() for name, dag in requested.items()})
    ancestry = {}
    for requested_dag in requested.values():
        dag = om.MDagPath(requested_dag)
        while dag.length() and dag.fullPathName() not in ancestry:
            path = dag.fullPathName()
            if dag.node().apiType() != om.MFn.kTransform:
                raise ValueError(u'Zero reference requires standard transform ancestry: %s' % path)
            ancestry[path] = om.MFnTransform(dag)
            dag.pop()

    resets = {_id(ancestry[path]): flags for path, flags in reset_paths.items()}
    retained = []
    edits = {path: _plan(fn, path, resets.get(_id(fn), ()), retained) for path, fn in ancestry.items()}
    _check_dependencies(retained, {_id(ancestry[path]) for path in edits if edits[path]})

    positions, matrices = {}, {'': om.MMatrix()}
    for path in sorted(ancestry, key=lambda path: path.count('|')):
        fn = ancestry[path]
        local = fn.transformation()  # Copy; changing it does not touch the scene.
        if 'rotate' in edits[path]:
            current = local.rotation()
            x, y, z = _substitute(current, edits[path]['rotate'])
            local.setRotation(om.MEulerRotation(x, y, z, current.order))
        if 'translate' in edits[path]:
            local.setTranslation(om.MVector(_substitute(local.translation(_TRANSFORM), edits[path]['translate'])),
                                 _TRANSFORM)
        # MDagPath.exclusiveMatrix() can already include this node's OPM.
        parent = path.rsplit('|', 1)[0] if fn.findPlug('inheritsTransform', False).asBool() else ''
        effective_parent = _offset(fn) * matrices[parent]
        matrices[path] = local.asMatrix() * effective_parent
        # Maya's rotate pivot is not the matrix origin or a point to be scaled
        # with the whole local matrix. Only pivot compensation and T precede parent space.
        pivot = local.rotatePivot(_TRANSFORM) + local.rotatePivotTranslation(_TRANSFORM) + local.translation(_TRANSFORM)
        positions[path] = om.MVector(pivot * effective_parent)

    return ({name: positions[dag.fullPathName()] for name, dag in requested.items()},
            {name: matrices[dag.fullPathName()] for name, dag in requested.items()})
