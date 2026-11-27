"""Loading and scoring one stock without any window - shared by the desktop
app (Overview / Score / AI Summary tabs, PDFs) and the web API."""
from __future__ import annotations
from datetime import datetime
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
import pandas as pd
import yfinance as yf
from stock_analyzer.analysis.indicators import TechnicalIndicators
from stock_analyzer.analysis.scoring import (
    BetaScore, FundamentalAnalysis, MomentumScore, NewsScore, OwnershipScore, RiskScore, TechnicalScore,
    blend_overall)
from stock_analyzer.config import (
    CACHE_DIR, RATING_NEUTRAL, RATING_POSITIVE, RATING_STRONG, SCORE_WINDOW_DAYS)
from stock_analyzer.logsetup import log
from stock_analyzer.sources.calendars import nse_holidays
from stock_analyzer.sources.news import NewsFetcher
from stock_analyzer.sources.prices import enrich_indian_info, fetch_price_history
from stock_analyzer.sources.symbols import yahoo_symbol
from stock_analyzer.sources.yahoo import fetch_us_deep_fundamentals
from stock_analyzer.utils import (
    _clean_price_frame, _fmt_asof, _fmt_market_cap, _fmt_money, _safe_num, _yf_info_normalized,
    build_overview_price_cards, currency_symbol, format_number, retry_call)

_BENCH_CACHE = {}

def fetch_benchmark(ticker):
    """Closes of the stock's own exchange index (relative strength + beta),
    cached for 1h. Network; None when unavailable."""
    key = BetaScore.bench_key(ticker)
    hit = _BENCH_CACHE.get(key)
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    try:
        bdf = _clean_price_frame(fetch_price_history(BetaScore.BENCH_SYMBOL[key], "1y"))
        if bdf is not None and len(bdf) > 60:
            _BENCH_CACHE[key] = (time.time(), bdf["Close"])
            return bdf["Close"]
    except Exception:
        pass
    return None

def fetch_score_window(ticker, data, cross=None):
    """The bars the single-stock scores use - the same >= 1y of daily bars
    the Daily Top 20 scores on; a 1mo-6mo chart view fetches the 1y window
    separately. Network."""
    try:
        span = (data.index[-1] - data.index[0]).days if len(data) > 1 else 0
    except Exception:
        span = 0
    if span < 300:
        try:
            d1 = _clean_price_frame(fetch_price_history(ticker, "1y", cross or {}))
            if d1 is not None and len(d1) > len(data):
                return d1
        except Exception:
            pass
    return data

def load_stock(ticker, period, cross=None, name=""):
    """Everything one stock's screens show: {data, info, news, bench,
    score_data, meta}. Price history, fundamentals, news and the benchmark
    come from different servers and are fetched side by side (one after
    another an Indian stock took ~20 s). Raises when there is no price
    history - there is nothing to show then."""
    india = ticker.endswith((".NS", ".BO"))
    cross = cross or {}
    def job_history():
        # yfinance first, then Yahoo's open v8 chart API, then the OFFICIAL
        # nseindia.com / bseindia.com histories (Yahoo has no history for
        # many BSE scrips and SME listings).
        def getit():
            data = _clean_price_frame(fetch_price_history(ticker, period, cross))
            if data.empty:
                raise ValueError("No data")
            return data
        return retry_call(getit, tries=3)
    def job_info():
        try:
            info = _yf_info_normalized(yf.Ticker(yahoo_symbol(ticker)).info)
        except Exception:
            info = {}
        if india:
            # OFFICIAL-FIRST stack for Indian stocks: nseindia.com +
            # bseindia.com override Yahoo's hollow .info, screener.in fills
            # deep metrics and the consolidated P/E, and the official live
            # quote always wins for price.
            return enrich_indian_info(ticker, info, cross)
        if not info.get("returnOnEquity"):
            # yf .info is crumb-blocked on many connections - pull the SAME
            # quoteSummary modules with the app's own cookie+crumb session
            # (timeseries fills any gaps).
            try:
                deep = fetch_us_deep_fundamentals(ticker)
            except Exception:
                deep = {}
            for k, v in (deep or {}).items():
                if v is not None and k not in info:
                    info[k] = v
        return info
    def job_holidays():
        if india:
            nse_holidays(fetch=True)   # Forecast calendar; cached for a week
    with ThreadPoolExecutor(max_workers=5) as ex:
        f_hist = ex.submit(job_history)
        f_info = ex.submit(job_info)
        f_news = ex.submit(NewsFetcher.get_news, ticker, name)
        f_bench = ex.submit(fetch_benchmark, ticker)
        f_hol = ex.submit(job_holidays)
        data = f_hist.result()          # no prices = nothing to show: raises
        def soft(fut, default):
            try:
                r = fut.result()
                return default if r is None else r
            except Exception as e:
                log.debug(f"fetch part failed for {ticker}: {e}")
                return default
        info, news, bench = soft(f_info, {}), soft(f_news, []), soft(f_bench, None)
        soft(f_hol, None)
    score_data = fetch_score_window(ticker, data, cross)
    # no 52-week range from the quote source (Yahoo's .info is often
    # crumb-blocked): take it from the year of daily bars already in hand
    year = score_data[score_data.index >= score_data.index[-1] - pd.Timedelta(days=365)]
    for key, col, pick in (("fiftyTwoWeekHigh", "High", max), ("fiftyTwoWeekLow", "Low", min)):
        if info.get(key) is None and col in year and year[col].notna().any():
            info[key] = float(pick(year[col].dropna()))
    meta = {"mode": "live", "fetched_at": time.time(),
            "price_src": info.get("quoteSource") or "Yahoo Finance",
            "price_asof": info.get("quoteAsOf") or info.get("regularMarketTime"),
            "fund_src": info.get("fundamentalsSource") or "Yahoo Finance",
            "last_bar": data.index[-1]}
    return {"data": data, "info": info, "news": news, "bench": bench,
            "score_data": score_data, "meta": meta}

