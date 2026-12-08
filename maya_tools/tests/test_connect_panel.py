# -*- coding: utf-8 -*-
"""Call run() in a separate Maya GUI test instance with a synthetic FBX."""
from __future__ import print_function, unicode_literals
import os


def run(project, fbx, screenshot=None):
    from maya import cmds
    try:
        from PySide2 import QtCore, QtTest, QtWidgets
    except ImportError:
        from PySide6 import QtCore, QtTest, QtWidgets
    path = os.path.join(project, 'rgbmocap_maya.py')
    dock = 'rgbMocapConnectWorkspaceControl'

    def load():
        scope = {'__file__': path, '__name__': 'connect_panel_test'}
        with open(path, 'rb') as stream:
            eval(compile(stream.read(), path, 'exec', 0, True), scope)
        return scope

    before = set(cmds.ls(uuid=True) or [])
    first = load()
    old = first['show']()
    assert old.receiver is not None
    old_id = old.receiver.id
    panel = load()['show']()
    queue = panel.queue
    assert not old.alive and old_id not in [row['id'] for row in queue['list_receivers']()]
    assert set(cmds.ls(uuid=True) or []) == before
    assert panel.isWindow() and not cmds.workspaceControl(dock, exists=True)
    assert old.time_callback is None and panel.time_callback is not None
    assert panel.mode.currentIndex() == 1 and not panel.apply_button.isEnabled()
    assert not panel.advanced.isChecked()

    test_nodes = []
    confirm = panel.confirm_write
    previous_time = cmds.currentTime(q=True)
    previous_options = first['_playback_range']()
    previous_loop = cmds.playbackOptions(q=True, loop=True)
    group = None
    try:
        # Move the Maya playhead after opening: import must use the live value.
        cmds.currentTime(101)
        job = queue['publish'](panel.receiver.id, fbx, '测试动作 · 走步', 30.)
        panel.poll()
        assert any(row['id'] == job['id'] for row in panel.jobs)
        assert panel.report is None  # Arrival is not consent to import or bake.
        panel.receive_button.click()
        assert panel.report and panel.source, panel.details.toPlainText()
        assert not any(row['id'] == job['id'] for row in queue['pending'](panel.receiver.id))
        source = panel.source
        preview = panel.native_preview
        assert preview and panel.preview_synced, panel.details.toPlainText()
        group = preview.group
        assert cmds.listRelatives(group, ad=True, type='mesh')
        root = '|' + source['nodes']['Hips'].split('|')[1]
        assert not cmds.getAttr(root + '.lodVisibility')
        assert panel.start.value() == cmds.currentTime(q=True) == 101
        lo, hi = panel.bounds
        assert source['frames'][0] <= lo <= hi <= source['frames'][1]
        assert isinstance(panel.first.value(), int) and isinstance(panel.last.value(), int)
        assert panel.clip._playhead == lo
        nodes_before = set(cmds.ls(uuid=True) or [])
        options_before = first['_playback_range']()
        panel.clip.seekRequested.emit(hi)
        assert cmds.currentTime(q=True) == 101 + hi - lo and panel.clip._playhead == hi
        cmds.currentTime(102)
        assert panel.clip._playhead == lo+1
        panel.clip.rangeEdited.emit(lo+1.6, hi-1.6)
        assert panel.trim == (lo+2, hi-2)
        assert cmds.currentTime(q=True) == 101 and panel.clip._playhead == lo+2
        panel.first.setValue(lo+1)
        assert panel.require_source()['frames'] == (lo+1, hi-2)
        assert first['_playback_range']() == options_before  # Scrubbing never re-ranges Maya.
        assert set(cmds.ls(uuid=True) or []) == nodes_before  # Retiming reuses existing DG.
        panel.start.setValue(200)
        assert cmds.currentTime(q=True) == 200 and panel.clip._playhead == lo+1
        panel.show_full_timeline()
        assert cmds.playbackOptions(q=True, minTime=True) == 199
        assert cmds.playbackOptions(q=True, maxTime=True) == 199 + hi - lo
        cmds.currentTime(214)
        panel.use_maya_start()
        assert panel.start.value() == 214 and panel.clip._playhead == lo+1
        panel.start.setValue(101)
        panel.show_full_timeline()
        assert cmds.playbackOptions(q=True, minTime=True) == 100
        assert cmds.playbackOptions(q=True, maxTime=True) == 100 + hi - lo
        # Start real Maya playback, not the prior panel timer or a simulated signal.
        cmds.playbackOptions(loop='continuous')
        panel.play_button.click()
        assert cmds.play(q=True, state=True)
        assert cmds.playbackOptions(q=True, minTime=True) == 101
        assert cmds.playbackOptions(q=True, maxTime=True) == 101 + hi-2 - (lo+1)
        wait = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(175, wait.quit)
        (getattr(wait, 'exec', None) or wait.exec_)()
        panel.pause_maya()
        assert panel.clip._playhead == cmds.currentTime(q=True) - panel.offset()
        assert not cmds.play(q=True, state=True)

        # Create only test-owned controls with neutral offsets. Do not open a rig asset.
        for title, shift in (('ConnectDemoA', 0.), ('ConnectDemoB', 300.)):
            root = cmds.createNode('transform', name=title)
            test_nodes.append(root)
            motion_root = cmds.createNode('transform', name='RootX_M', parent=root)
            motion_root = '|' + root + '|' + motion_root.rsplit('|', 1)[-1]
            for src, dst, required in panel.engine['CORE']:
                if src not in source['pos']:
                    assert not required
                    continue
                offset_group = cmds.createNode('transform', name=title+'Offset'+dst, parent=motion_root)
                pos = source['pos'][src]
                cmds.xform(offset_group, ws=True, translation=(pos.x+shift,pos.y,pos.z))
                cmds.createNode('transform', name=dst, parent=offset_group)
        panel.refresh_targets()
        assert panel.target.currentIndex() == 0  # No implicit target when multiple are present.
        assert panel.target.count() == 3
        panel.target.setCurrentIndex(2)
        panel.start.setValue(101)
        panel.update_destination()
        assert 'ConnectDemoB' in panel.destination.text()
        assert 'BaseAnimation' in panel.destination.text()
        assert panel.apply_button.isEnabled()

        # Verify the Replace confirmation displays the context and cancel does not write keys.
        panel.mode.setCurrentIndex(2)
        asks = []
        def cancel(message, destructive):
            asks.append((message, destructive))
            return False
        panel.confirm_write = cancel
        panel.apply_button.click()
        panel.confirm_write = confirm
        assert asks and asks[0][1] and 'ConnectDemoB' in asks[0][0] and '全部替换' in asks[0][0], panel.details.toPlainText()
        defaults = []
        def dismiss():
            dialog = QtWidgets.QApplication.activeModalWidget()
            if isinstance(dialog, QtWidgets.QMessageBox):
                defaults.append(dialog.defaultButton().text())
                QtTest.QTest.keyClick(dialog, QtCore.Qt.Key_Escape)
        def timeout():
            for dialog in panel.findChildren(QtWidgets.QMessageBox):
                if dialog.isVisible():
                    dialog.reject()
        QtCore.QTimer.singleShot(50, dismiss)
        fallback = QtCore.QTimer(panel)
        fallback.setSingleShot(True)
        fallback.timeout.connect(timeout)
        fallback.start(1500)
        try:
            assert not panel.confirm_write(asks[0][0], True) and defaults == ['取消']
        finally:
            fallback.stop()
        for node in test_nodes:
            descendants = cmds.listRelatives(node, ad=True, fullPath=True, type='transform') or []
            assert not any(cmds.keyframe(ctrl, q=True, keyframeCount=True) for ctrl in descendants)
        # Perform a real write on the disposable target and compare curve times
        # to the native viewport span the user just played.
        panel.mode.setCurrentIndex(1)
        panel.confirm_write = lambda message, destructive: not destructive
        panel.apply_button.click()
        panel.confirm_write = confirm
        span = (panel.start.value(), panel.start.value() + panel.trim[1] - panel.trim[0])
        controls = cmds.listRelatives(test_nodes[-1], ad=True, fullPath=True, type='transform') or []
        keys = cmds.keyframe(controls, q=True, timeChange=True) or []
        assert keys and (min(keys), max(keys)) == span, panel.details.toPlainText()
        assert span == (cmds.playbackOptions(q=True, minTime=True), cmds.playbackOptions(q=True, maxTime=True))
        if screenshot:
            panel.resize(460, 800)
            panel.seek(panel.trim[0]+1)
            QtWidgets.QApplication.processEvents()
            assert panel.grab().save(screenshot)
        print('PASS: floating window, native playback, whole-frame bidirectional trim, matching key span and safe confirmation')
    finally:
        panel.confirm_write = confirm
        raw = panel.report['namespace'] if panel.report else None
        panel.pause_maya()
        rid = panel.receiver.id
        panel.close()
        QtWidgets.QApplication.processEvents()
        assert not panel.alive and rid not in [row['id'] for row in queue['list_receivers']()]
        closed = panel.time_callback is None and (group is None or not cmds.objExists(group))
        for node in test_nodes:
            if cmds.objExists(node):
                cmds.delete(node)
        if raw:
            cmds.namespace(removeNamespace=':' + raw, deleteNamespaceContent=True)
        cmds.playbackOptions(**previous_options)
        cmds.playbackOptions(loop=previous_loop)
        cmds.currentTime(previous_time)
    assert closed, (panel.time_callback, group, cmds.objExists(group) if group else None)
