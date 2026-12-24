"""Official symbol masters: nseindia.com, bseindia.com, nasdaqtrader.com (+ NASDAQ sectors)."""
from __future__ import annotations
import json
import os
import random
import time
import urllib.request
import urllib.parse
from stock_analyzer.config import CACHE_DIR, SYMBOL_MASTER_TTL, TICKER_RE, USER_AGENTS
from stock_analyzer.storage import write_json_atomic
from stock_analyzer.logsetup import log
from stock_analyzer.sources import symbols
from stock_analyzer.sources.india import _nse_quote_opener
from stock_analyzer.utils import _http_get

# ---------- Exchange scrip masters (nseindia.com / bseindia.com) ----------
# Official, exchange-published lists of every listed/active equity scrip.
# NSE: nseindia.com 'EQUITY_L.csv' (all listed equity symbols, EQ+BE series)
# BSE: bseindia.com List-of-Scrips API (all ACTIVE equity scrips, by BSE code)
# They are cached in CACHE_DIR/symbol_master.json and refreshed once a day in a
# background thread; if the exchanges are unreachable the built-in lists are
# used, so the app always works offline.
NSE_EQUITY_CSV_URLS = [
    "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
    "https://www1.nseindia.com/content/equities/EQUITY_L.csv",  # legacy mirror
]

NSE_SME_CSV_URLS = [
    "https://nsearchives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv",
]

# Index constituent lists carry the one thing the symbol lists lack: an
# INDUSTRY per company. Nifty Total Market = the ~750 largest NSE companies
# (Nifty 500 + Microcap 250); the Nifty 500 list is the fallback.
NSE_INDUSTRY_CSV_URLS = [
    "https://nsearchives.nseindia.com/content/indices/ind_niftytotalmarket_list.csv",
    "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv",
]

# Home-tab India movers: the members of the broadest liquid NSE index that
# downloads (name, constituents file).
NSE_HOME_INDEX_URLS = [
    ("NIFTY 200", "https://nsearchives.nseindia.com/content/indices/ind_nifty200list.csv"),
    ("NIFTY 100", "https://nsearchives.nseindia.com/content/indices/ind_nifty100list.csv"),
    ("NIFTY 50", "https://nsearchives.nseindia.com/content/indices/ind_nifty50list.csv"),
]

BSE_SCRIP_API = ("https://api.bseindia.com/BseIndiaAPI/api/ListofScripData/w"
                 "?Group=&Scripcode=&industry=&segment=Equity&status=Active")

NSE_SERIES = ("EQ", "BE", "SM")  # equity + trade-for-trade + SME (Emerge)

# Official US listed-stock directories (nasdaqtrader.com symbol directory):
# every NASDAQ-listed company + every NYSE/AMEX/Arca/Cboe/IEX-listed company.
US_LISTED_URLS = [
    ("https://www.nasdaqtrader.com/dynamic/symdir/nasdaqlisted.txt", "NASDAQ"),
    ("https://www.nasdaqtrader.com/dynamic/symdir/otherlisted.txt", "OTHER"),
]

# Skip lines whose Security Name marks a non-common-stock instrument:
# warrants/rights/units/notes/bonds/preferreds, closed-end FUNDS, TRUSTs and
# SPACs ("Acquisition Corp") - an investor-grade Top 20 must list COMPANIES.
_US_NAME_SKIP = ("WARRANT", " RIGHT", " UNIT", "NOTE", "DEBENTURE", "BOND",
                 "PREFERRED", "PREFERENCE", "%", " FUND", " TRUST",
                 "ACQUISITION", "CLOSED-END")

def _parse_nse_csv(text, default_series, meta_tag):
    """Parse an official NSE symbol-list CSV (works for both the main board
    EQUITY_L.csv and the Emerge SME_EQUITY_L.csv, whose headers differ).
    Returns (symbols, {symbol: name}, {symbol: meta})."""
    import csv
    from io import StringIO
    symbols, names, meta = set(), {}, {}
    for row in csv.DictReader(StringIO(text.lstrip("\ufeff")), skipinitialspace=True):
        row = {str(k).strip().upper().replace("_", " "): (v or "") for k, v in row.items() if k}
        sym = (row.get("SYMBOL") or "").strip().upper()
        series = (row.get("SERIES") or default_series).strip().upper() or default_series
        if sym in ("SYMBOL", ""):
            continue
        if series not in NSE_SERIES:
            continue
        if not TICKER_RE.match(sym):
            continue
        symbols.add(sym)
        comp = (row.get("NAME OF COMPANY") or "").strip()
        if comp:
            names[sym] = comp
        m = {"series": series}
        if meta_tag:
            m["listing"] = meta_tag
        isin = (row.get("ISIN NUMBER") or "").strip().upper()
        if isin:   # enables the NSE<->BSE cross-listed fundamentals backup
            m["isin"] = isin
        meta[sym] = m
    return symbols, names, meta