def load_sector_stats():
    """Sector medians saved by the latest Top-20 scan when under 7 days old;
    None before any scan has run."""
    try:
        p = os.path.join(CACHE_DIR, "sector_peer_stats.json")
        if os.path.exists(p) and time.time() - os.path.getmtime(p) < 7 * 86400:
            with open(p) as f:
                return (json.load(f) or {}).get("stats") or None
    except Exception:
        pass
    return None

def rating_for(combined):
    """(rating, print colour) for an overall score on the app-wide scale.
    Neutral wording on purpose: these describe the MODEL SCORE, not an
    instruction to buy or sell (in India, buy/sell calls are regulated
    research-analyst activity)."""
    if combined >= RATING_STRONG:
        return "STRONG", "#00cc00"
    if combined >= RATING_POSITIVE:
        return "POSITIVE", "#66ff33"
    if combined >= RATING_NEUTRAL:
        return "NEUTRAL", "#ffcc00"
    return "WEAK", "#ff3333"

def single_stock_scores(ticker, info, data, score_data=None, bench=None, db_meta=None,
                        sector_stats=None, news=None):
    """Score one stock with the SAME inputs and blend as the Daily Top 20 -
    last ~1y of bars, own-index benchmark (momentum relative strength +
    Dimson beta), sector-aware fundamentals, the stock's headlines and its
    ownership, blended 30/20/10/10/10/10/10 (analysis.scoring.blend_overall).
    One stock, one score, on every screen."""
    ticker = str(ticker or "")
    info = info or {}
    if score_data is not None and len(score_data):
        data = score_data
    if isinstance(data.index, pd.DatetimeIndex) and len(data) > 1:
        data = data[data.index >= data.index[-1] - pd.Timedelta(days=SCORE_WINDOW_DAYS)]
    family = FundamentalAnalysis.sector_family(info, db_meta or {})
    peers = FundamentalAnalysis.peers_for(sector_stats, ticker, family)
    f = FundamentalAnalysis.get_score(info, peers=peers, family=family)
    t = TechnicalScore.get_score(data, bench)
    m = MomentumScore.get_score(data, bench)
    r = RiskScore.get_score(data, is_india=ticker.endswith((".NS", ".BO")))
    beta, beta_src = BetaScore.select(data["Close"], bench, info.get("beta"))
    b = BetaScore.get_score(beta)
    f_used = f[2] * f[4]
    n = NewsScore.get_score(news)
    o = OwnershipScore.get_score(info, ticker.endswith((".NS", ".BO")))
    overall = blend_overall(f_used, t[2], m[2], r[2], b[2], n[0] if n else None, o[0] if o else None)
    rel = bool(peers) and max(peers.get("n_pe") or 0, peers.get("n_pb") or 0) \
        >= FundamentalAnalysis.PEER_MIN
    return {"f": f, "t": t, "m": m, "r": r, "b": b, "n": n, "o": o, "beta": beta, "beta_src": beta_src,
            "f_used": f_used, "overall": overall, "family": family, "sector_relative": rel,
            "bars": len(data), "window_end": data.index[-1] if len(data) else None,
            "bench_name": (BetaScore.BENCH_NAME.get(BetaScore.bench_key(ticker))
                           if bench is not None else None)}

