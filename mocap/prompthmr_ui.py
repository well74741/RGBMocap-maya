"""Lightweight PromptHMR controls and worker queue; no model imports in Qt."""
import json,uuid
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget,QVBoxLayout,QGroupBox,QLabel,QSpinBox,QCheckBox,QComboBox


class PromptHMRWorkspace:
    def build_prompthmr_settings(self):
        from .prompthmr_fastcam import SOURCE_URL

        page=QWidget();page.setProperty('motion_tool','prompthmr')
        layout=QVBoxLayout(page);layout.setContentsMargins(0,0,0,0);layout.setSpacing(10);layout.setAlignment(Qt.AlignTop)
        group=QGroupBox('PromptHMR 设置');box=QVBoxLayout(group);box.setSpacing(7);layout.addWidget(group)
        box.addWidget(QLabel('相机'))
        self.prompthmr_camera=QComboBox();self.prompthmr_camera.addItem('固定相机','static');self.prompthmr_camera.addItem('移动相机／DroidCalib + Metric3D','moving')
        self.prompthmr_camera.addItem('固定相机 + GeoCalib','static_geocalib')
        self.prompthmr_camera.addItem('移动相机 + GeoCalib','moving_geocalib')
        self.prompthmr_camera.setItemData(2, '固定相机；由 GeoCalib 根据背景估算竖直方向。', Qt.ToolTipRole)
        self.prompthmr_camera.setItemData(3, '由 DroidCalib + Metric3D 估算相机轨迹，由 GeoCalib 根据背景估算竖直方向。', Qt.ToolTipRole)
        self.prompthmr_camera.setToolTip('固定相机和移动相机默认使用 SPEC。选择带 GeoCalib 的选项可利用多帧背景估算竖直方向。两种移动相机选项都使用 DroidCalib + Metric3D。设置在重建 3D 动作时生效。')
        box.addWidget(self.prompthmr_camera)
        box.addWidget(QLabel('人物数量'))
        self.prompthmr_people=QSpinBox();self.prompthmr_people.setRange(0,8);self.prompthmr_people.setValue(2)
        self.prompthmr_people.setToolTip('设置同时跟踪的人数上限。设为 0 时自动检测，最多 8 人。双人互动可先设为 2。请确保目标人物在视频开头附近可见；此选项不能指定具体人物。设置在重建 3D 动作时生效。')
        box.addWidget(self.prompthmr_people)
        self.prompthmr_interaction=QCheckBox('互动提示');self.prompthmr_interaction.setChecked(True)
        self.prompthmr_interaction.setToolTip('让 PromptHMR 同时考虑多个人物，可能改善互动时的相对位置，但不保证手部接触，也无法避免身体穿插。关闭后使用官方默认的视频处理流程。设置在重建 3D 动作时生效。')
        box.addWidget(self.prompthmr_interaction)
        self.prompthmr_fastcam=QCheckBox('FastCam 世界空间校正（实验性）')
        self.prompthmr_fastcam.setToolTip('对 PromptHMR 推断出的人物使用 WorldHMR-FastCam 的轨迹和相机优化器。复用已安装的 PromptHMR 模型。首次使用前请运行 Setup_FastCam.cmd 安装优化器。官方源代码：'+SOURCE_URL)
        box.addWidget(self.prompthmr_fastcam)
        self.prompthmr_fastcam.toggled.connect(self.prompthmr_settings_changed)
        self.prompthmr_notice=QLabel();self.prompthmr_notice.setWordWrap(True);self.prompthmr_notice.setTextFormat(Qt.PlainText);box.addWidget(self.prompthmr_notice)
        group.setToolTip('支持单段固定或移动相机视频。使用 SAM2 跟踪、PromptHMR 图像和视频推理，以及原生世界空间后优化。不推断手指动画。“低内存”模式限制同时保留的图像和深度批次数量，不支持额外的分块显存卸载。')
        self.prompthmr_camera.currentIndexChanged.connect(self.prompthmr_settings_changed)
        self.prompthmr_people.valueChanged.connect(self.prompthmr_settings_changed)
        self.prompthmr_interaction.toggled.connect(self.prompthmr_settings_changed)
        self.model_pages.addWidget(page)
        self.model_choice.setItemData(self.model_choice.findData('prompthmr'),'PromptHMR：从单段视频在同一场景中重建人物，尤其适合多人互动。支持固定或移动相机，不生成手指动画。需要单独安装可选运行环境。',Qt.ToolTipRole)

    def prompthmr_options(self):
        from .prompthmr_pipeline import options
        return options(dict(people=self.prompthmr_people.value(),interaction=self.prompthmr_interaction.isChecked(),
                            camera=self.prompthmr_camera.currentData(),fastcam=self.prompthmr_fastcam.isChecked()))

    def restore_prompthmr_options(self,value):
        from .prompthmr_pipeline import options
        value=options(value)
        mode = value.get('camera','static')
        if value.get('gravity')=='geocalib':
            mode += '_geocalib'
        self.prompthmr_camera.blockSignals(True)
        self.prompthmr_camera.setCurrentIndex(self.prompthmr_camera.findData(mode))
        self.prompthmr_camera.blockSignals(False)
        for control,setting in ((self.prompthmr_people,value['people']),(self.prompthmr_interaction,value['interaction']),
                                (self.prompthmr_fastcam,value.get('fastcam',False))):
            control.blockSignals(True)
            if isinstance(control,QCheckBox):control.setChecked(setting)
            else:control.setValue(setting)
            control.blockSignals(False)

    def prompthmr_settings_changed(self,*_):
        if hasattr(self,'readiness'):self.update_readiness()

    def sync_prompthmr_controls(self):
        if self.model_choice.currentData()!='prompthmr':return
        self.find_person_button.hide()
        self.people_help_dialog.setText('PromptHMR 会在重建 3D 动作时同时跟踪人物，无需点击“查找人物”。选择固定或移动相机；双人互动可将“人物数量”设为 2，设为 0 时自动检测（最多 8 人）。请确保目标人物在视频开头附近可见。\n\n重建后，勾选人物所在行可显示该人物，选中该行可编辑接触时段。所有人物共享同一个推断出的世界空间。“互动提示”不保证接触，也无法避免身体穿插。不生成手指动画。')
        self.prompthmr_people.setEnabled(not self.busy);self.prompthmr_interaction.setEnabled(not self.busy);self.prompthmr_camera.setEnabled(not self.busy)
        self.prompthmr_fastcam.setEnabled(not self.busy)
        message=''
        try:
            from .prompthmr_runtime import configuration
            configuration()
            selected = self.prompthmr_options()
            if selected.get('camera')=='moving':
                from .prompthmr_camera_runtime import configuration as camera_configuration
                camera_configuration()
            if selected.get('gravity')=='geocalib':
                from .camera_alignment_support import configuration as gravity_configuration
                gravity_configuration()
            if self.prompthmr_fastcam.isChecked():
                from .prompthmr_fastcam import source_files
                from .prompthmr_fastcam_install import source_folder
                source_files(source_folder())
            if self.project is not None:
                state=json.loads((self.project/'project.json').read_text(encoding='utf8'));saved=state.get('prompthmr_options',{})
                if saved!=self.prompthmr_options():message='PromptHMR 设置已更改。当前仍显示上一次的动作；请点击“重建 3D 动作”应用新设置。'
                elif state.get('pipeline',{}).get('model')=='prompthmr':
                    receipt=self.project/'prompthmr_source.json'
                    if receipt.is_file() and not json.loads(receipt.read_text(encoding='utf8')).get('native',{}).get('hand_pose_policy'):
                        message='当前动作使用旧版 PromptHMR 手指占位数据。请点击“重建 3D 动作”更新手部，已通过验证的推理缓存会复用。'
        except (OSError,ValueError,RuntimeError) as error:
            message = str(error)
            if message.startswith('PromptHMR runtime is not installed.'):
                message = '尚未安装 PromptHMR 环境。请先退出应用，再运行 Setup_PromptHMR.cmd。\n'+message
            elif message.startswith('Moving-camera support is not installed.'):
                message = '尚未安装移动相机支持。请退出应用后运行 Setup_PromptHMR.cmd 并选择安装相机支持，或改用固定相机。\n'+message
            else:
                message = '无法使用当前 PromptHMR 设置：'+message
            self.run_button.setEnabled(False)
        self.prompthmr_notice.setText(message);self.prompthmr_notice.setVisible(bool(message))
        self.run_button.setToolTip('使用所选相机模式，从单段视频同时跟踪和重建人物。保留推断出的共享场景，可在重建后应用动作校正。不跟踪手指。')

    def run_prompthmr(self):
        if self.busy or self.contact_saving or not self.video_path or not self.info:return
        try:
            from .prompthmr_runtime import configuration
            from .models import BY_KEY,ready
            from .prompthmr_models import required_keys
            from .offline_jobs import single_root, write_jobs
            configuration()
            selected = self.prompthmr_options()
            if selected.get('camera')=='moving':
                from .prompthmr_camera_runtime import configuration as camera_configuration
                camera_configuration()
            if selected.get('gravity')=='geocalib':
                from .camera_alignment_support import configuration as gravity_configuration
                gravity_configuration()
            if any(not ready(BY_KEY[key]) for key in required_keys(selected)):
                self.status.setText('请在模型管理器中准备 PromptHMR 所需的相机和人体模型文件。')
                self.open_model_manager()
                return
            interpolation = self.selected_interpolation()
            if not self.ready_for_interpolation(interpolation):
                return
            first,end=self.processing_range()
            root = self.workspace_root or single_root(self.video_path, self.info)
            _, jobs = write_jobs('prompthmr', dict(root=str(root), video=str(self.video_path), start=first,
                                 end=end, interpolation=interpolation, options=selected,
                                 fps_mode=self.motion_fps.currentData(),
                                 correction_enabled=self.motion_correction.isChecked(), correction=self.selected_correction_options()))
            self.start_jobs(jobs)
        except (OSError,ValueError,RuntimeError) as error:self.status.setText('无法启动 PromptHMR：'+str(error))
