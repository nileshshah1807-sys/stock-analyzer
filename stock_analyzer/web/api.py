"""Web API: the desktop app's data, scores and reports as JSON / PDF for the
Vercel website (public, no sign-in). Every GET is cacheable at Vercel's CDN
(Cache-Control s-maxage), so many visitors share one upstream fetch."""
from __future__ import annotations
import os
import tempfile

# Only /tmp is writable on Vercel: point the app's cache, matplotlib and
# yfinance there BEFORE anything reads them (config computes CACHE_DIR on import).
os.environ.setdefault("STOCK_ANALYZER_CACHE", os.path.join(tempfile.gettempdir(), "stock_analyzer_cache"))
os.environ.setdefault("MPLCONFIGDIR", os.path.join(tempfile.gettempdir(), "matplotlib"))

import io
import json
import shutil
import threading
import time
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import yfinance as yf
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

from stock_analyzer.ai import AISummarizer, chat_answer
from stock_analyzer.analysis.backtest import verdict
from stock_analyzer.analysis.forecast import monte_carlo_forecast
from stock_analyzer.analysis.indicators import TechnicalIndicators
from stock_analyzer.analysis.scoring import FundamentalAnalysis
from stock_analyzer.config import APP_NAME, APP_VERSION_NUM, CACHE_DIR, RATING_POSITIVE
from stock_analyzer.pipeline import (
    freshness_text, load_sector_stats, load_stock, overview_cards, pe_basis_note, rating_for,
    single_stock_scores, technical_summary)
from stock_analyzer.scan_store import _plain, load_backtest, load_last_scan
from stock_analyzer.sources.exchanges import build_isin_cross_map, load_symbol_master_cache
from stock_analyzer.sources.market import MarketClock, MarketScanner, home_universe
from stock_analyzer.sources.orders import fetch_business_orders
from stock_analyzer.sources.prices import fetch_price_history, fetch_watchlist_quotes
from stock_analyzer.sources.sec import set_sec_contact
from stock_analyzer.sources.shareholding import (
    fetch_shareholding_india, fetch_shareholding_us, fetch_us_holder_history, us_one_year)
from stock_analyzer.utils import (
    _clean_price_frame, currency_symbol, format_metric, rank_ticker_matches, sanitize_ticker)

DATA_DIR = Path(__file__).resolve().parents[2] / "web_data"   # written nightly by scripts/nightly.py
PERIODS = ("1mo", "3mo", "6mo", "1y", "2y", "5y", "max")

def _seed_cache():
    """Copy the bundled nightly data into the writable cache (a fresh
    serverless instance starts with an empty /tmp)."""
    if os.path.abspath(CACHE_DIR) != os.path.abspath(os.environ["STOCK_ANALYZER_CACHE"]):
        return   # the app's cache was set up before this module (desktop, tests): never write into it
    os.makedirs(CACHE_DIR, exist_ok=True)
    if DATA_DIR.is_dir() and Path(CACHE_DIR).resolve() != DATA_DIR.resolve():
        for f in DATA_DIR.glob("*.json"):
            dst = Path(CACHE_DIR) / f.name
            if not dst.exists():
                shutil.copy2(f, dst)
    try:
        yf.set_tz_cache_location(os.path.join(CACHE_DIR, "yfinance"))
    except Exception:
        pass

_seed_cache()
set_sec_contact(os.environ.get("SEC_CONTACT", ""))   # SEC asks for a contact; placeholder when unset

app = FastAPI(title=APP_NAME, version=APP_VERSION_NUM, docs_url=None, redoc_url=None)

_lock = threading.Lock()
_state = {}

def _db():
    """ticker -> metadata (name, exchange, market cap...), loaded once."""
    if "db" not in _state:
        try:
            with open(os.path.join(CACHE_DIR, "ticker_db.json"), encoding="utf-8") as f:
                _state["db"] = json.load(f)
        except Exception:
            _state["db"] = {}
    return _state["db"]

