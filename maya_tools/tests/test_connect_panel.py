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
    assert cmds.workspaceControl(dock, exists=True)
    assert panel.mode.currentIndex() == 1 and not panel.apply_button.isEnabled()
    assert not panel.advanced.isChecked()

    test_nodes = []
    confirm = panel.confirm_write
    try:
        job = queue['publish'](panel.receiver.id, fbx, '测试动作 · 走步', 30.)
        panel.poll()
        assert any(row['id'] == job['id'] for row in panel.jobs)
        assert panel.report is None  # Arrival is not consent to import or bake.
        panel.receive_button.click()
        assert panel.report and panel.source, panel.details.toPlainText()
        assert not any(row['id'] == job['id'] for row in queue['pending'](panel.receiver.id))
        source = panel.source
        lo, hi = source['frames']
        assert panel.source_sampler is not None and abs(panel.preview_frame - lo) < 1e-5
        time_before = cmds.currentTime(q=True)
        nodes_before = set(cmds.ls(uuid=True) or [])
        panel.clip.seekRequested.emit(hi)
        assert panel.preview_frame == hi and cmds.currentTime(q=True) == time_before
        panel.clip.rangeEdited.emit(lo+1.6, hi-1.6)
        assert abs(panel.first.value() - (lo+1.6)) < 1e-5
        assert abs(panel.require_source()['frames'][1] - (hi-1.6)) < 1e-5
        panel.first.setValue(lo+1.4)
        assert abs(panel.require_source()['frames'][0] - (lo+1.4)) < 1e-5
        assert panel.source['frames'] == (lo, hi)
        panel.seek(panel.first.value())
        panel.toggle_preview()
        wait = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(100, wait.quit)
        (getattr(wait, 'exec', None) or wait.exec_)()
        assert panel.preview_frame > panel.first.value()
        panel.stop_preview()
        assert cmds.currentTime(q=True) == time_before
        assert set(cmds.ls(uuid=True) or []) == nodes_before

        # Create only test-owned controls with neutral offsets. Do not open a rig asset.
        for title, shift in (('ConnectDemoA', 0.), ('ConnectDemoB', 300.)):
            root = cmds.createNode('transform', name=title)
            test_nodes.append(root)
            for src, dst, required in panel.engine['CORE']:
                if src not in source['pos']:
                    assert not required
                    continue
                group = cmds.createNode('transform', name=title+'Offset'+dst, parent=root)
                pos = source['pos'][src]
                cmds.xform(group, ws=True, translation=(pos.x+shift,pos.y,pos.z))
                cmds.createNode('transform', name=dst, parent=group)
        panel.refresh_targets()
        assert panel.target.currentIndex() == 0  # No implicit target when multiple are present.
        assert panel.target.count() == 3
        panel.target.setCurrentIndex(2)
        panel.start.setValue(101)
        panel.update_destination()
        assert 'ConnectDemoB' in panel.destination.text()
        assert 'BaseAnimation' in panel.destination.text()
        assert panel.apply_button.isEnabled()
        assert panel.target_sampler is not None
        assert 'Hips' in panel.target_sampler.pose()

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
        panel.mode.setCurrentIndex(1)
        QtWidgets.QApplication.processEvents()
        if screenshot:
            panel.scroll.ensureWidgetVisible(panel.preview_block, 0, 0)
            QtWidgets.QApplication.processEvents()
            assert panel.grab().save(screenshot)
        print('PASS: dock reload, explicit inbox import, independent playback, target preview, trim wiring and safe confirmation')
    finally:
        panel.confirm_write = confirm
        for node in test_nodes:
            if cmds.objExists(node):
                cmds.delete(node)
        if panel.report:
            cmds.namespace(removeNamespace=':' + panel.report['namespace'], deleteNamespaceContent=True)
        rid = panel.receiver.id
        cmds.workspaceControl(dock, edit=True, close=True)
        QtWidgets.QApplication.processEvents()
        assert not panel.alive and rid not in [row['id'] for row in queue['list_receivers']()]