def _nse_download(url):
    """Download an NSE-owned file. Plain GET first; if the edge blocks it,
    retry through the cookie-carrying www.nseindia.com session (NSE's CDN
    increasingly demands the homepage cookie handshake). Returns text or None."""
    text = _http_get(url, timeout=15, referer="https://www.nseindia.com/",
                     accept="text/csv,text/plain,*/*")
    if text and "SYMBOL" in text[:400].upper():
        return text
    try:
        opener = _nse_quote_opener()
    except Exception:
        opener = None
    if opener is None:
        return None
    try:
        req = urllib.request.Request(url, headers={
            "User-Agent": random.choice(USER_AGENTS),
            "Accept": "text/csv,text/plain,*/*",
            "Referer": "https://www.nseindia.com/market-data/live-equity-market"})
        with opener.open(req, timeout=15) as resp:
            t = resp.read().decode("utf-8", errors="ignore")
        return t if "SYMBOL" in t[:400].upper() else None
    except Exception as e:
        log.debug(f"NSE archive fetch failed {url}: {e}")
        return None

def fetch_nse_industries():
    """{NSE symbol: industry} for the ~750 largest NSE companies, from the
    official Nifty Total Market constituents file. bseindia.com's scrip list
    stopped publishing an industry (every row is null since 2026), which left
    EVERY Indian stock without a sector label - no sector rules, no sector
    medians. {} on failure."""
    import csv
    from io import StringIO
    for url in NSE_INDUSTRY_CSV_URLS:
        text = _nse_download(url)
        if not text:
            continue
        out = {}
        try:
            for row in csv.DictReader(StringIO(text.lstrip("\ufeff")), skipinitialspace=True):
                row = {str(k).strip().upper(): (v or "").strip() for k, v in row.items() if k}
                sym, ind = row.get("SYMBOL", "").upper(), row.get("INDUSTRY", "")
                if sym and ind and TICKER_RE.match(sym):
                    out[sym] = ind
        except Exception:
            out = {}
        if out:
            return out
    return {}

def fetch_nse_index_members():
    """(index name, [NSE symbols]) of the index the Home tab's India movers
    are drawn from - today's official constituents, not a list frozen into
    the program. ('', []) on failure."""
    import csv
    from io import StringIO
    for name, url in NSE_HOME_INDEX_URLS:
        text = _nse_download(url)
        if not text:
            continue
        try:
            syms = []
            for row in csv.DictReader(StringIO(text.lstrip("\ufeff")), skipinitialspace=True):
                row = {str(k).strip().upper(): (v or "").strip() for k, v in row.items() if k}
                sym = row.get("SYMBOL", "").upper()
                if sym and TICKER_RE.match(sym) and row.get("SERIES", "EQ").upper() in NSE_SERIES:
                    syms.append(sym)
        except Exception:
            syms = []
        if len(syms) >= 20:
            return name, syms
    return "", []

def fetch_nse_master():
    """Official NSE masters from nseindia.com: the MAIN board symbol list
    (EQ + BE trade-for-trade series) plus every EMERGE (SME, series SM)
    listed company - i.e. ALL stocks listed on nseindia.com.
    Returns (symbols, {symbol: name}, {symbol: {series, listing, isin,
    industry}}); empty on failure."""
    text = None
    for url in NSE_EQUITY_CSV_URLS:
        text = _nse_download(url)
        if text:
            break
    if not text:
        return [], {}, {}
    symbols, names, meta = set(), {}, {}
    try:
        s, n, m = _parse_nse_csv(text, "EQ", "MAIN")
        symbols.update(s); names.update(n); meta.update(m)
    except Exception:
        return [], {}, {}
    if not symbols:
        return [], {}, {}
    # --- SME (Emerge) listed companies; a graduated SME already on the main
    #     board keeps its main-board entry ---
    sme_text = None
    for url in NSE_SME_CSV_URLS:
        sme_text = _nse_download(url)
        if sme_text:
            break
    if sme_text:
        try:
            s, n, m = _parse_nse_csv(sme_text, "SM", "SME")
            for sym in s:
                if sym not in symbols:
                    symbols.add(sym)
                    if sym in n:
                        names[sym] = n[sym]
                    meta[sym] = m[sym]
        except Exception:
            pass
    try:   # best-effort industry labels; a failure just leaves them off
        for sym, ind in fetch_nse_industries().items():
            if sym in meta:
                meta[sym]["industry"] = ind
    except Exception:
        pass
    return sorted(symbols), names, meta