def _cross():
    """NSE <-> BSE twin map from the exchange lists, built once."""
    if "cross" not in _state:
        try:
            _state["cross"] = build_isin_cross_map(load_symbol_master_cache()) or {}
        except Exception:
            _state["cross"] = {}
    return _state["cross"]

def _ticker(raw):
    """Validated ticker; a bare Indian name or BSE code resolves to its
    listing the way the desktop search box does. 400 on anything else."""
    t = str(raw or "").strip().upper()
    db = _db()
    if t and "." not in t and t not in db:
        for cand in (f"{t}.NS", f"{t}.BO"):
            if cand in db:
                t = cand
                break
    try:
        return sanitize_ticker(t)
    except ValueError:
        raise HTTPException(400, f"Not a valid ticker: {raw!r}")

def _clean(o):
    """JSON-safe copy: numpy / pandas values to plain numbers, NaN to null,
    dates to ISO text."""
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [_clean(v) for v in o]
    if isinstance(o, (pd.Timestamp, datetime, date)):
        return o.isoformat()
    return _plain(o)

def _ok(obj, max_age):
    """JSON response the CDN may cache for max_age seconds (and serve stale
    for a while longer while it refreshes in the background). The ages are
    long on purpose: every request that reaches the function counts against
    Vercel's free plan (the account was paused in Nov 2026), and a CDN hit
    does not run it."""
    return JSONResponse(_clean(obj), headers={
        "Cache-Control": f"public, max-age=60, s-maxage={max_age}, stale-while-revalidate={max_age * 5}"})

_STOCKS = {}

def _load(ticker, period):
    """pipeline.load_stock with a 5-minute in-memory cache: the Overview,
    Chat, Forecast and PDF of one stock reuse one fetch on a warm instance."""
    key = (ticker, period)
    hit = _STOCKS.get(key)
    if hit and time.time() - hit[0] < 300:
        return hit[1]
    name = (_db().get(ticker) or {}).get("name") or ""
    try:
        r = load_stock(ticker, period, _cross(), name)
    except Exception as e:
        raise HTTPException(404, f"No price history for {ticker} ({e})")
    with _lock:
        if len(_STOCKS) > 40:
            _STOCKS.pop(min(_STOCKS, key=lambda k: _STOCKS[k][0]))
        _STOCKS[key] = (time.time(), r)
    return r

def _scores(ticker, r):
    return single_stock_scores(ticker, r["info"], r["data"], r["score_data"], r["bench"],
                               _db().get(ticker), load_sector_stats(), r["news"])

def _round(series, nd=4):
    return [None if v != v else round(float(v), nd) for v in series]

def _chart(data):
    """Price bars + the indicator series the Charts tab draws."""
    ti = TechnicalIndicators
    up, mid, lo = ti.BollingerBands(data)
    macd, sig, hist = ti.MACD(data)
    out = {"t": [d.strftime("%Y-%m-%d") for d in data.index]}
    for col, key in (("Open", "o"), ("High", "h"), ("Low", "l"), ("Close", "c"), ("Volume", "v")):
        out[key] = _round(data[col], 0 if col == "Volume" else 4) if col in data else []
    out.update(sma20=_round(ti.SMA(data, 20)), sma50=_round(ti.SMA(data, 50)), sma200=_round(ti.SMA(data, 200)),
               bb_up=_round(up), bb_mid=_round(mid), bb_lo=_round(lo), rsi=_round(ti.RSI(data), 2),
               macd=_round(macd), macd_signal=_round(sig), macd_hist=_round(hist))
    return out

# ---------------------------------------------------------------- endpoints
@app.get("/api/health")
def health():
    return {"ok": True, "version": APP_VERSION_NUM, "tickers": len(_db())}

@app.get("/api/search")
def search(q: str = Query("", max_length=40)):
    rows = [{"ticker": t, "name": (m or {}).get("name", ""), "exchange": (m or {}).get("exchange", ""),
             "region": (m or {}).get("region", "US"), "group": (m or {}).get("group", ""),
             "series": (m or {}).get("series", "")}
            for t, m in rank_ticker_matches(_db(), q, limit=15)]
    return _ok(rows, 86400)

