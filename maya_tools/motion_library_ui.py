# -*- coding: utf-8 -*-
"""Read-only Qt chooser for the local RGBMoCap FBX library."""
from __future__ import unicode_literals

try:
    from PySide2 import QtCore, QtWidgets
except ImportError:
    from PySide6 import QtCore, QtWidgets


class _LibraryDialog(QtWidgets.QDialog):
    def __init__(self, parent, library, root):
        super(_LibraryDialog, self).__init__(parent)
        lookup = library.__getitem__ if isinstance(library, dict) else lambda name: getattr(library, name)
        self._list_entries = lookup('list_entries')
        self._get_entry = lookup('get_entry')
        self._error = lookup('LibraryError')
        self._root = root
        self._entries = []
        self._visible = []
        self._read_error = None
        self.entry = None

        self.setObjectName('rgbMocapMotionLibrary')
        self.setWindowTitle('本机动作库')
        self.resize(480, 380)
        layout = QtWidgets.QVBoxLayout(self)
        self.search = QtWidgets.QLineEdit()
        self.search.setAccessibleName('搜索动作名称')
        self.search.setPlaceholderText('按名称搜索动作…')
        self.search.setClearButtonEnabled(True)
        layout.addWidget(self.search)
        self.listing = QtWidgets.QListWidget()
        self.listing.setAccessibleName('已收藏动作')
        layout.addWidget(self.listing, 1)
        self.detail = QtWidgets.QLabel()
        self.detail.setTextFormat(QtCore.Qt.PlainText)
        self.detail.setWordWrap(True)
        layout.addWidget(self.detail)
        self.status = QtWidgets.QLabel()
        self.status.setTextFormat(QtCore.Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        actions = QtWidgets.QHBoxLayout()
        actions.addStretch()
        self.open_button = QtWidgets.QPushButton('打开所选动作')
        self.open_button.setAutoDefault(False)
        cancel = QtWidgets.QPushButton('取消')
        cancel.setAutoDefault(False)
        actions.addWidget(self.open_button)
        actions.addWidget(cancel)
        layout.addLayout(actions)

        self.search.textChanged.connect(self._filter)
        self.listing.currentRowChanged.connect(self._update_selection)
        self.listing.itemDoubleClicked.connect(self._open)
        self.open_button.clicked.connect(self._open)
        cancel.clicked.connect(self.reject)
        self._reload()
        self.search.setFocus()

    def _reload(self):
        self._read_error = None
        try:
            self._entries = self._list_entries(root=self._root)
        except self._error as exc:
            self._entries = []
            self._read_error = '无法读取本机动作库：{0}'.format(exc)
        self._filter()

    def _selected(self):
        index = self.listing.currentRow()
        return self._visible[index] if 0 <= index < len(self._visible) else None

    def _filter(self, *_args):
        previous = self._selected()
        needle = self.search.text().strip().lower()
        self._visible = [row for row in self._entries if needle in row['label'].lower()]
        self.listing.blockSignals(True)
        try:
            self.listing.clear()
            self.listing.addItems([row['label'] for row in self._visible])
            if self._visible:
                selected = next((i for i, row in enumerate(self._visible)
                                 if previous and row['id'] == previous['id']), 0)
                self.listing.setCurrentRow(selected)
        finally:
            self.listing.blockSignals(False)
        if self._read_error:
            self.status.setText(self._read_error)
        elif not self._entries:
            self.status.setText('没有可用的收藏。可在主面板点击「收藏当前动作」。')
        elif not self._visible:
            self.status.setText('没有匹配的动作。')
        else:
            self.status.setText('显示 {0} / {1} 个动作 · 打开不会修改库中的 FBX。'.format(
                len(self._visible), len(self._entries)))
        self._update_selection()

    def _update_selection(self, *_args):
        row = self._selected()
        self.open_button.setEnabled(row is not None)
        if row is None:
            self.detail.clear()
            return
        trim = row['trim_seconds']
        text = ('保留范围（源时间）：{0:.9g} 至 {1:.9g} 秒'.format(*trim)
                if trim is not None else '保留范围：全段')
        self.detail.setText('{0}  ·  编号 {1}'.format(text, row['id'][:8]))

    def _open(self, *_args):
        row = self._selected()
        if row is None:
            return
        try:
            self.entry = self._get_entry(row['id'], root=self._root)
        except self._error as exc:
            self.status.setText('无法打开动作：{0}'.format(exc))
            return
        if self.entry is None:
            self._reload()
            if not self._read_error:
                self.status.setText('所选动作已不可用。请重新选择。')
            return
        self.accept()


def choose_entry(parent, library, root=None):
    """Return a freshly validated row or None; never import or modify assets.

    ``library`` can be the module or Maya's path-loaded sibling scope dict.
    """
    dialog = _LibraryDialog(parent, library, root)
    try:
        run = getattr(dialog, 'exec', None) or dialog.exec_
        return dialog.entry if run() == QtWidgets.QDialog.Accepted else None
    finally:
        dialog.deleteLater()
