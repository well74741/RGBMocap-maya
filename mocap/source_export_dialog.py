"""Source-motion export options; existing character exports remain separate."""
from PySide6.QtCore import Qt
from .theme import set_appearance_style
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QComboBox,
    QCheckBox, QLabel, QDialogButtonBox, QDoubleSpinBox, QWidget, QPushButton,
    QTableWidget, QTableWidgetItem, QHeaderView, QPlainTextEdit, QAbstractItemView)

from .export_options import FBX_A_POSE_DEGREES
from .face_export_ui import FaceExportControls
from .local_choices import apply_choices, control_values, remember, restore
from .tooltips import tooltip_text

CHOICES = 'source_export'
REST_POSES = {'t': 'T 形姿势', 'a': 'A 形姿势'}

# These strings are supplied by shared validators. Translate known UI messages
# here; pass unknown diagnostics, including paths and names, through unchanged.
_EXPORT_BLOCKERS = {
    'Check a person in the Track tab to export their takes.': '请在跟踪选项卡中勾选要导出片段的人物。',
    'Choose at least one take to export.': '请至少选择一个要导出的片段。',
    'The selected takes changed. Open Choose takes and update the selection.': '所选片段已发生变化。请打开“选择片段”并更新选择。',
}
_TAKE_STATUSES = {
    'Ready': '就绪',
    'Pending contact edits': '接触锁定编辑待保存',
    'Apply Correction': '需要应用修正',
    'Reconstruct 3D': '需要 3D 重建',
    'Prepare Preview': '需要准备预览',
}
_TAKE_GUIDANCE = {
    'There are contact-lock edits that have not finished saving.': '接触锁定编辑尚未保存完毕。',
    'Finish saving the contact edits, then click Apply Correction.': '保存接触锁定编辑后，再应用修正。',
    'The saved SOMA correction is missing or no longer matches this take.': '已保存的 SOMA 修正缺失，或不再与此片段匹配。',
    'Select the take and click Apply Correction.': '选择该片段，然后应用修正。',
    'The saved SOMA motion is missing, incomplete, or out of date.': '已保存的 SOMA 动作缺失、不完整或已过期。',
    'Select the take and click Reconstruct 3D.': '选择该片段，然后执行 3D 重建。',
    'A previous 3D reconstruction did not finish.': '先前的 3D 重建未完成。',
    'This take has no saved 3D body motion.': '此片段没有已保存的 3D 身体动作。',
    'The take has body motion, but the selected refinement result is missing.': '此片段已有身体动作，但缺少所选的优化结果。',
    'Choose an available motion result or run Reconstruct 3D with the intended refinement options.': '请选择可用的动作结果，或使用所需的优化选项重新执行 3D 重建。',
    'A previous FlowHMR placement update did not finish.': '先前的 FlowHMR 位置更新未完成。',
    'The saved FlowHMR placement no longer matches its camera or motion inputs.': '已保存的 FlowHMR 位置不再与输入的相机或动作匹配。',
    'Click Prepare Preview. Reconstruct 3D if the app reports an invalid prediction.': '请准备预览。如果应用提示预测无效，请执行 3D 重建。',
    'A previous Motion Correction run did not finish.': '先前的动作修正未完成。',
    'This take has no saved correction for the selected motion.': '此片段没有针对所选动作保存的修正。',
    'The saved motion was corrected with different correction or floor settings.': '已保存的动作使用了不同的修正或地面设置。',
    'The saved correction uses an older shared scene floor or camera placement.': '已保存的修正使用了旧的共享场景地面或相机位置。',
    'The contact-lock timings changed after the last correction.': '上次修正后，接触锁定时序发生了变化。',
    'The corrected motion file is missing.': '缺少修正后的动作文件。',
    'The frame rate was changed after the last correction.': '上次修正后，帧率发生了变化。',
    'The saved correction data could not be read or verified.': '无法读取或验证已保存的修正数据。',
    'The saved correction no longer matches this take’s motion or body model.': '已保存的修正不再与此片段的动作或人体模型匹配。',
    'A previous preview or export-skeleton preparation did not finish.': '先前的预览或导出骨骼准备未完成。',
    'The selected source motion no longer matches its inputs or model.': '所选源动作不再与输入或模型匹配。',
    'Reconstruct the take, or choose another available motion result.': '请重建此片段，或选择其他可用的动作结果。',
    'The preview files are missing or no longer match the selected motion.': '预览文件缺失，或不再与所选动作匹配。',
    'The export skeleton has not been prepared for the selected motion.': '尚未为所选动作准备导出骨骼。',
    'The saved export skeleton no longer matches the selected motion or preview.': '已保存的导出骨骼不再与所选动作或预览匹配。',
    'Select the take and click Prepare Preview.': '选择该片段，然后准备预览。',
    'Select the take and click Prepare Preview to rebuild the shared scene.': '选择该片段，然后准备预览以重建共享场景。',
    'Shared scene cameras are stale. Use Prepare Preview': '共享场景相机已过期，请重新准备预览。',
    'Shared scene anchor changed. Use Prepare Preview': '共享场景锚点已变化，请重新准备预览。',
    'Scene camera intrinsics differ. Use Prepare Preview': '场景相机内参不一致，请重新准备预览。',
    'FlowHMR placement needs updating. Use Prepare Preview': 'FlowHMR 位置需要更新，请重新准备预览。',
}


