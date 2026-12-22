"""The printer as it describes itself: IEEE 1284 Device ID over USB, SNMP or mDNS.

No model or brand names in the code. The name shown is the one the printer reports,
what the program can do is decided from the command sets in the Device ID (CMD), and
the few values a printer does not report (ink yield, waste counter limits, the
Gutenprint model for head alignment) come from data/models.toml, keyed by the model
string exactly as the printer reports it (MDL).
"""
from __future__ import annotations

import re
import tomllib
import urllib.parse
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from . import cupsq
from .proc import have, run

SYSFS_USBMISC = Path("/sys/class/usbmisc")
MODELS_FILE = Path(__file__).resolve().parent.parent / "data" / "models.toml"

OID_DEVICE_ID = "1.3.6.1.4.1.2699.1.2.1.2.1.1.3.1"   # PWG Port Monitor MIB: ppmPrinterIEEE1284DeviceId
OID_DESCR = "1.3.6.1.2.1.25.3.2.1.3.1"              # Host Resources MIB: hrDeviceDescr

# IEEE 1284.4 transport and the status/maintenance protocol carried over it: needed for
# the nozzle check, head cleaning, USB status and the waste counters.
REMOTE_COMMAND_SETS = {"D4", "BDC"}

_KEYS = {"MANUFACTURER": "MFG", "MODEL": "MDL", "COMMAND SET": "CMD", "DESCRIPTION": "DES", "CLASS": "CLS"}


def parse_device_id(text: str) -> dict[str, str]:
    """IEEE 1284 Device ID ("MFG:x;MDL:y;...") as a dict with the short key names."""
    out = {}
    for part in text.split(";"):
        key, sep, value = part.partition(":")
        if sep:
            key = key.strip().upper()
            out[_KEYS.get(key, key)] = value.strip()
    return out


def model_key(mdl: str) -> str:
    """Model string for comparisons: case-insensitive, spaces collapsed."""
    return " ".join(mdl.split()).casefold()


@dataclass
class Device:
    mfg: str = ""
    mdl: str = ""
    des: str = ""
    cmd: tuple[str, ...] = ()
    source: str = ""          # "usb", "snmp" or "mdns"
    host: str = ""            # network address, if known
    usb_node: str = ""        # /dev/usb/lpN, if known
    extra: dict = field(default_factory=dict)

    @classmethod
    def from_device_id(cls, text: str, **kw) -> Device:
        f = parse_device_id(text)
        cmd = tuple(c.strip().upper() for c in f.get("CMD", "").split(",") if c.strip())
        return cls(f.get("MFG", ""), f.get("MDL", ""), f.get("DES", ""), cmd, **kw)

    @property
    def known(self) -> bool:
        return bool(self.mdl)

    @property
    def name(self) -> str:
        """Name to show: the printer's own description, or manufacturer and model."""
        return self.des or " ".join(p for p in (self.mfg, self.mdl) if p) or "impressora"

    @property
    def model(self) -> str:
        """Model without the trailing "Series" some printers add."""
        return re.sub(r"\s+series$", "", self.mdl.strip(), flags=re.I)

    @property
    def remote_commands(self) -> bool:
        """True if the printer accepts the maintenance commands (nozzle check, cleaning)."""
        return bool(REMOTE_COMMAND_SETS & set(self.cmd))

    def same_model(self, other: Device | None) -> bool:
        return bool(other and self.mdl and model_key(self.mdl) == model_key(other.mdl))

    @property
    def data(self) -> dict:
        return model_data(self.mdl)


# ------------------------------------------------------------------ per-model data
@lru_cache(maxsize=1)
def _models() -> list[dict]:
    try:
        return tomllib.loads(MODELS_FILE.read_text()).get("model", [])
    except (OSError, tomllib.TOMLDecodeError):
        return []


def model_data(mdl: str) -> dict:
    """Values from data/models.toml for this model, {} if the model is not listed."""
    key = model_key(mdl)
    for entry in _models():
        if key and key in {model_key(m) for m in entry.get("mdl", [])}:
            return {k: v for k, v in entry.items() if k != "mdl"}
    return {}


# ------------------------------------------------------------------ discovery
def usb_devices() -> list[Device]:
    """Printers on USB, from the Device ID the kernel's usblp driver exposes."""
    out = []
    for lp in sorted(SYSFS_USBMISC.glob("lp*")):
        try:
            text = (lp / "device" / "ieee1284_id").read_text(errors="replace").strip()
        except OSError:
            continue
        if text:
            out.append(Device.from_device_id(text, source="usb", usb_node=f"/dev/usb/{lp.name}"))
    return out


def snmp_device(host: str, timeout: float = 2.0) -> Device | None:
    """Device ID read over SNMP (PWG Port Monitor MIB), or only the description."""
    from .snmp import Snmp, SnmpError
    try:
        values = Snmp(host, timeout=timeout).get(OID_DEVICE_ID, OID_DESCR)
    except (SnmpError, OSError):
        return None
    text = values.get(OID_DEVICE_ID)
    if isinstance(text, bytes) and b":" in text:
        return Device.from_device_id(text.decode("utf-8", "replace"), source="snmp", host=host)
    descr = values.get(OID_DESCR)
    if isinstance(descr, bytes) and descr:
        return Device(des=descr.decode("utf-8", "replace"), source="snmp", host=host)
    return None


