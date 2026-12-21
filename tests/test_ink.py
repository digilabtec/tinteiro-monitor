"""Ink estimate and photo reading, without a printer.

Run from monitor/: QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v
"""
import os
import random
import shutil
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
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402  (widgets are needed by test_photo_dialog too)

from l4150_monitor.core import coverage, history, ink, inkphoto  # noqa: E402

app = QApplication.instance() or QApplication([])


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


EMPTY_TINT = {"Preto": QColor(228, 224, 205), "Amarelo": QColor(222, 222, 205),
              "Magenta": QColor(226, 205, 212), "Ciano": QColor(205, 212, 226)}
GREY_INK = QColor(112, 116, 128)


def synthetic_photo(levels, seed, style="cor"):
    """Front of the tank unit: black window wider, uneven light, a reflection, graduation marks, noise, JPEG.

    style "cor": coloured ink on a milky window. style "real": what a real L4150 shows through the
    windows (see the validation in monitor/README.md): dark grey ink below, a light tinted empty part above.
    """
    rnd = random.Random(seed)
    img = QImage(900, 700, QImage.Format_RGB32)
    p = QPainter(img)
    p.fillRect(0, 0, 900, 700, QColor(55, 57, 60))
    x, top, h, rects = 180, 150, 380, {}
    for t in ("Preto", "Ciano", "Magenta", "Amarelo"):
        w = 90 if t == "Preto" else 50
        empty = QColor(222, 222, 214) if style == "cor" else EMPTY_TINT[t]
        p.fillRect(QRectF(x, top, w, h), empty)
        p.fillRect(QRectF(x, top + h * (1 - levels[t] / 100), w, h * levels[t] / 100),
                   INK[t] if style == "cor" else GREY_INK)
        for k in range(5):  # graduation marks, thinner than 10% of the height
            p.fillRect(QRectF(x + w * 0.2, top + h * k / 4 - 2, w * 0.6, 4), QColor(255, 255, 255, 90))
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

    def test_reads_level_in_both_styles(self):
        for style in ("cor", "real"):
            for n, levels in enumerate(self.CASES):
                img, rects = synthetic_photo(levels, n, style)
                rnd = random.Random(n)
                for tank, r in rects.items():
                    j = [rnd.randint(-5, 5) for _ in range(4)]
                    res = inkphoto.analyse(img, r.adjusted(*j), tank)
                    with self.subTest(style=style, case=n, tank=tank):
                        self.assertEqual(res.tank, tank)
                        self.assertLessEqual(abs(res.level - levels[tank]), 4)

    def test_real_style_does_not_depend_on_colour(self):
        """On a real L4150 the yellow, magenta and cyan inks look grey: the tank is chosen, not guessed."""
        levels = {"Preto": 50, "Amarelo": 35, "Magenta": 30, "Ciano": 48}
        img, rects = synthetic_photo(levels, 3, "real")
        for tank, r in rects.items():
            self.assertLessEqual(abs(inkphoto.analyse(img, r, tank).level - levels[tank]), 4)

    def test_flat_window_is_not_reported_with_confidence(self):
        img, rects = synthetic_photo({"Preto": 100, "Amarelo": 0, "Magenta": 100, "Ciano": 0}, 5, "real")
        for tank, r in rects.items():
            self.assertEqual(inkphoto.analyse(img, r, tank).confidence, 0.0)

    def test_tiny_mark_is_refused(self):
        img, _ = synthetic_photo(self.CASES[0], 9)
        with self.assertRaises(ValueError):
            inkphoto.analyse(img, QRect(10, 10, 2, 5))


class CoverageWeight(unittest.TestCase):
    def setUp(self):
        Path(TMP, "l4150-monitor", "history.sqlite3").unlink(missing_ok=True)
        self.m = ink.Model()   # reference page = 5% coverage

    def test_measured_job_replaces_average_weight(self):
        ink.set_levels(self.m, {"Preto": 80, "Ciano": 60, "Magenta": 60, "Amarelo": 60}, set(), 0, 0)
        time.sleep(1.1)
        # 10 colour pages with 10% cyan only: twice the reference page, so 20 pages of cyan
        coverage.record("t", coverage.Job(pages=10, bw=0, color=10, c=1.0))
        e = {x.tank: x for x in ink.estimate(self.m, 0, 10)}
        self.assertAlmostEqual(e["Ciano"].level, 60 - 100 * 20 / 6000, places=3)
        self.assertAlmostEqual(e["Magenta"].level, 60, places=3)      # no magenta in the job
        self.assertAlmostEqual(e["Preto"].level, 80, places=3)        # and no K

    def test_unmeasured_pages_keep_average_weight(self):
        ink.set_levels(self.m, {"Preto": 80, "Ciano": 60, "Magenta": 60, "Amarelo": 60}, set(), 0, 0)
        time.sleep(1.1)
        coverage.record("t", coverage.Job(pages=2, bw=2, k=0.1))      # 2 b&w pages, 5% each = reference
        e = {x.tank: x for x in ink.estimate(self.m, 12, 0)}          # printer counted 12 pages
        self.assertAlmostEqual(e["Preto"].level, 80 - 100 * (10 + 2) / 7500, places=3)

    def test_jobs_before_the_level_do_not_count(self):
        coverage.record("old", coverage.Job(pages=5, bw=5, k=1.0))
        time.sleep(1.1)
        ink.set_levels(self.m, {"Preto": 80, "Ciano": 60, "Magenta": 60, "Amarelo": 60}, set(), 0, 0)
        self.assertEqual(coverage.since(ink.baselines()["Preto"][0]).pages, 0)


@unittest.skipUnless(shutil.which("gs"), "ghostscript não instalado")
class CoverageMeasure(unittest.TestCase):
    def ps(self, color):
        f = Path(TMP, "p.ps")
        f.write_text(f"%!PS\n<< /PageSize [595 842] >> setpagedevice\n{color} setrgbcolor\n"
                     "100 200 283 318 rectfill\nshowpage\n")
        return str(f)

    def test_pure_colours_go_to_their_own_ink(self):
        area = 283 * 318 / (595 * 842)
        cyan = coverage.measure(self.ps("0 1 1"))
        self.assertAlmostEqual(cyan.c, area, delta=0.01)
        self.assertLess(cyan.m + cyan.y + cyan.k, 0.002)
        self.assertEqual((cyan.color, cyan.bw), (1, 0))
        black = coverage.measure(self.ps("0 0 0"))      # black goes to K only, not to the colours
        self.assertAlmostEqual(black.k, area, delta=0.01)
        self.assertLess(black.c + black.m + black.y, 0.002)
        self.assertEqual((black.color, black.bw), (0, 1))

    def test_copies_and_unsupported_files(self):
        self.assertEqual(coverage.measure(self.ps("0 0 0"), copies=3).pages, 3)
        f = Path(TMP, "x.png")
        f.write_bytes(b"x")
        self.assertIsNone(coverage.measure(str(f)))


if __name__ == "__main__":
    unittest.main()
