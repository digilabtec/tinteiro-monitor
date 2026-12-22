"""Waste ink pad counters through reinkpy, run in its own Python environment."""
import json
import os
from pathlib import Path

from .config import BACKUP_DIR, LEGACY_DATA_DIR, VENV_DIR
from .proc import run
from .usb import usb_guard

HELPER = Path(__file__).with_name("waste_helper.py")
REINKPY_SPEC = "reinkpy[usb,net]@git+https://codeberg.org/atufi/reinkpy"


def candidates(configured: str = "") -> list[Path]:
    paths = [Path(configured)] if configured else []
    paths.append(VENV_DIR / "bin" / "python")
    # add-on installed under the project's old name (not copied by the migration)
    paths.append(LEGACY_DATA_DIR / "venv" / "bin" / "python")
    # development checkout: a .venv at the root of the source tree
    paths.append(Path(__file__).resolve().parents[3] / ".venv" / "bin" / "python")
    return paths


_found: dict[str, str | None] = {}


def find_python(configured: str = "", refresh: bool = False) -> str | None:
    """Python that can import reinkpy. Each check starts a Python (up to seconds), so the answer
    is kept for the session; `refresh=True` checks again (after installing the add-on)."""
    if refresh or configured not in _found:
        _found[configured] = next(
            (str(p) for p in candidates(configured)
             if p.is_file() and os.access(p, os.X_OK) and run([str(p), "-c", "import reinkpy"], timeout=30).ok),
            None)
    return _found[configured]


def install_reinkpy(log=print) -> str:
    """Creates the app's own venv and installs reinkpy from Codeberg (needs git and network)."""
    log(f"Criando ambiente em {VENV_DIR}")
    r = run(["python3", "-m", "venv", str(VENV_DIR)], timeout=300)
    if not r.ok:
        raise RuntimeError(r.err.strip() or "python3 -m venv falhou (instale python3-venv)")
    py = str(VENV_DIR / "bin" / "python")
    log("Instalando reinkpy (Codeberg)...")
    r = run([py, "-m", "pip", "install", "--upgrade", REINKPY_SPEC], timeout=900)
    if not r.ok:
        raise RuntimeError((r.err or r.out).strip()[-800:])
    log("reinkpy instalado.")
    _found.clear()
    return py


def _call(python: str, *args) -> dict:
    r = run([python, str(HELPER), *args], timeout=180)
    try:
        data = json.loads(r.out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise RuntimeError((r.err or r.out).strip()[-600:] or "helper sem resposta") from None
    if "error" in data:
        raise RuntimeError(data["error"])
    return data


def _device_args(dev) -> list[str]:
    """--model/--counters for the helper, from data/models.toml (empty = reinkpy detects)."""
    data = dev.data if dev else {}
    args = ["--model", data["reinkpy"]] if data.get("reinkpy") else []
    if data.get("waste_counters"):
        c = dict(zip("ab", data["waste_counters"], strict=False))
        if data.get("waste_other"):
            c["other"] = data["waste_other"]
        args += ["--counters", json.dumps(c)]
    return args


def read(python: str, queue: str, host: str = "", dev=None) -> dict:
    with usb_guard(queue, host):
        return _call(python, "read", *_device_args(dev))


def backup(python: str, queue: str, host: str = "", dev=None) -> dict:
    with usb_guard(queue, host):
        return _call(python, "backup", str(BACKUP_DIR), *_device_args(dev))


def reset(python: str, queue: str, host: str = "", dev=None) -> dict:
    with usb_guard(queue, host):
        return _call(python, "reset", str(BACKUP_DIR), *_device_args(dev))


def backups() -> list[Path]:
    return sorted(BACKUP_DIR.glob("eeprom-*.json"), reverse=True)
