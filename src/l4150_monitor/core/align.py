"""Print head alignment by driving `escputil -a` (gutenprint) through a pseudo-terminal.

escputil prints the patterns with ESC/P2 remote commands, asks for the best pair
in each pass, applies the values and only writes them to the printer if the user
saves at the end. gutenprint itself warns that this is not approved by the printer's
vendor. The Gutenprint model comes from device.gutenprint_model(); without one the
alignment is not offered. Not yet tested on real hardware.
"""
import os
import pty
import re
import select
import signal
import time


_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\r")


class AlignError(Exception):
    pass


class AlignmentSession:
    def __init__(self, queue: str, model: str):
        if not model:
            raise AlignError("o Gutenprint não tem o modelo desta impressora; informe-o em data/models.toml")
        self.queue, self.model = queue, model
        self.pid = None
        self.fd = None
        self.buffer = ""
        self.passes = 0
        self.choices = 0

    # ---------------------------------------------------------------- plumbing
    def _read_until(self, pattern: str, timeout: float = 120) -> str:
        rx = re.compile(pattern)
        t0 = time.time()
        while time.time() - t0 < timeout:
            m = rx.search(self.buffer)
            if m:
                out, self.buffer = self.buffer[:m.end()], self.buffer[m.end():]
                return out
            r, _, _ = select.select([self.fd], [], [], 0.5)
            if r:
                try:
                    data = os.read(self.fd, 4096)
                except OSError:
                    data = b""
                if not data:
                    raise AlignError("escputil terminou: " + self.buffer[-300:])
                self.buffer += _ANSI.sub("", data.decode(errors="replace"))
        raise AlignError(f"escputil não respondeu ({pattern!r})")

    def _send(self, text: str) -> None:
        os.write(self.fd, (text + "\n").encode())

    # ------------------------------------------------------------------ steps
    def start(self) -> str:
        """Starts escputil and returns its explanation. Nothing is printed yet."""
        self.pid, self.fd = pty.fork()
        if self.pid == 0:  # child
            os.environ["LC_ALL"] = "C"
            os.environ["TERM"] = "dumb"
            os.environ["INPUTRC"] = "/dev/null"
            os.execvp("escputil", ["escputil", "-q", "-P", self.queue, "-m", self.model, "-a"])
        text = self._read_until(r"Press enter to continue > ", timeout=30)
        if "No alignment required" in text:
            raise AlignError("o gutenprint não tem alinhamento para este modelo")
        m = re.search(r"prints (\d+) test patterns", text)
        self.passes = int(m.group(1)) if m else 1
        nums = re.findall(r"number between \d+ and (\d+)", text)
        self.choices = int(nums[0]) if nums else 0
        return text

    def print_patterns(self) -> None:
        """Prints the alignment sheet (uses one sheet of paper)."""
        self._send("")
        self._read_until(r"Pass #1> ", timeout=300)

    def answer(self, choices: list[int]) -> str:
        """Sends the best pair of each pass and prints the verification sheet."""
        for i, c in enumerate(choices, start=1):
            if i > 1:
                self._read_until(rf"Pass #{i}> ", timeout=30)
            self._send(str(int(c)))
        text = self._read_until(r"Press enter to continue > ", timeout=120)
        if "succeeded" not in text:
            raise AlignError("a impressora não aceitou o alinhamento:\n" + text[-400:])
        self._send("")  # prints the verification sheet
        return self._read_until(r"\(s, q, r\)\?\s*\n?> ", timeout=300)

    def save(self) -> str:
        self._send("s")
        self._read_until(r"> ", timeout=30)
        self._send("s")
        return self._finish()

    def quit(self) -> str:
        self._send("q")
        self._read_until(r"> ", timeout=30)
        self._send("q")
        return self._finish()

    def _finish(self) -> str:
        text = ""
        t0 = time.time()
        while time.time() - t0 < 10:
            try:
                text += self._read_until(r"(?s).+", timeout=2)
            except AlignError:
                break
        text += self.buffer
        self.buffer = ""
        self.close()
        return text

    def close(self) -> None:
        if self.pid:
            try:
                os.kill(self.pid, signal.SIGTERM)
                os.waitpid(self.pid, 0)
            except (ProcessLookupError, ChildProcessError):
                pass
            self.pid = None
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None
