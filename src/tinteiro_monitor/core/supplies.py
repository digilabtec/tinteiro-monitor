"""Ink levels as the printer reports them (cartridges or tanks with a chip or level sensor).

Printers with a chip report a real level; ink tank printers without a sensor report
"unknown", and then the program estimates the level instead (core/ink.py). Two sources,
tried in order:

1. the "@BDC ST2" status block over SNMP, field 0x0f (ink information): one entry per ink
   with the ink type, the colour code and the remaining level in percent. A level above
   100 means the printer cannot measure it (tank printers send 0x69 = 105);
2. the standard Printer MIB supplies table (RFC 3805): level and maximum capacity per
   supply; negative values mean unknown (-2) or "some remaining" (-3).

Only the four basic inks are mapped to tanks for now; other colours are reported as extra.
"""
from __future__ import annotations

from dataclasses import dataclass, field

OID_ST2 = "1.3.6.1.4.1.1248.1.2.2.1.1.1.4.1"
OID_SUPPLY_DESCR = "1.3.6.1.2.1.43.11.1.1.6.1"
OID_SUPPLY_MAX = "1.3.6.1.2.1.43.11.1.1.8.1"
OID_SUPPLY_LEVEL = "1.3.6.1.2.1.43.11.1.1.9.1"

# ST2 colour codes; checked on one printer: its tanks BK, Y, M, C came as 0x00, 0x03, 0x02, 0x01
ST2_COLOURS = {0x00: "Preto", 0x01: "Ciano", 0x02: "Magenta", 0x03: "Amarelo"}
MIB_WORDS = {"black": "Preto", "cyan": "Ciano", "magenta": "Magenta", "yellow": "Amarelo"}
TANKS = ("Preto", "Ciano", "Magenta", "Amarelo")


@dataclass
class InkReport:
    source: str = ""                                   # "st2", "mib" or "" (nothing read)
    levels: dict = field(default_factory=dict)         # tank -> % (0..100) or None (unknown)
    extra: dict = field(default_factory=dict)          # other inks: code/description -> % or None

    @property
    def measured(self) -> bool:
        """True if the printer measures at least one basic ink (it has a chip or sensor)."""
        return any(v is not None for v in self.levels.values())


def parse_st2(block: bytes) -> InkReport | None:
    """Ink entries of an "@BDC ST2" block, or None if the block has no ink field."""
    start = block.find(b"ST2")
    if start < 0 or len(block) < start + 7:
        return None
    pos = start + 5                                    # "ST2\r\n"
    length = block[pos] | (block[pos + 1] << 8)
    pos += 2
    end = min(len(block), pos + length)
    while pos + 2 <= end:
        ftype, flen = block[pos], block[pos + 1]
        data = block[pos + 2:pos + 2 + flen]
        pos += 2 + flen
        if ftype != 0x0F or not data:
            continue
        size = data[0]
        if size < 3:
            return None
        rep = InkReport("st2")
        for i in range(1, len(data) - size + 1, size):
            colour, level = data[i + 1], data[i + 2]
            value = level if level <= 100 else None
            if colour in ST2_COLOURS:
                rep.levels[ST2_COLOURS[colour]] = value
            else:
                rep.extra[f"0x{colour:02x}"] = value
        return rep
    return None


def parse_mib(descr: dict, maxcap: dict, level: dict) -> InkReport | None:
    """Printer MIB supplies (walks keyed by OID) as an InkReport, or None if there are none."""
    rep = InkReport("mib")
    for oid, text in descr.items():
        index = oid.rsplit(".", 1)[-1]
        name = text.decode("utf-8", "replace") if isinstance(text, bytes) else str(text)
        mx = maxcap.get(f"{OID_SUPPLY_MAX}.{index}")
        lv = level.get(f"{OID_SUPPLY_LEVEL}.{index}")
        value = None
        if isinstance(mx, int) and isinstance(lv, int) and mx > 0 and lv >= 0:
            value = round(100 * lv / mx)
        tank = next((t for w, t in MIB_WORDS.items() if w in name.casefold()), None)
        if tank and tank not in rep.levels:
            rep.levels[tank] = value
        else:
            rep.extra[name] = value
    return rep if (rep.levels or rep.extra) else None


def read(host: str, timeout: float = 2.0) -> InkReport:
    """Ink levels over the network; an empty report if the printer does not answer."""
    from .snmp import Snmp, SnmpError
    if not host:
        return InkReport()
    s = Snmp(host, timeout=timeout)
    try:
        block = s.get(OID_ST2).get(OID_ST2)
        if isinstance(block, bytes) and (rep := parse_st2(block)):
            return rep
    except (SnmpError, OSError):
        pass
    try:
        rep = parse_mib(s.walk(OID_SUPPLY_DESCR), s.walk(OID_SUPPLY_MAX), s.walk(OID_SUPPLY_LEVEL))
        return rep or InkReport()
    except (SnmpError, OSError):
        return InkReport()