@app.get("/api/stock/{ticker}")
def stock(ticker: str, period: str = "1y"):
    if period not in PERIODS:
        raise HTTPException(400, f"period must be one of {', '.join(PERIODS)}")
    t = _ticker(ticker)
    r = _load(t, period)
    data, info = r["data"], r["info"]
    sc = _scores(t, r)
    cards, change_val = overview_cards(data, info, t)
    part = lambda x: {"pct": x[2], "details": x[3]}
    return _ok({
        "ticker": t, "currency": currency_symbol(t),
        "name": info.get("longName") or info.get("shortName") or (_db().get(t) or {}).get("name") or t,
        "sector": info.get("sector"), "industry": info.get("industry"), "country": info.get("country"),
        "summary": info.get("longBusinessSummary"),
        "meta": r["meta"], "freshness_utc": freshness_text(r["meta"]),
        "cards": cards, "change_val": change_val,
        "chart": _chart(data),
        "fundamentals": [{"category": cat, "rows": [[k, format_metric(k, v)] for k, v in rows.items()]}
                         for cat, rows in FundamentalAnalysis.analyze(info).items()],
        "pe_note": pe_basis_note(info),
        "technical": technical_summary(data),
        "scores": {"fund": {"pct": sc["f_used"], "coverage": sc["f"][4], "details": sc["f"][3]},
                   "tech": part(sc["t"]), "mom": part(sc["m"]), "risk": part(sc["r"]), "beta": part(sc["b"]),
                   "news": {"pct": sc["n"][0], "details": sc["n"][1]} if sc["n"] else None,
                   "own": {"pct": sc["o"][0], "details": sc["o"][1]} if sc["o"] else None,
                   "overall": sc["overall"], "rating": rating_for(sc["overall"])[0],
                   "family": FundamentalAnalysis.FAMILY_NAMES.get(sc["family"], "General"),
                   "sector_relative": sc["sector_relative"], "bars": sc["bars"],
                   "window_end": sc["window_end"], "bench_name": sc["bench_name"],
                   "beta_value": sc["beta"], "beta_src": sc["beta_src"]},
        "news": [{k: n.get(k, "") for k in ("title", "link", "publisher", "source", "published")}
                 for n in r["news"]],
    }, 900)

@app.get("/api/history/{ticker}")
def history(ticker: str, period: str = "1y"):
    """Closing prices only - the Charts tab's 'compare with' lines."""
    if period not in PERIODS:
        raise HTTPException(400, "bad period")
    t = _ticker(ticker)
    df = _clean_price_frame(fetch_price_history(t, period, _cross()))
    if df is None or df.empty:
        raise HTTPException(404, f"No price history for {t}")
    return _ok({"ticker": t, "t": [d.strftime("%Y-%m-%d") for d in df.index], "c": _round(df["Close"])}, 3600)

@app.get("/api/forecast/{ticker}")
def forecast(ticker: str, days: int = 30, trend: bool = False):
    if days not in (7, 14, 30, 60):
        raise HTTPException(400, "days must be 7, 14, 30 or 60")
    t = _ticker(ticker)
    r = _load(t, "1y")
    frame = r["score_data"] if r["score_data"] is not None and len(r["score_data"]) > len(r["data"]) else r["data"]
    if len(frame) < 30:
        raise HTTPException(422, "Need at least 30 days of data to forecast.")
    f = monte_carlo_forecast(frame, days=days, paths=2000, drift_mode="trend" if trend else "neutral",
                             market="IN" if t.endswith((".NS", ".BO")) else "US")
    hist = frame["Close"].dropna().tail(120)
    return _ok({"ticker": t, "currency": currency_symbol(t), "days": days,
                "history": {"t": [d.strftime("%Y-%m-%d") for d in hist.index], "c": _round(hist)},
                "dates": [pd.Timestamp(d).strftime("%Y-%m-%d") for d in f["dates"]],
                **{k: _round(f[k]) for k in ("median", "lower_68", "upper_68", "lower_95", "upper_95")},
                "last_price": f["last_price"], "volatility": f["volatility"]}, 3600)

