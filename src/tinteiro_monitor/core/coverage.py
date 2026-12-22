"""Ink coverage of a job, measured on the file before it is printed.

Ghostscript renders every page at low resolution; each pixel is split into C, M, Y, K the
simple way (K = 1 - max(R,G,B); neutral grey and black go to K only, a pure colour only to
its own tank). The result is the average coverage of the page (0..1) per ink. The printer driver
uses its own conversion, so this is an estimate, calibrated later by the levels the user enters.

Only PDF and PostScript are measured. Images and other formats are not (the job then keeps
the average weight per page). The CUPS spool of other programs' jobs is not readable by the
user, so only what this program prints is measured.
"""
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtGui import QImage

from . import history
from .proc import run

DPI = 50
MAX_PAGES = 100
SUFFIXES = {".pdf", ".ps", ".eps"}
COLOR_MIN = 0.0005     # colour coverage above this makes it a colour page


@dataclass
class Job:
    pages: int = 0
    bw: int = 0
    color: int = 0
    c: float = 0.0     # sum of the per-page coverages (page equivalents of full ink)
    m: float = 0.0
    y: float = 0.0
    k: float = 0.0

    def of(self, tank: str) -> float:
        return {"Preto": self.k, "Ciano": self.c, "Magenta": self.m, "Amarelo": self.y}[tank]


def page_coverage(img: QImage) -> tuple[float, float, float, float]:
    img = img.convertToFormat(QImage.Format_RGB888)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    raw = bytes(img.constBits())
    sc = sm = sy = sk = 0.0
    for row in range(h):
        line = raw[row * bpl: row * bpl + 3 * w]
        for r, g, b in zip(line[0::3], line[1::3], line[2::3], strict=True):
            mx = max(r, g, b)
            if mx == 255 and min(r, g, b) == 255:
                continue
            k = 255 - mx
            if mx:
                sc += (mx - r) / 255
                sm += (mx - g) / 255
                sy += (mx - b) / 255
            sk += k / 255
    n = float(w * h)
    return sc / n, sm / n, sy / n, sk / n


def measure(path: str, copies: int = 1) -> Job | None:
    """Coverage of the whole job (copies included), or None when the file cannot be measured."""
    p = Path(path)
    if p.suffix.lower() not in SUFFIXES or not shutil.which("gs"):
        return None
    tmp = Path(tempfile.mkdtemp(prefix="cov-"))
    try:
        r = run(["gs", "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-sDEVICE=png16m", f"-r{DPI}",
                 "-dTextAlphaBits=4", "-dGraphicsAlphaBits=4", f"-dLastPage={MAX_PAGES}",
                 f"-sOutputFile={tmp}/p%04d.png", str(p)], timeout=120)
        files = sorted(tmp.glob("p*.png"))
        if not r.ok or not files:
            return None
        job = Job()
        for f in files:
            c, m, y, k = page_coverage(QImage(str(f)))
            job.pages += 1
            job.c += c
            job.m += m
            job.y += y
            job.k += k
            if max(c, m, y) > COLOR_MIN:
                job.color += 1
            else:
                job.bw += 1
        for name in ("pages", "bw", "color", "c", "m", "y", "k"):
            setattr(job, name, getattr(job, name) * max(1, copies))
        return job
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _conn():
    c = history._conn()
    c.execute("CREATE TABLE IF NOT EXISTS coverage (ts TEXT, title TEXT, pages INT, bw INT, color INT,"
              " c REAL, m REAL, y REAL, k REAL)")
    return c


def record(title: str, job: Job) -> None:
    with history._lock, history.db(_conn) as c:
        c.execute("INSERT INTO coverage VALUES (?,?,?,?,?,?,?,?,?)",
                  (history.now(), title, job.pages, job.bw, job.color, job.c, job.m, job.y, job.k))


def since(ts: str) -> Job:
    """Sum of the jobs measured after `ts`."""
    with history._lock, history.db(_conn) as c:
        row = c.execute("SELECT COALESCE(SUM(pages),0), COALESCE(SUM(bw),0), COALESCE(SUM(color),0),"
                        " COALESCE(SUM(c),0), COALESCE(SUM(m),0), COALESCE(SUM(y),0), COALESCE(SUM(k),0)"
                        " FROM coverage WHERE ts > ?", (ts,)).fetchone()
    return Job(*row)
