"""Export choices for an already baked character."""
from PySide6.QtWidgets import QDialog,QVBoxLayout,QFormLayout,QComboBox,QCheckBox,QLabel,QDialogButtonBox

from .face_export_ui import FaceExportControls
from .local_choices import apply_choices, control_values, remember, restore

CHOICES = 'character_export'


class CharacterExportDialog(QDialog):
    def __init__(self,kind,parent=None):
        super().__init__(parent)
        self.setWindowTitle('导出角色')
        self.setMinimumWidth(max(440,self.fontMetrics().horizontalAdvance('M')*32))
        layout=QVBoxLayout(self);form=QFormLayout();layout.addLayout(form)
        self.format=QComboBox();self.format.addItem('FBX (.fbx)','fbx')
        if kind=='pmx':self.format.addItem('VMD (.vmd)','vmd')
        form.addRow('格式',self.format)
        self.position_label = QLabel('位置')
        self.vmd_placement = QComboBox()
        self.vmd_placement.addItem('保留原始位置', 'original')
        self.vmd_placement.addItem('移至原点', 'origin')
        self.vmd_placement.addItem('原地运动', 'in-place')
        self.position_label.setBuddy(self.vmd_placement)
        self.vmd_placement.setToolTip('“移至原点”将首帧居中并保留移动轨迹；“原地运动”移除根骨骼的水平位移。两者均保留高度和旋转。')
        form.addRow(self.position_label, self.vmd_placement)
        self.root_motion_label = QLabel('承载根运动的骨骼')
        self.vmd_root_bone = QComboBox()
        self.vmd_root_bone.addItem('当前根骨骼', 'root')
        self.vmd_root_bone.addItem('中心骨骼 (センター)', 'center')
        self.root_motion_label.setBuddy(self.vmd_root_bone)
        self.vmd_root_bone.setToolTip(
            '“中心骨骼”将根运动的平移和旋转应用到 センター，以便在 MMD 中使用总根骨骼摆放角色。'
            'PMX 模型必须有兼容的中心骨骼层级。'
        )
        form.addRow(self.root_motion_label, self.vmd_root_bone)
        self.mesh=QCheckBox('包含角色网格');self.mesh.setChecked(True)
        self.mesh.setToolTip('勾选时保存角色网格和骨骼动画；取消勾选时只保存骨骼和动画。')
        layout.addWidget(self.mesh)
        self.face_export = FaceExportControls()
        layout.addWidget(self.face_export)
        self.note=QLabel();self.note.setWordWrap(True);layout.addWidget(self.note)
        buttons=QDialogButtonBox(QDialogButtonBox.Save|QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText('保存')
        buttons.button(QDialogButtonBox.Cancel).setText('取消')
        buttons.accepted.connect(self.accept);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        self.defaults_button = buttons.addButton('恢复默认设置', QDialogButtonBox.ResetRole)
        self.defaults_button.clicked.connect(self.reset_defaults)
        self.initial_choices = control_values(self.remembered_controls())
        self.kept_choices=restore(self.remembered_controls(),CHOICES)
        self.format.currentIndexChanged.connect(self.update_format);self.update_format()

    def accept(self):
        try:remember(self.remembered_controls(),CHOICES,self.kept_choices)
        except (OSError,ValueError) as error:
            log=getattr(self.parent(),'log',None)
            if log is not None:log.append('无法保存导出选项：'+str(error))
        super().accept()

    def reset_defaults(self):
        apply_choices(self.remembered_controls(), self.initial_choices)
        self.kept_choices.clear()

    def remembered_controls(self):
        return dict(format=self.format, include_mesh=self.mesh, vmd_placement=self.vmd_placement,
                    vmd_root_bone=self.vmd_root_bone, **self.face_export.controls())

    def update_format(self):
        vmd=self.format.currentData()=='vmd';self.mesh.setVisible(not vmd)
        self.position_label.setVisible(vmd)
        self.vmd_placement.setVisible(vmd)
        self.root_motion_label.setVisible(vmd)
        self.vmd_root_bone.setVisible(vmd)
        self.note.setText('仅导出动作，以 30 fps 采样，供同一个 PMX 模型使用。保存身体和手指动画，不生成面部动画或物理效果。' if vmd else '保存重定向后的动作。每个片段保存为单独的文件。')
        self.layout().activate()
        self.fit_note()
        self.adjustSize()

    def fit_note(self):
        self.note.setMinimumHeight(self.note.heightForWidth(max(1,self.note.width())))

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.fit_note()

    def options(self):
        fmt = self.format.currentData()
        options = dict(format=fmt, include_mesh=fmt=='fbx' and self.mesh.isChecked(), **self.face_export.options())
        if fmt == 'vmd':
            options['vmd_placement'] = self.vmd_placement.currentData()
            options['vmd_root_bone'] = self.vmd_root_bone.currentData()
        return options
