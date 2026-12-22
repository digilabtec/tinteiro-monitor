"""Main window, periodic monitoring and tray icon."""
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QIcon
from PySide6.QtWidgets import QLabel, QMainWindow, QMenu, QSystemTrayIcon, QTabWidget

from .. import APP_NAME, APP_RDNS, PROJECT_URL, __version__
from ..core import device as devmod
from ..core import history, netstatus
from .base import AppContext, info_box, run_async
from .tabs import (
    CountersTab,
    HistoryTab,
    InfoTab,
    MaintenanceTab,
    NetworkTab,
    QualityTab,
    QueueTab,
    SettingsTab,
    StatusTab,
    Tab,
    WasteTab,
)

ICON = Path(__file__).resolve().parent.parent / "data" / f"{APP_RDNS}.svg"


def app_icon() -> QIcon:
    icon = QIcon.fromTheme(APP_RDNS)
    if icon.isNull():
        icon = QIcon(str(ICON))
        icon.addFile(str(ICON.with_suffix(".png")))  # when the Qt SVG plugin is missing
    return icon


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext, start_hidden=False, offline=False):
        super().__init__()
        self.ctx = ctx
        self.quitting = False
        self.last_severity = None
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon())
        self.resize(1000, 720)

        self.tabs = QTabWidget()
        self.status_tab = StatusTab(ctx, self)
        self.maint = MaintenanceTab(ctx, self)
        self.waste = WasteTab(ctx, self)
        self.counters = CountersTab(ctx, self)
        self.network = NetworkTab(ctx, self)
        self.settings_tab = SettingsTab(ctx, self)
        self.queue = QueueTab(ctx, self)
        self.quality = QualityTab(ctx, self)
        self.info = InfoTab(ctx, self)
        self.history = HistoryTab(ctx, self)
        for w, name in ((self.status_tab, "Status"), (self.maint, "Manutenção"), (self.waste, "Almofadas"),
                        (self.counters, "Contadores"), (self.network, "Rede"), (self.queue, "Fila"),
                        (self.quality, "Qualidade"), (self.info, "Informações"),
                        (self.settings_tab, "Configurações"), (self.history, "Histórico")):
            self.tabs.addTab(w, name)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.setCentralWidget(self.tabs)

        tb = self.addToolBar("Principal")
        tb.setMovable(False)
        a1 = QAction("Atualizar", self)
        a1.triggered.connect(self.refresh_all)
        a2 = QAction("Web Config", self)
        a2.triggered.connect(lambda: self.ctx.host and QDesktopServices.openUrl(QUrl(f"http://{self.ctx.host}/")))
        a3 = QAction("Sobre", self)
        a3.triggered.connect(self.about)
        for a in (a1, a2, a3):
            tb.addAction(a)
        self.conn = QLabel()
        self.statusBar().addPermanentWidget(self.conn)

        self.tray = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(app_icon(), self)
            menu = QMenu()
            for text, fn in (("Abrir", self.show_window), ("Teste de bicos", self.maint.nozzle),
                             ("Limpeza guiada...", self.maint.guided), (None, None), ("Sair", self.quit)):
                if text is None:
                    menu.addSeparator()
                else:
                    menu.addAction(text).triggered.connect(fn)
            self.tray.setContextMenu(menu)
            self.tray.activated.connect(lambda r: r == QSystemTrayIcon.Trigger and self.show_window())
            self.tray.setToolTip(APP_NAME)
            self.tray.show()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh_status)
        self.apply_settings()
        ctx.host_changed.connect(lambda h: self.conn.setText(f"Impressora: {h or 'não encontrada'}"))
        ctx.status_changed.connect(self._notify)
        if offline:  # selftest: no printer access at all
            self.timer.stop()
            return
        if not start_hidden or not self.tray:
            self.show()
        QTimer.singleShot(100, self.first_load)

    # ----------------------------------------------------------------- refresh
    def apply_settings(self):
        self.timer.start(max(15, self.ctx.settings.poll_seconds) * 1000)
        self.waste.update_env()
        self.status_tab.estimates = []  # re-estimate with the new settings
        self.status_tab.update_tanks(self.ctx.status.page_count if self.ctx.status else None)

    def first_load(self):
        self.statusBar().showMessage("Procurando a impressora na rede...")

        def done(host):
            self.ctx.set_host(host)
            dev = self.ctx.device
            where = ", ".join(p for p in (host, "USB" if dev and dev.usb_node else "") if p) or "não encontrada"
            self.conn.setText(f"{self.ctx.printer_name}: {where}")
            self.setWindowTitle(f"{APP_NAME} — {self.ctx.printer_name}" if dev else APP_NAME)
            self.status_tab.apply_device(dev)
            self.waste.update_env()          # limits of the detected model
            caps = devmod.capabilities(dev, devmod.gutenprint_model(dev))
            for tab in self.findChildren(Tab):
                tab.apply_capabilities(caps)
            self.statusBar().clearMessage()
            self.refresh_all()
        run_async(self.ctx.resolve_host, on_done=done, on_error=lambda m: done(""))

    def refresh_status(self):
        host = self.ctx.host
        if not host:
            self.ctx.set_status(netstatus.NetStatus(host="", error="impressora não encontrada na rede"))
            return
        run_async(netstatus.read_status, host, on_done=self.ctx.set_status)

    def refresh_all(self):
        self.refresh_status()
        self.tabs.currentWidget().refresh()
        self.history.refresh()

    def _tab_changed(self, _):
        self.tabs.currentWidget().refresh()

    def _notify(self, st):
        sev = st.severity
        if sev in ("error", "warning") and sev != self.last_severity:
            text = ", ".join(st.errors + st.alerts) or st.device_status
            history.log("error", text)
            self.history.refresh()
            if self.tray and self.ctx.settings.notify:
                self.tray.showMessage(self.ctx.printer_name, text,
                                      QSystemTrayIcon.Critical if sev == "error" else QSystemTrayIcon.Warning)
        self.last_severity = sev
        if self.tray:
            self.tray.setToolTip(f"{APP_NAME}: {st.printer_status or 'sem resposta'}")

    # -------------------------------------------------------------- window/tray
    def show_window(self):
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, ev):
        if self.tray and not self.quitting:
            ev.ignore()
            self.hide()
            if self.ctx.settings.notify:
                self.tray.showMessage(APP_NAME, "Continua monitorando na bandeja. Use Sair no menu para fechar.",
                                      QSystemTrayIcon.Information, 4000)
        else:
            ev.accept()
            from PySide6.QtWidgets import QApplication
            QApplication.quit()

    def quit(self):
        self.quitting = True
        self.close()
        from PySide6.QtWidgets import QApplication
        QApplication.quit()

    def about(self):
        info_box(self, "Sobre", f"<b>{APP_NAME}</b> {__version__}<br>Manutenção e monitoramento de impressoras "
                                "jato de tinta no Linux.<br><br>Licença Apache 2.0. Usa escputil (gutenprint), "
                                "CUPS, SANE e, para a almofada, a reinkpy (AGPL-3.0-or-later, instalada à parte).<br>"
                                f"{PROJECT_URL}")
