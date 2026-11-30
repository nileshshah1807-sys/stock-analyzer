"""Small shared helpers: ticker sanitising, retries, HTTP GET, number/money/date formatting."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import random
import re
import time
import urllib.request
import urllib.parse
from stock_analyzer import browser_http
from stock_analyzer.config import TICKER_RE, USER_AGENTS
from stock_analyzer.logsetup import log

def sanitize_ticker(t: str) -> str:
    t = (t or "").strip().upper()
    if not TICKER_RE.match(t):
        raise ValueError(f"Invalid ticker {t!r}")
    return t

def retry_call(fn, tries=3, delay=0.5, backoff=2.0):
    mtries, mdelay = tries, delay
    last = None
    while mtries > 0:
        try:
            return fn()
        except Exception as e:
            last = e
            mtries -= 1
            if mtries == 0:
                break
            time.sleep(mdelay)
            mdelay *= backoff
    raise last

def run_parallel(jobs):
    """Run independent network fetches side by side instead of one after
    another. jobs: {name: zero-argument callable}. Returns {name: result};
    a job that raises yields None (it is logged, never propagated) - callers
    treat None as 'that source had nothing'."""
    if not jobs:
        return {}
    out = {}
    with ThreadPoolExecutor(max_workers=len(jobs)) as ex:
        futures = {name: ex.submit(fn) for name, fn in jobs.items()}
        for name, fut in futures.items():
            try:
                out[name] = fut.result()
            except Exception as e:
                log.debug(f"parallel fetch '{name}' failed: {e}")
                out[name] = None
    return out

def _is_rate_limit(exc) -> bool:
    """Best-effort detection of Yahoo Finance rate-limiting (HTTP 429)."""
    s = str(exc).lower()
    if "429" in s or "too many requests" in s or "rate limit" in s:
        return True
    if getattr(exc, "code", None) == 429:
        return True
    resp = getattr(exc, "response", None)
    if resp is not None and getattr(resp, "status_code", None) == 429:
        return True
    return False

def _http_get(url, timeout=12, referer="", accept="*/*"):
    """Browser-flavoured GET returning decoded text, or None on failure.
    nseindia.com / bseindia.com reject urllib's TLS handshake outright (403),
    so those hosts go through the browser-grade transport first."""
    headers = {
        "User-Agent": random.choice(USER_AGENTS),
        "Accept": accept,
        "Accept-Language": "en-US,en;q=0.9",
        "Connection": "close",
    }
    if referer:
        headers["Referer"] = referer
        headers["Origin"] = referer.rstrip("/")
        headers["X-Requested-With"] = "XMLHttpRequest"
    if browser_http.available() and browser_http.needs_browser(url):
        raw = browser_http.browser_fetch(url, timeout=timeout, headers={
            k: v for k, v in headers.items() if k != "Connection"})
        if raw is not None:
            return raw.decode("utf-8", errors="ignore")
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="ignore")
    except Exception as e:
        log.debug(f"scrip master fetch failed {url}: {e}")
        return None

_COMPANY_STOP = {"COMMON", "STOCK", "SHARES", "ORDINARY", "CLASS", "INC", "LTD",
                 "LIMITED", "CORP", "CORPORATION", "CO", "COMPANY", "PLC", "THE",
                 "AND", "OF", "NEW", "HOLDINGS", "HOLDING", "GROUP", "ADR", "ADS",
                 "DEPOSITARY", "RECEIPT", "RECEIPTS", "LP", "LLC", "SA", "AG",
                 "NV", "SE", "EQUITY"}

def _pretty_company(name):
    """Display-clean a listed name: 'Danaos Corporation Common Stock' ->
    'Danaos Corporation'; 'Alphabet Inc. - Class A Common Stock' -> 'Alphabet Inc.'."""
    s = " ".join(str(name or "").split())
    s = re.sub(r"\s*[-–]\s*Common (Stock|Shares).*$", "", s, flags=re.I)
    s = re.sub(r"\s+Common (Stock|Shares).*$", "", s, flags=re.I)
    s = re.sub(r"\s+Ordinary Shares.*$", "", s, flags=re.I)
    s = re.sub(r"\s+American Depositary (Shares|Receipts).*$", "", s, flags=re.I)
    s = re.sub(r"\s+Class\s+[A-Z0-9]+$", "", s, flags=re.I)
    s = re.sub(r"\s*\([^)]*\)\s*$", "", s)
    return s.strip(" ,").rstrip("-").strip() or str(name or "")

def _company_key(name):
    """Normalized, order-independent company identity used to de-duplicate the
    same company listed on two exchanges or via share classes
    ('Reliance Industries Limited' == 'Reliance Industries Ltd';
     'Alphabet Class A' == 'Alphabet Class C')."""
    s = re.sub(r"[^A-Z0-9]+", " ", str(name or "").upper())
    toks = [t for t in s.split() if t not in _COMPANY_STOP and len(t) > 1]
    return " ".join(sorted(toks))

def _safe_num(v):
    """float(v) that returns None for '', '-', None, NaN and inf - the guard
    that keeps 'Rsnan' off the overview cards."""
    if v in (None, "", "-"):
        return None
    try:
        f = float(str(v).replace(",", ""))
    except Exception:
        return None
    return f if f == f and abs(f) != float("inf") else None

def _fmt_money(v, sym, nd=2):
    f = _safe_num(v)
    return f"{sym}{f:,.{nd}f}" if f is not None else "N/A"

def _fmt_asof(v):
    """Quote time for the freshness labels: an epoch (Yahoo regularMarketTime,
    shown in this PC's local time) or an exchange's own time string
    (nseindia.com / bseindia.com, exchange time). None when absent."""
    if v in (None, "", 0):
        return None
    try:
        f = float(v)
        if f > 1e9:
            return datetime.fromtimestamp(f).strftime("%d %b %Y %H:%M")
    except Exception:
        pass
    return str(v).strip()[:24] or None

def _clean_price_frame(df):
    """Drop rows whose Close is NaN. A BATCH download (Top-20 scan) shares one
    union date index across all tickers, so a stock that did not trade on the
    batch's final date gets a trailing all-NaN row - that NaN used to surface
    as 'Rsnan' / '+nan (+nan%)' on the Overview header. Single-ticker
    downloads can carry the same artifact on holidays / pre-open."""
    try:
        if df is None or df.empty:
            return df
        if "Close" in df.columns:
            cleaned = df.dropna(subset=["Close"])
            return cleaned if len(cleaned) else df.iloc[0:0]
    except Exception:
        pass
    return df

def live_price_numbers(data, info):
    """The current quote as NUMBERS: price, previous close, change, change %,
    day high / low, volume (None where unknown). Live quote fields in `info`
    (nseindia.com / bseindia.com / Yahoo v7 - the authentic sources) win over
    the price history, because a batch-downloaded history can carry a
    trailing all-NaN row (union date index). One helper for every screen and
    the PDF, so they can never show different prices for the same stock."""
    info = info or {}
    closes, high, low, vol = [], None, None, None
    df = _clean_price_frame(data)
    if df is not None and len(df):
        def _tail(col):
            for raw in reversed(df[col].tolist()):
                f = _safe_num(raw)
                if f is not None:
                    return f
            return None
        closes = [f for f in (_safe_num(x) for x in df["Close"].tolist()) if f is not None]
        high = _tail("High") if "High" in df.columns else None
        low = _tail("Low") if "Low" in df.columns else None
        vol = _tail("Volume") if "Volume" in df.columns else None
    cp = _safe_num(info.get("regularMarketPrice"))
    if cp is None:
        cp = _safe_num(info.get("currentPrice"))
    if cp is None and closes:
        cp = closes[-1]
    pp = _safe_num(info.get("regularMarketPreviousClose"))
    if pp is None and len(closes) > 1:
        pp = closes[-2]
    chg = _safe_num(info.get("regularMarketChange"))
    pct = _safe_num(info.get("regularMarketChangePercent"))
    if chg is None and cp is not None and pp:
        chg = cp - pp
    if pct is None and chg is not None and pp:
        pct = chg / pp * 100.0
    dh = _safe_num(info.get("regularMarketDayHigh"))
    if dh is None:
        dh = high
    dl = _safe_num(info.get("regularMarketDayLow"))
    if dl is None:
        dl = low
    return {"price": cp, "prev": pp, "change": chg, "pct": pct,
            "dayHigh": dh, "dayLow": dl, "volume": vol}

def build_overview_price_cards(data, info, sym):
    """Display strings for the Overview header cards (Current Price / Change /
    Day High / Day Low / Volume) from live_price_numbers(). Missing values
    render 'N/A', never 'nan'."""
    n = live_price_numbers(data, info)
    chg, pct, vol = n["change"], n["pct"], n["volume"]
    if chg is not None and pct is not None:
        change_txt = f"{chg:+.2f} ({pct:+.2f}%)"
    elif chg is not None:
        change_txt = f"{chg:+.2f}"
    elif pct is not None:
        change_txt = f"({pct:+.2f}%)"
    else:
        change_txt = "N/A"
    return {"price": _fmt_money(n["price"], sym), "change": change_txt,
            "change_val": chg if chg is not None else (pct if pct is not None else 0.0),
            "dayHigh": _fmt_money(n["dayHigh"], sym), "dayLow": _fmt_money(n["dayLow"], sym),
            "volume": (f"{vol / 1e6:.2f}M" if vol is not None else "N/A")}

def indian_grouping(n):
    """Whole number with Indian digit grouping (thousands, then lakhs and
    crores in pairs): 1600764 -> '16,00,764'."""
    s = str(int(round(abs(float(n)))))
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ("-" if float(n) < 0 else "") + ",".join(parts + [tail])

def _fmt_market_cap(v, india):
    """Rs16,00,764 Cr / $3.19T style market-cap label (Indian caps in crores
    with Indian digit grouping - never 'Rs16.01T')."""
    f = _safe_num(v)
    if not f:
        return "N/A"
    if india:
        return f"Rs{indian_grouping(f / 1e7)} Cr" if f >= 1e7 else f"Rs{f / 1e5:,.1f} lakh"
    return (f"${f / 1e12:.2f}T" if f >= 1e12 else
            f"${f / 1e9:.2f}B" if f >= 1e9 else f"${f / 1e6:.1f}M")

def format_debt_equity(v):
    """Debt/Equity as a ratio: every source reports it on a PERCENT scale
    (44.57 = debt is 0.45x of equity); '44.57' on screen read like 44 times."""
    f = _safe_num(v)
    return f"{f / 100.0:.2f}x" if f is not None else "N/A"

def rank_ticker_matches(db, query, limit=15):
    """Rank ticker_db entries for the analyze search box. Order:
    exact symbol > ticker-prefix (scrip-code prefix for digit queries) >
    name-word-start > name substring > ticker substring. Quality nudges:
    NSE EQ series and BSE A-group float to the top of ties. Returns
    [(ticker, meta), ...] ready to render."""
    q = (query or "").strip().upper()
    if not q:
        return []
    digit_q = q.replace(".", "").isdigit()
    scored = []
    for ticker, meta in (db or {}).items():
        meta = meta or {}
        name = (meta.get("name") or "").upper()
        base = ticker.split(".")[0]
        if ticker == q or base == q:
            score = 200
        elif ticker.startswith(q):
            score = 150 if digit_q else 120    # "5003" should lead to 500325.BO
        elif base.startswith(q):
            score = 110
        elif name.startswith(q):
            score = 75                          # 'cin' -> Cintas Corporation
        elif any(w.startswith(q) for w in name.split()):
            score = 70
        elif q in name:
            score = 40
        elif q in ticker:
            score = 30
        else:
            continue
        # Quality nudges are PENALTIES on the weaker Indian listings, not
        # bonuses for NSE EQ / BSE A: as bonuses, US companies (no series, no
        # group) lost every tie and 'med' buried MEDP under ten Indian MED*s.
        grp = (meta.get("group") or "").upper()
        ser = (meta.get("series") or "").upper()
        if ser and ser != "EQ":
            score -= 5
        if ticker.endswith(".BO"):
            score -= 0 if grp == "A" else 3 if grp in ("T", "B") else 5
        scored.append((score, ticker, meta))
    # ties: the shorter symbol is the closer match ('med' -> MEDP before MEDIASSIST.NS)
    scored.sort(key=lambda x: (-x[0], len(x[1].split('.')[0]), x[1]))
    out = []
    for score, ticker, meta in scored:
        out.append((ticker, meta))
        if len(out) >= limit:
            break
    return out

# ---------- UI helpers ----------
def currency_symbol(ticker: str) -> str:
    return "Rs" if ".NS" in ticker or ".BO" in ticker else "$"

_PCT_METRICS = {"Profit Margin", "ROE", "ROA", "Revenue Growth", "Earnings Growth",
                "Dividend Yield", "Payout Ratio"}

_RATIO_METRICS = {"P/E Ratio", "Forward P/E", "P/B Ratio", "PEG Ratio", "Current Ratio",
                  "Debt/Equity", "Quick Ratio", "Beta"}

def format_metric(name, value):
    """Fundamental-tab formatter keyed on the metric, not the magnitude
    (by magnitude, Beta 0.85 read '85.00%' and a 150% revenue growth '1.50').
    Anything else (Sector, Industry, Country) is shown as text."""
    if name == "Debt/Equity":
        return format_debt_equity(value) if _safe_num(value) is not None else \
            ("N/A" if value in (None, "", "N/A") else str(value))
    if name not in _PCT_METRICS and name not in _RATIO_METRICS:
        return "N/A" if value in (None, "N/A") else str(value)
    f = _safe_num(value)
    if f is None:
        return "N/A" if value in (None, "", "N/A") else str(value)
    return f"{f * 100:.2f}%" if name in _PCT_METRICS else f"{f:.2f}"

def _yf_info_normalized(info):
    """yfinance's .info reports dividendYield in PERCENT (KO 2.41 = 2.41%)
    while every other source in the app (Yahoo v7 / quoteSummary,
    screener.in) uses a FRACTION (0.0241). Convert to the fraction scale;
    the always-fraction trailingAnnualDividendYield is the cross-check, so
    an older yfinance that still returns a fraction is left alone."""
    info = dict(info or {})
    dy = _safe_num(info.get("dividendYield"))
    if dy is not None:
        tady = _safe_num(info.get("trailingAnnualDividendYield"))
        if tady is None or abs(dy / 100.0 - tady) <= abs(dy - tady):
            info["dividendYield"] = dy / 100.0
    return info

def format_number(value, currency="$"):
    if value == "N/A" or value is None:
        return "N/A"
    try:
        value = float(value)
        if value >= 1e12:
            return f"{currency}{value / 1e12:.2f}T"
        if value >= 1e9:
            return f"{currency}{value / 1e9:.2f}B"
        if value >= 1e6:
            return f"{currency}{value / 1e6:.2f}M"
        return f"{currency}{value:,.0f}"
    except Exception:
        return str(value)

def cagr(vals, years=None):
    """Compound yearly growth between the oldest and newest of yearly values
    (oldest first), over the last `years` years when given. None when there are
    fewer than 2 points or either end is not positive (a loss year has no CAGR)."""
    vals = [v for v in (vals or []) if v is not None]
    if years:
        vals = vals[-(years + 1):]
    if len(vals) < 2 or vals[0] <= 0 or vals[-1] <= 0:
        return None
    return (vals[-1] / vals[0]) ** (1.0 / (len(vals) - 1)) - 1.0

def multiyear_extras(revenue=None, net_income=None, fcf=None, assets=None, ebitda=None, scale=1.0):
    """The Multibagger screen's multi-year figures from yearly series (oldest
    first; money in units * scale): up to 5-year sales / profit growth, latest
    and 3-year free cash flow, and 3-year asset vs operating-profit growth."""
    out = {}
    for key, series in (("salesGrowth5y", revenue), ("profitGrowth5y", net_income)):
        g = cagr(series, 5)
        if g is not None:
            out[key] = round(g, 4)
            out["growthYears"] = min(5, len([v for v in series if v is not None]) - 1)
    f = [v for v in (fcf or []) if v is not None]
    if f:
        out["fcfLatest"] = f[-1] * scale
        out["fcf3y"] = sum(f[-3:]) * scale
    for key, series in (("assetGrowth3y", assets), ("ebitdaGrowth3y", ebitda)):
        g = cagr(series, 3)
        if g is not None:
            out[key] = round(g, 4)
    return out
