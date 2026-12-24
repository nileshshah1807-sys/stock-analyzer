"""Shareholding pattern (India, screener.in) and US ownership + 13F quarterly history."""
from __future__ import annotations
import csv
import datetime
import html
import io
import json
import os
import random
import re
import time
import urllib.request
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from stock_analyzer.config import CACHE_DIR, USER_AGENTS
from stock_analyzer.storage import write_json_atomic
from stock_analyzer.logsetup import log
from stock_analyzer.sources.sec import SEC_CONTACT, sec_cusip
from stock_analyzer.sources.yahoo import _yahoo_quote_session, _yf_quote_session
from stock_analyzer.utils import _http_get

def fetch_shareholding_india(symbol, cross=None):
    """Quarterly SHAREHOLDING PATTERN for an Indian stock from screener.in's
    company page (section id='shareholding', first table = quarterly).
    Returns {"quarters": [...oldest..newest], "rows": {promoters/fii/dii/
    government/public: [floats]}, "holders": [ints], "source": url} - the
    same shape the Shareholding tab renders. {} when unreachable or not an
    Indian ticker. A BSE scrip resolves to its NSE twin via the ISIN cross map
    when dual-listed, else to its own scrip code (screener indexes both)."""
    sym = str(symbol or "").upper().strip()
    if sym.endswith(".NS"):
        sym = sym[:-3]
    elif sym.endswith(".BO"):
        # the NSE twin when dual-listed; screener also answers under the BSE
        # scrip code, which is all a BSE-only company has
        sym = ((cross or {}).get("bse_to_nse", {}) or {}).get(sym[:-3]) or sym[:-3]
    if not sym or not re.match(r"^[A-Z0-9\-&]{2,25}$", sym):
        return {}
    html_txt = None
    for suffix in ("consolidated/", ""):
        url = f"https://www.screener.in/company/{urllib.parse.quote(sym)}/{suffix}"
        raw = _http_get(url, timeout=20, referer="https://www.screener.in/")
        if raw and 'id="shareholding"' in raw:
            html_txt, src = raw, url
            break
    if not html_txt:
        return {}
    i = html_txt.find('id="shareholding"')
    seg = html_txt[i:i + 30000]
    tbl = re.search(r"<table[^>]*>(.*?)</table>", seg, re.S)
    if not tbl:
        return {}
    trs = re.findall(r"<tr[^>]*>(.*?)</tr>", tbl.group(1), re.S)
    if not trs:
        return {}
    def cells(tr):
        out = []
        for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S):
            t = re.sub(r"<[^>]+>", "", c)
            out.append(html.unescape(t).replace("\xa0", " ").replace("+", "").strip())
        return out
    hdr = cells(trs[0])
    quarters = [h for h in hdr if h and ("20" in h or "19" in h)]
    def num(t):
        t = t.replace("%", "").replace(",", "").strip()
        try:
            return float(t)
        except Exception:
            return None
    rows, holders = {}, []
    for tr in trs[1:]:
        cs = cells(tr)
        if not cs:
            continue
        label = re.sub(r"\s+", " ", cs[0])
        vals = cs[-len(quarters):] if quarters else cs[1:]
        key = label.upper()
        if key.startswith("PROMOTER"):
            rows["promoters"] = [num(v) for v in vals]
        elif key.startswith("FII") or "FOREIGN" in key:
            rows["fii"] = [num(v) for v in vals]
        elif key.startswith("DII") or "DOMESTIC" in key:
            rows["dii"] = [num(v) for v in vals]
        elif key.startswith("GOVERNMENT"):
            rows["government"] = [num(v) for v in vals]
        elif key.startswith("PUBLIC"):
            rows["public"] = [num(v) for v in vals]
        elif "SHAREHOLDER" in key:
            holders = [num(v) for v in vals]
    if not rows.get("promoters") and not rows.get("fii"):
        return {}
    return {"quarters": quarters, "rows": rows, "holders": holders,
            "source": src, "symbol": sym}

