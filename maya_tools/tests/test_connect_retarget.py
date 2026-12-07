# -*- coding: utf-8 -*-
"""mayapy -B test_connect_retarget.py MAYA_TOOLS MAYA_COMPATIBLE_FIXTURE_FBX.

Synthetic rigs only: tests never open, save, copy or upload a production asset.
"""
from __future__ import print_function
import os
import sys


def load(path):
    scope = {'__file__': path, '__name__': 'connect_test'}
    with open(path, 'rb') as stream:
        eval(compile(stream.read(), path, 'exec'), scope)
    return scope


def run(project, fbx):
    from maya import cmds, mel
    from maya.api import OpenMaya as om
    tool = load(os.path.join(project, 'rgbmocap_maya.py'))
    r = tool['_retarget_engine']()
    cmds.file(new=True, force=True)
    cmds.undoInfo(state=True)
    cmds.currentUnit(linear='cm', time='film')
    mel.eval('source "currentTimeUnitToDisplayFPSString.mel";')
    report = tool['import_fbx'](fbx)
    source = r['rgbmocap_source_pose'](report)

    def rig(group, ns, offset):
        if ns and not cmds.namespace(exists=ns):
            cmds.namespace(add=ns)
        prefix = ns + ':' if ns else ''
        top = cmds.createNode('transform', name=group)
        top = cmds.ls(top, long=True)[0]
        main = cmds.createNode('transform', name=prefix+'Main', parent=top)
        main = top + '|' + prefix+'Main'
        root = cmds.createNode('transform', name=prefix+'RootX_M', parent=main)
        root = main + '|' + prefix+'RootX_M'
        nodes = {}
        for src, dst, _ in r['CORE']:
            if src not in source['nodes']:
                continue
            parent = root if src == 'Hips' else nodes['FKRoot_M']
            # The test hierarchy is anatomically ordered; all rotations are
            # independently writable and reflected parent scale is tested elsewhere.
            cmds.createNode('transform', name=prefix+dst, parent=parent)
            node = parent + '|' + prefix+dst
            point = source['pos'][src] + om.MVector(offset, 0, 0)
            cmds.xform(node, worldSpace=True, translation=(point.x, point.y, point.z))
            nodes[dst] = node
        for name in r['SWITCHES']:
            node = cmds.createNode('transform', name=prefix+name, parent=main)
            node = main + '|' + prefix+name
            cmds.addAttr(node, longName='FKIKBlend', attributeType='double', keyable=True)
        return main, root, nodes

    # Two rigs share no namespace, plus two references-style nested namespaces.
    a = rig('RigA', '', 0)
    b = rig('RigB', '', 300)
    cmds.namespace(add='cast')
    c = rig('RigC', 'cast:hero', -300)
    d = rig('RigD', 'cast:other', -600)
    candidates = r['target_candidates']()
    assert len(candidates) == 4, candidates
    assert len({row['key'] for row in candidates}) == 4
    for main, root, nodes in (a, b, c, d):
        row = r['candidate_for_selection']([nodes['FKWrist_L']], candidates)
        assert nodes['FKRoot_M'] == row['anchor']
        target = r['target_pose']([main])
        assert target['root'] == root and len(target['switches']) == 5
    target = r['target_pose']([b[0]])
    nodes_before = {node: tuple(cmds.getAttr(node+'.rotate')[0]) for node in a[2].values()}
    first, last = source['frames']
    clip = r['trimmed_source'](source, first+1.6, last-1.6)
    assert source['frames'] == (first, last)
    assert clip['axes'] is source['axes']
    assert r['_span'](clip, 120.)[-1][1] == 120. + clip['frames'][1] - clip['frames'][0]
    for lo, hi in ((first-1,last), (last,first), (first,float('nan'))):
        try:
            r['trimmed_source'](source,lo,hi)
        except ValueError:
            pass
        else:
            raise AssertionError('Invalid trim must fail before creating a layer')
    output = r['bake'](clip, target, 120., True, layer_name='RGBMoCap_AS')
    assert abs(output['end'] - 124.8) < .02, output
    assert all(tuple(cmds.getAttr(n+'.rotate')[0]) == v for n,v in nodes_before.items())
    layer = output['layer']
    attrs = cmds.animLayer(layer, q=True, attribute=True) or []
    for attr in attrs:
        found = cmds.ls(attr.split('.')[0], long=True) or []
        assert len(found) == 1 and found[0].startswith('|RigB|'), (attr,found)
    keys = []
    for curve in cmds.animLayer(layer, q=True, animCurves=True) or []:
        keys.extend(cmds.keyframe(curve, q=True, timeChange=True) or [])
    assert min(keys) >= 120.-1e-5 and max(keys) <= 124.8+1e-5
    # A cached reference cannot silently target another rig after a DAG rename.
    cmds.rename(b[2]['FKWrist_L'], 'ChangedWrist')
    layers_before = cmds.ls(type='animLayer')
    try:
        r['bake'](clip,target,200.,False,layer_name='ShouldNotExist')
    except ValueError:
        pass
    else:
        raise AssertionError('Stale profile must be rejected')
    assert cmds.ls(type='animLayer') == layers_before
    print('PASS: four rigs, duplicate leaf names, nested namespaces, target isolation, trim endpoints, and stale target checks')


if __name__ == '__main__':
    import maya.standalone
    maya.standalone.initialize(name='python')
    try:
        run(*sys.argv[1:3])
    finally:
        maya.standalone.uninitialize()
