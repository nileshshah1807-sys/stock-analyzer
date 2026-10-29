"""Shared test setup.

* The app derives its cache folder (settings, watchlist, logs, caches) from
  the HOME directory AT IMPORT time, so HOME / USERPROFILE point at a
  throwaway folder BEFORE stock_analyzer is imported - tests never touch the
  real ~/.stock_analyzer_cache.
* Network is blocked for every test not marked `live`, so a test that would
  quietly hit a website fails fast instead of being slow and flaky.
* Markers: `gui` builds Tk widgets (needs a desktop session), `live` talks to
  real websites and only runs on request:  pytest -m live
"""
import gc
import os
import socket
import sys
import tempfile
import types
import pytest

_SANDBOX = tempfile.mkdtemp(prefix="stock_analyzer_tests_")
os.environ["USERPROFILE"] = _SANDBOX
os.environ["HOME"] = _SANDBOX
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

def pytest_collection_modifyitems(config, items):
    if "live" in (config.getoption("-m") or ""):
        return
    skip = pytest.mark.skip(reason="live network test - run with: pytest -m live")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)


class NetworkBlocked(RuntimeError):
    pass


class _OfflineYF:
    """Stands in for the yfinance module. yfinance downloads through
    curl_cffi (C code), which the socket block below cannot see - so any
    use a test did not stub fails fast here instead of going online."""
    def __getattr__(self, name):
        raise NetworkBlocked(f"test used yfinance.{name} without stubbing it")


@pytest.fixture(autouse=True)
def _no_real_keyring(monkeypatch):
    """API keys a test saves go to the sandbox's encrypted file, never to the
    Windows Credential Manager (where they would replace the user's real keys)."""
    import stock_analyzer.storage as storage
    monkeypatch.setattr(storage, "HAS_KEYRING", False)


@pytest.fixture(autouse=True)
def _fresh_symbol_registry():
    """Yahoo-symbol / NSE-series maps are process-wide: every test starts
    from an empty registry so one test's master can't leak into the next."""
    from stock_analyzer.sources import symbols
    symbols.register_master({})
    yield
    symbols.register_master({})


@pytest.fixture(autouse=True)
def _no_network(request, monkeypatch):
    if "live" in request.keywords:
        yield
        return
    def refuse(*a, **k):
        raise NetworkBlocked(f"test tried to open a network connection: {a[:1]}")
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    # the browser-grade transport (curl_cffi) bypasses the socket block too:
    # switch it off so NSE/BSE fetchers fall back to (blocked) urllib
    from stock_analyzer import browser_http
    monkeypatch.setattr(browser_http, "_cr", None)
    offline = _OfflineYF()
    for name, mod in list(sys.modules.items()):
        yf = getattr(mod, "yf", None) if name.startswith("stock_analyzer") else None
        if isinstance(yf, types.ModuleType) and yf.__name__ == "yfinance":
            monkeypatch.setattr(mod, "yf", offline)
    yield


@pytest.fixture
def bare_app():
    """A real StockAnalyzerApp window WITHOUT its __init__ (no network, no
    background jobs): tests attach just the widgets/state they exercise."""
    import customtkinter as ctk
    from stock_analyzer.ui.app import StockAnalyzerApp
    app = StockAnalyzerApp.__new__(StockAnalyzerApp)
    ctk.CTk.__init__(app)
    app.withdraw()
    app.status_var = ctk.StringVar(value="")
    yield app
    close_tk_app(app)


def close_tk_app(app):
    """Destroy a test window AND finalize its Tk variables / images right
    here on the main thread. Left to the garbage collector they can be
    finalized inside a later test's worker thread, where every Tk call waits
    a second for a main loop that is not running (a 2 s test took 45 s)."""
    try:
        app.destroy()
    except Exception:
        pass
    try:
        app.__dict__.clear()
    except Exception:
        pass
    hook = sys.unraisablehook
    sys.unraisablehook = lambda *a: None    # '__del__ on a destroyed window' is expected here
    try:
        gc.collect()
    finally:
        sys.unraisablehook = hook
