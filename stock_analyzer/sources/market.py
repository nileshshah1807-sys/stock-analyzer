"""Home-tab market scanner (movers) and NYSE / NSE market clocks."""
from __future__ import annotations
from datetime import datetime, time as dt_time, timedelta, timezone
import pandas as pd
import re
import time
import yfinance as yf
try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None
from stock_analyzer.config import INDIA_TICKERS, US_TICKERS, _BUILTIN_US_ETFS
from stock_analyzer.logsetup import log
from stock_analyzer.sources.calendars import _nyse_holidays, nse_holidays
from stock_analyzer.sources.yahoo import fetch_index_quotes, fetch_yahoo_quotes_batch
from stock_analyzer.utils import _company_key, _pretty_company, _safe_num

# ---------- Market ----------
HOME_US_COUNT = 300     # Home-tab US movers: this many of the largest listed companies

def home_universe(master):
    """Tickers the Home tab's movers are drawn from, each COMPANY once:
    US    - the HOME_US_COUNT largest companies by market cap in the official
            directory (share classes merged: GOOGL, not GOOGL + GOOG),
    India - today's members of NSE's broad liquid index (NIFTY 200).
    The lists frozen into the program are the fallback (first run / offline);
    they also carried dead tickers and every Indian company twice (NSE + BSE).
    Returns (us tickers, india tickers, us label, india label)."""
    master = master or {}
    us_meta, us_names = master.get("us_meta") or {}, master.get("us_names") or {}
    ranked = sorted((t for t in (master.get("us") or []) if (us_meta.get(t) or {}).get("mcap")),
                    key=lambda t: -float(us_meta[t]["mcap"]))
    us, seen = [], set()
    for t in ranked:
        name = re.sub(r"\s+Class\s+[A-Z]\b.*$", "", _pretty_company(us_names.get(t) or t), flags=re.I)
        key = _company_key(name) or t
        if key in seen:
            continue
        seen.add(key)
        us.append(t)
        if len(us) >= HOME_US_COUNT:
            break
    if len(us) >= 50:
        us_label = f"{len(us)} largest companies by market cap"
    else:
        us = list(dict.fromkeys(t for t in US_TICKERS if t not in _BUILTIN_US_ETFS))
        us_label = f"{len(us)} widely followed stocks (built-in list)"
    members = [f"{s}.NS" for s in (master.get("nse_index") or [])]
    if len(members) >= 20:
        india = list(dict.fromkeys(members))
        in_label = f"{master.get('nse_index_name') or 'NSE index'} ({len(india)} companies)"
    else:
        nse = [t for t in INDIA_TICKERS if t.endswith(".NS")]
        have = {t[:-3] for t in nse}
        india = list(dict.fromkeys(nse + [t for t in INDIA_TICKERS
                                          if t.endswith(".BO") and t[:-3] not in have]))
        in_label = f"{len(india)} large companies (built-in list)"
    return us, india, us_label, in_label

