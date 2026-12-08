# -*- coding: utf-8 -*-
"""Dockable Qt front end. Maya work remains in the existing importer and FK/IK engine."""
from __future__ import division, unicode_literals

import os
from functools import partial

from maya import cmds
from maya.app.general.mayaMixin import MayaQWidgetDockableMixin

try:
    from PySide2 import QtCore, QtGui, QtWidgets
except ImportError:
    from PySide6 import QtCore, QtGui, QtWidgets

NAME = 'rgbMocapConnect'
DOCK = NAME + 'WorkspaceControl'
TITLE = 'RGBMoCap · Maya Connect'
MODES = (
    ('insert', '插入', '将当前层这些通道的起始帧及之后的旧键向后移动一个片段长度。'),
    ('overwrite', '覆盖', '替换当前层这些通道在目标帧段内的旧键，保留范围外的旧键。'),
    ('replace', '全部替换', '删除当前层这些通道的全部旧键，包括片段之外，再写入新动作。'),
)
STYLE = """
QWidget { color: #e7edf7; font-size: 14px; }
QWidget#rgbMocapConnect, QScrollArea, QWidget#connectBody { background: #151c28; border: 0; }
QFrame[section="true"] { background: #202b3c; border: 1px solid #3b4a61; border-radius: 8px; }
QLabel#connectTitle { font-size: 22px; font-weight: bold; color: #f5f8fe; }
QLabel[heading="true"] { font-size: 16px; font-weight: bold; color: #f5f8fe; }
QLabel[muted="true"] { color: #b3c0d4; }
QLabel#connectStatus, QLabel#connectRange { color: #a9cfff; }
QLabel#connectNotice { color: #c0cfe2; }
QPushButton, QToolButton { border: 1px solid #4b5d77; background: #303f56; border-radius: 5px; padding: 6px 9px; }
QPushButton:hover, QToolButton:hover { background: #3c506d; border-color: #81afea; }
QPushButton:focus, QToolButton:focus, QComboBox:focus, QLineEdit:focus, QDoubleSpinBox:focus { border-color: #8dbbfa; }
QPushButton:disabled, QToolButton:disabled { color: #8f9bb0; background: #273448; border-color: #3e4c62; }
QPushButton#connectApply { background: #3568ad; color: white; padding: 9px; font-weight: bold; }
QPushButton#connectApply:hover { background: #417ac8; }
QPushButton#connectApply:disabled { color: #a1aec2; background: #303e55; }
QComboBox, QLineEdit, QDoubleSpinBox, QListWidget, QPlainTextEdit { background: #182333; border: 1px solid #4b5d77; border-radius: 5px; padding: 4px 6px; }
QComboBox QAbstractItemView { background: #202b3c; color: #e7edf7; selection-background-color: #3568ad; }
QListWidget::item { min-height: 29px; padding: 2px 4px; }
QListWidget::item:selected { background: #3568ad; color: #ffffff; }
QCheckBox { spacing: 7px; }
"""


def _put(widget, setter, value):
    previous = widget.blockSignals(True)
    try:
        setter(value)
    finally:
        widget.blockSignals(previous)


def _label(text='', muted=False):
    label = QtWidgets.QLabel(text)
    label.setTextFormat(QtCore.Qt.PlainText)
    label.setWordWrap(True)
    if muted:
        label.setProperty('muted', True)
    return label


def _button(text, callback):
    button = QtWidgets.QPushButton(text)
    button.clicked.connect(lambda _checked=False: callback())
    return button


def _card(title):
    frame = QtWidgets.QFrame()
    frame.setProperty('section', True)
    layout = QtWidgets.QVBoxLayout(frame)
    layout.setContentsMargins(11, 9, 11, 10)
    layout.setSpacing(6)
    label = _label(title)
    label.setProperty('heading', True)
    layout.addWidget(label)
    return frame, layout


class FrameField(QtWidgets.QDoubleSpinBox):
    def textFromValue(self, value):
        # Display precise fractional frames without padding whole frames.
        text = super(FrameField, self).textFromValue(value)
        point = self.locale().decimalPoint()
        return text.rstrip('0').rstrip(point) if point in text else text


def _spin(name, value=0):
    spin = FrameField()
    spin.setAccessibleName(name)
    # Retain fractional Maya frames after imports with a different frame rate.
    spin.setDecimals(6)
    spin.setRange(-100000000.0, 100000000.0)
    spin.setKeyboardTracking(False)
    spin.setSingleStep(1)
    spin.setValue(value)
    return spin


