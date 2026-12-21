"""CUPS queues: jobs, cancel, user default options and printing files."""
import re

from .proc import run


def queues() -> list[str]:
    out = run(["lpstat", "-v"]).out
    names = []
    for line in out.splitlines():
        m = re.match(r"\S+ (?:de|for) (\S+?):", line)
        if m:
            names.append(m.group(1))
    return names


def queue_uri(queue: str) -> str:
    m = re.search(r":\s*(\S+)$", run(["lpstat", "-v", queue]).out.strip())
    return m.group(1) if m else ""


def jobs(queue: str | None = None) -> list[dict]:
    cmd = ["lpstat", "-W", "not-completed", "-o"] + ([queue] if queue else [])
    out = []
    for line in run(cmd).out.splitlines():
        f = line.split()
        if len(f) >= 4 and "-" in f[0]:
            out.append({"id": f[0], "user": f[1], "size": f[2], "when": " ".join(f[3:])})
    return out


def busy(queue: str) -> bool:
    return bool(jobs(queue))


def cancel(job_id: str) -> str:
    r = run(["cancel", job_id])
    return r.err.strip() or "cancelado"


def options(queue: str) -> dict:
    """Driver options: name -> (label, [choices], default)."""
    out = {}
    for line in run(["lpoptions", "-p", queue, "-l"]).out.splitlines():
        m = re.match(r"([^/:]+)/([^:]+):\s*(.*)", line)
        if not m:
            continue
        choices = m.group(3).split()
        default = next((c[1:] for c in choices if c.startswith("*")), None)
        out[m.group(1)] = (m.group(2), [c.lstrip("*") for c in choices], default)
    return out


def set_option(queue: str, name: str, value: str) -> str:
    """User-level default (~/.cups/lpoptions), no administrator rights needed."""
    r = run(["lpoptions", "-p", queue, "-o", f"{name}={value}"])
    return r.err.strip()


def print_file(queue: str, path: str, title: str, opts: dict | None = None) -> str:
    cmd = ["lp", "-d", queue, "-t", title]
    for k, v in (opts or {}).items():
        cmd += ["-o", f"{k}={v}"]
    r = run(cmd + [str(path)])
    if not r.ok:
        raise RuntimeError(r.err.strip() or "lp falhou")
    try:    # ink estimate: coverage of what this program prints (never blocks the printing)
        from . import coverage
        job = coverage.measure(str(path), int((opts or {}).get("copies", 1)))
        if job:
            coverage.record(title, job)
    except Exception:  # noqa: BLE001
        pass
    m = re.search(r"(\S+-\d+)", r.out)
    return m.group(1) if m else r.out.strip()


def find_ppd() -> str:
    """Driver name of the Epson ESC/P-R L4150 PPD as listed by `lpinfo -m`."""
    for line in run(["lpinfo", "-m"], timeout=60).out.splitlines():
        name = line.split(" ", 1)[0]
        if "L4150" in line and "escpr" in name.lower():
            return name
    return ""


def network_uri() -> str:
    out = run(["lpinfo", "--include-schemes", "dnssd,socket", "--timeout", "10", "-v"], timeout=40).out
    for line in out.splitlines():
        uri = line.split(None, 1)[-1]
        if "L4150" in uri and not uri.startswith("usb"):
            return uri
    return ""


def create_net_queue(name: str) -> str:
    uri, ppd = network_uri(), find_ppd()
    if not uri:
        raise RuntimeError("impressora não encontrada na rede pelo CUPS")
    if not ppd:
        raise RuntimeError("driver Epson ESC/P-R da L4150 não instalado")
    cmd = ["lpadmin", "-p", name, "-E", "-v", uri, "-m", ppd, "-D", "EPSON L4150 Series (Wi-Fi)",
           "-o", "printer-is-shared=false"]
    r = run(cmd, timeout=60)
    if not r.ok:
        r = run(["pkexec", *cmd], timeout=120)
    if not r.ok:
        raise RuntimeError(r.err.strip() or "lpadmin falhou")
    return uri