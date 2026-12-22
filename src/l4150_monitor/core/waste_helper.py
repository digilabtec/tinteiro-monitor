"""Runs inside a Python that has reinkpy (AGPL-3.0-or-later, installed separately).

Kept as a separate process so the application itself never imports reinkpy.
Usage: python waste_helper.py read|backup DIR|reset DIR [--model NAME] [--counters JSON]

--model     reinkpy model name; without it reinkpy detects the model the printer reports.
--counters  {"a": [lo, hi], "b": [lo, hi], "other": [addr, ...]}: 2-byte little-endian
            waste counters; without it the "waste counter" pairs of reinkpy's database.
Prints one JSON object on stdout.
"""
import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path


def find(model: str):
    import reinkpy
    last = "impressora não encontrada no USB"
    for _attempt in range(3):
        devs = list(reinkpy.Device.find())
        devs.sort(key=lambda d: 0 if "@usb:" in str(d) else 1)
        for d in devs:
            e = d.epson
            e.configure(model or True)
            if not e.spec.model:
                last = f"modelo {model or e.detected_model or '?'} não está na base do reinkpy"
                continue
            try:
                e.read_eeprom(0)
                return str(d), e
            except Exception as ex:  # noqa: BLE001
                last = str(ex)
        time.sleep(5)
    raise RuntimeError(last)


def layout(e, given: dict | None) -> tuple[dict, tuple]:
    """Counter pairs and extra addresses: the given ones, else reinkpy's waste counter pairs."""
    if given:
        pairs = {k: tuple(v) for k, v in given.items() if k != "other"}
        return pairs, tuple(given.get("other", ()))
    pairs, other = {}, []
    for m in e.spec.mem:
        if "waste counter" in m.get("desc", "").lower():
            if len(m["addr"]) == 2 and len(pairs) < 2:
                pairs["ab"[len(pairs)]] = tuple(m["addr"])
            else:
                other += m["addr"]
    return pairs, tuple(other)


def counters(e, pairs: dict, other: tuple):
    vals = dict(e.read_eeprom(*sorted({a for p in pairs.values() for a in p} | set(other))))
    out = {k: (vals.get(lo) or 0) + 256 * (vals.get(hi) or 0) for k, (lo, hi) in pairs.items()}
    out["raw"] = {str(a): vals.get(a) for a in sorted(vals)}
    return out


def backup(e, folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"eeprom-{datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps({str(a): v for a, v in e.read_eeprom(*range(256))}, indent=1, default=str))
    return str(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("read", "backup", "reset"))
    ap.add_argument("folder", nargs="?")
    ap.add_argument("--model", default="")
    ap.add_argument("--counters", default="")
    args = ap.parse_args()
    dev, e = find(args.model)
    pairs, other = layout(e, json.loads(args.counters) if args.counters else None)
    res = {"device": dev.split("@")[0], "model": e.spec.model}
    if args.cmd == "read":
        res.update(counters(e, pairs, other))
    else:
        res["backup"] = backup(e, Path(args.folder))
        if args.cmd == "reset":
            res["before"] = counters(e, pairs, other)
            e.reset_waste()
            time.sleep(1)
            res["after"] = counters(e, pairs, other)
    print(json.dumps(res))


if __name__ == "__main__":
    try:
        main()
    except Exception as ex:  # noqa: BLE001
        print(json.dumps({"error": str(ex)}))
        sys.exit(1)
