"""Official Indian data: nseindia.com / bseindia.com quotes + fundamentals, screener.in, BSE history."""
from __future__ import annotations
from datetime import datetime, time as dt_time, timedelta
import json
import pandas as pd
import random
import re
import threading
import time
import urllib.request
import urllib.parse
from stock_analyzer import browser_http
from stock_analyzer.config import USER_AGENTS
from stock_analyzer.logsetup import log
from stock_analyzer.sources import symbols
from stock_analyzer.utils import _http_get, _safe_num, multiyear_extras, run_parallel

def fetch_bse_quote_data(code):
    """LIVE price snapshot from the official bseindia.com scrip-header API (the
    JSON that powers the company quote page on bseindia.com): LTP, change,
    %-change, PrevClose, Open, Day High/Low. yfinance-style keys so the
    overview cards can consume it directly. {} on failure."""
    url = (f"https://api.bseindia.com/BseIndiaAPI/api/getScripHeaderData/w"
           f"?Debtflag=&seriesid=&scripcode={code}")
    raw = None
    for attempt in range(3):
        time.sleep(random.uniform(0.3, 0.8) + attempt * 0.7)  # same politeness cadence as the fundamentals call
        raw = _http_get(url, timeout=10, referer="https://www.bseindia.com/",
                        accept="application/json,*/*")
        if raw:
            break
    if not raw:
        return {}
    try:
        d = json.loads(raw)
    except Exception:
        return {}
    if not isinstance(d, dict):
        return {}
    cur = d.get("CurrRate") or {}
    hdr = d.get("Header") or {}
    out = {}
    ltp = _safe_num(cur.get("LTP")) or _safe_num(hdr.get("LTP"))
    if ltp:
        out["regularMarketPrice"] = ltp
    chg = _safe_num(cur.get("Chg"))
    if chg is not None:
        out["regularMarketChange"] = chg
    pc = _safe_num(cur.get("PcChg"))
    if pc is not None:
        out["regularMarketChangePercent"] = pc
    for src, dst in (("PrevClose", "regularMarketPreviousClose"), ("Open", "regularMarketOpen"),
                     ("High", "regularMarketDayHigh"), ("Low", "regularMarketDayLow")):
        v = _safe_num(hdr.get(src))
        if v is not None:
            out[dst] = v
    if hdr.get("Ason"):
        out["quoteAsOf"] = str(hdr["Ason"])
    if out:
        out["quoteSource"] = "bseindia.com"
        out.setdefault("fundamentalsSource", "bseindia.com")
    return out

def fetch_bse_fundamentals(code):
    """Per-scrip fundamentals from the official bseindia.com ComHeader API,
    mapped to a yfinance .info-shaped dict so the existing scorer can use it:
    PE -> trailingPE, PB -> priceToBook, ROE/NPM/OPM (% -> fractions),
    EPS -> trailingEps, plus Sector/Industry/Group/FaceVal/Index.
    Returns {} on failure."""
    url = (f"https://api.bseindia.com/BseIndiaAPI/api/ComHeader/w"
           f"?quotetype=EQ&scripcode={code}&seriesid=")
    raw = None
    for attempt in range(3):
        time.sleep(random.uniform(0.3, 0.8) + attempt * 0.7)  # politeness: burst-calling bseindia.com trips its rate gate
        raw = _http_get(url, timeout=10, referer="https://www.bseindia.com/",
                        accept="application/json,*/*")
        if raw:
            break
    if not raw:
        return {}
    try:
        d = json.loads(raw)
    except Exception:
        return {}
    if not isinstance(d, dict) or not d.get("SecurityCode"):
        return {}
    def num(key):
        v = str(d.get(key) or "").strip()
        if v in ("", "-"):
            return None
        try:
            return float(v.replace(",", ""))
        except Exception:
            return None
    info = {}
    pe = num("PE")
    if pe is not None and pe > 0:
        info["trailingPE"] = info["peBSE"] = pe
    pb = num("PB")
    if pb is not None and pb > 0:
        info["priceToBook"] = pb
    roe = num("ROE")
    if roe is not None:
        info["returnOnEquity"] = roe / 100.0
    npm = num("NPM")
    if npm is not None:
        info["profitMargins"] = npm / 100.0
    opm = num("OPM")
    if opm is not None:
        info["operatingMargins"] = opm / 100.0
    eps = num("EPS")
    if eps is not None:
        info["trailingEps"] = eps
    ceps = num("CEPS")
    if ceps is not None:
        info["bseCashEps"] = ceps
    fv = num("FaceVal")
    if fv is not None:
        info["faceValue"] = fv
    if d.get("Sector") and d["Sector"] != "-":
        info["sector"] = d["Sector"]
    ind = d.get("IndustryNew") or d.get("Industry")
    if ind and ind != "-":
        info["industry"] = ind
    if d.get("Group") and d["Group"] != "-":
        info["bseGroup"] = str(d["Group"]).strip().upper()
    idx = str(d.get("Index") or "").strip()
    if idx and idx != "-":
        info["bseIndex"] = idx
    info["fundamentalsSource"] = "bseindia.com"
    return info