def fetch_shareholding_us(ticker):
    """US ownership intelligence from Yahoo's quoteSummary v10 (own cookie +
    crumb session - no yfinance .info crumb storms). Pulls the
    majorHoldersBreakdown (insider/institution %), institutionOwnership and
    fundOwnership top-holder lists WITH the quarter each entry is dated
    (reportDate) and its pct change vs the prior 13F, so the last ~4 reported
    quarters are visible per holder. {} on failure."""
    try:
        opener, crumb = _yahoo_quote_session()
    except Exception:
        return {}
    if not crumb or opener is None:   # handshake failed - quote(None) would raise below
        return {}
    mods = ("majorHoldersBreakdown,institutionOwnership,fundOwnership,insiderHolders,"
            "netSharePurchaseActivity,insiderTransactions")
    r = None
    for attempt in range(2):
        url = (f"https://query{random.randint(1, 2)}.finance.yahoo.com/v10/finance/"
               f"quoteSummary/{urllib.parse.quote(str(ticker).upper().strip())}"
               f"?modules={mods}&crumb={urllib.parse.quote(crumb)}")
        # the session's own UA: Yahoo binds its cookies to the User-Agent that
        # got them, and a different (random) one is answered with 401
        req = urllib.request.Request(url, headers={
            "User-Agent": _yf_quote_session.get("ua") or USER_AGENTS[0],
            "Accept": "application/json", "Referer": "https://finance.yahoo.com/"})
        try:
            data = json.loads(opener.open(req, timeout=20).read().decode("utf-8", "replace"))
            r = ((data.get("quoteSummary") or {}).get("result") or [{}])[0]
            break
        except Exception as e:
            if attempt == 0 and getattr(e, "code", None) in (401, 403, 999):
                try:   # stale crumb: one fresh handshake, then retry
                    opener, crumb = _yahoo_quote_session(force=True)
                except Exception:
                    return {}
                if crumb and opener is not None:
                    continue
            return {}
    if not isinstance(r, dict):
        return {}
    def rawv(d, k, dk="fmt"):
        v = (d or {}).get(k)
        return v.get(dk) if isinstance(v, dict) else None
    mh = r.get("majorHoldersBreakdown", {}) or {}
    out = {"insiders_pct": rawv(mh, "insidersPercentHeld"),
           "institutions_pct": rawv(mh, "institutionsPercentHeld"),
           "float_inst_pct": rawv(mh, "institutionsFloatPercentHeld"),
           "institutions_count": rawv(mh, "institutionsCount"),
           "institutions": [], "funds": []}
    def slot(mod, dest):
        items = ((r.get(mod, {}) or {}).get("ownershipList") or [])
        for h in items:
            row = {"name": h.get("organization"),
                   "pct": rawv(h, "pctHeld"),
                   "change": rawv(h, "pctChange"),
                   "date": rawv(h, "reportDate"),
                   "position": rawv(h, "position")}
            out[dest].append(row)
    slot("institutionOwnership", "institutions")
    slot("fundOwnership", "funds")
    # Insiders 1Y: open-market purchases minus sales over the last 365 days,
    # vs the insiders' holding a year ago (grants / exercises / gifts ignored).
    # shortcut: Yahoo lists the latest ~150 transactions, so a very active
    # insider book can cover less than a year - read Form 4s if that matters.
    total = ((r.get("netSharePurchaseActivity") or {}).get("totalInsiderShares") or {}).get("raw")
    tx = (r.get("insiderTransactions") or {}).get("transactions") or []
    cut, net = time.time() - 365 * 86400, 0.0
    for t in tx:
        if ((t.get("startDate") or {}).get("raw") or 0) < cut:
            continue
        txt, sh = str(t.get("transactionText") or ""), (t.get("shares") or {}).get("raw") or 0
        net += sh if txt.startswith("Purchase") else -sh if txt.startswith("Sale") else 0
    out["insiders_1y"] = f"{net / (total - net) * 100:+.2f}%" if tx and total and total > net else None
    if not out["insiders_pct"] and not out["institutions"] and not out["funds"]:
        return {}
    return out

