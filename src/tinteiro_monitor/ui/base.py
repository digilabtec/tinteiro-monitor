"""Shared pieces: background tasks, application context and small widgets."""
import traceback

from PySide6.QtCore import QObject, QRectF, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHeaderView, QLabel, QMessageBox, QSizePolicy, QTableWidget, QTableWidgetItem, QWidget

from ..core import device as devmod
from ..core.config import WIFI_DIRECT_PREFIX, Settings


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)


class _Task(QRunnable):
    def __init__(self, fn, args, kwargs):
        super().__init__()
        self.fn, self.args, self.kwargs = fn, args, kwargs
        self.signals = _Signals()

    def run(self):
        try:
            res = self.fn(*self.args, **self.kwargs)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self._report(self.signals.failed, str(e) or e.__class__.__name__)
        else:
            self._report(self.signals.done, res)

    @staticmethod
    def _report(signal, value):
        try:
            signal.emit(value)
        except RuntimeError:
            pass  # the application is shutting down: nobody is left to receive the result


_alive = set()  # keeps signal objects alive until the task reports


def run_async(fn, *args, on_done=None, on_error=None, **kwargs):
    task = _Task(fn, args, kwargs)
    sig = task.signals
    _alive.add(sig)

    def _done(res):
        _alive.discard(sig)
        if on_done:
            on_done(res)

    def _fail(msg):
        _alive.discard(sig)
        if on_error:
            on_error(msg)

    sig.done.connect(_done, Qt.QueuedConnection)
    sig.failed.connect(_fail, Qt.QueuedConnection)
    QThreadPool.globalInstance().start(task)


class AppContext(QObject):
    """Settings, the printer's network address and the latest status, shared by all tabs."""
    status_changed = Signal(object)   # NetStatus
    host_changed = Signal(str)
    log_changed = Signal()

    def __init__(self):
        super().__init__()
        self.settings = Settings.load()
        self.host = self.settings.host
        self.status = None
        self.device = None            # core.device.Device, as the printer describes itself
        self._queues = ("", "")       # (USB, network) CUPS queues that point to it

    def resolve_host(self) -> str:
        """Detects the printer (USB, configured host, mDNS) and its queues; returns its address."""
        dev = devmod.detect(self.settings.host, exclude_prefix=WIFI_DIRECT_PREFIX)
        if dev and not dev.host:
            net = devmod.find_network(prefer=dev, exclude_prefix=WIFI_DIRECT_PREFIX)
            if net and (net.same_model(dev) or not dev.known):
                dev.host = net.host
        self.device = dev
        self._queues = (devmod.queue_for(dev, network=False), devmod.queue_for(dev, network=True))
        return (dev.host if dev else "") or self.settings.host

    @property
    def printer_name(self) -> str:
        return self.device.name if self.device and (self.device.mdl or self.device.des) else "impressora"

    def set_host(self, host: str):
        if host != self.host:
            self.host = host
            self.host_changed.emit(host)

    def set_status(self, st):
        self.status = st
        self.status_changed.emit(st)

    @property
    def usb_queue(self) -> str:
        return self.settings.usb_queue or self._queues[0]

    @property
    def net_queue(self) -> str:
        return self.settings.net_queue or self._queues[1]


def error_box(parent, title, msg):
    QMessageBox.critical(parent, title, msg)


def info_box(parent, title, msg):
    QMessageBox.information(parent, title, msg)


def confirm(parent, title, msg, danger=False) -> bool:
    icon = QMessageBox.Warning if danger else QMessageBox.Question
    box = QMessageBox(icon, title, msg, QMessageBox.Yes | QMessageBox.No, parent)
    box.setDefaultButton(QMessageBox.No if danger else QMessageBox.Yes)
    return box.exec() == QMessageBox.Yes


