"""Read-only checks against a real printer, through the real window. Nothing is printed.

Skipped unless LIVE_PRINTER=1. With a printer on USB and/or on the LAN:
    LIVE_PRINTER=1 QT_QPA_PLATFORM=offscreen python3 -m unittest tests.test_live_printer -v
LIVE_WASTE=1 also reads the waste counters over USB (needs the reinkpy add-on).
"""
import os
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

LIVE = os.environ.get("LIVE_PRINTER") == "1"


@unittest.skipUnless(LIVE, "LIVE_PRINTER=1 not set")
class LivePrinter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        from l4150_monitor.ui.base import AppContext
        from l4150_monitor.ui.main_window import MainWindow
        cls.app = QApplication.instance() or QApplication([])
        cls.ctx = AppContext()
        cls.win = MainWindow(cls.ctx, start_hidden=True)
        cls.win.first_load()
        cls.wait(lambda: cls.ctx.device is not None and cls.ctx.status is not None, 90)
        cls.wait(lambda: cls.win.status_tab.reported is not None or cls.win.status_tab.estimates, 60)

    @classmethod
    def wait(cls, cond, timeout):
        end = time.time() + timeout
        while time.time() < end and not cond():
            cls.app.processEvents()
            time.sleep(0.05)

    @classmethod
    def tearDownClass(cls):
        from PySide6.QtCore import QThreadPool
        QThreadPool.globalInstance().waitForDone(60000)   # let background reads finish first
        cls.app.processEvents()
        cls.win.quitting = True
        cls.win.close()

    def test_identity_comes_from_the_printer(self):
        dev = self.ctx.device
        self.assertTrue(dev and dev.mdl, "printer not detected")
        self.assertIn(dev.mdl.split()[0], self.ctx.printer_name)
        self.assertIn(self.ctx.printer_name, self.win.windowTitle())

    def test_queues_found_by_uri(self):
        self.assertTrue(self.ctx.usb_queue or self.ctx.net_queue, "no CUPS queue points to the printer")

    def test_network_status(self):
        st = self.ctx.status
        self.assertTrue(st.reachable, st.error)
        self.assertIsInstance(st.page_count, int)

    def test_ink_shown_from_the_right_source(self):
        tab = self.win.status_tab
        if tab.reported is not None:
            self.assertTrue(tab.reported.measured)
            self.assertFalse(tab.levels_btn.isEnabled())
        else:
            self.assertEqual(tab.ink_note.text(), tab.ESTIMATE_NOTE)
            self.assertTrue(tab.levels_btn.isEnabled())

    def test_info_tab_lists_the_detected_printer(self):
        self.win.info.refresh()
        rows = {self.win.info.table.item(r, 0).text(): self.win.info.table.item(r, 1).text()
                for r in range(self.win.info.table.rowCount())}
        self.assertIn(self.ctx.printer_name, rows.get("Impressora", ""))

    @unittest.skipUnless(os.environ.get("LIVE_WASTE") == "1", "LIVE_WASTE=1 not set")
    def test_waste_counters_read(self):
        from l4150_monitor.core import waste
        py = waste.find_python(self.ctx.settings.reinkpy_python)
        self.assertTrue(py, "reinkpy add-on not installed")
        d = waste.read(py, self.ctx.usb_queue, self.ctx.host, self.ctx.device)
        self.assertIsInstance(d["a"], int)
        self.assertIsInstance(d["b"], int)


if __name__ == "__main__":
    unittest.main()
