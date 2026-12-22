"""The photo dialog driven with simulated mouse events, without a printer.

Run from monitor/: QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_ink  # noqa: E402  (sets the temporary XDG dirs and the offscreen platform)
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tinteiro_monitor.core import ink  # noqa: E402
from tinteiro_monitor.ui import dialogs  # noqa: E402

app = QApplication.instance() or QApplication([])
ORDER = ["Preto", "Amarelo", "Magenta", "Ciano"]   # the order printed on the printer: BK, Y, M, C


def drag(canvas, rect):
    s, ox, oy = canvas._geom()
    a = QPoint(int(ox + rect.left() * s) + 2, int(oy + rect.top() * s) + 1)
    b = QPoint(int(ox + rect.right() * s) - 2, int(oy + rect.bottom() * s) - 1)
    QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, a)
    QTest.mouseMove(canvas, b)
    QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, b)
    app.processEvents()


class PhotoDialog(unittest.TestCase):
    LEVELS = {"Preto": 62, "Amarelo": 38, "Magenta": 81, "Ciano": 17}

    def open(self, style):
        _, rects = test_ink.synthetic_photo(self.LEVELS, 7, style)
        d = dialogs.PhotoLevelsDialog()
        d.resize(900, 700)
        d.show()
        d.open(str(Path(test_ink.TMP, "photo7.jpg")))
        app.processEvents()
        return d, rects

    def test_marks_follow_the_printer_order_and_advance_by_themselves(self):
        for style in ("cor", "real"):
            d, rects = self.open(style)
            for expected, tank in enumerate(ORDER):
                self.assertEqual(d.pick.checkedId(), expected, f"{style}: next tank to mark")
                drag(d.canvas, rects[tank])
            got = d.levels()
            self.assertEqual(sorted(got), sorted(ORDER), style)
            for tank in ORDER:
                self.assertLessEqual(abs(got[tank] - self.LEVELS[tank]), 4, f"{style} {tank}")

    def test_marking_a_tank_again_replaces_it(self):
        d, rects = self.open("real")
        for tank in ORDER:
            drag(d.canvas, rects[tank])
        d.pick.button(1).setChecked(True)            # Y again
        drag(d.canvas, rects["Amarelo"])
        self.assertEqual(len(d.canvas.readings), 4)

    def test_values_reach_the_levels_dialog(self):
        d, rects = self.open("real")
        for tank in ORDER:
            drag(d.canvas, rects[tank])
        dialogs.PhotoLevelsDialog.exec = lambda self_: (self_.canvas.readings.extend(d.canvas.readings), 1)[1]
        lv = dialogs.InkLevelsDialog(ink.estimate(ink.Model(), None, None))
        lv.from_photo()
        for tank in ORDER:
            self.assertLessEqual(abs(lv.spins[tank].value() - self.LEVELS[tank]), 4, tank)


if __name__ == "__main__":
    unittest.main()
