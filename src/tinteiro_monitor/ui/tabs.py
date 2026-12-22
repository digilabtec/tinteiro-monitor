"""The main window tabs."""
import re
import tempfile
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .. import APP_ID, APP_NAME, APP_RDNS, __version__
from ..core import cupsq, history, infopage, ink, scanqa, supplies, usb, waste, webconfig
from ..core import device as devmod
from ..core.config import AUTOSTART_FILE, BACKUP_DIR, SCAN_DIR
from ..core.webconfig import WebConfig
from .base import StatusLight, TankWidget, confirm, error_box, fill_table, heading, info_box, kv_table, run_async
from .dialogs import AlignmentWizard, GuidedCleaningDialog, InkLevelsDialog, InstallReinkpyDialog, WifiSetupDialog

TANKS = [("Preto", "#222222"), ("Ciano", "#00a3e0"), ("Magenta", "#e0007a"), ("Amarelo", "#f2d600")]
# Tanks are drawn with the same height; the black one is wider when its bottle is bigger
# (bottle_ml in data/models.toml), as the vendor manuals draw the tank windows.


def tank_widths(dev) -> dict:
    ml = (dev.data.get("bottle_ml") if dev else None) or {}
    black, color = ml.get("black"), ml.get("color")
    return {"Preto": black / color} if black and color else {}
PT_KEYS = {
    "Printer Status": "Status", "Firmware": "Firmware", "Serial Number": "Número de série",
    "Network MAC Address": "MAC (rede)", "Wi-Fi Direct MAC Address": "MAC (Wi-Fi Direct)",
    "Epson Connect Status": "Epson Connect", "Google Cloud Print Status": "Google Cloud Print",
    "Root Certificate Version": "Certificado raiz", "Device Name": "Nome do dispositivo",
    "Connection Status": "Conexão", "Signal Strength": "Sinal", "Obtain IP Address": "Obter IP",
    "IP Address": "Endereço IP", "Subnet Mask": "Máscara", "Default Gateway": "Gateway",
    "Primary DNS Server": "DNS primário", "Secondary DNS Server": "DNS secundário",
    "Wi-Fi Mode": "Modo Wi-Fi", "SSID": "Rede (SSID)", "Channel": "Canal",
    "Security Level": "Segurança", "MAC Address": "MAC", "Connection Method": "Método",
    "The number of connected devices": "Dispositivos conectados", "Password": "Senha",
    "First Printing Date": "Primeira impressão", "Total Number of Pages": "Total de páginas",
    "Total Number of B&W Pages": "Páginas P&B", "Total Number of Color Pages": "Páginas coloridas",
    "Total Number of 2-Sided Printing Pages": "Frente e verso", "Total Number of 1-Sided Printing Pages": "Só frente",
    "B&W Copy": "Cópias P&B", "Color Copy": "Cópias coloridas", "B&W Fax": "Fax P&B", "Color Fax": "Fax colorido",
    "B&W Scan": "Scans P&B", "Color Scan": "Scans coloridos",
    "B&W Print from Computer or Mobile Device": "P&B do computador/celular",
    "Color Print from Computer or Mobile Device": "Coloridas do computador/celular",
    "B&W Print from Memory Device or Other Functions": "P&B de outras funções",
    "Color Print from Memory Device or Other Functions": "Coloridas de outras funções",
    "Printed from ESC/P-R": "Impressas em ESC/P-R", "Printed from PCL": "Impressas em PCL",
    "Printed in PostScript and PDF": "PostScript/PDF", "Printed from ESC/Page": "ESC/Page", "Other": "Outras",
    "Scanner": "Scanner", "Wi-Fi": "Wi-Fi",
}


def pt(k):
    return PT_KEYS.get(k, k)


def scroll(widget):
    s = QScrollArea()
    s.setWidgetResizable(True)
    s.setWidget(widget)
    return s


class Tab(QWidget):
    def __init__(self, ctx, window):
        super().__init__()
        self.ctx, self.win = ctx, window
        self.needs = []          # (widget, feature) enabled only if the printer can do the feature

    def need(self, widget, feature: str):
        self.needs.append((widget, feature, widget.toolTip()))
        return widget

    def apply_capabilities(self, caps: dict):
        for widget, feature, tip in self.needs:
            reason = caps.get(feature, "")
            widget.setEnabled(not reason)
            widget.setToolTip(f"Indisponível: {reason}" if reason else tip)

    def need_host(self) -> bool:
        if not self.ctx.host:
            error_box(self, "Rede", "Impressora não encontrada na rede. Confira o Wi-Fi ou informe o endereço "
                                    "em Configurações.")
            return False
        return True

    def refresh(self):
        pass


