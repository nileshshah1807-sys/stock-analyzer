"""Daily Top 20 results on disk: the last scan (restored at start-up, so a
20-minute scan is not lost when the app closes) and a running history of
every scan's picks (the raw material for the track record - how the picks
did AFTER the scan)."""
from __future__ import annotations
import json
import os
import time

from stock_analyzer import config
from stock_analyzer.logsetup import log
from stock_analyzer.storage import write_json_atomic

LAST_SCAN_FILE = "top20_last_scan.json"
HISTORY_FILE = "top20_history.json"
BACKTEST_FILE = "score_backtest.json"
LAST_SCAN_MAX_AGE = 7 * 86400      # an older result is not offered again
HISTORY_MAX = 250                  # scans kept in the history

# what a results row needs to be shown, exported and tracked (the price frame
# and the full info dict stay in memory only)
ROW_KEYS = ("ticker", "company", "market", "price", "price_num", "fundamental", "fundamental_adj",
            "technical", "momentum", "risk", "beta", "beta_pct", "beta_src", "news", "ownership",
            "combined", "coverage",
            "family", "sector_relative")


def _plain(v):
    """JSON-safe copy of a row value (numpy scalars -> Python numbers)."""
    if v is None or isinstance(v, (str, bool)):
        return v
    if type(v).__name__ in ("bool_", "bool"):     # numpy booleans are not Python bools
        return bool(v)
    try:
        f = float(v)
        return f if f == f else None
    except Exception:
        return str(v)


def make_snapshot(rows, market="all", total_scored=0, buy_pool=0, hidden=0, fund_off=False,
                  fund_partial=False, inr_per_usd=None, bench_levels=None, ts=None):
    """One scan as a plain dict."""
    return {"ts": float(ts if ts is not None else time.time()), "market": str(market or "all"),
            "total_scored": int(total_scored or 0), "buy_pool": int(buy_pool or 0),
            "hidden": int(hidden or 0), "fund_off": bool(fund_off), "fund_partial": bool(fund_partial),
            "inr_per_usd": _plain(inr_per_usd),
            "bench": {k: _plain(v) for k, v in (bench_levels or {}).items() if v is not None},
            "rows": [{k: _plain(r.get(k)) for k in ROW_KEYS if k in r} for r in (rows or [])]}


def _path(name, cache_dir=None):
    return os.path.join(cache_dir or config.CACHE_DIR, name)


def save_last_scan(snap, cache_dir=None):
    try:
        write_json_atomic(_path(LAST_SCAN_FILE, cache_dir), snap)
        return True
    except Exception as e:
        log.debug(f"could not save the last scan: {e}")
        return False


def load_last_scan(cache_dir=None, max_age=LAST_SCAN_MAX_AGE):
    """The saved scan, or None when there is none / it is too old / unreadable."""
    try:
        with open(_path(LAST_SCAN_FILE, cache_dir), encoding="utf-8") as f:
            snap = json.load(f)
        if not isinstance(snap, dict) or not isinstance(snap.get("rows"), list) or not snap["rows"]:
            return None
        if time.time() - float(snap.get("ts") or 0) > max_age:
            return None
        if not all(isinstance(r, dict) and r.get("ticker") and r.get("combined") is not None
                   for r in snap["rows"]):
            return None
        return snap
    except Exception:
        return None


def load_history(cache_dir=None):
    """Every recorded scan, oldest first ([] when none)."""
    try:
        with open(_path(HISTORY_FILE, cache_dir), encoding="utf-8") as f:
            hist = json.load(f)
        return [h for h in hist if isinstance(h, dict) and h.get("rows")] if isinstance(hist, list) else []
    except Exception:
        return []


def append_history(snap, cache_dir=None):
    """Add a scan to the history. A later scan of the SAME market on the same
    calendar day replaces the earlier one (one data point per day and market,
    however often Run Scan was clicked)."""
    if not snap or not snap.get("rows"):
        return False
    day = time.strftime("%Y-%m-%d", time.localtime(snap["ts"]))
    hist = [h for h in load_history(cache_dir)
            if not (h.get("market") == snap.get("market")
                    and time.strftime("%Y-%m-%d", time.localtime(h.get("ts") or 0)) == day)]
    hist.append(snap)
    hist.sort(key=lambda h: h.get("ts") or 0)
    try:
        write_json_atomic(_path(HISTORY_FILE, cache_dir), hist[-HISTORY_MAX:])
        return True
    except Exception as e:
        log.debug(f"could not save the scan history: {e}")
        return False


def save_backtest(result, cache_dir=None):
    """Keep the last score back-test (it takes a minute or two to compute)."""
    try:
        write_json_atomic(_path(BACKTEST_FILE, cache_dir), result)
        return True
    except Exception as e:
        log.debug(f"could not save the back-test: {e}")
        return False


def load_backtest(cache_dir=None):
    try:
        with open(_path(BACKTEST_FILE, cache_dir), encoding="utf-8") as f:
            res = json.load(f)
        return res if isinstance(res, dict) and "replay" in res else None
    except Exception:
        return None
