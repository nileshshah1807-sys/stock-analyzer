"""Yahoo Finance: cookie+crumb session, bulk quotes, quoteSummary, timeseries, v8 chart, index chips."""
from __future__ import annotations
import json
import pandas as pd
import random
import threading
import time
import urllib.request
import urllib.parse
import yfinance as yf
from stock_analyzer import browser_http
from stock_analyzer.config import MARKET_INDICES, USER_AGENTS
from stock_analyzer.logsetup import log
from stock_analyzer.sources.symbols import yahoo_symbol
from stock_analyzer.utils import _http_get, _safe_num, multiyear_extras, retry_call

_yf_quote_session = {"opener": None, "crumb": None, "ts": 0.0, "ua": None}

_yf_quote_lock = threading.Lock()

def _yahoo_quote_session(force=False):
    """Cookie+crumb session for query1.finance.yahoo.com. Yahoo has locked the
    v7 quote endpoint behind its crumb+pair-cookie handshake (the v8 chart
    API yfinance uses for prices is still open); refresh every 30 min."""
    with _yf_quote_lock:
        if not force and _yf_quote_session["crumb"] and \
                time.time() - _yf_quote_session["ts"] < 1800:
            return _yf_quote_session["opener"], _yf_quote_session["crumb"]
        if not force and time.time() - _yf_quote_session.get("failed", 0.0) < 600:
            return None, None   # a failed handshake costs ~15 s: not again on every call
        import http.cookiejar
        # getcrumb can 429 even on a healthy connection - retry the whole
        # handshake with backoff, rotating UA and the cookie host. One failed
        # try must not silently zero the entire fundamentals layer.
        for hs in range(4):
            ua = USER_AGENTS[hs % len(USER_AGENTS)]
            try:
                if hs < 3 and browser_http.available():
                    # Yahoo refuses urllib's TLS handshake from cloud IPs (the nightly job):
                    # only one Chrome-TLS try left a single refusal to zero the bulk seed
                    opener = browser_http.BrowserOpener()
                else:
                    opener = urllib.request.build_opener(
                        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
                    opener.addheaders = [("User-Agent", ua)]
                cookie_hosts = ("https://fc.yahoo.com", "https://guce.yahoo.com",
                                "https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com")
                for host in (cookie_hosts[hs % len(cookie_hosts)],
                             cookie_hosts[(hs + 2) % len(cookie_hosts)]):
                    try:
                        opener.open(host, timeout=10).read()
                    except Exception:
                        pass  # these hosts 404; the cookies are what we need
                req = urllib.request.Request(
                    f"https://query{1 + hs % 2}.finance.yahoo.com/v1/test/getcrumb",
                    headers={"User-Agent": ua})
                crumb = opener.open(req, timeout=10).read().decode("utf-8", "ignore").strip()
            except Exception as e:
                log.info(f"Yahoo crumb handshake failed (try {hs+1}): {e}")   # info: the nightly log must show why
                # a 429 is a rate limit: retrying within seconds never outlasts it
                wait = 10.0 * (hs + 1) if getattr(e, "code", None) == 429 else 1.0 + hs * 1.5
                time.sleep(wait + random.uniform(0, 0.5))
                continue
            if not crumb or "{" in crumb or len(crumb) > 30:
                time.sleep(0.8 + random.uniform(0, 0.4))
                continue
            # the UA is remembered: Yahoo binds cookies to the issuing UA, and
            # a mismatched UA on later requests is what made the bulk seed die
            _yf_quote_session.update(opener=opener, crumb=crumb, ts=time.time(), ua=ua)
            return opener, crumb
        _yf_quote_session["failed"] = time.time()
        log.warning("Yahoo quote session unavailable - bulk fundamentals seed skipped")
        return None, None

def fetch_yahoo_quotes_batch(symbols, chunk=80, timeout=15):
    """Cheap bulk fundamentals seed from Yahoo's v7 quote API - one request per
    ~80 tickers instead of one per ticker (survives the per-ticker rate limits
    that kill yf .info at scale). Seeds trailingPE/forwardPE/EPS/marketCap/
    priceToBook/dividendYield/names. Returns {symbol: info}; partial on failure."""
    out = {}
    if not symbols:
        return out
    opener, crumb = _yahoo_quote_session()
    if not crumb:
        return out
    ua = _yf_quote_session.get("ua") or USER_AGENTS[0]  # must match the cookie UA
    delay = 1.0
    hosts = ("https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com")
    # Yahoo lists BSE scrips by scrip ID and NSE SME stocks with a series
    # suffix; ask under Yahoo's symbol, answer under the caller's ticker
    wanted = {}
    for s in symbols:
        wanted.setdefault(yahoo_symbol(s), s)
    ysyms = list(wanted)
    for i in range(0, len(ysyms), chunk):
        part = ysyms[i:i + chunk]
        raw = None
        for attempt in range(4):
            host = hosts[attempt % 2]   # query1 and query2 mirror the API
            url = (host + "/v7/finance/quote?symbols="
                   + urllib.parse.quote(",".join(part), safe="")
                   + "&crumb=" + urllib.parse.quote(crumb, safe=""))
            try:
                req = urllib.request.Request(url, headers={
                    "User-Agent": ua, "Accept": "application/json",
                    "Referer": "https://finance.yahoo.com/"})
                with opener.open(req, timeout=timeout) as resp:
                    raw = resp.read().decode("utf-8", "ignore")
                if "quoteResponse" in raw:
                    break
                raw = None
            except Exception as e:
                raw = None
                code = getattr(e, "code", None)
                if code in (401, 403, 999):
                    # session is poisoned for this host/UA - rebuild it fresh
                    # and keep going (one bad cookie set must not sink the
                    # whole fundamentals layer)
                    opener, crumb = _yahoo_quote_session(force=True)
                    if not crumb:
                        return out
                    ua = _yf_quote_session.get("ua") or ua
                    continue
                time.sleep(delay + random.uniform(0, 0.4))
                delay = min(delay * 2, 8.0)
        if not raw:
            continue
        delay = 1.0
        try:
            rows = (json.loads(raw).get("quoteResponse") or {}).get("result") or []
        except Exception:
            continue
        answered = {str(q.get("symbol") or "").upper() for q in rows if isinstance(q, dict)}
        unanswered = [y for y in part if y not in answered]
        for q in rows:
            if not isinstance(q, dict):
                continue
            sym = str(q.get("symbol") or "").upper()
            if not sym:
                continue
            if sym not in wanted:
                # Yahoo answers some symbols under their canonical name
                # ('INR=X' comes back as 'USDINR=X' on one mirror) - without
                # this the scan's USD/INR lookup missed and fell back to 83.0
                alias = [y for y in unanswered if sym.endswith(y) or y.endswith(sym)]
                if len(alias) == 1:
                    wanted[sym] = wanted[alias[0]]
                    unanswered.remove(alias[0])
            info = {}
            for src, dst in (("trailingPE", "trailingPE"), ("forwardPE", "forwardPE"),
                             ("epsTrailingTwelveMonths", "trailingEps"),
                             ("marketCap", "marketCap"), ("priceToBook", "priceToBook"),
                             ("trailingAnnualDividendYield", "dividendYield"),
                             ("regularMarketPrice", "currentPrice"),
                             ("regularMarketChange", "regularMarketChange"),
                             ("regularMarketChangePercent", "regularMarketChangePercent"),
                             ("regularMarketPreviousClose", "regularMarketPreviousClose"),
                             ("regularMarketOpen", "regularMarketOpen"),
                             ("regularMarketDayHigh", "regularMarketDayHigh"),
                             ("regularMarketDayLow", "regularMarketDayLow"),
                             ("regularMarketVolume", "regularMarketVolume"),
                             ("regularMarketTime", "regularMarketTime"),
                             ("fiftyTwoWeekHigh", "fiftyTwoWeekHigh"),
                             ("fiftyTwoWeekLow", "fiftyTwoWeekLow"),
                             ("averageDailyVolume10Day", "averageDailyVolume10Day"),
                             ("longName", "longName"), ("shortName", "shortName")):
                v = q.get(src)
                if v is not None:
                    info[dst] = v
            if info:
                out[wanted.get(sym, sym)] = info
    return out

# ---------------------------------------------------------------------------
# US DEEP fundamentals without yfinance's .info. Yahoo's 2025-26 "Invalid
# Crumb" storms broke yf .info for months at a stretch, and every US row in
# the Top-20 report then collapsed to the 33% bulk-quote seed (PE/PB/EPS
# only). Two direct Yahoo JSON sources replace it:
#   1. quoteSummary v10 - authenticated with OUR cookie+crumb session (the
#      bulk v7 seed already proves this session works from this PC)
#   2. fundamentals-timeseries - needs NO auth at all; the raw annual/TTM
#      figures compute ROE / margins / growth / D/E / current ratio
# ---------------------------------------------------------------------------
def fetch_yahoo_quote_summary(ticker):
    """US deep fundamentals (ROE, margins, growth, leverage, liquidity, PEG,
    EPS, dividend...) from Yahoo's quoteSummary v10 API - the SAME endpoint
    yfinance's .info reads, queried directly with the app's own cookie+crumb
    session. Returns an .info-shaped dict; {} when unreachable so layered
    callers simply skip it (never raises)."""
    mods = "financialData,defaultKeyStatistics,summaryDetail,price,assetProfile"
    try:
        opener, crumb = _yahoo_quote_session()
    except Exception:
        return {}
    if not crumb:
        return {}
    ua = _yf_quote_session.get("ua") or USER_AGENTS[0]  # must match cookie UA
    hosts = ("https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com")
    sym = urllib.parse.quote(str(ticker), safe="")
    res = None
    for attempt in range(4):
        host = hosts[attempt % 2]       # query1 and query2 mirror the API
        url = (host + "/v10/finance/quoteSummary/" + sym + "?modules=" + mods
               + "&crumb=" + urllib.parse.quote(crumb, safe=""))
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": ua, "Accept": "application/json",
                "Referer": "https://finance.yahoo.com/"})
            with opener.open(req, timeout=15) as resp:
                raw = resp.read().decode("utf-8", "ignore")
            d = json.loads(raw)
            if (d.get("quoteSummary") or {}).get("error"):
                return {}           # ticker unknown to Yahoo - no point retrying
            res = ((d.get("quoteSummary") or {}).get("result") or [None])[0]
            if res is not None:
                break
            return {}
        except Exception as e:
            if getattr(e, "code", None) in (401, 403, 999):
                # session poisoned for this host/UA - rebuild it fresh, retry
                try:
                    opener, crumb = _yahoo_quote_session(force=True)
                except Exception:
                    return {}
                if not crumb:
                    return {}
                ua = _yf_quote_session.get("ua") or ua
                continue
            time.sleep(0.5 + attempt * 0.6 + random.uniform(0, 0.3))
    if not isinstance(res, dict):
        return {}
    fd = res.get("financialData") or {}
    ks = res.get("defaultKeyStatistics") or {}
    sd = res.get("summaryDetail") or {}
    pr = res.get("price") or {}
    ap = res.get("assetProfile") or {}
    def num(node):
        v = (node or {}).get("raw") if isinstance(node, dict) else node
        try:
            f = float(v)
            return f if f == f else None   # NaN guard
        except Exception:
            return None
    info = {}
    for key, node in (("returnOnEquity", fd.get("returnOnEquity")),
                      ("returnOnAssets", fd.get("returnOnAssets")),
                      ("profitMargins", fd.get("profitMargins")),
                      ("operatingMargins", fd.get("operatingMargins")),
                      ("grossMargins", fd.get("grossMargins")),
                      ("revenueGrowth", fd.get("revenueGrowth")),
                      ("earningsGrowth", fd.get("earningsGrowth")),
                      ("debtToEquity", fd.get("debtToEquity")),
                      ("currentRatio", fd.get("currentRatio")),
                      ("quickRatio", fd.get("quickRatio")),
                      ("totalCash", fd.get("totalCash")),
                      ("totalDebt", fd.get("totalDebt")),
                      ("totalRevenue", fd.get("totalRevenue")),
                      ("pegRatio", ks.get("pegRatio")),
                      ("trailingEps", ks.get("trailingEps")),
                      ("forwardEps", ks.get("forwardEps")),
                      ("forwardPE", ks.get("forwardPE")),
                      ("priceToBook", ks.get("priceToBook")),
                      ("payoutRatio", ks.get("payoutRatio")),
                      ("beta", ks.get("beta")),
                      ("heldPercentInstitutions", ks.get("heldPercentInstitutions")),   # Ownership part (US)
                      ("trailingPE", sd.get("trailingPE")),
                      ("dividendYield", sd.get("dividendYield")),
                      ("marketCap", sd.get("marketCap")),
                      ("averageDailyVolume10Day", sd.get("averageDailyVolume10Day"))):
        v = num(node)
        if v is not None:
            info[key] = v
    if "earningsGrowth" not in info:    # quarterly earnings growth stands in
        v = num(ks.get("earningsQuarterlyGrowth"))
        if v is not None:
            info["earningsGrowth"] = v
    if "beta" not in info:
        v = num(sd.get("beta"))
        if v is not None:
            info["beta"] = v
    if "marketCap" not in info:
        v = num(pr.get("marketCap"))
        if v is not None:
            info["marketCap"] = v
    for key, node in (("longName", pr.get("longName")), ("shortName", pr.get("shortName")),
                      ("sector", ap.get("sector")), ("industry", ap.get("industry")),
                      ("country", ap.get("country")),
                      ("longBusinessSummary", ap.get("longBusinessSummary"))):
        if node:
            info[key] = str(node)
    v = num(pr.get("regularMarketPrice"))
    if v is not None:
        info["currentPrice"] = v
    if info:
        info["fundamentalsSource"] = "yahoo quoteSummary"
    return info