# ------------------------------------------------------------------------------ status
class StatusTab(Tab):
    ESTIMATE_NOTE = ("A impressora não mede o nível de tinta (sem chip ou sensor). Informe o nível que você vê "
                     "nos tanques; o programa estima o gasto pelas páginas impressas e pelas limpezas.")

    def __init__(self, ctx, window):
        super().__init__(ctx, window)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.light = StatusLight(34)
        top.addWidget(self.light)
        col = QVBoxLayout()
        self.title = QLabel("<span style='font-size:18pt'>Procurando a impressora...</span>")
        self.sub = QLabel()
        col.addWidget(self.title)
        col.addWidget(self.sub)
        top.addLayout(col, 1)
        lay.addLayout(top)

        box = QGroupBox("Erros e avisos")
        bl = QVBoxLayout(box)
        self.problems = QListWidget()
        self.problems.setMaximumHeight(110)
        bl.addWidget(self.problems)
        lay.addWidget(box)

        tanks = QGroupBox("Tanques de tinta")
        tl = QVBoxLayout(tanks)
        self.ink_note = QLabel(self.ESTIMATE_NOTE)
        self.ink_note.setWordWrap(True)
        tl.addWidget(self.ink_note)
        row = QHBoxLayout()
        self.tank_row = row
        self.tanks = {}
        for name, color in TANKS:
            w = TankWidget(name, color, 1.0)
            self.tanks[name] = w
            row.addWidget(w, 10)
        tl.addLayout(row)
        rb = QPushButton("Informar níveis / recarga...")
        rb.clicked.connect(self.enter_levels)
        self.levels_btn = rb
        tl.addWidget(rb, 0, Qt.AlignLeft)
        self.estimates = []
        self.reported = None
        self.last_pages = None
        self.counters = (None, None)
        lay.addWidget(tanks, 1)

        actions = QHBoxLayout()
        b1 = QPushButton("Atualizar")
        b1.clicked.connect(self.win.refresh_status)
        b2 = self.need(QPushButton("Status detalhado pelo USB"), "usb_status")
        b2.clicked.connect(self.usb_status)
        b3 = self.need(QPushButton("Teste de bicos"), "maintenance")
        b3.clicked.connect(lambda: self.win.maint.nozzle())
        b4 = self.need(QPushButton("Limpeza guiada..."), "maintenance")
        b4.clicked.connect(lambda: self.win.maint.guided())
        b5 = QPushButton("Imprimir arquivo (mede a tinta)...")
        b5.setToolTip("Imprime um PDF ou PostScript e registra quanta tinta cada cor leva, para a estimativa.")
        b5.clicked.connect(self.print_measured)
        for b in (b1, b2, b3, b4, b5):
            actions.addWidget(b)
        actions.addStretch()
        lay.addLayout(actions)
        ctx.status_changed.connect(self.show_status)
        self.update_tanks()

    def show_status(self, st):
        self.light.set_state(st.severity)
        if not st.reachable:
            self.title.setText("<span style='font-size:18pt'>Sem resposta pela rede</span>")
            self.sub.setText(f"{st.error or 'Impressora não encontrada'}. A manutenção pelo USB continua disponível.")
        else:
            text = {"ok": "Pronta", "warning": "Atenção", "error": "Erro"}.get(st.severity, "?")
            self.title.setText(f"<span style='font-size:18pt'>{text}: {st.printer_status}</span>")
            self.sub.setText(f"{st.model} em {st.host} · dispositivo: {st.device_status} · "
                             f"{st.page_count if st.page_count is not None else '?'} páginas impressas · "
                             f"atualizado às {datetime.now():%H:%M:%S}")
        self.problems.clear()
        for e in st.errors + st.alerts:
            self.problems.addItem(e)
        if not self.problems.count():
            self.problems.addItem("Nenhum erro informado pela impressora.")
        self.update_tanks(st.page_count)

    def update_tanks(self, pages=None):
        """Ink levels: the ones the printer measures (chip or sensor), else the estimate. The page
        counters are read again only when the page total changed."""
        if pages is not None and pages == self.last_pages and (self.estimates or self.reported):
            return
        self.last_pages = pages

        def work():
            report = supplies.read(self.ctx.host) if self.ctx.host else supplies.InkReport()
            if report.measured:
                return report
            if self.ctx.host:
                try:
                    self.counters = ink.page_counters(WebConfig(self.ctx.host).counters())
                except Exception:  # noqa: BLE001  (offline: keep the last counters)
                    pass
            m = self.model()
            return ink.estimate(m, *self.counters) if m else None
        run_async(work, on_done=self.show_ink)

    def show_ink(self, result):
        if isinstance(result, supplies.InkReport):
            self.show_reported(result)
        else:
            self.reported = None
            self.ink_note.setText(self.ESTIMATE_NOTE)
            self.levels_btn.setEnabled(True)
            self.show_estimates(result)

    def show_reported(self, report):
        """Levels measured by the printer: shown as they are, no estimate."""
        self.reported, self.estimates = report, []
        self.ink_note.setText("Níveis informados pela própria impressora (chip ou sensor).")
        self.levels_btn.setEnabled(False)
        warn = self.ctx.settings.ink_warn_pct
        today = datetime.now().date().isoformat()
        for name, w in self.tanks.items():
            level = report.levels.get(name)
            w.set_level(level, "informado pela impressora" if level is not None else "não informado", warn)
            if level is not None and level < warn and not ink.warned_since(name, today):
                history.log("ink_low", f"{name} = {level}% (informado pela impressora)")
                self.ctx.log_changed.emit()
                tray = getattr(self.win, "tray", None)
                if tray and self.ctx.settings.notify:
                    tray.showMessage("Tinta baixa", f"{name}: {level}%.", QSystemTrayIcon.Warning)

    def apply_device(self, dev):
        """Tank proportions for the detected printer."""
        widths = tank_widths(dev)
        for name, w in self.tanks.items():
            w.width_ratio = widths.get(name, 1.0)
            self.tank_row.setStretchFactor(w, round(10 * w.width_ratio))
            w.update()
        self.estimates, self.reported = [], None
        self.update_tanks()

    def model(self):
        """Ink model from the settings, else from data/models.toml; None if the yield is unknown."""
        s, data = self.ctx.settings, (self.ctx.device.data if self.ctx.device else {})
        black = s.ink_yield_black or data.get("yield_black", 0)
        color = s.ink_yield_color or data.get("yield_color", 0)
        if not (black and color):
            return None
        return ink.Model(black, color, s.ink_clean_pct)

    def show_estimates(self, estimates):
        self.estimates = estimates
        warn = self.ctx.settings.ink_warn_pct
        if estimates is None:
            for w in self.tanks.values():
                w.set_level(None, "rendimento desconhecido: informe em Configurações", warn)
            return
        for e in estimates:
            w = self.tanks[e.tank]
            if not e.known:
                w.set_level(None, "informe o nível", warn)
                continue
            days = (datetime.now() - datetime.fromisoformat(e.set_at)).days
            parts = [f"informado {e.set_level:.0f}% há {days} d"]
            if e.pages_bw or e.pages_color:
                n = f"{e.pages_bw + e.pages_color} pág."
                if e.measured and e.measured.pages:
                    n += f" ({e.measured.pages} medidas)"
                parts.append(n)
            if e.cleanings:
                parts.append(f"{e.cleanings} limp.")
            w.set_level(e.level, " · ".join(parts), warn)
            if e.level < warn and not ink.warned_since(e.tank, e.set_at):
                history.log("ink_low", f"{e.tank} ≈ {e.level:.0f}%")
                self.ctx.log_changed.emit()
                tray = getattr(self.win, "tray", None)
                if tray and self.ctx.settings.notify:
                    tray.showMessage("Tinta baixa (estimada)",
                                     f"{e.tank}: cerca de {e.level:.0f}%. Confira o tanque e recarregue.",
                                     QSystemTrayIcon.Warning)

    def enter_levels(self):
        if self.model() is None:
            error_box(self, "Níveis de tinta", "O rendimento desta impressora é desconhecido. "
                                               "Informe as páginas por tanque em Configurações.")
            return
        current = self.estimates or ink.estimate(self.model(), *self.counters)
        d = InkLevelsDialog(current, self)
        if not d.exec():
            return
        levels, refilled = d.values()

        def work():
            if self.ctx.host:
                try:
                    self.counters = ink.page_counters(WebConfig(self.ctx.host).counters())
                except Exception:  # noqa: BLE001
                    pass
            changes = ink.set_levels(self.model(), levels, refilled, *self.counters)
            return changes, ink.estimate(self.model(), *self.counters)

        def done(res):
            changes, estimates = res
            self.show_estimates(estimates)
            self.ctx.log_changed.emit()
            if changes:
                info_box(self, "Estimativa ajustada", "A estimativa passou a seguir o seu uso:\n" + "\n".join(
                    f"{t}: fator {a:.2f} → {b:.2f}" for t, (a, b) in changes.items()))
        run_async(work, on_done=done, on_error=lambda m: error_box(self, "Níveis de tinta", m))

    def print_measured(self):
        path, _ = QFileDialog.getOpenFileName(self, "Arquivo para imprimir", str(Path.home()),
                                              "PDF ou PostScript (*.pdf *.ps *.eps)")
        if not path:
            return
        title = Path(path).name
        run_async(cupsq.print_file, self.ctx.usb_queue, path, title, {},
                  on_done=lambda job: (info_box(self, "Impressão",
                                                f"{title} enviado ({job}). A cobertura foi registrada."),
                                       self.update_tanks()),
                  on_error=lambda m: error_box(self, "Impressão", m))

    def usb_status(self):
        def done(st):
            lines = [f"Status: {usb.translate(st['status'])}"]
            lines += [f"Erro: {usb.translate(e)}" for e in st["errors"]]
            lines += [f"Aviso: {usb.translate(w)}" for w in st["warnings"] if "Ink Low" not in w]
            info_box(self, "Status pelo USB", "\n".join(lines) + "\n\n(níveis de tinta ignorados: sem sensor)")
        dev = self.ctx.device
        run_async(usb.usb_status, self.ctx.usb_queue, self.ctx.host, dev.usb_node if dev else "",
                  devmod.gutenprint_model(dev), on_done=done,
                  on_error=lambda m: error_box(self, "Status pelo USB", m))


