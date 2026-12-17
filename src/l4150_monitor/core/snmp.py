"""Minimal SNMPv1 client (GET and GETNEXT) using only the standard library.

Only what the printer status needs: INTEGER, OCTET STRING, NULL, OID, Counter32,
Gauge32 and TimeTicks. The printer answers on UDP 161 with community "public".
"""
import os
import socket

_INT, _OCTET, _NULL, _OID, _SEQ = 0x02, 0x04, 0x05, 0x06, 0x30
_GET, _GETNEXT, _RESPONSE = 0xA0, 0xA1, 0xA2
_APP = {0x40: "ip", 0x41: "counter", 0x42: "gauge", 0x43: "ticks", 0x46: "counter64"}
END_OF_MIB = object()


class SnmpError(Exception):
    pass


def _len(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(b)]) + b


def _tlv(tag: int, value: bytes) -> bytes:
    return bytes([tag]) + _len(len(value)) + value


def _int(n: int) -> bytes:
    size = max(1, (n.bit_length() + 8) // 8)
    return _tlv(_INT, n.to_bytes(size, "big", signed=True))


def _oid(oid: str) -> bytes:
    parts = [int(p) for p in oid.strip(".").split(".")]
    out = bytearray([parts[0] * 40 + parts[1]])
    for p in parts[2:]:
        chunk = [p & 0x7F]
        p >>= 7
        while p:
            chunk.append(0x80 | (p & 0x7F))
            p >>= 7
        out += bytes(reversed(chunk))
    return _tlv(_OID, bytes(out))


def _decode(buf: bytes, pos: int = 0):
    tag = buf[pos]
    n = buf[pos + 1]
    pos += 2
    if n & 0x80:
        k = n & 0x7F
        n = int.from_bytes(buf[pos:pos + k], "big")
        pos += k
    return tag, buf[pos:pos + n], pos + n


def _items(buf: bytes):
    pos = 0
    while pos < len(buf):
        tag, val, pos = _decode(buf, pos)
        yield tag, val


def _oid_str(val: bytes) -> str:
    parts = [val[0] // 40, val[0] % 40]
    n = 0
    for b in val[1:]:
        n = (n << 7) | (b & 0x7F)
        if not b & 0x80:
            parts.append(n)
            n = 0
    return ".".join(map(str, parts))


def _value(tag: int, val: bytes):
    if tag == _INT:
        return int.from_bytes(val, "big", signed=True)
    if tag == _OCTET:
        return val
    if tag == _NULL:
        return None
    if tag == _OID:
        return _oid_str(val)
    if tag in _APP:
        return ".".join(map(str, val)) if tag == 0x40 else int.from_bytes(val, "big")
    if tag in (0x80, 0x81, 0x82):  # noSuchObject, noSuchInstance, endOfMibView
        return END_OF_MIB
    return val


class Snmp:
    def __init__(self, host: str, community: str = "public", timeout: float = 2.0, retries: int = 2):
        self.host, self.community, self.timeout, self.retries = host, community, timeout, retries

    def _request(self, pdu_type: int, oids):
        req_id = int.from_bytes(os.urandom(3), "big")
        binds = b"".join(_tlv(_SEQ, _oid(o) + _tlv(_NULL, b"")) for o in oids)
        pdu = _tlv(pdu_type, _int(req_id) + _int(0) + _int(0) + _tlv(_SEQ, binds))
        msg = _tlv(_SEQ, _int(0) + _tlv(_OCTET, self.community.encode()) + pdu)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(self.timeout)
            for _ in range(self.retries + 1):
                try:
                    s.sendto(msg, (self.host, 161))
                    data, _ = s.recvfrom(65535)
                except (socket.timeout, OSError):
                    continue
                return self._parse(data, req_id)
        raise SnmpError(f"sem resposta SNMP de {self.host}")

    @staticmethod
    def _parse(data: bytes, req_id: int):
        _, msg, _ = _decode(data)
        items = list(_items(msg))
        tag, pdu = items[2]
        if tag != _RESPONSE:
            raise SnmpError("resposta SNMP inesperada")
        rid, err, _idx, binds = [v for _, v in _items(pdu)][:4]
        if int.from_bytes(rid, "big") != req_id:
            raise SnmpError("id de requisição diferente")
        result = []
        for _, bind in _items(binds):
            (t1, oid), (t2, val) = list(_items(bind))
            result.append((_oid_str(oid), _value(t2, val)))
        if int.from_bytes(err, "big") not in (0, 2):  # 2 = noSuchName in v1
            raise SnmpError(f"erro SNMP {int.from_bytes(err, 'big')}")
        return result

    def get(self, *oids: str) -> dict:
        out = {}
        for oid in oids:  # one per request: v1 fails the whole PDU on a missing OID
            try:
                for o, v in self._request(_GET, [oid]):
                    out[o] = None if v is END_OF_MIB else v
            except SnmpError:
                if not out and oid == oids[0]:
                    raise
                out[oid] = None
        return out

    def walk(self, prefix: str, limit: int = 64) -> dict:
        out, cur = {}, prefix
        for _ in range(limit):
            try:
                ((oid, val),) = self._request(_GETNEXT, [cur])
            except SnmpError:
                break
            if val is END_OF_MIB or not oid.startswith(prefix + "."):
                break
            out[oid] = val
            cur = oid
        return out
