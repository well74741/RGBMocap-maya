"""Shared options for exporting facial expression tracks beside motion files."""
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QWidget


class FaceExportControls(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.checkbox = QCheckBox('导出面部表情')
        self.checkbox.setToolTip('将源人物的 ARKit 风格表情数据保存到动作文件所在的文件夹。')
        layout.addWidget(self.checkbox)
        self.format = QComboBox()
        self.format.addItem('RGB MoCap 面部表情 (.txt)', 'txt')
        self.format.addItem('Unreal Live Link Face (.csv)', 'livelink_csv')
        self.format.setAccessibleName('面部表情导出格式')
        self.format.setToolTip('TXT 包含跟踪状态和源时间信息。Unreal CSV 可作为关卡序列（Level Sequence）导入。')
        self.format.hide()
        self.checkbox.toggled.connect(self.format.setVisible)
        layout.addWidget(self.format, 1)
        self.smooth = QCheckBox('平滑面部表情')
        self.smooth.setChecked(True)
        self.smooth.setToolTip('分别对各通道应用 One Euro 滤波，减少表情抖动。取消勾选将导出未经平滑的数值。已保存的中性表情校准仍会应用。')
        self.smooth.hide()
        self.checkbox.toggled.connect(self.smooth.setVisible)
        layout.addWidget(self.smooth)
        layout.addStretch(1)

    def options(self):
        return dict(export_face=self.checkbox.isChecked(), face_format=self.format.currentData(),
                    smooth_face=self.smooth.isChecked())

    def controls(self):
        # Remembered by the export windows under the same names as options().
        return dict(export_face=self.checkbox, face_format=self.format, smooth_face=self.smooth)
