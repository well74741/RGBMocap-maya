"""Application appearance and installation-local preferences."""
import re

from PySide6.QtCore import QLocale, Qt
from PySide6.QtGui import QColor, QFont, QPalette, QFontDatabase
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox,
    QFormLayout, QMessageBox, QVBoxLayout, QWidget)
from .paths import ROOT

STYLE = """
QWidget { color:#e8edf5; font-size:14px; }
QMainWindow,QDialog { background:#151a23; }
QFrame#workspaceBar { background:#202938; border:1px solid #39465a; border-radius:7px; }
QLabel#brand { font-size:20px; font-weight:700; color:#f6f8fc; }
QLabel#sectionTitle { font-size:16px; font-weight:700; color:#f6f8fc; }
QLabel#workspaceTag { color:#aacbff; font-weight:600; }
QLabel#muted { color:#b3bed0; }
QLabel#clipRange { color:#aacbff; font-weight:600; }
QLabel#status { color:#c2cede; padding:4px 6px; }
QLabel#taskInfo { color:#aacbff; padding:4px 6px; }
QFrame#editor { background:#202938; border:1px solid #39465a; border-radius:6px; }
QWidget#editorHeader { background:#263143; border-bottom:1px solid #39465a; }
QWidget#clipControls { background:#202938; border-bottom:1px solid #39465a; }
QTabWidget#peopleTabs::pane { background:#202938; border:0; }
QTabWidget#peopleTabs QTabBar::tab, QTabBar#modelManagerTabs::tab { background:#263143; border:1px solid #415069; padding:6px 11px; }
QTabWidget#peopleTabs QTabBar::tab:!selected:hover, QTabBar#modelManagerTabs::tab:!selected:hover { background:#34435b; }
QTabWidget#peopleTabs QTabBar::tab:selected, QTabBar#modelManagerTabs::tab:selected { background:#3564ad; border-color:#75a5ed; color:white; }
QGroupBox { border:1px solid #39465a; border-radius:5px; margin-top:20px; padding:10px 9px 8px; font-weight:600; }
QGroupBox::title { subcontrol-origin:margin; left:8px; padding:0 4px; color:#e8edf5; }
QPushButton,QToolButton { background:#303d53; border:1px solid #415069; border-radius:5px; padding:5px 10px; }
QPushButton:hover,QToolButton:hover { background:#34435b; border-color:#75a5ed; }
QPushButton:pressed,QToolButton:pressed { background:#202938; }
QPushButton:disabled,QToolButton:disabled { color:#8793a5; background:#263143; border-color:#39465a; }
QPushButton#primary { background:#3564ad; border-color:#75a5ed; color:white; font-weight:700; padding:8px 10px; }
QPushButton#primary:hover { background:#3d70bb; }
QPushButton#primary:disabled { color:#8793a5; background:#263143; border-color:#39465a; }
QPushButton#transport { padding:4px 6px; min-width:20px; }
QPushButton#transport:checked { background:#3564ad; border-color:#75a5ed; color:white; }
QPushButton#transport:checked:hover { background:#3d70bb; }
QComboBox,QAbstractSpinBox,QLineEdit { background:#202938; border:1px solid #415069; border-radius:5px; padding:3px 6px; min-height:22px; }
QComboBox:hover,QAbstractSpinBox:hover,QLineEdit:hover { border-color:#75a5ed; }
QPushButton:focus,QToolButton:focus,QComboBox:focus,QAbstractSpinBox:focus,QLineEdit:focus { border-color:#75a5ed; }
QComboBox QAbstractItemView { background:#263143; selection-background-color:#3564ad; }
QCheckBox { spacing:7px; }
QCheckBox::indicator,QListWidget#peopleList::indicator,QListWidget#streamPeopleList::indicator { width:16px; height:16px; border:1px solid #8793a5; border-radius:3px; background:#202938; }
QCheckBox::indicator:hover,QListWidget#peopleList::indicator:hover,QListWidget#streamPeopleList::indicator:hover { border-color:#75a5ed; background:#34435b; }
QCheckBox::indicator:checked,QListWidget#peopleList::indicator:checked,QListWidget#streamPeopleList::indicator:checked { border-color:#75a5ed; background:#3564ad; image:url("CHECK_ICON"); }
QCheckBox::indicator:disabled,QListWidget#peopleList::indicator:disabled,QListWidget#streamPeopleList::indicator:disabled { border-color:#8793a5; background:#263143; }
QCheckBox::indicator:checked:disabled,QListWidget#peopleList::indicator:checked:disabled,QListWidget#streamPeopleList::indicator:checked:disabled { background:#415069; image:url("CHECK_ICON"); }
QListWidget#peopleList::item,QListWidget#streamPeopleList::item { min-height:30px; }
QProgressBar { background:#263143; border:0; height:4px; }
QProgressBar::chunk { background:#75a5ed; }
QTextEdit,QTableWidget { background:#19212e; border:1px solid #39465a; selection-background-color:#3564ad; }
QTextEdit { font-family:Consolas; font-size:13px; }
QHeaderView::section { background:#263143; border:0; padding:7px; font-weight:600; }
QMenuBar { background:#1a2230; border-bottom:1px solid #39465a; }
QMenuBar::item { padding:5px 11px; }
QMenuBar::item:selected,QMenu::item:selected { background:#3564ad; color:white; }
QMenu { background:#263143; border:1px solid #415069; padding:5px; }
QMenu::item { padding:6px 22px; }
QSplitter::handle { background:#151a23; }
QSplitter::handle:hover { background:#415069; }
QScrollArea { background:#202938; border:0; }
QWidget#modelSidebar,QStackedWidget#modelPages,QWidget[motion_tool],
QWidget#modelSettingsViewport,QFrame#modelActions { background:#202938; }
QFrame#modelActions { border-top:1px solid #39465a; }
QWidget#modelSidebar QGroupBox { background:#263143; }
QScrollBar:vertical { width:12px; background:#202938; }
QScrollBar::handle:vertical { background:#53637c; border-radius:5px; min-height:28px; }
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical { height:0; }
QToolTip { background:#202938; color:#f6f8fc; border:1px solid #53637c; padding:6px; }
"""


