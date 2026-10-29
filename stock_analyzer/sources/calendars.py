"""Exchange trading calendars (NYSE rules, NSE holiday master) for forecast dates."""
from __future__ import annotations
from datetime import datetime
import json
import os
import pandas as pd
import time
import urllib.request
import urllib.parse
from stock_analyzer.config import CACHE_DIR, USER_AGENTS
from stock_analyzer.logsetup import log
from stock_analyzer.sources.india import _nse_quote_opener, _nse_session

# ---------- Forecast ----------
# ---------- Exchange trading calendars (forecast dates) ----------
def _nyse_holidays(start, end):
    """NYSE full-day closures between two dates (the rule-based ones: New
    Year, MLK, Presidents, Good Friday, Memorial, Juneteenth, Independence,
    Labor, Thanksgiving, Christmas - with NYSE's weekend observance rules).
    One-off closures (days of mourning) are not predictable and not listed."""
    from pandas.tseries.holiday import (AbstractHolidayCalendar, Holiday, GoodFriday,
                                        USMartinLutherKingJr, USPresidentsDay, USMemorialDay,
                                        USLaborDay, USThanksgivingDay, nearest_workday,
                                        sunday_to_monday)
    class _NYSE(AbstractHolidayCalendar):
        rules = [
            # a Saturday New Year is NOT made up on the Friday before (NYSE rule)
            Holiday("NewYear", month=1, day=1, observance=sunday_to_monday),
            USMartinLutherKingJr, USPresidentsDay, GoodFriday, USMemorialDay,
            Holiday("Juneteenth", month=6, day=19, start_date="2022-01-01",
                    observance=nearest_workday),
            Holiday("Independence", month=7, day=4, observance=nearest_workday),
            USLaborDay, USThanksgivingDay,
            Holiday("Christmas", month=12, day=25, observance=nearest_workday),
        ]
    return {d.date() for d in _NYSE().holidays(start, end)}

_NSE_HOLIDAYS = {"days": None, "ts": 0.0, "failed_ts": 0.0}

def _parse_nse_holidays(d):
    """Dates out of the nseindia.com holiday-master JSON ({'CM': [{'tradingDate':
    '26-Jan-2026', ...}], ...}; CM = the equity segment)."""
    lists = []
    if isinstance(d, dict):
        lists = [d["CM"]] if isinstance(d.get("CM"), list) else \
            [v for v in d.values() if isinstance(v, list)]
    elif isinstance(d, list):
        lists = [d]
    out = set()
    for lst in lists:
        for row in lst or []:
            if not isinstance(row, dict):
                continue
            raw = str(row.get("tradingDate") or row.get("date") or "").strip()
            for fmt in ("%d-%b-%Y", "%Y-%m-%d", "%d-%m-%Y"):
                try:
                    out.add(datetime.strptime(raw, fmt).date())
                    break
                except Exception:
                    continue
    return out

def nse_holidays(fetch=False):
    """NSE trading holidays (set of dates) - memory, then the disk cache
    (7-day freshness), then (fetch=True only - never from the UI thread) the
    nseindia.com holiday master. None when unknown; a failed fetch isn't
    retried for 6h so a blocked NSE can't slow every analysis down."""
    now = time.time()
    if _NSE_HOLIDAYS["days"] is not None and now - _NSE_HOLIDAYS["ts"] < 86400:
        return _NSE_HOLIDAYS["days"]
    p = os.path.join(CACHE_DIR, "nse_holidays.json")
    disk = None
    try:
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                disk = {datetime.strptime(s, "%Y-%m-%d").date() for s in json.load(f)}
            if now - os.path.getmtime(p) < 7 * 86400:
                _NSE_HOLIDAYS.update(days=disk, ts=now)
                return disk
    except Exception:
        disk = None
    if fetch and now - _NSE_HOLIDAYS["failed_ts"] > 6 * 3600 and \
            not (_nse_session["opener"] is None and _nse_session.get("cooldown", 0) > now):
        days = set()
        try:
            opener = _nse_quote_opener()
            if opener is not None:
                req = urllib.request.Request(
                    "https://www.nseindia.com/api/holiday-master?type=trading",
                    headers={"User-Agent": _nse_session.get("ua") or USER_AGENTS[0],
                             "Accept": "application/json,*/*",
                             "Referer": "https://www.nseindia.com/resources/exchange-communication-holidays"})
                with opener.open(req, timeout=12) as resp:
                    days = _parse_nse_holidays(json.loads(resp.read().decode("utf-8", "ignore")))
        except Exception as e:
            log.debug(f"NSE holiday master fetch failed: {e}")
        if days:
            try:
                with open(p, "w", encoding="utf-8") as f:
                    json.dump(sorted(d.isoformat() for d in days), f)
            except Exception:
                pass
            _NSE_HOLIDAYS.update(days=days, ts=now)
            return days
        _NSE_HOLIDAYS["failed_ts"] = now
    if disk:   # stale list still beats weekends-only
        _NSE_HOLIDAYS.update(days=disk, ts=now)
    return disk

def future_trading_days(last_date, n, market="US"):
    """The next n trading sessions after last_date on the stock's exchange.
    Returns (DatetimeIndex in the input's timezone, calendar note)."""
    start = pd.Timestamp(last_date)
    tz = start.tz
    base = (start.tz_localize(None) if tz is not None else start).normalize()
    end = base + pd.Timedelta(days=int(n * 1.6) + 30)
    if market == "US":
        hol, note = _nyse_holidays(base, end), "NYSE holiday calendar"
    else:
        hol = nse_holidays(fetch=False)
        note = "NSE holiday calendar" if hol else "weekends only (NSE holiday list not loaded)"
        hol = hol or set()
    days, d = [], base
    while len(days) < n:
        d += pd.Timedelta(days=1)
        if d.weekday() < 5 and d.date() not in hol:
            days.append(d)
    idx = pd.DatetimeIndex(days)
    return (idx.tz_localize(tz) if tz is not None else idx), note