class ConnectPanel(MayaQWidgetDockableMixin, QtWidgets.QWidget):
    def __init__(self, api):
        super(ConnectPanel, self).__init__()
        self.setObjectName(NAME)
        self.setWindowTitle(TITLE)
        self.setMinimumWidth(350)
        self.setStyleSheet(STYLE)
        font = self.font()
        families = QtGui.QFontDatabase().families()
        for family in ('Microsoft YaHei UI', 'Microsoft YaHei', 'Noto Sans CJK SC'):
            if family in families:
                font.setFamily(family)
                break
        self.setFont(font)
        self.api = api
        self.text = api['_text']
        self.engine = api['_retarget_engine']()
        self.queue = None
        self.receiver = None
        self.alive = True
        self.busy = False
        self.callbacks = []
        self.targets = []
        self.jobs = []
        self.report = None
        self.source = None
        self.source_sampler = None
        self.target_sampler = None
        self.preview_frame = None
        self.preview_adapters = api['_load_sibling']('scene_preview')
        self.preview_clock = QtCore.QElapsedTimer()
        self.preview_timer = QtCore.QTimer(self)
        self.preview_timer.setInterval(40)
        self.preview_timer.timeout.connect(self.tick_preview)
        self.profiles = getattr(cmds, '_rgbmocap_target_profiles', None)
        if self.profiles is None:
            self.profiles = {}
            cmds._rgbmocap_target_profiles = self.profiles
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.poll)
        load = api['_load_sibling']
        self._build(load('clip_range')['ClipRangeBar'], load('rig_preview')['RigPreview'])
        self.refresh_targets()
        self.update_duration()

    def _build(self, clip_class, rig_class):
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(7)
        title = _label(TITLE)
        title.setObjectName('connectTitle')
        outer.addWidget(title)
        self.receive_status = _label('正在启动本机接收器…')
        self.receive_status.setObjectName('connectStatus')
        outer.addWidget(self.receive_status)

        scroll = self.scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        body = QtWidgets.QWidget()
        body.setObjectName('connectBody')
        content = QtWidgets.QVBoxLayout(body)
        content.setContentsMargins(0, 0, 1, 0)
        content.setSpacing(7)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        card, box = _card('01  接收动作')
        self.inbox = QtWidgets.QListWidget()
        self.inbox.setAccessibleName('收到的动作')
        self.inbox.setFixedHeight(76)
        self.empty_inbox = _label('等待 RGBMoCap 发送动作。收到后由你手动导入。', True)
        self.receive_button = _button('导入所选动作', self.receive_selected)
        self.inbox.currentRowChanged.connect(self.refresh_buttons)
        box.addWidget(self.empty_inbox)
        box.addWidget(self.inbox)
        box.addWidget(self.receive_button)
        self.loaded_source = _label('尚未导入源动作。', True)
        box.addWidget(self.loaded_source)
        self.inbox.hide()
        content.addWidget(card)

        card, box = _card('02  选择角色并裁剪')
        self.target = QtWidgets.QComboBox()
        self.target.setAccessibleName('目标绑定角色')
        self.target.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.target.setMinimumContentsLength(13)
        self.target.currentIndexChanged.connect(self.refresh_target_status)
        box.addWidget(self.target)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(_button('使用选中角色', self.use_selection), 1)
        row.addWidget(_button('刷新', self.refresh_targets))
        self.focus_button = _button('在 Maya 聚焦', self.focus_target)
        self.focus_button.setToolTip('仅在 Maya 默认透视图里聚焦实际角色，不改变镜头相机。')
        row.addWidget(self.focus_button)
        box.addLayout(row)
        self.target_status = _label('', True)
        box.addWidget(self.target_status)
        self.preview_block = QtWidgets.QWidget()
        preview_layout = QtWidgets.QVBoxLayout(self.preview_block)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.setSpacing(5)
        pair = QtWidgets.QHBoxLayout()
        self.source_view = rig_class()
        self.target_view = rig_class(accent='#f4bc7e')
        self.source_view.setEmptyText('导入源动作')
        self.target_view.setEmptyText('选择 AS 角色')
        for view, title in ((self.source_view, '源动作人偶'), (self.target_view, '目标当前姿态')):
            column = QtWidgets.QVBoxLayout()
            column.addWidget(_label(title, True))
            view.setAccessibleName(title)
            column.addWidget(view)
            pair.addLayout(column, 1)
        self.target_view.setToolTip('这是目标在 Maya 当前帧的骨架参照，不是未烘焙动作的试算。')
        preview_layout.addLayout(pair)
        transport = QtWidgets.QHBoxLayout()
        self.play_button = _button('播放片段', self.toggle_preview)
        self.preview_timestamp = _label('未载入动作', True)
        transport.addWidget(self.play_button)
        transport.addWidget(self.preview_timestamp, 1)
        preview_layout.addLayout(transport)
        self.clip = clip_class()
        self.clip.rangeEdited.connect(self.edit_trim)
        self.clip.seekRequested.connect(self.seek)
        preview_layout.addWidget(self.clip)
        box.addWidget(self.preview_block)
        grid = QtWidgets.QGridLayout()
        self.first = _spin('源动作首帧')
        self.last = _spin('源动作尾帧')
        self.range_actions = []
        for i, (name, field) in enumerate((('首帧', self.first), ('尾帧', self.last))):
            label = _label(name)
            label.setBuddy(field)
            here = _button('用预览帧', partial(self.trim_at_current, field))
            here.setAccessibleName('用预览帧设置' + name)
            grid.addWidget(label, i, 0)
            grid.addWidget(field, i, 1)
            grid.addWidget(here, i, 2)
            field.valueChanged.connect(partial(self.field_changed, field))
            self.range_actions.extend((field, here))
        grid.setColumnStretch(1, 1)
        box.addLayout(grid)
        self.range_label = _label('导入动作后即可拖动首尾。')
        self.range_label.setObjectName('connectRange')
        box.addWidget(self.range_label)
        row = QtWidgets.QHBoxLayout()
        reset = _button('恢复全段', self.reset_trim)
        preview = _button('在 Maya 预览', self.preview_trim)
        preview.setToolTip('显式定位 Maya 时间轴，并将播放范围设为裁剪区间。面板播放不会改 Maya 时间轴。')
        self.range_actions.extend((reset, preview))
        row.addWidget(reset)
        row.addWidget(preview)
        row.addStretch()
        box.addLayout(row)
        content.addWidget(card)

        advanced = QtWidgets.QToolButton()
        advanced.setText('高级选项：本地 FBX、校准、工具架')
        advanced.setCheckable(True)
        advanced.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        advanced.setArrowType(QtCore.Qt.RightArrow)
        content.addWidget(advanced)
        advanced_body, box = _card('本地导入与维护')
        path_row = QtWidgets.QHBoxLayout()
        self.fbx_path = QtWidgets.QLineEdit()
        self.fbx_path.setPlaceholderText('选择或粘贴本地 FBX 路径')
        self.fbx_path.setAccessibleName('本地 FBX 路径')
        self.fbx_path.textChanged.connect(self.refresh_buttons)
        path_row.addWidget(self.fbx_path, 1)
        path_row.addWidget(_button('浏览…', self.browse))
        box.addLayout(path_row)
        self.reference = QtWidgets.QCheckBox('本地 FBX 含前置 T 姿势参考帧')
        self.reference.toggled.connect(self.analyze_source)
        box.addWidget(self.reference)
        self.local_button = _button('导入本地 FBX', self.import_local)
        box.addWidget(self.local_button)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(_button('重算归零基准', partial(self.record_target, 'zero')), 1)
        row.addWidget(_button('使用当前姿势（备用）', partial(self.record_target, 'current')), 1)
        box.addLayout(row)
        box.addWidget(_button('添加／更新工具架快捷入口', self.install_shelf))
        self.details = QtWidgets.QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(98)
        self.details.setAccessibleName('操作详情')
        box.addWidget(self.details)
        content.addWidget(advanced_body)
        advanced_body.hide()
        advanced.toggled.connect(advanced_body.setVisible)
        advanced.toggled.connect(lambda checked: advanced.setArrowType(QtCore.Qt.DownArrow if checked else QtCore.Qt.RightArrow))
        self.advanced = advanced
        content.addStretch()

        # Fixed footer: editing context is never scrolled away with the source list.
        card, box = _card('03  写入动画')
        self.destination = _label('目标：未选择   |   层：未读取')
        box.addWidget(self.destination)
        row = QtWidgets.QHBoxLayout()
        self.start = _spin('目标起始帧', cmds.currentTime(q=True))
        self.start.valueChanged.connect(self.update_duration)
        self.mode = QtWidgets.QComboBox()
        self.mode.setAccessibleName('写入方式')
        for _, label, _ in MODES:
            self.mode.addItem(label)
        self.mode.setCurrentIndex(1)
        self.mode.currentIndexChanged.connect(self.update_mode)
        row.addWidget(_label('起始帧'))
        row.addWidget(self.start, 1)
        row.addWidget(_label('方式'))
        row.addWidget(self.mode, 1)
        box.addLayout(row)
        self.mode_hint = _label('', True)
        box.addWidget(self.mode_hint)
        self.root_motion = QtWidgets.QCheckBox('转移根位移（RootX_M）')
        self.root_motion.setChecked(True)
        box.addWidget(self.root_motion)
        self.apply_button = _button('应用到当前动画层…', self.perform_bake)
        self.apply_button.setObjectName('connectApply')
        box.addWidget(self.apply_button)
        self.notice = _label('等待导入源动作。')
        self.notice.setWordWrap(False)
        self.notice.setMinimumWidth(0)
        self.notice.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
        self.notice.setObjectName('connectNotice')
        box.addWidget(self.notice)
        outer.addWidget(card)
        self.update_mode()

    def start_receiving(self):
        try:
            self.queue = self.api['_load_sibling']('connect_queue')
            self.receiver = self.queue['Receiver']('Maya ' + self.text(cmds.about(version=True)) + ' · PID ' + str(os.getpid()),
                                                   scene=cmds.file(q=True, sceneName=True) or '未保存场景')
        except Exception as exc:
            self.receive_status.setText('本机接收不可用；仍可导入本地 FBX。')
            self.output(self.text(exc))
        for event, callback in (('NewSceneOpened', self.scene_changed), ('SceneOpened', self.scene_changed),
                                ('timeChanged', self.update_playhead)):
            self.callbacks.append(cmds.scriptJob(event=[event, callback], protected=True))
        self.callbacks.append(cmds.scriptJob(uiDeleted=[DOCK, self.cleanup], runOnce=True))
        self.timer.start()
        self.poll()

    def output(self, message, summary=None):
        message = self.text(message)
        self.details.setPlainText(message)
        first = summary or message.split('\n', 1)[0]
        width = max(140, self.notice.width())
        self.notice.setText(self.notice.fontMetrics().elidedText(first, QtCore.Qt.ElideRight, width))
        self.notice.setToolTip(message)

    def scene_changed(self, *_args):
        if not self.alive:
            return
        self.profiles.clear()
        self.report = None
        self.source = None
        _put(self.reference, self.reference.setChecked, False)
        self.clear_trim()
        self.refresh_targets(keep=False)
        self.output('场景已切换，请导入源动作并选择角色。')

    def poll(self):
        if not self.alive or self.busy:
            return
        self.update_destination()
        self.update_playhead()  # Refresh a target that was posed at the same Maya frame.
        if self.receiver is None:
            return
        try:
            self.receiver.heartbeat(scene=cmds.file(q=True, sceneName=True) or '未保存场景')
            jobs = self.queue['pending'](self.receiver.id)
            if [(job['id'], job['label']) for job in self.jobs] != [(job['id'], job['label']) for job in jobs]:
                item = self.inbox.currentItem()
                selected = item.data(QtCore.Qt.UserRole) if item else None
                self.jobs = jobs
                self.inbox.clear()
                for job in jobs:
                    item = QtWidgets.QListWidgetItem(self.text(job['label']) + ' · ' + job['id'][:8])
                    item.setData(QtCore.Qt.UserRole, job['id'])
                    self.inbox.addItem(item)
                    if selected == job['id']:
                        self.inbox.setCurrentItem(item)
                if self.inbox.currentRow() < 0 and len(jobs) == 1:
                    self.inbox.setCurrentRow(0)
            count = len(jobs)
            self.inbox.setVisible(bool(count))
            self.receive_button.setVisible(bool(count))
            self.empty_inbox.setVisible(not count and self.report is None)
            self.receive_status.setText('本机已连接  ·  ' + self.receiver.id[:8] + ('  |  %d 个待导入' % count if count else '  |  等待发送'))
        except Exception as exc:
            self.receive_status.setText('接收器异常：' + self.text(exc))
        self.refresh_buttons()

    def active_target(self):
        index = self.target.currentIndex() - 1
        if not 0 <= index < len(self.targets):
            raise ValueError('请先选择目标绑定角色。')
        row = self.targets[index]
        self.engine['_unchanged']({row['anchor']: row['uuid']})
        return row

    def refresh_targets(self, keep=True):
        selected = None
        if keep:
            try:
                selected = self.active_target()['key']
            except ValueError:
                pass
        self.targets = self.engine['target_candidates']()
        blocked = self.target.blockSignals(True)
        try:
            self.target.clear()
            self.target.addItem('选择目标角色' if self.targets else '未检测到标准 AS 角色')
            for i, row in enumerate(self.targets):
                self.target.addItem(row['label'])
                self.target.setItemData(i+1, row['label'], QtCore.Qt.ToolTipRole)
                if row['key'] == selected:
                    self.target.setCurrentIndex(i+1)
            if len(self.targets) == 1:
                self.target.setCurrentIndex(1)
        finally:
            self.target.blockSignals(blocked)
        self.refresh_target_status()

    def use_selection(self):
        try:
            self.refresh_targets()
            row = self.engine['candidate_for_selection'](cmds.ls(selection=True, long=True) or [], self.targets)
            self.target.setCurrentIndex(self.targets.index(row) + 1)
        except Exception as exc:
            self.output('无法选择目标：' + self.text(exc))

    def profile_description(self, profile):
        origin = '归零参考（只读）' if profile['reference'] == 'zero' else '当前姿势 · 第 {0:g} 帧'.format(profile['calibration_frame'])
        return '{0}-pose · {1}（上臂下垂：左 {2:.0f}° / 右 {3:.0f}°）'.format(
            profile['pose_kind'], origin, *profile['arm_drops'])

    def refresh_target_status(self, *_args):
        try:
            row = self.active_target()
            profile = self.profiles.get(row['key'])
            message = '首次应用自动读取 A/T 归零基准，不会移动控制器。'
            if profile and profile.get('reference'):
                self.engine['_unchanged'](profile['guid'])
                message = self.profile_description(profile)
        except Exception as exc:
            message = self.text(exc)
        self.target_status.setText(message)
        self.refresh_target_preview()
        self.update_destination()

    def refresh_target_preview(self):
        self.target_sampler = None
        self.target_view.setPose({})
        self.target_view.setEmptyText('选择 AS 角色')
        try:
            row = self.active_target()
        except Exception:
            return
        try:
            self.target_sampler = self.preview_adapters['TargetPreview'](row, self.engine)
            self.target_view.setToolTip(self.target_sampler.label + '；不是未烘焙动作的试算。')
            self.update_playhead()
        except Exception as exc:
            self.target_view.setEmptyText('未能读取目标姿态')
            self.target_view.setToolTip(self.text(exc))

    def focus_target(self):
        try:
            if self.target_sampler is None:
                raise ValueError('请先选择能预览的目标角色。')
            self.target_sampler.focus_in_maya()
        except Exception as exc:
            self.output('无法聚焦角色：' + self.text(exc))

    def update_destination(self):
        index = self.target.currentIndex() - 1
        target = self.targets[index]['label'] if 0 <= index < len(self.targets) else '未选择'
        try:
            layers = self.engine['_helper']('layer_edit')
            layer = layers['layer_label'](layers['current_layer']())
            self.layer_available = True
        except Exception as exc:
            layer = '请选择一个动画层'
            self.layer_available = False
            self.destination.setToolTip(self.text(exc))
        dag_label = target.rsplit('·', 1)[-1].strip().rsplit('|', 1)[-1]
        if self.layer_available:
            self.destination.setToolTip('完整目标：' + target + '\n当前动画层：' + layer)
        self.destination.setText('目标：' + dag_label + '   |   层：' + layer)
        self.refresh_buttons()

    def target_profile(self, row, recalibrate=False, reference='zero'):
        profile = self.profiles.get(row['key'])
        if recalibrate or not profile or not profile.get('reference'):
            try:
                profile = self.engine['target_pose']([row['anchor']], reference=reference)
            except ValueError as exc:
                if reference == 'zero':
                    self.advanced.setChecked(True)
                    raise ValueError('不能安全推算归零姿态。回到站立 A/T-pose 后点「使用当前姿势（备用）」。\n' + self.text(exc))
                raise
            self.profiles[row['key']] = profile
            self.refresh_target_status()
        else:
            self.engine['_unchanged'](profile['guid'])
        return profile

    def record_target(self, reference):
        try:
            profile = self.target_profile(self.active_target(), recalibrate=True, reference=reference)
            self.output('已校准：' + self.profile_description(profile) + '。未改动控制器。')
        except Exception as exc:
            self.output('未能校准目标（已有校准不变）：' + self.text(exc))

    def browse(self):
        name, _ = QtWidgets.QFileDialog.getOpenFileName(self, '选择源动作 FBX', '', 'FBX (*.fbx)')
        if name:
            self.fbx_path.setText(name)

    def install_shelf(self):
        try:
            self.api['install_shelf']()
        except Exception as exc:
            self.output('工具架设置失败：' + self.text(exc))

    def import_local(self):
        if self.busy:
            return
        self.import_motion(self.fbx_path.text(), self.reference.isChecked())

    def import_motion(self, path, known_reference, label=None):
        self.busy = True
        self.refresh_buttons()
        self.report = None
        self.source = None
        _put(self.reference, self.reference.setChecked, bool(known_reference))
        self.clear_trim()
        try:
            self.report = self.api['import_fbx'](path)
            self.loaded_source.setText('已导入：' + self.text(label or os.path.basename(self.report['path'])))
            self.loaded_source.setToolTip(self.report['path'])
            self.empty_inbox.hide()
            self.output(self.api['_source_text'](self.report), '已导入源 FBX，尚未写入角色。')
            if known_reference:
                self.analyze_source()
        except Exception as exc:
            self.output('导入失败：' + self.text(exc))
        finally:
            self.busy = False
            self.update_playhead()
            self.refresh_buttons()
        return self.report is not None

    def receive_selected(self):
        if self.busy or self.receiver is None:
            return
        item = self.inbox.currentItem()
        if not item:
            self.output('请先选择要导入的动作。')
            return
        ident = item.data(QtCore.Qt.UserRole)
        try:
            jobs = self.queue['pending'](self.receiver.id)
            job = next((row for row in jobs if row['id'] == ident), None)
            if job is None:
                raise ValueError('此动作已不在当前接收队列。')
            if self.import_motion(job['fbx_path'], True, job['label']):
                self.queue['acknowledge'](self.receiver.id, ident)
                self.poll()
        except Exception as exc:
            self.output('接收失败：' + self.text(exc))

    def clear_trim(self):
        self.stop_preview()
        self.preview_frame = None
        self.source_sampler = None
        self.source_view.setPose({})
        self.source_view.setEmptyText('导入源动作')
        self.preview_timestamp.setText('未载入动作')
        self.clip.clear()
        for field in (self.first, self.last):
            blocked = field.blockSignals(True)
            field.setRange(0., 0.)
            field.blockSignals(blocked)
        if self.report is None:
            self.loaded_source.setText('尚未导入源动作。')
            self.loaded_source.setToolTip('')
        self.update_duration()

    def analyze_source(self, *_args):
        self.source = None
        if self.report is None or not self.reference.isChecked():
            self.clear_trim()
            return
        try:
            self.source = self.engine['rgbmocap_source_pose'](self.report)
            first, last = self.source['frames']
            self.clip.setRange(first, last)
            for field in (self.first, self.last):
                blocked = field.blockSignals(True)
                field.setRange(first, last)
                field.blockSignals(blocked)
            self.set_trim(first, last)
            self.output(self.api['_source_text'](self.report) + '\n参考帧已识别，拖动蓝色手柄设置动作首尾。',
                        '源动作已就绪，尚未写入角色。')
        except Exception as exc:
            self.source = None
            self.clear_trim()
            self.output('参考帧检查失败：' + self.text(exc))
            return
        try:
            self.source_sampler = self.preview_adapters['SourcePreview'](self.source, self.engine)
            self.set_preview_frame(first)
            self.update_playhead()
            self.scroll.ensureWidgetVisible(self.preview_block, 4, 4)
        except Exception as exc:
            self.source_view.setEmptyText('人偶预览不可用')
            self.output('人偶预览初始化失败：' + self.text(exc))
        self.refresh_buttons()

    def field_changed(self, field, value):
        if not self.source:
            return
        if field is self.first:
            self.edit_trim(min(value, self.last.value()), self.last.value())
        else:
            self.edit_trim(self.first.value(), max(value, self.first.value()))

    def set_trim(self, first, last):
        if not self.source:
            return
        lo, hi = self.source['frames']
        first = min(hi, max(lo, first))
        last = min(hi, max(first, last))
        _put(self.first, self.first.setValue, first)
        _put(self.last, self.last.setValue, last)
        self.clip.setSelection(self.first.value(), self.last.value())
        self.update_duration()

    def edit_trim(self, first, last):
        if self.source is None or self.busy:
            return
        old_first = self.first.value()
        self.set_trim(first, last)
        self.seek(first if abs(first - old_first) > 1e-5 else last)

    def trim_at_current(self, field):
        if self.preview_frame is not None:
            self.field_changed(field, self.preview_frame)

    def reset_trim(self):
        if self.source:
            self.stop_preview()
            self.set_trim(*self.source['frames'])

    def update_playhead(self):
        # Maya playback/pose changes update the target reference only. The
        # panel's source cursor is deliberately independent of the scene.
        if not self.alive or self.busy or self.target_sampler is None:
            return
        try:
            self.target_view.setPose(self.target_sampler.pose())
        except Exception as exc:
            self.target_view.setPose({})
            self.target_view.setEmptyText('请刷新目标角色')
            self.target_view.setToolTip(self.text(exc))

    def set_preview_frame(self, frame):
        if self.source is None or self.source_sampler is None:
            return False
        first, last = self.source['frames']
        frame = min(last, max(first, frame))
        try:
            self.source_view.setPose(self.source_sampler.pose(frame))
            self.preview_frame = frame
            self.clip.setPlayhead(frame)
            self.preview_timestamp.setText('源帧 {0:.3f}  ·  {1:.2f} 秒'.format(frame, (frame-first)/self.source['fps']))
            return True
        except Exception as exc:
            self.stop_preview()
            self.preview_frame = None
            self.source_view.setPose({})
            self.source_view.setEmptyText('无法预览该帧')
            self.clip.setPlayhead(None)
            self.preview_timestamp.setText('预览不可用')
            self.output('预览读取失败：' + self.text(exc))
            return False

    def seek(self, frame):
        if self.alive and not self.busy:
            self.stop_preview()
            self.set_preview_frame(frame)

    def toggle_preview(self):
        if self.preview_timer.isActive():
            self.stop_preview()
            return
        if self.busy or self.source_sampler is None:
            return
        first, last = self.first.value(), self.last.value()
        position = self.preview_frame
        if position is None or not first <= position < last:
            position = first
        if not self.set_preview_frame(position) or position >= last:
            return
        self.preview_origin = position
        self.preview_clock.start()
        self.preview_timer.start()
        self.play_button.setText('暂停预览')

    def tick_preview(self):
        if not self.alive or not self.isVisible() or self.busy or self.source is None:
            self.stop_preview()
            return
        last = self.last.value()
        position = self.preview_origin + self.preview_clock.elapsed()/1000.0 * self.source['fps']
        if not self.set_preview_frame(min(last, position)) or position >= last:
            self.stop_preview()

    def stop_preview(self):
        self.preview_timer.stop()
        self.play_button.setText('播放片段')

    def require_source(self):
        if self.source is None:
            raise ValueError('请先导入带前置 T 姿势的源动作。')
        return self.engine['trimmed_source'](self.source, self.first.value(), self.last.value())

    def preview_trim(self):
        try:
            first, last = self.require_source()['frames']
            cmds.playbackOptions(minTime=first, maxTime=last)
            cmds.currentTime(first, edit=True)
            self.seek(first)
        except Exception as exc:
            self.output('无法设置预览范围：' + self.text(exc))

    def update_duration(self, *_args):
        if self.source:
            first, last, start = self.first.value(), self.last.value(), self.start.value()
            delta = last-first
            self.range_label.setText('保留 {0:g}–{1:g} 帧  ·  {2:.3f} 秒\n写入 {3:g}–{4:g} 帧，不变速'.format(
                first, last, delta/self.source['fps'], start, start+delta))
        else:
            self.range_label.setText('导入动作后，拖动蓝色片段两端裁剪。')
        self.refresh_buttons()

    def update_mode(self, *_args):
        self.mode_hint.setText(MODES[self.mode.currentIndex()][2])

    def refresh_buttons(self, *_args):
        self.receive_button.setEnabled(not self.busy and self.inbox.currentItem() is not None)
        self.local_button.setEnabled(not self.busy and bool(self.fbx_path.text().strip()))
        ready = self.source is not None and not self.busy
        self.play_button.setEnabled(ready and self.source_sampler is not None)
        self.focus_button.setEnabled(not self.busy and self.target_sampler is not None)
        for widget in self.range_actions:
            widget.setEnabled(ready)
        self.clip.setEnabled(ready)
        self.apply_button.setEnabled(ready and self.target.currentIndex() > 0 and getattr(self, 'layer_available', False))

    def confirm_write(self, message, destructive):
        dialog = QtWidgets.QMessageBox(self)
        dialog.setWindowTitle('确认写入当前动画层')
        dialog.setIcon(QtWidgets.QMessageBox.Warning if destructive else QtWidgets.QMessageBox.Question)
        dialog.setTextFormat(QtCore.Qt.PlainText)
        dialog.setText(message)
        apply_label = '确认替换关键帧' if destructive else '应用到当前层'
        apply_button = dialog.addButton(apply_label, QtWidgets.QMessageBox.AcceptRole)
        cancel_button = dialog.addButton('取消', QtWidgets.QMessageBox.RejectRole)
        dialog.setDefaultButton(cancel_button)
        dialog.setEscapeButton(cancel_button)
        try:
            (getattr(dialog, 'exec', None) or dialog.exec_)()
            return dialog.clickedButton() == apply_button
        finally:
            dialog.deleteLater()

    def perform_bake(self):
        if self.busy:
            return
        self.stop_preview()
        try:
            row = self.active_target()
            source = self.require_source()
            profile = self.target_profile(row)
            start = self.start.value()
            mode, label, impact = MODES[self.mode.currentIndex()]
            plan = self.engine['describe_application'](source, profile, start, mode)
            first, last = source['frames']
            message = ('角色：{0}\n校准：{1}\n绑定模式：{2}\n源动作：{3:g}–{4:g} 帧\n目标范围：{5:g}–{6:g} 帧\n'
                       '当前动画层：{7}\n写入：{8}\n\n{9}\n可撤销；不会保存场景。').format(
                row['label'], self.profile_description(profile), plan['modes'], first, last, start, start+last-first,
                plan['layer_label'], label, impact)
            if not self.confirm_write(message, mode == 'replace'):
                return
            self.busy = True
            self.refresh_buttons()
            self.notice.setText('正在写入关键帧…')
            self.notice.repaint()
            result = self.engine['bake'](source, profile, start, self.root_motion.isChecked(), edit_mode=mode, target_layer=plan['layer'])
            self.output('已{0}到 '.format(label) + '{layer_label}：{controls} 个控制器，{start:g}–{end:g} 帧。可撤销。'.format(**result) +
                        ('\n部分轴被锁定，仅写入可用轴。' if result['partial'] else ''))
        except Exception as exc:
            self.output('重定向失败：' + self.text(exc))
        finally:
            self.busy = False
            self.update_playhead()
            self.update_destination()

    def hideEvent(self, event):
        if self.alive:
            self.stop_preview()
        super(ConnectPanel, self).hideEvent(event)

    def dockCloseEventTriggered(self):
        self.cleanup()

    def closeEvent(self, event):
        self.cleanup()
        super(ConnectPanel, self).closeEvent(event)

    def cleanup(self, *_args):
        if not self.alive:
            return
        self.alive = False
        try:
            self.timer.stop()
            self.preview_timer.stop()
        except RuntimeError:
            pass  # The parent workspace may have destroyed the QTimers already.
        try:
            if self.receiver is not None:
                self.receiver.close()
        finally:
            for callback in self.callbacks:
                if cmds.scriptJob(exists=callback):
                    cmds.scriptJob(kill=callback, force=True)
            self.callbacks = []


def open_panel(api):
    old = getattr(cmds, '_rgbmocap_qt_panel', None)
    if old is not None:
        old.cleanup()
    if cmds.workspaceControl(DOCK, exists=True):
        cmds.deleteUI(DOCK)
    panel = ConnectPanel(api)
    cmds._rgbmocap_qt_panel = panel
    try:
        panel.show(dockable=True, area='right', retain=False, width=465, height=780)
        panel.start_receiving()
    except Exception:
        panel.cleanup()
        if cmds.workspaceControl(DOCK, exists=True):
            cmds.deleteUI(DOCK)
        cmds._rgbmocap_qt_panel = None
        raise
    return panel
