"""Step-by-step dialogs: guided cleaning, head alignment, Wi-Fi setup, reinkpy install."""
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QProgressBar, QPushButton, QRadioButton, QSpinBox,
                               QStackedWidget, QVBoxLayout, QWidget)

from ..core import device as devmod
from ..core import history, usb, waste
from ..core.config import VENV_DIR
from ..core.align import AlignmentSession
from ..core.webconfig import WebConfig
from .base import confirm, error_box, info_box, run_async

WAIT_AFTER_CLEAN = 45


# --------------------------------------------------------------------------- cleaning
class GuidedCleaningDialog(QDialog):
    """Nozzle check -> 'any gaps?' -> cleaning -> wait -> nozzle check, like limpeza_turbo.py."""
    MODES = [("Normal", 2), ("Turbo", 3), ("Profundo", 5)]  # cycles = cleanings + 1

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("Limpeza guiada dos bicos")
        self.setMinimumWidth(520)
        self.cycle = 0
        self.cycles = 3
        lay = QVBoxLayout(self)
        n = history.count_today("clean", "guided")
        warn = (f"<p style='color:#b35c00'><b>Já houve {n} limpeza(s) hoje.</b> Cada limpeza gasta tinta "
                "e enche as almofadas.</p>") if n >= ctx.settings.cleanings_warn_per_day else ""
        intro = QLabel("<p>Imprime o teste de bicos, pergunta se há falhas e só limpa se houver. "
                       "Repete até o teste sair perfeito ou até o limite do modo.</p>" + warn)
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.group = QButtonGroup(self)
        row = QHBoxLayout()
        for i, (name, c) in enumerate(self.MODES):
            rb = QRadioButton(f"{name} (até {c - 1} limpeza{'s' if c > 2 else ''})")
            rb.setChecked(i == 1)
            self.group.addButton(rb, c)
            row.addWidget(rb)
        lay.addLayout(row)
        self.state = QLabel("Coloque papel A4 na bandeja.")
        self.state.setWordWrap(True)
        lay.addWidget(self.state)
        self.bar = QProgressBar()
        self.bar.setVisible(False)
        lay.addWidget(self.bar)
        btns = QHBoxLayout()
        self.start_btn = QPushButton("Iniciar com o teste de bicos")
        self.ok_btn = QPushButton("Perfeito")
        self.bad_btn = QPushButton("Há falhas")
        self.close_btn = QPushButton("Fechar")
        for b in (self.start_btn, self.ok_btn, self.bad_btn, self.close_btn):
            btns.addWidget(b)
        self.ok_btn.hide()
        self.bad_btn.hide()
        lay.addLayout(btns)
        self.start_btn.clicked.connect(self.start)
        self.ok_btn.clicked.connect(self.perfect)
        self.bad_btn.clicked.connect(self.faults)
        self.close_btn.clicked.connect(self.reject)

    def _busy(self, text):
        self.state.setText(text)
        self.bar.setRange(0, 0)
        self.bar.setVisible(True)
        for b in (self.start_btn, self.ok_btn, self.bad_btn):
            b.setEnabled(False)

    def _fail(self, msg):
        self.bar.setVisible(False)
        self.start_btn.setEnabled(True)
        self.state.setText(f"<span style='color:#c00'>{msg}</span>")

    def start(self):
        self.cycles = self.group.checkedId()
        self.cycle = 1
        for b in self.group.buttons():
            b.setEnabled(False)
        self.start_btn.hide()
        self.nozzle()

    def nozzle(self):
        self._busy(f"Imprimindo o teste de bicos ({self.cycle}/{self.cycles})...")
        run_async(usb.nozzle_check, self.ctx.usb_queue, self.ctx.host,
                  on_done=lambda _: self.ask(), on_error=self._fail)

    def ask(self):
        history.log("nozzle", f"limpeza guiada, ciclo {self.cycle}")
        self.bar.setVisible(False)
        self.state.setText("Olhe o teste impresso. As linhas de <b>todas</b> as cores estão completas, sem falhas?")
        self.ok_btn.show()
        self.bad_btn.show()
        self.ok_btn.setEnabled(True)
        self.bad_btn.setEnabled(True)

    def perfect(self):
        history.log("guided", f"teste perfeito após {self.cycle - 1} limpeza(s)")
        self.ok_btn.hide()
        self.bad_btn.hide()
        self.state.setText(f"<b>Cabeça OK</b> após {self.cycle - 1} limpeza(s). Nenhuma limpeza adicional necessária.")
        self.ctx.log_changed.emit()

    def faults(self):
        if self.cycle >= self.cycles:
            history.log("guided", f"falhas persistem após {self.cycle - 1} limpeza(s)")
            self.ok_btn.hide()
            self.bad_btn.hide()
            self.state.setText("<b>As falhas continuam.</b> Deixe a impressora desligada de 6 a 12 horas para a "
                               "tinta amolecer o entupimento e rode de novo. Se continuar, pode haver ar na "
                               "cabeça ou bicos secos.")
            self.ctx.log_changed.emit()
            return
        self._busy(f"Limpando a cabeça ({self.cycle}/{self.cycles - 1})...")
        run_async(usb.head_clean, self.ctx.usb_queue, self.ctx.host,
                  on_done=lambda _: self._cleaned(), on_error=self._fail)

    def _cleaned(self):
        history.log("clean", f"limpeza guiada {self.cycle}/{self.cycles - 1}")
        self.ctx.log_changed.emit()
        self.cycle += 1
        self.bar.setRange(0, WAIT_AFTER_CLEAN)
        self.bar.setValue(0)
        self.t0 = time.time()
        self.state.setText(f"Esperando {WAIT_AFTER_CLEAN} s para a tinta assentar...")
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(500)

    def _tick(self):
        el = time.time() - self.t0
        self.bar.setValue(int(el))
        if el >= WAIT_AFTER_CLEAN:
            self.timer.stop()
            self.nozzle()


