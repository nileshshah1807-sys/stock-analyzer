"""Price-history fallback chain and the authentic live-price snapshot."""
from __future__ import annotations
import pandas as pd
import yfinance as yf
from stock_analyzer.sources.india import (
    fetch_bse_history, fetch_bse_quote_data, fetch_india_official_info,
    fetch_nse_fundamentals, fetch_nse_history, fetch_screener_fundamentals, unify_indian_pe)
from stock_analyzer.sources.symbols import yahoo_candidates
from stock_analyzer.sources.yahoo import fetch_yahoo_chart_history, fetch_yahoo_quotes_batch
import json
from datetime import date, timedelta
from stock_analyzer.utils import _http_get, _safe_num, run_parallel

_LIVE_PRICE_KEYS = ("regularMarketPrice", "regularMarketChange", "regularMarketChangePercent",
                    "regularMarketPreviousClose", "regularMarketOpen",
                    "regularMarketDayHigh", "regularMarketDayLow", "regularMarketVolume",
                    "fiftyTwoWeekHigh", "fiftyTwoWeekLow",
                    "quoteAsOf", "regularMarketTime")   # quote time -> freshness labels

def fetch_live_price_snapshot(ticker, cross=None):
    """Live price block (LTP, change, day high/low, open, prev close, 52w band)
    from the most AUTHENTIC source for the ticker's market:
      .NS -> nseindia.com quote API, then the bseindia.com twin via the ISIN map
      .BO -> bseindia.com scrip header, then the nseindia.com twin via the ISIN map
      US  -> Yahoo v7 quote (1 request, official US-market consolidated tape)
    Yahoo fills in only when the official exchange had no price. {} on failure."""
    t = str(ticker).upper().strip()
    snap, source = {}, None
    if t.endswith(".NS"):
        off = fetch_nse_fundamentals(t[:-3])
        snap = {k: off[k] for k in _LIVE_PRICE_KEYS if off.get(k) is not None}
        source = "nseindia.com" if snap else None
        if "regularMarketPrice" not in snap:
            code = ((cross or {}).get("nse_to_bse") or {}).get(t[:-3])
            if code:
                bq = fetch_bse_quote_data(code)
                got = {k: bq[k] for k in _LIVE_PRICE_KEYS if bq.get(k) is not None and k not in snap}
                if got and not snap:
                    source = "bseindia.com"
                snap.update(got)
    elif t.endswith(".BO"):
        bq = fetch_bse_quote_data(t[:-3])
        snap = {k: bq[k] for k in _LIVE_PRICE_KEYS if bq.get(k) is not None}
        source = "bseindia.com" if snap else None
        if "regularMarketPrice" not in snap:
            sym = ((cross or {}).get("bse_to_nse") or {}).get(t[:-3])
            if sym:
                nq = fetch_nse_fundamentals(sym)
                got = {k: nq[k] for k in _LIVE_PRICE_KEYS if nq.get(k) is not None and k not in snap}
                if got and not snap:
                    source = "nseindia.com"
                snap.update(got)
    if "regularMarketPrice" not in snap:   # US stocks land here; also Indian last resort
        yq = (fetch_yahoo_quotes_batch([t], chunk=1) or {}).get(t) or {}
        for k in _LIVE_PRICE_KEYS:
            v = yq.get(k)
            if v is not None and k not in snap:
                snap[k] = v
        if yq.get("currentPrice") is not None and "regularMarketPrice" not in snap:
            snap["regularMarketPrice"] = yq["currentPrice"]
        if snap and source is None:
            source = "yahoo"
    if snap:
        snap["quoteSource"] = source
    return snap

_NASDAQ_DAYS = {"1mo": 31, "3mo": 92, "6mo": 183, "1y": 366, "2y": 731, "5y": 1827, "max": 3653}

def fetch_nasdaq_history(ticker, period="1y"):
    """Daily OHLCV for a US stock from nasdaq.com's own history API - the US
    backup when Yahoo throttles BOTH yfinance and its v8 chart endpoint (seen
    Nov 2026: SEIC and MEDP failed with 'No data' while Nasdaq answered).
    Up to 10 years ('max' = 10y). Empty frame on failure."""
    days = _NASDAQ_DAYS.get(str(period), 366)
    end = date.today()
    sym = str(ticker).upper().strip().replace("-", ".")     # Nasdaq spells BRK.B
    raw = _http_get(f"https://api.nasdaq.com/api/quote/{sym}/historical?assetclass=stocks"
                    f"&fromdate={end - timedelta(days=days)}&todate={end}&limit=9999",
                    timeout=20, referer="https://www.nasdaq.com/", accept="application/json")
    try:
        rows = ((json.loads(raw).get("data") or {}).get("tradesTable") or {}).get("rows") or []
    except Exception:
        return pd.DataFrame()
    num = lambda v: _safe_num(str(v or "").replace("$", ""))
    recs = [(pd.to_datetime(r.get("date"), format="%m/%d/%Y", errors="coerce"),
             num(r.get("open")), num(r.get("high")), num(r.get("low")), num(r.get("close")),
             num(r.get("volume")) or 0.0) for r in rows if isinstance(r, dict)]
    df = pd.DataFrame([x for x in recs if x[0] is not pd.NaT and x[4] is not None],
                      columns=["Date", "Open", "High", "Low", "Close", "Volume"])
    return df.set_index("Date").sort_index() if len(df) else pd.DataFrame()

