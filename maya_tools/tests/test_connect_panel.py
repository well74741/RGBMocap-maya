# -*- coding: utf-8 -*-
"""Call run() in a separate Maya GUI instance. No production scene is changed."""
from __future__ import print_function
import os


def run(project, fbx):
    from maya import cmds
    path = os.path.join(project, 'rgbmocap_maya.py')

    def load():
        scope = {'__file__': path, '__name__': 'connect_panel_test'}
        with open(path, 'rb') as stream:
            eval(compile(stream.read(), path, 'exec'), scope)
        return scope

    before = set(cmds.ls(uuid=True) or [])
    first = load()
    first['show']()
    old = cmds._rgbmocap_connect_panel
    assert old['receiver'] is not None
    old_id = old['receiver'].id
    second = load()
    second['show']()
    state = cmds._rgbmocap_connect_panel
    queue = state['queue']
    assert not old['alive'] and old['timer'] is not state['timer']
    assert old_id not in [row['id'] for row in queue['list_receivers']()]
    assert set(cmds.ls(uuid=True) or []) == before
    assert cmds.dockControl('rgbMocapOfflineImportDock', exists=True)
    job = queue['publish'](state['receiver'].id, fbx, u'本地队列测试', 30.)
    state['actions']['poll']()
    assert any(row['id'] == job['id'] for row in state['jobs'])
    assert state['report'] is None  # Arrival is not consent to import or bake.
    ui = state['ui']
    index = next(i for i,row in enumerate(state['jobs']) if row['id'] == job['id'])
    cmds.textScrollList(ui['inbox'], e=True, selectIndexedItem=index+1)
    state['actions']['receive_selected']()
    assert state['report'] and state['source'], cmds.scrollField(ui['report'], q=True, text=True)
    assert not any(row['id'] == job['id'] for row in queue['pending'](state['receiver'].id))
    source = state['source']
    lo,hi = source['frames']
    cmds.floatFieldGrp(ui['first'], e=True, value1=lo+1.6)
    cmds.floatFieldGrp(ui['last'], e=True, value1=hi-1.6)
    clipped = state['actions']['require_source']()
    assert abs(clipped['frames'][0] - (lo+1.6)) < 1e-4
    assert abs(clipped['frames'][1] - (hi-1.6)) < 1e-4
    assert state['source']['frames'] == (lo,hi)
    # Clean up only the synthetic source created by this test, never saved user data.
    cmds.namespace(removeNamespace=':' + state['report']['namespace'], deleteNamespaceContent=True)
    state['cleanup']()
    assert not state['alive'] and state['receiver'].id not in [row['id'] for row in queue['list_receivers']()]
    print('PASS: dock reload cleanup, explicit inbox import, acknowledgement, and editable trim fields')