def fetch_yahoo_timeseries_metrics(ticker):
    """Unauthenticated gap-filler for US deep fundamentals. Yahoo's
    fundamentals-timeseries API needs NO cookie/crumb, so even with the quote
    session dead the big four (ROE, profit margin, revenue/earnings growth)
    plus D/E and current ratio still get computed from raw annual/trailing
    figures. Returns an .info-shaped dict; {} on failure (never raises)."""
    types = ("trailingNetIncome", "trailingTotalRevenue", "trailingOperatingIncome",
             "annualNetIncome", "annualTotalRevenue",
             "annualStockholdersEquity", "quarterlyStockholdersEquity",
             "annualTotalDebt", "quarterlyTotalDebt",
             "annualCurrentAssets", "annualCurrentLiabilities",
             "annualFreeCashFlow", "annualEBITDA", "annualTotalAssets")
    now = int(time.time())
    url = ("https://query1.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/"
           + urllib.parse.quote(str(ticker), safe="")
           + "?type=" + ",".join(types)
           + f"&period1={now - 6 * 365 * 86400}&period2={now}&merge=false")
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": random.choice(USER_AGENTS), "Accept": "application/json",
            "Referer": "https://finance.yahoo.com/"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            d = json.loads(resp.read().decode("utf-8", "ignore"))
    except Exception:
        return {}
    series = {}
    for entry in ((d.get("timeseries") or {}).get("result") or []):
        tname = ((entry.get("meta") or {}).get("type") or [None])[0]
        if not tname or tname not in entry:
            continue
        vals = []
        for row in entry.get(tname) or []:
            try:
                v = float(row["reportedValue"]["raw"])
                if v == v:
                    vals.append((str(row.get("asOfDate") or ""), v))
            except Exception:
                continue
        vals.sort()                     # oldest -> newest by asOfDate
        series[tname] = [v for _, v in vals]
    def last(key):
        vals = series.get(key)
        return vals[-1] if vals else None
    info = {}
    tni, ttr = last("trailingNetIncome"), last("trailingTotalRevenue")
    eq = last("quarterlyStockholdersEquity")
    if eq is None:
        eq = last("annualStockholdersEquity")
    # negative equity (buybacks: SBUX) makes ROE and D/E meaningless - D/E
    # -292% scored as 'Undervalued'; screener.in's parser has the same rule
    if eq is not None and eq <= 0:
        eq = None
    if tni is not None and eq:
        info["returnOnEquity"] = tni / eq
    if tni is not None and ttr:
        info["profitMargins"] = tni / ttr
    toi = last("trailingOperatingIncome")
    if toi is not None and ttr:
        info["operatingMargins"] = toi / ttr
    ar = series.get("annualTotalRevenue") or []
    if len(ar) >= 2 and ar[-2] > 0:
        info["revenueGrowth"] = ar[-1] / ar[-2] - 1.0
    an = series.get("annualNetIncome") or []
    if len(an) >= 2 and an[-2] > 0:
        info["earningsGrowth"] = an[-1] / an[-2] - 1.0
    debt = last("quarterlyTotalDebt")
    if debt is None:
        debt = last("annualTotalDebt")
    if debt is not None and eq:
        info["debtToEquity"] = debt / eq * 100.0   # .info scale: 78.44, not 0.78
    ca, cl = last("annualCurrentAssets"), last("annualCurrentLiabilities")
    if ca is not None and cl:
        info["currentRatio"] = ca / cl
    # Multibagger screen: multi-year growth, free cash flow, assets vs EBITDA
    info.update(multiyear_extras(ar, an, series.get("annualFreeCashFlow"),
                                 series.get("annualTotalAssets"), series.get("annualEBITDA")))
    if info:
        info["fundamentalsSource"] = "yahoo timeseries"
    return info

