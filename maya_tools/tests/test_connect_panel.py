# -*- coding: utf-8 -*-
"""Call run() in a separate Maya GUI test instance with a synthetic FBX."""
from __future__ import print_function, unicode_literals
import os
import shutil
import tempfile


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
            eval(compile(stream.read(), 'rgbmocap_maya.py', 'exec', 0, True), scope)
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
    assert not old.keyboard_filter_active and panel.keyboard_filter_active
    assert panel.mode.currentIndex() == 1 and not panel.apply_button.isEnabled()
    assert not panel.advanced.isChecked()
    assert panel.panel_preview_toggle.isChecked() and panel.panel_preview.isVisible()

    test_nodes = []
    confirm = panel.confirm_write
    previous_time = cmds.currentTime(q=True)
    previous_options = first['_playback_range']()
    previous_loop = cmds.playbackOptions(q=True, loop=True)
    group = None
    source_namespaces = []
    library_root = tempfile.mkdtemp(prefix='rgbmocap-library-gui-')
    panel.library_root = library_root

    def wait_for_events(ms=75):
        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(ms, loop.quit)
        (getattr(loop, 'exec', None) or loop.exec_)()

    try:
        # Move the Maya playhead after opening: import must use the live value.
        cmds.currentTime(101)
        job = queue['publish'](panel.receiver.id, fbx, '测试动作 · 走步', 30.)
        panel.poll()
        assert any(row['id'] == job['id'] for row in panel.jobs)
        assert panel.report is None  # Arrival is not consent to import or bake.
        panel.receive_button.click()
        assert panel.report and panel.source, panel.details.toPlainText()
        source_namespaces.append(panel.report['namespace'])
        assert not any(row['id'] == job['id'] for row in queue['pending'](panel.receiver.id))
        source = panel.source
        assert panel.report['forward_yaw_degrees'] is not None
        expected_front = (0., 0., 1.) if source['up'] == 'y' else (0., -1., 0.)
        assert all(abs(source['heading'][8+i] - direction) < 1e-5 for i, direction in enumerate(expected_front))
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
        assert cmds.currentTime(q=True) == 101 and panel.clip._playhead == hi
        cmds.currentTime(102)
        assert panel.clip._playhead == hi
        panel.clip.rangeEdited.emit(lo+1.6, hi-1.6)
        assert panel.trim == (lo+2, hi-2)
        assert cmds.currentTime(q=True) == 102 and panel.clip._playhead == lo+2
        panel.first.setValue(lo+1)
        assert panel.require_source()['frames'] == (lo+1, hi-2)
        assert first['_playback_range']() == options_before  # Scrubbing never re-ranges Maya.
        assert set(cmds.ls(uuid=True) or []) == nodes_before  # Retiming reuses existing DG.
        panel.start.setValue(200)
        assert cmds.currentTime(q=True) == 102 and panel.clip._playhead == lo+1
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
        # Actual Qt key dispatch in the floating window. Both presses leave
        # Maya time, range and play state untouched.
        panel.seek(panel.trim[0])
        QtWidgets.QApplication.setActiveWindow(panel)
        panel.panel_preview.setFocus()
        assert panel.isActiveWindow()
        maya_time = cmds.currentTime(q=True)
        maya_ranges = first['_playback_range']()
        QtTest.QTest.keyClick(panel.panel_preview, QtCore.Qt.Key_Space)
        assert panel.play_timer.isActive() and not cmds.play(q=True, state=True)
        QtTest.QTest.keyClick(panel.panel_preview, QtCore.Qt.Key_Space)
        assert not panel.play_timer.isActive()
        QtTest.QTest.keyClick(panel.panel_preview, QtCore.Qt.Key_Space)
        wait_for_events(350)
        assert panel.panel_frame == panel.trim[1] and not panel.play_timer.isActive(), (
            panel.panel_frame, panel.trim, panel.play_timer.isActive(), panel.play_clock.elapsed())
        assert cmds.currentTime(q=True) == maya_time and first['_playback_range']() == maya_ranges

        # Space is still a text character in editable fields and other windows.
        panel.advanced.setChecked(True)
        panel.fbx_path.setText('FBX')
        panel.fbx_path.setFocus()
        QtTest.QTest.keyClick(panel.fbx_path, QtCore.Qt.Key_Space)
        assert panel.fbx_path.text() == 'FBX ' and not panel.play_timer.isActive()
        panel.fbx_path.clear()
        panel.advanced.setChecked(False)
        panel.start.setFocus()
        QtTest.QTest.keyClick(panel.start.lineEdit(), QtCore.Qt.Key_Space)
        assert panel.play_timer.isActive() and panel.start.value() == 101
        QtTest.QTest.keyClick(panel.start.lineEdit(), QtCore.Qt.Key_Space)
        assert not panel.play_timer.isActive()
        other = QtWidgets.QLineEdit()
        try:
            other.show()
            QtWidgets.QApplication.setActiveWindow(other)
            other.setFocus()
            QtTest.QTest.keyClick(other, QtCore.Qt.Key_Space)
            assert other.text() == ' ' and not panel.play_timer.isActive()
        finally:
            other.close()
            QtWidgets.QApplication.setActiveWindow(panel)
            panel.panel_preview.setFocus()

        # Explicit native playback, while the panel cursor stays independent.
        panel.seek(panel.trim[0])
        cmds.playbackOptions(loop='continuous')
        panel.maya_play_button.click()
        assert cmds.play(q=True, state=True)
        assert cmds.playbackOptions(q=True, minTime=True) == 101
        assert cmds.playbackOptions(q=True, maxTime=True) == 101 + hi-2 - (lo+1)
        QtTest.QTest.keyClick(panel.panel_preview, QtCore.Qt.Key_Space)
        assert panel.play_timer.isActive() and cmds.play(q=True, state=True)
        QtTest.QTest.keyClick(panel.panel_preview, QtCore.Qt.Key_Space)
        assert not panel.play_timer.isActive() and cmds.play(q=True, state=True)
        cursor = panel.clip._playhead
        wait_for_events(175)
        panel.pause_maya()
        assert panel.clip._playhead == cursor and not cmds.play(q=True, state=True)

        # Removing the Maya proxy does not affect the independent Qt preview.
        assert panel.panel_preview.isVisible()
        panel.seek(panel.trim[0]+1)
        wait_for_events()
        faces = panel.panel_preview._faces
        assert faces and panel.panel_preview._head_scale == 1.30, panel.panel_preview.toolTip()
        assert set(cmds.ls(uuid=True) or []) == nodes_before
        trim = panel.trim
        panel.viewport_toggle.click()
        assert panel.native_preview is None and not cmds.objExists(group)
        assert panel.trim == trim and panel.source is source and panel.play_button.isEnabled()
        cmds.currentTime(104)
        wait_for_events()
        assert panel.panel_preview._faces == faces
        panel.seek(panel.trim[0]+3)
        wait_for_events()
        assert panel.panel_preview._faces and panel.panel_preview._faces != faces
        assert cmds.currentTime(q=True) == 104
        panel.viewport_toggle.click()
        assert panel.native_preview and panel.preview_synced and panel.trim == trim
        group = panel.native_preview.group

        # A real local copy goes to an isolated library, and a real chooser reopens it.
        label = '收藏测试 · 走步'
        panel.save_motion_as(label)
        for _ in range(25):
            if panel.library_save_result:
                break
            wait_for_events(60)
        panel.finish_library_save()
        rows = first['_load_sibling']('motion_library')['list_entries'](root=library_root)
        assert len(rows) == 1 and rows[0]['label'] == label, panel.details.toPlainText()
        assert rows[0]['fbx_path'] != panel.report['path']
        assert rows[0]['trim_seconds'] == tuple(v / source['fps'] for v in trim)

        picks = []
        def open_saved_motion():
            dialog = QtWidgets.QApplication.activeModalWidget()
            if dialog and dialog.objectName() == 'rgbMocapMotionLibrary':
                dialog.search.setText('不匹配')
                no_match = dialog.listing.count() == 0 and not dialog.open_button.isEnabled()
                dialog.search.setText('走步')
                picks.append(no_match and dialog.listing.count() == 1)
                dialog.open_button.click()

        def close_chooser():
            dialog = QtWidgets.QApplication.activeModalWidget()
            if dialog and dialog.objectName() == 'rgbMocapMotionLibrary':
                dialog.reject()

        cmds.currentTime(301)
        fallback = QtCore.QTimer(panel)
        fallback.setSingleShot(True)
        fallback.timeout.connect(close_chooser)
        fallback.start(1500)
        QtCore.QTimer.singleShot(70, open_saved_motion)
        try:
            panel.library_button.click()
        finally:
            fallback.stop()
        assert picks == [True]
        source_namespaces.append(panel.report['namespace'])
        assert panel.report['namespace'] != source_namespaces[0]
        assert panel.trim == trim and panel.start.value() == 301 and cmds.currentTime(q=True) == 301
        assert panel.preview_synced and panel.clip._playhead == trim[0]
        source = panel.source
        group = panel.native_preview.group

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
        def flow_rect(widget):
            viewport = panel.scroll.viewport()
            return QtCore.QRect(widget.mapTo(viewport, QtCore.QPoint()), widget.size())

        panel.resize(350, 550)
        wait_for_events()
        assert flow_rect(panel.preview_host).bottom() < flow_rect(panel.trim_host).top()
        assert flow_rect(panel.trim_host).bottom() < flow_rect(panel.write_card).top()
        assert panel.scroll.horizontalScrollBar().maximum() == 0
        panel.scroll.ensureWidgetVisible(panel.apply_button, 0, 4)
        wait_for_events()
        assert panel.scroll.viewport().rect().contains(flow_rect(panel.apply_button))

        panel.resize(750, 850)
        wait_for_events()
        panel.scroll.verticalScrollBar().setValue(0)
        panel.seek(panel.trim[0]+1)
        wait_for_events()
        assert flow_rect(panel.preview_host).right() < flow_rect(panel.trim_host).left()
        for widget in (panel.panel_preview, panel.clip, panel.first, panel.last, panel.apply_button):
            assert panel.scroll.viewport().rect().contains(flow_rect(widget)), (widget.accessibleName(), flow_rect(widget))
        if screenshot:
            assert panel.grab().save(screenshot)
        print('PASS: scoped Space and independent preview, native playback, library reopening, and matching bake span')
    finally:
        panel.confirm_write = confirm
        if panel.report and panel.report['namespace'] not in source_namespaces:
            source_namespaces.append(panel.report['namespace'])
        panel.pause_maya()
        rid = panel.receiver.id
        panel.close()
        QtWidgets.QApplication.processEvents()
        assert not panel.alive and rid not in [row['id'] for row in queue['list_receivers']()]
        closed = not panel.keyboard_filter_active and (group is None or not cmds.objExists(group))
        for node in test_nodes:
            if cmds.objExists(node):
                cmds.delete(node)
        for raw in source_namespaces:
            if cmds.namespace(exists=':' + raw):
                cmds.namespace(removeNamespace=':' + raw, deleteNamespaceContent=True)
        shutil.rmtree(library_root)
        cmds.playbackOptions(**previous_options)
        cmds.playbackOptions(loop=previous_loop)
        cmds.currentTime(previous_time)
    assert closed, (panel.keyboard_filter_active, group, cmds.objExists(group) if group else None)
