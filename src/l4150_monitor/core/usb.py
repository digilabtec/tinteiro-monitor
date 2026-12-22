"""Maintenance over USB: nozzle check, head cleaning, status and paper guide cleaning.

One rule for every USB operation (learned the hard way, see SESSAO_2026-12-16.md):
the printer resets its USB port if it is accessed while still printing, and the
Epson Printer Utility makes the ecbd daemon poll the printer all the time. So each
operation takes a lock, refuses to run with jobs queued or while SNMP says the
printer is printing, and closes the utility first.
"""
import fcntl
import re
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from . import cupsq
from .config import CACHE_DIR
from .netstatus import read_status
from .proc import have, run

_thread_lock = threading.Lock()


class UsbBusy(Exception):
    pass


def utility_open() -> bool:
    return run(["pgrep", "-x", "epson-printer-u"]).ok


def close_utility() -> None:
    if utility_open():
        run(["pkill", "-x", "epson-printer-u"])
        time.sleep(3)


@contextmanager
def usb_guard(queue: str, host: str = "", close_util: bool = True):
    if not _thread_lock.acquire(timeout=1):
        raise UsbBusy("outra operação com a impressora está em andamento")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    f = open(CACHE_DIR / "usb.lock", "w")
    try:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise UsbBusy("outro processo está usando a impressora (lock)") from None
        if cupsq.busy(queue):
            raise UsbBusy("há trabalhos na fila de impressão. Espere terminar.")
        if host:
            st = read_status(host)
            if st.reachable and st.printing:
                raise UsbBusy("a impressora ainda está imprimindo. Espere a folha sair.")
        if utility_open():
            if not close_util:
                raise UsbBusy("feche o Epson Printer Utility antes")
            close_utility()
        yield
    finally:
        fcntl.flock(f, fcntl.LOCK_UN)
        f.close()
        _thread_lock.release()


def preflight(queue: str, host: str = "") -> None:
    """Raises UsbBusy if the printer must not be used now (for multi-step tasks)."""
    with usb_guard(queue, host):
        pass


def wait_queue(queue: str, timeout: float = 300) -> None:
    t0 = time.time()
    time.sleep(3)
    while cupsq.busy(queue) and time.time() - t0 < timeout:
        time.sleep(2)
    time.sleep(3)


def _escputil(queue: str, flag: str) -> str:
    if not have("escputil"):
        raise RuntimeError("escputil não instalado (pacote gutenprint / escputil)")
    r = run(["escputil", "-q", "-P", queue, "-u", flag], timeout=120)
    if not r.ok:
        raise RuntimeError((r.err or r.out).strip() or f"escputil {flag} falhou")
    return r.out


def nozzle_check(queue: str, host: str = "") -> None:
    with usb_guard(queue, host):
        _escputil(queue, "-n")
        wait_queue(queue)


def head_clean(queue: str, host: str = "") -> None:
    with usb_guard(queue, host):
        _escputil(queue, "-c")
        wait_queue(queue)


def paper_guide_clean(queue: str, sheets: int = 1) -> str:
    """Feeds plain sheets through the printer, like the Windows 'paper guide cleaning'.

    The ESC/P-R driver may skip a completely blank page, so each sheet carries a
    single 0.5 pt light gray dot in a corner.
    """
    ps = Path(tempfile.mkstemp(prefix="feed-", suffix=".ps")[1])
    pages = "".join(f"%%Page: {i} {i}\n0.9 setgray 20 20 0.5 0.5 rectfill showpage\n"
                    for i in range(1, sheets + 1))
    ps.write_text(f"%!PS-Adobe-3.0\n%%BoundingBox: 0 0 595 842\n%%Pages: {sheets}\n{pages}%%EOF\n")
    try:
        return cupsq.print_file(queue, ps, "Limpeza das guias de papel",
                                {"media": "A4", "MediaType": "PLAIN_NORMAL"})
    finally:
        time.sleep(2)
        ps.unlink(missing_ok=True)


def usb_status(queue: str, host: str = "", node: str = "", gp_model: str = "") -> dict:
    """Status read back over USB (escputil -s on the printer's raw USB device node)."""
    if not node or not Path(node).exists():
        raise RuntimeError("dispositivo USB da impressora não encontrado (o ecbd pode ter assumido a interface)")
    cmd = ["escputil", "-q", "-r", node] + (["-m", gp_model] if gp_model else []) + ["-s"]
    with usb_guard(queue, host):
        r = run(cmd, timeout=40)
    if not r.ok and not r.out:
        raise RuntimeError(r.err.strip() or "escputil -s falhou")
    st = {"status": "", "errors": [], "warnings": [], "raw": r.out}
    for line in r.out.splitlines():
        if m := re.match(r"\s*Status:\s*(.+)", line):
            st["status"] = m.group(1).strip()
        elif m := re.match(r"\s*Error:\s*(.+)", line):
            st["errors"].append(m.group(1).strip())
        elif m := re.match(r"\s*Warning:\s*(.+)", line):
            st["warnings"].append(m.group(1).strip())
    return st


STATUS_PT = {"Idle": "Ociosa", "Busy": "Ocupada", "Printing": "Imprimindo", "Error": "Erro",
             "Cleaning": "Limpando", "Sleeping": "Em repouso", "Waiting": "Aguardando",
             "Paused": "Pausada", "Initializing paper": "Preparando papel",
             "Initializing ink": "Carregando tinta", "Self-Printing": "Imprimindo (interno)"}
ERROR_PT = {"Paper out": "Sem papel", "Paper jam": "Papel preso", "Cover Open": "Tampa aberta",
            "Ink out": "Sem tinta", "Maintenance request": "Almofada de tinta cheia (manutenção)",
            "Maintenance cartridge overflow": "Almofada de tinta cheia",
            "Double feed": "Alimentação dupla", "Miscellaneous paper error": "Erro de papel",
            "Fatal Error": "Erro fatal", "Cleaning impossible": "Limpeza impossível"}


def translate(text: str) -> str:
    for en, pt in {**STATUS_PT, **ERROR_PT}.items():
        if text.startswith(en):
            return pt
    return text
