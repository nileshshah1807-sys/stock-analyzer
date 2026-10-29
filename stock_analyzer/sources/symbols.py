"""Symbol registry: the app's own tickers vs the symbols each data source expects.

The app identifies Indian listings by what the EXCHANGE publishes: NSE trading
symbol ('AAKAAR.NS') and numeric BSE scrip code ('500325.BO' - the code is
what every bseindia.com API takes). Two sources need something else:

  * Yahoo Finance lists BSE scrips by scrip ID, not by code: 'RELIANCE.BO'.
    '500325.BO' answers "possibly delisted; no price data" (checked live
    2026-10-01: 1 of 72 sampled codes resolved, 67 of 72 scrip IDs did).
    yahoo_symbol() translates on the way OUT to Yahoo only.
    (NSE symbols go to Yahoo unchanged. Yahoo's 'X-SM.NS' form for Emerge
    stocks is a quote-only stub - no history, no fundamentals - so it is not
    used; SME stocks Yahoo lacks fall back to nseindia.com's own history.)
  * nseindia.com's quote API wants the trading SERIES (EQ / BE / SM) next to
    the symbol - nse_series().

The maps come from the official symbol masters (sources/exchanges.py) and
reload whenever those refresh."""
from __future__ import annotations
import re
import threading

_REG = {"loaded": False, "bse_sid": {}, "nse_series": {}}
_LOCK = threading.Lock()
_YAHOO_SYMBOL_RE = re.compile(r"^[A-Z0-9&\-]{1,20}$")


def register_master(master):
    """(Re)build the maps from a symbol-master dict (see exchanges.py)."""
    master = master or {}
    sid = {}
    for code, m in (master.get("bse_meta") or {}).items():
        s = str((m or {}).get("sid") or "").strip().upper()
        if s and _YAHOO_SYMBOL_RE.match(s):
            sid[str(code)] = s
    series = {}
    for sym, m in (master.get("nse_meta") or {}).items():
        ser = str((m or {}).get("series") or "").strip().upper()
        if ser:
            series[str(sym).upper()] = ser
    with _LOCK:
        _REG.update(loaded=True, bse_sid=sid, nse_series=series)


def _ensure():
    if _REG["loaded"]:
        return
    try:
        from stock_analyzer.sources.exchanges import load_symbol_master_cache
        register_master(load_symbol_master_cache())
    except Exception:
        with _LOCK:
            _REG["loaded"] = True


def bse_scrip_id(code):
    """BSE scrip ID ('RELIANCE') for a numeric scrip code, or None."""
    _ensure()
    return _REG["bse_sid"].get(str(code).strip())


def nse_series(symbol):
    """Trading series (EQ / BE / SM) of an NSE symbol per the master, or None."""
    _ensure()
    return _REG["nse_series"].get(str(symbol).strip().upper())


def yahoo_symbol(ticker):
    """The symbol Yahoo Finance serves this ticker under (unchanged when no
    translation is known - US tickers, indices, NSE symbols, name-style .BO)."""
    t = str(ticker or "").strip().upper()
    if t.endswith(".BO") and t[:-3].isdigit():
        sid = bse_scrip_id(t[:-3])
        if sid:
            return f"{sid}.BO"
    return t


def yahoo_candidates(ticker):
    """Yahoo symbols to try in order: the translated one, then the plain
    ticker (a handful of scrips still answer under the numeric code)."""
    t = str(ticker or "").strip().upper()
    y = yahoo_symbol(t)
    return [y] if y == t else [y, t]