_BSE_GRAPH_API = "https://api.bseindia.com/BseIndiaAPI/api/StockReachGraph/w"

_bse_graph_session = {"opener": None, "ts": 0.0, "ua": None}

_bse_graph_lock = threading.Lock()

def _bse_graph_get(url):
    """GET the BSE reach-graph JSON: browser headers first (works on most
    connections); if BSE's bot wall answers junk, retry through a homepage-
    cookie-warmed opener (the combination that always works)."""
    raw = _http_get(url, timeout=15, referer="https://www.bseindia.com/",
                    accept="application/json,*/*")
    if raw and "\"Data\"" in raw:
        return raw
    with _bse_graph_lock:
        try:
            if not _bse_graph_session["opener"] or \
                    time.time() - _bse_graph_session["ts"] > 900:
                import http.cookiejar
                jar = http.cookiejar.CookieJar()
                opener = urllib.request.build_opener(
                    urllib.request.HTTPCookieProcessor(jar))
                ua = _bse_graph_session.get("ua") or USER_AGENTS[0]
                try:
                    opener.open(urllib.request.Request(
                        "https://www.bseindia.com", headers={"User-Agent": ua}), timeout=12)
                except Exception:
                    pass   # homepage may 4xx - the Set-Cookie is what counts
                _bse_graph_session.update(opener=opener, ts=time.time(), ua=ua)
            opener = _bse_graph_session["opener"]
            req = urllib.request.Request(url, headers={
                "User-Agent": _bse_graph_session["ua"],
                "Accept": "application/json,*/*",
                "Referer": "https://www.bseindia.com/",
                "X-Requested-With": "XMLHttpRequest"})
            with opener.open(req, timeout=15) as resp:
                raw = resp.read().decode("utf-8", "ignore")
        except Exception as e:
            log.debug(f"BSE graph cookie-fetch failed: {e}")
            return None
    return raw if raw and "\"Data\"" in raw else None

def fetch_bse_history(code, period="1y"):
    """Daily price history for a BSE scrip from the OFFICIAL bseindia.com
    reach-graph API. Yahoo has no coverage for many BSE-only scrips, yet the
    exchange itself serves full daily closes + traded volume. Returns a
    yfinance-shaped frame (Open/High/Low mirror the published close; Volume
    is the real daily volume). 1y / 2y / 5y periods get the 12M series - the
    deepest the official endpoint publishes."""
    flag = {"1mo": "1M", "3mo": "3M", "6mo": "6M"}.get(str(period), "12M")
    scrip = urllib.parse.quote(str(code).strip(), safe="")
    url = (f"{_BSE_GRAPH_API}?scripcode={scrip}&flag={flag}&fromdate=&todate=&seriesid=")
    raw = _bse_graph_get(url)
    if not raw:
        return pd.DataFrame()
    try:
        d = json.loads(raw)
        pts = json.loads(d.get("Data") or "[]")   # Data is JSON inside JSON
    except Exception:
        return pd.DataFrame()
    by_date = {}
    for p in pts:
        try:
            dt = datetime.strptime(str(p.get("dttm") or ""), "%a %b %d %Y %H:%M:%S")
            c = float(p.get("vale1"))
            v = float(p.get("vole") or 0.0)
        except Exception:
            continue
        by_date[dt.date()] = (c, v)   # one point per trading day (daily flags)
    if not by_date:
        return pd.DataFrame()
    days = sorted(by_date)
    closes = [by_date[d][0] for d in days]
    vols = [by_date[d][1] for d in days]
    idx = pd.DatetimeIndex([datetime.combine(d, dt_time(15, 30)) for d in days])
    return pd.DataFrame({"Open": closes, "High": closes, "Low": closes,
                         "Close": closes, "Volume": vols}, index=idx)

# nseindia.com retired /api/quote-equity (it now answers 'Access Denied') for
# the NextApi quote service, which needs the trading SERIES of the symbol.
_NSE_QUOTE_API = ("https://www.nseindia.com/api/NextApi/apiClient/GetQuoteApi"
                  "?functionName=getSymbolData&marketType=N&series={series}&symbol={sym}")

_NSE_META_API = ("https://www.nseindia.com/api/NextApi/apiClient/GetQuoteApi"
                 "?functionName=getMetaData&symbol={sym}")

