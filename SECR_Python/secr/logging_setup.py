"""Logging: console + one log file per 6 hours (SECR_<yyyymmdd>_<HH>.log, HH = 00/06/12/18, shared by every run
in that window; run.log_file_hours changes the length), with the run / batch / file context on every line
(run.daily_log_file: false = one file per run, as before).

Every line looks like::

    2026-11-23 10:15:02,123 INFO    [run 3f2a9c1b7d40] [b40-file_0] [secr.normalize] [batch 40][file 77] Sheet 'Data' submitted

* ``run``      - correlation id of this run (one per CLI / AA call)
* thread name  - ``batch_N`` = batch worker, ``b<batch>-file_N`` = file worker of that batch
* logger name  - which module wrote the line (secr.db, secr.storage, secr.ai_client, ...)
* ``[batch][file]`` - set per worker thread with :func:`log_context`, so even low-level modules
  (DB, S3, Odin, CSV) that do not know the batch show it.

Use ``--debug`` (CLI) or ``debug: true`` (AA) to also see every SQL statement, HTTP call and poll.
"""
from __future__ import annotations

import contextlib
import logging
import os
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Iterator

LOGGER_NAME = "secr"

_ctx = threading.local()


def _current_prefix() -> str:
    parts = []
    batch_id = getattr(_ctx, "batch_id", None)
    file_id = getattr(_ctx, "file_id", None)
    if batch_id is not None:
        parts.append(f"[batch {batch_id}]")
    if file_id is not None:
        parts.append(f"[file {file_id}]")
    return "".join(parts) + " " if parts else ""