def mdns_devices(services=("_pdl-datastream._tcp", "_printer._tcp", "_ipp._tcp"),
                 exclude_prefix: str = "") -> list[Device]:
    """Printers announced on the LAN with their model in the TXT record (usb_MFG, usb_MDL)."""
    if not have("avahi-browse"):
        return []
    found: dict[str, Device] = {}
    for service in services:
        for line in run(["avahi-browse", "-rpt", service], timeout=12).out.splitlines():
            f = line.split(";")
            if len(f) < 10 or f[0] != "=" or f[2] != "IPv4":
                continue
            ip = f[7]
            if ip in found or (exclude_prefix and ip.startswith(exclude_prefix)):
                continue
            txt = dict(m.groups() for m in re.finditer(r'"([^"=]+)=([^"]*)"', ";".join(f[9:])))
            mdl = txt.get("usb_MDL", "")
            if not mdl:
                continue
            found[ip] = Device(txt.get("usb_MFG", ""), mdl, txt.get("ty", ""), (), "mdns", host=ip)
    return list(found.values())


def find_network(prefer: Device | None = None, exclude_prefix: str = "") -> Device | None:
    """The network printer to use: same model as `prefer` if there is one, else the first that
    accepts the maintenance commands, else the first announced. The SNMP Device ID replaces the
    mDNS data when it answers (it carries the command sets)."""
    candidates = mdns_devices(exclude_prefix=exclude_prefix)
    if not candidates:
        return None
    detailed = [snmp_device(d.host) or d for d in candidates]
    for d in detailed:
        if prefer and d.same_model(prefer):
            return d
    for d in detailed:
        if d.remote_commands:
            return d
    return detailed[0]


def detect(host: str = "", exclude_prefix: str = "") -> Device | None:
    """USB first (the maintenance commands need it), then the configured host, then mDNS."""
    usb = usb_devices()
    if usb:
        dev = next((d for d in usb if d.remote_commands), usb[0])
        if host and (net := snmp_device(host)) and net.same_model(dev):
            dev.host = host
        return dev
    if host:
        return snmp_device(host) or Device(source="snmp", host=host)
    return find_network(exclude_prefix=exclude_prefix)


# ------------------------------------------------------------------ CUPS queues
def queue_for(dev: Device | None, network: bool) -> str:
    """CUPS queue whose device URI points to this printer (USB or network)."""
    if not dev or not dev.mdl:
        return ""
    key = model_key(dev.mdl)
    for q in cupsq.queues():
        uri = cupsq.queue_uri(q)
        is_usb = uri.startswith("usb:")
        if is_usb == network:
            continue
        plain = model_key(urllib.parse.unquote(uri))
        if key in plain or (network and dev.host and dev.host in uri):
            return q
    return ""


def gutenprint_model(dev: Device | None) -> str:
    """Gutenprint model for `escputil -m` (head alignment): from models.toml, else the name
    Gutenprint uses for the reported model, if it knows one."""
    if not dev:
        return ""
    if gp := dev.data.get("gutenprint"):
        return gp
    slug = re.sub(r"[^a-z0-9]", "", dev.model.casefold())
    return f"escp2-{slug}" if f"escp2-{slug}" in _gutenprint_models() else ""


@lru_cache(maxsize=1)
def _gutenprint_models() -> frozenset[str]:
    if not have("escputil"):
        return frozenset()
    return frozenset(line.split()[0] for line in run(["escputil", "-M"], timeout=30).out.splitlines()
                     if line.strip())


# ------------------------------------------------------------------ capabilities
def capabilities(dev: Device | None, gutenprint: str = "") -> dict[str, str]:
    """Features the printer cannot do, with the reason: feature -> reason ("" = available).

    Features: "maintenance" (nozzle check, cleaning, guided cleaning, waste counters, all
    through the maintenance commands), "usb_status" (needs the USB device node) and
    "alignment" (needs a Gutenprint model). When the printer did not report its command
    sets (e.g. only an mDNS record was seen) nothing is blocked: unknown is not "no".
    """
    caps = {"maintenance": "", "usb_status": "", "alignment": ""}
    if dev and dev.cmd and not dev.remote_commands:
        caps["maintenance"] = (f"{dev.name} não informa os comandos de manutenção "
                               f"({'/'.join(sorted(REMOTE_COMMAND_SETS))}) no seu Device ID.")
    if not (dev and dev.usb_node):
        caps["usb_status"] = "a impressora não está conectada pelo USB."
    if caps["maintenance"]:
        caps["usb_status"] = caps["usb_status"] or caps["maintenance"]
        caps["alignment"] = caps["maintenance"]
    elif not gutenprint:
        caps["alignment"] = "o Gutenprint não conhece este modelo; informe-o em data/models.toml."
    return caps