# ------------------------------------------------------------------------- maintenance
class MaintenanceTab(Tab):
    def __init__(self, ctx, window):
        super().__init__(ctx, window)
        inner = QWidget()
        lay = QVBoxLayout(inner)

        head = QGroupBox("Cabeça de impressão")
        g = QGridLayout(head)
        items = [
            ("Teste de bicos", "Imprime o padrão de verificação dos bicos (1 folha).", self.nozzle, "maintenance"),
            ("Limpeza de cabeça", "Uma limpeza. Gasta tinta e envia tinta para as almofadas.", self.clean,
             "maintenance"),
            ("Limpeza guiada...", "Teste → falhas? → limpeza → espera → teste, até sair perfeito.", self.guided,
             "maintenance"),
            ("Alinhamento da cabeça...", "Experimental (gutenprint). Corrige faixas e linhas desalinhadas.",
             self.align, "alignment"),
        ]
        for i, (label, tip, fn, feature) in enumerate(items):
            b = self.need(QPushButton(label), feature)
            b.setMinimumWidth(210)
            b.clicked.connect(fn)
            g.addWidget(b, i, 0)
            t = QLabel(tip)
            t.setWordWrap(True)
            g.addWidget(t, i, 1)
        g.setColumnStretch(1, 1)
        deep = QPushButton("Limpeza profunda (Power Cleaning)")
        deep.setEnabled(False)
        g.addWidget(deep, len(items), 0)
        t = QLabel("Não disponível: o comando da Epson para esta função não é público. "
                   "Use a limpeza guiada no modo Profundo.")
        t.setWordWrap(True)
        g.addWidget(t, len(items), 1)
        lay.addWidget(head)

        paper = QGroupBox("Papel")
        pl = QHBoxLayout(paper)
        self.sheets = QSpinBox()
        self.sheets.setRange(1, 5)
        b = QPushButton("Limpeza das guias de papel")
        b.clicked.connect(self.paper)
        pl.addWidget(b)
        pl.addWidget(QLabel("folhas:"))
        pl.addWidget(self.sheets)
        t = QLabel("Passa folhas comuns pela impressora para limpar o rolo e as guias. Ajuda quando o papel "
                   "entra torto, atrasa ou sai manchado.")
        t.setWordWrap(True)
        pl.addWidget(t, 1)
        lay.addWidget(paper)

        pages = QGroupBox("Páginas de teste")
        gl = QHBoxLayout(pages)
        b1 = QPushButton("Página de teste do sistema")
        b1.clicked.connect(self.system_test_page)
        b2 = QPushButton("Página de informações da impressora")
        b2.clicked.connect(self.info_page)
        gl.addWidget(b1)
        gl.addWidget(b2)
        gl.addStretch()
        lay.addWidget(pages)

        logbox = QGroupBox("Andamento")
        ll = QVBoxLayout(logbox)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        ll.addWidget(self.log)
        lay.addWidget(logbox, 1)
        root = QVBoxLayout(self)
        root.addWidget(scroll(inner))

    def say(self, text):
        self.log.appendPlainText(f"{datetime.now():%H:%M:%S}  {text}")

    def _run(self, label, fn, *args, kind=None):
        self.say(f"{label}...")

        def done(res):
            self.say(f"{label}: concluído{f' ({res})' if isinstance(res, str) and res else ''}.")
            if kind:
                history.log(kind, label)
                self.ctx.log_changed.emit()

        run_async(fn, *args, on_done=done, on_error=lambda m: (self.say(f"{label}: ERRO: {m}"),
                                                                  error_box(self, label, m)))

    def nozzle(self):
        if confirm(self, "Teste de bicos", "Coloque papel A4 na bandeja. Imprimir o teste de bicos?"):
            self._run("Teste de bicos", usb.nozzle_check, self.ctx.usb_queue, self.ctx.host, kind="nozzle")

    def clean(self):
        n = history.count_today("clean", "guided")
        warn = f"\n\nJá houve {n} limpeza(s) hoje." if n else ""
        if confirm(self, "Limpeza de cabeça", "Fazer uma limpeza de cabeça?\nGasta tinta e enche as almofadas." + warn,
                   danger=n >= self.ctx.settings.cleanings_warn_per_day):
            self._run("Limpeza de cabeça", usb.head_clean, self.ctx.usb_queue, self.ctx.host, kind="clean")

    def guided(self):
        GuidedCleaningDialog(self.ctx, self).exec()

    def align(self):
        AlignmentWizard(self.ctx, self).exec()

    def paper(self):
        n = self.sheets.value()
        if confirm(self, "Limpeza das guias", f"Coloque {n} folha(s) A4 comum(ns) e continue."):
            self._run("Limpeza das guias de papel", usb.paper_guide_clean, self.ctx.usb_queue, n, kind="paper")

    def system_test_page(self):
        if confirm(self, "Página de teste", "Imprimir a página de teste do sistema (CUPS)?"):
            self._run("Página de teste do sistema", cupsq.print_file, self.ctx.usb_queue,
                      "/usr/share/cups/data/testprint", "Página de teste", kind="print")

    def info_page(self):
        if not self.need_host():
            return
        if not confirm(self, "Página de informações", "Imprimir uma página com as informações da impressora?"):
            return

        def work():
            wc = WebConfig(self.ctx.host)
            prod = wc.product()
            net, direct = wc.network()
            keep = ["Printer Status", "Firmware", "Serial Number", "Network MAC Address", "Wi-Fi Direct MAC Address"]
            left = [("PRODUTO", [(pt(k), prod.get(k, "")) for k in keep], 105),
                    ("HARDWARE", [(pt(k), v) for k, v in wc.hardware()], 105),
                    ("WI-FI DIRECT", [(pt(k), v) for k, v in direct if k != "Password"], 105)]
            right = [(f"REDE (lido de {self.ctx.host})", [(pt(k), v) for k, v in net if k != "Password"], 105),
                     ("CONTADORES", [(pt(k), v) for k, v in wc.counters()], 150)]
            filas = [(q, cupsq.queue_uri(q)) for q in (self.ctx.usb_queue, self.ctx.net_queue) if q]
            ps = Path(tempfile.mkstemp(prefix=f"{APP_ID}-info-", suffix=".ps")[1])
            ps.write_text(infopage.build(left, right, filas, self.ctx.printer_name), encoding="latin-1",
                          errors="replace")
            return cupsq.print_file(self.ctx.usb_queue, ps, "Informações da impressora", {"media": "A4"})
        self._run("Página de informações", work, kind="print")


