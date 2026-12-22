"""The window never runs an external command on the GUI thread.

External commands (lpstat, lpinfo, escputil, a Python for the add-on) can take from
milliseconds to a minute: `lpinfo -m` lists every installed driver the first time after
CUPS was idle, and a hung CUPS makes `lpstat` wait for its timeout. Run on the GUI thread,
they freeze the window, and the desktop then offers to kill it. This test opens every tab
and fails if any subprocess starts on the GUI thread.
"""
import subprocess
import threading
import time
import unittest

import isolation  # noqa: F401  (first: temporary data folders)
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication

from tinteiro_monitor.core import device
from tinteiro_monitor.ui.base import AppContext
from tinteiro_monitor.ui.main_window import MainWindow

app = QApplication.instance() or QApplication([])
TANK_ID = "MFG:Acme;CMD:D4,BDC;MDL:Jet 7 Series;DES:Acme Jet 7 Series;"


class NoCommandsOnTheGuiThread(unittest.TestCase):
    def setUp(self):
        self.calls_on_gui = []
        self.real_run = subprocess.run
        gui = threading.main_thread()

        def spy(cmd, *args, **kwargs):
            if threading.current_thread() is gui:
                self.calls_on_gui.append(cmd[0] if isinstance(cmd, (list, tuple)) else cmd)
            time.sleep(0.05)                       # every command takes a little time
            return subprocess.CompletedProcess(cmd, 0, "", "")
        subprocess.run = spy
        ctx = AppContext()
        ctx.device = device.Device.from_device_id(TANK_ID, usb_node="/dev/usb/lp9")
        ctx._queues = ("Jet7-USB", "Jet7-Net")
        self.win = MainWindow(ctx, start_hidden=True, offline=True)

    def tearDown(self):
        QThreadPool.globalInstance().waitForDone(10000)
        app.processEvents()
        subprocess.run = self.real_run
        self.win.quitting = True
        self.win.close()

    def test_switching_through_every_tab(self):
        self.win.status_tab.apply_device(self.win.ctx.device)
        self.win.waste.update_env()
        for i in range(self.win.tabs.count()):
            started = time.monotonic()
            self.win.tabs.setCurrentIndex(i)                # runs the tab's refresh()
            app.processEvents()
            self.assertLess(time.monotonic() - started, 0.5, self.win.tabs.tabText(i))
        QThreadPool.globalInstance().waitForDone(10000)
        app.processEvents()
        self.assertEqual(self.calls_on_gui, [], "external commands run on the GUI thread")

    def test_info_tab_fills_in_after_the_background_work(self):
        self.win.info.refresh()
        self.assertIn("carregando", self.win.info.table.item(self.win.info.table.rowCount() - 1, 1).text())
        QThreadPool.globalInstance().waitForDone(10000)
        app.processEvents()
        keys = {self.win.info.table.item(r, 0).text() for r in range(self.win.info.table.rowCount())}
        self.assertTrue({"Driver", "Fila USB", "reinkpy"} <= keys, keys)


if __name__ == "__main__":
    unittest.main()
