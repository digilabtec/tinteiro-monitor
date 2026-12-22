"""Printer identity, per-model data, queue matching and reported ink levels, without a printer.

Run from the project root: python3 -m unittest discover -s tests -v
"""
import json
import re
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import isolation  # noqa: E402  (first: temporary data folders)

SRC = isolation.SRC

from tinteiro_monitor.core import (  # noqa: E402
    device,
    supplies,
    waste_helper,  # noqa: E402
)

# Device ID as an ink tank printer sends it (no serial number here)
TANK_ID = ("MFG:EPSON;CMD:ESCPL2,BDC,D4,D4PX,ESCPR1,END4,GENEP;MDL:L4150 Series;CLS:PRINTER;"
           "DES:EPSON L4150 Series;CID:EpsonRGB;")


def st2(*fields: tuple[int, bytes]) -> bytes:
    body = b"".join(bytes([t, len(d)]) + d for t, d in fields)
    return b"@BDC ST2\r\n" + len(body).to_bytes(2, "little") + body


class DeviceId(unittest.TestCase):
    def test_short_and_long_keys(self):
        d = device.parse_device_id("MANUFACTURER:Acme;COMMAND SET:PCL,PJL;MODEL:Jet 1;")
        self.assertEqual((d["MFG"], d["CMD"], d["MDL"]), ("Acme", "PCL,PJL", "Jet 1"))

    def test_name_and_model_come_from_the_printer(self):
        dev = device.Device.from_device_id(TANK_ID)
        self.assertEqual(dev.name, "EPSON L4150 Series")
        self.assertEqual(dev.model, "L4150")
        self.assertTrue(dev.remote_commands)

    def test_without_maintenance_commands(self):
        dev = device.Device.from_device_id("MFG:Acme;MDL:Laser 9;CMD:PCL,PJL;")
        self.assertFalse(dev.remote_commands)
        self.assertEqual(dev.name, "Acme Laser 9")
        self.assertEqual(device.Device().name, "impressora")

    def test_model_data_lookup(self):
        self.assertEqual(device.model_data("l4150   series")["gutenprint"], "escp2-et2700")
        self.assertEqual(device.model_data("Unknown 123"), {})
        self.assertEqual(device.model_data(""), {})

    def test_usb_devices_from_sysfs(self):
        with tempfile.TemporaryDirectory() as tmp:
            node = Path(tmp, "lp3", "device")
            node.mkdir(parents=True)
            (node / "ieee1284_id").write_text(TANK_ID)
            Path(tmp, "lp4", "device").mkdir(parents=True)          # no Device ID: skipped
            with mock.patch.object(device, "SYSFS_USBMISC", Path(tmp)):
                devs = device.usb_devices()
        self.assertEqual([(d.mdl, d.usb_node, d.source) for d in devs], [("L4150 Series", "/dev/usb/lp3", "usb")])

    def test_queues_found_by_device_uri(self):
        uris = {"Office": "ipp://10.0.0.9/ipp/print",
                "MyUSB": "usb://EPSON/L4150%20Series?serial=X&interface=1",
                "MyNet": "dnssd://EPSON%20L4150%20Series._pdl-datastream._tcp.local/"}
        dev = device.Device.from_device_id(TANK_ID)
        with mock.patch.object(device.cupsq, "queues", return_value=list(uris)), \
                mock.patch.object(device.cupsq, "queue_uri", side_effect=uris.get):
            self.assertEqual(device.queue_for(dev, network=False), "MyUSB")
            self.assertEqual(device.queue_for(dev, network=True), "MyNet")
            other = device.Device.from_device_id("MFG:Acme;MDL:Jet 1;")
            self.assertEqual(device.queue_for(other, network=False), "")
            self.assertEqual(device.queue_for(None, network=True), "")


