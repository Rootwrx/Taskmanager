#!/usr/bin/env python3
"""Qt task manager for Linux: htop's data, Windows Task Manager's feel."""
import csv
import getpass
import os
import shlex
import shutil
import signal
import sys
import textwrap
import time
from collections import deque
from datetime import datetime
from urllib.parse import quote_plus

import psutil
from PySide6.QtCore import (QAbstractTableModel, QModelIndex, QPointF, QProcess,
                            QRectF, QSettings, Qt, QTimer, QUrl)
from PySide6.QtGui import (QAction, QActionGroup, QColor, QDesktopServices, QFont, QIcon,
                           QKeySequence, QLinearGradient, QPainter, QPainterPath, QPalette,
                           QPen,
                           QShortcut)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QDialog,
                               QDialogButtonBox, QFileDialog, QGridLayout,
                               QInputDialog, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
                               QPlainTextEdit, QPushButton, QTableView, QTabWidget,
                               QToolButton, QVBoxLayout, QWidget)

import pages
import sysmon

# Hues for graph lines only. Everything else comes from the desktop theme.
BLUE, GREEN, PURPLE, ORANGE = "#3daee9", "#27ae60", "#9b59b6", "#f67400"


def faded(color, alpha):
    c = QColor(color)
    c.setAlpha(alpha)
    return c


def icon(name):
    return QIcon.fromTheme(name)


# (title, Row attribute, width)
COLUMNS = [("Name", "name", 260), ("PID", "pid", 75), ("User", "user", 100),
           ("Status", "status", 90), ("CPU %", "cpu", 80), ("Memory", "mem", 95),
           ("Disk /s", "disk", 95), ("Threads", "threads", 75), ("Nice", "nice", 55),
           ("Command", "command", 400)]
NUMERIC = {"pid", "cpu", "mem", "disk", "threads", "nice"}


class ProcessModel(QAbstractTableModel):
    def __init__(self):
        super().__init__()
        self.all_rows, self.rows = [], []
        self.sort_key, self.reverse = "cpu", True
        self.text, self.tree, self.per_core = "", False, False
        self.mine, self.me = False, getpass.getuser()
        self.ncpu = psutil.cpu_count() or 1
        self.total_mem = psutil.virtual_memory().total

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section][0]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row, key = self.rows[index.row()], COLUMNS[index.column()][1]
        cpu = row.cpu if self.per_core else row.cpu / self.ncpu
        if role == Qt.ItemDataRole.DisplayRole:
            if key == "cpu":
                return f"{cpu:.1f}"
            if key == "mem":
                return sysmon.human(row.mem)
            if key == "disk":
                return sysmon.human(row.disk) if row.disk else "-"
            if key == "name" and self.tree and row.depth:
                return "    " * (row.depth - 1) + "└─ " + row.name
            return str(getattr(row, key))
        if role == Qt.ItemDataRole.TextAlignmentRole and key in NUMERIC:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.BackgroundRole:   # Task Manager heat map
            share = {"cpu": row.cpu / self.ncpu / 25,
                     "mem": row.mem / self.total_mem * 8,
                     "disk": row.disk / 20e6}.get(key)
            if share and share > 0.02:
                # solid mix with the theme background: translucent fills can
                # pile up on repaint with some styles
                base = QApplication.palette().color(QPalette.ColorRole.Base)
                heat, mix = QColor(255, 150, 50), min(share, 1) * 0.55
                return QColor(*(round(b + (h - b) * mix) for b, h in
                                zip(base.getRgb()[:3], heat.getRgb()[:3])))
        if role == Qt.ItemDataRole.ToolTipRole and key in ("name", "command"):
            return textwrap.fill(row.command or row.name, width=70, max_lines=4,
                                 placeholder=" …")
        return None

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        self.sort_key = COLUMNS[column][1]
        self.reverse = order == Qt.SortOrder.DescendingOrder
        self.refresh()

    def refresh(self, rows=None):
        """Re-order rows while keeping the selection on the same processes."""
        if rows is not None:
            self.all_rows = rows
        self.layoutAboutToBeChanged.emit()
        old = self.persistentIndexList()
        ids = [(self.rows[i.row()].proc, i.column()) for i in old]
        shown = [r for r in self.all_rows if not self.mine or r.user == self.me]
        self.rows = sysmon.arrange(shown, self.sort_key, self.reverse,
                                   self.text, self.tree)
        where = {r.proc: n for n, r in enumerate(self.rows)}  # PID + start time
        self.changePersistentIndexList(
            old, [self.index(where[p], c) if p in where else QModelIndex() for p, c in ids])
        self.layoutChanged.emit()


