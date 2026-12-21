"""
Shared logging for the GHG Normalizer.

Every module gets its logger with get_logger(__name__); all of them are
children of the "ghg_normalizer" logger, which writes to
  - a rotating log file, <log_dir>/ghg_normalizer.log (5 MB x 5 backups)
  - stderr, so the JSON a script prints on stdout stays clean

log_dir defaults to the GHG_LOG_DIR environment variable, else a "logs" folder
next to this file. The level defaults to GHG_LOG_LEVEL, else INFO; the file
always records DEBUG. Call configure_logging() to change either at run time
(ghg_main does this from input_dict["log_dir"] / input_dict["log_level"]).
Never log db_connection: it holds the password.
"""
import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

ROOT_LOGGER_NAME = "ghg_normalizer"
LOG_FILE_NAME = "ghg_normalizer.log"
DEFAULT_LOG_DIR = Path(__file__).resolve().parent / "logs"
_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(funcName)s:%(lineno)d | %(message)s"
_CONSOLE_FORMAT = "%(asctime)s | %(levelname)-8s | %(message)s"
_HANDLER_TAG = "_ghg_normalizer_handler"


def _resolve_level(level) -> int:
    if level is None:
        level = os.environ.get("GHG_LOG_LEVEL", "INFO")
    if isinstance(level, int):
        return level
    resolved = logging.getLevelName(str(level).upper())
    return resolved if isinstance(resolved, int) else logging.INFO


def configure_logging(log_dir=None, level=None) -> logging.Logger:
    """
    (Re)configure the "ghg_normalizer" logger. Safe to call more than once:
    handlers this module added earlier are replaced, never duplicated, so a
    bot that imports the scripts again in the same process gets one line per
    message. Returns the root GHG logger.
    """
    root = logging.getLogger(ROOT_LOGGER_NAME)
    root.setLevel(logging.DEBUG)
    root.propagate = False

    for handler in [h for h in root.handlers if getattr(h, _HANDLER_TAG, False)]:
        root.removeHandler(handler)
        handler.close()

    console = logging.StreamHandler()
    console.setLevel(_resolve_level(level))
    console.setFormatter(logging.Formatter(_CONSOLE_FORMAT, datefmt="%H:%M:%S"))
    setattr(console, _HANDLER_TAG, True)
    root.addHandler(console)

    log_dir = Path(log_dir or os.environ.get("GHG_LOG_DIR") or DEFAULT_LOG_DIR)
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            log_dir / LOG_FILE_NAME, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(logging.Formatter(_FORMAT))
        setattr(file_handler, _HANDLER_TAG, True)
        root.addHandler(file_handler)
    except OSError as exc:
        root.warning("File logging disabled, could not open %s: %s", log_dir / LOG_FILE_NAME, exc)

    return root


def log_file_path():
    """Full path of the log file being written, or None when file logging is off."""
    for handler in logging.getLogger(ROOT_LOGGER_NAME).handlers:
        if getattr(handler, _HANDLER_TAG, False) and isinstance(handler, RotatingFileHandler):
            return handler.baseFilename
    return None


def get_logger(name: str) -> logging.Logger:
    """Logger for a module: get_logger(__name__). Configures logging on first use."""
    root = logging.getLogger(ROOT_LOGGER_NAME)
    if not any(getattr(h, _HANDLER_TAG, False) for h in root.handlers):
        configure_logging()
    short = name.rsplit(".", 1)[-1]
    if short == "__main__":
        short = "main"
    return root.getChild(short)
