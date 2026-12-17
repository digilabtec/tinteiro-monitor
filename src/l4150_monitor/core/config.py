"""Paths and user settings (XDG directories)."""
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .. import APP_ID


def _xdg(var: str, default: str) -> Path:
    return Path(os.environ.get(var) or Path.home() / default)


CONFIG_DIR = _xdg("XDG_CONFIG_HOME", ".config") / APP_ID
DATA_DIR = _xdg("XDG_DATA_HOME", ".local/share") / APP_ID
CACHE_DIR = _xdg("XDG_CACHE_HOME", ".cache") / APP_ID
BACKUP_DIR = DATA_DIR / "backups"
SCAN_DIR = DATA_DIR / "scans"
VENV_DIR = DATA_DIR / "venv"
SETTINGS_FILE = CONFIG_DIR / "settings.json"
AUTOSTART_FILE = _xdg("XDG_CONFIG_HOME", ".config") / "autostart" / f"{APP_ID}.desktop"

# gutenprint model with the same hardware as the L4150 (one Epson manual covers both)
ESCPUTIL_MODEL = "escp2-et2700"
RAW_DEVICE = "/dev/usb/lp0"
WIFI_DIRECT_PREFIX = "192.168.223."  # the printer's own Wi-Fi Direct network


@dataclass
class Settings:
    usb_queue: str = "L4150-Series"
    net_queue: str = "L4150-WiFi"
    host: str = ""                 # empty = discover by mDNS
    poll_seconds: int = 60
    notify: bool = True
    reinkpy_python: str = ""       # empty = search (own venv, then project .venv)
    # Waste counters at which a L4150 was found locked (2026-12-15); used only as a
    # reference for the gauges, the real limit is not published by Epson.
    waste_ref_a: int = 10921
    waste_ref_b: int = 13328
    cleanings_warn_per_day: int = 3
    # Ink estimate (Epson L4150 brochure, ISO 24711/24712): pages per bottle
    ink_yield_black: int = 7500
    ink_yield_color: int = 6000
    ink_clean_pct: float = 1.0      # % of each tank per head cleaning (not published by Epson)
    ink_warn_pct: int = 20
    extra: dict = field(default_factory=dict)

    @classmethod
    def load(cls) -> "Settings":
        try:
            data = json.loads(SETTINGS_FILE.read_text())
        except (OSError, ValueError):
            return cls()
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)

    def save(self) -> None:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False))
        tmp.replace(SETTINGS_FILE)


def ensure_dirs() -> None:
    for d in (CONFIG_DIR, DATA_DIR, CACHE_DIR, BACKUP_DIR, SCAN_DIR):
        d.mkdir(parents=True, exist_ok=True)