def fetch_us_master():
    """Official US equity master from nasdaqtrader.com's symbol directory:
    every NASDAQ-listed company (nasdaqlisted.txt) plus every company listed
    on NYSE / NYSE American / NYSE Arca / Cboe BZX / IEX (otherlisted.txt).
    Operating companies only - ETFs, test issues, warrants, rights, units,
    notes/bonds and preferreds are excluded. Yahoo-style symbols ('BRK-B').
    Returns (symbols, {symbol: name}, {symbol: {exchange}}); empty on failure."""
    return _fetch_us_directory()[:3]

def _fetch_us_directory():
    """fetch_us_master() plus a 4th item: EVERY symbol in the directory before
    the stock filters (ETFs, funds, preferreds included). A built-in ticker
    missing from that list is no longer listed anywhere in the US (acquired,
    renamed, bankrupt) - the only reliable 'delisted' signal there is."""
    symbols, names, meta = set(), {}, {}
    listed = set()
    any_ok = False
    for url, kind in US_LISTED_URLS:
        text = _http_get(url, timeout=20, referer="https://www.nasdaqtrader.com/",
                         accept="text/plain,*/*")
        if not text or "|" not in text[:300]:
            # the website answers 503 to automated clients at times (seen
            # Nov 2026); Nasdaq's FTP server publishes the same files
            try:
                ftp = "ftp://ftp.nasdaqtrader.com/symboldirectory/" + url.rsplit("/", 1)[1]
                text = urllib.request.urlopen(ftp, timeout=40).read().decode("utf-8", "replace")
            except Exception:
                text = None
        lines = [l for l in (text or "").strip().splitlines() if l.strip()]
        if "|" not in (text or "")[:300] or len(lines) < 100:
            # BOTH files or nothing: a half list (NYSE only) replaced the full
            # cache once, and every NASDAQ company - AAPL, SEIC, MEDP, CTAS -
            # vanished from search and was even dropped as 'delisted'
            log.warning(f"US symbol directory {kind} unavailable - keeping the cached US list")
            return [], {}, {}, []
        header = [h.strip() for h in lines[0].split("|")]
        hidx = {h: i for i, h in enumerate(header)}
        def col(parts, name, default=""):
            i = hidx.get(name, -1)
            return parts[i].strip() if 0 <= i < len(parts) else default
        got = 0
        for line in lines[1:]:
            if line.startswith("File Creation Time"):
                continue
            parts = line.split("|")
            if len(parts) < 3:
                continue
            if col(parts, "Test Issue", "N") != "N":
                continue
            raw = col(parts, "Symbol") if kind == "NASDAQ" else col(parts, "ACT Symbol")
            sym = raw.replace("/", "-").replace(".", "-").strip().upper()
            if not sym or "$" in sym or not TICKER_RE.match(sym):
                continue
            listed.add(sym)
            if col(parts, "ETF", "N") != "N":
                continue
            nm = col(parts, "Security Name")
            unm = nm.upper()
            if any(w in unm for w in _US_NAME_SKIP):
                continue
            exch = "NASDAQ"
            if kind != "NASDAQ":
                exch = {"N": "NYSE", "A": "NYSE American", "P": "NYSE Arca",
                        "Z": "Cboe BZX", "V": "IEX"}.get(col(parts, "Exchange"),
                                                         "NYSE/Other")
            symbols.add(sym)
            if nm:
                names[sym] = nm
            meta[sym] = {"exchange": exch}
            got += 1
        if got:
            any_ok = True
    if not any_ok:
        return [], {}, {}, []
    try:   # best-effort sector labels; a failure just leaves them off
        secs = fetch_us_sectors()
    except Exception:
        secs = {}
    for sym, vals in secs.items():
        if sym in meta:
            sec, ind = vals[0], vals[1]
            if sec:
                meta[sym]["sector"] = sec
            if ind:
                meta[sym]["industry"] = ind
            if len(vals) > 2 and vals[2]:
                meta[sym]["mcap"] = vals[2]      # USD - ranks the Home-tab US universe
    return sorted(symbols), names, meta, sorted(listed)

