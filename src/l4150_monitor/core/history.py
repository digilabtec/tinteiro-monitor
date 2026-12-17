"""Local history in SQLite: maintenance events, counter snapshots and ink refills."""
import sqlite3
import threading
from datetime import datetime

from .config import DATA_DIR

DB = DATA_DIR / "history.sqlite3"
_lock = threading.Lock()

KINDS = {"nozzle": "Teste de bicos", "clean": "Limpeza de cabeça", "guided": "Limpeza guiada",
         "align": "Alinhamento", "paper": "Limpeza das guias", "waste_backup": "Backup da EEPROM",
         "waste_reset": "Reset da almofada", "refill": "Recarga de tinta", "setting": "Configuração",
         "wifi": "Wi-Fi", "scan": "Análise de qualidade", "error": "Erro da impressora", "print": "Impressão"}


def _conn():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB)
    c.execute("CREATE TABLE IF NOT EXISTS events (ts TEXT, kind TEXT, detail TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS counters (ts TEXT, total INT, color INT, bw INT, scans INT,"
              " waste_a INT, waste_b INT)")
    c.execute("CREATE TABLE IF NOT EXISTS refills (ts TEXT, color TEXT, pages INT)")
    return c


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def log(kind: str, detail: str = "") -> None:
    with _lock, _conn() as c:
        c.execute("INSERT INTO events VALUES (?,?,?)", (now(), kind, detail))


def events(limit: int = 500) -> list[tuple]:
    with _lock, _conn() as c:
        return c.execute("SELECT ts, kind, detail FROM events ORDER BY ts DESC, rowid DESC LIMIT ?", (limit,)).fetchall()


def count_today(*kinds: str) -> int:
    day = datetime.now().date().isoformat()
    with _lock, _conn() as c:
        q = "SELECT COUNT(*) FROM events WHERE ts LIKE ? AND kind IN (%s)" % ",".join("?" * len(kinds))
        return c.execute(q, (day + "%", *kinds)).fetchone()[0]


def snapshot(total=None, color=None, bw=None, scans=None, waste_a=None, waste_b=None) -> None:
    """At most one snapshot per day (the last one of the day wins)."""
    day = datetime.now().date().isoformat()
    with _lock, _conn() as c:
        row = c.execute("SELECT total, color, bw, scans, waste_a, waste_b FROM counters WHERE ts LIKE ?",
                        (day + "%",)).fetchone()
        vals = [total, color, bw, scans, waste_a, waste_b]
        if row:
            vals = [v if v is not None else old for v, old in zip(vals, row)]
            c.execute("DELETE FROM counters WHERE ts LIKE ?", (day + "%",))
        c.execute("INSERT INTO counters VALUES (?,?,?,?,?,?,?)", (now(), *vals))


def snapshots(limit: int = 365) -> list[tuple]:
    with _lock, _conn() as c:
        return c.execute("SELECT * FROM counters ORDER BY ts DESC, rowid DESC LIMIT ?", (limit,)).fetchall()


def add_refill(color: str, pages: int | None) -> None:
    with _lock, _conn() as c:
        c.execute("INSERT INTO refills VALUES (?,?,?)", (now(), color, pages))
    log("refill", color)


def last_refills() -> dict:
    with _lock, _conn() as c:
        rows = c.execute("SELECT color, MAX(ts), pages FROM refills GROUP BY color").fetchall()
    return {color: (ts, pages) for color, ts, pages in rows}