class _ContextFilter(logging.Filter):
    """Adds ``%(ctx)s`` (the batch/file prefix of the current thread) to every record."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not hasattr(record, "ctx"):
            record.ctx = _current_prefix()
        return True


@contextlib.contextmanager
def log_context(**values) -> Iterator[None]:
    """Set batch_id / file_id for every log line written by this thread inside the block."""
    old = {k: getattr(_ctx, k, None) for k in values}
    for k, v in values.items():
        setattr(_ctx, k, v)
    try:
        yield
    finally:
        for k, v in old.items():
            setattr(_ctx, k, v)


def current_context() -> dict:
    """The batch/file tags of this thread, to pass on to worker threads with log_context(**...)."""
    return {"batch_id": getattr(_ctx, "batch_id", None), "file_id": getattr(_ctx, "file_id", None)}


LOG_PREFIX = "SECR"


@contextlib.contextmanager
def _interprocess_lock(fh) -> Iterator[None]:
    """Exclusive lock on the open file ``fh``, held by one process at a time (Windows and POSIX)."""
    locked = False
    try:
        if os.name == "nt":
            import msvcrt

            fh.seek(0)
            try:
                msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)  # retries for about 10 seconds
                locked = True
            except OSError:
                pass  # still locked after the retries: write anyway rather than lose the line
        else:
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            locked = True
        yield
    finally:
        if locked:
            if os.name == "nt":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


DEFAULT_LOG_FILE_HOURS = 6


class PeriodFileHandler(logging.Handler):
    """Appends every line to ``<log_dir>/SECR_<yyyymmdd>_<HH>.log``: one file per ``hours``-hour window
    (default 6: HH = 00, 06, 12, 18), shared by all runs.

    * The time of each line picks the file, so a run that crosses a window boundary (e.g. 12:00) carries on in
      the next window's file.
    * Several processes (e.g. two bots, or AA and the command line) can write to the same file: each line is
      written while holding a lock on ``SECR.log.lock`` in the same folder, at the current end of the file,
      so lines of different processes never overwrite each other.
    * Lines of different runs are told apart by ``[run <id>]``.
    """

    def __init__(self, log_dir: Path, prefix: str = LOG_PREFIX, encoding: str = "utf-8",
                 hours: int = DEFAULT_LOG_FILE_HOURS):
        super().__init__()
        if not 1 <= hours <= 24 or 24 % hours:
            raise ValueError(f"log file hours must divide 24 (1, 2, 3, 4, 6, 8, 12 or 24), got {hours}")
        self.log_dir = Path(log_dir)
        self.prefix = prefix
        self.encoding = encoding
        self.hours = hours
        self._window = None
        self._stream = None
        self._lock_file = None

    def _window_of(self, when: datetime) -> datetime:
        """Start of the window ``when`` falls in, e.g. 13:45 -> 12:00 for 6-hour windows."""
        return when.replace(hour=when.hour - when.hour % self.hours, minute=0, second=0, microsecond=0)

    def path_for(self, when: datetime) -> Path:
        return self.log_dir / f"{self.prefix}_{self._window_of(when):%Y%m%d_%H}.log"

    def emit(self, record: logging.LogRecord) -> None:
        try:
            data = (self.format(record) + "\n").replace("\n", os.linesep).encode(self.encoding, "replace")
            window = self._window_of(datetime.fromtimestamp(record.created))
            if self._lock_file is None:
                self.log_dir.mkdir(parents=True, exist_ok=True)
                self._lock_file = open(self.log_dir / f"{self.prefix}.log.lock", "a+b")  # noqa: SIM115
            with _interprocess_lock(self._lock_file):
                if window != self._window or self._stream is None:
                    if self._stream is not None:
                        self._stream.close()
                    self._stream = open(self.path_for(window), "ab")  # noqa: SIM115
                    self._window = window
                self._stream.seek(0, os.SEEK_END)
                self._stream.write(data)
                self._stream.flush()
        except Exception:
            self.handleError(record)

    def flush(self) -> None:
        with contextlib.suppress(Exception):
            if self._stream is not None:
                self._stream.flush()

    def close(self) -> None:
        self.acquire()
        try:
            for fh in (self._stream, self._lock_file):
                if fh is not None:
                    with contextlib.suppress(Exception):
                        fh.close()
            self._stream = self._lock_file = None
            self._window = None
        finally:
            self.release()
            super().close()


def setup_logging(log_dir: Path, level: int = logging.INFO,
                  daily: bool = True,
                  hours: int = DEFAULT_LOG_FILE_HOURS) -> tuple[logging.Logger, str, str]:
    """Configure the 'secr' logger. Returns the logger, the run's correlation id and the log file path.

    ``daily=True`` (run.daily_log_file): every run appends to the shared file of the current ``hours``-hour
    window (run.log_file_hours, default 6), ``SECR_<yyyymmdd>_<HH>.log``.
    ``daily=False``: one new file per run, ``SECR_<yyyymmdd>_<hhmmss>_<run id>.log`` (the old behaviour).
    Safe to call again in the same Python process (AA keeps the session open): old handlers are closed.
    """
    correlation_id = uuid.uuid4().hex[:12]
    log_dir.mkdir(parents=True, exist_ok=True)
    if daily:
        file_handler: logging.Handler = PeriodFileHandler(log_dir, hours=hours)
        log_file = file_handler.path_for(datetime.now())
    else:
        log_file = log_dir / f"{LOG_PREFIX}_{datetime.now():%Y%m%d_%H%M%S}_{correlation_id}.log"
        file_handler = logging.FileHandler(log_file, encoding="utf-8")

    fmt = logging.Formatter(
        f"%(asctime)s %(levelname)-7s [run {correlation_id}] [%(threadName)s] [%(name)s] %(ctx)s%(message)s"
    )
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level)
    for old in list(logger.handlers):
        logger.removeHandler(old)
        old.close()
    logger.propagate = False

    console = logging.StreamHandler()
    for handler in (console, file_handler):
        handler.setFormatter(fmt)
        handler.addFilter(_ContextFilter())
        logger.addHandler(handler)

    # Third-party libraries stay quiet unless something goes wrong.
    for noisy in ("botocore", "boto3", "s3transfer", "urllib3", "requests", "pymysql"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    if daily:
        logger.info("========== Run %s started (pid %d) ==========", correlation_id, os.getpid())
    logger.info("Log file: %s (level %s%s)", log_file, logging.getLevelName(level),
                f"; one file per {hours}h, this run's lines carry [run {correlation_id}]" if daily else "")
    return logger, correlation_id, str(log_file)


def module_logger(name: str) -> logging.Logger:
    """Logger for a module, e.g. ``module_logger(__name__)`` -> 'secr.db'. Inherits the run's handlers."""
    return logging.getLogger(name if name.startswith(LOGGER_NAME) else f"{LOGGER_NAME}.{name}")


@contextlib.contextmanager
def timed_step(log, step: str, level: int = logging.INFO) -> Iterator[None]:
    """Log '<step> - started' / '<step> - done in 1.2s' / '<step> - FAILED after 1.2s: error'."""
    log.log(level, "%s - started", step)
    started = time.monotonic()
    try:
        yield
    except Exception as exc:
        log.error("%s - FAILED after %.1fs: %s: %s", step, time.monotonic() - started, type(exc).__name__, exc)
        raise
    log.log(level, "%s - done in %.1fs", step, time.monotonic() - started)


class ContextLogger(logging.LoggerAdapter):
    """Logger bound to a batch / file (kept for the flows; the prefix comes from ``extra``)."""

    def process(self, msg, kwargs):
        parts = []
        if self.extra.get("batch_id") is not None:
            parts.append(f"[batch {self.extra['batch_id']}]")
        if self.extra.get("file_id") is not None:
            parts.append(f"[file {self.extra['file_id']}]")
        extra = dict(kwargs.get("extra") or {})
        extra.setdefault("ctx", "".join(parts) + " " if parts else _current_prefix())
        kwargs["extra"] = extra
        return msg, kwargs

    def child(self, **extra) -> "ContextLogger":
        merged = dict(self.extra)
        merged.update(extra)
        return ContextLogger(self.logger, merged)


def get_logger(name: str = LOGGER_NAME, **extra) -> ContextLogger:
    return ContextLogger(module_logger(name), extra)