_NSE_EQUITY_SERIES = ("EQ", "BE", "BZ", "SM", "ST")

_nse_session = {"opener": None, "ts": 0.0, "ua": None}

_nse_session_lock = threading.Lock()

def _nse_quote_opener(force=False):
    """Cookie-carrying opener for www.nseindia.com (its APIs reject requests
    that didn't first visit the homepage). nseindia.com's bot wall rejects
    urllib's TLS handshake outright (403 on the homepage itself), so the
    session is a browser-grade one whenever curl_cffi is available; plain
    urllib remains the fallback. With urllib the handshake UA is remembered,
    because the bot wall BINDS its cookies to the User-Agent they were issued
    to - mixing UAs got instant 403s."""
    import http.cookiejar
    with _nse_session_lock:
        if not force and _nse_session["opener"] and \
                time.time() - _nse_session["ts"] < 900:
            return _nse_session["opener"]
        for attempt in range(3):
            ua = USER_AGENTS[attempt % len(USER_AGENTS)]
            opener = None
            if browser_http.available():
                try:
                    opener = browser_http.BrowserOpener()
                except Exception:
                    opener = None
            if opener is None:
                jar = http.cookiejar.CookieJar()
                opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
                opener.addheaders = [("User-Agent", ua), ("Accept-Language", "en-US,en;q=0.9")]
            try:
                home = urllib.request.Request("https://www.nseindia.com/")
                opener.open(home, timeout=12).read()
            except Exception as e:
                log.debug(f"NSE homepage cookie handshake failed (try {attempt + 1}): {e}")
                time.sleep(0.8 + attempt * 1.2 + random.uniform(0, 0.5))
                continue
            _nse_session.update(opener=opener, ts=time.time(), ua=ua)
            return opener
        return None

def _nse_api_json(url, referer, label):
    """GET an nseindia.com JSON API through the cookie session. Returns
    (parsed JSON or None, http status or None). Retries with a FRESH
    handshake on 401/403/429 - one poisoned session must not zero a whole
    scan; a 404 (unknown symbol / wrong series) is returned at once."""
    for attempt in range(3):
        opener = _nse_quote_opener(force=attempt > 0)
        if opener is None:
            _nse_session["cooldown"] = time.time() + 60  # brief pause, not a blackout
            return None, None
        time.sleep(random.uniform(0.3, 0.9))  # politeness: nseindia.com 403s burst callers
        req = urllib.request.Request(
            url, headers={"User-Agent": _nse_session.get("ua") or USER_AGENTS[0],
                          "Accept": "application/json,*/*",
                          "Accept-Language": "en-US,en;q=0.9",
                          "Referer": referer})
        try:
            with opener.open(req, timeout=10) as resp:
                raw = resp.read().decode("utf-8", errors="ignore")
            try:
                return json.loads(raw), 200
            except Exception:
                return None, 200
        except Exception as e:
            code = getattr(e, "code", None)
            try:
                e.close()        # an HTTPError holds its response open
            except Exception:
                pass
            log.debug(f"NSE {label} fetch failed (try {attempt + 1}): {e}")
            if code == 404:
                return None, 404
            if code in (401, 403, 429):
                _nse_session["opener"] = None  # poisoned - next try re-handshakes
            time.sleep(0.6 + attempt * 0.8 + random.uniform(0, 0.4))
    return None, None