# --- US 13F quarterly history (per-holder, last 4 quarters) ---------------
# Verified EDGAR CIKs of the biggest 13F managers (checked live against
# data.sec.gov submissions): every entry confirmed to be an ACTIVE 13F-HR
# filer. Yahoo ownership names are normalized and matched against these keys.
# Values are int, or a CIK tuple. Tuple forms:
#   (A, B, ...)              - "current filer wins": the manager MOVED its 13F
#                              reporting to a new CIK (BlackRock: 1364742 ->
#                              2012383, from the Q3-2024 report); A has modern
#                              quarters, B (legacy) only older history.
#   ("nt", PARENT, child...) - "13F notice": the parent's positions are now
#                              reported BY these subsidiaries (Vanguard Group,
#                              from Q1-2026, files 13F-NT listing 10 manager
#                              CIKs); each covered quarter is the SUM of the
#                              children, older quarters stay at the parent.
_MANAGER_CIK = {
    "BLACKROCK": (2012383, 1364742), "ISHARES": (2012383, 1364742),
    "VANGUARD": ("nt", 102909, 2100119, 2100121, 1811242, 1680208, 933478,
                 1550100, 1767306),
    "STATE STREET": 93751, "SPDR": 93751,
    "FMR": 315066, "FIDELITY": 315066,
    "GEODE": 1214717,
    "MORGAN STANLEY": 895421,
    "JPMORGAN": 19617,
    "NORTHERN TRUST": 73124,
    "BANK OF NEW YORK": 1390777, "BNY": 1390777,
    "GOLDMAN SACHS": 886982,
    "AMERIPRISE": 820027,
    "INVESCO": 914208,
    "BANK OF AMERICA": 70858,
    "WELLS FARGO": 72971,
    "CITIGROUP": 831001,
    "UBS": 1610520,
    "CITADEL": 1423053,
    "RENAISSANCE": 1037389,
    "MILLENNIUM": 1273087,
    "POINT72": 1603466,
    "D. E. SHAW": 1009207, "DE SHAW": 1009207,
    "SOROS": 1029160,
}

# Subsidiaries Yahoo lists by their own name that file their own 13F-HR only
# since the parent's 13F-NT handoff (names checked on data.sec.gov,
# 2026-11-07). Their row shows their own filings; a year ago the parent
# reported the whole group, so their 1Y change is the group's.
_NT_SUBSIDIARY = {"VANGUARD CAPITAL MANAGEMENT": 2100119, "VANGUARD PORTFOLIO MANAGEMENT": 2100121}

_SH_13F_CACHE = {}

_SH_13F_TTL = 12 * 3600

def _manager_cik_for(name):
    """Match a Yahoo holder name to a verified 13F filer CIK. When a manager
    switched reporting CIKs (BlackRock moved 1364742 -> 2012383 in Nov 2024)
    this returns the manager's PRIMARY entry (current filer / 13F-NT parent)."""
    ciks = _manager_ciks_for(name)
    return ciks[0] if ciks else None

def _manager_ciks_for(name):
    """All verified filer CIKs for a Yahoo holder name, primary filer first.
    A leading "nt" marker in the map (13F-notice parent + subsidiaries) is
    stripped - it is a mode flag, not a CIK."""
    n = str(name or "").upper()
    for key, cik in _MANAGER_CIK.items():
        if len(key) <= 4:
            hit = re.search(rf"\b{re.escape(key)}\b", n)
        else:
            hit = key in n
        if hit:
            if isinstance(cik, tuple):
                vals = [c for c in cik if isinstance(c, int)]
                return vals
            return [cik]
    return []

def _manager_mode_for(name):
    """Merge mode for a holder: "nt" when the manager's positions are now
    reported by subsidiary 13F filers (sum children per covered quarter);
    "first" otherwise (first CIK with a period wins)."""
    n = str(name or "").upper()
    for key, cik in _MANAGER_CIK.items():
        if len(key) <= 4:
            hit = re.search(rf"\b{re.escape(key)}\b", n)
        else:
            hit = key in n
        if hit:
            if isinstance(cik, tuple) and cik and isinstance(cik[0], str):
                return cik[0]
            return "first"
    return "first"

