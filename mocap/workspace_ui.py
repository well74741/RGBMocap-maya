"""Editor workspace layout; processing and playback live in MainWindow."""
from .tooltips import tooltip_text, plain_tooltip
from .console_log import ConsoleLog
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QColor, QIcon, QPainter
from PySide6.QtWidgets import (QWidget, QFrame, QLabel, QPushButton, QComboBox, QCheckBox,
    QVBoxLayout, QHBoxLayout, QGroupBox, QSplitter,
    QSpinBox, QDoubleSpinBox, QProgressBar, QMessageBox, QSizePolicy, QStackedWidget, QApplication,
    QDialog, QStyle, QMenu, QToolButton, QWidgetAction)
from .viewer import VideoView, MotionView
from .timeline import TimelineSlider
from .motion_tools import MOTION_TOOLS
from .paths import ROOT
from .correction_settings import PRESETS
from .sidebar_scroll import SettingsScrollArea
from .theme import AppearanceDialog, apply_appearance, current_appearance, theme_color, ui_px
from .project_workspace_ui import DEFAULT_RESOURCE_MODE


class WrappedLabel(QLabel):
    """Reserve wrapped text height inside stacked, scrollable settings pages."""
    def __init__(self, text=''):
        super().__init__(text)
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)

    def setText(self, text):
        super().setText(text)
        self.fit_height()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_height()

    def fit_height(self):
        height=max(self.fontMetrics().height(),self.heightForWidth(max(1,self.width())))
        if self.minimumHeight()!=height or self.maximumHeight()!=height:self.setFixedHeight(height)


class TooltipHelp(WrappedLabel):
    """Keep dynamic help on its controls without occupying sidebar space."""
    def __init__(self,text='',*controls):
        super().__init__('')
        self.controls=controls
        for control in controls:
            if not hasattr(control,'_sidebar_tooltip_parts'):
                control._sidebar_tooltip_parts={'base':plain_tooltip(control.toolTip())}
        self.setText(text)
        self.hide()

    def setText(self,text):
        super().setText(text)
        for control in getattr(self,'controls',()):
            control._sidebar_tooltip_parts[id(self)]=text
            parts=dict.fromkeys(part for part in control._sidebar_tooltip_parts.values() if part)
            control.setToolTip(tooltip_text('\n\n'.join(parts)))

    def setVisible(self,visible):
        super().setVisible(False)


class SettingsStack(QStackedWidget):
    """Hidden model pages must not reserve their height in the sidebar."""
    def __init__(self):
        super().__init__()
        self.currentChanged.connect(lambda _: self.updateGeometry())

    def sizeHint(self):
        page=self.currentWidget()
        return page.sizeHint() if page else QSize(0,0)

    def minimumSizeHint(self):
        page=self.currentWidget()
        return page.minimumSizeHint() if page else QSize(0,0)


def fit_model_sidebar(window):
    scroll = window.settings_scroll
    sidebar = window.appearance_sidebar
    margins = sidebar.layout().contentsMargins()
    scroll_bar = max(scroll.verticalScrollBar().sizeHint().width(),
                     scroll.style().pixelMetric(QStyle.PM_ScrollBarExtent, None, scroll))
    content = scroll.widget()
    required = max(content.minimumWidth(), content.minimumSizeHint().width())
    required += margins.left() + margins.right() + scroll_bar + 2 * scroll.frameWidth()
    minimum = max(ui_px(265), required)
    sidebar.setMaximumWidth(max(ui_px(380), minimum))
    sidebar.setMinimumWidth(minimum)


def resize_appearance_controls(window):
    window.slider.refresh_appearance()
    window.fit_motion_fps_width()
    window.timeline_help_button.setFixedWidth(ui_px(29))
    window.play_button.setFixedWidth(ui_px(38))
    icon_size = QSize(ui_px(18), ui_px(18))
    window.play_button.setIconSize(icon_size)
    for name in ('play', 'pause'):
        icon = QIcon(str(ROOT / f'assets/icons/{name}.svg'))
        pixmap = icon.pixmap(icon_size, window.devicePixelRatioF())
        if not pixmap.isNull():
            painter = QPainter(pixmap)
            painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
            painter.fillRect(pixmap.rect(), QColor(theme_color('#e8edf5')))
            painter.end()
            icon = QIcon(pixmap)
        setattr(window, name + '_icon', icon)
    window.set_playback_indicator(hasattr(window, 'timer') and window.timer.isActive())
    window.frame_number.setMinimumWidth(ui_px(67))
    for field in (window.clip_in_field, window.clip_out_field):
        field.setMinimumWidth(ui_px(68))
    window.viewport_footer.fit()
    fit_model_sidebar(window)
    window.log.setMaximumHeight(ui_px(110))