# ---------------------------------------------------------------------------- waste pad
class WasteTab(Tab):
    def __init__(self, ctx, window):
        super().__init__(ctx, window)
        lay = QVBoxLayout(self)
        warn = QLabel("<p>A impressora conta a tinta enviada às <b>almofadas de tinta residual</b>. Ao chegar no "
                      "limite ela trava com o erro de manutenção. O reset zera só o contador: as almofadas "
                      "físicas continuam cheias. Lave ou troque, ou ligue um tanque externo de descarte.</p>")
        warn.setWordWrap(True)
        lay.addWidget(warn)
        self.env = QLabel()
        self.env.setWordWrap(True)
        row = QHBoxLayout()
        row.addWidget(self.env, 1)
        self.install_btn = QPushButton("Instalar reinkpy...")
        self.install_btn.clicked.connect(self.install)
        row.addWidget(self.install_btn)
        lay.addLayout(row)

        box = QGroupBox("Contadores")
        f = QFormLayout(box)
        self.bars = {}
        for key, label in (("a", "Contador principal (end. 48–49)"), ("b", "Contador 2 (end. 52–53)")):
            bar = QProgressBar()
            bar.setFormat("não lido — clique em Ler contadores")
            self.bars[key] = bar
            f.addRow(label, bar)
        self.ref = QLabel()
        self.ref.setWordWrap(True)
        f.addRow(self.ref)
        self.raw = QLabel()
        f.addRow("EEPROM:", self.raw)
        lay.addWidget(box)

        btns = QHBoxLayout()
        for text, fn in (("Ler contadores", self.read), ("Fazer backup da EEPROM", self.backup),
                         ("Zerar contadores...", self.reset), ("Abrir pasta de backups", self.open_backups)):
            b = QPushButton(text)
            if fn != self.open_backups:
                self.need(b, "maintenance")
            b.clicked.connect(fn)
            btns.addWidget(b)
        btns.addStretch()
        lay.addLayout(btns)
        self.backups = QListWidget()
        lay.addWidget(heading("Backups"))
        lay.addWidget(self.backups, 1)
        self.update_env()

    def python(self):
        return waste.find_python(self.ctx.settings.reinkpy_python)

    def update_env(self, recheck: bool = False):
        """Limits, backups and, in the background, whether the reinkpy add-on is installed
        (checking starts a Python, which must not freeze the window)."""
        self.env.setText("reinkpy: <i>procurando…</i>")
        run_async(waste.find_python, self.ctx.settings.reinkpy_python, refresh=recheck, on_done=self._show_env)
        s = self.ctx.settings
        data_ref = (self.ctx.device.data.get("waste_ref") if self.ctx.device else None) or [0, 0]
        ref_a, ref_b = s.waste_ref_a or data_ref[0], s.waste_ref_b or data_ref[1]
        if ref_a and ref_b:
            self.ref.setText(f"O fabricante não publica o limite. As barras usam como 100% os valores em que "
                             f"uma impressora deste modelo travou ({ref_a} e {ref_b}); ajuste em Configurações.")
        else:
            self.ref.setText("O fabricante não publica o limite e este modelo não tem valor de referência: "
                             "as barras mostram só o valor lido. Informe uma referência em Configurações.")
        self.bars["a"].setRange(0, ref_a or 1)
        self.bars["b"].setRange(0, ref_b or 1)
        self.backups.clear()
        for p in waste.backups():
            self.backups.addItem(p.name)

    def _show_env(self, py):
        self.env.setText(f"reinkpy: <b>{'encontrado' if py else 'não instalado'}</b>"
                         + (f" ({py})" if py else " — instale para ler e zerar os contadores."))
        self.install_btn.setVisible(not py)

    def install(self):
        d = InstallReinkpyDialog(self)
        if d.exec() and d.python:
            self.ctx.settings.reinkpy_python = d.python
            self.ctx.settings.save()
        self.update_env(recheck=True)

    def _need(self):
        py = self.python()
        if not py:
            error_box(self, "reinkpy", "Instale a reinkpy primeiro.")
        return py

    def show_counters(self, d):
        for k in ("a", "b"):
            bar = self.bars[k]
            bar.setValue(min(d[k], bar.maximum()))
            pct = 100 * d[k] / max(bar.maximum(), 1)
            bar.setFormat(f"{d[k]}  (≈ {pct:.0f}% da referência)")
        self.raw.setText(", ".join(f"{a}: {v}" for a, v in d["raw"].items()))
        history.snapshot(waste_a=d["a"], waste_b=d["b"])

    def read(self):
        py = self._need()
        if py:
            run_async(waste.read, py, self.ctx.usb_queue, self.ctx.host, self.ctx.device, on_done=self.show_counters,
                      on_error=lambda m: error_box(self, "Almofadas", m))

    def backup(self):
        py = self._need()
        if py:
            def done(d):
                history.log("waste_backup", Path(d["backup"]).name)
                self.ctx.log_changed.emit()
                self.update_env()
                info_box(self, "Backup", f"Backup salvo em\n{d['backup']}")
            run_async(waste.backup, py, self.ctx.usb_queue, self.ctx.host, self.ctx.device, on_done=done,
                      on_error=lambda m: error_box(self, "Backup", m))

    def reset(self):
        py = self._need()
        if not py:
            return
        if not confirm(self, "Zerar contadores",
                       "O programa faz um backup da EEPROM e zera os contadores da almofada.\n\n"
                       "As almofadas físicas continuam cheias de tinta. Sem lavar, trocar ou usar um tanque "
                       "externo, a tinta pode vazar.\n\nZerar agora?", danger=True):
            return

        def done(d):
            history.log("waste_reset", f"{d['before']['a']}/{d['before']['b']} → {d['after']['a']}/{d['after']['b']}")
            self.ctx.log_changed.emit()
            self.show_counters(d["after"])
            self.update_env()
            info_box(self, "Reset", f"Contadores: {d['before']['a']} → {d['after']['a']} e "
                                    f"{d['before']['b']} → {d['after']['b']}.\nBackup: {d['backup']}\n\n"
                                    "Desligue a impressora, espere 10 s e ligue de novo.")
        run_async(waste.reset, py, self.ctx.usb_queue, self.ctx.host, self.ctx.device, on_done=done,
                  on_error=lambda m: error_box(self, "Reset", m))

    def open_backups(self):
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(BACKUP_DIR)))