def fetch_us_13f_history(ticker, holder_names, max_managers=6):
    """True 4-quarter per-holder 13F position history for a US stock.

    Layered sources:
      1) 13f.info public JSON mirroring SEC EDGAR 13F information tables:
         /search/autocomplete?q=NVDA (HTML) -> CUSIP (67066G104), then
         /data/manager/{cik}/cusip/{cusip} -> rows [ [period, filing], value_k,
         pct, shares, opt, filed, [fy, q] ] (duplicates = share classes /
         voting splits -> AGGREGATED per period). A manager that moved its 13F
         reporting to a new filer CIK (BlackRock: 1364742 -> 2012383, from the
         Q3-2024 report) has modern quarters under the new CIK and history
         under the old one - both are merged, the CURRENT filer winning any
         overlapping period.
      2) SEC EDGAR direct top-up: when a manager's freshest quarter on the
         mirror lags the consensus (mirror ingest lag), the missing quarters
         are read from that filer's own 13F-HR information-table XML on
         data.sec.gov / www.sec.gov.
    Returns {"cusip": str, "holders": [{name, cik, quarters:{period:{shares,
    value_k}}, latest}], "periods": [...newest first], "skipped": [...],
    "stale": [...]}. Cached 12h. {} on total failure."""
    tkr = str(ticker or "").upper().strip()
    names = [n for n in (holder_names or []) if n][:12]
    if not tkr or not names:
        return {}
    ck = (tkr, tuple(names[:max_managers]))
    ent = _SH_13F_CACHE.get(ck)
    if ent and time.time() - ent.get("ts", 0) < _SH_13F_TTL:
        return ent["data"]
    H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    EH = {"User-Agent": SEC_CONTACT["ua"]}  # SEC requires a declared contact (Settings)
    def jget(url, hdr=None, timeout=25):
        raw = urllib.request.urlopen(urllib.request.Request(url, headers=hdr or H), timeout=timeout).read()
        return json.loads(raw.decode("utf-8", "replace"))
    def xget(url, timeout=60):
        return urllib.request.urlopen(urllib.request.Request(url, headers=EH), timeout=timeout).read().decode("utf-8", "replace")
    def mirror_periods(cik, cusip):
        """13f.info per-period aggregate for one filer CIK x CUSIP.
        Rows carry their filing slug: share-class / voting splits INSIDE one
        filing share a slug and must be summed, but a quarter re-filed under a
        NEW slug (13F-HR/A restatement / corrected re-submission) REPLACES the
        old filing - summing across slugs double-counts (JPM's Q3-2025 read
        977M shares instead of the true 488M). Keep the latest-filed slug per
        quarter."""
        d = jget(f"https://13f.info/data/manager/{cik:010d}/cusip/{cusip}")
        by_period = {}
        for r in d.get("data") or []:
            try:
                by_period.setdefault(r[0][0], []).append(r)
            except Exception:
                continue
        agg = {}
        for per, rs in by_period.items():
            latest_filed = max(str(r[5] or "") for r in rs)
            slugs = {r[0][1] for r in rs if str(r[5] or "") == latest_filed}
            a = {"value_k": 0.0, "shares": 0.0}
            for r in rs:
                if r[0][1] not in slugs:
                    continue
                try:
                    a["value_k"] += float(r[1] or 0)    # value $000
                    a["shares"] += float(r[3] or 0)     # shares
                except Exception:
                    continue
            agg[per] = a
        return agg
    def edgar_recent_13f(cik):
        """[(reportDate, accession)] of the filer's 13F-HR filings, newest first."""
        try:
            d = jget(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", hdr=EH)
        except Exception:
            return []
        rec = ((d or {}).get("filings") or {}).get("recent") or {}
        forms = rec.get("form") or []
        out = []
        for i, f in enumerate(forms):
            if str(f).upper() == "13F-HR":
                try:
                    out.append((str((rec.get("reportDate") or [])[i]),
                                str((rec.get("accessionNumber") or [])[i])))
                except Exception:
                    continue
        out.sort(reverse=True)
        return out
    def edgar_period_shares(cik, cusip, period):
        """CUSIP share count per the filer's own 13F-HR information-table XML
        on SEC EDGAR for one quarter-end. None on failure."""
        acc = None
        for rep, a in edgar_recent_13f(cik)[:12]:
            if rep == period:
                acc = a
                break
        if not acc:
            return None
        base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}"
        try:
            idx = jget(base + "/index.json", hdr=EH)
            fnames = [str(it.get("name") or "") for it in
                      (idx.get("directory") or {}).get("item") or []]
        except Exception:
            return None
        cands = [n for n in fnames if n.lower().endswith(".xml") and "primary" not in n.lower()]
        cands.sort(key=lambda n: 0 if "info" in n.lower() else 1)
        for fn in cands[:3]:
            try:
                xml = xget(f"{base}/{fn}")
            except Exception:
                continue
            if "cusip" not in xml.lower():
                continue
            xml2 = re.sub(r"<(/?)[A-Za-z0-9_]+:", r"<\1", xml)
            shar = 0.0
            for b in re.findall(r"<infoTable>(.*?)</infoTable>", xml2, re.S):
                m = re.search(r"<cusip>\s*([A-Za-z0-9]+)\s*</cusip>", b, re.I)
                if not m or m.group(1).upper() != cusip.upper():
                    continue
                s = re.search(r"<sshPrnamt>\s*([\d,]+)\s*</sshPrnamt>", b, re.I)
                if s:
                    shar += float(s.group(1).replace(",", ""))
            if shar > 0:
                return shar
        return None
    out = {"holders": [], "skipped": [], "stale": [], "periods": []}
    try:
        try:
            page = urllib.request.urlopen(urllib.request.Request(
                f"https://13f.info/search/autocomplete?q={urllib.parse.quote(tkr)}", headers=H),
                timeout=25).read().decode("utf-8", "replace")
        except Exception:
            page = ""
        # the search drop-down (HTML): [(cusip, "NVDA - NVIDIA Corporation"), ...]
        cusips = re.findall(r'href="/cusip/(\w+)">\s*<div[^>]*>\s*<div[^>]*>\s*([^<]*?)\s*</div>', page)
        # the hit whose ticker part matches exactly (not a leveraged ETF on it); else SEC's own
        # 13G filings (13f.info moved its search in Nov 2026 and blanked every 1Y column); else the first hit
        cusip = (next((c for c, label in cusips
                       if label.split(" ")[0].upper().replace(".", "-") == tkr.replace(".", "-")), None)
                 or sec_cusip(tkr) or (cusips[0][0] if cusips else None))
        if not cusip:
            return out   # not cached: the search may be back on the next try
        out["cusip"] = cusip
        periods = set()
        done = 0
        for nm in names:
            if done >= max_managers:
                out["skipped"].append(nm)
                continue
            ciks = _manager_ciks_for(nm)
            if not ciks:
                out["skipped"].append(nm)
                continue
            mode = _manager_mode_for(nm)
            parts = []                        # (cik, per-period agg) with data
            for cik in ciks:
                try:
                    sub = mirror_periods(cik, cusip)
                except Exception:
                    sub = {}
                if sub:
                    parts.append((cik, sub))
                time.sleep(0.3)               # politeness toward the mirror
            agg = {}
            if mode == "nt" and len(parts) > 1:
                # 13F-NT notice manager (Vanguard Group since Q1-2026): the
                # parent's holdings are reported BY subsidiary filers now, so a
                # covered quarter is the SUM of the children; older quarters
                # come from the parent's own filings. Where both cover a
                # quarter (a child also had a small legacy 13F of its own),
                # keep the LARGER - pre-handoff the parent's full table dwarfs
                # the child's sliver (that check once collapsed Vanguard's
                # pre-2026 history from 2.27 BILLION shares to 4 million).
                child_periods = set()
                for _, sub in parts[1:]:
                    child_periods.update(sub.keys())
                for per in sorted(child_periods | set(parts[0][1].keys())):
                    c_sum = None
                    if per in child_periods:
                        v_sum, s_sum, has_val = 0.0, 0.0, False
                        for _, sub in parts[1:]:
                            cell = sub.get(per)
                            if cell:
                                s_sum += cell.get("shares") or 0.0
                                if cell.get("value_k") is not None:
                                    v_sum += cell["value_k"]
                                    has_val = True
                        c_sum = {"value_k": v_sum if has_val else None,
                                 "shares": s_sum}
                    parent_cell = parts[0][1].get(per)
                    if parent_cell and c_sum and c_sum.get("shares"):
                        agg[per] = (dict(parent_cell) if
                                    (parent_cell.get("shares") or 0) >= c_sum["shares"] else c_sum)
                    elif c_sum:
                        agg[per] = c_sum
                    elif parent_cell:
                        agg[per] = dict(parent_cell)
            else:
                # plain filer, or current-filer migration (BlackRock): the
                # first CIK with a period wins; the legacy CIK fills the older
                # quarters the new filer never reported.
                for _, sub in parts:
                    for per, vals in sub.items():
                        if per not in agg:
                            agg[per] = dict(vals)
            if not agg:
                out["skipped"].append(nm)
                continue
            done += 1
            sub = next((c for k, c in _NT_SUBSIDIARY.items() if k in nm.upper()), None)
            own = dict(parts).get(sub) if mode == "nt" and sub else None
            if own:   # its own filings - showing the group's total under its name overstated it ~4x
                h = {"name": nm, "cik": sub, "ciks": [sub], "quarters": {p: dict(v) for p, v in own.items()},
                     "latest": max(own), "group": agg, "group_cik": ciks[0]}
            else:
                h = {"name": nm, "cik": ciks[0], "ciks": [c for c, _ in parts], "quarters": agg, "latest": max(agg)}
            out["holders"].append(h)
            periods.update(h["quarters"].keys())
        out["periods"] = sorted(periods, reverse=True)
        # SEC EDGAR direct top-up (two uses below), capped so one click can't
        # turn into a download storm (each info table is up to ~25 MB).
        edgar_calls = [0]
        def edgar_sum(ciks, cusip, per):
            tot, hit = 0.0, False
            for cik2 in ciks:
                if edgar_calls[0] >= 8:
                    break
                edgar_calls[0] += 1
                time.sleep(0.5)               # SEC fair-access pacing
                try:
                    sh = edgar_period_shares(cik2, cusip, per)
                except Exception:
                    sh = None
                if sh:
                    tot += sh
                    hit = True
            return tot if hit else None
        # Freshness: a holder whose newest mirrored quarter lags the consensus
        # is ingested late (BlackRock's giant filings do this) - read the
        # missing quarters straight from SEC EDGAR instead of showing old data.
        if len(out["holders"]) >= 2:
            fresh = max(h["latest"] for h in out["holders"])
            for h in out["holders"]:
                if h["latest"] >= fresh:
                    continue
                for p in [p for p in out["periods"] if p > h["latest"]][:2]:
                    sh = edgar_sum(h.get("ciks") or [h["cik"]], cusip, p)
                    if sh:
                        h["quarters"][p] = {"value_k": None, "shares": sh}
                        periods.add(p)
                if h["quarters"]:
                    h["latest"] = max(h["quarters"])
            out["periods"] = sorted(periods, reverse=True)
            out["stale"] = [h["name"] for h in out["holders"]
                            if h["latest"] < fresh]
            # Gap-fill: the mirror sometimes skips a middle quarter of a filer
            # (Morgan Stanley's NVDA rows missed Q1-2026 entirely); pull those
            # from EDGAR too so the 4-quarter window reads complete. Only for
            # holders already inside the freshest window - never for stale ones.
            want = out["periods"][:4]
            for h in out["holders"]:
                if not want or h["latest"] < want[-1]:
                    continue
                for p in [p for p in want if p not in h["quarters"]][:2]:
                    sh = edgar_sum(h.get("ciks") or [h["cik"]], cusip, p)
                    if sh:
                        h["quarters"][p] = {"value_k": None, "shares": sh}
    except Exception:
        log.debug(f"13f history failed for {tkr}")
        if not out["holders"]:
            return out   # not cached: a network blip must not blank the table for 12h
    _SH_13F_CACHE[ck] = {"ts": time.time(), "data": out}
    return out

