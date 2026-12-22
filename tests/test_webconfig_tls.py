"""Web Config transport: HTTPS with the certificate pinned on first use, HTTP only for reading.

Local servers with throw-away self-signed certificates; no printer needed.
"""
import http.server
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

TMP = tempfile.mkdtemp(prefix="wc-test-")
for v in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
    os.environ[v] = TMP
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from l4150_monitor.core import webconfig  # noqa: E402


class _Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self._reply(b"<p>Printer Status</p>")

    def do_POST(self):
        self.server.posted.append(self.rfile.read(int(self.headers["Content-Length"])))
        self._reply(b"ok")

    def _reply(self, body):
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def _certificate(folder: Path, name: str) -> tuple[str, str]:
    key, crt = folder / f"{name}.key", folder / f"{name}.crt"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-subj", f"/CN={name}", "-keyout", key, "-out", crt],
                   check=True, capture_output=True)
    return str(crt), str(key)


def _serve(tls: tuple[str, str] | None):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Page)
    srv.posted = []
    srv.handle_error = lambda *args: None        # a refused handshake is expected in some tests
    if tls:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(*tls)
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _closed_port() -> int:
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@unittest.skipUnless(shutil.which("openssl"), "openssl not installed")
class PinnedHttps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(prefix="wc-certs-"))
        cls.cert_a = _certificate(cls.dir, "printer-a")
        cls.cert_b = _certificate(cls.dir, "printer-b")

    def setUp(self):
        webconfig.forget_pin("127.0.0.1")
        self.servers = []

    def tearDown(self):
        for s in self.servers:
            s.shutdown()
            s.server_close()

    def serve(self, tls):
        s = _serve(tls)
        self.servers.append(s)
        return s.server_address[1]

    def wc(self, https_port, http_port=None):
        return webconfig.WebConfig("127.0.0.1", timeout=5, https_port=https_port,
                                   http_port=http_port or _closed_port())

    def test_first_use_pins_and_same_certificate_passes(self):
        port = self.serve(self.cert_a)
        self.assertIn("Printer Status", self.wc(port).get("INFO_PRTINFO"))
        self.assertEqual(len(webconfig.pinned("127.0.0.1")), 64)
        self.assertIn("Printer Status", self.wc(port).get("INFO_PRTINFO"))

    def test_changed_certificate_is_refused(self):
        self.wc(self.serve(self.cert_a)).get("INFO_PRTINFO")
        other = self.serve(self.cert_b)
        with self.assertRaises(webconfig.CertificateChanged):
            self.wc(other).get("INFO_PRTINFO")
        with self.assertRaises(webconfig.CertificateChanged):
            self.wc(other).post("NW_WIFI", "CONFIRM", [("INPUTT_PASSWORD", "x")], secret=True)
        webconfig.forget_pin("127.0.0.1")
        self.assertIn("Printer Status", self.wc(other).get("INFO_PRTINFO"))

    def test_secret_goes_over_https(self):
        port = self.serve(self.cert_a)
        self.assertEqual(self.wc(port).post("NW_WIFI", "CONFIRM", [("INPUTT_PASSWORD", "abc12345")],
                                            secret=True), "ok")
        self.assertEqual(self.servers[0].posted, [b"INPUTT_PASSWORD=abc12345"])

    def test_without_https_reading_falls_back_and_secrets_are_refused(self):
        http_port = self.serve(None)
        wc = self.wc(_closed_port(), http_port)
        self.assertIn("Printer Status", wc.get("INFO_PRTINFO"))
        self.assertEqual(wc.scheme, "http")
        with self.assertRaises(webconfig.WebConfigError):
            wc.post("NW_WIFI", "CONFIRM", [("INPUTT_PASSWORD", "abc12345")], secret=True)
        self.assertEqual(self.servers[0].posted, [])

    def test_nothing_answers(self):
        with self.assertRaises(webconfig.WebConfigError):
            self.wc(_closed_port()).get("INFO_PRTINFO")


if __name__ == "__main__":
    unittest.main()