# Keep the workspace geometry shared across themes. Legacy paint tokens
# remain mapped for the viewport, help and contact overlays.
LIGHT_COLORS = {
    '#e8edf5': '#243149', '#151a23': '#e9eef6', '#202938': '#ffffff',
    '#39465a': '#c3cede', '#f6f8fc': '#142645', '#aacbff': '#234f88',
    '#b3bed0': '#4a5b72', '#c2cede': '#3d506b', '#263143': '#edf3fa',
    '#415069': '#a4b5ca', '#34435b': '#ddeafb', '#3564ad': '#265a9c',
    '#75a5ed': '#3974bc', '#303d53': '#e5edfa', '#8793a5': '#54667d',
    '#3d70bb': '#326bb2', '#19212e': '#f8fafd', '#1a2230': '#f1f5fb',
    '#53637c': '#a3b4cb',
    '#d5d5d5': '#222b35', '#252525': '#f5f6f8', '#ededed': '#17202a',
    '#a0a0a0': '#556271', '#b8b8b8': '#43515e', '#b9d9ff': '#245786',
    '#303030': '#f1f3f6', '#191919': '#c2cad3', '#292929': '#e9edf2',
    '#454545': '#e3e8ee', '#477bb7': '#2866a3', '#37689d': '#205588',
    '#202020': '#d1d8e0', '#c5c5c5': '#364452', '#242424': '#ffffff',
    '#555555': '#c4d2e1', '#333333': '#e5ebf2', '#747474': '#626e79',
    '#353535': '#edf0f3', '#548dce': '#3579b9', '#737373': '#627789',
    '#949494': '#8595a5', '#d8e9ff': '#47729b', '#404c59': '#e0ebf7',
    '#c7ddf6': '#174674', '#666666': '#a9b2bc', '#658fbd': '#397eb9',
    '#181818': '#c0c9d3', '#222222': '#ebeff3', '#171717': '#bfc8d2',
    '#eeeeee': '#24313d', '#8ed2ff': '#125594', '#ffb45c': '#8a4809',
    '#f2b899': '#8c351c', '#303f50': '#dce9f7',
    '#999999': '#52616e', '#b3b3b3': '#42505c', '#aaaaaa': '#475663',
    '#b1b9c1': '#314c64', '#aebeb4': '#345846', '#a6bed5': '#426e96',
    '#74a6e0': '#2866a3', '#777777': '#5b6874', '#d9e8fa': '#284e74',
    '#383838': '#e6eaf0', '#515151': '#afbcca', '#bebebe': '#495768',
    '#bcbcbc': '#465565', '#afbdd2': '#445b72', '#dddddd': '#354a5f',
    '#dedede': '#24384c', '#a8a8a8': '#4c5b6a', '#e0b06c': '#824508',
    '#ffcc82': '#864404', '#e8c38d': '#895018',
}
LIGHT_STYLE = """
QPushButton,QComboBox,QAbstractSpinBox { border-color:#aab6c2; }
QPushButton:hover { background:#d5e2ef; }
QPushButton:pressed { background:#c3d4e5; }
QPushButton:disabled { border-color:#cbd2da; }
QMenuBar::item:selected,QMenu::item:selected { color:#ffffff; }
QComboBox QAbstractItemView,QTextEdit,QTableWidget { selection-color:#ffffff; }
"""

DEFAULT_THEME = 'dark'
DEFAULT_SCALE = 100
UI_SCALES = (75, 90, 100, 110, 125, 150, 175, 200)
THEMES = (('深色', 'dark'), ('浅色', 'light'))


def load_appearance():
    from .resource_safety import path, read_settings

    try:
        settings = read_settings(path())
    except (OSError, ValueError):
        return DEFAULT_THEME, DEFAULT_SCALE
    theme = settings.get('ui_theme')
    scale = settings.get('ui_scale')
    return (
        theme if theme in ('dark', 'light') else DEFAULT_THEME,
        scale if type(scale) is int and scale in UI_SCALES else DEFAULT_SCALE,
    )


