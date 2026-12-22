"""Tinteiro Monitor: maintenance and monitoring of inkjet printers on Linux.

The printer model is never hard-coded: it is read from the printer (see core/device.py).
"""

__version__ = "0.4.0.dev0"
APP_ID = "tinteiro-monitor"                       # command, data folders
APP_RDNS = "io.github.digilabtec.TinteiroMonitor"  # desktop file, icon, AppStream
APP_NAME = "Tinteiro Monitor"
PROJECT_URL = "https://github.com/digilabtec/tinteiro-monitor"
# Name of the project before the rename: its data folders are migrated once (core/config.py)
LEGACY_APP_ID = "l4150-monitor"
