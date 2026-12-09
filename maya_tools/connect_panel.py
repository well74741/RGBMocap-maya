# -*- coding: utf-8 -*-
"""Floating Maya Connect UI and synchronized native viewport preview."""
from __future__ import division, unicode_literals

import math
import os
import threading
from functools import partial

from maya import cmds, OpenMayaUI
from maya.api import OpenMaya as om

try:
    from PySide2 import QtCore, QtGui, QtWidgets
    from shiboken2 import wrapInstance
except ImportError:
    from PySide6 import QtCore, QtGui, QtWidgets
    from shiboken6 import wrapInstance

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
QPushButton[compact="true"], QToolButton[compact="true"] { padding: 5px; }
QPushButton:hover, QToolButton:hover { background: #3c506d; border-color: #81afea; }
QPushButton:focus, QToolButton:focus, QComboBox:focus, QLineEdit:focus, QSpinBox:focus { border-color: #8dbbfa; }
QPushButton:disabled, QToolButton:disabled { color: #8f9bb0; background: #273448; border-color: #3e4c62; }
QPushButton#connectApply { background: #3568ad; color: white; padding: 9px; font-weight: bold; }
QPushButton#connectApply:hover { background: #417ac8; }
QPushButton#connectApply:disabled { color: #a1aec2; background: #303e55; }
QComboBox, QLineEdit, QSpinBox, QListWidget, QPlainTextEdit { background: #182333; border: 1px solid #4b5d77; border-radius: 5px; padding: 4px 6px; }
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


def _nearest_frame(value):
    # Stable ties across Maya's Python 2 and 3, including negative frame ranges.
    return int(math.floor(value + .5))


def _spin(name, value=0):
    spin = QtWidgets.QSpinBox()
    spin.setAccessibleName(name)
    spin.setRange(-100000000, 100000000)
    spin.setKeyboardTracking(False)
    spin.setValue(_nearest_frame(value))
    return spin


def _maya_window():
    ptr = OpenMayaUI.MQtUtil.mainWindow()
    return wrapInstance(int(ptr), QtWidgets.QWidget) if ptr else None


class ConnectPanel(QtWidgets.QWidget):
    def __init__(self, api):
        super(ConnectPanel, self).__init__(_maya_window(), QtCore.Qt.Tool)
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose)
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
        self.native_preview = None
        self.preview_synced = False
        self.bounds = self.trim = None
        self.keyboard_filter_active = False
        self.panel_frame = None
        self.play_origin = None
        self.play_clock = QtCore.QElapsedTimer()
        self.play_timer = QtCore.QTimer(self)
        self.play_timer.setInterval(16)
        self.play_timer.timeout.connect(self.tick_panel_playback)
        self.source_label = None
        self.library_root = None
        self.library_save_result = None
        self.pose_sampler = None
        self.pending_pose_frame = None
        self.pose_timer = QtCore.QTimer(self)
        self.pose_timer.setSingleShot(True)
        self.pose_timer.setInterval(20)
        self.pose_timer.timeout.connect(self.draw_panel_pose)
        self.profiles = getattr(cmds, '_rgbmocap_target_profiles', None)
        if self.profiles is None:
            self.profiles = {}
            cmds._rgbmocap_target_profiles = self.profiles
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.poll)
        load = api['_load_sibling']
        self.preview_api = load('native_preview')
        self._build(load('clip_range')['ClipRangeBar'], load('rig_preview')['RigPreview'])
        self.refresh_targets()
        self.update_duration()

    def _build(self, clip_class, preview_class):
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
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAsNeeded)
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
        library = QtWidgets.QHBoxLayout()
        self.library_button = _button('动作库…', self.open_library)
        self.save_motion_button = _button('收藏当前动作…', self.save_motion)
        library.addWidget(self.library_button, 1)
        library.addWidget(self.save_motion_button, 1)
        box.addLayout(library)
        self.inbox.hide()
        content.addWidget(card)

        card, box = _card('02  选择角色并裁剪')
        self.target = QtWidgets.QComboBox()
        self.target.setAccessibleName('目标绑定角色')
        self.target.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.target.setMinimumContentsLength(9)
        self.target.currentIndexChanged.connect(self.refresh_target_status)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.target, 1)
        row.addWidget(_button('使用选中角色', self.use_selection))
        row.addWidget(_button('刷新', self.refresh_targets))
        box.addLayout(row)
        self.target_status = _label('', True)
        box.addWidget(self.target_status)

        self.preview_trim_layout = QtWidgets.QBoxLayout(QtWidgets.QBoxLayout.TopToBottom)
        self.preview_trim_layout.setSpacing(10)
        box.addLayout(self.preview_trim_layout)
        self.preview_host = QtWidgets.QWidget()
        preview_layout = QtWidgets.QVBoxLayout(self.preview_host)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        self.trim_host = QtWidgets.QWidget()
        trim_layout = QtWidgets.QVBoxLayout(self.trim_host)
        trim_layout.setContentsMargins(0, 0, 0, 0)
        self.preview_trim_layout.addWidget(self.preview_host, 1)
        self.preview_trim_layout.addWidget(self.trim_host, 1)

        row = QtWidgets.QHBoxLayout()
        self.panel_preview_toggle = QtWidgets.QToolButton()
        self.panel_preview_toggle.setCheckable(True)
        self.panel_preview_toggle.setText('面板预览')
        self.panel_preview_toggle.setChecked(True)
        self.panel_preview_toggle.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        self.panel_preview_toggle.setArrowType(QtCore.Qt.DownArrow)
        self.panel_preview_toggle.toggled.connect(self.toggle_panel_preview)
        self.focus_button = _button('聚焦简模', self.focus_preview)
        self.viewport_toggle = _button('生成视口预览', self.toggle_viewport_preview)
        for widget in (self.panel_preview_toggle, self.focus_button, self.viewport_toggle):
            widget.setProperty('compact', True)
        row.addWidget(self.panel_preview_toggle, 1)
        row.addWidget(self.focus_button)
        row.addWidget(self.viewport_toggle)
        preview_layout.addLayout(row)
        self.panel_preview = preview_class(self.preview_host, accent='#75e5cb', head_scale=self.preview_api['HEAD_SCALE'])
        self.panel_preview.setAccessibleName('源动作 · 面板预览')
        self.panel_preview.setMinimumHeight(180)
        self.panel_preview.setMaximumHeight(265)
        self.panel_preview.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
        self.panel_preview.setEmptyText('导入动作后，在这里预览完整人偶。')
        self.panel_preview.setToolTip('独立预览；在本窗口按空格播放或暂停，拖动人偶旋转视角。')
        preview_layout.addWidget(self.panel_preview, 1)

        self.preview_timestamp = _label('独立预览 · 本窗口空格键播放／暂停', True)
        trim_layout.addWidget(self.preview_timestamp)
        self.clip = clip_class()
        self.clip.setSnapToFrames(True)
        self.clip.rangeEdited.connect(self.edit_trim)
        self.clip.seekRequested.connect(self.seek)
        trim_layout.addWidget(self.clip)
        row = QtWidgets.QHBoxLayout()
        reset = _button('恢复全段', self.reset_trim)
        self.play_button = _button('播放预览', self.toggle_panel_playback)
        self.play_button.setToolTip('播放或暂停面板人偶（空格），不影响 Maya 播放。')
        self.maya_play_button = _button('Maya 播放', self.play_in_maya)
        self.maya_play_button.setToolTip('将 Maya 播放范围设为写入区间，只在 Maya 视口播放。')
        self.full_time_button = _button('Maya 全段', self.show_full_timeline)
        self.full_time_button.setToolTip('在 Maya 时间轴显示整个动作的映射范围，不改变面板播放。')
        self.range_actions = [reset]
        row.addWidget(self.play_button, 1)
        row.addWidget(reset, 1)
        trim_layout.addLayout(row)
        native_row = QtWidgets.QHBoxLayout()
        for widget in (self.maya_play_button, self.full_time_button):
            widget.setProperty('compact', True)
            native_row.addWidget(widget, 1)
        preview_layout.addLayout(native_row)
        grid = QtWidgets.QGridLayout()
        self.first = _spin('源动作首帧')
        self.last = _spin('源动作尾帧')
        for i, (name, field) in enumerate((('首帧', self.first), ('尾帧', self.last))):
            label = _label(name)
            label.setBuddy(field)
            here = _button('用预览帧', partial(self.trim_at_preview, field))
            here.setAccessibleName('用预览帧设置' + name)
            grid.addWidget(label, i, 0)
            grid.addWidget(field, i, 1)
            grid.addWidget(here, i, 2)
            field.valueChanged.connect(partial(self.field_changed, field))
            self.range_actions.extend((field, here))
        grid.setColumnStretch(1, 1)
        trim_layout.addLayout(grid)
        self.range_label = _label('导入动作后即可拖动首尾。')
        self.range_label.setObjectName('connectRange')
        trim_layout.addWidget(self.range_label)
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
        self.reference.setToolTip('仅用于 RGBMoCap 通用 / Blender 的单人 SMPL 或 GEM-X SOMA Native77 身体 FBX。'
                                  '请使用 Maya 兼容模式、T-pose，并开启「在动作前添加 T 姿势」。')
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

        # One scroll flow: nothing floats over the preview, trim strip or write card.
        card, box = _card('03  写入动画')
        self.write_card = card
        self.destination = _label('目标：未选择   |   层：未读取')
        box.addWidget(self.destination)
        row = QtWidgets.QHBoxLayout()
        self.start = _spin('应用起始帧', cmds.currentTime(q=True))
        self.start.valueChanged.connect(self.start_changed)
        self.mode = QtWidgets.QComboBox()
        self.mode.setAccessibleName('写入方式')
        for _, label, _ in MODES:
            self.mode.addItem(label)
        self.mode.setCurrentIndex(1)
        self.mode.currentIndexChanged.connect(self.update_mode)
        row.addWidget(_label('应用起始帧'))
        row.addWidget(self.start, 1)
        row.addWidget(_button('取 Maya 当前帧', self.use_maya_start))
        self.write_controls = QtWidgets.QBoxLayout(QtWidgets.QBoxLayout.TopToBottom)
        self.write_controls.addLayout(row, 3)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(_label('写入方式'))
        row.addWidget(self.mode, 1)
        self.write_controls.addLayout(row, 2)
        box.addLayout(self.write_controls)
        self.mode_hint = _label('', True)
        box.addWidget(self.mode_hint)
        self.root_motion = QtWidgets.QCheckBox('转移根位移（RootX_M）')
        self.root_motion.setChecked(True)
        self.apply_button = _button('应用到当前动画层…', self.perform_bake)
        self.apply_button.setObjectName('connectApply')
        self.apply_controls = QtWidgets.QBoxLayout(QtWidgets.QBoxLayout.TopToBottom)
        self.apply_controls.addWidget(self.root_motion)
        self.apply_controls.addWidget(self.apply_button, 1)
        box.addLayout(self.apply_controls)
        self.notice = _label('等待导入源动作。')
        self.notice.setWordWrap(False)
        self.notice.setMinimumWidth(0)
        self.notice.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
        self.notice.setObjectName('connectNotice')
        box.addWidget(self.notice)
        content.insertWidget(content.indexOf(advanced), card)
        content.addStretch()
        self.update_mode()

    def reflow(self):
        if not hasattr(self, 'apply_controls'):
            return
        left_to_right = QtWidgets.QBoxLayout.LeftToRight
        top_to_bottom = QtWidgets.QBoxLayout.TopToBottom
        minimum_columns = self.preview_host.minimumSizeHint().width() + self.trim_host.minimumSizeHint().width() + 58
        wide = self.width() >= max(620, minimum_columns)
        self.preview_trim_layout.setDirection(left_to_right if wide and self.panel_preview_toggle.isChecked() else top_to_bottom)
        compact = left_to_right if self.width() >= 590 else top_to_bottom
        self.write_controls.setDirection(compact)
        self.apply_controls.setDirection(compact)

    def resizeEvent(self, event):
        super(ConnectPanel, self).resizeEvent(event)
        self.reflow()

    def start_receiving(self):
        try:
            self.queue = self.api['_load_sibling']('connect_queue')
            self.receiver = self.queue['Receiver']('Maya ' + self.text(cmds.about(version=True)) + ' · PID ' + str(os.getpid()),
                                                   scene=cmds.file(q=True, sceneName=True) or '未保存场景')
        except Exception as exc:
            self.receive_status.setText('本机接收不可用；仍可导入本地 FBX。')
            self.output(self.text(exc))
        for event in ('NewSceneOpened', 'SceneOpened'):
            self.callbacks.append(cmds.scriptJob(event=[event, self.scene_changed], protected=True))
        # Claim Space before Maya's global shortcut dispatch, but only for this
        # active window and its widgets (never for Maya or separate dialogs).
        QtWidgets.QApplication.instance().installEventFilter(self)
        self.keyboard_filter_active = True
        self.timer.start()
        self.poll()

    def eventFilter(self, watched, event):
        kind = event.type()
        qt = QtCore.Qt
        events = QtCore.QEvent
        if (kind not in (events.ShortcutOverride, events.KeyPress, events.KeyRelease)
                or not self.alive or not self.isActiveWindow()
                or not isinstance(watched, QtWidgets.QWidget) or watched.window() is not self
                or event.key() != qt.Key_Space or event.modifiers() != qt.NoModifier):
            return False
        if kind == events.ShortcutOverride:
            event.accept()
            return True
        if (isinstance(watched, (QtWidgets.QLineEdit, QtWidgets.QPlainTextEdit, QtWidgets.QTextEdit))
                and not watched.isReadOnly() and not isinstance(watched.parentWidget(), QtWidgets.QAbstractSpinBox)):
            return False  # Space in a text field (not a frame field) stays text.
        if kind == events.KeyPress and not event.isAutoRepeat():
            self.toggle_panel_playback()
        event.accept()
        return True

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
        self.native_preview = None  # Old scene nodes are gone; never resolve by reused name.
        self.report = None
        self.source = None
        _put(self.reference, self.reference.setChecked, False)
        _put(self.start, self.start.setValue, _nearest_frame(cmds.currentTime(q=True)))
        self.clear_trim()
        self.refresh_targets(keep=False)
        self.output('场景已切换，请导入源动作并选择角色。')

    def poll(self):
        if not self.alive or self.busy:
            return
        self.finish_library_save()
        self.update_destination()
        self.refresh_maya_play_button()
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
        self.update_destination()

    def focus_preview(self):
        if self.native_preview is None or self.busy:
            return
        # Do not adjust a shot camera or leave the preview selected.
        visible = cmds.getPanel(visiblePanels=True) or []
        focused = cmds.getPanel(withFocus=True)
        for panel in [focused] + [name for name in visible if name != focused]:
            if not panel or panel not in visible or cmds.getPanel(typeOf=panel) != 'modelPanel':
                continue
            camera = cmds.modelPanel(panel, q=True, camera=True)
            if camera not in ('persp', '|persp', 'perspShape', '|persp|perspShape'):
                continue
            selection = om.MGlobal.getActiveSelectionList()
            try:
                meshes = cmds.listRelatives(self.native_preview.group, allDescendents=True, fullPath=True, type='mesh') or []
                if not meshes:
                    raise ValueError('简模不在当前场景。')
                cmds.select(meshes, replace=True, noExpand=True)
                cmds.viewFit(camera, fitFactor=.85, animate=False)
            except Exception as exc:
                self.output('无法聚焦简模：' + self.text(exc))
            finally:
                om.MGlobal.setActiveSelectionList(selection)
            return
        self.output('请先切到 Maya 的默认透视视图。不会调整你的镜头相机。')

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

    def open_library(self):
        if self.busy:
            return
        try:
            load = self.api['_load_sibling']
            library = load('motion_library')
            row = load('motion_library_ui')['choose_entry'](self, library, root=self.library_root)
            if row:
                self.import_motion(row['fbx_path'], True, row['label'], row.get('trim_seconds'))
        except Exception as exc:
            self.output('无法打开动作库：' + self.text(exc))

    def save_motion(self):
        if self.busy or self.trim is None or self.library_save_result is not None:
            return
        label, accepted = QtWidgets.QInputDialog.getText(self, '收藏当前动作', '动作名称',
                                                        QtWidgets.QLineEdit.Normal, self.source_label or '')
        if accepted:
            self.save_motion_as(label)

    def save_motion_as(self, label):
        if self.busy or self.trim is None or self.library_save_result is not None:
            return
        try:
            save = self.api['_load_sibling']('motion_library')['save']
            path, root = self.report['path'], self.library_root
            seconds = tuple(frame / self.source['fps'] for frame in self.trim)
            result = []

            def copy():
                # Worker only copies files. Never call Maya or Qt from this thread.
                try:
                    result.append((True, save(path, label, seconds, root=root)))
                except Exception as exc:
                    result.append((False, exc))

            worker = threading.Thread(target=copy, name='RGBMoCapLibrarySave')
            worker.daemon = True
            worker.start()
            self.library_save_result = result
            self.output('正在收藏本机 FBX 和当前裁剪范围…')
            self.refresh_buttons()
        except Exception as exc:
            self.output('收藏失败：' + self.text(exc))

    def finish_library_save(self):
        if not self.library_save_result:
            return
        ok, data = self.library_save_result[0]
        self.library_save_result = None
        self.output('已收藏：' + data['label'] if ok else '收藏失败：' + self.text(data))
        self.refresh_buttons()

    def import_motion(self, path, known_reference, label=None, trim_seconds=None):
        imported = False
        self.busy = True
        self.refresh_buttons()
        try:
            self.pause_maya()
            self.close_preview()
            self.report = self.source = None
            _put(self.reference, self.reference.setChecked, bool(known_reference))
            self.clear_trim()
            _put(self.start, self.start.setValue, _nearest_frame(cmds.currentTime(q=True)))
            self.report = self.api['import_fbx'](path, hide_source=True, canonical_forward=bool(known_reference))
            imported = True
            self.source_label = self.text(label or os.path.splitext(os.path.basename(self.report['path']))[0])
            self.loaded_source.setText('已导入：' + self.source_label)
            self.loaded_source.setToolTip(self.report['path'])
            self.empty_inbox.hide()
            self.output(self.api['_source_text'](self.report), '已导入源 FBX，尚未写入角色。')
            if known_reference:
                self.analyze_source(trim_seconds=trim_seconds)
        except Exception as exc:
            self.output('导入失败：' + self.text(exc))
        finally:
            self.busy = False
            self.update_playhead()
            self.refresh_buttons()
        return imported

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

    def close_preview(self):
        if self.native_preview is not None:
            self.native_preview.close()
            self.native_preview = None
        self.preview_synced = False

    def create_viewport_preview(self):
        if self.source is None or self.native_preview is not None:
            return False
        try:
            self.native_preview = self.preview_api['NativePreview'](self.source, self.engine)
            return self.align_preview()
        except Exception as exc:
            self.output('视口简模创建失败：' + self.text(exc))
            return False

    def toggle_viewport_preview(self):
        if self.busy or self.trim is None:
            return
        if self.native_preview is not None:
            try:
                self.close_preview()
                self.output('已移除视口简模；源动作和裁剪范围已保留。')
            except Exception as exc:
                self.output('未移除预览：' + self.text(exc))
        elif self.create_viewport_preview():
            self.output('已生成视口简模，与 Maya 时间轴对齐。')
        self.refresh_buttons()

    def toggle_panel_preview(self, expanded):
        self.panel_preview_toggle.setArrowType(QtCore.Qt.DownArrow if expanded else QtCore.Qt.RightArrow)
        self.panel_preview.setVisible(expanded)
        self.reflow()
        if expanded:
            self.update_playhead()
        else:
            self.stop_panel_playback()
            self.pose_timer.stop()

    def draw_panel_pose(self):
        if not self.alive or self.busy or not self.panel_preview.isVisible():
            return
        frame = self.pending_pose_frame
        if self.source is None or frame is None:
            self.panel_preview.setPose({})
            self.panel_preview.setEmptyText('请定位到源动作范围内')
            return
        try:
            if self.pose_sampler is None:
                self.pose_sampler = self.preview_api['SourcePose'](self.source, self.engine)
            self.panel_preview.setPose(self.pose_sampler.pose(frame))
            self.panel_preview.setToolTip('独立预览；在本窗口按空格播放或暂停，拖动人偶旋转视角。')
        except Exception as exc:
            self.panel_preview.setPose({})
            self.panel_preview.setEmptyText('无法预览源动作')
            self.panel_preview.setToolTip(self.text(exc))

    def clear_trim(self):
        self.stop_panel_playback()
        self.panel_frame = None
        self.bounds = self.trim = None
        self.pose_timer.stop()
        self.pose_sampler = None
        self.pending_pose_frame = None
        self.panel_preview.setPose({})
        self.panel_preview.setEmptyText('请先导入源动作')
        self.preview_timestamp.setText('独立预览 · 本窗口空格键播放／暂停')
        self.clip.clear()
        for field in (self.first, self.last):
            blocked = field.blockSignals(True)
            field.setRange(0, 0)
            field.blockSignals(blocked)
        if self.report is None:
            self.source_label = None
            self.loaded_source.setText('尚未导入源动作。')
            self.loaded_source.setToolTip('')
        self.update_duration()

    def analyze_source(self, _checked=None, trim_seconds=None):
        try:
            self.close_preview()
        except Exception as exc:
            _put(self.reference, self.reference.setChecked, True)
            self.output('不能移除旧简模：' + self.text(exc))
            return
        self.source = None
        self.clear_trim()
        if self.report is None or not self.reference.isChecked():
            return
        try:
            source = self.engine['rgbmocap_source_pose'](self.report)
            lo, hi = source['frames']
            # Only whole Maya frames inside the data, never the prepended T-pose.
            first, last = int(math.ceil(lo)), int(math.floor(hi))
            if first > last or max(abs(first), abs(last)) > 100000000:
                raise ValueError('源动作内没有可裁剪的整数帧。')
            self.source = source
            self.bounds = (first, last)
            self.clip.setRange(first, last)
            for field in (self.first, self.last):
                blocked = field.blockSignals(True)
                field.setRange(first, last)
                field.blockSignals(blocked)
            chosen = (first, last) if trim_seconds is None else tuple(value * source['fps'] for value in trim_seconds)
            self.set_trim(*chosen)
            self.output(self.api['_source_text'](self.report),
                        '已恢复收藏裁剪范围，尚未写入角色。' if trim_seconds is not None else '源动作已就绪，尚未写入角色。')
        except Exception as exc:
            self.source = None
            self.clear_trim()
            self.output('参考帧检查失败：' + self.text(exc))
            return
        self.create_viewport_preview()
        self.panel_frame = self.trim[0]
        self.update_playhead()
        self.refresh_buttons()

    def field_changed(self, field, value):
        if self.trim is None:
            return
        first, last = self.trim
        if field is self.first:
            self.edit_trim(min(value, last), last)
        else:
            self.edit_trim(first, max(value, first))

    def offset(self):
        # One mapping for both directions and for the native mannequin.
        # The engine then samples raw `first + i` at destination `start + i`.
        return self.start.value() - self.trim[0]

    def align_preview(self):
        if self.native_preview is None:
            return False
        try:
            self.native_preview.align(self.offset())
            self.preview_synced = True
        except Exception as exc:
            self.preview_synced = False
            self.output('简模无法与时间轴对齐：' + self.text(exc))
        return self.preview_synced

    def set_trim(self, first, last):
        if self.bounds is None:
            return
        lo, hi = self.bounds
        first = min(hi, max(lo, _nearest_frame(first)))
        last = min(hi, max(first, _nearest_frame(last)))
        self.trim = (first, last)
        _put(self.first, self.first.setValue, first)
        _put(self.last, self.last.setValue, last)
        self.clip.setSelection(first, last)
        self.update_duration()

    def edit_trim(self, first, last):
        if self.trim is None or self.busy:
            return
        old = self.trim
        self.set_trim(first, last)
        if old != self.trim:
            if old[0] != self.trim[0]:
                self.align_preview()
            self.seek(self.trim[0] if old[0] != self.trim[0] else self.trim[1])
        self.refresh_buttons()

    def trim_at_preview(self, field):
        if self.trim is not None and self.panel_frame is not None:
            self.field_changed(field, self.panel_frame)

    def reset_trim(self):
        if self.bounds is not None and not self.busy:
            self.set_trim(*self.bounds)
            self.align_preview()
            self.seek(self.trim[0])
            self.refresh_buttons()

    def start_changed(self, *_args):
        if self.trim is not None and not self.busy:
            self.align_preview()
            self.update_playhead()
        self.update_duration()

    def use_maya_start(self):
        if not self.busy:
            self.start.setValue(_nearest_frame(cmds.currentTime(q=True)))

    def update_playhead(self):
        if not self.alive or self.busy or self.trim is None or self.panel_frame is None:
            return
        src = self.panel_frame
        self.clip.setPlayhead(src)
        if self.trim[0] <= src <= self.trim[1]:
            caption = '预览 {0:g} 帧 · 对应 Maya {1:g} 帧'.format(src, src + self.offset())
        else:
            caption = '预览 {0:g} 帧 · 在保留范围外'.format(src)
        if self.preview_timestamp.text() != caption:
            self.preview_timestamp.setText(caption)
        if self.panel_preview.isVisible():
            self.pending_pose_frame = src
            # Coalesce rapid drag and timer updates; sample the raw FBX read-only.
            if not self.pose_timer.isActive():
                self.pose_timer.start()

    def seek(self, frame):
        if self.alive and not self.busy and self.trim is not None:
            self.stop_panel_playback()
            lo, hi = self.bounds
            self.panel_frame = min(hi, max(lo, _nearest_frame(frame)))
            self.update_playhead()

    def toggle_panel_playback(self):
        if self.play_timer.isActive():
            self.stop_panel_playback()
            return
        if not self.alive or self.busy or self.trim is None:
            return
        lo, hi = self.trim
        if lo == hi:
            self.seek(lo)
            return
        self.panel_preview_toggle.setChecked(True)
        if self.panel_frame is None or not lo <= self.panel_frame < hi:
            self.panel_frame = lo
        self.play_origin = self.panel_frame
        self.update_playhead()
        self.play_clock.start()
        self.play_timer.start()
        self.play_button.setText('暂停预览')

    def tick_panel_playback(self):
        if not self.alive or self.busy or not self.isVisible() or self.trim is None:
            self.stop_panel_playback()
            return
        frame = min(self.trim[1], self.play_origin + int(self.play_clock.elapsed() * self.source['fps'] / 1000.0))
        if frame != self.panel_frame:
            self.panel_frame = frame
            self.update_playhead()
        if frame == self.trim[1]:
            self.stop_panel_playback()

    def stop_panel_playback(self):
        self.play_timer.stop()
        self.play_button.setText('播放预览')

    def refresh_maya_play_button(self):
        caption = 'Maya 暂停' if cmds.play(q=True, state=True) else 'Maya 播放'
        if self.maya_play_button.text() != caption:
            self.maya_play_button.setText(caption)

    def pause_maya(self):
        if cmds.play(q=True, state=True):
            cmds.play(state=False)
        self.refresh_maya_play_button()

    def require_source(self):
        if self.source is None or self.trim is None:
            raise ValueError('请先导入带前置 T 姿势的源动作。')
        if self.native_preview is not None and not self.preview_synced:
            raise ValueError('简模时间错位，请重新导入再应用。')
        return self.engine['trimmed_source'](self.source, *self.trim)

    def show_full_timeline(self):
        if self.bounds is None or self.busy:
            return
        self.pause_maya()
        offset = self.offset()
        lo, hi = (frame + offset for frame in self.bounds)
        cmds.playbackOptions(minTime=lo, maxTime=hi)
        if not lo <= cmds.currentTime(q=True) <= hi:
            cmds.currentTime(self.start.value(), edit=True)

    def play_in_maya(self):
        try:
            if cmds.play(q=True, state=True):
                self.pause_maya()
                return
            first, last = self.require_source()['frames']
            start = self.start.value()
            end = start + last - first
            cmds.playbackOptions(minTime=start, maxTime=end)
            cmds.currentTime(start, edit=True)
            if end > start:
                cmds.play(forward=True)
            self.refresh_maya_play_button()
        except Exception as exc:
            self.output('无法播放保留段：' + self.text(exc))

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
        self.library_button.setEnabled(not self.busy)
        ready = self.trim is not None and not self.busy
        synced = ready and self.preview_synced
        self.save_motion_button.setEnabled(ready and self.library_save_result is None)
        self.save_motion_button.setText('正在收藏…' if self.library_save_result is not None else '收藏当前动作…')
        self.play_button.setEnabled(ready and self.trim[0] < self.trim[1])
        self.maya_play_button.setEnabled(ready and (self.native_preview is None or synced))
        self.focus_button.setEnabled(synced)
        self.viewport_toggle.setEnabled(ready)
        self.viewport_toggle.setText('生成视口预览' if self.native_preview is None else '移除预览')
        self.panel_preview_toggle.setEnabled(not self.busy)
        self.full_time_button.setEnabled(ready)
        for widget in self.range_actions:
            widget.setEnabled(ready)
        self.clip.setEnabled(ready)
        self.apply_button.setEnabled(ready and (self.native_preview is None or synced)
                                     and self.target.currentIndex() > 0 and getattr(self, 'layer_available', False))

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
        self.stop_panel_playback()
        try:
            self.pause_maya()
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
            self.stop_panel_playback()
            self.pose_timer.stop()
        super(ConnectPanel, self).hideEvent(event)

    def closeEvent(self, event):
        self.cleanup()
        super(ConnectPanel, self).closeEvent(event)

    def cleanup(self, *_args):
        if not self.alive:
            return
        self.alive = False
        self.timer.stop()
        self.pose_timer.stop()
        self.play_timer.stop()
        if self.keyboard_filter_active:
            QtWidgets.QApplication.instance().removeEventFilter(self)
            self.keyboard_filter_active = False
        for callback in self.callbacks:
            if cmds.scriptJob(exists=callback):
                cmds.scriptJob(kill=callback, force=True)
        self.callbacks = []
        try:
            self.close_preview()
        except Exception as exc:
            cmds.warning('未自动移除简模：' + self.text(exc))
        finally:
            if getattr(cmds, '_rgbmocap_qt_panel', None) is self:
                cmds._rgbmocap_qt_panel = None
            if self.receiver is not None:
                self.receiver.close()


def open_panel(api):
    old = getattr(cmds, '_rgbmocap_qt_panel', None)
    old_dock = cmds.workspaceControl(DOCK, exists=True)
    if old is not None and old.alive:
        if old_dock:
            old.cleanup()
        else:
            old.close()
    if old_dock:
        cmds.deleteUI(DOCK)
    panel = ConnectPanel(api)
    cmds._rgbmocap_qt_panel = panel
    try:
        parent = panel.parentWidget()
        host = parent.windowHandle() if parent is not None else None
        screen = host.screen() if host is not None else QtWidgets.QApplication.primaryScreen()
        available = screen.availableGeometry() if screen else QtCore.QRect(0, 0, 900, 850)
        width = max(panel.minimumWidth(), min(750, available.width() - 60))
        height = min(850, available.height() - 60)
        panel.resize(width, height)
        panel.show()
        panel.start_receiving()
    except Exception:
        panel.close()
        raise
    return panel
