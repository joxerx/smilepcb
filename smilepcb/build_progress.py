"""Build events shared by the CLI and the standalone Builder launcher (Python 3.9+)."""
from contextlib import contextmanager
from contextvars import ContextVar
import os
import shutil
import sys
import threading
import time

LABELS = dict(tools="Check tools", download="Download tools", prepare="Prepare KiCad",
              layout="Place components", route="Route PCB", checks="KiCad ERC / DRC",
              qmk="Compile QMK", general="General routing", finish="Checks + QMK",
              refill="Refill + DRC", export="Export files", verify="Verify package")
PREFIX = "::smilepcb-stage::"
_listener = ContextVar("build_listener", default=None)


def reporting():
    return _listener.get() is not None


def phase(key, message=None):
    listener = _listener.get()
    if listener:
        listener(key)
    elif message:
        print(message, flush=True)


def duration(seconds):
    seconds = int(seconds)
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def bar(width, elapsed, fraction=None):
    """A moving segment is deliberately distinct from a measured quantity."""
    if fraction is not None:
        size = int(width * max(0., min(1., fraction)))
        return "█" * size + "·" * (width - size)
    span = width - 3
    position = span - abs(int(elapsed * 9) % (2 * span) - span)
    return "·" * position + "━━━" + "·" * (span - position)


class Progress:
    def __init__(self, stream, page=None):
        self.stream, self.page = stream, page
        self.tty = stream.isatty() and os.environ.get("TERM") != "dumb"
        self.started = time.monotonic()
        self.history = []
        self.key = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._tick, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, kind, error, trace):
        self._stop.set()
        self._thread.join()
        if self.key:
            self._render("failed" if kind else "done")

    def start(self, key, detail="", measure=None):
        with self._lock:
            if self.key:
                self._render("done")
                self.history.append((self.key, time.monotonic() - self.since))
            if key is None:
                self.key = None
                return
            self.key, self.detail, self.measure = key, detail, measure
            self.since = time.monotonic()
            self._render("start")

    def fail(self):
        with self._lock:
            if self.key:
                self._render("failed")
                self.key = None

    def note(self, detail):
        with self._lock:
            if self.detail != detail:
                self.detail = detail
                self._render("start")

    def _tick(self):
        while not self._stop.wait(.16):
            with self._lock:
                if self.key:
                    self._render("tick")

    def _render(self, state):
        now = time.monotonic()
        elapsed = now - self.since
        label = LABELS[self.key]
        detail, fraction = self.detail, None
        if self.measure:
            done, total = self.measure()
            fraction = min(.999, done / total)
            detail = f"{done / 1e6:.1f} / {total / 1e6:.1f} MB"
        if self.page and (state != "tick" or now >= self.refresh):
            self.refresh = now + (2 if self.measure else 10)
            # Intermediate steps are replaced immediately by the next step.
            if state != "done" or self._stop.is_set():
                self.page.update(self, state, detail, fraction)
        index = len(self.history) + 1
        if not self.tty:
            if state != "tick":
                print(f"{index:02d}  {label}  {detail if state=='start' else state+' '+duration(elapsed)}",
                      file=self.stream, flush=True)
            return
        mark = {"failed": "×", "done": "✓"}.get(state, "›")
        if state == "done":
            fraction = 1.
        elif state == "failed":
            fraction = fraction or 0.
        cols = max(1, shutil.get_terminal_size((80, 24)).columns - 1)
        name = f"{index:02d} {label:<17}"
        tail = f" {mark} {duration(elapsed)}"
        note = "  " + detail if detail else ""
        width = min(22, cols - len(name + tail) - 3)
        if len(name + tail + note) + width + 3 > cols:
            note = ""
        line = name + (" [" + bar(width, elapsed, fraction) + "]" if width >= 5 else "")
        line = line + tail + note
        if len(line) > cols:
            line = name[:max(0,cols-len(tail))] + tail
        end = "\n" if state in ("failed", "done") else ""
        # Space padding also clears a shortened byte counter without ANSI escapes.
        print("\r" + line[:cols].ljust(cols), end=end, file=self.stream, flush=True)


@contextmanager
def cli_progress():
    # Installer consumes machine events through its own pipe. Direct commands
    # keep stdout suitable for JSON consumers and never animate redirected logs.
    if os.getenv("SMILEPCB_BUILD_EVENTS") == "1":
        def send(key):
            if key:
                print(PREFIX + key, flush=True)
        token = _listener.set(send)
        try:
            yield
        finally:
            _listener.reset(token)
    elif sys.stderr.isatty() and os.environ.get("TERM") != "dumb":
        with Progress(sys.stderr) as progress:
            token = _listener.set(progress.start)
            try:
                yield
            finally:
                _listener.reset(token)
    else:
        yield
