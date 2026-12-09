"""Desktop-only Maya Connect sender mixin.

Integration (owned by the main-window/UI maintainer):
    from .maya_connect_ui import MayaConnectWorkspace
    class MainWindow(MayaConnectWorkspace, ..., QMainWindow): ...
    send_button.clicked.connect(window.send_to_maya)

No constructor hook is needed. Do not connect this button to save_fbx(): this
mixin submits one current source take with fixed Maya/T-pose settings directly
through submit_fbx_exports(), retaining the normal worker and export locks.
"""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QProcess, QThread, Qt
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox, QProgressDialog

from maya_tools import connect_queue


# Retain a running QThread even if its window is unexpectedly destroyed. Normal
# window-close requests cancel first; application shutdown joins just this copy.
_COPIES = set()
_METADATA_LIMIT = 65536


def _stamp(path):
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _metadata(path):
    before = _stamp(path)
    if before[2] > _METADATA_LIMIT:
        raise ValueError('动作元数据过大，请重新准备预览。')
    with path.open('rb') as stream:
        raw = stream.read(_METADATA_LIMIT + 1)
    if len(raw) > _METADATA_LIMIT or before != _stamp(path):
        raise ValueError('动作元数据已变化，请重试。')
    data = json.loads(raw.decode('utf-8'))
    if not isinstance(data, dict):
        raise ValueError('动作元数据无效。')
    return data, before


def _selection(window):
    if window.selected_character() is not None:
        raise ValueError('Maya Connect 只发送源动作，请先取消选择角色。')
    shown_model = window.model_choice.currentData()
    if shown_model == 'vidihand2':
        raise ValueError('暂不支持 ViDiHand 动作，请选择通用身体源动作。')
    if window.project is None:
        raise ValueError('请先选择一个已准备预览的源动作片段。')
    project, kind = Path(window.project), window.active_result
    state, _ = _metadata(project / 'project.json')
    model = state.get('pipeline', {}).get('model')
    if model == 'vidihand2':
        raise ValueError('暂不支持 ViDiHand 动作。')
    if (shown_model == 'gemx') != (model == 'gemx'):
        raise ValueError('GEM-X 预览与当前动作模型不一致，请先载入相应动作。')
    source = window.current_export()
    if source is None:
        raise ValueError('当前片段不可导出。请先保存接触编辑、应用校正或准备预览；不会重新推理。')
    if model == 'gemx':
        from .gemx_result import FPS, RECEIPT
        from .gemx_correct import KIND, RECORD
        if kind not in ('initial', KIND):
            raise ValueError('只可发送已准备的 GEM-X 原始或校正动作。')
        metadata_path = project / (RECEIPT if kind == 'initial' else RECORD)
        if Path(source).absolute() != metadata_path.absolute():
            raise ValueError('GEM-X 动作回执不匹配，请重新载入动作。')
        data, _ = _metadata(project / RECEIPT)
        fps = connect_queue._fps(data.get('fps'))
        if data.get('skeleton') != 'soma-native77' or fps != FPS or state.get('fps') != FPS:
            raise ValueError('GEM-X 动作不是有效的 SOMA Native77 来源。')
        stamp = _stamp(metadata_path)
    else:
        metadata_path = project / (kind + '_mixamo.json')
        data, stamp = _metadata(metadata_path)
        fps = connect_queue._fps(data.get('fps'))
    label = str(window.export_person_name(project)).strip() or 'RGBMoCap'
    # Filename/path is never used as an identifier. The receiver sees only this
    # short local display label, not a project/scene manifest.
    label = ''.join(c for c in label if ord(c) >= 32)[:connect_queue.MAX_TEXT] or 'RGBMoCap'
    return project, kind, Path(source), metadata_path, stamp, fps, label


def _busy(window):
    return (window.busy or getattr(window, 'character_process', None) is not None or
            getattr(window, '_preview_export', None) is not None or
            getattr(window, 'contact_saving', False))


def _choose_receiver(window, rows):
    labels = [f"{row['label']} | 实例 {row['id']} | 场景：{row['scene'] or '未保存场景'}" for row in rows]
    text, accepted = QInputDialog.getItem(
        window, '发送到 Maya', '选择正在运行的 Maya 接收器（实例 ID 与场景）', labels, 0, False)
    if not accepted:
        return None
    return rows[labels.index(text)]