def _parse_nse_quote(d):
    """nseindia.com quote JSON -> yfinance .info-shaped dict. Reads both the
    NextApi shape ({'equityResponse': [{metaData, tradeInfo, priceInfo,
    secInfo}]}) and the retired quote-equity shape ({'info', 'metadata',
    'securityInfo', 'priceInfo'})."""
    def num(v):
        if v in (None, "", "-"):
            return None
        try:
            f = float(str(v).replace(",", ""))
            return f if f == f else None
        except Exception:
            return None
    info = {}
    if not isinstance(d, dict):
        return info
    resp = d.get("equityResponse")
    if isinstance(resp, list) and resp and isinstance(resp[0], dict):
        e = resp[0]
        md, ti = e.get("metaData") or {}, e.get("tradeInfo") or {}
        pi, si = e.get("priceInfo") or {}, e.get("secInfo") or {}
        pe = num(si.get("pdSymbolPe"))
        if pe is not None and pe > 0:
            info["trailingPE"] = info["peNSE"] = pe
        fv = num(ti.get("faceValue"))
        if fv is not None:
            info["faceValue"] = fv
        mc = num(ti.get("totalMarketCap"))        # rupees
        if mc is not None and mc > 0:
            info["marketCap"] = mc
        ind = str(si.get("basicIndustry") or si.get("industryInfo") or "").strip()
        if ind and ind != "-":
            info["industry"] = ind
        sec = str(si.get("sector") or si.get("macro") or "").strip()
        if sec and sec != "-":
            info["sector"] = sec
        ser = str(md.get("series") or ti.get("series") or "").strip().upper()
        if ser:
            info["nseSeries"] = ser
        if md.get("companyName"):
            info["longName"] = str(md["companyName"])
        if e.get("lastUpdateTime"):   # exchange quote time, e.g. '01-Oct-2026 10:03:21'
            info["quoteAsOf"] = str(e["lastUpdateTime"])
        lp = num(ti.get("lastPrice")) or num(md.get("closePrice"))
        if lp is not None and lp > 0:
            info["regularMarketPrice"] = lp
        for src, dst in (("change", "regularMarketChange"), ("pChange", "regularMarketChangePercent"),
                         ("previousClose", "regularMarketPreviousClose"), ("open", "regularMarketOpen"),
                         ("dayHigh", "regularMarketDayHigh"), ("dayLow", "regularMarketDayLow")):
            v = num(md.get(src))
            if v is not None and (v > 0 or src in ("change", "pChange")):
                info[dst] = v
        vol = num(ti.get("totalTradedVolume"))
        if vol is not None and vol > 0:
            info["regularMarketVolume"] = vol
        w_hi, w_lo = num(pi.get("yearHigh")), num(pi.get("yearLow"))
        if w_hi is not None and w_hi > 0:
            info["fiftyTwoWeekHigh"] = w_hi
        if w_lo is not None and w_lo > 0:
            info["fiftyTwoWeekLow"] = w_lo
    elif d.get("info"):
        meta = d.get("metadata") or {}
        sec = d.get("securityInfo") or {}
        pe = num(meta.get("pdSymbolPe"))
        if pe is not None and pe > 0:
            info["trailingPE"] = info["peNSE"] = pe
        fv = num(sec.get("faceValue"))
        if fv is not None:
            info["faceValue"] = fv
        ind = meta.get("industry") or meta.get("pdSectorInd")
        if ind:
            info["industry"] = ind
        if meta.get("pdSectorInd"):
            info["sector"] = meta["pdSectorInd"]
        ser = (sec.get("series") or "").strip().upper()
        if ser:
            info["nseSeries"] = ser
        if d.get("info", {}).get("companyName"):
            info["longName"] = d["info"]["companyName"]
        if meta.get("lastUpdateTime"):   # exchange quote time, e.g. '26-Sep-2026 16:00:00'
            info["quoteAsOf"] = str(meta["lastUpdateTime"])
        # priceInfo block: the OFFICIAL live quote (lastPrice/change/pChange,
        # previousClose/open, intraday high-low, 52-week band)
        pi = d.get("priceInfo") or {}
        if isinstance(pi, dict):
            lp = num(pi.get("lastPrice"))
            if lp is not None and lp > 0:
                info["regularMarketPrice"] = lp
            for src, dst in (("change", "regularMarketChange"), ("pChange", "regularMarketChangePercent"),
                             ("previousClose", "regularMarketPreviousClose"), ("open", "regularMarketOpen")):
                v = num(pi.get(src))
                if v is not None:
                    info[dst] = v
            idhl = pi.get("intraDayHighLow") or {}
            id_hi, id_lo = num(idhl.get("max")), num(idhl.get("min"))
            if id_hi is not None:
                info["regularMarketDayHigh"] = id_hi
            if id_lo is not None:
                info["regularMarketDayLow"] = id_lo
            whl = pi.get("weekHighLow") or {}
            w_hi, w_lo = num(whl.get("max")), num(whl.get("min"))
            if w_hi is not None:
                info["fiftyTwoWeekHigh"] = w_hi
            if w_lo is not None:
                info["fiftyTwoWeekLow"] = w_lo
    else:
        return info
    info["fundamentalsSource"] = "nseindia.com"
    return info

def fetch_nse_fundamentals(symbol):
    """Per-symbol quote + fundamentals straight from the official nseindia.com
    quote API (the JSON behind the company's quote page), mapped to a yfinance
    .info-shaped dict: live price block, 52-week band, P/E, market cap,
    industry / sector, trading series. The API wants the symbol's series: the
    symbol master supplies it (EQ when unknown), and a 404 falls back to the
    series NSE itself lists as active. {} on failure."""
    if _nse_session["opener"] is None and _nse_session.get("cooldown", 0) > time.time():
        return {}
    symu = str(symbol or "").upper().strip()
    if not symu:
        return {}
    sym = urllib.parse.quote(symu, safe="")
    referer = f"https://www.nseindia.com/get-quotes/equity?symbol={sym}"
    series = symbols.nse_series(symu) or "EQ"
    d, code = _nse_api_json(_NSE_QUOTE_API.format(series=series, sym=sym), referer, f"quote {symu}")
    if d is None and code == 404:
        alt = _nse_active_series(symu, sym, referer, skip=series)
        if alt:
            d, code = _nse_api_json(_NSE_QUOTE_API.format(series=alt, sym=sym), referer,
                                    f"quote {symu}")
    return _parse_nse_quote(d) if d else {}