# ----------------------------------------------------------------------------- counters
class CountersTab(Tab):
    def __init__(self, ctx, window):
        super().__init__(ctx, window)
        lay = QHBoxLayout(self)
        left = QVBoxLayout()
        left.addWidget(heading("Contadores da impressora (Web Config)"))
        self.table = kv_table([])
        left.addWidget(self.table)
        b = QPushButton("Atualizar")
        b.clicked.connect(self.refresh)
        left.addWidget(b, 0, Qt.AlignLeft)
        lay.addLayout(left, 1)
        right = QVBoxLayout()
        right.addWidget(heading("Histórico diário"))
        self.hist = kv_table([], ("Data", "Total", "Coloridas", "P&B", "Scans", "Almof. 1", "Almof. 2"))
        right.addWidget(self.hist)
        lay.addLayout(right, 1)

    def refresh(self):
        if not self.ctx.host:
            return

        def done(rows):
            fill_table(self.table, [(pt(k), v) for k, v in rows])
            d = dict(rows)
            num = lambda k: int(d[k]) if k in d and d[k].isdigit() else None  # noqa: E731
            scans = None if num("B&W Scan") is None else num("B&W Scan") + (num("Color Scan") or 0)
            history.snapshot(total=num("Total Number of Pages"), color=num("Total Number of Color Pages"),
                             bw=num("Total Number of B&W Pages"), scans=scans)
            self.fill_hist()
        run_async(WebConfig(self.ctx.host).counters, on_done=done,
                  on_error=lambda m: self.win.statusBar().showMessage(m, 8000))
        self.fill_hist()

    def fill_hist(self):
        fill_table(self.hist, [(r[0][:10], *r[1:]) for r in history.snapshots()])


# ------------------------------------------------------------------------------ network
class NetworkTab(Tab):
    def __init__(self, ctx, window):
        super().__init__(ctx, window)
        lay = QVBoxLayout(self)
        cols = QHBoxLayout()
        a = QVBoxLayout()
        a.addWidget(heading("Wi-Fi"))
        self.net = kv_table([])
        a.addWidget(self.net)
        b = QVBoxLayout()
        b.addWidget(heading("Wi-Fi Direct"))
        self.direct = kv_table([])
        b.addWidget(self.direct)
        cols.addLayout(a, 1)
        cols.addLayout(b, 1)
        lay.addLayout(cols, 1)
        self.queue_lbl = QLabel()
        self.queue_lbl.setWordWrap(True)
        lay.addWidget(self.queue_lbl)
        row = QHBoxLayout()
        for text, fn in (("Atualizar", self.refresh), ("Configurar Wi-Fi...", self.wifi),
                         ("Ativar/desativar Wi-Fi Direct...", self.toggle_direct),
                         ("Mostrar senha do Wi-Fi Direct", self.show_pw),
                         ("Criar fila de impressão Wi-Fi", self.create_queue),
                         ("Abrir Web Config", self.open_web),
                         ("Esquecer certificado HTTPS...", self.forget_certificate)):
            bt = QPushButton(text)
            bt.clicked.connect(fn)
            row.addWidget(bt)
        row.addStretch()
        lay.addLayout(row)
        self.direct_info = None

    def forget_certificate(self):
        host = self.ctx.host
        if not host or not webconfig.pinned(host):
            info_box(self, "Certificado HTTPS", "Nenhum certificado guardado para esta impressora.")
            return
        if confirm(self, "Certificado HTTPS",
                   f"O programa aceita só o certificado que a impressora em {host} apresentou na primeira vez. "
                   "Esqueça-o apenas se você trocou a impressora ou o certificado dela.\n\nEsquecer agora?"):
            webconfig.forget_pin(host)
            info_box(self, "Certificado HTTPS", "Certificado esquecido. O próximo será guardado no lugar dele.")

    def refresh(self):
        q = self.ctx.net_queue
        run_async(lambda: cupsq.queue_uri(q) if q else "",
                  on_done=lambda uri: self.queue_lbl.setText(
                      f"Fila de impressão pela rede <b>{q or '-'}</b>: " + (uri or "não existe neste PC")))
        if not self.ctx.host:
            return

        def work():
            wc = WebConfig(self.ctx.host)
            return wc.network(), wc.wifi_direct()

        def done(res):
            (net, direct), info = res
            self.direct_info = info
            fill_table(self.net, [(pt(k), v) for k, v in net])
            rows = [(pt(k), v) for k, v in direct]
            rows.insert(0, ("Wi-Fi Direct", "ativado" if info["enabled"] else "desativado"))
            fill_table(self.direct, rows)
        run_async(work, on_done=done, on_error=lambda m: self.win.statusBar().showMessage(m, 8000))

    def wifi(self):
        if self.need_host():
            WifiSetupDialog(self.ctx, self).exec()

    def toggle_direct(self):
        if not self.need_host() or not self.direct_info:
            return
        enable = not self.direct_info["enabled"]
        if not confirm(self, "Wi-Fi Direct", f"{'Ativar' if enable else 'Desativar'} o Wi-Fi Direct da impressora?"):
            return
        run_async(WebConfig(self.ctx.host).set_wifi_direct, enable,
                  on_done=lambda _: (history.log("setting", f"Wi-Fi Direct {'ativado' if enable else 'desativado'}"),
                                     self.refresh()),
                  on_error=lambda m: error_box(self, "Wi-Fi Direct", m))

    def show_pw(self):
        if self.direct_info:
            info_box(self, "Wi-Fi Direct", f"Senha do Wi-Fi Direct: {self.direct_info['password'] or '(vazia)'}")

    def create_queue(self):
        dev = self.ctx.device
        if not dev or not dev.mdl:
            error_box(self, "Fila Wi-Fi", "Modelo da impressora desconhecido: conecte-a pelo USB ou pela rede.")
            return
        q = self.ctx.net_queue or re.sub(r"[^A-Za-z0-9_-]+", "-", dev.model).strip("-") + "-Rede"
        if cupsq.queue_uri(q):
            info_box(self, "Fila Wi-Fi", f"A fila {q} já existe.")
            return
        run_async(cupsq.create_net_queue, q, dev.mdl, dev.name, dev.host,
                  on_done=lambda uri: (info_box(self, "Fila Wi-Fi", f"Fila {q} criada:\n{uri}"),
                                                                   self.refresh()),
                  on_error=lambda m: error_box(self, "Fila Wi-Fi", m))

    def open_web(self):
        if self.need_host():
            QDesktopServices.openUrl(QUrl(f"https://{self.ctx.host}/"))


