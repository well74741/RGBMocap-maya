"""File-menu project saving, with the bulk I/O isolated in a worker."""
import tempfile
import time
from pathlib import Path
from PySide6.QtWidgets import QFileDialog
from .project_storage import storage_root, manifest
from .storage import atomic_json
from .task_progress import duration


# Translate known validator messages for display only; leave other details intact.
_DESTINATION_ERRORS = {
    'Choose a new folder name. Existing folders are never overwritten.': '请选择新的文件夹名称，不会覆盖现有文件夹。',
    'Choose an existing location for the new project folder.': '请选择一个已存在的位置来创建新项目文件夹。',
    'Save the copy outside the current project folder.': '请将副本保存在当前项目文件夹之外。',
}


class ProjectSaving:
    def save_project_as(self):
        if self.busy or self.contact_saving or self.mamma_pending or self.video_path is None:
            return
        if any(info.get('unsaved') for info in self.contact_tracks.values()):
            self.status.setText('请先保存接触时序，再另存项目副本。')
            return
        root = self.workspace_root or ((storage_root(self.project) or self.people_root or self.project) if self.project else None)
        suggested = root.parent / (root.name + ' Copy') if root else self.video_path.with_suffix('')
        name, _ = QFileDialog.getSaveFileName(self, '项目另存为 — 新建文件夹', str(suggested),
                                              '项目文件夹 (*)', options=QFileDialog.DontConfirmOverwrite)
        if name:
            self.submit_project_save(Path(name))

    def submit_project_save(self, target):
        if self.busy or self.contact_saving or self.mamma_pending or self.video_path is None:
            return False
        if any(info.get('unsaved') for info in self.contact_tracks.values()):
            self.status.setText('请先保存接触时序，再另存项目副本。')
            return False
        try:
            from .project_save import validate_destination
            root = self.workspace_root or ((storage_root(self.project) or self.people_root or self.project) if self.project else None)
            target = validate_destination(root, target)
            self.stop_playback()
            view = self.motion_view
            self._project_save_view = {key: getattr(view, key).copy() if hasattr(getattr(view, key), 'copy') else getattr(view, key)
                for key in ('yaw', 'pitch', 'distance', 'pan', 'scene_center')}
            self._project_save_temp = tempfile.TemporaryDirectory(prefix='rgbmocap-save-')
            request = Path(self._project_save_temp.name) / 'save.json'
            pipeline = {'result': self.selected_result()}
            # A loaded project's model identity belongs to its inference, even
            # when the user has selected another model for a future run.
            pipeline['model'] = manifest(self.project).get('pipeline', {}).get('model', 'gvhmr') if self.project else self.model_choice.currentData()
            atomic_json(request, dict(source=str(root) if root else None,
                active=str(self.project) if self.project else None, video=str(self.video_path), target=str(target),
                model=self.model_choice.currentData(), pipeline=pipeline,
                fps_mode=self.motion_fps.currentData(),
                preview_fps=self.info['fps'],
                workspace_view=self.workspace_view(),
                workspace_settings=self.workspace_settings(),
                mamma_inputs=self.mamma_inputs,
                mamma_active_camera=self.mamma_active_camera,
                flow_options=self.selected_flow_options(),
                exmr_options={'static_camera':self.exmr_camera.currentData(),'smoothing':'global' if self.exmr_smoothing.isChecked() else 'none'},
                correction=self.selected_correction_options(), frame=self.slider.value(),
                trim=[self.slider.clip_in, self.slider.clip_out]))
            self._project_save_request = request
            self._project_saved_root = None
            self.start_jobs([('save_project', ['--request', str(request)])])
            return True
        except (OSError, ValueError) as error:
            detail = str(error)
            self.status.setText('无法保存项目：' + _DESTINATION_ERRORS.get(detail, detail))
            self.cleanup_project_save()
            return False

    def finish_project_save(self):
        root = getattr(self, '_project_saved_root', None)
        if root is not None:
            # A successful atomic commit wins over a last-millisecond Cancel.
            elapsed = duration(time.monotonic() - self.task_state.started, chinese=True)
            self.cancelled = False
            self.load_project(root)
            for key, value in self._project_save_view.items():
                setattr(self.motion_view, key, value)
            self.motion_view.auto_fit = False
            self.motion_view.update()
            self.status.setText('项目已保存：' + str(root))
            self.task_info.setText(f'已完成 · 用时 {elapsed}')
            self.progress.setRange(0,100);self.progress.setValue(100)
        elif not self.failed:
            self.status.setText('已取消保存，当前项目保持不变。')
        self.cleanup_project_save()
        self.update_readiness()

    def cleanup_project_save(self):
        temporary = getattr(self, '_project_save_temp', None)
        if temporary is not None:
            temporary.cleanup()
        self._project_save_temp = None
        self._project_save_request = None
