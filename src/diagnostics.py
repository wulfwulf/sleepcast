"""
Diagnostics: persistent logging, crash capture, a main-loop stall watchdog,
and a periodic health line.

Everything ends up in logs/ under the project root so a test run can be
handed over for troubleshooting after the fact, without having had a
terminal attached:

- logs/sleepcast.log    all app log lines, timestamped, rotated at 5 MB
- logs/crash.log        native-level crashes (segfaults, e.g. inside libmpv)
                        written by faulthandler, which can't go through the
                        logging module

The stall watchdog exists to tell apart the three things that all look
like "the UI froze" from the outside: the main loop being stuck (logged
here with every thread's stack), the process having died (the LCD keeps
its last frame; logged via the exception hooks / crash.log), and the whole
Pi hanging or browning out (the periodic health lines simply stop).
"""

import faulthandler
import logging
import os
import subprocess
import sys
import threading
import time
import traceback
from logging.handlers import RotatingFileHandler

log = logging.getLogger("diagnostics")

LOG_FORMAT = "%(asctime)s.%(msecs)03d %(levelname)-7s [%(threadName)s] %(name)s: %(message)s"
LOG_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

# vcgencmd get_throttled bits (Raspberry Pi firmware)
_THROTTLE_BITS = {
    0: "under-voltage now",
    1: "arm freq capped now",
    2: "throttled now",
    3: "soft temp limit now",
    16: "under-voltage has occurred",
    17: "arm freq capping has occurred",
    18: "throttling has occurred",
    19: "soft temp limit has occurred",
}

_crash_file = None  # kept open for the life of the process - faulthandler writes to its fd


def setup_logging(log_dir):
    """Route all logging to logs/sleepcast.log (rotated) and stdout, and
    install hooks so uncaught exceptions - main thread or background
    threads - and native crashes are recorded rather than lost."""
    global _crash_file
    log_dir.mkdir(parents=True, exist_ok=True)

    formatter = logging.Formatter(LOG_FORMAT, LOG_DATE_FORMAT)
    file_handler = RotatingFileHandler(log_dir / "sleepcast.log", maxBytes=5_000_000, backupCount=5)
    file_handler.setFormatter(formatter)
    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(file_handler)
    root.addHandler(stream_handler)

    def excepthook(exc_type, exc, tb):
        logging.getLogger("crash").critical(
            "uncaught exception in main thread", exc_info=(exc_type, exc, tb))

    def thread_excepthook(args):
        logging.getLogger("crash").critical(
            "uncaught exception in thread %s", args.thread.name if args.thread else "?",
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = excepthook
    threading.excepthook = thread_excepthook

    _crash_file = open(log_dir / "crash.log", "a")
    _crash_file.write(f"\n=== process start {time.strftime(LOG_DATE_FORMAT)} pid {os.getpid()} ===\n")
    _crash_file.flush()
    faulthandler.enable(file=_crash_file, all_threads=True)

    log.info("logging to %s (pid %d)", log_dir / "sleepcast.log", os.getpid())


def read_throttled():
    """Raw `vcgencmd get_throttled` value as an int, or None if unavailable."""
    try:
        out = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=2)
        return int(out.stdout.strip().split("=")[-1], 16)
    except Exception:
        return None


def describe_throttled(value):
    if value is None:
        return "unknown"
    names = [name for bit, name in _THROTTLE_BITS.items() if value & (1 << bit)]
    return f"0x{value:x}" + (f" ({', '.join(names)})" if names else "")


def _read_first_line(path):
    try:
        with open(path) as f:
            return f.readline().strip()
    except OSError:
        return None


def _rss_mb():
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024
    except OSError:
        pass
    return None


def _wifi_state():
    """'up'/'down' for wlan0's operstate, or None if there's no wlan0."""
    return _read_first_line("/sys/class/net/wlan0/operstate")


class Diagnostics:
    """Background thread running the stall watchdog and the health line.

    The main loop calls tick() every iteration. If it hasn't for
    STALL_THRESHOLD seconds, every thread's stack is logged once (so the
    blocking call is visible), and the recovery is logged if it comes back.

    `status_fn` returns a dict of app state for the health line. It's
    called from this thread, so it must only read plain attributes -
    nothing that could itself block (like a call into mpv), or it would
    take the watchdog down with it.
    """

    STALL_THRESHOLD = 5.0   # seconds without a main-loop tick before it's reported
    HEALTH_INTERVAL = 30.0  # seconds between health lines
    CHECK_INTERVAL = 1.0

    def __init__(self, status_fn):
        self._status_fn = status_fn
        self._last_tick = time.monotonic()
        self._main_thread_id = threading.main_thread().ident
        self._stalled_since = None
        self._last_throttled = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="diagnostics", daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()

    def tick(self):
        self._last_tick = time.monotonic()

    def _run(self):
        next_health = time.monotonic()
        while not self._stop.wait(self.CHECK_INTERVAL):
            try:
                self._check_stall()
                if time.monotonic() >= next_health:
                    next_health = time.monotonic() + self.HEALTH_INTERVAL
                    self._log_health()
            except Exception:
                log.exception("diagnostics check failed")

    def _check_stall(self):
        since_tick = time.monotonic() - self._last_tick
        if since_tick >= self.STALL_THRESHOLD:
            if self._stalled_since is None:
                self._stalled_since = self._last_tick
                log.error("main loop stalled: no tick for %.1fs - thread stacks follow", since_tick)
                self._log_all_stacks()
        elif self._stalled_since is not None:
            log.warning("main loop recovered after %.1fs stall", self._last_tick - self._stalled_since)
            self._stalled_since = None

    def _log_all_stacks(self):
        names = {t.ident: t.name for t in threading.enumerate()}
        for thread_id, frame in sys._current_frames().items():
            marker = " (MAIN)" if thread_id == self._main_thread_id else ""
            stack = "".join(traceback.format_stack(frame))
            log.error("stack of thread %s%s:\n%s", names.get(thread_id, thread_id), marker, stack)

    def _log_health(self):
        throttled = read_throttled()
        if throttled is not None and throttled != self._last_throttled:
            level = logging.WARNING if throttled & 0x1 or throttled & (1 << 16) else logging.INFO
            log.log(level, "throttled flags changed: %s", describe_throttled(throttled))
            self._last_throttled = throttled

        temp = _read_first_line("/sys/class/thermal/thermal_zone0/temp")
        load = _read_first_line("/proc/loadavg")
        rss = _rss_mb()
        try:
            status = self._status_fn()
        except Exception as e:
            status = {"status_error": repr(e)}

        parts = [f"{k}={v}" for k, v in status.items()]
        parts.append(f"throttled={'?' if throttled is None else hex(throttled)}")
        parts.append(f"temp={int(temp) / 1000:.1f}C" if temp else "temp=?")
        parts.append(f"load={load.split()[0]}" if load else "load=?")
        parts.append(f"rss={rss:.0f}MB" if rss is not None else "rss=?")
        parts.append(f"wlan0={_wifi_state() or 'none'}")
        log.info("health: %s", " ".join(parts))
