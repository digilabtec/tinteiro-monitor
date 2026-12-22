"""One A4 page with everything the printer reports (same layout as pagina_info.py)."""
from datetime import datetime

from .. import APP_NAME

W, H = 595, 842
M = 0.55 * 72
X0, X1 = M, W - M


def _esc(t: str) -> str:
    t = str(t).encode("latin-1", "replace").decode("latin-1")
    return t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build(sections_left: list, sections_right: list, footer_rows: list, printer: str = "impressora") -> str:
    """sections: [(title, [(key, value), ...], key_width)]; footer_rows: [(name, value)];
    printer: the name the printer reports."""
    o = ["%!PS-Adobe-3.0", f"%%BoundingBox: 0 0 {W} {H}", "%%Pages: 1", "%%Page: 1 1"]
    for src, dst in (("Helvetica", "HelvL"), ("Helvetica-Bold", "HelvBL")):
        o.append(f"/{src} findfont dup length dict begin {{1 index /FID ne {{def}} {{pop pop}} ifelse}} forall "
                 f"/Encoding ISOLatin1Encoding def currentdict end /{dst} exch definefont pop")

    def text(x, y, s, font="HelvL", size=8, gray=0):
        o.append(f"{gray} setgray /{font} findfont {size} scalefont setfont {x:.1f} {y:.1f} moveto ({_esc(s)}) show")

    y = H - M
    o.append(f"0 setgray {X0} {y-26} {X1-X0} 26 rectfill")
    text(X0 + 8, y - 18, f"{printer.upper()} - INFORMAÇÕES DA IMPRESSORA", "HelvBL", 14, 1)
    text(X1 - 140, y - 17, datetime.now().strftime("gerado em %d/%m/%Y %H:%M"), "HelvL", 8, 1)
    y -= 40
    colw = (X1 - X0) / 2 - 8

    def section(x, yy, title, rows, kw):
        text(x, yy, title, "HelvBL", 9)
        o.append(f"0.6 setgray 0.5 setlinewidth {x} {yy-3:.1f} moveto {x+colw:.1f} {yy-3:.1f} lineto stroke")
        yy -= 13
        for k, v in rows:
            text(x, yy, k, "HelvL", 7, 0.35)
            text(x + kw, yy, str(v) if v not in (None, "") else "-", "HelvL", 7.5)
            yy -= 10
        return yy - 8

    yl = y
    for title, rows, kw in sections_left:
        yl = section(X0, yl, title, rows, kw)
    yr = y
    for title, rows, kw in sections_right:
        yr = section(X0 + colw + 16, yr, title, rows, kw)
    yy = min(yl, yr)
    if footer_rows:
        text(X0, yy, "FILAS NO CUPS DESTE PC", "HelvBL", 9)
        o.append(f"0.6 setgray 0.5 setlinewidth {X0} {yy-3:.1f} moveto {X1} {yy-3:.1f} lineto stroke")
        yy -= 13
        for name, uri in footer_rows:
            text(X0, yy, name, "HelvBL", 7.5)
            text(X0 + 80, yy, uri[:110], "HelvL", 7)
            yy -= 10
    text(X0, M, f"Gerado pelo {APP_NAME} a partir do Web Config, SNMP e CUPS.", "HelvL", 6, 0.4)
    o += ["showpage", "%%EOF"]
    return "\n".join(o) + "\n"
