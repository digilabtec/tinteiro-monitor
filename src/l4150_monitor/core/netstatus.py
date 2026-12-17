"""Printer discovery (mDNS) and live status over SNMP (Printer-MIB / Host-Resources-MIB)."""
from dataclasses import dataclass, field

from .config import WIFI_DIRECT_PREFIX
from .proc import have, run
from .snmp import Snmp, SnmpError

OID_DESCR = "1.3.6.1.2.1.25.3.2.1.3.1"
OID_DEVICE_STATUS = "1.3.6.1.2.1.25.3.2.1.5.1"
OID_PRINTER_STATUS = "1.3.6.1.2.1.25.3.5.1.1.1"
OID_ERROR_STATE = "1.3.6.1.2.1.25.3.5.1.2.1"
OID_PAGE_COUNT = "1.3.6.1.2.1.43.10.2.1.4.1.1"
OID_ALERT_DESCR = "1.3.6.1.2.1.43.18.1.1.8"
OID_INPUT_STATUS = "1.3.6.1.2.1.43.8.2.1.11.1.1"

PRINTER_STATUS = {1: "Outro", 2: "Desconhecido", 3: "Ociosa", 4: "Imprimindo", 5: "Aquecendo"}
DEVICE_STATUS = {1: "Desconhecido", 2: "Funcionando", 3: "Aviso", 4: "Testando", 5: "Parada (erro)"}
# hrPrinterDetectedErrorState bits, most significant bit of the first byte first
ERROR_BITS = ["Pouco papel", "Sem papel", "Pouca tinta", "Sem tinta", "Tampa aberta",
              "Papel preso", "Offline", "Manutenção necessária", "Bandeja ausente",
              "Bandeja de saída ausente", "Suprimento ausente", "Saída quase cheia",
              "Saída cheia", "Bandeja vazia", "Manutenção preventiva atrasada"]


def discover() -> list[str]:
    """IPv4 addresses announced by a L4150 / ET-2700 on the LAN (not Wi-Fi Direct)."""
    if not have("avahi-browse"):
        return []
    ips = []
    for service in ("_pdl-datastream._tcp", "_printer._tcp"):
        out = run(["avahi-browse", "-rpt", service], timeout=12).out
        for line in out.splitlines():
            f = line.split(";")
            if (len(f) > 7 and f[0] == "=" and f[2] == "IPv4" and ("L4150" in line or "ET-2700" in line)
                    and not f[7].startswith(WIFI_DIRECT_PREFIX) and f[7] not in ips):
                ips.append(f[7])
        if ips:
            break
    return ips


@dataclass
class NetStatus:
    host: str
    reachable: bool = False
    model: str = ""
    printer_status: str = ""
    device_status: str = ""
    printing: bool = False
    errors: list[str] = field(default_factory=list)
    alerts: list[str] = field(default_factory=list)
    page_count: int | None = None
    error: str = ""

    @property
    def severity(self) -> str:
        """ok, warning or error, for the status colour."""
        if not self.reachable:
            return "unknown"
        if self.device_status == DEVICE_STATUS[5] or any(
                e in self.errors for e in ("Sem papel", "Papel preso", "Tampa aberta", "Offline")):
            return "error"
        if self.errors or self.alerts or self.device_status == DEVICE_STATUS[3]:
            return "warning"
        return "ok"


def read_status(host: str) -> NetStatus:
    st = NetStatus(host=host)
    try:
        s = Snmp(host)
        v = s.get(OID_PRINTER_STATUS, OID_DEVICE_STATUS, OID_ERROR_STATE, OID_PAGE_COUNT, OID_DESCR)
        st.reachable = True
        st.printer_status = PRINTER_STATUS.get(v.get(OID_PRINTER_STATUS), "?")
        st.device_status = DEVICE_STATUS.get(v.get(OID_DEVICE_STATUS), "?")
        st.printing = v.get(OID_PRINTER_STATUS) in (4, 5)
        st.page_count = v.get(OID_PAGE_COUNT)
        descr = v.get(OID_DESCR)
        st.model = descr.decode(errors="replace") if isinstance(descr, bytes) else ""
        bits = v.get(OID_ERROR_STATE) or b""
        if isinstance(bits, bytes):
            for i, name in enumerate(ERROR_BITS):
                byte, bit = divmod(i, 8)
                if byte < len(bits) and bits[byte] & (0x80 >> bit):
                    st.errors.append(name)
        for val in s.walk(OID_ALERT_DESCR).values():
            text = val.decode(errors="replace").strip() if isinstance(val, bytes) else str(val)
            if text:
                st.alerts.append(text)
    except SnmpError as e:
        st.error = str(e)
    except (OSError, ValueError, IndexError) as e:
        st.error = f"falha ao ler SNMP: {e}"
    return st
