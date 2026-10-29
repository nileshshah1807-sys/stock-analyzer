"""The log file: warnings and uncaught worker-thread errors are recorded
(the old build hid every warning), without garbage-collector noise."""
import logging
import threading
import warnings

import pytest

from stock_analyzer import logsetup


@pytest.fixture
def fresh_logging(tmp_path, monkeypatch):
    """Run setup_logging() into a temp folder, then put everything back."""
    root = logging.getLogger()
    saved = (root.handlers[:], root.level, threading.excepthook, logging.getLogger("py.warnings").handlers[:])
    monkeypatch.setattr(logsetup, "LOG_DIR", str(tmp_path))
    monkeypatch.setattr(logsetup, "LOG_FILE", str(tmp_path / "stock_analyzer.log"))
    monkeypatch.setattr("sys.excepthook", __import__("sys").excepthook)
    with warnings.catch_warnings():
        yield tmp_path / "stock_analyzer.log"
        logging.captureWarnings(False)
    for h in root.handlers[:]:
        if h not in saved[0]:
            root.removeHandler(h)
            h.close()
    root.setLevel(saved[1])
    threading.excepthook = saved[2]
    if hasattr(root, "_stock_analyzer_configured"):
        del root._stock_analyzer_configured


def test_warnings_and_thread_errors_reach_the_log_file(fresh_logging):
    path = logsetup.setup_logging()
    assert path == str(fresh_logging) and logsetup.setup_logging() == path, "idempotent"
    assert sum(isinstance(h, logging.handlers.RotatingFileHandler) for h in logging.getLogger().handlers) == 1
    warnings.warn("Starting a Matplotlib GUI outside of the main thread will likely fail.", UserWarning)
    warnings.warn("unclosed database in <sqlite3.Connection object at 0x0001>", ResourceWarning)

    def boom():
        raise ValueError("worker exploded")
    t = threading.Thread(target=boom, name="scan-worker")
    t.start()
    t.join()
    for h in logging.getLogger().handlers:
        h.flush()
    text = fresh_logging.read_text(encoding="utf-8")
    assert "logging to" in text
    assert "Matplotlib GUI outside of the main thread" in text and "py.warnings" in text
    assert "unclosed database" not in text, "GC noise stays out of the log"
    assert "Uncaught exception in thread scan-worker" in text and "ValueError: worker exploded" in text