_NSE_HIST_API = ("https://www.nseindia.com/api/NextApi/apiClient/GetQuoteApi"
                 "?functionName=getHistoricalTradeData&symbol={sym}&series={series}"
                 "&fromDate={a}&toDate={b}")

def _nse_active_series(symu, sym, referer, skip=None):
    """The equity series nseindia.com lists as active for a symbol (other
    than `skip`), or None."""
    meta, _ = _nse_api_json(_NSE_META_API.format(sym=sym), referer, f"meta {symu}")
    active = [str(x).upper() for x in ((meta or {}).get("activeSeries") or [])] \
        if isinstance(meta, dict) else []
    return next((x for x in active if x in _NSE_EQUITY_SERIES and x != skip), None)

def fetch_nse_history(symbol, period="1y"):
    """Daily OHLCV for an NSE symbol from the OFFICIAL nseindia.com historical
    trade data (the table behind the quote page's 'Historical data' tab) -
    real open/high/low/close and traded quantity. This is the history source
    for what Yahoo lacks: about half of the Emerge (SME) listings, recent
    IPOs, and BSE scrips whose Yahoo history is a one-bar stub (via the NSE
    twin). The API serves at most 70 sessions per request, so the window is
    walked back in 90-day steps; periods beyond 1y get the last year.
    Returns a yfinance-shaped frame, empty on failure."""
    symu = str(symbol or "").upper().strip()
    if not symu:
        return pd.DataFrame()
    if _nse_session["opener"] is None and _nse_session.get("cooldown", 0) > time.time():
        return pd.DataFrame()
    sym = urllib.parse.quote(symu, safe="")
    referer = f"https://www.nseindia.com/get-quotes/equity?symbol={sym}"
    series = symbols.nse_series(symu) or "EQ"
    span = {"1mo": 31, "3mo": 93, "6mo": 186}.get(str(period), 366)
    end = datetime.now()
    start = end - timedelta(days=span)
    by_day = {}
    win_end, first = end, True
    while win_end > start:
        win_start = max(start, win_end - timedelta(days=90))
        def window(ser):
            d, _ = _nse_api_json(
                _NSE_HIST_API.format(sym=sym, series=ser, a=win_start.strftime("%d-%m-%Y"),
                                     b=win_end.strftime("%d-%m-%Y")),
                referer, f"history {symu}")
            return d if isinstance(d, list) else None
        rows = window(series)
        if first and rows == []:
            # an empty newest window = wrong series: ask NSE which one is live
            alt = _nse_active_series(symu, sym, referer, skip=series)
            if alt:
                series = alt
                rows = window(series)
            if not rows:
                break    # NSE has no trades for this symbol at all
        first = False
        if rows is None:
            break        # unreachable: keep whatever earlier windows gave
        for r in rows:
            try:
                day = datetime.strptime(str(r.get("mtimestamp")).strip(), "%d-%b-%Y").date()
                c = float(r.get("chClosingPrice"))
                o = float(r.get("chOpeningPrice") or c)
                h = float(r.get("chTradeHighPrice") or c)
                lo = float(r.get("chTradeLowPrice") or c)
                v = float(r.get("chTotTradedQty") or 0.0)
            except Exception:
                continue
            if c > 0:
                by_day[day] = (o, h, lo, c, v)
        win_end = win_start - timedelta(days=1)
    if not by_day:
        return pd.DataFrame()
    days = sorted(by_day)
    idx = pd.DatetimeIndex([datetime.combine(d, dt_time(15, 30)) for d in days])
    cols = list(zip(*(by_day[d] for d in days)))
    return pd.DataFrame({"Open": cols[0], "High": cols[1], "Low": cols[2],
                         "Close": cols[3], "Volume": cols[4]}, index=idx)

PE_SOURCE_ORDER = (("peScreener", "screener.in"), ("peNSE", "nseindia.com"),
                   ("peBSE", "bseindia.com"), ("peYahoo", "Yahoo Finance"))

