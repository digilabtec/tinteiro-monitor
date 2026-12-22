"""Epson Web Config (the printer's built-in web pages): status, counters and settings.

Read pages are plain GETs. Settings follow the same forms the browser submits:
power saving is one POST to SET; Wi-Fi and Wi-Fi Direct go through CONFIRM, whose
answer carries the hidden fields to POST to SET.

Transport: HTTPS first. The printer's certificate is self-signed, so it is pinned on
first use (trust on first use): its SHA-256 is stored per host and every later
connection must present the same certificate, checked inside the TLS handshake of that
connection. Without HTTPS (old firmware) reading falls back to HTTP, but anything that
carries a secret (the Wi-Fi password) is refused.
"""
import hashlib
import html
import http.client
import http.cookiejar
import json
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .config import DATA_DIR

BASE = "/PRESENTATION/ADVANCED/"


PINS_FILE = DATA_DIR / "certificates.json"
_pins_lock = threading.Lock()


class WebConfigError(Exception):
    pass


class CertificateChanged(WebConfigError):
    pass


def _load_pins() -> dict:
    try:
        return json.loads(PINS_FILE.read_text())
    except (OSError, ValueError):
        return {}


def pinned(host: str) -> str:
    """SHA-256 of the certificate pinned for `host`, "" if none."""
    with _pins_lock:
        return _load_pins().get(host, "")


def forget_pin(host: str) -> None:
    """Forget the certificate of `host` (after replacing the printer or its certificate)."""
    with _pins_lock:
        pins = _load_pins()
        if pins.pop(host, None) is not None:
            PINS_FILE.write_text(json.dumps(pins, indent=1))


def _check_pin(host: str, der: bytes) -> None:
    digest = hashlib.sha256(der).hexdigest()
    with _pins_lock:
        pins = _load_pins()
        known = pins.get(host)
        if known is None:
            PINS_FILE.parent.mkdir(parents=True, exist_ok=True)
            pins[host] = digest
            tmp = PINS_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(pins, indent=1))
            tmp.replace(PINS_FILE)
        elif known != digest:
            raise CertificateChanged(
                f"o certificado HTTPS da impressora em {host} mudou. Se você trocou a impressora ou o "
                f"certificado dela, esqueça o certificado antigo em Configurações; senão, pode haver "
                f"alguém interceptando a rede.")


class _PinnedConnection(http.client.HTTPSConnection):
    def connect(self):
        super().connect()
        _check_pin(self.host, self.sock.getpeercert(binary_form=True))


class _PinnedHandler(urllib.request.HTTPSHandler):
    def __init__(self):
        ctx = ssl.create_default_context()
        ctx.check_hostname = False          # self-signed: identity is the pinned certificate
        ctx.verify_mode = ssl.CERT_NONE
        super().__init__(context=ctx)
        self._ctx = ctx

    def https_open(self, req):
        return self.do_open(_PinnedConnection, req, context=self._ctx)


def _text_lines(page: str) -> list[str]:
    page = re.sub(r"<script.*?</script>|<!--.*?-->", " ", page, flags=re.S)
    page = html.unescape(re.sub(r"<[^>]+>", "\n", page)).replace("\xa0", " ")
    return [ln.strip() for ln in page.splitlines() if ln.strip()]


def _pairs(lines: list[str]) -> list[tuple[str, str]]:
    """'Key :' followed by its value -> (key, value)."""
    out, i = [], 0
    while i < len(lines):
        if lines[i].endswith(":"):
            nxt = lines[i + 1] if i + 1 < len(lines) and not lines[i + 1].endswith(":") else ""
            out.append((lines[i][:-1].strip(), nxt))
            i += 2 if nxt else 1
        else:
            i += 1
    return out