# --- US mutual fund / ETF 1-year change (SEC N-PORT) ----------------------
_SH_FUND_CACHE = {}

_SH_SERIES_MAP = {"ts": 0.0, "map": {}}

def _fund_key(name):
    return re.sub(r"[^A-Z0-9]", "", str(name or "").upper())

def _fund_series_map():
    """Normalized fund name -> SEC series ID, from SEC's investment-company
    series/class list (~8 MB CSV); 7-day disk cache. Keyed both as
    'TRUST' + 'SERIES' (Yahoo names funds 'VANGUARD INDEX FUNDS-Vanguard
    Total Stock Market Index Fund') and as the bare series name, which maps to
    None when two series share it (ambiguous - never guess a fund)."""
    now = time.time()
    if _SH_SERIES_MAP["map"] and now - _SH_SERIES_MAP["ts"] < 86400:
        return _SH_SERIES_MAP["map"]
    p = os.path.join(CACHE_DIR, "sec_fund_series.json")
    try:
        if os.path.exists(p) and now - os.path.getmtime(p) < 7 * 86400:
            with open(p) as f:
                data = json.load(f)
            _SH_SERIES_MAP.update(ts=os.path.getmtime(p), map=data)
            return data
    except Exception:
        pass
    data = {}
    year = datetime.date.today().year
    for y in (year, year - 1):   # a new year's file is published some weeks in
        try:
            req = urllib.request.Request(
                "https://www.sec.gov/files/investment/data/other/investment-company-series-class-"
                f"information/investment-company-series-class-{y}.csv",
                headers={"User-Agent": SEC_CONTACT["ua"]})
            with urllib.request.urlopen(req, timeout=60) as resp:
                txt = resp.read().decode("utf-8-sig", "replace")
        except Exception:
            continue
        for row in csv.reader(io.StringIO(txt)):
            if len(row) < 6 or not row[4].startswith("S0"):
                continue
            data[_fund_key(row[2] + row[5])] = row[4]
            k = _fund_key(row[5])
            data[k] = row[4] if data.get(k, row[4]) == row[4] else None
        if data:
            break
    if not data:
        return _SH_SERIES_MAP["map"]
    _SH_SERIES_MAP.update(ts=now, map=data)
    try:
        write_json_atomic(p, data)
    except Exception:
        pass
    return data

