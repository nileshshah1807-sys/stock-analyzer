"""SEC EDGAR access: declared contact (User-Agent) and the ticker -> CIK map."""
from __future__ import annotations
import json
import os
import re
import time
import urllib.request
import urllib.parse
from stock_analyzer.config import CACHE_DIR
from stock_analyzer.storage import write_json_atomic

# SEC EDGAR fair-access policy: every request must say who is asking
# ('Name contact@domain'). Settings -> 'SEC EDGAR contact' fills this in;
# until then a generic placeholder is sent, which SEC may throttle or block.
SEC_DEFAULT_UA = "DrNileshShahStockAnalyzer research@example.com"

SEC_CONTACT = {"ua": SEC_DEFAULT_UA, "configured": False}

def set_sec_contact(contact):
    """Use the user's own 'Name email@domain' for SEC requests. Returns True
    when it looks valid (contains an email address); otherwise the
    placeholder stays in use."""
    c = " ".join(str(contact or "").split())
    ok = bool(re.search(r"[^\s@]+@[^\s@]+\.[A-Za-z]{2,}", c))
    SEC_CONTACT.update(ua=f"DrNileshShahStockAnalyzer {c}" if ok else SEC_DEFAULT_UA,
                       configured=ok)
    return ok

def sec_cusip(ticker, max_forms=8):
    """A US stock's CUSIP from SEC itself: Schedule 13G / 13D filings (XML
    since Dec 2024) name the subject company and its CUSIP. The company's
    submission list also holds 13Gs it FILED about other companies
    (Berkshire's name Lennar, Delta...), so only forms whose issuerCik is this
    company count. Two different CUSIPs = several share classes (Alphabet's
    GOOGL / GOOG): None rather than a guess. None when nothing qualifies."""
    cik = _sec_cik_map().get(str(ticker or "").upper().replace(".", "-"))
    if not cik:
        return None
    hdr = {"User-Agent": SEC_CONTACT["ua"]}
    def get(url):
        return urllib.request.urlopen(urllib.request.Request(url, headers=hdr), timeout=20).read().decode("utf-8", "replace")
    found, about_it = set(), 0
    try:
        rec = json.loads(get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json"))["filings"]["recent"]
        accs = [a for f, a, d in zip(rec["form"], rec["accessionNumber"], rec["primaryDocument"])
                if f.startswith(("SCHEDULE 13G", "SCHEDULE 13D")) and d.endswith("primary_doc.xml")]
        for acc in accs[:max_forms]:
            time.sleep(0.12)                   # SEC fair access: well under 10 requests a second
            try:
                xml = get(f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/primary_doc.xml")
            except Exception:
                continue
            m = re.search(r"<issuerCik>\s*0*(\d+)\s*<", xml)
            if not m or int(m.group(1)) != cik:
                continue                       # a 13G this company filed about another one
            found.update(c.upper() for c in re.findall(r"<issuerCusipNumber>\s*([0-9A-Za-z]{9})\s*<", xml))
            about_it += 1
            if len(found) > 1 or about_it >= 3:
                break                          # several classes, or three forms agree
    except Exception:
        return None
    return found.pop() if len(found) == 1 else None

_SEC_TICKER_CIK_CACHE = {"ts": 0.0, "map": {}}

def _sec_cik_map():
    """ticker -> CIK map from SEC's company_tickers.json; 7-day disk cache."""
    now = time.time()
    if _SEC_TICKER_CIK_CACHE["map"] and now - _SEC_TICKER_CIK_CACHE["ts"] < 86400:
        return _SEC_TICKER_CIK_CACHE["map"]
    p = os.path.join(CACHE_DIR, "sec_ticker_ciks.json")
    try:
        if os.path.exists(p) and now - os.path.getmtime(p) < 7 * 86400:
            with open(p) as f:
                data = json.load(f)
            _SEC_TICKER_CIK_CACHE.update(ts=os.path.getmtime(p), map=data)
            return data
    except Exception:
        pass
    try:
        req = urllib.request.Request(
            "https://www.sec.gov/files/company_tickers.json",
            headers={"User-Agent": SEC_CONTACT["ua"]})
        with urllib.request.urlopen(req, timeout=30) as resp:
            rows = json.loads(resp.read().decode("utf-8", "replace"))
        data = {str(v.get("ticker") or "").upper(): int(v["cik_str"])
                for v in rows.values() if v.get("ticker") and v.get("cik_str")}
        if data:
            _SEC_TICKER_CIK_CACHE.update(ts=now, map=data)
            write_json_atomic(p, data)
    except Exception:
        data = _SEC_TICKER_CIK_CACHE["map"]
    return data