# ----------------------------------------------------------------------------- settings
class SettingsTab(Tab):
    def __init__(self, ctx, window):
        super().__init__(ctx, window)
        inner = QWidget()
        lay = QVBoxLayout(inner)

        power = QGroupBox("Economia de energia (na impressora)")
        pf = QFormLayout(power)
        self.sleep = QSpinBox()
        self.sleep.setRange(1, 240)
        self.sleep.setSuffix(" min")
        self.autooff = QComboBox()
        pf.addRow("Entrar em repouso após:", self.sleep)
        pf.addRow("Desligar automaticamente após:", self.autooff)
        prow = QHBoxLayout()
        b1 = QPushButton("Ler da impressora")
        b1.clicked.connect(self.read_power)
        b2 = QPushButton("Aplicar")
        b2.clicked.connect(self.apply_power)
        prow.addWidget(b1)
        prow.addWidget(b2)
        prow.addStretch()
        pf.addRow(prow)
        lay.addWidget(power)

        prn = QGroupBox("Padrões de impressão (deste usuário)")
        self.pform = QFormLayout(prn)
        self.queue_box = QComboBox()
        self.queue_box.currentTextChanged.connect(self.load_options)
        self.pform.addRow("Fila:", self.queue_box)
        self.opt_boxes = {}
        for name, label in (("MediaType", "Tipo de papel / qualidade"), ("Ink", "Cor"), ("PageSize", "Tamanho"),
                            ("Brightness", "Brilho"), ("Contrast", "Contraste"), ("Saturation", "Saturação")):
            cb = QComboBox()
            self.opt_boxes[name] = cb
            self.pform.addRow(label + ":", cb)
        b3 = QPushButton("Salvar padrões da fila")
        b3.clicked.connect(self.save_options)
        self.pform.addRow(b3)
        lay.addWidget(prn)

        inkbox = QGroupBox("Estimativa de tinta")
        inf = QFormLayout(inkbox)
        s0 = ctx.settings
        self.y_black = QSpinBox()
        self.y_black.setRange(500, 50000)
        self.y_black.setSuffix(" páginas")
        self.y_black.setValue(s0.ink_yield_black)
        self.y_color = QSpinBox()
        self.y_color.setRange(500, 50000)
        self.y_color.setSuffix(" páginas")
        self.y_color.setValue(s0.ink_yield_color)
        self.clean_pct = QDoubleSpinBox()
        self.clean_pct.setRange(0.0, 20.0)
        self.clean_pct.setSingleStep(0.5)
        self.clean_pct.setSuffix(" % por tanque")
        self.clean_pct.setValue(s0.ink_clean_pct)
        self.ink_warn = QSpinBox()
        self.ink_warn.setRange(5, 50)
        self.ink_warn.setSuffix(" %")
        self.ink_warn.setValue(s0.ink_warn_pct)
        inf.addRow("Rendimento de um tanque de preto:", self.y_black)
        inf.addRow("Rendimento de um tanque colorido:", self.y_color)
        inf.addRow("Gasto de uma limpeza de cabeça:", self.clean_pct)
        inf.addRow("Avisar quando ficar abaixo de:", self.ink_warn)
        src = QLabel("Rendimento: 0 = valor do modelo em data/models.toml (ISO/IEC 24711/24712), quando houver. "
                     "O gasto da limpeza não é publicado pelo fabricante; a estimativa se corrige quando você "
                     "informa o "
                     "nível de novo. Limpezas feitas pelo botão da impressora não são contadas.")
        src.setWordWrap(True)
        src.setStyleSheet("color: #666")
        inf.addRow(src)
        lay.addWidget(inkbox)

        mon = QGroupBox("Monitoramento e conexão")
        mf = QFormLayout(mon)
        s = ctx.settings
        self.poll = QSpinBox()
        self.poll.setRange(15, 3600)
        self.poll.setSuffix(" s")
        self.poll.setValue(s.poll_seconds)
        self.notify = QCheckBox("Avisar na área de notificação quando houver erro")
        self.notify.setChecked(s.notify)
        self.autostart = QCheckBox("Iniciar com a sessão (minimizado na bandeja)")
        self.autostart.setChecked(AUTOSTART_FILE.exists())
        self.host = QLineEdit(s.host)
        self.host.setPlaceholderText("vazio = encontrar pela rede (mDNS)")
        self.usbq = QLineEdit(s.usb_queue)
        self.netq = QLineEdit(s.net_queue)
        self.ref_a = QSpinBox()
        self.ref_a.setRange(100, 65535)
        self.ref_a.setValue(s.waste_ref_a)
        self.ref_b = QSpinBox()
        self.ref_b.setRange(100, 65535)
        self.ref_b.setValue(s.waste_ref_b)
        self.warn = QSpinBox()
        self.warn.setRange(1, 20)
        self.warn.setValue(s.cleanings_warn_per_day)
        mf.addRow("Consultar a impressora a cada:", self.poll)
        mf.addRow(self.notify)
        mf.addRow(self.autostart)
        mf.addRow("Endereço da impressora:", self.host)
        mf.addRow("Fila USB:", self.usbq)
        mf.addRow("Fila Wi-Fi:", self.netq)
        mf.addRow("Referência almofada 1:", self.ref_a)
        mf.addRow("Referência almofada 2:", self.ref_b)
        mf.addRow("Avisar a partir de limpezas/dia:", self.warn)
        b4 = QPushButton("Salvar")
        b4.clicked.connect(self.save_settings)
        mf.addRow(b4)
        lay.addWidget(mon)
        lay.addStretch()
        root = QVBoxLayout(self)
        root.addWidget(scroll(inner))

    def refresh(self):
        known = [q for q in (self.ctx.usb_queue, self.ctx.net_queue) if q]
        if known:
            self._show_queues(known)
        else:
            run_async(cupsq.queues, on_done=self._show_queues)
        self.read_power()

    def _show_queues(self, queues):
        cur = self.queue_box.currentText()
        self.queue_box.blockSignals(True)
        self.queue_box.clear()
        self.queue_box.addItems(queues)
        if cur:
            self.queue_box.setCurrentText(cur)
        self.queue_box.blockSignals(False)
        self.load_options(self.queue_box.currentText())

    def read_power(self):
        if not self.ctx.host:
            return

        def done(p):
            self.autooff.clear()
            labels = {"NONE": "Nunca"}
            for val, label in p["auto_off_options"]:
                self.autooff.addItem(labels.get(val, f"{label} min"), val)
            if p["auto_off"]:
                self.autooff.setCurrentIndex(max(0, self.autooff.findData(p["auto_off"])))
            if p["sleep"]:
                self.sleep.setValue(p["sleep"])
        run_async(WebConfig(self.ctx.host).power_saving, on_done=done,
                  on_error=lambda m: self.win.statusBar().showMessage(m, 8000))

    def apply_power(self):
        if not self.need_host() or self.autooff.currentData() is None:
            return
        sleep, off = self.sleep.value(), self.autooff.currentData()

        def done(p):
            history.log("setting", f"repouso {p['sleep']} min, desligar {p['auto_off']}")
            self.ctx.log_changed.emit()
            ok = p["sleep"] == sleep and p["auto_off"] == off
            (info_box if ok else error_box)(self, "Economia de energia",
                                            "Aplicado e conferido na impressora." if ok else
                                            "A impressora respondeu com outros valores: "
                                            f"{p['sleep']} min, {p['auto_off']}")
        run_async(WebConfig(self.ctx.host).set_power_saving, sleep, off, on_done=done,
                  on_error=lambda m: error_box(self, "Economia de energia", m))

    def load_options(self, queue):
        if queue:
            run_async(cupsq.options, queue, on_done=self._show_options)

    def _show_options(self, opts):
        for name, cb in self.opt_boxes.items():
            cb.clear()
            if name in opts:
                _, choices, default = opts[name]
                cb.addItems(choices)
                if default:
                    cb.setCurrentText(default)
                cb.setEnabled(True)
            else:
                cb.setEnabled(False)

    def save_options(self):
        q = self.queue_box.currentText()
        opts = cupsq.options(q)
        errs = []
        for name, cb in self.opt_boxes.items():
            if cb.isEnabled() and name in opts and cb.currentText() != opts[name][2]:
                e = cupsq.set_option(q, name, cb.currentText())
                if e:
                    errs.append(e)
                else:
                    history.log("setting", f"{q}: {name}={cb.currentText()}")
        self.ctx.log_changed.emit()
        (error_box if errs else info_box)(self, "Padrões", "\n".join(errs) or "Padrões salvos.")

    def save_settings(self):
        s = self.ctx.settings
        s.poll_seconds, s.notify = self.poll.value(), self.notify.isChecked()
        s.host, s.usb_queue, s.net_queue = self.host.text().strip(), self.usbq.text().strip(), self.netq.text().strip()
        s.waste_ref_a, s.waste_ref_b = self.ref_a.value(), self.ref_b.value()
        s.cleanings_warn_per_day = self.warn.value()
        s.ink_yield_black, s.ink_yield_color = self.y_black.value(), self.y_color.value()
        s.ink_clean_pct, s.ink_warn_pct = self.clean_pct.value(), self.ink_warn.value()
        s.save()
        set_autostart(self.autostart.isChecked())
        self.win.apply_settings()
        info_box(self, "Configurações", "Configurações salvas.")