def unify_indian_pe(info):
    """ONE P/E per company, whichever listing was opened. The sources disagree
    widely (Reliance, 1 Oct 2026: bseindia.com 11.3, nseindia.com 18.2, Yahoo
    19.2, screener.in consolidated 21.4) and the app used to show whichever
    exchange the ticker belonged to - so the same company scored differently
    as RELIANCE.NS and as 500325.BO. The scored P/E is now picked in a fixed
    order: screener.in (consolidated accounts when the company has them - the
    figure the market quotes), then nseindia.com, bseindia.com, Yahoo. The
    others stay in info['peReferences'] and are shown next to it.
    Mutates and returns info."""
    found = []
    for key, label in PE_SOURCE_ORDER:
        v = _safe_num(info.get(key))
        if v is not None and v > 0:
            if key == "peScreener" and info.get("accountsBasis"):
                label = f"{label} ({info['accountsBasis']} accounts)"
            found.append((label, v, key))
    if not found:
        return info
    label, value, key = found[0]
    info["trailingPE"] = value
    info["peSource"] = label
    info["peReferences"] = {lab: v for lab, v, _ in found[1:]}
    if key == "peScreener" and _safe_num(info.get("epsScreener")) is not None:
        info["trailingEps"] = info["epsScreener"]   # EPS on the same basis as the P/E
    return info

_NSE_PLEDGE_API = "https://www.nseindia.com/api/corporate-pledgedata?index=equities&symbol={sym}"

def parse_nse_pledge(d):
    """nseindia.com's promoter pledge disclosure (SAST Reg 31, filed with each
    shareholding pattern) -> {"promoterHolding": % of ALL shares held by the
    promoter group, "promoterPledged": % of the PROMOTERS' OWN shares pledged
    (percPromoterShares = totPromoterShares / totPromoterHolding), ...}.
    The newest shareholding quarter wins. {} when NSE has no filing."""
    rows = d.get("data") if isinstance(d, dict) else None
    def quarter(r):
        try:
            return datetime.strptime(str(r.get("shp") or "").strip(), "%d-%b-%Y")
        except Exception:
            return datetime.min
    for r in sorted((r for r in rows or [] if isinstance(r, dict)), key=quarter, reverse=True):
        hold = _safe_num(str(r.get("percPromoterHolding") or "").strip())
        if hold is None:
            continue
        out = {"promoterHolding": hold, "pledgeSource": "nseindia.com", "pledgeAsOf": str(r.get("shp") or "")}
        pled = _safe_num(str(r.get("percPromoterShares") or "").strip())
        if pled is not None:
            out["promoterPledged"] = pled
        return out
    return {}

def fetch_nse_pledge(symbol):
    symu = str(symbol or "").upper().strip()
    if not symu or (_nse_session["opener"] is None and _nse_session.get("cooldown", 0) > time.time()):
        return {}
    d, _ = _nse_api_json(_NSE_PLEDGE_API.format(sym=urllib.parse.quote(symu, safe="")),
                         "https://www.nseindia.com/companies-listing/corporate-filings-pledged-data",
                         f"pledge {symu}")
    return parse_nse_pledge(d)

def fetch_india_official_info(ticker, cross=None):
    """Fundamentals for an Indian ticker from the OFFICIAL exchange websites
    (per the user's requirement the Top-20 must not depend on Yahoo for Indian
    stocks). A .NS stock reads nseindia.com PLUS its bseindia.com twin via the
    ISIN cross-listing; a .BO scrip reads bseindia.com PLUS nseindia.com -
    both at the same time. The ticker's own exchange wins on overlapping
    fields. {} only if BOTH fail."""
    cross = cross or {}
    if ticker.endswith(".NS"):
        sym = ticker[:-3]
        code = (cross.get("nse_to_bse") or {}).get(sym)
        own_is = "nse"
    elif ticker.endswith(".BO"):
        code = ticker[:-3]
        sym = (cross.get("bse_to_nse") or {}).get(code)
        own_is = "bse"
    else:
        return {}
    jobs = {}
    if sym:
        jobs["nse"] = lambda: fetch_nse_fundamentals(sym)
        jobs["pledge"] = lambda: fetch_nse_pledge(sym)   # promoter stake + pledged share
    if code:
        jobs["bse"] = lambda: fetch_bse_fundamentals(code)
    got = run_parallel(jobs)
    own = got.get(own_is) or {}
    other = got.get("bse" if own_is == "nse" else "nse") or {}
    merged = {k: v for k, v in other.items() if v not in (None, "", "N/A")}
    for k, v in own.items():   # own exchange takes precedence
        if v not in (None, "", "N/A"):
            merged[k] = v
    merged.update(got.get("pledge") or {})
    return merged

