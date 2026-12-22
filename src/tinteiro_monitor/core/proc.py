"""Small helpers around external commands."""
import shutil
import subprocess
from dataclasses import dataclass


@dataclass
class Result:
    rc: int
    out: str
    err: str

    @property
    def ok(self) -> bool:
        return self.rc == 0


def run(cmd, timeout: float = 60, input_text: str | None = None, env=None) -> Result:
    if not shutil.which(cmd[0]) and not cmd[0].startswith("/"):
        return Result(127, "", f"{cmd[0]}: comando não encontrado")
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           input=input_text, env=env)
        return Result(r.returncode, r.stdout, r.stderr)
    except subprocess.TimeoutExpired:
        return Result(124, "", f"{cmd[0]}: tempo esgotado ({timeout:.0f} s)")
    except OSError as e:
        return Result(126, "", str(e))


def have(name: str) -> bool:
    return shutil.which(name) is not None
