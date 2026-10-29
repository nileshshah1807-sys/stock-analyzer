"""Logging for the whole app: console + a rotating log file, with Python
warnings and every uncaught error (main thread, worker threads, Tk
callbacks) captured in it.

The old single-file build called warnings.filterwarnings("ignore") and only
logged to the console - that is how 'Starting a Matplotlib GUI outside of the
main thread will likely fail' went unnoticed. Now nothing is silently thrown
away: warnings and tracebacks land in
    <home>/.stock_analyzer_cache/logs/stock_analyzer.log
(Settings -> 'Open log folder'), while the console stays readable."""
from __future__ import annotations
import logging
import logging.handlers
import os
import sys
import threading
import warnings

from stock_analyzer.config import CACHE_DIR

log = logging.getLogger("stock_analyzer")
LOG_DIR = os.path.join(CACHE_DIR, "logs")
LOG_FILE = os.path.join(LOG_DIR, "stock_analyzer.log")
_FORMAT = "%(asctime)s %(levelname)s [%(threadName)s] %(name)s: %(message)s"

# Third-party loggers that are chatty at INFO/DEBUG; their WARNINGs still get through.
_NOISY = ("yfinance", "urllib3", "matplotlib", "PIL", "httpx", "httpcore", "peewee",
          "openai", "google_genai", "curl_cffi")


def setup_logging(level=logging.INFO):
    """Configure logging once, at program start (idempotent)."""
    root = logging.getLogger()
    if getattr(root, "_stock_analyzer_configured", False):
        return LOG_FILE
    root.setLevel(logging.DEBUG)
    if sys.stderr is not None:          # the windowed .exe has no console at all
        console = logging.StreamHandler()
        console.setLevel(level)
        console.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        # warnings go to the FILE only - the console stays readable
        console.addFilter(lambda rec: rec.name != "py.warnings")
        root.addHandler(console)
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(LOG_FILE, maxBytes=2_000_000, backupCount=5,
                                                  encoding="utf-8")
        fh.setLevel(logging.INFO)
        fh.setFormatter(logging.Formatter(_FORMAT))
        root.addHandler(fh)
    except Exception as e:   # read-only profile etc. - keep running console-only
        log.warning(f"log file unavailable ({e}); logging to console only")
    for name in _NOISY:
        logging.getLogger(name).setLevel(logging.WARNING)
    # yfinance reports every ticker without data at ERROR level - thousands of
    # 'possibly delisted' lines per Top-20 scan (92% of the first real log).
    # The scan logs its own one-line summary instead.
    logging.getLogger("yfinance").setLevel(logging.CRITICAL)
    # Python warnings -> 'py.warnings' logger (file). "default" = each distinct
    # warning once per location, instead of the old blanket "ignore".
    # ResourceWarning stays off (as in Python's own defaults): it is garbage-
    # collector noise from libraries (yfinance's cookie DB, HTTP error objects),
    # carries a memory address so it never de-duplicates, and would bury the
    # warnings that matter.
    warnings.simplefilter("default")
    warnings.filterwarnings("ignore", category=ResourceWarning)
    logging.captureWarnings(True)

    def _excepthook(exc_type, exc, tb):
        log.critical("Uncaught exception", exc_info=(exc_type, exc, tb))
    sys.excepthook = _excepthook

    def _thread_excepthook(args):
        if args.exc_type is SystemExit:
            return
        log.error(f"Uncaught exception in thread {getattr(args.thread, 'name', '?')}",
                  exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
    threading.excepthook = _thread_excepthook
    root._stock_analyzer_configured = True
    log.info(f"logging to {LOG_FILE}")
    return LOG_FILE