def _screener_multiyear(html, row_vals, sg, pg):
    """Multibagger screen figures from a screener.in company page: 5-year
    compounded sales / profit growth, 3-year average ROCE, free cash flow
    (latest and 3-year total, rupees) and 3-year growth of total assets vs
    operating profit. Statement figures are in Rs crore."""
    out = {}
    if sg.get("5y") is not None:
        out["salesGrowth5y"] = round(sg["5y"] / 100.0, 4)
    if pg.get("5y") is not None:
        out["profitGrowth5y"] = round(pg["5y"] / 100.0, 4)
    if out:
        out["growthYears"] = 5

    def section(sec_id, span):
        i = html.find(f'id="{sec_id}"')
        return html[i:i + span] if i > 0 else ""

    pl = section("profit-loss", 30000)
    op = row_vals(pl, "Operating Profit")
    if op and "TTM" in pl[:6000]:
        op = op[:-1]                  # the last P&L column is trailing-12-months, not a year
    extras = multiyear_extras(fcf=row_vals(section("cash-flow", 20000), "Free Cash Flow"),
                              assets=row_vals(section("balance-sheet", 25000), "Total Liabilities"),
                              ebitda=op, scale=1e7)
    out.update(extras)
    roce = row_vals(section("ratios", 20000), "ROCE %")
    if roce:
        out["roce3yAvg"] = round(sum(roce[-3:]) / len(roce[-3:]) / 100.0, 4)
    return out