class _PublishThread(QThread):
    def __init__(self, receiver_id, target, label, fps):
        super().__init__()
        self.receiver_id, self.target, self.label, self.fps = receiver_id, target, label, fps
        self.job = None
        self.error = None
        self.was_cancelled = False

    def run(self):
        try:
            self.job = connect_queue.publish_cancellable(
                self.receiver_id, str(self.target), self.label, self.fps,
                cancelled=self.isInterruptionRequested)
        except connect_queue.PublishCancelled:
            self.was_cancelled = True
        except Exception as error:
            self.error = str(error)

    def shutdown(self):
        self.requestInterruption()
        self.wait()


class _SendOperation(QObject):
    def __init__(self, window, receiver, selection):
        super().__init__(window)
        self.window, self.receiver, self.selection = window, receiver, selection
        self.folder = self.target = self.worker = self.copy = None
        self.cancelled = self.done = False
        self.dialog = QProgressDialog('正在导出当前源动作（Maya 兼容、T 形参考姿势及首帧）…',
                                      '取消', 0, 0, window)
        self.dialog.setWindowTitle('发送到 Maya')
        self.dialog.setWindowModality(Qt.WindowModal)
        self.dialog.setMinimumDuration(0)
        self.dialog.setAutoClose(False)
        self.dialog.setAutoReset(False)
        self.dialog.canceled.connect(self.cancel)
        window.installEventFilter(self)

    def start(self):
        w = self.window
        try:
            self.folder = connect_queue.create_export_directory()
            self.target = Path(self.folder) / 'motion.fbx'
            project, kind, source, *_ = self.selection
            # Only this synchronous request-building call sees these options;
            # they are restored before control returns to the event loop.
            sentinel = object()
            previous = getattr(w, '_source_export_options', sentinel)
            try:
                w._source_export_options = dict(
                    format='fbx', fbx_profile='generic', fbx_compatibility=True,
                    fbx_rest_pose='t', prepend_tpose=True, export_face=False,
                    place_at_origin=False, symmetric_rest=False)
                w.submit_fbx_exports([(project, kind, source, self.target)])
            finally:
                if previous is sentinel:
                    del w._source_export_options
                else:
                    w._source_export_options = previous
            worker = w.process
            if (not w.busy or worker is None or w.current_stage != 'save_fbx' or
                    getattr(w, '_motion_export_targets', []) != [str(self.target)]):
                raise ValueError('导出未启动。' + w.status.text())
            self.worker = worker
            # MainWindow's handlers are already connected. These slots therefore
            # run after it drains stdout and applies failed/cancelled state.
            worker.finished.connect(self.export_finished)
            worker.errorOccurred.connect(self.export_error)
            self.dialog.show()
        except Exception as error:
            self.finish('无法启动 Maya 发送：' + str(error), warning=True)

    def export_error(self, error):
        if error == QProcess.FailedToStart and not self.done:
            self.finish('导出引擎无法启动，未发送到 Maya。', warning=True)

    def export_finished(self, code, exit_status):
        if self.done:
            return
        w = self.window
        if self.cancelled or w.cancelled:
            self.finish('已取消发送到 Maya；没有提交动作。')
            return
        if (code != 0 or exit_status != QProcess.NormalExit or w.failed or w.busy or
                w.current_stage != 'save_fbx' or
                getattr(w, '_motion_export_targets', []) != [str(self.target)]):
            self.finish('动作导出失败或任务已变化，未发送到 Maya。请查看控制台。', warning=True)
            return
        try:
            _, _, _, metadata_path, stamp, fps, label = self.selection
            if _stamp(metadata_path) != stamp:
                raise ValueError('导出期间源动作元数据已变化，请重新发送。')
            if self.receiver['id'] not in {row['id'] for row in connect_queue.list_receivers()}:
                raise ValueError('所选 Maya 接收器已关闭或心跳过期，请重新选择。')
            # A fresh destination alone is not evidence of success. Both the
            # exact export process result above and committed output are needed.
            if not self.target.is_file() or self.target.stat().st_size == 0:
                raise ValueError('导出引擎没有生成完整的 FBX。')
            self.dialog.setLabelText('正在复制 FBX 并提交到所选 Maya 实例…')
            self.copy = _PublishThread(self.receiver['id'], self.target, label, fps)
            _COPIES.add(self.copy)
            self.copy.finished.connect(self.copy_finished)
            app = QApplication.instance()
            if app is not None:
                app.aboutToQuit.connect(self.copy.shutdown)
            self.copy.start()
        except Exception as error:
            self.finish('未发送到 Maya：' + str(error), warning=True)

    def copy_finished(self):
        thread = self.copy
        # finished is emitted at thread termination; wait also joins any final
        # native-thread cleanup before releasing its Python object.
        thread.wait()
        job, error, cancelled = thread.job, thread.error, thread.was_cancelled
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.disconnect(thread.shutdown)
        _COPIES.discard(thread)
        thread.deleteLater()
        self.copy = None
        if job is not None:
            suffix = '（取消请求晚于队列提交）' if self.cancelled else ''
            self.finish(f"已提交到 Maya 实例 {self.receiver['id']}{suffix}。等待 Maya 接收；尚未确认导入。")
        elif cancelled:
            self.finish('已取消发送到 Maya；没有提交动作。')
        else:
            self.finish('发送到 Maya 失败：' + (error or '未生成队列任务。'), warning=True)

    def cancel(self):
        if self.done:
            return
        self.cancelled = True
        if self.copy is not None:
            self.copy.requestInterruption()
        elif self.worker is not None and self.window.process is self.worker and self.window.busy:
            # Never cancel a different task that started after this operation.
            self.window.cancel_job()
        self.window.status.setText('正在取消发送到 Maya…')

    def eventFilter(self, watched, event):
        if watched is self.window and event.type() == QEvent.Close and not self.done:
            self.cancel()
            event.ignore()
            return True
        return False

    def finish(self, message, warning=False):
        if self.done:
            return
        self.done = True
        w = self.window
        w.removeEventFilter(self)
        self.dialog.canceled.disconnect(self.cancel)
        self.dialog.close()
        self.dialog.deleteLater()
        if self.folder is not None:
            try:
                connect_queue.remove_export_directory(self.folder)
            except (OSError, ValueError) as error:
                w.log.append('Maya Connect staging retained: ' + str(error))
        if getattr(w, '_maya_connect_operation', None) is self:
            w._maya_connect_operation = None
        w.status.setText(message)
        w.log.append(message)
        # No message claims import/retarget success. Queue submission and Maya's
        # eventual acknowledgement are deliberately separate protocol actions.
        if warning:
            QMessageBox.warning(w, '发送到 Maya', message)
        self.deleteLater()