class AIRequest(BaseModel):
    """A visitor's AI request. The key is the visitor's own, sent from their
    browser for this one request; it is never stored, logged or returned."""
    ticker: str = Field(max_length=20)
    period: str = "1y"
    provider: str = "local"
    key: str = Field("", max_length=300)
    model: str = Field("", max_length=80)
    question: str = Field("", max_length=500)

def _settings(req):
    prov = req.provider if req.provider in ("openai", "gemini") else "local"
    s = {"ai_provider": prov}
    if prov != "local":
        s[f"{prov}_key"] = req.key.strip()
        if req.model.strip():
            s[f"{prov}_model"] = req.model.strip()
    return s

@app.post("/api/ai-summary")
def ai_summary(req: AIRequest):
    t = _ticker(req.ticker)
    r = _load(t, req.period if req.period in PERIODS else "1y")
    pct = overview_cards(r["data"], r["info"], t)[1]
    text = AISummarizer.summarize(t, r["news"], pct, _settings(req))
    return JSONResponse({"text": text}, headers={"Cache-Control": "no-store"})

@app.post("/api/chat")
def chat(req: AIRequest):
    if not req.question.strip():
        raise HTTPException(400, "Ask a question first.")
    t = _ticker(req.ticker)
    r = _load(t, req.period if req.period in PERIODS else "1y")
    try:
        sc = _scores(t, r)
    except Exception:
        sc = None
    answer = chat_answer(req.question.strip(), t, r["info"], r["data"], r["news"], _settings(req), sc)
    return JSONResponse({"answer": answer}, headers={"Cache-Control": "no-store"})

@app.get("/api/shareholding/{ticker}")
def shareholding(ticker: str):
    t = _ticker(ticker)
    data = fetch_shareholding_india(t, _cross()) if t.endswith((".NS", ".BO")) else fetch_shareholding_us(t)
    # an empty answer is a failed source: the CDN must not serve it to everyone for hours
    return _ok({"kind": "IN" if t.endswith((".NS", ".BO")) else "US", "data": data}, 43200 if data else 300)

@app.get("/api/shareholding/{ticker}/history")
def shareholding_history(ticker: str):
    """US only: 13F (institutions) + N-PORT (funds) history and 1Y changes.
    Slow on first call (~20-50 s), then cached for 12 h."""
    t = _ticker(ticker)
    if t.endswith((".NS", ".BO")):
        raise HTTPException(400, "Holder history is for US stocks")
    ow = fetch_shareholding_us(t)
    hist = fetch_us_holder_history(t, ow) if ow else {"h13f": {}, "hfund": {}}
    full = (hist["h13f"] or {}).get("holders") and hist["hfund"]   # else a source failed: retry soon
    return _ok(dict(hist, one_year=us_one_year(dict(ow or {}, **hist))), 86400 if full else 600)

@app.get("/api/orders/{ticker}")
def orders(ticker: str):
    t = _ticker(ticker)
    bo = fetch_business_orders(t, _cross(), meta=_db().get(t))
    return _ok(bo, 43200 if bo else 600)

def _clock(st):
    return {"is_open": st["is_open"], "holiday": bool(st.get("holiday")), "event": st["event_name"],
            "seconds": st["delta"].total_seconds(), "local": st["now"].strftime("%H:%M")}

@app.get("/api/home")
def home():
    us_list, in_list, us_label, in_label = home_universe(load_symbol_master_cache())
    def movers(rows):
        g, l, v, tv = MarketScanner.get_movers(rows)
        return {"gainers": g[:8], "losers": l[:8], "volume": v[:8], "turnover": tv[:8]}
    return _ok({"ts": time.time(), "indices": MarketScanner.get_indices(),
                "clocks": {"NYSE": _clock(MarketClock.get_nyse_status()), "NSE": _clock(MarketClock.get_nse_status())},
                "us": movers(MarketScanner.scan_market(us_list, "US")), "us_label": us_label,
                "in": movers(MarketScanner.scan_market(in_list, "India")), "in_label": in_label}, 1800)

