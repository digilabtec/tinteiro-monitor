"""Import this first in every test module: the program's data, settings and cache go to one
temporary folder for the whole test run, never to the user's real folders.

The paths are fixed when tinteiro_monitor.core.config is first imported, so this module must be
imported before anything from tinteiro_monitor. It also refuses to run if that already happened
with the real folders.
"""
import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

if "TEST_XDG" not in os.environ:
    os.environ["TEST_XDG"] = tempfile.mkdtemp(prefix="printmon-test-")
    atexit.register(shutil.rmtree, os.environ["TEST_XDG"], True)
TMP = os.environ["TEST_XDG"]
for _var in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
    os.environ[_var] = TMP
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

SRC = Path(__file__).resolve().parent.parent / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

if "tinteiro_monitor.core.config" in sys.modules:
    from tinteiro_monitor.core import config as _config
    if not str(_config.DATA_DIR).startswith(TMP):
        raise RuntimeError(f"tests would use the real data folder {_config.DATA_DIR}; import isolation first")


def data_dir() -> Path:
    from tinteiro_monitor.core import config
    return config.DATA_DIR