class MayaConnectWorkspace:
    def send_to_maya(self):
        """GUI button slot: one selected, committed source take; never inference."""
        if _busy(self) or getattr(self, '_maya_connect_operation', None) is not None:
            self.status.setText('当前正在处理或发送动作，请等待完成后再发送到 Maya。')
            return
        # Reserve before the modal picker: nested Qt event loops must not allow
        # a second sender to change options or borrow this export operation.
        self._maya_connect_operation = True
        try:
            selection = _selection(self)
            rows = connect_queue.list_receivers()
            if not rows:
                raise ValueError('没有正在接收的 Maya 实例。请在 Maya 中打开 Maya Connect 接收器。')
            receiver = _choose_receiver(self, rows)
            if receiver is None:
                self.status.setText('已取消发送到 Maya。')
                return
            if _busy(self) or _selection(self) != selection:
                raise ValueError('选择接收器期间动作或任务发生变化，请重新发送。')
            if receiver['id'] not in {row['id'] for row in connect_queue.list_receivers()}:
                raise ValueError('所选 Maya 实例已关闭或心跳过期，请重新选择。')
            operation = _SendOperation(self, receiver, selection)
            self._maya_connect_operation = operation
            operation.start()
        except Exception as error:
            message = '无法发送到 Maya：' + str(error)
            self.status.setText(message)
            QMessageBox.warning(self, '发送到 Maya', message)
        finally:
            if self._maya_connect_operation is True:
                self._maya_connect_operation = None