def technical_summary(data):
    """The Technical tab: {"close": last close, "sma": [(period, value, above)],
    "osc": [(name, value text, reading)], "close_only": bool}. Close-only
    histories (bseindia.com fallback, High = Low = Close) get 'n/a' for the
    range-based indicators instead of confident-looking garbage."""
    close = float(data["Close"].iloc[-1])
    sma = []
    for p in (10, 20, 50, 100, 200):
        if len(data) >= p:
            v = float(TechnicalIndicators.SMA(data, p).iloc[-1])
            sma.append((p, v, close > v))
    rsi = TechnicalIndicators.RSI(data).iloc[-1]
    macd_l, sig_l, _ = TechnicalIndicators.MACD(data)
    osc = [("RSI", f"{rsi:.1f}", "Oversold" if rsi < 30 else "Overbought" if rsi > 70 else "Neutral"),
           ("MACD", f"{macd_l.iloc[-1]:.2f}", "Bullish" if macd_l.iloc[-1] > sig_l.iloc[-1] else "Bearish")]
    close_only = TechnicalIndicators.is_close_only(data)
    if close_only:
        osc += [(nm, "n/a", "needs intraday high/low")
                for nm in ("Stoch %K", "Williams %R", "CCI", "ATR (Volatility)")]
    else:
        k, _ = TechnicalIndicators.Stochastic(data)
        osc += [("Stoch %K", f"{k.iloc[-1]:.1f}", ""),
                ("Williams %R", f"{TechnicalIndicators.Williams_R(data).iloc[-1]:.1f}", ""),
                ("CCI", f"{TechnicalIndicators.CCI(data).iloc[-1]:.1f}", ""),
                ("ATR (Volatility)", f"{TechnicalIndicators.ATR(data).iloc[-1]:.2f}", "")]
    return {"close": close, "sma": sma, "osc": osc, "close_only": close_only}

def pe_basis_note(info):
    """One line naming the source of the P/E being scored and what the other
    sources report ('' when the stock has a single P/E source)."""
    info = info or {}
    src = info.get("peSource")
    if not src or _safe_num(info.get("trailingPE")) is None:
        return ""
    note = f"P/E used: {float(info['trailingPE']):.2f} - {src}"
    refs = info.get("peReferences") or {}
    if refs:
        note += "   |   other sources: " + ",  ".join(
            f"{lab} {float(v):.2f}" for lab, v in refs.items() if _safe_num(v) is not None)
    return note

def freshness_text(meta):
    """One-line data-freshness label for a loaded stock: live vs offline vs
    Top-20 scan data, price source + as-of time, fundamentals source, fetch
    time and the last daily bar ('' when nothing is loaded). Times are this
    machine's local time."""
    meta = meta or {}
    def when(ts):
        if not ts:
            return "unknown time"
        age = time.time() - ts
        ago = (f"{int(age // 60)} min ago" if age < 3600 else
               f"{age / 3600:.0f} h ago" if age < 86400 else f"{age / 86400:.0f} days ago")
        return f"{datetime.fromtimestamp(ts).strftime('%d %b %Y %H:%M')} ({ago})"
    lb = meta.get("last_bar")
    bar = f"last daily bar {pd.Timestamp(lb).strftime('%d %b %Y')}" if lb is not None else ""
    mode = meta.get("mode")
    if mode == "offline":
        return (f"OFFLINE DATA - cached {when(meta.get('cached_at'))} - prices and "
                f"fundamentals may be stale  |  {bar}")
    asof = _fmt_asof(meta.get("price_asof"))
    src = {"yahoo": "Yahoo Finance"}.get(meta.get("price_src"), meta.get("price_src"))
    price = f"Price: {src or 'n/a'}" + (f", as of {asof}" if asof else "")
    if mode == "scan":
        return (f"From the Top 20 scan run {when(meta.get('fetched_at'))}  |  {price}  |  "
                f"Fundamentals: {meta.get('fund_src') or 'n/a'}  |  {bar}")
    if mode == "live":
        return (f"LIVE  |  {price}  |  Fundamentals: {meta.get('fund_src') or 'n/a'}  |  "
                f"fetched {when(meta.get('fetched_at'))}  |  {bar}")
    return ""

def overview_cards(data, info, ticker):
    """The Overview header cards [(label, text)] in display order, plus the
    change value (its sign colours the Change card). Live quote fields
    (nseindia.com / bseindia.com / Yahoo) win over the price history."""
    info = info or {}
    sym = currency_symbol(ticker)
    pc = build_overview_price_cards(data, info, sym)
    h52, l52 = info.get("fiftyTwoWeekHigh"), info.get("fiftyTwoWeekLow")
    return [("Current Price", pc["price"]), ("Change", pc["change"]),
            ("Day High", pc["dayHigh"]), ("Day Low", pc["dayLow"]), ("Volume", pc["volume"]),
            ("52W High", _fmt_money(h52, sym) if _safe_num(h52) is not None else "N/A"),
            ("52W Low", _fmt_money(l52, sym) if _safe_num(l52) is not None else "N/A"),
            ("Market Cap", _fmt_market_cap(info.get("marketCap"), True) if sym == "Rs"
             else format_number(info.get("marketCap"), sym))], pc["change_val"]