def _form_fields(page: str, form_id: str) -> tuple[str, list[tuple[str, str]]]:
    m = re.search(rf'<form[^>]*id="{re.escape(form_id)}"[^>]*>(.*?)</form>', page, re.S)
    if not m:
        raise WebConfigError(f"formulário {form_id} não encontrado")
    action = re.search(r'action="([^"]+)"', m.group(0)).group(1)
    fields = [(html.unescape(n), html.unescape(v))
              for n, v in re.findall(r'name="([^"]+)"[^>]*value="([^"]*)"', m.group(1))]
    return action, fields


class WebConfig:
    def __init__(self, host: str, timeout: float = 15, https_port: int = 443, http_port: int = 80):
        self.host, self.timeout = host, timeout
        self.ports = {"https": https_port, "http": http_port}
        self.scheme = ""              # decided on the first request
        self._opener = urllib.request.build_opener(
            _PinnedHandler(), urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def _url(self, page: str, leaf: str = "TOP", scheme: str = "") -> str:
        scheme = scheme or self.scheme or "https"
        port = self.ports[scheme]
        default = {"https": 443, "http": 80}[scheme]
        netloc = self.host if port == default else f"{self.host}:{port}"
        return f"{scheme}://{netloc}{BASE}{page}/{leaf}"

    def _open(self, make_request, secret: bool) -> str:
        schemes = [self.scheme] if self.scheme else ["https", "http"]
        last = None
        for scheme in schemes:
            if scheme == "http" and secret:
                raise WebConfigError(f"{self.host} não aceita HTTPS; a senha não será enviada sem criptografia.")
            try:
                with self._opener.open(make_request(scheme), timeout=self.timeout) as r:
                    self.scheme = scheme
                    return r.read().decode("utf-8", "replace")
            except urllib.error.HTTPError as e:
                raise WebConfigError(f"{self.host} respondeu {e.code} a {e.url}") from e
            except OSError as e:
                reason = getattr(e, "reason", e)
                if isinstance(reason, CertificateChanged):
                    raise reason from None
                last = e
        raise WebConfigError(f"Web Config de {self.host} não respondeu: {last}") from last

    def get(self, page: str, leaf: str = "TOP") -> str:
        return self._open(lambda scheme: self._url(page, leaf, scheme), secret=False)

    def post(self, page: str, leaf: str, fields, secret: bool = False) -> str:
        data = urllib.parse.urlencode(list(fields)).encode()

        def request(scheme):
            return urllib.request.Request(self._url(page, leaf, scheme), data=data,
                                          headers={"Referer": self._url(page, scheme=scheme)})
        return self._open(request, secret)

    # ------------------------------------------------------------------ reading
    def product(self) -> dict:
        lines = _text_lines(self.get("INFO_PRTINFO"))
        info = dict(_pairs(lines))
        if "Printer Status" in lines:
            info["Printer Status"] = lines[lines.index("Printer Status") + 1]
        return info

    def network(self) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
        """(Wi-Fi network, Wi-Fi Direct) key/value lists from Network Status."""
        pairs = _pairs(_text_lines(self.get("INFO_NWINFO")))
        cut = next((i for i, (k, _) in enumerate(pairs) if k == "Connection Method"), len(pairs))
        start = max(cut - 1, 0)
        return pairs[:start], pairs[start:]

    def counters(self) -> list[tuple[str, str]]:
        return [(k, v) for k, v in _pairs(_text_lines(self.get("INFO_MENTINFO")))
                if v and re.fullmatch(r"[\d-]+", v)]

    def hardware(self) -> list[tuple[str, str]]:
        return _pairs(_text_lines(self.get("INFO_BEHAVIORINFO")))

    # ------------------------------------------------------------ power saving
    def power_saving(self) -> dict:
        page = self.get("SYS_ENASAVE")
        sleep = re.search(r'name="INPUTT_SLEEPTIME"[^>]*value="(\d*)"', page)
        sel = re.search(r'name="INPUTD_AUTOOFFTIME"[^>]*>(.*?)</select>', page, re.S)
        options, current = [], None
        if sel:
            for val, selected, label in re.findall(r'<option value="([^"]+)"( selected)?>([^<]*)', sel.group(1)):
                options.append((val, label.strip()))
                if selected:
                    current = val
        return {"sleep": int(sleep.group(1)) if sleep and sleep.group(1) else None,
                "auto_off": current, "auto_off_options": options}

    def set_power_saving(self, sleep_min: int, auto_off: str) -> dict:
        if not 1 <= int(sleep_min) <= 240:
            raise WebConfigError("o tempo de repouso precisa estar entre 1 e 240 min")
        self.post("SYS_ENASAVE", "SET", [("INPUTT_SLEEPTIME", str(int(sleep_min))),
                                         ("INPUTD_AUTOOFFTIME", auto_off)])
        time.sleep(1)
        return self.power_saving()

    # ------------------------------------------------------------------- Wi-Fi
    def wifi_scan(self, wait: float = 90) -> list[tuple[str, str, str]]:
        """Networks seen by the printer: (form key, SSID, security)."""
        self.get("NW_WIFI")
        t0 = time.time()
        while time.time() - t0 < wait:
            page = self.get("NW_WIFI", "POLL")
            if "Setup failed" in page:
                raise WebConfigError("a impressora não conseguiu buscar redes (erro no painel?)")
            nets = []
            for m in re.finditer(r'id="INPUTR_SSID-(SSID\d+)".{0,400}?</tr>', page, re.S):
                cells = [html.unescape(c).strip() for c in re.sub(r"<[^>]+>", "|", m.group(0)).split("|") if c.strip()]
                if len(cells) >= 4:
                    nets.append((m.group(1), cells[1], cells[3]))
            if nets:
                return nets
            time.sleep(8)
        raise WebConfigError("tempo esgotado esperando a lista de redes")

    def wifi_connect(self, ssid_key: str, password: str, manual_ssid: str = "") -> str:
        """Sends the network choice. The printer drops the current connection right after."""
        if not (re.fullmatch(r"[ -~]*", password) and (len(password) == 5 or 8 <= len(password) <= 63)):
            raise WebConfigError("a senha precisa ter 8 a 63 caracteres ASCII")
        key = "MSSID" if manual_ssid else ssid_key
        page = self.post("NW_WIFI", "CONFIRM", [("INPUTR_SSID", key), ("INPUTT_MSSID", manual_ssid),
                                                ("INPUTT_PASSWORD", password), ("INPUTT_CONFPASS", password)],
                         secret=True)
        action, fields = _form_fields(page, "confirm_form")
        ssid = dict(fields).get("INPUTT_SSID", manual_ssid)
        try:
            self.post("NW_WIFI", action, fields, secret=True)
        except CertificateChanged:
            raise
        except WebConfigError:
            pass  # the printer may restart its network before answering
        return ssid

    # ------------------------------------------------------------ Wi-Fi Direct
    def wifi_direct(self) -> dict:
        page = self.get("NW_SERVICE_WIFID")
        box = 'id="INPUTR_WIFIDENABLE-ENABLE"'
        enabled = bool(re.search(rf"{box}[^>]*checked|checked[^>]*{box}", page))
        pw = re.search(r'name="INPUTT_PASSWORD"[^>]*value="([^"]*)"', page)
        values = re.findall(r'name="INPUTR_WIFIDENABLE" value="([^"]+)"[^>]*id="INPUTR_WIFIDENABLE-(\w+)"', page)
        return {"enabled": enabled, "password": html.unescape(pw.group(1)) if pw else "",
                "values": {k: v for v, k in values}}

    def set_wifi_direct(self, enable: bool) -> None:
        cur = self.wifi_direct()
        value = cur["values"].get("ENABLE" if enable else "DISABLE")
        if not value:
            raise WebConfigError("formulário do Wi-Fi Direct diferente do esperado")
        page = self.post("NW_SERVICE_WIFID", "CONFIRM",
                         [("INPUTR_WIFIDENABLE", value), ("INPUTT_PASSWORD", cur["password"])])
        action, fields = _form_fields(page, "confirm_form")
        self.post("NW_SERVICE_WIFID", action, fields)
