"""Data of the project's former name is copied once, and the old folders are left untouched."""
import importlib
import os
import tempfile
import unittest
from pathlib import Path

import isolation  # noqa: F401  (first: temporary data folders)

from tinteiro_monitor import APP_ID, LEGACY_APP_ID
from tinteiro_monitor.core import config


class Migration(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="migr-"))
        self.env = {v: os.environ[v] for v in ("XDG_CONFIG_HOME", "XDG_DATA_HOME")}
        os.environ["XDG_CONFIG_HOME"] = str(self.tmp / "config")
        os.environ["XDG_DATA_HOME"] = str(self.tmp / "data")
        self.cfg = importlib.reload(config)

    def tearDown(self):
        os.environ.update(self.env)
        importlib.reload(config)

    def legacy(self):
        old_cfg, old_data = self.tmp / "config" / LEGACY_APP_ID, self.tmp / "data" / LEGACY_APP_ID
        (old_data / "backups").mkdir(parents=True)
        (old_data / "venv" / "bin").mkdir(parents=True)
        old_cfg.mkdir(parents=True)
        (old_cfg / "settings.json").write_text('{"poll_seconds": 90}')
        (old_data / "history.sqlite3").write_bytes(b"db")
        (old_data / "backups" / "eeprom-1.json").write_text("{}")
        (old_data / "venv" / "bin" / "python").write_text("")
        return old_cfg, old_data

    def test_copies_once_and_keeps_the_old_folders(self):
        old_cfg, old_data = self.legacy()
        self.assertEqual(len(self.cfg.migrate_legacy()), 2)
        new_data = self.tmp / "data" / APP_ID
        self.assertEqual((self.tmp / "config" / APP_ID / "settings.json").read_text(), '{"poll_seconds": 90}')
        self.assertTrue((new_data / "history.sqlite3").is_file())
        self.assertTrue((new_data / "backups" / "eeprom-1.json").is_file())
        self.assertFalse((new_data / "venv").exists())          # holds absolute paths: not copied
        self.assertTrue((old_data / "venv" / "bin" / "python").exists())
        self.assertTrue((old_cfg / "settings.json").exists())
        self.assertEqual(self.cfg.Settings.load().poll_seconds, 90)
        (old_cfg / "settings.json").write_text('{"poll_seconds": 30}')
        self.assertEqual(self.cfg.migrate_legacy(), [])          # second start: nothing copied
        self.assertEqual(self.cfg.Settings.load().poll_seconds, 90)

    def test_selftest_does_not_migrate(self):
        self.legacy()
        self.cfg.ensure_dirs(migrate=False)
        self.assertFalse((self.tmp / "config" / APP_ID / "settings.json").exists())
        self.assertFalse((self.tmp / "data" / APP_ID / "history.sqlite3").exists())

    def test_nothing_to_migrate(self):
        self.assertEqual(self.cfg.migrate_legacy(), [])


if __name__ == "__main__":
    unittest.main()