class ReportedInk(unittest.TestCase):
    def test_tank_printer_without_sensor(self):
        # field 0x0f as read from an ink tank printer: BK, Y, M, C, all 0x69 (105) = not measured
        rep = supplies.parse_st2(st2((0x01, b"\x04"), (0x0F, bytes.fromhex("03 01 00 69 05 03 69 04 02 69 03 01 69"))))
        self.assertEqual(rep.levels, dict.fromkeys(("Preto", "Amarelo", "Magenta", "Ciano")))
        self.assertFalse(rep.measured)

    def test_printer_with_chip(self):
        rep = supplies.parse_st2(st2((0x0F, bytes([3, 1, 0, 80, 3, 1, 45, 4, 2, 12, 5, 3, 100, 6, 4, 60]))))
        self.assertTrue(rep.measured)
        self.assertEqual(rep.levels, {"Preto": 80, "Ciano": 45, "Magenta": 12, "Amarelo": 100})
        self.assertEqual(rep.extra, {"0x04": 60})

    def test_st2_without_ink_field(self):
        self.assertIsNone(supplies.parse_st2(st2((0x01, b"\x04"))))
        self.assertIsNone(supplies.parse_st2(b"garbage"))

    def test_printer_mib(self):
        d, m, lv = supplies.OID_SUPPLY_DESCR, supplies.OID_SUPPLY_MAX, supplies.OID_SUPPLY_LEVEL
        rep = supplies.parse_mib({f"{d}.1": b"Black Cartridge", f"{d}.2": b"Cyan Cartridge", f"{d}.3": b"Waste box"},
                                 {f"{m}.1": 100, f"{m}.2": 200, f"{m}.3": -2},
                                 {f"{lv}.1": 30, f"{lv}.2": 50, f"{lv}.3": -3})
        self.assertEqual(rep.levels, {"Preto": 30, "Ciano": 25})
        self.assertEqual(rep.extra, {"Waste box": None})
        unknown = supplies.parse_mib({f"{d}.1": b"Black Ink Bottle"}, {f"{m}.1": -2}, {f"{lv}.1": -2})
        self.assertFalse(unknown.measured)


class WasteLayout(unittest.TestCase):
    def spec(self, mem):
        return SimpleNamespace(spec=SimpleNamespace(mem=mem))

    def test_given_layout_wins(self):
        pairs, other = waste_helper.layout(self.spec([]), json.loads('{"a": [48, 49], "b": [52, 53], "other": [28]}'))
        self.assertEqual((pairs, other), ({"a": (48, 49), "b": (52, 53)}, (28,)))

    def test_layout_from_reinkpy_database(self):
        mem = [{"addr": [0x2F], "desc": "Waste counter"}, {"addr": [0x30, 0x31], "desc": "Waste counter"},
               {"addr": [0x32, 0x33], "desc": "Waste counter"}, {"addr": [0x10], "desc": "Other"}]
        pairs, other = waste_helper.layout(self.spec(mem), None)
        self.assertEqual((pairs, other), ({"a": (0x30, 0x31), "b": (0x32, 0x33)}, (0x2F,)))


class Capabilities(unittest.TestCase):
    def test_full_printer_on_usb(self):
        dev = device.Device.from_device_id(TANK_ID, usb_node="/dev/usb/lp0")
        self.assertEqual(device.capabilities(dev, "escp2-x"), {"maintenance": "", "usb_status": "", "alignment": ""})

    def test_network_only_and_no_gutenprint_model(self):
        dev = device.Device.from_device_id(TANK_ID, host="10.0.0.9")
        caps = device.capabilities(dev, "")
        self.assertEqual(caps["maintenance"], "")
        self.assertIn("USB", caps["usb_status"])
        self.assertIn("Gutenprint", caps["alignment"])

    def test_printer_without_maintenance_commands(self):
        dev = device.Device.from_device_id("MFG:Acme;MDL:Laser 9;CMD:PCL,PJL;", usb_node="/dev/usb/lp1")
        caps = device.capabilities(dev, "escp2-x")
        self.assertTrue(all(caps.values()))
        self.assertIn("Acme Laser 9", caps["maintenance"])

    def test_unknown_command_sets_block_nothing(self):
        dev = device.Device(mfg="Acme", mdl="Jet 1", source="mdns", host="10.0.0.9")
        self.assertEqual(device.capabilities(dev, "escp2-x")["maintenance"], "")
        self.assertEqual(device.capabilities(None)["maintenance"], "")


class NoModelNamesInCode(unittest.TestCase):
    def test_models_live_only_in_the_data_file(self):
        models = tomllib.loads((SRC / "tinteiro_monitor" / "data" / "models.toml").read_text())["model"]
        names = {re.sub(r"\s+series$", "", m, flags=re.I) for e in models for m in e["mdl"]}
        allowed = {SRC / "tinteiro_monitor" / "__init__.py"}     # APP_ID/APP_NAME until the rename
        hits = []
        for py in (SRC / "tinteiro_monitor").rglob("*.py"):
            if py in allowed:
                continue
            text = py.read_text()
            hits += [f"{py.relative_to(SRC)}: {n}" for n in names if re.search(re.escape(n), text, re.I)]
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