class MarketScanner:
    @staticmethod
    def scan_market(tickers, market_name="", batch_size=12):
        """Price / change / volume for the Home movers. Bulk quotes first (one
        request per 80 tickers - 300 stocks in 4 requests); the slower
        per-batch history download only when the quote service is down."""
        results = MarketScanner._scan_quotes(tickers)
        if len(results) >= max(3, len(tickers) // 3):
            return results
        return MarketScanner._scan_download(tickers, market_name, batch_size)
    @staticmethod
    def _scan_quotes(tickers):
        try:
            quotes = fetch_yahoo_quotes_batch(list(tickers)) or {}
        except Exception as e:
            log.debug(f"bulk quote scan failed: {e}")
            return []
        results = []
        for t in tickers:
            q = quotes.get(t) or {}
            price = _safe_num(q.get("currentPrice"))
            pct = _safe_num(q.get("regularMarketChangePercent"))
            if price is None or pct is None:
                continue
            chg = _safe_num(q.get("regularMarketChange"))
            vol = _safe_num(q.get("regularMarketVolume")) or 0.0
            results.append({"ticker": t, "price": price,
                            "change": chg if chg is not None else price - price / (1 + pct / 100.0),
                            "change_pct": pct, "volume": int(vol), "turnover": price * vol})
        return results
    @staticmethod
    def _scan_download(tickers, market_name="", batch_size=12):
        results = []
        for i in range(0, len(tickers), batch_size):
            batch = tickers[i:i + batch_size]
            try:
                data = yf.download(batch, period="5d", interval="1d", group_by="ticker",
                                   threads=True, progress=False, auto_adjust=False, prepost=False)
                for t in batch:
                    try:
                        if len(batch) == 1:
                            df = data
                        else:
                            if t not in data:
                                continue
                            df = data[t]
                        if df is None or df.empty or len(df) < 2:
                            continue
                        df = df.dropna()
                        if len(df) < 2:
                            continue
                        close = float(df["Close"].iloc[-1])
                        prev = float(df["Close"].iloc[-2])
                        vol = int(df["Volume"].iloc[-1]) if "Volume" in df else 0
                        results.append({"ticker": t, "price": close, "change": close - prev,
                                        "change_pct": ((close - prev) / prev * 100) if prev else 0,
                                        "volume": vol, "turnover": close * vol})
                    except Exception:
                        continue
                time.sleep(0.25)
            except Exception as e:
                log.warning(f"Scan error {market_name}: {e}")
                time.sleep(0.6)
        return results
    @staticmethod
    def get_movers(results):
        if not results:
            return [], [], [], []
        df = pd.DataFrame(results)
        return (df.sort_values("change_pct", ascending=False).head(10).to_dict("records"),
                df.sort_values("change_pct", ascending=True).head(10).to_dict("records"),
                df.sort_values("volume", ascending=False).head(10).to_dict("records"),
                df.sort_values("turnover", ascending=False).head(10).to_dict("records"))
    @staticmethod
    def get_indices():
        # Fast path: one Yahoo v7 bulk request for all index symbols (the Home
        # header chips render at a glance); per-index yfinance only as fallback.
        return fetch_index_quotes()

class MarketClock:
    NY_OFFSET = -4
    IN_OFFSET = 5.5
    @classmethod
    def ny_tz(cls):
        if ZoneInfo:
            try:
                return ZoneInfo("America/New_York")
            except Exception:
                return None
        return None
    @classmethod
    def in_tz(cls):
        if ZoneInfo:
            try:
                return ZoneInfo("Asia/Kolkata")
            except Exception:
                return None
        return None
    @staticmethod
    def now_in_tz(tz, offset_hours):
        if tz:
            return datetime.now(tz)
        # utcnow() is deprecated on 3.12+; build the same naive UTC+offset value explicitly
        return datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=offset_hours)
    @staticmethod
    def _status(now, open_t, close_t, holidays=None):
        """Open/closed + countdown. `holidays`: exchange holiday dates - the
        clock used to show LIVE on Christmas or Diwali, and counted down to an
        'open' on a day the exchange stays shut."""
        holidays = holidays or ()
        def trading_day(d):
            return d.weekday() < 5 and d.date() not in holidays
        current_t = now.time()
        today_trades = trading_day(now)
        is_open = today_trades and open_t <= current_t < close_t
        if is_open:
            next_event = now.replace(hour=close_t.hour, minute=close_t.minute, second=0, microsecond=0)
            event_name = "Closes in"
        else:
            if today_trades and current_t < open_t:
                next_event = now.replace(hour=open_t.hour, minute=open_t.minute, second=0, microsecond=0)
            else:
                nxt = now + timedelta(days=1)
                while not trading_day(nxt):
                    nxt += timedelta(days=1)
                next_event = nxt.replace(hour=open_t.hour, minute=open_t.minute, second=0, microsecond=0)
            event_name = "Opens in"
        delta = next_event - now
        if delta.total_seconds() < 0:
            delta = timedelta(0)
        return {"is_open": is_open, "now": now, "event_name": event_name, "delta": delta,
                "holiday": now.weekday() < 5 and now.date() in holidays}
    _nyse_hol = {"day": None, "dates": ()}
    @classmethod
    def _nyse_holidays_near(cls, now):
        """NYSE holidays around today, recomputed once a day (the clock ticks
        every second)."""
        if cls._nyse_hol["day"] != now.date():
            try:
                d = pd.Timestamp(now.date())
                dates = _nyse_holidays(d - pd.Timedelta(days=2), d + pd.Timedelta(days=21))
            except Exception:
                dates = ()
            cls._nyse_hol = {"day": now.date(), "dates": dates}
        return cls._nyse_hol["dates"]
    @classmethod
    def get_nyse_status(cls):
        now = cls.now_in_tz(cls.ny_tz(), cls.NY_OFFSET)
        return cls._status(now, dt_time(9, 30), dt_time(16, 0), cls._nyse_holidays_near(now))
    @classmethod
    def get_nse_status(cls):
        try:
            hol = nse_holidays(fetch=False)   # memory / disk only - never the network here
        except Exception:
            hol = None
        return cls._status(cls.now_in_tz(cls.in_tz(), cls.IN_OFFSET), dt_time(9, 15), dt_time(15, 30), hol)
    @staticmethod
    def format_delta(delta):
        total = max(0, int(delta.total_seconds()))
        days, rem = divmod(total, 86400)
        hours, rem = divmod(rem, 3600)
        minutes, seconds = divmod(rem, 60)
        if days > 0:
            return f"{days}d {hours}h {minutes}m"
        if hours > 0:
            return f"{hours}h {minutes}m {seconds}s"
        return f"{minutes}m {seconds}s"