class Graph(QWidget):
    def __init__(self, title, color, maximum=100):
        super().__init__()
        self.title, self.color, self.maximum = title, QColor(color), maximum
        self.values = deque([0.0] * 60, maxlen=60)
        self.caption = ""
        self.setMinimumHeight(150)

    def push(self, value, caption):
        self.values.append(value)
        self.caption = caption
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.PenStyle.NoPen)
        text = self.palette().color(QPalette.ColorRole.Text)
        p.setBrush(self.palette().base())
        p.drawRoundedRect(box, 12, 12)
        plot = box.adjusted(12, 36, -12, -10)
        p.setPen(QPen(faded(text, 30), 1))
        for i in range(5):
            y = plot.top() + plot.height() * i / 4
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
        top = self.maximum or max(max(self.values) * 1.2, 1024)  # 0 = auto scale
        step = plot.width() / (len(self.values) - 1)
        line = QPainterPath()
        for i, v in enumerate(self.values):
            pt = QPointF(plot.left() + i * step,
                         plot.bottom() - min(v / top, 1) * plot.height())
            line.moveTo(pt) if i == 0 else line.lineTo(pt)
        area = QPainterPath(line)
        area.lineTo(plot.bottomRight())
        area.lineTo(plot.bottomLeft())
        area.closeSubpath()
        fill = QLinearGradient(plot.topLeft(), plot.bottomLeft())
        c = QColor(self.color)
        c.setAlpha(130)
        fill.setColorAt(0, c)
        c.setAlpha(5)
        fill.setColorAt(1, c)
        p.fillPath(area, fill)
        p.setPen(QPen(self.color, 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(line)
        head = box.adjusted(14, 8, -14, 0)
        p.setFont(QFont(self.font().family(), 11, QFont.Weight.Bold))
        p.setPen(text)
        p.drawText(head, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, self.title)
        p.setFont(self.font())
        p.setPen(self.color)
        p.drawText(head, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop, self.caption)


class CoreBars(QWidget):
    """htop-style meter for each CPU thread."""
    COLS = 4

    def __init__(self):
        super().__init__()
        self.values = [0.0] * (psutil.cpu_count() or 1)
        rows = -(-len(self.values) // self.COLS)
        self.setMinimumHeight(rows * 22)

    def push(self, values):
        self.values = values
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = self.width() / self.COLS
        for i, v in enumerate(self.values):
            x, y = (i % self.COLS) * width, (i // self.COLS) * 22
            text = self.palette().color(QPalette.ColorRole.WindowText)
            p.setPen(text)
            p.drawText(QRectF(x, y, 34, 18), Qt.AlignmentFlag.AlignVCenter, str(i))
            bar = QRectF(x + 34, y + 3, max(width - 100, 10), 12)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(faded(text, 35))
            p.drawRoundedRect(bar, 6, 6)
            p.setBrush(self.palette().highlight() if v < 85 else QColor("#da4453"))
            if v >= 1:
                p.drawRoundedRect(QRectF(bar.x(), bar.y(), bar.width() * v / 100, 12), 6, 6)
            p.setPen(text)
            p.drawText(QRectF(bar.right() + 8, y, 50, 18),
                       Qt.AlignmentFlag.AlignVCenter, f"{v:.0f}%")


class TaskManager(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Task Manager")
        self.resize(1200, 760)
        self.sampler, self.model = sysmon.Sampler(), ProcessModel()
        self.last = time.monotonic()
        self.last_disk = psutil.disk_io_counters()
        self.last_net = psutil.net_io_counters()
        self.jobs = []
        self.settings = QSettings("taskman", "taskman")

        tabs = QTabWidget()
        tabs.addTab(self.build_processes(), "Processes")
        tabs.addTab(self.build_performance(), "Performance")
        startup, units = pages.StartupPage(), pages.ServicesPage()
        tabs.addTab(startup, "Startup apps")
        tabs.addTab(units, "Services")
        tabs.currentChanged.connect(   # load these only when they are opened
            lambda i: tabs.widget(i).reload() if tabs.widget(i) in (startup, units) else None)
        self.setCentralWidget(tabs)
        self.summary = QLabel()
        self.statusBar().addWidget(self.summary)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.tick()
        speed = int(self.settings.value("speed", 1500))
        if speed:
            self.timer.start(speed)
        if self.settings.value("geometry"):
            self.restoreGeometry(self.settings.value("geometry"))
        QShortcut(QKeySequence("Ctrl+N"), self, self.run_new)
        QShortcut(QKeySequence("Ctrl+E"), self, self.export)

    # ---------- layout ----------
    def build_processes(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        bar = QHBoxLayout()
        self.search = QLineEdit(placeholderText="Search name, command, user or PID  (Ctrl+F)")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.on_search)
        bar.addWidget(self.search, 1)

        view = QToolButton(text="View")
        view.setIcon(icon("view-list-tree"))
        view.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        view.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self)
        toggles = []
        for label, attr in (("Process tree", "tree"), ("Per-core CPU % (like htop)", "per_core"),
                            ("My processes only", "mine")):
            act = menu.addAction(label)
            act.setCheckable(True)
            act.toggled.connect(lambda on, a=attr: self.set_option(a, on))
            toggles.append((act, attr))
        speed = menu.addMenu("Update speed")
        group = QActionGroup(self)
        for label, ms in (("High", 750), ("Normal", 1500), ("Low", 4000), ("Paused", 0)):
            act = speed.addAction(label)
            act.setCheckable(True)
            act.setChecked(ms == int(self.settings.value("speed", 1500)))
            group.addAction(act)
            act.triggered.connect(lambda _, m=ms: self.set_speed(m))
        view.setMenu(menu)
        bar.addWidget(view)

        for theme, label, slot in (("system-run", "Run new task", self.run_new),
                                   ("document-export", "Export", self.export)):
            button = QPushButton(icon(theme), label)
            button.clicked.connect(lambda _=False, f=slot: f())
            bar.addWidget(button)

        self.end_button = QPushButton(icon("process-stop"), "End task", enabled=False)
        self.end_button.clicked.connect(lambda: self.end(self.selected()))
        bar.addWidget(self.end_button)
        layout.addLayout(bar)

        t = self.table = QTableView()
        t.setModel(self.model)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        t.setAlternatingRowColors(True)
        t.setShowGrid(False)
        t.setWordWrap(False)
        t.verticalHeader().hide()
        t.verticalHeader().setDefaultSectionSize(28)
        head = t.horizontalHeader()
        head.setSectionsMovable(True)
        head.setStretchLastSection(True)
        head.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for i, (_, _, width) in enumerate(COLUMNS):
            t.setColumnWidth(i, width)
        head.setSortIndicator(4, Qt.SortOrder.DescendingOrder)
        t.setSortingEnabled(True)
        head.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        head.customContextMenuRequested.connect(self.column_menu)
        t.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        t.customContextMenuRequested.connect(self.process_menu)
        t.doubleClicked.connect(lambda i: self.properties(self.model.rows[i.row()].proc))
        t.selectionModel().selectionChanged.connect(
            lambda *_: self.end_button.setEnabled(bool(self.selected())))
        layout.addWidget(t)
        if self.settings.value("columns"):
            head.restoreState(self.settings.value("columns"))
            self.model.sort(head.sortIndicatorSection(), head.sortIndicatorOrder())
        for act, attr in toggles:
            act.setChecked(self.settings.value(attr, False, type=bool))

        QShortcut(QKeySequence("Ctrl+F"), self, self.search.setFocus)
        QShortcut(QKeySequence(Qt.Key.Key_Delete), t, lambda: self.end(self.selected()),
                  context=Qt.ShortcutContext.WidgetShortcut)
        QShortcut(QKeySequence("Shift+Delete"), t,
                  lambda: self.end(self.selected(), force=True),
                  context=Qt.ShortcutContext.WidgetShortcut)
        return page

    def build_performance(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        grid = QGridLayout()
        self.g_cpu, self.g_mem = Graph("CPU", BLUE), Graph("Memory", PURPLE)
        self.g_disk, self.g_net = Graph("Disk", GREEN, 0), Graph("Network", ORANGE, 0)
        for i, g in enumerate((self.g_cpu, self.g_mem, self.g_disk, self.g_net)):
            grid.addWidget(g, i // 2, i % 2)
        layout.addLayout(grid, 1)
        layout.addWidget(QLabel("Logical processors"))
        self.cores = CoreBars()
        layout.addWidget(self.cores)
        self.temps = QLabel(wordWrap=True)
        layout.addWidget(self.temps)
        return page

    # ---------- updates ----------
    def tick(self):
        now = time.monotonic()
        dt, self.last = max(now - self.last, 0.001), now
        rows = self.sampler.sample(dt)
        self.model.refresh(rows)

        cores = psutil.cpu_percent(percpu=True)
        cpu = sum(cores) / len(cores)
        mem, swap = psutil.virtual_memory(), psutil.swap_memory()
        disk, net = psutil.disk_io_counters(), psutil.net_io_counters()
        read = write = 0
        if disk and self.last_disk:
            read = max(0, disk.read_bytes - self.last_disk.read_bytes) / dt
            write = max(0, disk.write_bytes - self.last_disk.write_bytes) / dt
        down = max(0, net.bytes_recv - self.last_net.bytes_recv) / dt
        up = max(0, net.bytes_sent - self.last_net.bytes_sent) / dt
        self.last_disk, self.last_net = disk, net

        load = " ".join(f"{x:.2f}" for x in os.getloadavg())
        uptime = int(time.time() - psutil.boot_time())
        self.g_cpu.push(cpu, f"{cpu:.0f}%   load {load}")
        self.g_mem.push(mem.percent, f"{sysmon.human(mem.total - mem.available)} of "
                        f"{sysmon.human(mem.total)}   swap {sysmon.human(swap.used)}")
        self.g_disk.push(read + write, f"read {sysmon.human(read)}/s   write {sysmon.human(write)}/s")
        self.g_net.push(down + up, f"down {sysmon.human(down)}/s   up {sysmon.human(up)}/s")
        self.cores.push(cores)
        sensors = getattr(psutil, "sensors_temperatures", dict)()
        self.temps.setText("Temperatures:   " + "     ".join(
            f"{chip} {max(x.current for x in found):.0f} °C"
            for chip, found in sensors.items() if found) if sensors else "")
        self.summary.setText(
            f"Processes: {len(rows)}    CPU: {cpu:.0f}%    Memory: {mem.percent:.0f}%    "
            f"Uptime: {uptime // 86400}d {uptime % 86400 // 3600}h {uptime % 3600 // 60}m")

    def set_speed(self, ms):
        self.settings.setValue("speed", ms)
        if ms:
            self.timer.start(ms)
        else:
            self.timer.stop()

    def run_new(self):
        text, ok = QInputDialog.getText(self, "Run new task", "Command:")
        if not ok or not text.strip():
            return
        try:
            program, *args = shlex.split(text)
        except ValueError as e:
            QMessageBox.warning(self, "Run new task", str(e))
            return
        if not shutil.which(os.path.expanduser(program)):
            QMessageBox.warning(self, "Run new task", f"Command not found: {program}")
            return
        QProcess.startDetached(os.path.expanduser(program), args, os.path.expanduser("~"))

    def export(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export process list", "processes.csv", "CSV files (*.csv)")
        if not path:
            return
        fields = [key for _, key, _ in COLUMNS]
        try:
            with open(path, "w", newline="") as f:
                out = csv.writer(f)
                out.writerow(fields)
                for r in self.model.rows:   # cpu is per core, memory in bytes
                    out.writerow([getattr(r, key) for key in fields])
        except OSError as e:
            QMessageBox.warning(self, "Export", str(e))

    def closeEvent(self, event):
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("columns", self.table.horizontalHeader().saveState())
        for attr in ("tree", "per_core", "mine"):
            self.settings.setValue(attr, getattr(self.model, attr))
        super().closeEvent(event)

    def on_search(self, text):
        self.model.text = text
        self.model.refresh()

    def set_option(self, name, value):
        setattr(self.model, name, value)
        self.model.refresh()

    # ---------- menus ----------
    def selected(self):
        return [self.model.rows[i.row()].proc
                for i in self.table.selectionModel().selectedRows()]

    def column_menu(self, pos):
        menu = QMenu(self)
        for i, (title, _, _) in enumerate(COLUMNS[1:], 1):
            act = menu.addAction(title)
            act.setCheckable(True)
            act.setChecked(not self.table.isColumnHidden(i))
            act.toggled.connect(lambda on, c=i: self.table.setColumnHidden(c, not on))
        menu.exec(self.table.horizontalHeader().mapToGlobal(pos))

    def process_menu(self, pos):
        index = self.table.indexAt(pos)
        if not index.isValid():
            return
        if not self.table.selectionModel().isRowSelected(index.row(), QModelIndex()):
            self.table.selectRow(index.row())
        row = self.model.rows[index.row()]
        procs = self.selected()          # captured now, so refreshes can't change it
        one = len(procs) == 1
        menu = QMenu(self)

        def add(parent, label, slot, shortcut=None, enabled=True, theme=""):
            act = QAction(icon(theme), label, parent)
            if shortcut:
                act.setShortcut(QKeySequence(shortcut))
            act.setEnabled(enabled)
            act.triggered.connect(lambda _=False: slot())
            parent.addAction(act)
            return act

        add(menu, "End task", lambda: self.end(procs), "Del",
            theme="window-close")
        add(menu, "End process tree",
            lambda: self.end(sysmon.with_descendants(procs), force=True), theme="edit-delete")
        add(menu, "Force kill", lambda: self.end(procs, force=True), "Shift+Del",
            theme="process-stop")
        menu.addSeparator()
        add(menu, "Suspend", lambda: self.run(sysmon.send_signal, procs, signal.SIGSTOP), theme="media-playback-pause")
        add(menu, "Resume", lambda: self.run(sysmon.send_signal, procs, signal.SIGCONT), theme="media-playback-start")

        sig_menu = menu.addMenu("Send signal")
        for s in sysmon.SIGNALS:
            add(sig_menu, f"{s.name}  ({int(s)})", lambda s=s: self.confirm_signal(procs, s))

        prio = menu.addMenu("Set priority")
        for label, value in (("Realtime-like (-20)", -20), ("High (-10)", -10),
                             ("Above normal (-5)", -5), ("Normal (0)", 0),
                             ("Below normal (5)", 5), ("Low (19)", 19)):
            act = add(prio, label, lambda v=value: self.run(sysmon.set_nice, procs, v))
            act.setCheckable(True)
            act.setChecked(one and row.nice == value)
        add(menu, "Set affinity…", lambda: self.affinity(procs),
            enabled=hasattr(os, "sched_setaffinity"), theme="cpu")
        menu.addSeparator()

        add(menu, "Open file location", lambda: self.open_location(procs[0]), enabled=one,
            theme="folder-open")
        add(menu, "Search online", lambda: QDesktopServices.openUrl(QUrl(
            "https://duckduckgo.com/?q=" + quote_plus(f"linux process {row.name}"))), enabled=one, theme="edit-find")
        copy = menu.addMenu(icon("edit-copy"), "Copy")
        clip = QApplication.clipboard()
        add(copy, "PID", lambda: clip.setText("\n".join(str(p.pid) for p in procs)))
        add(copy, "Name", lambda: clip.setText(row.name), enabled=one)
        add(copy, "Command line", lambda: clip.setText(row.command), enabled=one)
        menu.addSeparator()
        add(menu, "Properties", lambda: self.properties(procs[0]), "Return", enabled=one,
            theme="document-properties")
        menu.exec(self.table.viewport().mapToGlobal(pos))

    # ---------- actions ----------
    def confirm(self, question, procs):
        names = []
        for p in procs[:8]:
            try:
                names.append(f"{p.name()}  (PID {p.pid})")
            except psutil.Error:
                names.append(f"PID {p.pid}")
        if len(procs) > 8:
            names.append(f"and {len(procs) - 8} more")
        return QMessageBox.question(
            self, "Confirm", question + "\n\n" + "\n".join(names)
        ) == QMessageBox.StandardButton.Yes

    def end(self, procs, force=False):
        if not procs:
            return
        question = ("Force kill? Unsaved data will be lost." if force
                    else "Ask these processes to close?")
        if self.confirm(question, procs):
            self.run(sysmon.send_signal, procs, signal.SIGKILL if force else signal.SIGTERM)

    def confirm_signal(self, procs, sig):
        if self.confirm(f"Send {sig.name}?", procs):
            self.run(sysmon.send_signal, procs, sig)

    def run(self, func, procs, arg):
        denied, errors = func(procs, arg)
        if denied:
            self.elevate(func, denied, arg)
        if errors:
            QMessageBox.warning(self, "Task Manager", "\n".join(errors[:10]))
        QTimer.singleShot(250, self.tick)

    def elevate(self, func, procs, arg):
        """Retry a refused action through polkit's password prompt."""
        if not shutil.which("pkexec"):
            QMessageBox.warning(self, "Permission denied",
                                "pkexec is not installed. Run the app with more rights.")
            return
        if not self.confirm("Permission denied. Retry as administrator?", procs):
            return
        procs = [p for p in procs if p.is_running()]
        if not procs:
            return
        pids = [str(p.pid) for p in procs]
        if func is sysmon.send_signal:
            commands = [["kill", "-s", str(int(arg)), *pids]]
        elif func is sysmon.set_nice:
            tids = [str(t) for p in procs for t in sysmon.thread_ids(p)]
            commands = [["renice", "-n", str(arg), "-p", *tids]]
        else:
            cpus = ",".join(map(str, sorted(arg)))
            commands = [["taskset", "-a", "-p", "-c", cpus, pid] for pid in pids]
        for command in commands:
            job = QProcess(self)
            job.finished.connect(lambda code, _, j=job: self.job_done(j, code))
            self.jobs.append(job)
            job.start("pkexec", command)

    def job_done(self, job, code):
        if code:
            message = bytes(job.readAllStandardError()).decode(errors="replace")
            QMessageBox.warning(self, "Task Manager", message or "Authorization failed.")
        self.jobs.remove(job)
        job.deleteLater()

    def affinity(self, procs):
        try:
            current = set(procs[0].cpu_affinity())
            usable = sorted(os.sched_getaffinity(0) | current)
        except psutil.Error as e:
            QMessageBox.warning(self, "Task Manager", str(e))
            return
        dialog = QDialog(self, windowTitle="Processor affinity")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Allow these processes to run on:"))
        grid = QGridLayout()
        boxes = {}
        for n, cpu in enumerate(usable):
            boxes[cpu] = QCheckBox(f"CPU {cpu}", checked=cpu in current)
            grid.addWidget(boxes[cpu], n // 4, n % 4)
        layout.addLayout(grid)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        for box in boxes.values():
            box.toggled.connect(
                lambda *_: ok.setEnabled(any(b.isChecked() for b in boxes.values())))
        if dialog.exec():
            self.run(sysmon.set_affinity, procs,
                     {c for c, b in boxes.items() if b.isChecked()})

    def open_location(self, proc):
        try:
            path = os.path.dirname(proc.exe())
        except psutil.Error:
            path = ""
        if not path or not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
            QMessageBox.information(self, "Task Manager",
                                    "The file location is not available for this process.")

    def properties(self, proc):
        def safe(get):
            try:
                return get()
            except (psutil.Error, OSError):
                return "(not available)"

        fields = [
            ("Name", proc.name), ("PID", lambda: proc.pid), ("Parent PID", proc.ppid),
            ("User", proc.username), ("Status", proc.status),
            ("Started", lambda: datetime.fromtimestamp(proc.create_time()).strftime("%c")),
            ("Executable", proc.exe), ("Working directory", proc.cwd),
            ("Command line", lambda: " ".join(proc.cmdline())),
            ("Memory", lambda: sysmon.human(proc.memory_info().rss)),
            ("Threads", proc.num_threads), ("Nice", proc.nice),
            ("Open files", lambda: "\n  ".join(f.path for f in proc.open_files()) or "none"),
        ]
        def connections():
            found = []
            for c in proc.net_connections():
                if c.laddr:
                    local = f"{c.laddr.ip}:{c.laddr.port}" if hasattr(c.laddr, "ip") else c.laddr
                    remote = f" -> {c.raddr.ip}:{c.raddr.port}" if hasattr(c.raddr, "ip") else ""
                    found.append(f"{local}{remote}  {c.status}")
            return "\n  ".join(found) or "none"

        fields.append(("Network connections", connections))
        dialog = QDialog(self, windowTitle=f"Properties: PID {proc.pid}")
        dialog.resize(640, 460)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QPlainTextEdit(
            "\n".join(f"{k}: {safe(v)}" for k, v in fields), readOnly=True))
        dialog.exec()

    def keyPressEvent(self, event):
        if (event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and self.table.hasFocus()):
            procs = self.selected()
            if len(procs) == 1:
                self.properties(procs[0])
                return
        super().keyPressEvent(event)


def main():
    app = QApplication(sys.argv)
    app.setDesktopFileName("taskman")
    app.setWindowIcon(QIcon(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                        "taskman.svg")))
    window = TaskManager()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