# -------------------------------------------------------------------------- alignment
class AlignmentWizard(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.session = None
        self.setWindowTitle("Alinhamento da cabeça de impressão (experimental)")
        self.setMinimumWidth(600)
        lay = QVBoxLayout(self)
        self.pages = QStackedWidget()
        lay.addWidget(self.pages)
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.hide()
        lay.addWidget(self.bar)

        # 0: warning
        p0 = QWidget()
        l0 = QVBoxLayout(p0)
        gp = devmod.gutenprint_model(ctx.device) or "desconhecido"
        t = QLabel(f"<p>Usa o alinhamento do <b>gutenprint</b> (escputil) com o modelo <b>{gp}</b>. O próprio "
                   "gutenprint avisa que o procedimento <b>não é aprovado pelo fabricante</b> e que, mal usado, "
                   "pode piorar a impressão.</p>"
                   "<p><b>Ainda não foi testado em impressora real.</b> Os valores só são gravados se você "
                   "escolher <i>Salvar</i> no fim; até lá dá para sair sem mudar nada.</p>"
                   "<p>Gasta 2 folhas A4 (padrões e verificação).</p>")
        t.setWordWrap(True)
        l0.addWidget(t)
        self.agree = QCheckBox("Entendo os riscos e quero continuar")
        l0.addWidget(self.agree)
        b0 = QPushButton("Começar")
        b0.clicked.connect(self.begin)
        self.agree.toggled.connect(b0.setEnabled)
        b0.setEnabled(False)
        l0.addWidget(b0)
        self.pages.addWidget(p0)

        # 1: print patterns
        p1 = QWidget()
        l1 = QVBoxLayout(p1)
        self.p1_text = QLabel()
        self.p1_text.setWordWrap(True)
        l1.addWidget(self.p1_text)
        b1 = QPushButton("Imprimir os padrões de alinhamento")
        b1.clicked.connect(self.print_patterns)
        l1.addWidget(b1)
        self.pages.addWidget(p1)

        # 2: choices
        p2 = QWidget()
        self.form = QFormLayout(p2)
        self.spins = []
        self.pages.addWidget(p2)

        # 3: save or quit
        p3 = QWidget()
        l3 = QVBoxLayout(p3)
        self.p3_text = QLabel()
        self.p3_text.setWordWrap(True)
        l3.addWidget(self.p3_text)
        row = QHBoxLayout()
        bs = QPushButton("Salvar na impressora")
        bq = QPushButton("Sair sem salvar")
        bs.clicked.connect(self.save)
        bq.clicked.connect(self.quit_nosave)
        row.addWidget(bs)
        row.addWidget(bq)
        l3.addLayout(row)
        self.pages.addWidget(p3)

        close = QDialogButtonBox(QDialogButtonBox.Close)
        close.rejected.connect(self.reject)
        lay.addWidget(close)

    def _wait(self, text):
        self.msg.setText(text)
        self.bar.show()
        self.pages.setEnabled(False)

    def _ready(self, text=""):
        self.msg.setText(text)
        self.bar.hide()
        self.pages.setEnabled(True)

    def _fail(self, m):
        self._ready(f"<span style='color:#c00'>{m}</span>")
        if self.session:
            self.session.close()
            self.session = None
        self.pages.setCurrentIndex(0)

    def begin(self):
        def work():
            usb.preflight(self.ctx.usb_queue, self.ctx.host)
            s = AlignmentSession(self.ctx.usb_queue, devmod.gutenprint_model(self.ctx.device))
            s.start()
            return s
        self._wait("Preparando o escputil...")
        run_async(work, on_done=self._started, on_error=self._fail)

    def _started(self, s):
        self.session = s
        self.p1_text.setText(f"<p>São <b>{s.passes} padrões</b>, cada um com pares de linhas numerados de 1 a "
                             f"<b>{s.choices}</b>. Coloque uma folha A4 na bandeja.</p>")
        self._ready()
        self.pages.setCurrentIndex(1)

    def print_patterns(self):
        self._wait("Imprimindo os padrões...")
        run_async(self.session.print_patterns, on_done=lambda _: self._patterns_done(), on_error=self._fail)

    def _patterns_done(self):
        while self.form.rowCount():
            self.form.removeRow(0)
        self.spins = []
        info = QLabel(f"Em cada padrão, escolha o par de linhas que forma <b>uma única linha reta</b> "
                      f"(use lupa se puder). O par do meio é o {(self.session.choices + 1) // 2}.")
        info.setWordWrap(True)
        self.form.addRow(info)
        for i in range(self.session.passes):
            sp = QSpinBox()
            sp.setRange(1, self.session.choices)
            sp.setValue((self.session.choices + 1) // 2)
            self.spins.append(sp)
            self.form.addRow(f"Padrão {i + 1}:", sp)
        self.p2_btn = QPushButton("Aplicar e imprimir a verificação")
        self.p2_btn.clicked.connect(self.apply)
        self.form.addRow(self.p2_btn)
        self._ready("Coloque outra folha A4 antes de aplicar.")
        self.pages.setCurrentIndex(2)

    def apply(self):
        vals = [s.value() for s in self.spins]
        self._wait("Aplicando e imprimindo a verificação...")
        run_async(self.session.answer, vals, on_done=lambda _: self._verify(vals), on_error=self._fail)

    def _verify(self, vals):
        self.vals = vals
        mid = (self.session.choices + 1) // 2
        self.p3_text.setText(f"<p>Confira a folha de verificação: em cada padrão o melhor par agora deve ser o "
                             f"<b>{mid}</b>.</p><p>Se estiver certo, salve. Se não, saia sem salvar e repita.</p>")
        self._ready()
        self.pages.setCurrentIndex(3)

    def save(self):
        if not confirm(self, "Salvar alinhamento", "Gravar os valores na impressora?", danger=True):
            return
        self._wait("Gravando...")
        run_async(self.session.save, on_done=lambda _: self._end(True), on_error=self._fail)

    def quit_nosave(self):
        self._wait("Saindo sem salvar...")
        run_async(self.session.quit, on_done=lambda _: self._end(False), on_error=self._fail)

    def _end(self, saved):
        history.log("align", f"{'salvo' if saved else 'não salvo'}: {self.vals}")
        self.ctx.log_changed.emit()
        self.session = None
        self._ready("Alinhamento salvo na impressora." if saved else "Saiu sem salvar. Nada foi gravado.")
        self.pages.setEnabled(False)

    def reject(self):
        if self.session:
            self.session.close()
            self.session = None
        super().reject()


# ------------------------------------------------------------------------------ Wi-Fi
class WifiSetupDialog(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("Configurar o Wi-Fi da impressora")
        self.setMinimumSize(520, 460)
        lay = QVBoxLayout(self)
        t = QLabel(f"<p>A impressora (em <b>{ctx.host or '?'}</b>) procura as redes e você escolhe uma. "
                   "A senha vai direto para a impressora e não fica salva neste PC. Confira no manual se ela "
                   "usa só <b>2,4 GHz</b>.</p><p>Depois de aplicar, a impressora troca de rede e este endereço deixa "
                   "de responder.</p>")
        t.setWordWrap(True)
        lay.addWidget(t)
        self.scan_btn = QPushButton("Buscar redes")
        self.scan_btn.clicked.connect(self.scan)
        lay.addWidget(self.scan_btn)
        self.list = QListWidget()
        lay.addWidget(self.list)
        form = QFormLayout()
        self.manual = QLineEdit()
        self.manual.setPlaceholderText("opcional: rede oculta")
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        self.pw2 = QLineEdit()
        self.pw2.setEchoMode(QLineEdit.Password)
        form.addRow("Rede (SSID) manual:", self.manual)
        form.addRow("Senha:", self.pw)
        form.addRow("Confirmar senha:", self.pw2)
        lay.addLayout(form)
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg)
        bb = QDialogButtonBox(QDialogButtonBox.Apply | QDialogButtonBox.Close)
        bb.button(QDialogButtonBox.Apply).setText("Aplicar na impressora")
        bb.button(QDialogButtonBox.Apply).clicked.connect(self.apply)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def scan(self):
        if not self.ctx.host:
            self.msg.setText("Impressora não encontrada na rede.")
            return
        self.scan_btn.setEnabled(False)
        self.msg.setText("A impressora está buscando redes (até 90 s)...")
        run_async(WebConfig(self.ctx.host).wifi_scan, on_done=self._list, on_error=self._err)

    def _list(self, nets):
        self.scan_btn.setEnabled(True)
        self.list.clear()
        for key, ssid, sec in nets:
            it = QListWidgetItem(f"{ssid}    ({sec})")
            it.setData(Qt.UserRole, (key, ssid))
            self.list.addItem(it)
        self.msg.setText(f"{len(nets)} rede(s) encontrada(s).")

    def _err(self, m):
        self.scan_btn.setEnabled(True)
        self.msg.setText(f"<span style='color:#c00'>{m}</span>")

    def apply(self):
        manual = self.manual.text().strip()
        item = self.list.currentItem()
        if not manual and not item:
            self.msg.setText("Escolha uma rede da lista ou digite o SSID.")
            return
        if self.pw.text() != self.pw2.text():
            self.msg.setText("As senhas não conferem.")
            return
        key, ssid = item.data(Qt.UserRole) if item else ("", manual)
        if not confirm(self, "Aplicar", f"Conectar a impressora à rede “{manual or ssid}”?"):
            return
        pw = self.pw.text()
        self.pw.clear()
        self.pw2.clear()
        self.msg.setText("Enviando...")
        run_async(WebConfig(self.ctx.host).wifi_connect, key, pw, manual,
                  on_done=self._done, on_error=self._err)

    def _done(self, ssid):
        history.log("wifi", f"rede {ssid}")
        self.ctx.log_changed.emit()
        self.msg.setText(f"Configuração enviada para a rede <b>{ssid}</b>. A impressora vai reiniciar o "
                         "Wi-Fi; em cerca de 1 minuto use <i>Atualizar</i> para encontrá-la de novo.")


# --------------------------------------------------------------------------- reinkpy
class InstallReinkpyDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Instalar reinkpy")
        self.setMinimumSize(560, 320)
        self.python = None
        lay = QVBoxLayout(self)
        t = QLabel("<p>A leitura e o reset do contador da almofada usam a biblioteca <b>reinkpy</b> "
                   "(Codeberg, licença AGPL-3.0-or-later). Ela é instalada num ambiente Python próprio do "
                   f"programa, em <code>{VENV_DIR}</code>. Precisa de internet e do "
                   "<code>git</code>.</p>")
        t.setWordWrap(True)
        lay.addWidget(t)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        lay.addWidget(self.log)
        bb = QDialogButtonBox()
        self.go = bb.addButton("Instalar", QDialogButtonBox.AcceptRole)
        bb.addButton(QDialogButtonBox.Close).clicked.connect(self.reject)
        self.go.clicked.connect(self.install)
        lay.addWidget(bb)

    def install(self):
        self.go.setEnabled(False)
        lines = []
        run_async(waste.install_reinkpy, log=lines.append,
                  on_done=lambda py: self._ok(py, lines), on_error=lambda m: self._bad(m, lines))
        self.log.appendPlainText("Instalando... (pode levar alguns minutos)")

    def _ok(self, py, lines):
        self.python = py
        self.log.appendPlainText("\n".join(lines))
        info_box(self, "reinkpy", "reinkpy instalado.")
        self.accept()

    def _bad(self, m, lines):
        self.log.appendPlainText("\n".join(lines) + "\nERRO: " + m)
        self.go.setEnabled(True)
        error_box(self, "reinkpy", m)


# ------------------------------------------------------------------------------- ink
class InkLevelsDialog(QDialog):
    """Enter the level of each tank, as seen through the tank window."""

    def __init__(self, estimates, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Informar níveis de tinta")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        t = QLabel("<p>Olhe os tanques pela janela frontal e informe quanto há em cada um, de 0% (vazio) a 100% "
                   "(cheio, na linha superior). A partir daí o programa estima o gasto pelas páginas impressas e "
                   "pelas limpezas.</p><p>Se você corrigir um nível que já estava sendo estimado, a estimativa "
                   "daquele tanque se ajusta ao seu uso. Marque <b>Recarga</b> quando tiver acabado de colocar "
                   "tinta.</p>")
        t.setWordWrap(True)
        lay.addWidget(t)
        form = QFormLayout()
        self.spins, self.refill = {}, {}
        for e in estimates:
            row = QHBoxLayout()
            sp = QSpinBox()
            sp.setRange(0, 100)
            sp.setSuffix(" %")
            sp.setValue(round(e.level) if e.known else 50)
            cb = QCheckBox("Recarga")
            cb.toggled.connect(lambda on, s=sp: on and s.setValue(100))
            row.addWidget(sp)
            row.addWidget(cb)
            hint = QLabel(f"estimado: {e.level:.0f}%" if e.known else "ainda não informado")
            hint.setStyleSheet("color: #666")
            row.addWidget(hint, 1)
            self.spins[e.tank], self.refill[e.tank] = sp, cb
            form.addRow(f"{e.tank}:", row)
        lay.addLayout(form)
        pb = QPushButton("Ler de uma foto dos tanques...")
        pb.clicked.connect(self.from_photo)
        lay.addWidget(pb, 0, Qt.AlignLeft)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def from_photo(self):
        d = PhotoLevelsDialog(self)
        if d.exec():
            for tank, level in d.levels().items():
                self.spins[tank].setValue(round(level))

    def values(self):
        return ({t: float(sp.value()) for t, sp in self.spins.items()},
                {t for t, cb in self.refill.items() if cb.isChecked()})


# ------------------------------------------------------------------- ink from a photo
class PhotoCanvas(QWidget):
    """Shows the photo; the user drags one rectangle per tank window."""
    COLORS = {"Preto": "#ffffff", "Ciano": "#00a3e0", "Magenta": "#e0007a", "Amarelo": "#f2d600"}

    def __init__(self, on_rect):
        super().__init__()
        self.img = None
        self.pix = None
        self.on_rect = on_rect
        self.readings = []
        self.drag = None
        self.setMinimumSize(560, 400)
        self.setCursor(Qt.CrossCursor)

    def set_image(self, img):
        from PySide6.QtGui import QPixmap
        self.img, self.readings = img, []
        self.pix = QPixmap.fromImage(img)
        self.update()

    def _geom(self):
        s = min(self.width() / self.img.width(), self.height() / self.img.height())
        w, h = self.img.width() * s, self.img.height() * s
        return s, (self.width() - w) / 2, (self.height() - h) / 2

    def _to_img(self, pt):
        s, ox, oy = self._geom()
        return int((pt.x() - ox) / s), int((pt.y() - oy) / s)

    def mousePressEvent(self, ev):
        if self.img is not None and ev.button() == Qt.LeftButton:
            self.drag = (ev.position(), ev.position())

    def mouseMoveEvent(self, ev):
        if self.drag:
            self.drag = (self.drag[0], ev.position())
            self.update()

    def mouseReleaseEvent(self, ev):
        if not self.drag:
            return
        from PySide6.QtCore import QRect
        (x0, y0), (x1, y1) = self._to_img(self.drag[0]), self._to_img(ev.position())
        self.drag = None
        rect = QRect(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))
        self.on_rect(rect)
        self.update()

    def paintEvent(self, _):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QPainter, QPen
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#2b2b2b"))
        if self.img is None:
            p.setPen(QColor("#ccc"))
            p.drawText(self.rect(), Qt.AlignCenter, "Abra uma foto dos tanques")
            return
        s, ox, oy = self._geom()
        p.drawPixmap(QRectF(ox, oy, self.img.width() * s, self.img.height() * s), self.pix,
                     QRectF(self.pix.rect()))
        for r in self.readings:
            c = QColor(self.COLORS.get(r.tank, "#fff"))
            box = QRectF(ox + r.rect.x() * s, oy + r.rect.y() * s, r.rect.width() * s, r.rect.height() * s)
            p.setPen(QPen(c, 2, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(box)
            y = oy + r.line_y * s
            p.setPen(QPen(QColor("#ff3030"), 3))
            p.drawLine(int(box.left() - 6), int(y), int(box.right() + 6), int(y))
            short = {"Preto": "BK", "Amarelo": "Y", "Magenta": "M", "Ciano": "C"}.get(r.tank, "")
            label = f"{short} {r.level:.0f}%" + ("?" if r.confidence < 0.5 else "")
            tw = p.fontMetrics().horizontalAdvance(label) + 8
            lx = box.center().x() - tw / 2
            p.fillRect(QRectF(lx, box.top() - 18, tw, 16), QColor(0, 0, 0, 190))
            p.setPen(c if r.tank != "Preto" else QColor("#ffffff"))
            p.drawText(QRectF(lx, box.top() - 18, tw, 16), Qt.AlignCenter, label)
        if self.drag:
            p.setPen(QPen(QColor("#ffffff"), 1, Qt.DashLine))
            a, b = self.drag
            p.drawRect(QRectF(a, b).normalized())


class PhotoLevelsDialog(QDialog):
    """Reads the ink levels from a photo of the tank windows."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Ler níveis de tinta de uma foto")
        self.resize(900, 700)
        lay = QVBoxLayout(self)
        t = QLabel("<p><b>1.</b> Tire uma foto de frente dos tanques, com boa luz e sem reflexo nas janelas, e abra-a. "
                   "<b>2.</b> Escolha o tanque e arraste um retângulo sobre a janela dele, <b>da marca mais baixa "
                   "(0%) até a mais alta (100%)</b>. A ordem na impressora é BK, Y, M, C, e o programa avança "
                   "sozinho para o próximo. <b>3.</b> Confira a linha vermelha em cada tanque; para refazer um, "
                   "escolha-o de novo e marque outra vez.</p>")
        t.setWordWrap(True)
        lay.addWidget(t)
        row = QHBoxLayout()
        ob = QPushButton("Abrir foto...")
        ob.clicked.connect(self.open)
        cb = QPushButton("Limpar marcações")
        cb.clicked.connect(self.clear)
        row.addWidget(ob)
        row.addWidget(cb)
        row.addSpacing(20)
        row.addWidget(QLabel("Marcando:"))
        self.order = [("Preto", "BK"), ("Amarelo", "Y"), ("Magenta", "M"), ("Ciano", "C")]
        self.pick = QButtonGroup(self)
        for i, (name, short) in enumerate(self.order):
            rb = QRadioButton(f"{short} ({name})")
            rb.setChecked(i == 0)
            self.pick.addButton(rb, i)
            row.addWidget(rb)
        row.addStretch()
        lay.addLayout(row)
        self.canvas = PhotoCanvas(self.add_rect)
        lay.addWidget(self.canvas, 1)
        self.msg = QLabel()
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Usar estes níveis")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def open(self, path=None):
        from PySide6.QtWidgets import QFileDialog

        from ..core import inkphoto
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Foto dos tanques", "",
                                                  "Imagens (*.jpg *.jpeg *.png *.webp *.bmp)")
        if not path:
            return
        try:
            self.canvas.set_image(inkphoto.load(path))
        except ValueError as e:
            error_box(self, "Foto", str(e))
            return
        self.msg.setText("Marque as quatro janelas.")

    def add_rect(self, rect):
        from ..core import inkphoto
        tank = self.order[self.pick.checkedId()][0]
        try:
            r = inkphoto.analyse(self.canvas.img, rect, tank)
        except ValueError as e:
            self.msg.setText(str(e))
            return
        # a new mark of the same tank replaces the old one; then move on to the next unmarked tank
        self.canvas.readings = [x for x in self.canvas.readings if x.tank != r.tank] + [r]
        done = {x.tank for x in self.canvas.readings}
        for i, (name, _) in enumerate(self.order):
            if name not in done:
                self.pick.button(i).setChecked(True)
                break
        self.show_summary()

    def clear(self):
        self.canvas.readings = []
        self.canvas.update()
        self.show_summary()

    def show_summary(self):
        rs = sorted(self.canvas.readings, key=lambda r: ["Preto", "Ciano", "Magenta", "Amarelo"].index(r.tank))
        parts = [f"{r.tank}: {r.level:.0f}%" + (" (confira: pouco contraste)" if r.confidence < 0.5 else "")
                 for r in rs]
        falta = [t for t in ("Preto", "Ciano", "Magenta", "Amarelo") if t not in {r.tank for r in rs}]
        self.msg.setText(" · ".join(parts) + (f"<br>Falta marcar: {', '.join(falta)}" if falta else ""))

    def levels(self) -> dict:
        return {r.tank: r.level for r in self.canvas.readings}