def fetch_us_deep_fundamentals(ticker):
    """Deep US fundamentals: authenticated quoteSummary v10 first; any of ROE /
    profit margin / revenue growth it did not carry is computed from the
    unauthenticated timeseries API. {} when everything was unreachable, so
    bulk-seed values still score instead of an exception killing the row."""
    info = fetch_yahoo_quote_summary(ticker)
    if not all(k in info for k in ("returnOnEquity", "profitMargins", "revenueGrowth")):
        ts = fetch_yahoo_timeseries_metrics(ticker)
        for k, v in ts.items():
            if v is not None and k not in info:
                info[k] = v
    return info

def fetch_index_quotes():
    """Dashboard index chips (NIFTY 50 / SENSEX / S&P 500 / Dow / Nasdaq /
    Russell / VIX): ONE Yahoo v7 bulk-quote request for every index symbol
    instead of 7 slow per-index yfinance downloads - the chips render near-
    instantly and survive yf's per-ticker rate limits. Any index the bulk
    call missed falls back to its own yfinance 5-day history. Output shape
    matches MarketScanner.get_indices: {name: {symbol, price, change, change_pct}}."""
    out = {}
    names = list(MARKET_INDICES.keys())
    try:
        bulk = fetch_yahoo_quotes_batch([MARKET_INDICES[n] for n in names]) or {}
    except Exception:
        bulk = {}
    for name in names:
        q = bulk.get(MARKET_INDICES[name]) or {}
        price = _safe_num(q.get("currentPrice"))
        pct = _safe_num(q.get("regularMarketChangePercent"))
        chg = _safe_num(q.get("regularMarketChange"))
        if price is not None and pct is not None:
            out[name] = {"symbol": MARKET_INDICES[name], "price": price,
                         "change": chg if chg is not None else 0.0, "change_pct": pct}
    for name in names:   # yfinance fallback for anything the bulk call missed
        if name in out:
            continue
        sym = MARKET_INDICES[name]
        try:
            def _get(s=sym):
                hist = yf.Ticker(s).history(period="5d")
                if hist.empty or len(hist) < 2:
                    raise ValueError("no hist")
                return hist.dropna(subset=["Close"])
            hist = retry_call(_get, tries=2)
            close = float(hist["Close"].iloc[-1])
            prev = float(hist["Close"].iloc[-2])
            out[name] = {"symbol": sym, "price": close, "change": close - prev,
                         "change_pct": (close - prev) / prev * 100}
        except Exception:
            continue
    return out