def kv_table(rows, headers=("Item", "Valor")) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(list(headers))
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QTableWidget.NoEditTriggers)
    t.setSelectionBehavior(QTableWidget.SelectRows)
    t.setAlternatingRowColors(True)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    t.horizontalHeader().setStretchLastSection(True)
    fill_table(t, rows)
    return t


def fill_table(t: QTableWidget, rows):
    t.setRowCount(0)
    for row in rows:
        r = t.rowCount()
        t.insertRow(r)
        for c, val in enumerate(row):
            item = QTableWidgetItem("" if val is None else str(val))
            t.setItem(r, c, item)


class StatusLight(QWidget):
    COLORS = {"ok": "#2e9d4f", "warning": "#e0a800", "error": "#d64541", "unknown": "#8a8a8a"}

    def __init__(self, size=22):
        super().__init__()
        self.state = "unknown"
        self.setFixedSize(size, size)

    def set_state(self, state):
        self.state = state
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor(self.COLORS.get(self.state, "#8a8a8a")))
        p.setPen(Qt.NoPen)
        p.drawEllipse(2, 2, self.width() - 4, self.height() - 4)


class TankWidget(QWidget):
    """Ink tank drawing with the estimated level. Ink tank printers have no level sensor:
    the level is entered by the user and then estimated from pages and cleanings."""

    def __init__(self, name, color, width_ratio=1.0):
        super().__init__()
        self.name, self.color = name, QColor(color)
        self.width_ratio = width_ratio
        self.level = None
        self.warn = 20
        self.note = "informe o nível"
        self.setMinimumSize(90, 170)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)

    def set_level(self, level, note, warn=20):
        self.level, self.note, self.warn = level, note, warn
        self.update()

    def set_note(self, note):
        self.note = note
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        tw, th = min(int(56 * self.width_ratio), w - 20), h - 78
        x, y = (w - tw) // 2, 10
        low = self.level is not None and self.level < self.warn
        p.setPen(QPen(QColor("#d64541" if low else "#555"), 3 if low else 2))
        p.setBrush(QColor("#f4f4f4"))
        p.drawRoundedRect(QRectF(x, y, tw, th), 6, 6)
        inner = QRectF(x + 4, y + 4, tw - 8, th - 8)
        if self.level is None:
            fill = QColor(self.color)
            fill.setAlpha(45)
            p.setBrush(fill)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(inner, 4, 4)
            p.setPen(QColor("#777"))
            big = p.font()
            big.setPointSizeF(big.pointSizeF() * 2)
            p.setFont(big)
            p.drawText(QRectF(x, y, tw, th), Qt.AlignCenter, "?")
            p.setFont(self.font())
        else:
            frac = max(0.0, min(1.0, self.level / 100.0))
            fh = inner.height() * frac
            p.setPen(Qt.NoPen)
            p.setBrush(self.color)
            p.drawRoundedRect(QRectF(inner.x(), inner.bottom() - fh, inner.width(), fh), 4, 4)
            p.setPen(QPen(QColor("#888"), 1, Qt.DotLine))
            yw = inner.bottom() - inner.height() * self.warn / 100.0
            p.drawLine(int(inner.x()), int(yw), int(inner.right()), int(yw))
        p.setPen(QColor("#222"))
        p.drawText(QRectF(0, y + th + 4, w, 18), Qt.AlignHCenter, self.name)
        if self.level is not None:
            f = p.font()
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor("#d64541" if low else "#222"))
            p.drawText(QRectF(0, y + th + 20, w, 18), Qt.AlignHCenter, f"≈ {self.level:.0f}%")
            p.setFont(self.font())
        p.setPen(QColor("#666"))
        f = p.font()
        f.setPointSizeF(f.pointSizeF() * 0.85)
        p.setFont(f)
        p.drawText(QRectF(0, y + th + 38, w, 34), Qt.AlignHCenter | Qt.TextWordWrap, self.note)


def heading(text) -> QLabel:
    label = QLabel(f"<b>{text}</b>")
    label.setTextFormat(Qt.RichText)
    return label
