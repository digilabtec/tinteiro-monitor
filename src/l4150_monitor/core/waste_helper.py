"""Runs inside a Python that has reinkpy (AGPL-3.0-or-later, installed separately).

Kept as a separate process so the application itself never imports reinkpy.
Usage: python waste_helper.py read|backup DIR|reset DIR
Prints one JSON object on stdout.
"""
import json
import sys
import time
from datetime import datetime
from pathlib import Path

MODEL = "L4150"
COUNTERS = {"a": (48, 49), "b": (52, 53)}   # 2-byte little-endian waste counters
OTHER = (28, 47, 50, 51, 54, 55)


def find():
    import reinkpy
    last = "impressora L4150 não encontrada no USB"
    for attempt in range(3):
        devs = [d for d in reinkpy.Device.find() if "L4150" in str(d) or "ET-2700" in str(d)]
        devs.sort(key=lambda d: 0 if "@usb:" in str(d) else 1)
        for d in devs:
            e = d.epson
            e.configure(MODEL)
            try:
                e.read_eeprom(0)
                return str(d), e
            except Exception as ex:  # noqa: BLE001
                last = str(ex)
        time.sleep(5)
    raise RuntimeError(last)


def counters(e):
    vals = dict(e.read_eeprom(*sorted({a for p in COUNTERS.values() for a in p} | set(OTHER))))
    out = {k: (vals.get(lo) or 0) + 256 * (vals.get(hi) or 0) for k, (lo, hi) in COUNTERS.items()}
    out["raw"] = {str(a): vals.get(a) for a in sorted(vals)}
    return out


def backup(e, folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"eeprom-{datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps({str(a): v for a, v in e.read_eeprom(*range(256))}, indent=1, default=str))
    return str(path)


def main():
    cmd = sys.argv[1]
    dev, e = find()
    res = {"device": dev.split("@")[0]}
    if cmd == "read":
        res.update(counters(e))
    elif cmd in ("backup", "reset"):
        res["backup"] = backup(e, Path(sys.argv[2]))
        if cmd == "reset":
            res["before"] = counters(e)
            e.reset_waste()
            time.sleep(1)
            res["after"] = counters(e)
    print(json.dumps(res))


if __name__ == "__main__":
    try:
        main()
    except Exception as ex:  # noqa: BLE001
        print(json.dumps({"error": str(ex)}))
        sys.exit(1)