def current_appearance():
    app = QApplication.instance()
    if app is None:
        return DEFAULT_THEME, DEFAULT_SCALE
    return app.property('uiTheme') or DEFAULT_THEME, app.property('uiScale') or DEFAULT_SCALE


def ui_px(pixels):
    return round(pixels * current_appearance()[1] / 100)


def is_light_theme():
    return current_appearance()[0] == 'light'


def theme_color(color, light=None):
    return (light or LIGHT_COLORS.get(color.lower(), color)) if is_light_theme() else color


def themed_colors(text):
    if not is_light_theme():
        return text
    return re.sub(r'#[0-9a-fA-F]{6}\b', lambda match: LIGHT_COLORS.get(match[0].lower(), match[0]), text)


def appearance_style(style):
    scale = current_appearance()[1]
    style = themed_colors(style)
    if scale == DEFAULT_SCALE:
        return style
    return re.sub(r'([1-9]\d*)px\b', lambda match: f'{max(1, round(int(match[1]) * scale / 100))}px', style)


def set_appearance_style(widget, style):
    widget.setProperty('baseAppearanceStyle', style)
    widget.setStyleSheet(appearance_style(style))


def show_dialog_warning(parent, title, text):
    warning = QMessageBox(QMessageBox.Icon.Warning, title, text, QMessageBox.StandardButton.Ok, parent)
    warning.setTextFormat(Qt.TextFormat.PlainText)
    warning.button(QMessageBox.StandardButton.Ok).setText('确定')
    warning.exec()


class AppearanceDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('设置')
        self.theme = QComboBox()
        for label, value in THEMES:
            self.theme.addItem(label, value)
        self.scale = QComboBox()
        for value in UI_SCALES:
            self.scale.addItem(f'{value}%', value)
        self.scale.setToolTip('在系统显示缩放的基础上，调整文字、按钮和面板的大小。')

        form = QFormLayout()
        form.addRow('主题', self.theme)
        form.addRow('界面缩放', self.scale)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('确定')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('取消')
        self.default_button = buttons.addButton('恢复默认设置', QDialogButtonBox.ButtonRole.ResetRole)
        self.default_button.clicked.connect(lambda: self.set_choices(DEFAULT_THEME, DEFAULT_SCALE))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.set_choices(*load_appearance())

    def set_choices(self, theme, scale):
        self.theme.setCurrentIndex(self.theme.findData(theme))
        self.scale.setCurrentIndex(self.scale.findData(scale))

    def accept(self):
        from .resource_safety import update

        values = (self.theme.currentData(), self.scale.currentData())
        if values != load_appearance():
            try:
                update({'ui_theme': values[0], 'ui_scale': values[1]})
            except (OSError, ValueError) as error:
                show_dialog_warning(self, '设置', f'无法保存设置。\n{error}')
                return
        super().accept()


def configure_application(app, theme=DEFAULT_THEME, scale=DEFAULT_SCALE):
    QLocale.setDefault(QLocale(QLocale.English, QLocale.UnitedStates))
    app.setStyle("Fusion")
    # Bundled OFL font also works in the offscreen renderer without system fonts.
    font_id = QFontDatabase.addApplicationFont(str(ROOT / "assets/fonts/NotoSansKR.ttf"))
    bundled = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
    available = set(QFontDatabase.families())
    font = QFont()
    families = [name for name in ('Microsoft YaHei UI', 'Microsoft YaHei', 'Noto Sans CJK SC') if name in available]
    font.setFamilies(families + (bundled or ['Segoe UI']))
    app.setFont(font)
    apply_appearance(app, theme, scale)


def apply_appearance(app, theme, scale):
    app.setProperty('uiTheme', theme)
    app.setProperty('uiScale', scale)
    font = app.font()
    font.setPointSizeF(10.5 * scale / 100)
    app.setFont(font)
    palette = app.style().standardPalette()
    for role, color in ((QPalette.Window, "#202938"), (QPalette.WindowText, "#e8edf5"),
                        (QPalette.Base, "#19212e"), (QPalette.AlternateBase, "#263143"),
                        (QPalette.Text, "#e8edf5"), (QPalette.Button, "#303d53"),
                        (QPalette.ButtonText, "#e8edf5"), (QPalette.Highlight, "#3564ad"),
                        (QPalette.HighlightedText, "#ffffff")):
        palette.setColor(role, QColor(theme_color(color)))
    if theme == "light":
        palette.setColor(QPalette.Link, QColor(theme_color("#8ed2ff")))
    app.setPalette(palette)
    style = appearance_style(STYLE) + (LIGHT_STYLE if theme == "light" else "")
    app.setStyleSheet(style.replace('CHECK_ICON',(ROOT/'assets/icons/check.svg').as_posix()))
    for widget in app.allWidgets():
        style = widget.property('baseAppearanceStyle')
        if style:
            widget.setStyleSheet(appearance_style(style))
        QWidget.update(widget)