US_SECTOR_URL = "https://api.nasdaq.com/api/screener/stocks?tableonly=true&download=true"

def fetch_us_sectors():
    """{symbol: (sector, industry, market cap USD or None)} for ~7,000
    US-listed stocks from NASDAQ's stock screener - ONE request. The
    nasdaqtrader.com directory has no sector column, and sector-relative
    scoring needs a label for the whole universe, not just the few stocks
    whose deep fundamentals are cached. {} on failure."""
    raw = _http_get(US_SECTOR_URL, timeout=30, referer="https://www.nasdaq.com/",
                    accept="application/json, text/plain, */*")
    if not raw:
        return {}
    try:
        rows = ((json.loads(raw).get("data") or {}).get("rows")) or []
    except Exception:
        return {}
    out = {}
    for r in rows:
        if not isinstance(r, dict):
            continue
        sym = str(r.get("symbol") or "").strip().upper().replace("/", "-").replace(".", "-")
        sec = str(r.get("sector") or "").strip()
        ind = str(r.get("industry") or "").strip()
        try:
            mcap = float(str(r.get("marketCap") or "").replace(",", "")) or None
        except Exception:
            mcap = None
        if sym and (sec or ind or mcap):
            out[sym] = (sec, ind, mcap)
    return out

def fetch_bse_master():
    """Official BSE ACTIVE equity scrip master from bseindia.com.
    Returns (numeric scrip codes, {code: scrip_name}, {code: meta}) where
    meta holds the official liquidity GROUP (A/B/T/X/XT/M/MT/... incl. SME),
    market cap, ISIN and the scrip ID ('sid', e.g. RELIANCE) - the symbol
    Yahoo Finance lists the scrip under (see sources/symbols.py); all empty
    on failure."""
    raw = _http_get(BSE_SCRIP_API, timeout=20, referer="https://www.bseindia.com/",
                    accept="application/json,*/*")
    if not raw:
        return [], {}, {}
    rows = []
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            rows = data
        elif isinstance(data, dict):
            for k in ("Table", "Data", "data", "result", "Answer"):
                if isinstance(data.get(k), list):
                    rows = data[k]
                    break
    except Exception:
        return [], {}, {}
    codes, names, meta = set(), {}, {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        code = str(row.get("SCRIP_CD") or row.get("Scrip_Code") or
                   row.get("scrip_cd") or row.get("Scripcode") or "").strip()
        if not code.isdigit():
            continue
        codes.add(code)
        nm = str(row.get("Scrip_Name") or row.get("SCRIP_NAME") or
                 row.get("Issuer_Name") or "").strip()
        if nm:
            names[code] = nm
        m = {}
        grp = str(row.get("GROUP") or "").strip().upper()
        if grp:
            m["group"] = grp
        mc = row.get("Mktcap")
        try:
            mc = float(str(mc).replace(",", ""))
            if mc > 0:
                m["mcap"] = mc
        except Exception:
            pass
        ind = str(row.get("INDUSTRY") or "").strip()
        if ind and ind.lower() != "null":
            m["industry"] = ind
        isin = str(row.get("ISIN_NUMBER") or "").strip().upper()
        if isin and isin.lower() != "null":   # NSE<->BSE cross-listing backup
            m["isin"] = isin
        sid = str(row.get("scrip_id") or row.get("SCRIP_ID") or "").strip().upper()
        if sid and sid.lower() != "null":
            m["sid"] = sid
        if m:
            meta[code] = m
    return sorted(codes), names, meta

def build_isin_cross_map(master):
    """Cross-listing map between the two official exchanges via ISIN:
    {'nse_to_bse': {NSE symbol: BSE code}, 'bse_to_nse': {BSE code: NSE sym}}.
    ~2,900 companies are listed on BOTH exchanges, so when nseindia.com
    hiccups the bseindia.com twin still supplies PE/EPS (and vice versa)."""
    bse_by_isin = {}
    for code, m in (master.get("bse_meta") or {}).items():
        isin = str((m or {}).get("isin") or "").strip().upper()
        if isin:
            bse_by_isin[isin] = str(code)
    nse_to_bse, bse_to_nse = {}, {}
    for sym, m in (master.get("nse_meta") or {}).items():
        isin = str((m or {}).get("isin") or "").strip().upper()
        if isin and isin in bse_by_isin:
            nse_to_bse[str(sym)] = bse_by_isin[isin]
            bse_to_nse[bse_by_isin[isin]] = str(sym)
    return {"nse_to_bse": nse_to_bse, "bse_to_nse": bse_to_nse}

def _symbol_master_path():
    return os.path.join(CACHE_DIR, "symbol_master.json")

def load_symbol_master_cache():
    """Cached masters only (no network). Always returns the 5-key dict."""
    try:
        p = _symbol_master_path()
        if os.path.exists(p):
            with open(p) as f:
                data = json.load(f)
            for k, default in (("nse", []), ("bse", []), ("us", []), ("us_listed", []),
                               ("nse_index", []), ("nse_index_name", ""),
                               ("nse_names", {}), ("bse_names", {}), ("us_names", {}),
                               ("bse_meta", {}), ("nse_meta", {}), ("us_meta", {}),
                               ("timestamp", 0)):
                data.setdefault(k, default)
            return data
    except Exception:
        pass
    return {"nse": [], "bse": [], "us": [], "us_listed": [], "nse_index": [],
            "nse_index_name": "", "nse_names": {},
            "bse_names": {}, "us_names": {}, "bse_meta": {}, "nse_meta": {},
            "us_meta": {}, "timestamp": 0}

def refresh_symbol_master(force=False):
    """Fetch the official lists when the cache is older than SYMBOL_MASTER_TTL
    (or force=True, e.g. a first run with no cache). A list that downloads
    successfully replaces the cached one; a failed side keeps its old cache.
    Returns (updated, master_dict)."""
    master = load_symbol_master_cache()
    now = time.time()
    # A cache written by an older build lacks fields the app now relies on;
    # it refetches ahead of the daily schedule to pick them up: ISINs (NSE<->
    # BSE cross-listing), BSE scrip IDs (Yahoo symbols), NSE industries
    # (sector rules), the raw US directory (delisted built-ins).
    def _some(meta, key):
        return any(str((v or {}).get(key) or "").strip() for v in (meta or {}).values())
    complete = bool(master.get("us")) and bool(master.get("us_listed")) \
        and _some(master.get("nse_meta"), "isin") and _some(master.get("bse_meta"), "isin") \
        and _some(master.get("bse_meta"), "sid") and _some(master.get("nse_meta"), "industry")
    fresh = now - master.get("timestamp", 0) < SYMBOL_MASTER_TTL
    have_any = bool(master.get("nse") or master.get("bse") or master.get("us"))
    if not force and fresh and have_any:
        if complete:
            return False, master
        # incomplete: retry - but not on every start while a source stays down
        if now - master.get("upgrade_try_ts", 0) < 6 * 3600:
            return False, master
    nse, nse_names, nse_meta = fetch_nse_master()
    bse, bse_names, bse_meta = fetch_bse_master()
    us, us_names, us_meta, us_listed = _fetch_us_directory()
    updated = False
    if nse:
        master["nse"] = nse
        master["nse_names"] = nse_names
        master["nse_meta"] = nse_meta
        updated = True
        try:   # Home-tab index members; a failure keeps the previous list
            idx_name, idx_syms = fetch_nse_index_members()
            if idx_syms:
                master["nse_index"], master["nse_index_name"] = idx_syms, idx_name
        except Exception:
            pass
    if bse:
        master["bse"] = bse
        master["bse_names"] = bse_names
        master["bse_meta"] = bse_meta
        updated = True
    if us:
        master["us"] = us
        master["us_names"] = us_names
        master["us_meta"] = us_meta
        master["us_listed"] = us_listed
        updated = True
    master["upgrade_try_ts"] = now
    if updated:
        master["timestamp"] = now
        symbols.register_master(master)
    try:
        write_json_atomic(_symbol_master_path(), master)
    except Exception:
        pass
    return updated, master