# ---------------------------------------------------------------------------
# Price-history fallback chain + official-first Indian fundamentals.
# Yahoo has NO coverage for many BSE scrips (yf says "possibly delisted"
# about RELIANCE itself on .BO) - and when yf .info does answer it is often a
# hollow shell where every price/PE/ROE key is present with value None.
# ---------------------------------------------------------------------------
_YF_RANGE = {"1mo": "1mo", "3mo": "3mo", "6mo": "6mo", "1y": "1y",
             "2y": "2y", "5y": "5y", "max": "max"}

def fetch_yahoo_chart_history(ticker, period="1y", timeout=15):
    """Direct Yahoo v8 chart API (open, no crumb) -> yfinance-shaped OHLCV
    frame. Rescues history when the yfinance library itself is rate-limited
    or misbehaving but the plain endpoint still answers."""
    rng = _YF_RANGE.get(str(period), "1y")
    sym = urllib.parse.quote(yahoo_symbol(ticker), safe="")
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
           f"?range={rng}&interval=1d&events=div,splits")
    raw = _http_get(url, timeout=timeout, accept="application/json")
    if not raw:
        return pd.DataFrame()
    try:
        res = ((json.loads(raw).get("chart") or {}).get("result") or [None])[0]
        if not res:
            return pd.DataFrame()
        ts = res.get("timestamp") or []
        q = ((res.get("indicators") or {}).get("quote") or [{}])[0]
        if not ts:
            return pd.DataFrame()
        df = pd.DataFrame({"Open": q.get("open") or [], "High": q.get("high") or [],
                           "Low": q.get("low") or [], "Close": q.get("close") or [],
                           "Volume": q.get("volume") or []},
                          index=pd.to_datetime(ts, unit="s"))
        return df.dropna(subset=["Close"])
    except Exception as e:
        log.debug(f"v8 chart fallback failed for {ticker}: {e}")
        return pd.DataFrame()
