"""The window disables what the printer cannot do, with the reason in the tooltip."""
import unittest

import isolation  # noqa: F401  (first: temporary data folders)
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from tinteiro_monitor.core import device  # noqa: E402
from tinteiro_monitor.ui.base import AppContext  # noqa: E402
from tinteiro_monitor.ui.main_window import MainWindow  # noqa: E402
from tinteiro_monitor.ui.tabs import Tab  # noqa: E402

app = QApplication.instance() or QApplication([])


class CapabilityUi(unittest.TestCase):
    def setUp(self):
        self.win = MainWindow(AppContext(), start_hidden=True, offline=True)

    def tearDown(self):
        self.win.quitting = True
        self.win.close()

    def buttons(self, feature):
        return [w for t in self.win.findChildren(Tab) for w, f, _ in t.needs if f == feature]

    def apply(self, dev, gp=""):
        caps = device.capabilities(dev, gp)
        for t in self.win.findChildren(Tab):
            t.apply_capabilities(caps)

    def test_every_maintenance_button_is_registered(self):
        labels = {b.text() for b in self.buttons("maintenance") if isinstance(b, QPushButton)}
        for label in ("Teste de bicos", "Limpeza de cabeça", "Limpeza guiada...", "Ler contadores",
                      "Zerar contadores..."):
            self.assertIn(label, labels)

    def test_without_maintenance_commands_buttons_are_disabled_with_reason(self):
        self.apply(device.Device.from_device_id("MFG:Acme;MDL:Laser 9;CMD:PCL,PJL;", usb_node="/dev/usb/lp1"))
        for b in self.buttons("maintenance") + self.buttons("alignment"):
            self.assertFalse(b.isEnabled(), b.text())
            self.assertIn("Acme Laser 9", b.toolTip())

    def test_capable_printer_enables_them_again(self):
        self.apply(device.Device.from_device_id("MFG:Acme;MDL:Laser 9;CMD:PCL;"))
        self.apply(device.Device.from_device_id("MFG:X;MDL:Y;CMD:D4,BDC;", usb_node="/dev/usb/lp0"), "escp2-y")
        for b in self.buttons("maintenance") + self.buttons("alignment") + self.buttons("usb_status"):
            self.assertTrue(b.isEnabled(), b.text())
            self.assertNotIn("Indisponível", b.toolTip())


if __name__ == "__main__":
    unittest.main()
