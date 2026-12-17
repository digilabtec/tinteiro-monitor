"""Ink estimate and photo reading, without a printer.

Run from monitor/: QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v
"""
import os
import random
import sys
import tempfile
import time
import unittest
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="l4150-test-")
for v in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
    os.environ[v] = TMP
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from PySide6.QtCore import QRect, QRectF  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter  # noqa: E402

from l4150_monitor.core import history, ink, inkphoto  # noqa: E402

app = QGuiApplication.instance() or QGuiApplication([])


class InkEstimate(unittest.TestCase):
    def setUp(self):
        Path(TMP, "l4150-monitor", "history.sqlite3").unlink(missing_ok=True)
        self.m = ink.Model()  # 7500 / 6000 pages, 1% per cleaning

    def lv(self, bw, color):
        return {e.tank: e for e in ink.estimate(self.m, bw, color)}

    def test_unknown_until_entered(self):
        self.assertTrue(all(not e.known for e in ink.estimate(self.m, 100, 100)))

    def test_pages_and_cleanings(self):
        ink.set_levels(self.m, {"Preto": 80, "Ciano": 60, "Magenta": 60, "Amarelo": 60}, set(), 0, 0)
        e = self.lv(750, 600)            # black (750+600)/7500 = 18%, colour 600/6000 = 10%
        self.assertAlmostEqual(e["Preto"].level, 62)
        self.assertAlmostEqual(e["Ciano"].level, 50)
        time.sleep(1.1)
        history.log("clean", "test")
        e = self.lv(750, 600)
        self.assertAlmostEqual(e["Preto"].level, 61)
        self.assertAlmostEqual(e["Amarelo"].level, 49)

    def test_calibration_and_refill(self):
        ink.set_levels(self.m, {"Preto": 80, "Ciano": 60, "Magenta": 60, "Amarelo": 60}, set(), 0, 0)
        changes = ink.set_levels(self.m, {"Preto": 50}, set(), 1500, 0)   # estimated 20, real 30
        self.assertEqual(changes["Preto"], (1.0, 1.25))
        self.assertAlmostEqual(self.lv(2250, 0)["Preto"].level, 50 - 10 * 1.25)
        ink.set_levels(self.m, {"Ciano": 100}, {"Ciano"}, 2250, 0)
        e = self.lv(2250, 0)["Ciano"]
        self.assertEqual((e.level, e.factor), (100, 1.0))

    def test_never_below_zero_and_offline(self):
        ink.set_levels(self.m, {"Magenta": 10}, set(), 0, 0)
        self.assertEqual(self.lv(0, 10 ** 6)["Magenta"].level, 0)
        self.assertEqual(self.lv(None, None)["Magenta"].level, 10)


INK = {"Preto": QColor(20, 20, 24), "Ciano": QColor(0, 150, 210), "Magenta": QColor(200, 0, 110),
       "Amarelo": QColor(235, 200, 0)}


def synthetic_photo(levels, seed):
    """Front of the tank unit: milky windows, black one wider, uneven light, a reflection, noise, JPEG."""
    rnd = random.Random(seed)
    img = QImage(900, 700, QImage.Format_RGB32)
    p = QPainter(img)
    p.fillRect(0, 0, 900, 700, QColor(55, 57, 60))
    x, top, h, rects = 180, 150, 380, {}
    for t in ("Preto", "Ciano", "Magenta", "Amarelo"):
        w = 90 if t == "Preto" else 50
        p.fillRect(QRectF(x, top, w, h), QColor(222, 222, 214))
        p.fillRect(QRectF(x, top + h * (1 - levels[t] / 100), w, h * levels[t] / 100), INK[t])
        rects[t] = QRect(x, top, w, h)
        x += w + 28
    g = QLinearGradient(0, 0, 900, 700)
    g.setColorAt(0, QColor(255, 255, 255, 25))
    g.setColorAt(1, QColor(0, 0, 0, 64))
    p.fillRect(0, 0, 900, 700, g)
    p.fillRect(QRectF(150, 260, 520, 22), QColor(255, 255, 255, 60))
    p.end()
    for _ in range(15000):
        xx, yy = rnd.randrange(900), rnd.randrange(700)
        c, d = QColor(img.pixel(xx, yy)), rnd.randint(-8, 8)
        img.setPixel(xx, yy, QColor(*(max(0, min(255, v + d)) for v in (c.red(), c.green(), c.blue()))).rgb())
    path = Path(TMP, f"photo{seed}.jpg")
    img.save(str(path), "JPG", 80)
    return inkphoto.load(str(path)), rects


class InkPhoto(unittest.TestCase):
    CASES = [{"Preto": 70, "Ciano": 45, "Magenta": 15, "Amarelo": 90},
             {"Preto": 95, "Ciano": 10, "Magenta": 100, "Amarelo": 60},
             {"Preto": 5, "Ciano": 33, "Magenta": 77, "Amarelo": 12}]

    def test_reads_level_and_colour(self):
        for n, levels in enumerate(self.CASES):
            img, rects = synthetic_photo(levels, n)
            rnd = random.Random(n)
            for tank, r in rects.items():
                j = [rnd.randint(-5, 5) for _ in range(4)]
                res = inkphoto.analyse(img, r.adjusted(*j))
                with self.subTest(case=n, tank=tank):
                    self.assertEqual(res.tank, tank)
                    self.assertLessEqual(abs(res.level - levels[tank]), 4)

    def test_tiny_mark_is_refused(self):
        img, _ = synthetic_photo(self.CASES[0], 9)
        with self.assertRaises(ValueError):
            inkphoto.analyse(img, QRect(10, 10, 2, 5))


if __name__ == "__main__":
    unittest.main()