def set_autostart(on: bool):
    if on:
        AUTOSTART_FILE.parent.mkdir(parents=True, exist_ok=True)
        AUTOSTART_FILE.write_text(f"[Desktop Entry]\nType=Application\nName={APP_NAME}\n"
                                  f"Exec={APP_ID} --tray\nIcon={APP_RDNS}\nX-GNOME-Autostart-enabled=true\n")
    else:
        AUTOSTART_FILE.unlink(missing_ok=True)


# -------------------------------------------------------------------------------- queue
class QueueTab(Tab):
    def __init__(self, ctx, window):
        super().__init__(ctx, window)
        lay = QVBoxLayout(self)
        self.table = kv_table([], ("Trabalho", "Usuário", "Tamanho", "Enviado em"))
        lay.addWidget(self.table)
        note = QLabel("Cancelar um trabalho no meio da impressão pode fazer a impressora reiniciar o USB por "
                      "alguns segundos.")
        note.setWordWrap(True)
        lay.addWidget(note)
        row = QHBoxLayout()
        b1 = QPushButton("Atualizar")
        b1.clicked.connect(self.refresh)
        b2 = QPushButton("Cancelar trabalho selecionado")
        b2.clicked.connect(self.cancel)
        row.addWidget(b1)
        row.addWidget(b2)
        row.addStretch()
        lay.addLayout(row)

    def refresh(self):
        queues = {self.ctx.usb_queue, self.ctx.net_queue} - {""}

        def work():
            return [(j["id"], j["user"], j["size"], j["when"]) for q in queues for j in cupsq.jobs(q)]
        empty = [("(nenhum trabalho na fila)", "", "", "")]
        run_async(work, on_done=lambda rows: fill_table(self.table, rows or empty))

    def cancel(self):
        r = self.table.currentRow()
        item = self.table.item(r, 0) if r >= 0 else None
        if not item or "(" in item.text():
            return
        if confirm(self, "Cancelar", f"Cancelar {item.text()}?"):
            cupsq.cancel(item.text())
            self.refresh()


