"""Ink level from a photo of the tank windows.

The user marks each tank window on the photo, from the lower line (0%) to the
upper line (100%), and says which tank it is (the order on the printer is BK, Y,
M, C). Colour is NOT used to tell the tanks apart: on a real ink tank printer (tested on one) the yellow,
magenta and cyan inks look dark grey through the window, and the empty part is
the one with a tint.

For each marked area this module:

1. builds two vertical profiles of the middle 60% of the window (to avoid the
   tank walls): darkness (1 - brightness) and colour saturation;
2. keeps the one that separates the two parts better (Otsu's threshold): the ink
   is the part with the higher value, and it always sits at the bottom;
3. walks up from the bottom until the profile stays below the threshold for at
   least 10% of the height (a reflection band or a graduation mark is thinner):
   that row is the level.

Works best with a straight front photo, even light and no reflection on the
windows. Low contrast between the ink and the empty part is reported as low
confidence instead of guessing.
"""
import colorsys
from dataclasses import dataclass

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QImage, QImageReader

SAMPLE_W, SAMPLE_H = 24, 240
FLAT = 0.085    # below this contrast there is no boundary to find: graduation marks alone give ~0.06, real boundaries >= 0.11
HUES = {"Ciano": 190, "Magenta": 320, "Amarelo": 55}   # degrees


@dataclass
class TankReading:
    tank: str
    level: float          # 0-100
    confidence: float     # 0-1
    line_y: int           # level line in image coordinates (for drawing)
    rect: QRect


def load(path: str) -> QImage:
    r = QImageReader(path)
    r.setAutoTransform(True)        # EXIF orientation from phones
    img = r.read()
    if img.isNull():
        raise ValueError(f"não consegui abrir a imagem ({r.errorString()})")
    return img.convertToFormat(QImage.Format_RGB32)


def _hsv_grid(img: QImage, rect: QRect):
    small = img.copy(rect).scaled(SAMPLE_W, SAMPLE_H, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    x0, x1 = int(SAMPLE_W * 0.2), int(SAMPLE_W * 0.8)
    rows = []
    for y in range(SAMPLE_H):
        row = []
        for x in range(x0, x1):
            c = small.pixel(x, y)
            row.append(colorsys.rgb_to_hsv(((c >> 16) & 255) / 255, ((c >> 8) & 255) / 255, (c & 255) / 255))
        rows.append(row)
    return rows


def _classify(rows) -> str:
    import math
    pix = [p for row in rows for p in row]
    top = sorted(pix, key=lambda p: -p[1])[: max(1, len(pix) // 12)]   # most saturated 8%
    if sum(p[1] for p in top) / len(top) < 0.3:
        return "Preto"
    # circular mean of the hue, weighted by saturation x value (ink pixels dominate)
    x = sum(p[1] * p[2] * math.cos(2 * math.pi * p[0]) for p in top)
    y = sum(p[1] * p[2] * math.sin(2 * math.pi * p[0]) for p in top)
    hue = (math.degrees(math.atan2(y, x)) + 360) % 360
    return min(HUES, key=lambda k: min(abs(hue - HUES[k]), 360 - abs(hue - HUES[k])))


def _otsu(values: list[float]) -> tuple[float, float, float]:
    """Threshold splitting the profile in two groups; returns (threshold, low mean, high mean)."""
    v = sorted(values)
    n = len(v)
    pref = [0.0]
    for x in v:
        pref.append(pref[-1] + x)
    best = (-1.0, v[n // 2], v[0], v[-1])
    for k in range(3, n - 2):                     # at least 3 values on each side
        m0, m1 = pref[k] / k, (pref[n] - pref[k]) / (n - k)
        between = k * (n - k) * (m1 - m0) ** 2
        if between > best[0]:
            best = (between, (v[k - 1] + v[k]) / 2, m0, m1)
    return best[1], best[2], best[3]


def _smooth(prof, k=4):
    return [sum(prof[max(0, i - k): i + k + 1]) / len(prof[max(0, i - k): i + k + 1]) for i in range(len(prof))]


def _profiles(rows) -> dict:
    return {"escuridão": _smooth([sum(1 - p[2] for p in row) / len(row) for row in rows]),
            "saturação": _smooth([sum(p[1] * min(1.0, p[2] * 1.5) for p in row) / len(row) for row in rows])}


def analyse(img: QImage, rect: QRect, tank: str | None = None) -> TankReading:
    """Reads one marked window. Without `tank` the colour is guessed (only reliable on saturated inks)."""
    rect = rect.normalized().intersected(img.rect())
    if rect.width() < 4 or rect.height() < 20:
        raise ValueError("área marcada pequena demais")
    rows = _hsv_grid(img, rect)
    tank = tank or _classify(rows)
    best = None
    for name, prof in _profiles(rows).items():
        thr, lo, hi = _otsu(prof)
        if best is None or hi - lo > best[0]:
            best = (hi - lo, name, prof, thr, lo, hi)
    contrast, _, prof, thr, lo, hi = best
    n = len(prof)
    gap = max(5, n // 10)   # a reflection band is thinner than this; the empty part above the ink is not
    if contrast < FLAT:
        # no visible boundary: the window is all ink or all empty. Say so (confidence 0) instead of
        # looking sure; the dialog shows "?" and the user checks it.
        dark = sum(_profiles(rows)["escuridão"]) / n
        full = dark > 0.45
        level, conf, line = (100.0, 0.0, 0) if full else (0.0, 0.0, n)
    else:
        line = n  # rows from the top; n = empty
        for i in range(n - 1, -1, -1):
            if prof[i] >= thr:
                line = i
            elif i - gap + 1 >= 0 and all(prof[j] < thr for j in range(i - gap + 1, i + 1)):
                break
        level = 100.0 * (n - line) / n
        conf = min(1.0, contrast / 0.2)
    line_y = rect.top() + round(rect.height() * line / n)
    return TankReading(tank, round(max(0.0, min(100.0, level)), 1), round(conf, 2), line_y, rect)