def fetch_screener_fundamentals(symbol):
    """Deep fundamentals for an Indian stock from screener.in (the go-to
    fundamentals site for Indian equities): the company quote page carries
    Stock P/E, Book Value (P/B = price/BV), ROE/ROCE, D/E built from the
    balance sheet, OPM + net margin, sales/profit growth (TTM->3Y), EPS and
    dividend yield. This is the layer that supplies ROE/margins/growth when
    Yahoo's .info is unreachable, so Indian rows get full Data coverage.
    ~1.5s per symbol; leaders only. {} on failure."""
    sym = urllib.parse.quote(str(symbol).upper().strip())   # NSE symbol or BSE scrip code
    if not sym:
        return {}

    def load(variant):
        for attempt in range(3):
            time.sleep(random.uniform(0.8, 1.6) + attempt * 0.8)  # politeness: screener throttles bursts
            page = _http_get(f"https://www.screener.in/company/{sym}/{variant}", timeout=15,
                             accept="text/html,application/xhtml+xml")
            if page and "top-ratios" in page:
                return page
        return None

    def has_statements(page):
        """A company with no subsidiaries has an EMPTY consolidated page."""
        i = page.find('id="profit-loss"')
        row = re.search(r"Net Profit.*?</tr>", page[i:i + 30000], re.S) if i >= 0 else None
        return bool(row and re.search(r"<td[^>]*>\s*-?\d", row.group(0)))

    # CONSOLIDATED accounts first - the figures the market quotes. The default
    # page is STANDALONE: Reliance read P/E 40.8 and Rs 39,219 cr profit there
    # against the consolidated 21.4 and Rs 88,167 cr.
    basis = "consolidated"
    html = load("consolidated/")
    if not html or not has_statements(html):
        basis = "standalone"
        html = load("")
    if not html or "top-ratios" not in html:
        return {}

    def _num(s):
        s = re.sub(r"[^0-9.\-]", "", str(s).replace(",", ""))
        if s in ("", "-", "--"):
            return None
        try:
            v = float(s)
            return v if abs(v) < 1e15 else None
        except Exception:
            return None

    def row_last(seg, label, span=3000):
        """Last numeric cell of a P&L/BS row (the TTM column)."""
        i = seg.find(label)
        if i < 0:
            return None
        row = seg[i:i + span]
        m = re.search(r"</tr>", row)
        if m:
            row = row[:m.start()]
        vals = []
        for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S):
            v = _num(re.sub(r"<[^>]+>", " ", c))
            if v is not None:
                vals.append(v)
        return vals[-1] if vals else None

    def row_vals(seg, label, span=3000):
        """Every numeric cell of a statement row, oldest first."""
        i = seg.find(label)
        if i < 0:
            return []
        row = seg[i:i + span]
        m = re.search(r"</tr>", row)
        row = row[:m.start()] if m else row
        return [v for v in (_num(re.sub(r"<[^>]+>", " ", c))
                            for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)) if v is not None]

    def range_table(title):
        """Screener's '10Y/5Y/3Y/TTM' percentage tables -> {'3y','5y','ttm'}."""
        j = html.find(title)
        if j < 0:
            return {}
        seg = html[j:j + 1600]
        def grab(pat):
            m = re.search(pat, seg)
            return _num(m.group(1)) if m else None
        return {"3y": grab(r"3 Years:</td>\s*<td>\s*([\-\d.]+)%"),
                "5y": grab(r"5 Years:</td>\s*<td>\s*([\-\d.]+)%"),
                "ttm": grab(r"(?:TTM|Last Year):</td>\s*<td>\s*([\-\d.]+)%")}

    info = {}
    m = re.search(r'<ul id="top-ratios".*?</ul>', html, re.S)
    ratios = {}
    if m:
        for li in re.findall(r"<li[^>]*>(.*?)</li>", m.group(0), re.S):
            nm = re.search(r'class="name">(.*?)</span>', li, re.S)
            if not nm:
                continue
            nm = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", nm.group(1))).strip()
            nums = [_num(x) for x in re.findall(r'class="number">([^<]+)<', li)]
            ratios[nm] = [x for x in nums if x is not None]
    pe = (ratios.get("Stock P/E") or [None])[0]
    if pe and pe > 0:
        info["trailingPE"] = info["peScreener"] = pe
    bv = (ratios.get("Book Value") or [None])[0]
    px = (ratios.get("Current Price") or [None])[0]
    if bv and px and bv > 0:
        info["priceToBook"] = round(px / bv, 2)
    dy = (ratios.get("Dividend Yield") or [None])[0]
    if dy is not None and dy >= 0:
        info["dividendYield"] = round(dy / 100.0, 4)
    mc = (ratios.get("Market Cap") or [None])[0]     # Rs crores
    if mc and mc > 0:
        info["marketCap"] = mc * 1e7
    fv = (ratios.get("Face Value") or [None])[0]
    if fv is not None:
        info["faceValue"] = fv
    roe_top = (ratios.get("ROE") or [None])[0]
    roce_top = (ratios.get("ROCE") or [None])[0]

    sg, pg, rt = (range_table("Compounded Sales Growth"),
                  range_table("Compounded Profit Growth"),
                  range_table("Return on Equity"))
    s_growth = sg.get("ttm") if sg.get("ttm") is not None else sg.get("3y")
    if s_growth is not None:
        info["revenueGrowth"] = round(s_growth / 100.0, 4)
    p_growth = pg.get("ttm") if pg.get("ttm") is not None else pg.get("3y")
    if p_growth is not None:
        info["earningsGrowth"] = round(p_growth / 100.0, 4)
    roe_use = roe_top if roe_top and roe_top > 0 else (rt.get("ttm") if rt.get("ttm") is not None else rt.get("3y"))
    if roe_use is not None:
        info["returnOnEquity"] = round(roe_use / 100.0, 4)
    if roce_top and roce_top > 0:
        info["roce"] = round(roce_top / 100.0, 4)
    if pe and pe > 0:
        g = pg.get("3y") if pg.get("3y") not in (None, 0) else pg.get("ttm")
        if g and g > 0:
            info["pegRatio"] = round(pe / g, 2)

    pl_i = html.find('id="profit-loss"')
    if pl_i > 0:
        pl = html[pl_i:pl_i + 30000]
        np_ttm = row_last(pl, "Net Profit")
        sales_ttm = row_last(pl, "Sales") or row_last(pl, "Revenue")
        opm = row_last(pl, "OPM %")
        if np_ttm is not None and sales_ttm and sales_ttm > 0:
            info["profitMargins"] = round(max(-1.0, min(1.0, np_ttm / sales_ttm)), 4)
        elif opm is not None:
            info["profitMargins"] = round(opm / 100.0 * 0.6, 4)  # net proxy from OPM
        eps = row_last(pl, "EPS in Rs")
        if eps is not None:
            info["trailingEps"] = info["epsScreener"] = eps
    bs_i = html.find('id="balance-sheet"')
    if bs_i > 0:
        bs = html[bs_i:bs_i + 25000]
        borrow = row_last(bs, "Borrowings")
        equity = (row_last(bs, "Reserves") or 0) + \
                 (row_last(bs, "Equity Capital") or row_last(bs, "Equity Share Capital") or 0)
        if borrow is not None and equity > 0:
            info["debtToEquity"] = round(borrow / equity * 100.0, 2)
    # Promoter stake (latest quarter of the shareholding table) and pledge - the
    # backup for BSE-only scrips, which nseindia.com's pledge filings miss.
    # screener states a pledge only in its 'cons' sentence; no sentence = unknown.
    sh_i = html.find('id="shareholding"')
    prow = re.search(r"Promoters.*?</tr>", html[sh_i:sh_i + 8000], re.S) if sh_i > 0 else None
    pvals = re.findall(r"<td[^>]*>\s*([\d.]+)\s*%", prow.group(0)) if prow else []
    if pvals:
        info["promoterHolding"] = float(pvals[-1])
        pm = re.search(r"Promoters have pledged\s*([\d.]+)%\s*of their holding", html)
        if pm:
            info["promoterPledged"] = float(pm.group(1))
            info["pledgeSource"] = "screener.in"
    info.update(_screener_multiyear(html, row_vals, sg, pg))
    info["fundamentalsSource"] = "screener.in"
    info["accountsBasis"] = basis
    return info