# ------------------------------------------------------------------------------ quality
class QualityTab(Tab):
    def __init__(self, ctx, window):
        super().__init__(ctx, window)
        lay = QHBoxLayout(self)
        left = QVBoxLayout()
        t = QLabel("<p>Escaneia uma página de teste já impressa e mede as <b>faixas claras</b> dentro das áreas "
                   "escuras (bicos falhando, alinhamento ou avanço do papel) e a <b>densidade do preto</b> "
                   "(reflexão em relação ao papel; bom ≈ 0,10).</p><p>Espere a impressora terminar de imprimir "
                   "e coloque a página virada para baixo, encostada no canto da seta do vidro.</p>")
        t.setWordWrap(True)
        left.addWidget(t)
        ok, why = scanqa.available()
        b1 = QPushButton("Escanear e analisar")
        b1.setEnabled(ok)
        b1.clicked.connect(self.scan)
        b2 = QPushButton("Analisar um arquivo...")
        b2.setEnabled(ok)
        b2.clicked.connect(self.pick)
        left.addWidget(b1)
        left.addWidget(b2)
        if not ok:
            left.addWidget(QLabel(f"<i>Indisponível: {why}</i>"))
        self.result = QLabel()
        self.result.setWordWrap(True)
        self.result.setTextInteractionFlags(Qt.TextSelectableByMouse)
        left.addWidget(self.result)
        left.addStretch()
        lay.addLayout(left, 1)
        self.preview = QLabel()
        self.preview.setMinimumWidth(320)
        self.preview.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.preview, 1)

    def scan(self):
        if not confirm(self, "Escanear", "A página está no vidro e a impressora já parou?"):
            return
        self.result.setText("Escaneando a 300 dpi...")
        run_async(lambda: scanqa.analyse(scanqa.scan(self.ctx.usb_queue, self.ctx.host)),
                  on_done=self.show_result,
                  on_error=lambda m: self.result.setText(f"<span style='color:#c00'>{m}</span>"))

    def pick(self):
        path, _ = QFileDialog.getOpenFileName(self, "Scan para analisar", str(SCAN_DIR), "Imagens (*.png *.jpg *.tif)")
        if path:
            self.result.setText("Analisando...")
            run_async(scanqa.analyse, Path(path), on_done=self.show_result,
                      on_error=lambda m: self.result.setText(f"<span style='color:#c00'>{m}</span>"))

    def show_result(self, r):
        k = r["black_reflectance"]
        period = f"{r['band_period_mm']} mm" if r["band_period_mm"] else "sem período"
        self.result.setText(
            f"<p><b>Arquivo:</b> {Path(r['file']).name}<br><b>Papel (RGB):</b> {r['paper_rgb']}<br>"
            f"<b>Preto (reflexão R, G, B):</b> {k[0]:.2f}, {k[1]:.2f}, {k[2]:.2f} (bom ≈ 0,10)<br>"
            f"<b>Linhas claras em áreas escuras:</b> {r['bands']} ({period})</p>"
            "<p>Faixas com período fixo (~8 mm) e teste de bicos perfeito apontam para alinhamento ou avanço "
            "do papel; faixas irregulares com falhas no teste de bicos, para bicos entupidos.</p>")
        self.preview.setPixmap(QPixmap(r["file"]).scaledToWidth(320, Qt.SmoothTransformation))
        history.log("scan", f"{Path(r['file']).name}: preto {k[0]:.2f}, {r['bands']} linhas, {period}")
        self.ctx.log_changed.emit()


# ------------------------------------------------------------------------------- info
class InfoTab(Tab):
    def __init__(self, ctx, window):
        super().__init__(ctx, window)
        lay = QVBoxLayout(self)
        self.table = kv_table([])
        lay.addWidget(self.table)
        b = QPushButton("Atualizar")
        b.clicked.connect(self.refresh)
        lay.addWidget(b, 0, Qt.AlignLeft)

    def refresh(self):
        """Everything here runs external commands (lpstat, lpinfo, escputil, a Python for the
        add-on) or asks the printer, so it is gathered in the background; the tab shows at once."""
        dev, host, reinkpy = self.ctx.device, self.ctx.host, self.ctx.settings.reinkpy_python
        uq, nq = self.ctx.usb_queue, self.ctx.net_queue
        head = [(APP_NAME, __version__),
                ("Impressora", f"{self.ctx.printer_name} (detectada por {dev.source})" if dev else "não detectada"),
                ("Comandos de manutenção", ("sim" if dev.remote_commands else "não") if dev and dev.cmd else "?")]
        fill_table(self.table, head + [("", "carregando…")])

        def local():
            return head + [
                ("Fila USB", f"{uq}: {cupsq.queue_uri(uq)}" if uq else "não existe"),
                ("Fila de rede", f"{nq}: {cupsq.queue_uri(nq)}" if nq else "não existe"),
                ("Driver", (cupsq.find_ppd(dev.mdl) if dev and dev.mdl else "") or "não encontrado"),
                ("Modelo no Gutenprint", devmod.gutenprint_model(dev) or "desconhecido"),
                ("escputil", "instalado" if usb.have("escputil") else "não instalado"),
                ("reinkpy", waste.find_python(reinkpy) or "não instalado")]

        def printer(base):
            if not host:
                return base
            try:
                wc = WebConfig(host)
                prod, hw = wc.product(), wc.hardware()
            except Exception as e:  # noqa: BLE001  (the local part is still worth showing)
                return base + [("Web Config", str(e))]
            return [(pt(k), v) for k, v in prod.items() if v] + [(pt(k), v) for k, v in hw] + base

        run_async(lambda: printer(local()), on_done=lambda rows: fill_table(self.table, rows),
                  on_error=lambda m: self.win.statusBar().showMessage(m, 8000))


# ----------------------------------------------------------------------------- history
class HistoryTab(Tab):
    def __init__(self, ctx, window):
        super().__init__(ctx, window)
        lay = QVBoxLayout(self)
        self.table = kv_table([], ("Quando", "O quê", "Detalhe"))
        lay.addWidget(self.table)
        ctx.log_changed.connect(self.refresh)

    def refresh(self):
        fill_table(self.table, [(ts.replace("T", " "), history.KINDS.get(k, k), d) for ts, k, d in history.events()])
