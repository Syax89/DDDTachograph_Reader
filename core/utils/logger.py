"""Centralized logging configuration for DDD Tachograph Reader."""
import logging
import threading
from contextvars import ContextVar
from typing import Optional

_logger = None
_console_handler = None
_counter = None
_lock = threading.Lock()

# Substrings (lower-cased) marking a log line as a decoder failure diagnostic.
# The original heuristic only caught "... fail"/"...failed", so real
# abort/verify-error/skip diagnostics — "invalid header timestamp, aborting",
# "ECDSA verify error", "Sensor block dropped: implausible values",
# "data too short ... skipping" — slipped through and silently undercounted
# ``decoder_failure_count`` (REPORT-ERROR-COUNT: XF-F6). Sample: these markers
# are matched against the rendered message; keep them specific enough not to
# catch benign progress lines ("faults", "events", "fields" are deliberately
# absent).
_FAILURE_MARKERS = (
    "fail", "error", "invalid", "abort", "drop", "skip", "too short",
    "reject", "refus", "corrupt", "malformed", "missing", "unable",
    "cannot", "implausible", "truncat",
)


def redact(value):
    """Non-reversible placeholder for a personal-data value in a log line.

    Card numbers and cardholder names are personal data and must never reach
    the logs verbatim (LOG-PII: F-F8 / XF-F10). Use this in place of the raw
    value in DEBUG statements; an empty/absent value renders as ``""``.
    """
    text = "" if value is None else str(value).strip()
    return "<redacted>" if text else ""


class _FailureTally:
    """The decoder failures counted during one parse (see :func:`begin_failure_tally`)."""

    def __init__(self, parent: Optional["_FailureTally"] = None):
        self.parent = parent
        self.failure_count = 0
        self.failures: list[str] = []

    def add(self, message: str, count: int = 1) -> None:
        self.failure_count += count
        if len(self.failures) < 500:
            self.failures.append(message)

    def reset(self) -> None:
        self.failure_count = 0
        self.failures.clear()


#: The tally of the running parse. A context variable, so a parse on another
#: thread and a nested parse (a card embedded in a vehicle-unit download)
#: each count their own failures instead of resetting a shared counter.
_TALLY: ContextVar[Optional[_FailureTally]] = ContextVar(
    "tacho_decoder_failures", default=None)


class _CountingHandler(logging.Handler):
    """Counts decoder failure events without emitting them to the console.

    Decoder leaf functions report problems via ``logger.debug("... failed ...")``.
    Those events are otherwise invisible when the console level is WARNING. This
    handler always receives them (the logger is kept at DEBUG) and tallies the
    ones whose message signals a failure, so the parser can expose a
    ``decoder_failure_count`` metric regardless of console verbosity.
    """

    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.failure_count = 0
        self.failures: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage()
        except Exception:
            return
        lowered = message.lower()
        if any(marker in lowered for marker in _FAILURE_MARKERS):
            # Handlers run on the thread that logged, so the context variable
            # is the tally of the parse that logged this line.
            tally = _TALLY.get()
            if tally is not None:
                tally.add(message)
                return
            self.failure_count += 1
            if len(self.failures) < 500:
                self.failures.append(message)

    def reset(self) -> None:
        self.failure_count = 0
        self.failures.clear()


def get_logger(name: str = "ddd_tacho") -> logging.Logger:
    """Get or create the project logger.

    A single shared logger is returned regardless of *name*: callers pass
    ``__name__`` only by convention, but using it would label every record
    with whichever module happened to call first.
    """
    global _logger, _console_handler, _counter
    with _lock:
        if _logger is None:
            _logger = logging.getLogger("ddd_tacho")
            _counter = _CountingHandler()
            _has_external = bool(_logger.handlers)
            _logger.addHandler(_counter)
            _logger.setLevel(logging.DEBUG)
            _logger.propagate = False
            if not _has_external:
                _console_handler = logging.StreamHandler()
                _console_handler.setFormatter(logging.Formatter(
                    '%(asctime)s [%(levelname)s] %(name)s: %(message)s',
                    datefmt='%H:%M:%S'
                ))
                _console_handler.setLevel(logging.WARNING)
                _logger.addHandler(_console_handler)
    return _logger


def reset_logger() -> None:
    """Tear the shared logger back down to its pristine, unconfigured state.

    ``logging.getLogger("ddd_tacho")`` hands back the *same* process-global
    object to every caller, so handlers, level and ``propagate`` configured by
    one part of the program (or one test module) leak into every other. This
    detaches every handler, restores the defaults and clears the cached
    wrapper, so the next :func:`get_logger` rebuilds it from scratch.

    Test fixtures call this around each test to guarantee that a module which
    configures the logger cannot starve another module's assertions of the
    records they expect.
    """
    global _logger, _console_handler, _counter
    with _lock:
        shared = logging.getLogger("ddd_tacho")
        for handler in list(shared.handlers):
            shared.removeHandler(handler)
        shared.setLevel(logging.NOTSET)
        shared.propagate = True
        _logger = None
        _console_handler = None
        _counter = None


def set_level(level: int) -> None:
    """Set console verbosity. The logger stays at DEBUG so failures are counted."""
    get_logger()
    if _console_handler is not None:
        _console_handler.setLevel(level)


def enable_debug() -> None:
    """Enable debug output on the console."""
    set_level(logging.DEBUG)


def begin_failure_tally():
    """Start counting decoder failures for one parse; returns a token for
    :func:`end_failure_tally`.

    Inside, :func:`decoder_failure_count` and :func:`decoder_failures` read
    this parse's tally only. A parse started inside another one (a card
    embedded in a vehicle-unit download) has its own tally, added to the outer
    one when it ends, so the file's count includes the card's.
    """
    get_logger()
    return _TALLY.set(_FailureTally(parent=_TALLY.get()))


def end_failure_tally(token) -> None:
    """End the tally started by :func:`begin_failure_tally`."""
    tally = _TALLY.get()
    _TALLY.reset(token)
    if tally is not None and tally.parent is not None:
        tally.parent.failure_count += tally.failure_count
        room = 500 - len(tally.parent.failures)
        if room > 0:
            tally.parent.failures.extend(tally.failures[:room])


def decoder_failure_count() -> int:
    """Number of decoder failure events recorded since the last reset (in a
    parse: the running parse's tally)."""
    get_logger()
    tally = _TALLY.get()
    if tally is not None:
        return tally.failure_count
    with _lock:
        return _counter.failure_count if _counter else 0


def decoder_failures() -> list:
    """Captured decoder failure messages (capped) since the last reset (in a
    parse: the running parse's tally)."""
    get_logger()
    tally = _TALLY.get()
    if tally is not None:
        return list(tally.failures)
    with _lock:
        return list(_counter.failures) if _counter else []


def reset_decoder_failures() -> None:
    """Reset the decoder failure tally (in a parse: the running parse's)."""
    get_logger()
    tally = _TALLY.get()
    if tally is not None:
        tally.reset()
        return
    with _lock:
        if _counter is not None:
            _counter.reset()