def fetch_price_history(ticker, period="1y", cross=None):
    """Price-history orchestrator with authentic fallbacks:
      1. yfinance (normal path; BSE scrips under Yahoo's scrip-ID symbol),
      2. Yahoo's open v8 chart endpoint (when the yfinance library trips),
      2b. US: nasdaq.com's own daily history (Yahoo throttled both of those),
      3. the OFFICIAL nseindia.com daily history (full OHLCV) for an NSE
         symbol or a BSE scrip's NSE twin - Yahoo has no history for about
         half of the SME listings,
      4. the OFFICIAL bseindia.com reach graph (closes + volume) for BSE
         scrips (or an NSE stock's BSE twin).
    Yahoo answers some Indian symbols with a ONE-bar stub (today's quote, no
    history); for Indian tickers that counts as "no data" and the official
    sources are tried, the longest frame winning.
    Returns a possibly-empty frame; callers raise on empty like before."""
    t = str(ticker).upper().strip()
    india = t.endswith((".NS", ".BO"))
    def usable(df):
        return df is not None and len(df) >= (2 if india else 1)
    best = None
    def keep(df):
        nonlocal best
        if df is not None and not df.empty and (best is None or len(df) > len(best)):
            best = df
        return usable(best)
    # Yahoo's own symbol first (BSE scrip ID), then the plain ticker
    for ysym in yahoo_candidates(t):
        try:
            df = yf.Ticker(ysym).history(period=period)
        except Exception:
            df = None
        if keep(df):
            return best
    try:
        if keep(fetch_yahoo_chart_history(t, period)):
            return best
    except Exception:
        pass
    if not india:
        try:
            if keep(fetch_nasdaq_history(t, period)):
                return best
        except Exception:
            pass
    if india:
        cross = cross or {}
        if t.endswith(".NS"):
            nse_sym, code = t[:-3], (cross.get("nse_to_bse") or {}).get(t[:-3])
        else:
            code, nse_sym = t[:-3], (cross.get("bse_to_nse") or {}).get(t[:-3])
        if nse_sym:
            try:
                if keep(fetch_nse_history(nse_sym, period)):
                    return best
            except Exception:
                pass
        if code:
            try:
                keep(fetch_bse_history(code, period))
            except Exception:
                pass
    return best if best is not None else pd.DataFrame()

def enrich_indian_info(ticker, info, cross=None):
    """OFFICIAL-FIRST fundamentals + live price for a single Indian stock.
      1. nseindia.com + bseindia.com (cross-listed twins via ISIN) OVERRIDE
         Yahoo - yf's .info for BSE scrips is a hollow shell whose price/PE
         keys sit there with value None.
      2. screener.in fills the deep metrics exchanges don't publish (ROE,
         margins, growth, PEG) - only keys still missing - and supplies the
         consolidated P/E.
      3. ONE P/E per company (unify_indian_pe): consolidated first, the other
         sources' figures kept as references.
      4. the official live quote ALWAYS wins for price fields (bseindia.com
         LTP beats Yahoo's stale or None regularMarketPrice).
    The three sites are independent, so they are fetched side by side - one
    after another they took ~20 s per stock."""
    t = str(ticker).upper().strip()
    out = {k: v for k, v in (info or {}).items()
           if v not in (None, "", "N/A")}        # None placeholders are ABSENT data
    if not t.endswith((".NS", ".BO")):
        return out
    cross = cross or {}
    if _safe_num(out.get("trailingPE")) is not None:
        out["peYahoo"] = out["trailingPE"]       # the base info is Yahoo's
    # screener.in: NSE symbol, or the BSE scrip code for BSE-only companies
    sym = t[:-3] if t.endswith(".NS") else \
        ((cross.get("bse_to_nse") or {}).get(t[:-3]) or t[:-3])
    got = run_parallel({"official": lambda: fetch_india_official_info(t, cross),
                        "screener": lambda: fetch_screener_fundamentals(sym),
                        "snapshot": lambda: fetch_live_price_snapshot(t, cross)})
    for k, v in (got.get("official") or {}).items():       # the authentic exchange WINS
        if v not in (None, "", "N/A"):
            out[k] = v
    for k, v in (got.get("screener") or {}).items():
        if v not in (None, "", "N/A") and out.get(k) in (None, "", "N/A"):
            out[k] = v
    unify_indian_pe(out)
    for k, v in (got.get("snapshot") or {}).items():       # official LTP - always wins
        if v is not None:
            out[k] = v
    return out

def fetch_watchlist_quotes(tickers, cross=None):
    """Live (price, change %) per ticker for a watchlist: ONE Yahoo v7 bulk
    request covers the US rows, Indian rows (and any US row the bulk call
    missed) read fetch_live_price_snapshot - nseindia.com / bseindia.com
    first. Tickers with no price are left out."""
    quotes = {}
    us = [t for t in tickers if not t.endswith((".NS", ".BO"))]
    if us:
        try:
            for t, inf in (fetch_yahoo_quotes_batch(us) or {}).items():
                p = _safe_num(inf.get("currentPrice"))
                if p is not None:
                    quotes[t] = (p, _safe_num(inf.get("regularMarketChangePercent")))
        except Exception:
            pass
    for t in tickers:
        if t in quotes:
            continue
        try:
            snap = fetch_live_price_snapshot(t, cross)
        except Exception:
            snap = {}
        p = _safe_num((snap or {}).get("regularMarketPrice"))
        if p is not None:
            quotes[t] = (p, _safe_num((snap or {}).get("regularMarketChangePercent")))
    return quotes
