"""The Services and Startup apps tabs."""
import subprocess

from PySide6.QtCore import QProcess, QSortFilterProxyModel, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QHBoxLayout,
                               QHeaderView, QLineEdit, QMenu, QMessageBox,
                               QPlainTextEdit, QPushButton, QTableView, QVBoxLayout,
                               QWidget)

import services


class ListPage(QWidget):
    """A searchable table with a right-click menu."""

    def __init__(self, headers, widths):
        super().__init__()
        self.entries = []
        layout = QVBoxLayout(self)
        self.bar = QHBoxLayout()
        search = QLineEdit(placeholderText="Search")
        search.setClearButtonEnabled(True)
        self.bar.addWidget(search, 1)
        refresh = QPushButton(QIcon.fromTheme("view-refresh"), "Refresh")
        refresh.clicked.connect(self.reload)
        self.bar.addWidget(refresh)
        layout.addLayout(self.bar)

        self.model = QStandardItemModel(0, len(headers))
        self.model.setHorizontalHeaderLabels(headers)
        self.proxy = QSortFilterProxyModel()
        self.proxy.setSourceModel(self.model)
        self.proxy.setFilterKeyColumn(-1)
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.proxy.setSortCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        search.textChanged.connect(self.proxy.setFilterFixedString)

        t = self.table = QTableView()
        t.setModel(self.proxy)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setAlternatingRowColors(True)
        t.setShowGrid(False)
        t.verticalHeader().hide()
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        t.horizontalHeader().setStretchLastSection(True)
        for i, width in enumerate(widths):
            t.setColumnWidth(i, width)
        t.setSortingEnabled(True)
        t.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        t.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        t.customContextMenuRequested.connect(self.open_menu)
        layout.addWidget(t)

    def fill(self, entries, cells):
        self.entries = entries
        self.model.removeRows(0, self.model.rowCount())
        for n, entry in enumerate(entries):
            items = [QStandardItem(str(v)) for v in cells(entry)]
            items[0].setData(n, Qt.ItemDataRole.UserRole)
            self.model.appendRow(items)

    def open_menu(self, pos):
        index = self.table.indexAt(pos)
        if not index.isValid():
            return
        self.table.selectRow(index.row())
        n = index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        menu = QMenu(self)
        self.build_menu(menu, self.entries[n])
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def add(self, menu, theme, label, slot, enabled=True):
        action = menu.addAction(QIcon.fromTheme(theme), label)
        action.setEnabled(enabled)
        action.triggered.connect(lambda _=False: slot())


class ServicesPage(ListPage):
    def __init__(self):
        super().__init__(["Service", "State", "Detail", "Startup", "Description"],
                         [280, 90, 90, 90])
        self.user = QCheckBox("My user services")
        self.user.toggled.connect(self.reload)
        self.bar.insertWidget(1, self.user)

    def reload(self, *_):
        try:
            found = services.list_services(self.user.isChecked())
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            QMessageBox.warning(self, "Services", f"Could not list services:\n{e}")
            return
        self.fill(found, lambda s: (s["name"], s["active"], s["sub"],
                                    s["startup"], s["description"]))

    def build_menu(self, menu, s):
        user, name = self.user.isChecked(), s["name"]
        running = s["active"] == "active"
        for theme, verb, enabled in (
                ("media-playback-start", "start", not running),
                ("media-playback-stop", "stop", running),
                ("view-refresh", "restart", running),
                ("dialog-ok", "enable", s["startup"] == "disabled"),
                ("dialog-cancel", "disable", s["startup"] == "enabled")):
            self.add(menu, theme, verb.title(),
                     lambda v=verb: self.control(v, name, user), enabled)
        menu.addSeparator()
        self.add(menu, "text-x-log", "View log", lambda: self.show_log(name, user))

    def control(self, verb, name, user):
        if verb in ("stop", "restart", "disable") and QMessageBox.question(
                self, "Confirm", f"{verb.title()} {name}?"
        ) != QMessageBox.StandardButton.Yes:
            return
        job = QProcess(self)

        def done(code, _status):
            if code:
                error = bytes(job.readAllStandardError()).decode(errors="replace")
                QMessageBox.warning(self, "Services", error or f"Could not {verb} {name}")
            job.deleteLater()
            self.reload()

        job.finished.connect(done)
        # systemctl asks polkit for the password itself when it is needed
        job.start("systemctl", [*services.scope(user), verb, name])

    def show_log(self, name, user):
        try:
            result = subprocess.run(
                ["journalctl", *services.scope(user), "-u", name, "-n", "300", "--no-pager"],
                capture_output=True, text=True, errors="replace", timeout=10)
            text = result.stdout or result.stderr or "No log entries."
        except (OSError, subprocess.SubprocessError) as e:
            text = str(e)
        dialog = QDialog(self, windowTitle=f"Log: {name}")
        dialog.resize(900, 520)
        view = QPlainTextEdit(text, readOnly=True)
        view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        QVBoxLayout(dialog).addWidget(view)
        view.verticalScrollBar().setValue(view.verticalScrollBar().maximum())
        dialog.exec()


class StartupPage(ListPage):
    def __init__(self):
        super().__init__(["Name", "Status", "Command"], [280, 100])

    def reload(self, *_):
        self.fill(services.list_autostart(), lambda a: (
            a["name"], "Enabled" if a["enabled"] else "Disabled", a["command"]))
        for row in range(self.model.rowCount()):
            item = self.model.item(row, 0)
            entry = self.entries[item.data(Qt.ItemDataRole.UserRole)]
            item.setIcon(QIcon.fromTheme(entry["icon"]))

    def build_menu(self, menu, a):
        label = "Disable" if a["enabled"] else "Enable"
        theme = "dialog-cancel" if a["enabled"] else "dialog-ok"
        self.add(menu, theme, label, lambda: self.toggle(a))
        self.add(menu, "folder-open", "Open file location", lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(a["path"].parent))))

    def toggle(self, entry):
        try:
            services.set_autostart(entry, not entry["enabled"])
        except OSError as e:
            QMessageBox.warning(self, "Startup apps", str(e))
        self.reload()
