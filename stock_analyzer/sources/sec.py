"""SEC EDGAR access: declared contact (User-Agent) and the ticker -> CIK map."""
from __future__ import annotations
import json
import os
import re
import time
import urllib.request
import urllib.parse
from stock_analyzer.config import CACHE_DIR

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
            with open(p, "w") as f:
                json.dump(data, f)
    except Exception:
        data = _SEC_TICKER_CIK_CACHE["map"]
    return data