@app.get("/api/quotes")
def quotes(symbols: str = Query("", max_length=1000)):
    tickers = list(dict.fromkeys(_ticker(s) for s in symbols.split(",") if s.strip()))
    if len(tickers) > 50:
        raise HTTPException(400, "At most 50 symbols")
    q = fetch_watchlist_quotes(tickers, _cross()) if tickers else {}
    return _ok({t: {"price": p, "pct": pc} for t, (p, pc) in q.items()}, 300)

@app.get("/api/top20")
def top20():
    snap = load_last_scan(max_age=30 * 86400) or {}
    return _ok({"scan": snap, "positive_min": RATING_POSITIVE}, 21600)

@app.get("/api/backtest")
def backtest():
    res = load_backtest() or {}
    hz = {int(k): v for k, v in ((res.get("replay") or {}).get("horizons") or {}).items()}   # JSON keys are text
    return _ok(dict(res, verdicts={h: verdict({"horizons": hz}, h) for h in sorted(hz)}), 21600)

# ---------------------------------------------------------------- PDFs
class _Var:
    def __init__(self, v):
        self.v = v
    def get(self):
        return self.v

def _report():
    """The desktop PDF generators without a window (same pattern as the
    tests' ReportHarness): the state they read, nothing else. Imported on
    first use: matplotlib is ~1/5 of every cold start, and most visits never
    ask for a PDF (Vercel's free plan counts that start-up time)."""
    from stock_analyzer.reports import ReportsMixin
    class _Report(ReportsMixin):
        def __init__(self):
            self.settings = {"ai_provider": "local"}
            self.current_news, self.scored_stocks = [], []
        def _rating_for(self, combined, ui=False):
            return rating_for(combined)
        def _single_stock_scores(self):
            return _scores(self.current_ticker, self._r)
        def _freshness_text(self):
            return freshness_text(self.current_meta) + "  (server time, UTC)", None
    return _Report()

def _pdf(fill, make, filename):
    rep = _report()
    fill(rep)
    buf = io.BytesIO()
    make(rep, buf)
    return Response(buf.getvalue(), media_type="application/pdf", headers={
        "Content-Disposition": f'inline; filename="{filename}"',
        "Cache-Control": "public, s-maxage=21600, stale-while-revalidate=86400"})

@app.get("/api/report/{ticker}.pdf")
def report(ticker: str, period: str = "1y"):
    if period not in PERIODS:
        raise HTTPException(400, "bad period")
    t = _ticker(ticker)
    r = _load(t, period)
    def fill(rep):
        rep._r = r
        rep.current_ticker, rep.current_data, rep.current_info = t, r["data"], r["info"]
        rep.current_news, rep.current_meta, rep.period_var = r["news"], r["meta"], _Var(period)
    return _pdf(fill, lambda rep, buf: rep._generate_colorful_pdf(buf), f"{t}_report.pdf")

@app.get("/api/top20.pdf")
def top20_pdf():
    snap = load_last_scan(max_age=30 * 86400)
    if not snap:
        raise HTTPException(404, "No Top 20 scan yet")
    def fill(rep):
        rep.scored_stocks = list(snap["rows"])
        rep._top20_total_scored = snap.get("total_scored") or len(rep.scored_stocks)
        rep._buy_pool_size = snap.get("buy_pool") or len(rep.scored_stocks)
        rep._top20_hidden = snap.get("hidden") or 0
        rep._top20_fund_off, rep._top20_fund_partial = bool(snap.get("fund_off")), bool(snap.get("fund_partial"))
    label = {"us": "US", "in": "INDIA"}.get(snap.get("market"), "ALL")
    return _pdf(fill, lambda rep, buf: rep._generate_top20_pdf(buf, label), "top20_report.pdf")