def fetch_us_fund_1y(cusip, fund_names):
    """1-year change in each mutual fund / ETF's position in one CUSIP, from
    the fund's own SEC N-PORT filings: its newest public NPORT-P vs the one
    filed about a year before it. Returns {yahoo fund name: {shares, date,
    prior_shares, prior_date}} for funds matched to an SEC series;
    prior_shares None = the fund did not hold the stock a year ago. Cached
    12h. {} when nothing matched."""
    cusip = str(cusip or "").upper().strip()
    names = [n for n in (fund_names or []) if n][:10]
    if not re.match(r"^[A-Z0-9]{9}$", cusip) or not names:
        return {}
    ck = (cusip, tuple(names))
    ent = _SH_FUND_CACHE.get(ck)
    if ent and time.time() - ent["ts"] < _SH_13F_TTL:
        return ent["data"]
    def get(url):
        time.sleep(0.2)                       # SEC fair-access pacing
        req = urllib.request.Request(url, headers={"User-Agent": SEC_CONTACT["ua"]})
        return urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")
    def position(filing_href):
        """(report date, shares of the CUSIP or None) from one N-PORT filing."""
        xml = get(filing_href.rsplit("/", 1)[0] + "/primary_doc.xml")
        shares = None
        for m in re.finditer(rf"<cusip>\s*{cusip}\s*</cusip>", xml, re.I):
            seg = xml[m.end():xml.find("</invstOrSec>", m.end())]
            b = re.search(r"<balance>\s*([\d.]+)\s*</balance>", seg)
            if b:
                shares = (shares or 0.0) + float(b.group(1))
        d = re.search(r"<repPdDate>\s*([\d-]+)", xml)
        return (d.group(1) if d else None), shares
    smap = _fund_series_map()
    def one(nm):
        """(name, row or None, failed) for one fund."""
        sid = smap.get(_fund_key(nm)) or (smap.get(_fund_key(nm.split("-", 1)[1])) if "-" in nm else None)
        if not sid:
            return nm, None, False
        try:
            atom = get("https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany"
                       f"&CIK={sid}&type=NPORT-P&dateb=&owner=include&count=12&output=atom")
            fl = []
            for e in re.findall(r"<entry>(.*?)</entry>", atom, re.S):
                t = re.search(r"<filing-type>\s*([^<]+?)\s*<", e)
                d = re.search(r"<filing-date>\s*([\d-]+)", e)
                h = re.search(r"<filing-href>\s*([^<]+?)\s*<", e)
                if t and d and h and t.group(1) == "NPORT-P":
                    fl.append((datetime.date.fromisoformat(d.group(1)), h.group(1)))
            fl.sort(reverse=True)
            if len(fl) < 2:
                return nm, None, False
            # filed ~60 days after period end, so a year between filings is a
            # year between reports
            target = fl[0][0] - datetime.timedelta(days=365)
            prior = min(fl[1:], key=lambda f: abs((f[0] - target).days))
            d1, s1 = position(fl[0][1])
            d0, s0 = position(prior[1])
        except Exception:
            return nm, None, True
        return nm, ({"shares": s1, "date": d1, "prior_shares": s0, "prior_date": d0} if s1 else None), False
    # 3 funds at a time: ~3x faster, still well inside SEC's 10 requests/s
    with ThreadPoolExecutor(max_workers=3) as ex:
        res = list(ex.map(one, names))
    out = {nm: row for nm, row, _ in res if row}
    failed = any(f for _, _, f in res)
    if out or not failed:   # a network blip must not blank the column for 12h
        _SH_FUND_CACHE[ck] = {"ts": time.time(), "data": out}
    return out

