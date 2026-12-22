"""Estimated ink levels for a printer without level sensors.

The user enters the level of each tank (looking at the tank). From then on the
estimate goes down with the pages printed and the head cleanings:

- Yields per model (ISO/IEC 24711/24712, from the vendor's brochure) come from
  data/models.toml or from the settings: pages per black bottle and per set of
  colour bottles. A full tank is taken as one bottle.
- B&W pages use black; colour pages use cyan, magenta, yellow and also black.
- A head cleaning uses `clean_pct` of every tank. The vendors do not publish this, so
  it starts as a setting.
- When the user corrects a level, the ink really used is compared with the
  estimate and the tank's correction factor moves halfway to that ratio
  (bounded 0.3 to 3). Refills reset the level but do not change the factor.

- Jobs printed by this program are measured before printing (core/coverage.py): their pages use
  coverage / `ref_cov` of a "reference page" instead of 1 page, per tank. `ref_cov` is 5%, the
  coverage of the ISO test pattern on which Epson's yields are based. The pages of other programs
  keep the average weight above (the user cannot read their spool files).

Page counters come from the Web Config (B&W and colour pages); cleanings are the
ones done through this program (history kind "clean"). Cleanings started from the
printer's button are not seen.
"""
from dataclasses import dataclass

from . import coverage, history

TANKS = ("Preto", "Ciano", "Magenta", "Amarelo")
MIN_SAMPLE = 2.0          # % of estimated use needed before calibrating
FACTOR_RANGE = (0.3, 3.0)


@dataclass
class Model:
    yield_black: int = 7500
    yield_color: int = 6000
    clean_pct: float = 1.0
    ref_cov: float = 0.05

    def raw_use(self, tank: str, bw: int, color: int, cleanings: int,
                measured: "coverage.Job | None" = None) -> float:
        """Estimated % used, before the tank's correction factor.

        `bw` and `color` are all pages counted by the printer; the ones in `measured` are taken
        out of them and weighed by their real coverage instead of the average weight."""
        m = measured or coverage.Job()
        bw, color = max(0, bw - m.bw), max(0, color - m.color)
        if tank == "Preto":
            pages = 100.0 * (bw + color + m.of(tank) / self.ref_cov) / self.yield_black
        else:
            pages = 100.0 * (color + m.of(tank) / self.ref_cov) / self.yield_color
        return pages + cleanings * self.clean_pct


@dataclass
class Estimate:
    tank: str
    level: float | None          # None = never entered
    set_level: float | None = None
    set_at: str = ""
    pages_bw: int = 0
    pages_color: int = 0
    cleanings: int = 0
    factor: float = 1.0
    measured: "coverage.Job | None" = None

    @property
    def known(self) -> bool:
        return self.level is not None


def _conn():
    c = history._conn()
    c.execute("CREATE TABLE IF NOT EXISTS ink (ts TEXT, tank TEXT, level REAL, bw INT, color INT,"
              " factor REAL, refill INT)")
    return c


def baselines() -> dict:
    """Last entry of each tank: tank -> (ts, level, bw, color, factor)."""
    with history._lock, history.db(_conn) as c:
        rows = c.execute("SELECT tank, ts, level, bw, color, factor FROM ink AS a WHERE rowid = "
                         "(SELECT MAX(rowid) FROM ink AS b WHERE b.tank = a.tank)").fetchall()
    return {t: (ts, lvl, bw, col, f) for t, ts, lvl, bw, col, f in rows}


def cleanings_since(ts: str) -> int:
    with history._lock, history.db() as c:
        return c.execute("SELECT COUNT(*) FROM events WHERE kind = 'clean' AND ts > ?", (ts,)).fetchone()[0]


def estimate(model: Model, bw: int | None, color: int | None) -> list[Estimate]:
    base = baselines()
    out = []
    for tank in TANKS:
        if tank not in base:
            out.append(Estimate(tank, None))
            continue
        ts, lvl, bw0, col0, factor = base[tank]
        d_bw = max(0, (bw or bw0) - bw0) if bw0 is not None else 0
        d_col = max(0, (color or col0) - col0) if col0 is not None else 0
        n = cleanings_since(ts)
        job = coverage.since(ts)
        used = factor * model.raw_use(tank, d_bw, d_col, n, job)
        out.append(Estimate(tank, max(0.0, lvl - used), lvl, ts, d_bw, d_col, n, factor, job))
    return out


def set_levels(model: Model, levels: dict, refilled: set, bw: int | None, color: int | None) -> dict:
    """Stores new levels. Returns tank -> (old factor, new factor) for the calibrated tanks."""
    current = {e.tank: e for e in estimate(model, bw, color)}
    changes = {}
    rows = []
    for tank, level in levels.items():
        level = max(0.0, min(100.0, float(level)))
        e = current[tank]
        factor = e.factor
        if e.known and tank not in refilled:
            raw = model.raw_use(tank, e.pages_bw, e.pages_color, e.cleanings, e.measured)
            observed = e.set_level - level
            if raw >= MIN_SAMPLE and observed > 0:
                ratio = min(max(observed / raw, FACTOR_RANGE[0]), FACTOR_RANGE[1])
                factor = round(0.5 * e.factor + 0.5 * ratio, 3)
                changes[tank] = (e.factor, factor)
        rows.append((history.now(), tank, level, bw, color, factor, int(tank in refilled)))
    with history._lock, history.db(_conn) as c:
        c.executemany("INSERT INTO ink VALUES (?,?,?,?,?,?,?)", rows)
    for tank in refilled:
        history.log("refill", f"{tank}: {levels[tank]:.0f}%")
    adjusted = [t for t in levels if t not in refilled]
    if adjusted:
        history.log("ink", "nível informado: " + ", ".join(f"{t} {levels[t]:.0f}%" for t in adjusted))
    return changes


def warned_since(tank: str, ts: str) -> bool:
    with history._lock, history.db() as c:
        return c.execute("SELECT 1 FROM events WHERE kind = 'ink_low' AND ts >= ? AND detail LIKE ?",
                         (ts, tank + "%")).fetchone() is not None


def page_counters(rows) -> tuple[int | None, int | None]:
    """(B&W, colour) pages from the Web Config counter rows."""
    d = dict(rows)
    num = lambda k: int(d[k]) if d.get(k, "").isdigit() else None  # noqa: E731
    return num("Total Number of B&W Pages"), num("Total Number of Color Pages")
