"""Scan a printed test page with the printer's own scanner and measure banding and density.

Same method as scan_analise.py: only the epsonscan2 SANE backend is probed (the
epsonds backend also opens the printer and causes needless USB traffic), the scan
is refused while the printer is printing, and the analysis looks for light lines
inside dark areas and for the darkest black relative to the paper.
"""
import os
import time
from datetime import datetime
from pathlib import Path

from .config import CACHE_DIR, SCAN_DIR
from .proc import have, run
from .usb import usb_guard

DPI = 300


def available() -> tuple[bool, str]:
    if not have("scanimage"):
        return False, "scanimage não instalado (pacote sane / sane-utils)"
    try:
        import numpy  # noqa: F401
        from PIL import Image  # noqa: F401
    except ImportError:
        return False, "faltam numpy e pillow (python-numpy, python-pillow)"
    return True, ""


def _env():
    cfg = CACHE_DIR / "sane"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "dll.conf").write_text("epsonscan2\n")
    return dict(os.environ, SANE_CONFIG_DIR=f"{cfg}:")


def find_scanner(wait: int = 30) -> str | None:
    env = _env()
    for _ in range(max(1, wait // 3)):
        out = run(["scanimage", "-f", "%d%n"], timeout=30, env=env).out
        dev = next((ln for ln in out.splitlines() if ln.startswith("epsonscan2")), None)
        if dev:
            return dev
        time.sleep(3)
    return None


def scan(queue: str, host: str = "", name: str = "") -> Path:
    from PIL import Image
    SCAN_DIR.mkdir(parents=True, exist_ok=True)
    name = name or f"scan-{datetime.now():%Y%m%d-%H%M%S}"
    raw = SCAN_DIR / f"{name}_raw.png"
    with usb_guard(queue, host):
        dev = find_scanner()
        if not dev:
            raise RuntimeError("scanner não encontrado")
        err = ""
        for _ in range(3):
            r = run(["scanimage", "-d", dev, "--resolution", str(DPI), "--format=png", "-o", str(raw)],
                    timeout=240, env=_env())
            if r.ok:
                break
            err = r.err.strip()
            time.sleep(10)
        else:
            raise RuntimeError(f"falha no scan: {err}")
    out = SCAN_DIR / f"{name}_{DPI}dpi.png"
    Image.open(raw).rotate(180).save(out)  # the glass returns the page upside down
    raw.unlink(missing_ok=True)
    return out


def analyse(path: Path) -> dict:
    import numpy as np
    from PIL import Image
    im = Image.open(path).convert("RGB")
    a = np.asarray(im)
    g = np.asarray(im.convert("L")).astype(int)
    paper = np.percentile(a.reshape(-1, 3), 97, axis=0)
    res = {"file": str(path), "size": im.size, "paper_rgb": tuple(int(x) for x in paper)}
    # darkest 60x60 block relative to paper
    h, w = g.shape
    best = (999.0, 0, 0)
    for y in range(0, h - 60, 30):
        row = g[y:y + 60]
        for x in range(0, w - 60, 30):
            m = row[:, x:x + 60].mean()
            if m < best[0]:
                best = (m, y, x)
    _, y, x = best
    block = a[y:y + 60, x:x + 60].reshape(-1, 3).mean(0) / paper
    res["black_reflectance"] = tuple(round(float(v), 3) for v in block)
    # light lines between dark neighbours 10 px above and below
    d = 10
    up, mid, dn = g[:-2 * d], g[d:-d], g[2 * d:]
    score = ((up < 120) & (dn < 120) & (mid - np.maximum(up, dn) > 25)).sum(1)
    ys = [i + d for i, s in enumerate(score) if s > 40]
    groups = []
    for yy in ys:
        if groups and yy - groups[-1][-1] <= 4:
            groups[-1].append(yy)
        else:
            groups.append([yy])
    centers = [round(sum(gr) / len(gr)) for gr in groups]
    diffs = [b - a_ for a_, b in zip(centers, centers[1:], strict=False) if 60 <= b - a_ <= 140]
    res["bands"] = len(centers)
    res["band_period_mm"] = round(float(np.median(diffs)) / DPI * 25.4, 1) if diffs else None
    res["band_positions_px"] = centers
    return res