def show_appearance_settings(window):
    old = current_appearance()
    dialog = AppearanceDialog(window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return
    choices = dialog.theme.currentData(), dialog.scale.currentData()
    if choices == old:
        return
    apply_appearance(QApplication.instance(), *choices)
    resize_appearance_controls(window)
    if choices[1] > old[1] and not (window.isMaximized() or window.isFullScreen()):
        area = window.screen().availableGeometry()
        decorations = window.frameGeometry().size() - window.size()
        ratio = choices[1] / old[1]
        window.resize((window.size() * ratio).boundedTo(area.size() - decorations))
        frame = window.frameGeometry()
        window.move(max(area.left(), min(frame.left(), area.right() - frame.width() + 1)),
                    max(area.top(), min(frame.top(), area.bottom() - frame.height() + 1)))


def build_workspace(w):
    def button(text, callback, parent_layout):
        control = QPushButton(text)
        control.clicked.connect(callback)
        parent_layout.addWidget(control)
        return control

    def popup(text, tooltip, controls):
        toggle = QToolButton()
        toggle.setText(text)
        toggle.setToolTip(tooltip)
        menu = QMenu(toggle)
        action = QWidgetAction(menu)
        action.setDefaultWidget(controls)
        menu.addAction(action)
        toggle.setMenu(menu)
        toggle.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        return toggle

    def group(title, parent_layout):
        control = QGroupBox(title)
        control.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Maximum)
        box = QVBoxLayout(control)
        box.setSpacing(7)
        box.setAlignment(Qt.AlignTop)
        parent_layout.addWidget(control)
        return box

    def editor(title, widget):
        panel = QFrame()
        panel.setObjectName("editor")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        bar = QWidget()
        bar.setObjectName("editorHeader")
        bar.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        header = QHBoxLayout(bar)
        header.setContentsMargins(10, 5, 8, 5)
        title_label = QLabel(title)
        title_label.setObjectName('sectionTitle')
        header.addWidget(title_label)
        header.addStretch()
        layout.addWidget(bar)
        layout.addWidget(widget, 1)
        return panel, header

    central = QWidget()
    w.setCentralWidget(central)
    root = QVBoxLayout(central)
    root.setContentsMargins(9, 7, 9, 7)
    root.setSpacing(7)
    app_bar = QFrame()
    app_bar.setObjectName('workspaceBar')
    top = QHBoxLayout(app_bar)
    top.setContentsMargins(13, 8, 10, 8)
    top.setSpacing(10)
    identity = QVBoxLayout()
    identity.setSpacing(1)
    brand = QLabel('RGB MoCap')
    brand.setObjectName('brand')
    identity.addWidget(brand)
    workspace = QLabel('动作工作台')
    workspace.setObjectName('workspaceTag')
    identity.addWidget(workspace)
    top.addLayout(identity)
    w.filename = QLabel('打开视频，或将视频拖入工作台')
    w.filename.setObjectName('muted')
    w.filename.setMinimumWidth(0)
    w.filename.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    top.addWidget(w.filename, 1)
    open_video = button('打开视频…', w.choose_video, top)
    open_project = button('打开项目…', w.choose_project, top)
    w.open_shortcuts = (open_video, open_project)
    button('界面设置…', lambda: show_appearance_settings(w), top)
    root.addWidget(app_bar)

    main = QSplitter(Qt.Horizontal)
    main.setHandleWidth(7)
    main.setChildrenCollapsible(False)
    workspace_split = QSplitter(Qt.Vertical)
    w.workspace_split = workspace_split
    workspace_split.setHandleWidth(7)
    workspace_split.setChildrenCollapsible(False)
    editors = QSplitter(Qt.Horizontal)
    # Allow the video and 3D editors to yield height to the expanded timeline.
    editors.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
    editors.setHandleWidth(7)
    editors.setChildrenCollapsible(False)
    w.video_view = VideoView()
    w.motion_view = MotionView()
    # These views normally request a large minimum when used on their own.
    # In the split workspace they must yield space to the clip editor.
    w.video_view.setMinimumSize(180, 112)
    w.motion_view.setMinimumSize(210, 112)
    w.video_view.frame_presented.connect(w.present_frame)
    w.video_view.metadata_ready.connect(w.video_ready)
    w.video_view.decode_error.connect(w.video_failed)
    people_panel, movie = w.build_people_editor(w.video_view)
    video_panel, video_header = editor('源视频', movie)
    w.fps_label = QLabel('未加载视频')
    w.fps_label.setObjectName("muted")
    w.fps_label.setMinimumWidth(0)
    w.fps_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    w.fps_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    video_header.addWidget(w.fps_label, 1)
    overlay = QCheckBox('叠加显示')
    overlay.setChecked(True)
    overlay.setToolTip(tooltip_text('在视频上叠加跟踪人物、检测点和通过已保存相机投影的重建骨架。仅影响显示。'))
    def toggle_overlay(enabled):
        w.video_view.show_observations = enabled
        if hasattr(w,'camera_tools'):w.camera_tools.sync()
        w.video_view.update()
    overlay.toggled.connect(toggle_overlay)
    w.video_overlay=overlay
    video_header.addWidget(overlay)
    w.video_pixelate=QCheckBox('马赛克')
    w.video_pixelate.setChecked(w.video_view.obscure_video)
    w.video_pixelate.setToolTip(tooltip_text('为录屏给视频片段、相机预览和源缩略图打马赛克。'))
    w.video_block_size=QSpinBox()
    w.video_block_size.setRange(8,128)
    w.video_block_size.setValue(w.video_view.pixel_block)
    w.video_block_size.setToolTip(tooltip_text('马赛克块以源图像像素为单位，值越大隐藏的细节越多。'))
    w.video_block_size.setEnabled(w.video_view.obscure_video)
    w.video_hidden=QCheckBox('隐藏视频')
    w.video_hidden.setChecked(w.video_view.hide_video)
    w.video_hidden.setToolTip(tooltip_text('隐藏视频片段、相机预览和缩略图中的源画面。导出预览仍使用原视频和音频。'))
    def apply_video_privacy():
        mode='hidden' if w.video_hidden.isChecked() else ('pixelated' if w.video_pixelate.isChecked() else 'normal')
        block=int(w.video_block_size.value())
        for view in (w.video_view, w.camera_tools.canvas):
            view.obscure_video = mode == 'pixelated'
            view.hide_video = mode == 'hidden'
            view.pixel_block = block
            view.update()
        w.refresh_person_thumbnails()
        w.refresh_mamma_thumbnails()
        from .resource_safety import update
        try:update({'video_privacy':{'mode':mode,'block':block}})
        except (OSError,ValueError):pass
    def toggle_pixelate(enabled):
        if enabled and w.video_hidden.isChecked():
            w.video_hidden.blockSignals(True);w.video_hidden.setChecked(False);w.video_hidden.blockSignals(False)
        w.video_block_size.setEnabled(enabled)
        apply_video_privacy()
    def toggle_hidden(enabled):
        if enabled and w.video_pixelate.isChecked():
            w.video_pixelate.blockSignals(True);w.video_pixelate.setChecked(False);w.video_pixelate.blockSignals(False)
        apply_video_privacy()
    w.video_pixelate.toggled.connect(toggle_pixelate)
    w.video_hidden.toggled.connect(toggle_hidden)
    w.video_block_size.valueChanged.connect(apply_video_privacy)
    video_options = QWidget()
    options_layout = QVBoxLayout(video_options)
    options_layout.setContentsMargins(10, 7, 10, 8)
    options_layout.addWidget(QLabel('跟踪与帧率'))
    options_layout.addWidget(w.people_tracker)
    options_layout.addWidget(w.motion_fps)
    options_layout.addWidget(w.rife_interpolation)
    options_layout.addWidget(QLabel('预览隐私'))
    options_layout.addWidget(w.video_hidden)
    options_layout.addWidget(w.video_pixelate)
    pixel_size_row = QHBoxLayout()
    pixel_size_row.addWidget(QLabel('马赛克块大小'))
    pixel_size_row.addWidget(w.video_block_size)
    options_layout.addLayout(pixel_size_row)
    video_header.addWidget(popup('视频选项', '设置跟踪模型、动作帧率、插帧与预览隐私。', video_options))
    from PySide6.QtWidgets import QStackedWidget
    camera_stack=QStackedWidget()
    motion_panel, motion_header = editor('三维视口', camera_stack)
    w.viewport_fps_label = QLabel()
    w.viewport_fps_label.setObjectName("muted")
    w.viewport_fps_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    w.viewport_fps_label.setToolTip(tooltip_text(
        '动作采样帧率。动作帧率较高时，视口按显示器刷新率播放。'))
    w.viewport_fps_label.hide()
    motion_header.insertWidget(1, w.viewport_fps_label, 1)
    motion_header.setStretch(2, 0)
    w.bone_overlay=QCheckBox('显示骨架')
    w.bone_overlay.setChecked(True)
    w.bone_overlay.setToolTip(tooltip_text('在动作网格上显示用于 FBX 导出的骨架。仅影响显示。'))
    w.bone_overlay.toggled.connect(w.render_changed)
    w.mano_overlay=QCheckBox('MANO 手部网格')
    w.mano_overlay.setChecked(True)
    w.mano_overlay.setToolTip(tooltip_text('显示由跟踪到的手部骨骼驱动的 MANO 网格。'))
    w.mano_overlay.toggled.connect(w.motion_view.set_mano_visible)
    w.mano_overlay.hide()
    w.face_overlay=QCheckBox('显示面部标记')
    w.face_overlay.setChecked(w.motion_view.show_faces)
    w.face_overlay.setToolTip(tooltip_text('在动作网格上显示跟踪到的面部特征点。仅影响显示。'))
    w.face_overlay.toggled.connect(w.render_changed)
    w.view_choice = QComboBox()
    w.view_choice.setToolTip(tooltip_text('选择视角。只改变观察相机，不改变动作。'))
    for key, label in (('Perspective', '透视'), ('Front', '前视'), ('Back', '后视'),
                       ('Right', '右视'), ('Left', '左视'), ('Top', '顶视'),
                       ('Bottom', '底视'), ('Camera Preview', '相机预览')):
        w.view_choice.addItem(label, key)
    from .camera_ui import CameraTools
    w.camera_tools=CameraTools(w,camera_stack,motion_header)
    w.camera_tools.canvas.setMinimumSize(210, 112)
    w.view_choice.currentIndexChanged.connect(lambda index: w.camera_tools.set_view(w.view_choice.itemData(index)))
    def view_changed(name):
        w.view_choice.blockSignals(True)
        w.view_choice.setCurrentIndex(w.view_choice.findData(name))
        w.view_choice.blockSignals(False)
    w.motion_view.view_changed.connect(view_changed)
    motion_header.addWidget(w.view_choice)
    frame_view = button('显示全部', lambda:w.camera_tools.canvas.reset_view() if w.camera_tools.preview() else w.motion_view.frame_all(), motion_header)
    frame_view.setToolTip('在三维视口中显示所有可见人物。')
    motion_header.removeWidget(w.camera_tools.scale)
    view_options = QWidget()
    view_options_layout = QVBoxLayout(view_options)
    view_options_layout.setContentsMargins(10, 7, 10, 8)
    w.viewport_checks={}
    for label, attribute in (('网格', "show_grid"), ('校正地面', "show_correction_floor"), ('轨迹', "show_trajectory"),
                             ('接触', "show_foot_locks"), ('名称', "show_names"), ('相机', "show_cameras")):
        check = QCheckBox(label)
        w.viewport_checks[attribute]=check
        check.setChecked(getattr(w.motion_view, attribute))
        check.setToolTip(tooltip_text({'show_grid': '在高度零处显示参考网格，不改变地面接触。', 'show_correction_floor': '用橙色平面显示校正地面高度。仅影响显示。', 'show_trajectory': '显示人物运动轨迹。', 'show_foot_locks': '', 'show_names': '在人物网格上方显示名称。可在「跟踪」选项卡右击人物行重命名。', 'show_cameras':'显示已保存的相机视锥和可用轨迹，不重新估算相机。'}[attribute]))
        if attribute=='show_names':w.name_labels=check
        if attribute=='show_foot_locks':
            check.setToolTip(tooltip_text('用彩色圆盘显示有效的手脚接触。身体接触用红点和地面圆盘标示；不会启用校正。'))
        def toggle(enabled, attr=attribute):
            setattr(w.motion_view, attr, enabled)
            if attr=='show_cameras':w.camera_tools.sync()
            w.motion_view.update()
        check.toggled.connect(toggle)
        view_options_layout.addWidget(check)
    w.follow_actor = QCheckBox('跟随人物')
    w.follow_actor.setToolTip(tooltip_text('播放时相机跟随人物，不改变动画。'))
    w.follow_actor.setChecked(True)
    w.follow_actor.toggled.connect(w.motion_view.set_follow)
    view_options_layout.addWidget(w.face_overlay)
    view_options_layout.addWidget(w.mano_overlay)
    view_options_layout.addWidget(w.camera_tools.scale)
    from .people_ui import MovieFooter
    view_toggle = popup('显示选项', '设置三维视口的叠加显示，不改变动捕数据。', view_options)
    w.viewport_footer = MovieFooter((w.bone_overlay, w.follow_actor, view_toggle))
    motion_panel.layout().addWidget(w.viewport_footer)
    object_tools = QHBoxLayout()
    object_tools.setContentsMargins(8, 0, 6, 0)
    w.build_object_edit_controls(object_tools)
    object_tools.addStretch()
    motion_panel.layout().addLayout(object_tools)
    editors.addWidget(people_panel)
    editors.addWidget(video_panel)
    editors.addWidget(motion_panel)
    editors.setSizes([174, 390, 521])
    editors.setStretchFactor(0, 0)
    editors.setStretchFactor(1, 1)
    editors.setStretchFactor(2, 1)
    workspace_split.addWidget(editors)

    w.slider = TimelineSlider(Qt.Horizontal)
    w.motion_view.foot_lock_activity = w.slider.active_contacts
    w.motion_view.hand_lock_activity = w.slider.active_hand_contacts
    w.slider.contacts_preview_changed.connect(w.motion_view.update)
    w.slider.contacts_toggle.toggled.connect(w.motion_view.set_body_contact_labels_visible)
    w.slider.trim_started.connect(w.stop_playback)
    w.slider.clip_changed.connect(w.clip_changed)
    w.slider.contacts_edit_started.connect(w.stop_playback)
    w.slider.contacts_changed.connect(w.foot_contacts_changed)
    w.slider.contacts_reset.connect(w.reset_foot_contacts)
    timeline_panel, timeline_header = editor('时间轴', w.slider)
    w.timeline_panel = timeline_panel
    w.timeline_help_dialog = QMessageBox(w)
    w.timeline_help_dialog.setWindowTitle('时间轴帮助')
    w.timeline_help_dialog.setTextFormat(Qt.PlainText)
    w.timeline_help_dialog.setText(
        '点击或拖动帧标尺，或拖动蓝色帧号框来跳帧。播放头细线不拦截点击。\n'
        '滚轮：缩放；Shift + 滚轮或鼠标中键：平移。\n\n'
        '拖动视频片段边缘可裁剪播放和重建范围。\n'
        '[ / ]：将当前帧设为开始／结束帧（含结束帧）。\n'
        'Alt+[ / Alt+]：重置对应的片段边界。\n'
        '循环：开启后重复播放；关闭后停在末帧。\n'
        '显示全部：缩放到完整时间轴；重置裁剪：恢复完整片段。\n\n'
        '选中人物可查看其手、脚和身体接触轨；选中物体可查看双手接触轨并指定接触人物。\n'
        '身体：红色汇总行包含 12 个身体部位。点击跳帧；点击右侧箭头展开。\n'
        '在启用的接触轨上拖动空白处可添加锁定，双击添加短锁定。\n'
        '拖动锁定可移动，拖边缘可调整长度。右击可编辑或恢复自动时机。\n'
        'Delete：删除选中锁定；Ctrl+Z / Ctrl+Y：撤销／重做。\n\n'
        '调整完时机后，点「应用校正」更新预览与 FBX。')
    w.timeline_help_dialog.setStandardButtons(QMessageBox.Close)
    w.timeline_help_button = QPushButton("?")
    w.timeline_help_button.setAccessibleName('时间轴帮助')
    w.timeline_help_button.setToolTip('查看跳帧、裁剪和编辑接触时机的方法。')
    w.timeline_help_button.clicked.connect(w.timeline_help_dialog.open)
    timeline_header.insertWidget(1, w.timeline_help_button)
    timeline_header.addStretch()
    first = button("|<", lambda: w.step_frames(-w.slider.maximum()), timeline_header)
    first.setObjectName("transport")
    first.setToolTip(tooltip_text('首帧（Home）'))
    w.previous_frame = button("<", lambda: w.step_frames(-1), timeline_header)
    w.previous_frame.setObjectName("transport")
    w.previous_frame.setToolTip(tooltip_text('上一帧（左方向键）'))
    w.play_button = button("", w.toggle_play, timeline_header)
    w.play_button.setObjectName("transport")
    w.play_icon = QIcon(str(ROOT / "assets/icons/play.svg"))
    w.pause_icon = QIcon(str(ROOT / "assets/icons/pause.svg"))
    w.set_playback_indicator(False)
    w.next_frame_button = button(">", lambda: w.step_frames(1), timeline_header)
    w.next_frame_button.setObjectName("transport")
    w.next_frame_button.setToolTip(tooltip_text('下一帧（右方向键）'))
    last = button(">|", lambda: w.step_frames(w.slider.maximum()), timeline_header)
    last.setObjectName("transport")
    last.setToolTip(tooltip_text('末帧（End）'))
    w.loop_playback = QPushButton('循环')
    w.loop_playback.setObjectName("transport")
    w.loop_playback.setAccessibleName('循环播放')
    w.loop_playback.setToolTip(tooltip_text('循环播放片段；关闭后只播放一次并停在末帧。'))
    w.loop_playback.setCheckable(True)
    w.loop_playback.setChecked(True)
    w.loop_playback.toggled.connect(w.reset_play_clock)
    timeline_header.addWidget(w.loop_playback)
    timeline_header.addStretch()
    w.frame_number = QSpinBox()
    w.frame_number.setRange(1, 1)
    w.frame_number.setToolTip(tooltip_text('输入要跳转的帧号，首帧为 1。'))
    w.frame_number.valueChanged.connect(lambda value: w.slider.setValue(value - 1))
    timeline_header.addWidget(w.frame_number)
    w.time_label = QLabel("0.00 / 0.00 s")
    w.time_label.setToolTip('当前播放时间／片段时长，单位为秒。')
    timeline_header.addWidget(w.time_label)
    w.play_speed = QComboBox()
    w.play_speed.setToolTip('调整预览速度，不影响导出时长。')
    for label, speed in [("0.25x", .25), ("0.5x", .5), ("1x", 1.), ("1.5x", 1.5), ("2x", 2.)]:
        w.play_speed.addItem(label, speed)
    w.play_speed.setCurrentIndex(2)
    w.play_speed.currentIndexChanged.connect(w.reset_play_clock)
    timeline_header.addWidget(w.play_speed)
    actions = QWidget()
    actions.setObjectName("editorHeader")
    actions.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    action_bar = QHBoxLayout(actions)
    action_bar.setContentsMargins(9, 3, 6, 3)
    w.clip_label = QLabel('未加载视频 · 打开视频后拖动片段两端裁剪')
    w.clip_label.setObjectName('clipRange')
    w.clip_label.setMinimumWidth(0)
    w.clip_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    action_bar.addWidget(w.clip_label, 1)
    w.object_contact_controls = QWidget(actions)
    contact_controls = QHBoxLayout(w.object_contact_controls)
    contact_controls.setContentsMargins(0,0,0,0)
    contact_controls.addWidget(QLabel('接触人物'))
    w.object_contact_person = QComboBox()
    w.object_contact_person.setAccessibleName('与物体接触的人物')
    w.object_contact_person.currentIndexChanged.connect(w.select_object_contact_person)
    contact_controls.addWidget(w.object_contact_person)
    w.object_contact_controls.hide()
    action_bar.addWidget(w.object_contact_controls)
    w.reset_footlocks_button=button('重置锁定',w.reset_foot_contacts,action_bar)
    w.reset_footlocks_button.setToolTip(tooltip_text('恢复此人物的自动接触时机，再点击「应用校正」。'))
    w.timeline_frame_all_button = button('显示全部', w.slider.frame_all, action_bar)
    w.timeline_frame_all_button.setToolTip('在时间轴显示完整片段。')
    w.reset_trim_button = button('重置裁剪', w.slider.reset_trim, action_bar)
    w.reset_trim_button.setToolTip(tooltip_text('恢复完整片段用于播放及重建。'))
    timeline_panel.layout().insertWidget(1, actions)
    clip_controls = QWidget()
    clip_controls.setObjectName('clipControls')
    clip_row = QHBoxLayout(clip_controls)
    clip_row.setContentsMargins(10, 5, 8, 5)
    clip_fields, clip_buttons = [], []
    for edge, title, key in (('in', '首帧', '['), ('out', '尾帧', ']')):
        label = QLabel(title)
        field = QSpinBox()
        field.setRange(1, 1)
        field.setKeyboardTracking(False)
        field.setAccessibleName('片段' + title)
        field.setToolTip('输入帧号后按回车，或直接拖动时间轴上的片段边缘。')
        label.setBuddy(field)
        clip_row.addWidget(label)
        clip_row.addWidget(field)
        field.valueChanged.connect(lambda frame, e=edge: w.set_clip_boundary(e, frame - 1))
        set_here = button('用当前帧 ' + key, lambda _checked=False, e=edge: w.set_clip_boundary(e, w.slider.value()), clip_row)
        set_here.setToolTip('将播放头所在帧设为片段' + title)
        clip_fields.append(field)
        clip_buttons.append(set_here)
        if edge == 'in':
            clip_row.addSpacing(8)
    clip_row.addStretch()
    w.clip_in_field, w.clip_out_field = clip_fields
    w.clip_edit_controls = (*clip_fields, *clip_buttons)
    timeline_panel.layout().insertWidget(2, clip_controls)

    def frame_range(_, maximum):
        w.frame_number.setMaximum(maximum + 1)
        w.sync_clip_fields()
    w.slider.rangeChanged.connect(frame_range)
    w.slider.valueChanged.connect(w.seek)
    w.slider.setRange(0, 0)
    workspace_split.addWidget(timeline_panel)
    workspace_split.setSizes([515, 255])
    workspace_split.setStretchFactor(0, 1)
    workspace_split.setStretchFactor(1, 0)
    main.addWidget(workspace_split)

    sidebar = QWidget()
    sidebar.setObjectName("modelSidebar")
    w.appearance_sidebar = sidebar
    side_layout = QVBoxLayout(sidebar)
    side_layout.setContentsMargins(9, 8, 9, 7)
    side_layout.setSpacing(8)
    inspector_title = QLabel('动捕设置')
    inspector_title.setObjectName('sectionTitle')
    side_layout.addWidget(inspector_title)
    scroll = SettingsScrollArea()
    scroll.setObjectName("modelSettings")
    scroll.viewport().setObjectName("modelSettingsViewport")
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    content=QWidget();content_layout=QVBoxLayout(content)
    content_layout.setContentsMargins(4,4,4,8)
    content_layout.setSpacing(10)
    selector = group('AI 动捕模型', content_layout)
    w.model_choice = QComboBox()
    gemx_only = getattr(w, 'gemx_only', False)
    w.model_choice.setToolTip(tooltip_text('此版本只支持 GVHMR 身体动捕。' if w.body_only else
                                           '此版本使用 GEM-X 身体动捕。' if gemx_only else
                                           '选择用于生成动作的 AI 模型。打开「模型指南」查看对比。'))
    if w.body_only:
        edition = WrappedLabel('gvhmr-body 版 · 仅 GVHMR 身体动捕')
        edition.setObjectName('muted')
        selector.addWidget(edition)
    elif gemx_only:
        edition = WrappedLabel('gemx-body 版 · GEM-X 身体动捕')
        edition.setObjectName('muted')
        selector.addWidget(edition)
    tools = ((MOTION_TOOLS['gvhmr'],) if w.body_only else (MOTION_TOOLS['gemx'],) if gemx_only
             else MOTION_TOOLS.values())
    for tool in tools:
        w.model_choice.addItem(tool.label, tool.key)
    from .local_choices import start_model
    w.model_choice.setCurrentIndex(w.model_choice.findData(start_model(body_only=w.body_only, gemx_only=gemx_only)))
    if not w.body_only and not gemx_only:
        w.model_choice.setItemData(w.model_choice.findData('gvhmr'), tooltip_text('GVHMR：身体跟踪，可选手脚细化。原项目的主观测试中，后空翻等特殊动作有时表现更好。'), Qt.ToolTipRole)
    selector.addWidget(w.model_choice)
    w.htd_refine = QCheckBox('HTD 身体细化')
    w.htd_refine.setChecked(not w.body_only)
    w.htd_refine.setToolTip(tooltip_text('改善身体动作的时间连贯性。如无已保存的结果，请重建 3D 动作。'))
    selector.addWidget(w.htd_refine)
    w.refine_description = TooltipHelp("",w.htd_refine)
    w.refine_description.setObjectName("muted")
    w.refine_description.setWordWrap(True)
    selector.addWidget(w.refine_description)
    w.footmr_refine = QCheckBox('FootMR 足部细化')
    w.footmr_refine.setChecked(not w.body_only)
    w.footmr_refine.setToolTip(tooltip_text('利用足部关键点改善脚部角度；如果启用了 HTD，则在其之后运行。此功能不锁脚。'))
    selector.addWidget(w.footmr_refine)
    w.footmr_description = TooltipHelp("",w.footmr_refine)
    w.footmr_description.setObjectName("muted")
    w.footmr_description.setWordWrap(True)
    selector.addWidget(w.footmr_description)
    w.handflow_refine = QCheckBox('HandFlow 手指动捕')
    w.handflow_refine.setChecked(not w.body_only)
    w.handflow_refine.setToolTip(tooltip_text('为 GVHMR 增加手指跟踪，不改变身体和手腕动作。需要 HandFlow 和 MANO 文件。'))
    selector.addWidget(w.handflow_refine)
    w.handflow_refine.toggled.connect(w.refinement_changed)
    w.refine_preview_note = WrappedLabel()
    w.refine_preview_note.setObjectName("muted")
    w.refine_preview_note.setWordWrap(True)
    w.refine_preview_note.setVisible(False)
    selector.addWidget(w.refine_preview_note)
    model_help_row = QHBoxLayout()
    model_help_row.addStretch()
    w.model_help = QPushButton('？模型指南')
    w.model_help.setToolTip(tooltip_text('对比动作质量、手指支持、速度和内存占用。'))
    w.model_help.clicked.connect(w.show_model_guide)
    model_help_row.addWidget(w.model_help)
    selector.addLayout(model_help_row)
    if w.body_only or gemx_only:w.model_help.hide()
    w.htd_refine.toggled.connect(w.refinement_changed)
    w.footmr_refine.toggled.connect(w.refinement_changed)
    setup = group(('GEM-X' if gemx_only else 'GVHMR') + ' 模型文件', content_layout)
    w.models_group = setup.parentWidget()
    w.readiness = WrappedLabel()
    w.readiness.setObjectName('muted')
    setup.addWidget(w.readiness)
    w.models_button = button('模型管理器', w.open_model_manager, setup)
    w.models_button.setToolTip('下载或导入当前动捕模型所需文件。')
    w.model_pages = SettingsStack()
    w.model_pages.setObjectName("modelPages")
    w.model_pages.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Maximum)
    w.gvhmr_page = QWidget()
    w.gvhmr_page.setProperty("motion_tool", "gvhmr")
    gvhmr_settings=QVBoxLayout(w.gvhmr_page)
    gvhmr_settings.setContentsMargins(0,0,0,0)
    gvhmr_camera=group('相机',gvhmr_settings)
    w.camera_tools.add_adjustment('gvhmr',gvhmr_camera)
    w.model_pages.addWidget(w.gvhmr_page)
    w.flow_page = QWidget()
    w.flow_page.setProperty('motion_tool', 'flowhmr')
    flow_settings = QVBoxLayout(w.flow_page)
    flow_settings.setContentsMargins(0, 0, 0, 0)
    flow_settings.setSpacing(10)
    flow_settings.setAlignment(Qt.AlignTop)
    flow_camera = group('FlowHMR 设置', flow_settings)
    w.fast_sam = QCheckBox('快速 SAM')
    w.fast_sam.setChecked(True)
    w.fast_sam.setToolTip(tooltip_text('用同一组模型文件加速图像处理。动作和自动接触可能略有不同，下次重建 3D 动作时生效。'))
    flow_camera.addWidget(w.fast_sam)
    acceleration=group('快速 SAM 加速',flow_camera)
    w.flow_acceleration=acceleration.parentWidget()
    w.flow_batch4=QCheckBox('自适应批处理')
    w.flow_gpu_crop=QCheckBox('GPU 手部裁剪')
    w.flow_hand_stride4=QCheckBox('每 4 帧采样手部')
    w.flow_hand_stride4.setToolTip(tooltip_text('每 4 帧推理一次手部，中间帧插值。可提速并节省显存，但可能降低手指精度，或改变身体、手腕动作和自动接触时机。批大小为 16 的测试中，SAM 特征耗时减少 41–49%，分配显存由 5.43 降至 4.21 GiB。关闭则逐帧推理。重建时生效。'))
    w.flow_batch4.setToolTip(tooltip_text('按显存、内存和图像尺寸自动选择 1–16 帧。测试中批大小从 4 增至 16，SAM 特征热启动耗时减少 16–23%，分配显存约 3.84–5.43 GiB。低内存模式或关闭此项时逐帧处理。动作可能有微小数值差异，重建时生效，整体提速因任务而异。'))
    w.flow_gpu_crop.setToolTip(tooltip_text('在 GPU 上裁剪手部。短片测试中 SAM 特征处理快约 10–15%，额外显存较少。图像插值不同可能使动作略有变化：该测试第 95 百分位约 1 毫米、最高约 5 毫米。模型精度不变，重建时生效。'))
    for check in (w.flow_batch4,w.flow_gpu_crop,w.flow_hand_stride4):
        check.setChecked(True)
        acceleration.addWidget(check)
        check.toggled.connect(lambda _: w.update_readiness())
    w.fast_sam.toggled.connect(lambda _: w.update_readiness())
    w.flow_hamer=QCheckBox('HaMeR 手指细化')
    w.flow_hamer.setToolTip(tooltip_text('用 HaMeR 逐帧推理手部，并使用 ExMR 裁剪和旋转平滑。效果随素材而异，仍可能抖动；速度较慢且增加显存占用。保留 FlowHMR 的身体、手腕和位移。需要 HaMeR 与 MANO 文件，并自动启用快速 SAM 和每 4 帧采样手部。重建时生效。'))
    flow_camera.addWidget(w.flow_hamer)
    w.flow_hamer.toggled.connect(lambda _: w.update_readiness())
    flow_camera.addWidget(QLabel('相机／采样'))
    w.flow_sampling = QComboBox()
    for label, interval in [('移动或未知相机（自动）', 0), ('固定相机', -1), ('每帧', 1), ('每 2 帧', 2), ('每 5 帧', 5), ('每 10 帧', 10), ('每 30 帧', 30)]:
        w.flow_sampling.addItem(label, interval)
    w.flow_sampling.setToolTip(tooltip_text('只有相机不移动也不变焦时才选固定相机，否则先用「移动或未知相机（自动）」。间隔只影响相机分析，间隔越短越耗内存。重建时生效。'))
    w.flow_sampling.currentIndexChanged.connect(lambda _: w.update_readiness())
    flow_camera.addWidget(w.flow_sampling)
    w.camera_tools.add_adjustment('flowhmr',flow_camera)
    from .vggt_camera_opt import DEFAULT_ENABLED, LABEL
    w.flow_vggt_opt = QCheckBox(f'{LABEL} 加速')
    w.flow_vggt_opt.setChecked(DEFAULT_ENABLED)
    w.flow_vggt_opt.setToolTip(tooltip_text('在受支持的 GPU 上使用 PyTorch SDPA 和 BF16，减少估算相机时的显存占用。关闭后使用标准路径，重建时生效。'))
    flow_camera.addWidget(w.flow_vggt_opt)
    from .camera_ui import BACKGROUND_HELP
    w.flowhmr_background=QCheckBox('细化相机旋转')
    w.flowhmr_background.setChecked(False);w.flowhmr_background.setToolTip(tooltip_text(BACKGROUND_HELP))
    w.flowhmr_background.toggled.connect(w.camera_tools.background_changed)
    flow_camera.addWidget(w.flowhmr_background)
    flow_help = QLabel('原生 SMPL-H 身体和手部')
    flow_help.setToolTip(tooltip_text('FlowHMR：跟踪身体与手指。较慢，但在原项目的主观测试中整体动作质量最好。'))
    flow_camera.addWidget(flow_help)
    flow_help.hide()
    w.model_choice.setItemData(w.model_choice.findData('flowhmr'),tooltip_text(flow_help.toolTip()),Qt.ToolTipRole)
    w.model_pages.addWidget(w.flow_page)
    w.exmr_page=QWidget()
    w.exmr_page.setProperty('motion_tool','exmr')
    exmr_settings=QVBoxLayout(w.exmr_page)
    exmr_settings.setContentsMargins(0,0,0,0)
    exmr_settings.setSpacing(10)
    exmr_settings.setAlignment(Qt.AlignTop)
    exmr=group('ExMR 设置',exmr_settings)
    exmr.addWidget(QLabel('相机'))
    w.exmr_camera=QComboBox()
    w.exmr_camera.addItem('固定相机',True)
    w.exmr_camera.addItem('移动相机／SimpleVO',False)
    w.exmr_camera.setToolTip(tooltip_text('相机位置固定且没有变焦时选「固定相机」；移动时选「移动相机」。下次重建时生效。'))
    exmr.addWidget(w.exmr_camera)
    w.camera_tools.add_adjustment('exmr',exmr)
    from .camera_ui import BACKGROUND_HELP
    w.exmr_background=QCheckBox('细化相机旋转')
    w.exmr_background.setChecked(False);w.exmr_background.setToolTip(tooltip_text(BACKGROUND_HELP))
    w.exmr_background.toggled.connect(w.camera_tools.background_changed)
    exmr.addWidget(w.exmr_background)
    w.exmr_smoothing=QCheckBox('平滑动作')
    w.exmr_smoothing.setChecked(True)
    w.exmr_smoothing.setToolTip(tooltip_text('减少帧间抖动，使动作更平滑。关闭则保留原始结果。下次重建时生效。'))
    exmr.addWidget(w.exmr_smoothing)
    w.model_choice.setItemData(w.model_choice.findData('exmr'),tooltip_text('ExMR：跟踪身体与手指。原项目的主观测试中通常较快，动作质量较好。'),Qt.ToolTipRole)
    w.model_pages.addWidget(w.exmr_page)
    w.build_mamma_settings()
    w.build_prompthmr_settings()
    shared_settings=QWidget()
    settings = QVBoxLayout(shared_settings)
    settings.setContentsMargins(0, 0, 0, 0)
    settings.setSpacing(10)
    settings.setAlignment(Qt.AlignTop)
    correction=group('动作校正',settings)
    w.correction_group=correction.parentWidget()
    w.motion_correction=QCheckBox('启用校正')
    w.motion_correction.setChecked(True)
    w.motion_correction.setToolTip(tooltip_text('使用接触校正减少滑动。关闭时显示未经校正的结果。更改设置或接触时机后，点击「应用校正」。'))
    correction.addWidget(w.motion_correction)
    w.correction_description=TooltipHelp('仅校正已勾选的接触类型。',w.motion_correction)
    w.correction_description.setObjectName('muted');w.correction_description.setWordWrap(True)
    correction.addWidget(w.correction_description)
    w.correction_controls=QWidget()
    w.correction_controls.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Maximum)
    correction.addWidget(w.correction_controls)
    contact=QVBoxLayout(w.correction_controls);contact.setContentsMargins(0,0,0,0);contact.setSpacing(7)
    from .correction_settings import MODES
    contact.addWidget(QLabel('校正模式'))
    w.correction_mode=QComboBox()
    for key,label in MODES.items():
        w.correction_mode.addItem({'flat': '平地', 'multi_level': '多层地面'}.get(key, label), key)
    w.correction_mode.setToolTip(tooltip_text('平地使用统一地面高度；多层地面保留各接触点的估算高度，适合楼梯或斜坡，但不会重建表面。'))
    contact.addWidget(w.correction_mode)
    locks=QHBoxLayout();contact.addLayout(locks)
    w.foot_lock=QCheckBox('脚');w.foot_lock.setChecked(True)
    w.hand_lock=QCheckBox('手');w.hand_lock.setChecked(False)
    w.body_contact=QCheckBox('身体');w.body_contact.setChecked(False)
    for checkbox in (w.foot_lock,w.hand_lock,w.body_contact):
        locks.addWidget(checkbox);checkbox.toggled.connect(w.correction_settings_changed)
    w.foot_lock.setToolTip(tooltip_text('减少脚与地面接触时的滑动。关闭后保留已保存的接触时机。'))
    w.hand_lock.setToolTip(tooltip_text('通过调整手臂减少手撑地面或桌面时的滑动。在时间轴检查接触时机后，点击「应用校正」。不会为悬挂姿势重新摆放全身。'))
    w.body_contact.setToolTip(tooltip_text('平地模式下用身体接触处理跪姿、坐姿、爬行和翻滚。展开时间轴的「身体」可查看或编辑 12 个区域。手脚锁定优先于头肩避让。点击「应用校正」更新动作。'))
    w.correction_preset_label=QLabel('锁定强度');contact.addWidget(w.correction_preset_label)
    w.correction_preset=QComboBox()
    for key in PRESETS:
        w.correction_preset.addItem({'weak': '轻柔', 'normal': '普通', 'strong': '较强'}.get(key, key), key)
    w.correction_preset.setCurrentIndex(w.correction_preset.findData('normal'))
    w.correction_preset.setToolTip(tooltip_text('选择接触强度，初次建议使用「普通」。点击「应用校正」更新，手动编辑的接触时机不变。'))
    contact.addWidget(w.correction_preset)
    w.preset_description=TooltipHelp('',w.correction_preset,w.correction_preset_label);w.preset_description.setObjectName('muted');w.preset_description.setWordWrap(True)
    contact.addWidget(w.preset_description)
    contact.addWidget(QLabel('地面接触／校正地面'))
    w.auto_floor=QCheckBox('自动地面高度');w.auto_floor.setChecked(True)
    w.auto_floor.setToolTip(tooltip_text('根据动作估算地面高度。关闭后可手动输入。'))
    contact.addWidget(w.auto_floor)
    w.floor_height_label=QLabel('地面高度（世界 Y 轴）')
    contact.addWidget(w.floor_height_label)
    w.floor_height=QDoubleSpinBox();w.floor_height.setRange(-10000,10000);w.floor_height.setDecimals(3)
    w.floor_height.setSingleStep(.01);w.floor_height.setSuffix(' m');w.floor_height.setEnabled(False)
    w.floor_height.setToolTip(tooltip_text('沿世界 Y 轴的地面高度（米）。关闭自动地面高度后可编辑，灰色参考网格仍在高度零。'))
    contact.addWidget(w.floor_height)
    w.floor_description=TooltipHelp('数值越大，校正地面越高。勾选「校正地面」预览，点击「应用校正」更新动作。',w.floor_height,w.floor_height_label,w.auto_floor)
    w.floor_description.setObjectName('muted');w.floor_description.setWordWrap(True);contact.addWidget(w.floor_description)
    w.pelvis_offset_label=QLabel('骨盆高度偏移（相对于自动值）');contact.addWidget(w.pelvis_offset_label)
    w.pelvis_offset=QDoubleSpinBox();w.pelvis_offset.setRange(-.25,.25);w.pelvis_offset.setDecimals(3)
    w.pelvis_offset.setSingleStep(.005);w.pelvis_offset.setSuffix(' m');w.pelvis_offset.setSpecialValueText('')
    contact.addWidget(w.pelvis_offset)
    pelvis_description=TooltipHelp('0 保持自动骨盆高度；正值抵消部分自动下移，负值使接触时的骨盆更低。抬高可能减弱脚部锁定。点击「应用校正」更新。',w.pelvis_offset,w.pelvis_offset_label)
    pelvis_description.setObjectName('muted');pelvis_description.setWordWrap(True);contact.addWidget(pelvis_description)
    w.pelvis_auto_note=TooltipHelp('自动降低量随帧变化。',w.pelvis_offset,w.pelvis_offset_label)
    w.pelvis_auto_note.setObjectName('muted');contact.addWidget(w.pelvis_auto_note)
    w.correction_button=button('应用校正',w.apply_correction,contact)
    w.correction_button.setToolTip(tooltip_text('根据当前设置和时间轴更新接触校正。不重新运行 AI 推理，即可刷新预览和可导出的动作。'))
    w.preview_help=TooltipHelp('',w.motion_correction,w.correction_button)
    correction.addWidget(w.preview_help)
    w.correction_note=WrappedLabel();w.correction_note.setObjectName('muted');w.correction_note.setWordWrap(True)
    w.correction_note.hide();correction.addWidget(w.correction_note)
    w.motion_correction.toggled.connect(w.refinement_changed)
    w.correction_mode.currentIndexChanged.connect(w.correction_settings_changed)
    w.correction_preset.currentIndexChanged.connect(w.correction_settings_changed)
    w.auto_floor.toggled.connect(w.correction_settings_changed)
    w.floor_height.valueChanged.connect(w.correction_settings_changed)
    w.pelvis_offset.valueChanged.connect(w.correction_settings_changed)
    w.update_correction_description()
    w.track_face = QCheckBox('面部跟踪')
    w.track_face.setToolTip(tooltip_text('通过 CPU 上的 MediaPipe 跟踪已勾选人物的面部。首次使用会下载可选环境和模型，缺帧时保留上一次跟踪到的表情。'))
    w.track_face.toggled.connect(w.track_face_toggled)
    face_row = QHBoxLayout()
    face_row.addWidget(w.track_face, 1)
    w.set_neutral_face = QPushButton('设为中性表情')
    w.set_neutral_face.setToolTip(tooltip_text('用当前帧作为所选人物的中性表情。请选择跟踪成功且眼睛睁开、嘴部放松的帧。用于预览、串流和面部导出。'))
    w.set_neutral_face.clicked.connect(w.set_current_neutral_face)
    face_row.addWidget(w.set_neutral_face)
    settings.addLayout(face_row)
    neutral_row = QHBoxLayout()
    w.neutral_face_note = WrappedLabel('中性表情：默认')
    w.neutral_face_note.setObjectName('muted')
    neutral_row.addWidget(w.neutral_face_note, 1)
    w.reset_neutral_face = QPushButton('重置')
    w.reset_neutral_face.setToolTip(tooltip_text('清除所选人物的中性表情校准，保留原始面捕数据。'))
    w.reset_neutral_face.clicked.connect(w.reset_current_neutral_face)
    neutral_row.addWidget(w.reset_neutral_face)
    settings.addLayout(neutral_row)
    w.set_neutral_face.setEnabled(False)
    w.reset_neutral_face.setEnabled(False)
    if w.body_only:
        for control in (w.set_neutral_face, w.neutral_face_note, w.reset_neutral_face):
            control.hide()
    processing = group('计算资源', settings)
    processing.addWidget(QLabel('资源模式'))
    w.compute_mode = QComboBox()
    w.compute_mode.addItem('自动', DEFAULT_RESOURCE_MODE)
    w.compute_mode.addItem('低内存', "low_memory")
    w.compute_mode.setToolTip(tooltip_text('「自动」在内存充足时优先提速，必要时切换支持的步骤至低内存模式。低内存模式使用 CPU 加载和卸载，可能更慢或占用更多系统内存。模型精度和视频帧不变。'))
    processing.addWidget(w.compute_mode)
    from .resource_safety import ENV,load
    import os
    w.resource_safety=QCheckBox('资源保护')
    w.resource_safety.setChecked(load())
    os.environ[ENV]='1' if w.resource_safety.isChecked() else '0'
    w.resource_safety.setToolTip(tooltip_text('内存余量过低时停止，并限制显存分配。关闭后可能因内存不足导致任务失败或系统变慢；自适应批处理、低内存模式及内存不足恢复仍可用。'))
    w.resource_safety.toggled.connect(w.resource_safety_changed)
    processing.addWidget(w.resource_safety)
    resource_description=TooltipHelp('',w.compute_mode)
    resource_description.setObjectName('muted');resource_description.setWordWrap(True);processing.addWidget(resource_description)
    shared_settings.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Maximum)
    first_person_page=QWidget()
    first_person_page.setProperty("motion_tool","vidihand2")
    first_person_layout=QVBoxLayout(first_person_page)
    first_person_group=group('第一人称相机',first_person_layout)
    w.first_person_camera=QComboBox()
    for text,value in (('自动／移动',"automatic"),('固定相机',"fixed"),('导入相机 JSON',"manual")):
        w.first_person_camera.addItem(text,value)
    w.first_person_camera.setToolTip('自动模式用 VGGT-Omega 估算相机运动；也可用标定 JSON 提供相机轨迹。')
    first_person_group.addWidget(w.first_person_camera)
    w.first_person_adjust_camera=QPushButton('调整相机')
    w.first_person_adjust_camera.setEnabled(False)
    w.first_person_adjust_camera.setToolTip('在三维视口编辑相机的起始姿势。')
    w.first_person_adjust_camera.clicked.connect(w.start_first_person_camera_edit)
    first_person_group.addWidget(w.first_person_adjust_camera)
    w.first_person_edit_controls=QWidget()
    edit_layout=QVBoxLayout(w.first_person_edit_controls)
    edit_layout.setContentsMargins(0,0,0,0)
    edit_row=QHBoxLayout()
    for label, action in (('应用', w.apply_first_person_camera_edit),
                          ('重置', w.reset_first_person_camera_edit),
                          ('取消', w.cancel_first_person_camera_edit)):
        edit_button=QPushButton(label)
        edit_button.clicked.connect(action)
        edit_row.addWidget(edit_button)
    edit_layout.addLayout(edit_row)
    w.first_person_edit_controls.hide()
    first_person_group.addWidget(w.first_person_edit_controls)
    w.first_person_camera_path=None
    w.first_person_camera_file=QPushButton('导入相机 JSON…')
    w.first_person_camera_file.clicked.connect(w.choose_first_person_camera)
    first_person_group.addWidget(w.first_person_camera_file)
    w.first_person_camera.currentIndexChanged.connect(lambda _index: w.update_readiness())
    arm_group=group('手臂 IK',first_person_layout)
    w.first_person_auto_arms=QCheckBox('跟踪后估算手臂')
    w.first_person_auto_arms.setToolTip('固定或平稳的第一人称镜头效果更好。')
    arm_group.addWidget(w.first_person_auto_arms)
    w.first_person_auto_lengths=QCheckBox('自动估算臂长')
    w.first_person_auto_lengths.setToolTip('根据相机与手腕轨迹估算两臂共用的长度。')
    arm_group.addWidget(w.first_person_auto_lengths)
    from .first_person.motion import ARM_LENGTH_BOUNDS, ARM_LENGTHS

    length_fields = []
    for title, default in zip(('上臂长度','前臂长度'),ARM_LENGTHS):
        row=QHBoxLayout()
        label=QLabel(title)
        field=QDoubleSpinBox()
        field.setDecimals(1)
        field.setRange(*(bound*100. for bound in ARM_LENGTH_BOUNDS))
        field.setSingleStep(.5)
        field.setSuffix(" cm")
        field.setValue(default*100.)
        field.setToolTip('双臂的这一段使用相同长度。')
        label.setBuddy(field)
        row.addWidget(label,1)
        row.addWidget(field)
        arm_group.addLayout(row)
        length_fields.append(field)
    w.first_person_arm_lengths=tuple(length_fields)
    w.first_person_auto_lengths.toggled.connect(w.update_arm_length_controls)
    w.first_person_fit_arms=button('应用手臂 IK',w.apply_first_person_arms,arm_group)
    w.first_person_fit_arms.setEnabled(False)
    w.first_person_fit_arms.setToolTip('根据已保存的结果估算肩肘，无需再次跟踪双手。')
    w.model_pages.addWidget(first_person_page)
    content_layout.addWidget(w.model_pages)
    content_layout.addWidget(shared_settings)
    w.analyze_button = button('分析二维特征', w.run_analysis, content_layout)
    w.analyze_button.setToolTip(tooltip_text('在视频中查找用于 GVHMR 细化的身体关键点；需要时重建 3D 动作会自动执行。'))
    content_layout.addStretch()
    scroll.setWidget(content)
    side_layout.addWidget(scroll, 1)
    w.model_actions = QFrame()
    w.model_actions.setObjectName("modelActions")
    action_buttons = QVBoxLayout(w.model_actions)
    action_buttons.setContentsMargins(0, 8, 0, 0)
    action_buttons.setSpacing(7)
    w.run_button = button('重建 3D 动作', w.run_full, action_buttons)
    w.run_button.setToolTip(tooltip_text('使用当前模型及设置，在裁剪范围内为已勾选人物生成 3D 动作，并复用仍有效的处理结果。'))
    w.run_button.setObjectName("primary")
    delivery = QHBoxLayout()
    action_buttons.addLayout(delivery)
    w.mesh_button = button('准备预览', w.prepare_mesh, delivery)
    w.mesh_button.setToolTip(tooltip_text('根据所选动作生成 3D 网格和骨架。重建后可用，不会再次推理。'))
    w.send_maya_button = button('发送到 Maya…', w.send_to_maya, delivery)
    w.send_maya_button.setToolTip('发送当前源动作到指定的本机 Maya Connect 面板，不自动修改角色。')
    w.cancel_button = button('取消任务', w.cancel_job, action_buttons)
    w.cancel_button.setToolTip('停止当前处理队列，保留已经完成的结果。')
    w.cancel_button.setEnabled(False)
    w.model_actions.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    side_layout.addWidget(w.model_actions)
    w.settings_scroll=scroll
    scroll.contentLayoutChanged.connect(lambda: fit_model_sidebar(w))
    w.model_choice.currentIndexChanged.connect(w.select_model)
    # Connected after select_model so a refused pick is already reverted.
    w.model_choice.currentIndexChanged.connect(w.remember_model_pick)
    main.addWidget(sidebar)
    main.setSizes([1100, 320])
    main.setStretchFactor(0, 1)
    main.setStretchFactor(1, 0)
    root.addWidget(main, 1)
    w.progress = QProgressBar()
    w.progress.setFixedHeight(6)
    w.progress.setValue(0)
    w.progress.setTextVisible(False)
    root.addWidget(w.progress)
    footer = QHBoxLayout()
    w.status = QLabel('就绪。请打开视频或项目。')
    w.status.setObjectName("status")
    w.status.setMinimumWidth(0)
    w.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    footer.addWidget(w.status, 1)
    w.task_info=QLabel('')
    w.task_info.setObjectName('taskInfo')
    w.task_info.setToolTip(tooltip_text('当前步骤剩余时间和队列总剩余时间均为估算。积累足够数据后才显示，期间可能变化。'))
    footer.addWidget(w.task_info)
    w.log = ConsoleLog()
    from .resource_safety import message
    w.log.append(message(w.resource_safety.isChecked()))
    w.log.setReadOnly(True)
    w.log.setUndoRedoEnabled(False)
    w.log.document().setMaximumBlockCount(500)
    w.log.setVisible(False)
    w.details = button('控制台', lambda: w.log.setVisible(not w.log.isVisible()), footer)
    w.details.setToolTip('显示或隐藏处理细节和错误消息。')
    root.addLayout(footer)
    root.addWidget(w.log)
    resize_appearance_controls(w)

    file_menu = w.menuBar().addMenu('文件')
    w.open_actions = [file_menu.addAction('打开视频…', w.choose_video), file_menu.addAction('打开项目…', w.choose_project)]
    w.recent_projects_menu = file_menu.addMenu('打开最近的项目')
    w.open_actions.append(w.recent_projects_menu.menuAction())
    w.recent_projects_menu.setToolTipsVisible(True)

    def refresh_recent_projects():
        from .recent_projects import available_projects

        menu = w.recent_projects_menu
        menu.clear()
        rows = available_projects()
        if not rows:
            action = menu.addAction('没有最近的项目')
            action.setEnabled(False)
            return
        for path in rows:
            action = menu.addAction(path.name)
            action.setToolTip(str(path))
            action.triggered.connect(lambda _checked=False, p=path: w.open_project_file(str(p/'project.json')))
    w.recent_projects_menu.aboutToShow.connect(refresh_recent_projects)
    w.import_character_action=file_menu.addAction('导入角色…',w.choose_character)
    w.import_character_action.setToolTip('导入 Mixamo FBX、VRM 或 PMX 人形角色。在人物列表右击其条目可重定向源动作。')
    w.save_project_action = file_menu.addAction('项目另存为…', w.save_project_as)
    w.save_project_action.setShortcut('Ctrl+Shift+S')
    w.save_project_action.setToolTip(tooltip_text('将源视频、动作和设置一起另存到新的项目文件夹，并在副本中继续工作。'))
    file_menu.addSeparator()
    file_menu.addAction('保存为默认设置', w.save_default_settings).setToolTip(tooltip_text('将当前模型选项、动作校正、面部跟踪和资源模式用于新视频及下次启动。裁剪、地面、人物和已打开的项目不变。'))
    file_menu.addAction('恢复默认设置', w.reset_default_settings).setToolTip(tooltip_text('新视频和下次启动恢复使用内置设置，当前设置和已打开项目不变。'))
    file_menu.addSeparator()
    w.export_action = file_menu.addAction('导出…', w.save_fbx)
    w.export_action.setToolTip(tooltip_text('将显示的动作导出为 FBX、BVH 或便携 Blender 项目。可用时，可选当前片段或已勾选人物的所有片段；MAMMA 还支持全场景 Blender 项目。'))
    w.export_preview_action = file_menu.addAction('导出预览…', w.save_preview)
    w.export_preview_action.setToolTip(tooltip_text('按时间轴裁剪范围，把原始视频和当前三维视口并排保存为 MP4；保留当前视角、可见人物、角色和叠加层。可用时保留源音频。'))
    w.export_preview_action.setEnabled(False)
    w.send_maya_action = file_menu.addAction('发送当前源动作到 Maya…', w.send_to_maya)
    w.send_maya_action.setToolTip('自动导出带 T 姿势的 Maya 兼容 FBX，发送到本机指定 Maya 接收面板；不自动写入角色。')
    file_menu.addAction('打开项目文件夹', w.open_folder)
    file_menu.addSeparator()
    file_menu.addAction('设置…', lambda: show_appearance_settings(w))
    file_menu.addSeparator()
    file_menu.addAction('退出', w.close)
    help_menu = w.menuBar().addMenu('帮助')
    w.check_system_action = help_menu.addAction('检查系统', lambda: w.start_jobs([("diagnose", [])]))
    help_menu.addAction('操作说明', lambda: QMessageBox.information(w, '工作台操作说明',
        '空格：播放／暂停；左右方向键：前进／后退一帧。\n'
        'Shift + 左右方向键：前进／后退一秒；Home / End：首帧／末帧。\n\n'
        '三维视口：左键旋转，中键／右键平移，滚轮缩放；点击坐标轴对齐视角。\n'
        '时间轴：拖动片段边缘可裁剪，点击帧标尺或拖动蓝色帧框可跳帧。\n'
        '[ / ]：设置片段起点／终点（含结束帧）；Alt+[ / Alt+]：恢复对应边界。\n'
        '滚轮缩放，中键平移；点击时间轴的「？」查看编辑帮助。\n'
        '播放与重建都使用所选视频片段范围，「重置裁剪」可恢复完整片段。\n\n'
        + ('gvhmr-body 版仅支持 GVHMR 身体动捕，不含手指跟踪。\n' if w.body_only else
           '网格显示当前选中的动作。FlowHMR 与 ExMR 可直接跟踪手指，GVHMR 需选配 HandFlow。\n') +
        '用「文件 → 导出」将当前动作保存为 FBX、BVH 或便携 Blender 项目。'))

    menu_help = {
        '打开视频…': '选择用于生成动作的视频。',
        '打开项目…': '打开已保存的动作和设置，无需重新处理视频。',
        '打开项目文件夹': '用文件资源管理器打开当前项目目录。',
        '设置…': '设置主题和界面缩放比例。',
        '退出': '关闭 RGB MoCap。',
        '检查系统': '检查硬件及必要的软件，并在控制台显示结果。',
        '操作说明': '查看键盘快捷键和工作台操作说明。',
    }
    for menu in (file_menu, help_menu):
        menu.setToolTipsVisible(True)
        for action in menu.actions():
            if action.text() in menu_help:
                action.setToolTip(tooltip_text(menu_help[action.text()]))