def _take_frame_range(choice):
    return f'第 {choice.first + 1}–{choice.end} 帧'


def _take_details(choice):
    label = f'{choice.person_name} · 片段 {choice.number}（{_take_frame_range(choice)}）'
    issue = choice.issue
    if issue is None:
        return f'{label}\n可以导出。'
    reason = _TAKE_GUIDANCE.get(issue.reason, issue.reason)
    action = _TAKE_GUIDANCE.get(issue.action, issue.action)
    return f'{label}\n原因：{reason}\n解决方法：{action}'


class SourceExportDialog(QDialog):
    def __init__(self,parent=None,*,show_take_scope=False,default_all_takes=False,validate=None,take_choices=None):
        super().__init__(parent);self.setWindowTitle('导出');self.setFixedSize(660,520)
        self.show_take_scope=show_take_scope
        self.validate=validate
        self.checked_exports=None
        self.take_choices=take_choices
        self.selected_take_paths=None
        self.model=parent.model_choice.currentData() if parent is not None and hasattr(parent,'model_choice') else None
        layout=QVBoxLayout(self);layout.setContentsMargins(18,18,18,18);layout.setSpacing(12)
        form=QFormLayout();form.setVerticalSpacing(12);layout.addLayout(form)
        self.format=QComboBox()
        self.format.addItem('FBX (.fbx)','fbx');self.format.addItem('BVH (.bvh)','bvh')
        self.format.addItem('Blender 工程及视频 (.blend)','blend')
        form.addRow('格式',self.format)
        self.take_scope=QComboBox()
        self.take_scope.addItem('当前片段', 'current')
        self.take_scope.addItem('勾选人物的所有片段', 'all')
        self.take_scope.addItem('指定片段', 'selected')
        self.take_scope.setCurrentIndex(int(default_all_takes and show_take_scope))
        self.take_scope_label=QLabel('导出范围')
        self.take_controls=QWidget()
        range_layout=QHBoxLayout(self.take_controls)
        range_layout.setContentsMargins(0,0,0,0)
        range_layout.addWidget(self.take_scope,1)
        self.choose_takes_button=QPushButton('选择片段…')
        self.choose_takes_button.clicked.connect(self.choose_takes)
        range_layout.addWidget(self.choose_takes_button)
        form.addRow(self.take_scope_label,self.take_controls)
        self.blend_layout = QComboBox()
        self.blend_layout.addItem('分别导出 Blender 文件', 'separate')
        self.blend_layout.addItem('合并为一个 Blender 文件', 'combined')
        self.blend_layout.setToolTip('将所选人物和片段合并到同一条 Blender 时间轴，或为每个片段单独导出一套文件。')
        self.blend_layout_label = QLabel('Blender 输出方式')
        form.addRow(self.blend_layout_label, self.blend_layout)
        self.profile=QComboBox();self.profile.addItem('通用 / Blender','generic')
        if self.model!='gemx':self.profile.addItem('3ds Max Biped','biped')
        self.profile.setToolTip('“通用 / Blender”保留解剖学骨骼名称和原始旋转顺序；“3ds Max Biped”使用 Character Studio 骨骼名称和统一的 ZXY 旋转顺序。两者均以米为单位，Y 轴向上。')
        self.profile_label=QLabel('BVH 导出配置');form.addRow(self.profile_label,self.profile)
        self.fbx_profile = QComboBox()
        self.fbx_profile.addItem('通用 / Blender', 'generic')
        self.fbx_profile.addItem('UE5 人体模型 (Manny/Quinn)', 'ue5_mannequin')
        self.fbx_profile_label = QLabel('FBX 导出配置')
        form.addRow(self.fbx_profile_label, self.fbx_profile)
        self.ue5_target = QComboBox()
        self.ue5_target.addItem('Manny', 'manny')
        self.ue5_target.addItem('Quinn', 'quinn')
        self.ue5_target_label = QLabel('目标人体模型')
        form.addRow(self.ue5_target_label, self.ue5_target)
        self.ue5_root = QComboBox()
        self.ue5_root.addItem('保留根运动', False)
        self.ue5_root.addItem('原地运动', True)
        self.ue5_root.setToolTip('“保留根运动”保留根骨骼的水平位移；“原地运动”移除此位移。')
        self.ue5_root_label = QLabel('根运动')
        form.addRow(self.ue5_root_label, self.ue5_root)
        self.ue5_mesh = QCheckBox('包含人体模型网格')
        self.ue5_mesh.setToolTip('同时导出所选人体模型的蒙皮网格，适用于没有 SK_Mannequin 的项目。')
        layout.addWidget(self.ue5_mesh)
        self.fbx_rest_pose = QComboBox()
        for pose_id, label in REST_POSES.items():
            self.fbx_rest_pose.addItem(label, pose_id)
        self.fbx_rest_pose.setToolTip(
            f'选择导出 FBX 的参考姿势。A 形姿势的上臂从水平位置向下倾斜 {FBX_A_POSE_DEGREES}°。'
            '动作关键帧保留原始姿势。')
        self.fbx_rest_label = QLabel('静止姿势')
        form.addRow(self.fbx_rest_label, self.fbx_rest_pose)
        self.fbx_compatibility=QCheckBox('FBX 兼容模式 (Maya)')
        self.fbx_compatibility.setToolTip('写入适用于 Maya 和 Blender 的 FBX（内置写入器直接输出，无需 Blender）。取消勾选时使用原有的 FBX 导出器。')
        layout.addWidget(self.fbx_compatibility)
        self.whole_scene=QCheckBox('MAMMA 完整场景：身体网格和所有相机');layout.addWidget(self.whole_scene)
        self.whole_scene.setToolTip('导出勾选的人物、精确的动画表面、参考骨骼以及所有已标定的相机及其视频。保留原始时间轴。网格缓存可能占用较多空间。')
        self.tpose=QCheckBox('在动作前插入 T 形姿势');self.tpose.setChecked(False)
        layout.addWidget(self.tpose)
        self.place_at_origin=QCheckBox('移至原点');layout.addWidget(self.place_at_origin)
        self.place_at_origin.setToolTip('将每个人导出的首帧移至世界坐标 X/Z 平面的原点，保留高度和移动轨迹。每个人独立居中，因此人物之间的相对位置会改变。')
        self.symmetric_rest=QCheckBox('对称静止姿势');layout.addWidget(self.symmetric_rest)
        self.symmetric_rest.setToolTip('将左右静止骨骼镜像对称，对成对骨骼取平均长度，并使脊柱竖直。保留动画旋转和时序，但比例变化可能改变手脚的位置。仅影响导出的文件。')
        self.animate_camera=QCheckBox('导出已保存的相机跟踪');self.animate_camera.setChecked(True);layout.addWidget(self.animate_camera)
        self.background_refine=QCheckBox('优化相机旋转');layout.addWidget(self.background_refine)
        self.background_refine.setToolTip('利用背景特征优化已保存的相机旋转。仅应用通过验证且不超过 2° 的修正；不可靠的样本保留原始相机。使用 CPU 处理，不重新推理动作，也不修正相机位置。关闭后保留原始跟踪。')
        if parent is not None and hasattr(parent,'camera_tools'):self.background_refine.setChecked(parent.camera_tools.background_options().get(self.model,False))
        self.translation_scale=QDoubleSpinBox();self.translation_scale.setRange(0,100);self.translation_scale.setDecimals(3);self.translation_scale.setValue(1);self.translation_scale.setSingleStep(.1)
        if parent is not None and hasattr(parent,'camera_tools'):self.translation_scale.setValue(parent.camera_tools.scale.value())
        self.translation_scale.setToolTip('缩放已保存的相机位移估计值。0 固定相机中心，1 使用估计值。不会改变源动画。')
        self.scale_label=QLabel('相机位移缩放');form.addRow(self.scale_label,self.translation_scale)
        self.face_export = FaceExportControls()
        layout.addWidget(self.face_export)
        self.note=QLabel();self.note.setWordWrap(True);layout.addWidget(self.note)
        self.validation_error=QPlainTextEdit()
        self.validation_error.setReadOnly(True)
        self.validation_error.setFixedHeight(90)
        self.validation_error.setAccessibleName('导出受阻的原因和解决方法')
        set_appearance_style(self.validation_error, 'color: #f2b899;')
        self.validation_error.hide()
        layout.addWidget(self.validation_error)
        self.take_scope.currentIndexChanged.connect(self.update_format)
        layout.addStretch(1)
        buttons=QDialogButtonBox(QDialogButtonBox.Save|QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText('继续…')
        buttons.button(QDialogButtonBox.Cancel).setText('取消')
        buttons.accepted.connect(self.accept);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        self.defaults_button = buttons.addButton('恢复默认设置', QDialogButtonBox.ResetRole)
        self.defaults_button.clicked.connect(self.reset_defaults)
        self.initial_choices = control_values(self.resettable_controls())
        self.initial_camera_scale = self.translation_scale.value()
        self.kept_choices=restore(self.remembered_controls(),CHOICES)
        for signal in (self.format.currentIndexChanged,self.fbx_profile.currentIndexChanged,self.fbx_rest_pose.currentIndexChanged,self.blend_layout.currentIndexChanged,self.whole_scene.toggled,self.animate_camera.toggled):signal.connect(self.update_format)
        self.update_format()
    def update_format(self):
        fmt=self.format.currentData();blend=fmt=='blend';whole=blend and self.model=='mamma' and self.whole_scene.isChecked()
        self.take_scope_label.setVisible(self.show_take_scope)
        self.take_controls.setVisible(self.show_take_scope)
        self.choose_takes_button.setVisible(self.take_scope.currentData()=='selected')
        self.validation_error.hide()
        self.profile_label.setVisible(fmt=='bvh');self.profile.setVisible(fmt=='bvh')
        mannequin = fmt == 'fbx' and self.fbx_profile.currentData() == 'ue5_mannequin'
        for control in (self.fbx_profile_label, self.fbx_profile):
            control.setVisible(fmt == 'fbx')
        for control in (self.ue5_target_label, self.ue5_target, self.ue5_root_label, self.ue5_root):
            control.setVisible(mannequin)
        self.ue5_mesh.setVisible(mannequin)
        self.fbx_compatibility.setVisible(fmt == 'fbx' and not mannequin)
        self.blend_layout_label.setVisible(blend and not whole)
        self.blend_layout.setVisible(blend and not whole)
        self.fbx_rest_label.setVisible(fmt == 'fbx' and not mannequin)
        self.fbx_rest_pose.setVisible(fmt == 'fbx' and not mannequin)
        pose_id = self.fbx_rest_pose.currentData() if fmt == 'fbx' else 't'
        leading = REST_POSES.get(pose_id, REST_POSES['t'])
        self.tpose.setText(f'在动作前插入 {leading}')
        self.tpose.setToolTip(f'在动作首帧的根骨骼位置插入 {leading}。原始动作从后一帧开始。')
        self.whole_scene.setVisible(blend and self.model=='mamma')
        self.tpose.setVisible(not whole and not mannequin)
        for control in (self.place_at_origin, self.symmetric_rest):
            control.setVisible(not blend and not mannequin)
        self.animate_camera.setVisible(blend and not whole)
        camera=blend and not whole and self.model in ('flowhmr','exmr')
        self.background_refine.setVisible(camera);self.background_refine.setEnabled(self.animate_camera.isChecked())
        self.scale_label.setVisible(camera);self.translation_scale.setVisible(camera);self.translation_scale.setEnabled(self.animate_camera.isChecked())
        if mannequin:
            self.note.setText('导出适用于 SK_Mannequin 的动画。如果目标项目没有该骨骼，请同时导出网格。')
            self.layout().activate()
            return
        if self.model=='gemx':
            self.symmetric_rest.hide();self.symmetric_rest.setEnabled(False)
            if blend:self.tpose.hide();self.animate_camera.hide()
            self.note.setText('将原生 SOMA 骨骼、精确的动画表面和同步视频导出到新的 Blender 文件夹。请将这些文件放在一起。' if blend else
                              '以 30 fps 导出所选 SOMA Native77 骨骼和动作。可选首帧使用所选的 FBX 静止姿势。' if fmt == 'fbx' else
                              '以 30 fps 导出所选 SOMA Native77 骨骼和动作。BVH 以米为单位，Y 轴向上。可选首帧使用原生静止姿势。')
            self.layout().activate()
            return
        text=('新建文件夹，存放 .blend 文件、视频和网格缓存。请保持文件夹完整。身体表面已烘焙为 PC2 缓存，骨骼是单独的可编辑参考。不插入 T 形姿势。' if whole else
              '将所选人物和片段合并到同一个 .blend 文件，共用一条时间轴。请将同步视频保存在该文件旁。' if blend and self.blend_layout.currentData() == 'combined' else
              '新建文件夹，存放 .blend 文件和同步视频。请将两者放在一起。视频只用作相机视图背景，不是渲染背景。保存的是相机移动的估计值。' if blend else
              '使用所选 FBX 静止姿势导出源骨骼。可选择插入相同姿势作为动画首帧。' if fmt == 'fbx' else
              '导出所选源骨骼。BVH 以米为单位，Y 轴向上。可选择插入 T 形姿势作为动画首帧。')
        self.note.setText(text)
        self.layout().activate()
    def choose_takes(self):
        if self.take_choices is None:
            return
        try:
            choices=self.take_choices()
        except (OSError, ValueError, KeyError) as error:
            self.validation_error.setPlainText(f'无法读取可选片段。\n{error}')
            self.validation_error.show()
            return
        initial=self.selected_take_paths
        if initial is None:
            initial={getattr(self.parent(), 'project', None)}
        dialog=TakeSelectionDialog(choices, initial, self)
        if dialog.exec()==QDialog.Accepted:
            self.selected_take_paths=dialog.selected_paths()
            count=len(self.selected_take_paths)
            self.choose_takes_button.setText(f'选择片段… ({count})')
            self.validation_error.hide()

    def accept(self):
        if self.validate is not None:
            try:
                self.checked_exports=self.validate(self.options())
            except (OSError, ValueError, KeyError) as error:
                from .storage import path_error_message
                detail = path_error_message(error)
                detail = _EXPORT_BLOCKERS.get(detail, detail)
                self.validation_error.setPlainText(f'无法导出。\n{detail}')
                self.validation_error.show()
                return
        try:remember(self.remembered_controls(),CHOICES,self.kept_choices)
        except (OSError,ValueError) as error:
            log=getattr(self.parent(),'log',None)
            if log is not None:log.append('无法保存导出选项：'+str(error))
        super().accept()

    def reset_defaults(self):
        apply_choices(self.resettable_controls(), self.initial_choices)
        self.translation_scale.setValue(self.initial_camera_scale)
        self.kept_choices.clear()
        self.update_format()

    def resettable_controls(self):
        return dict(self.remembered_controls(), blend_layout=self.blend_layout,
                    whole_scene=self.whole_scene, animate_camera=self.animate_camera,
                    background_refine=self.background_refine)

    def remembered_controls(self):
        # Take scope and chosen takes belong to the open project; they are not remembered.
        return dict(format=self.format,bvh_profile=self.profile,fbx_profile=self.fbx_profile,
                    ue5_target=self.ue5_target,ue5_in_place=self.ue5_root,ue5_include_mesh=self.ue5_mesh,
                    fbx_rest_pose=self.fbx_rest_pose,fbx_compatibility=self.fbx_compatibility,
                    prepend_tpose=self.tpose,place_at_origin=self.place_at_origin,symmetric_rest=self.symmetric_rest,
                    **self.face_export.controls())

    def options(self):
        fmt=self.format.currentData();whole=fmt=='blend' and self.model=='mamma' and self.whole_scene.isChecked()
        scope=self.take_scope.currentData() if self.show_take_scope else ('all' if whole else 'current')
        selection=dict(take_scope=scope,**self.face_export.options())
        if scope=='selected':
            selection['selected_takes']=self.selected_take_paths or ()
        if self.model=='gemx' and fmt=='blend':
            return dict(format='blend',animate_camera=False,blend_layout=self.blend_layout.currentData(),
                        **selection)
        value=dict(format='blend_scene' if whole else fmt,bvh_profile=self.profile.currentData() if fmt=='bvh' else 'generic',prepend_tpose=self.tpose.isChecked() and not whole,**selection)
        if fmt == 'fbx':
            value['fbx_profile'] = self.fbx_profile.currentData()
            if value['fbx_profile'] == 'ue5_mannequin':
                return dict(value, ue5_target=self.ue5_target.currentData(),
                            ue5_in_place=self.ue5_root.currentData(), ue5_include_mesh=self.ue5_mesh.isChecked(),
                            prepend_tpose=False,
                            place_at_origin=False, symmetric_rest=False)
            value['fbx_compatibility'] = self.fbx_compatibility.isChecked()
            value['fbx_rest_pose'] = self.fbx_rest_pose.currentData()
        value.update(place_at_origin=self.place_at_origin.isChecked() and fmt in ('fbx','bvh'),symmetric_rest=self.model!='gemx' and self.symmetric_rest.isChecked() and fmt in ('fbx','bvh'))
        if fmt=='blend':value.update(blend_layout=self.blend_layout.currentData(),animate_camera=self.animate_camera.isChecked(),background_refine=self.background_refine.isChecked() and self.animate_camera.isChecked() and self.model in ('flowhmr','exmr'),camera_translation_scale=self.translation_scale.value())
        return value


class TakeSelectionDialog(QDialog):
    def __init__(self, choices, initial, parent=None):
        super().__init__(parent)
        self.setWindowTitle('选择片段')
        self.resize(620,380)
        self.choices=choices
        self.paths=[choice.project for choice in choices]
        layout=QVBoxLayout(self)
        self.table=QTableWidget(len(choices),3,self)
        self.table.setHorizontalHeaderLabels(['人物 / 片段','帧范围','状态'])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(0,QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeToContents)
        layout.addWidget(self.table)
        for row,choice in enumerate(choices):
            name=QTableWidgetItem(f'{choice.person_name} · 片段 {choice.number}')
            flags=Qt.ItemIsEnabled | Qt.ItemIsSelectable
            name.setFlags(flags | Qt.ItemIsUserCheckable if choice.source is not None else flags)
            if choice.source is not None:
                name.setCheckState(Qt.Checked if choice.project in initial else Qt.Unchecked)
            self.table.setItem(row,0,name)
            status=_TAKE_STATUSES.get(choice.status, choice.status)
            for column,text in ((1,_take_frame_range(choice)),(2,status)):
                item=QTableWidgetItem(text)
                item.setFlags(flags)
                self.table.setItem(row,column,item)
            if choice.issue is not None:
                detail=tooltip_text(_take_details(choice))
                for column in range(self.table.columnCount()):
                    self.table.item(row,column).setToolTip(detail)
        self.details=QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setFixedHeight(85)
        self.details.setAccessibleName('所选片段详情')
        layout.addWidget(self.details)
        self.table.currentCellChanged.connect(self.update_details)
        if choices:
            first_problem=next((row for row,choice in enumerate(choices) if choice.issue is not None),0)
            self.table.setCurrentCell(first_problem,2)
        buttons=QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Cancel).setText('取消')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        accept=buttons.button(QDialogButtonBox.Ok)
        accept.setText('确定')
        accept.setEnabled(bool(self.selected_paths()))
        self.table.itemChanged.connect(lambda _item: accept.setEnabled(bool(self.selected_paths())))

    def update_details(self, row, *_):
        if row<0:
            self.details.clear()
            return
        self.details.setPlainText(_take_details(self.choices[row]))

    def selected_paths(self):
        return {path for row,path in enumerate(self.paths)
                if self.table.item(row,0).checkState()==Qt.Checked}
