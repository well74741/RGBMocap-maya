"""Settings and launch for the optional GEM-X worker."""

import uuid

from PySide6.QtWidgets import QMessageBox

from .gemx_runtime import configuration


class GemXWorkspace:

    def sync_gemx_controls(self):
        if self.model_choice.currentData() != 'gemx':
            return
        self.find_person_button.hide()
        self.people_help_dialog.setText(
            'GEM-X 会从一段固定相机视频中自动选择主要人物。'
            '请使用目标人物清晰可见的视频。重建后，勾选对应行即可显示该人物。')
        self.run_button.setToolTip('将一段固定相机视频重建为原生 SOMA 网格和骨架。')
        self.export_action.setToolTip('将原生 SOMA 导出为 FBX、BVH 或可移植的 Blender 工程包。要导出重定向后的动作，请选择对应角色。')
        self.run_button.setEnabled(not self.busy and not self.contact_saving)

    def show_gemx_start_error(self, reason):
        message = '无法启动 GEM-X：' + reason
        self.status.setText(message)
        self.log.append(message)
        QMessageBox.warning(self, 'GEM-X', message)

    def run_gemx(self):
        if self.busy or self.contact_saving:
            return
        if not self.info or not self.video_path:
            self.show_gemx_start_error('请先打开视频，再重建 3D 动作。')
            return
        from .models import missing
        from .offline_jobs import single_root, write_jobs

        try:
            configuration()
            if missing('gemx_assets'):
                self.status.setText('请在模型管理器中准备缺失的 GEM-X 文件。')
                self.open_model_manager()
                return
            interpolation = self.selected_interpolation()
            if not self.ready_for_interpolation(interpolation):
                return
            start, end = self.processing_range()
            if end - start > 60.001 or round((end - start) * 30) < 4:
                raise ValueError('请将视频裁剪为 30 fps 下的 4–1,800 帧（最长 60 秒）。\n'
                                 'Trim to 4–1,800 frames at 30 fps (up to 60 seconds).')
            root = self.workspace_root or single_root(self.video_path, self.info)
            _, jobs = write_jobs('gemx', dict(root=str(root), video=str(self.video_path),
                                 start=start, end=end, interpolation=interpolation,
                                 correct=self.motion_correction.isChecked(), correction=self.selected_correction_options()))
            self.start_jobs(jobs)
        except (OSError, ValueError, RuntimeError) as error:
            detail = str(error)
            if detail.startswith('GEM-X runtime needs setup.'):
                detail = '请退出 RGB MoCap，再运行 Setup_GEMX.cmd 安装 GEM-X 运行环境。\n' + detail
            self.show_gemx_start_error(detail)