def us_one_year(ow):
    """1-year share-count pairs for the US ownership view, from the 13F
    (institutions) and N-PORT (funds) histories attached to `ow`:
    {"inst": {name: (now, year ago, span)}, "inst_total": (now, year ago),
     "funds": {name: (now, year ago, span)}, "funds_total": (now, year ago)}.
    A 13F pair compares the latest quarter with the same quarter a year
    earlier; span ' (group)' = a subsidiary filing on its own only since its
    parent's 13F notice, so the change is its whole group's. A fund's span
    is '' for a full year, else ' (6M)' etc. (shorter filing history).
    Totals add only holders with both numbers, count a filer once (two
    Yahoo names can map to one 13F filer or group) and leave out funds with
    a short span; (None, None) when nothing qualifies."""
    def total(pairs):
        both = [(a, b) for a, b in pairs if a and b]
        return (sum(a for a, _ in both), sum(b for _, b in both)) if both else (None, None)
    def year_pair(q):
        p = max(q) if q else None
        return ((q[p].get("shares"), (q.get(f"{int(p[:4]) - 1}{p[4:]}") or {}).get("shares"))
                if p else (None, None))
    inst, by_cik = {}, {}
    for h in (ow.get("h13f") or {}).get("holders") or []:
        pair, span, key = year_pair(h.get("quarters") or {}), "", h.get("cik")
        if pair[1] is None and h.get("group"):
            pair, span, key = year_pair(h["group"]), " (group)", h.get("group_cik")
        inst[h.get("name")] = (*pair, span)
        by_cik[key] = pair
    funds, full = {}, []
    for nm, f in (ow.get("hfund") or {}).items():
        span = ""
        try:
            days = (datetime.date.fromisoformat(f["date"]) - datetime.date.fromisoformat(f["prior_date"])).days
            span = f" ({round(days / 30.4)}M)" if days < 330 else ""
        except Exception:
            pass
        funds[nm] = (f.get("shares"), f.get("prior_shares"), span)
        if not span:
            full.append((f.get("shares"), f.get("prior_shares")))
    return {"inst": inst, "inst_total": total(by_cik.values()), "funds": funds, "funds_total": total(full)}

def fetch_us_holder_history(ticker, ow):
    """The 1-year history behind the US ownership view: the top institutions'
    SEC 13F positions, then the top mutual funds' / ETFs' SEC N-PORT
    positions (located by the CUSIP the 13F lookup found). Fund names are
    never matched to their parent's 13F. {"h13f": {...}, "hfund": {...}},
    each {} when its source failed."""
    names = [h.get("name") for h in (ow.get("institutions") or []) if h.get("name")]
    try:
        h13f = fetch_us_13f_history(ticker, names, max_managers=8) or {}
    except Exception:
        h13f = {}
    try:
        hfund = fetch_us_fund_1y(h13f.get("cusip"), [h.get("name") for h in ow.get("funds") or []])
    except Exception:
        hfund = {}
    return {"h13f": h13f, "hfund": hfund}
