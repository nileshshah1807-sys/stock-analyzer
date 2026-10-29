#!/usr/bin/env python3
"""E2E for the BSE analyze-view overhaul:
  A) fetch_bse_history parses the official reach-graph payload (JSON-inside-
     JSON), maps app periods to BSE flags, dedupes intraday repeats to one
     daily row, keeps real daily volume;
  B) fetch_price_history chain: yfinance -> Yahoo v8 chart -> OFFICIAL BSE
     graph (for .BO, and for .NS via the ISIN twin) with correct fallthrough;
  C) enrich_indian_info merge semantics - the TWO reported bugs:
       (i)  Yahoo's hollow .info shell carries price keys with value None and
            a fill-only merge kept the stale/blank price - official LTP now
            always wins;
       (ii) thin fundamentals -> official exchange fundamentals override
            Yahoo, screener.in fills only what is still missing;
  D) rank_ticker_matches search ranking (code prefix / word-start / quality
     nudges / limit);
  E) live probe: the official BSE graph endpoint serves REAL data today.
"""
import ast, json, os, time, random, threading, logging
from datetime import datetime, time as dt_time
import urllib.request, urllib.parse, urllib.error
import numpy as np
import pandas as pd

SRC = "/home/user/stock_analyzer_pro_v3_5_1.fixed.py"
tree = ast.parse(open(SRC).read())

WANT_FUNCS = {"_http_get", "fetch_yahoo_chart_history", "_bse_graph_get",
              "fetch_bse_history", "fetch_price_history", "enrich_indian_info",
              "rank_ticker_matches"}
WANT_CONSTS = {"USER_AGENTS", "_YF_RANGE", "_BSE_GRAPH_API", "_bse_graph_session"}

NS = {"json": json, "os": os, "time": time, "random": random, "re": __import__("re"),
      "np": np, "pd": pd, "urllib": urllib, "threading": threading,
      "datetime": datetime, "dt_time": dt_time,
      "log": logging.getLogger("bse"),
      "_bse_graph_lock": threading.Lock(),
      "_bse_graph_session": {"opener": None, "ts": 0.0, "ua": None}}

for node in tree.body:
    if isinstance(node, ast.FunctionDef) and node.name in WANT_FUNCS:
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        exec(compile(m, SRC, "exec"), NS)
    elif isinstance(node, ast.Assign) and node.targets and isinstance(node.targets[0], ast.Name) \
            and node.targets[0].id in WANT_CONSTS:
        try:
            NS[node.targets[0].id] = ast.literal_eval(node.value)
        except Exception:
            pass

# ---------------------------------------------------------------- A
print("== A. official BSE graph payload -> clean daily frame ==")
pts = [{"dttm": "Wed Aug 19 2026 00:00:00", "vale1": "1290.35", "vole": "812344"},
       {"dttm": "Thu Aug 20 2026 00:00:00", "vale1": "1298.90", "vole": "640210"},
       {"dttm": "Fri Aug 21 2026 00:00:00", "vale1": "1315.55", "vole": "701003"},
       {"dttm": "Fri Aug 21 2026 15:59:00", "vale1": "1314.00", "vole": "22"},
       {"dttm": "bad row", "vale1": "x", "vole": "0"}]
graph_raw = json.dumps({"Data": json.dumps(pts), "Scripname": "RELIANCE"})
get_urls = []
def fake_http_get(url, timeout=12, referer="", accept="*/*"):
    get_urls.append(url)
    return graph_raw
NS["_http_get"] = fake_http_get
df = NS["fetch_bse_history"]("500325", "1y")
assert "flag=12M" in get_urls[-1] and "scripcode=500325" in get_urls[-1], get_urls[-1]
assert list(df.columns) == ["Open", "High", "Low", "Close", "Volume"]
assert len(df) == 3, f"intraday repeats must fold to one row/day, got {len(df)}"
assert df["Close"].iloc[-1] == 1314.00, "last point of the day wins"
assert df["Volume"].iloc[0] == 812344.0 and df.index.is_monotonic_increasing
df2 = NS["fetch_bse_history"]("500325", "1mo")
assert "flag=1M" in get_urls[-1], "app period 1mo must map to BSE flag 1M"
real_bse_graph_get = NS["_bse_graph_get"]
NS["_bse_graph_get"] = lambda url: None   # both fetch legs dead
assert NS["fetch_bse_history"]("500325", "1y").empty, "dead endpoint -> empty frame"
NS["_bse_graph_get"] = real_bse_graph_get
print(f"   1y->12M, 1mo->1M; 3 clean daily rows, last close {df['Close'].iloc[-1]}, volume kept")

# ---------------------------------------------------------------- B
print("== B. history chain: yf -> v8 -> official BSE graph ==")
calls = []
class ShallowYF:
    class Ticker:
        def __init__(self, t): self._t = t
        def history(self, period="1y"):
            calls.append(("yf", self._t))
            return pd.DataFrame()          # the "possibly delisted" shell
NS["yf"] = ShallowYF
NS["fetch_yahoo_chart_history"] = lambda t, p: calls.append(("v8", t)) or pd.DataFrame()
good = pd.DataFrame({"Open": [1.0], "High": [1.0], "Low": [1.0], "Close": [1314.0],
                     "Volume": [123.0]}, index=pd.DatetimeIndex([datetime(2026, 8, 21)]))
NS["fetch_bse_history"] = lambda c, p: calls.append(("bse", c)) or good
out = NS["fetch_price_history"]("500325.BO", "1y", {})
assert out is good and [c[0] for c in calls] == ["yf", "v8", "bse"] and calls[-1][1] == "500325"
calls.clear()
cross = {"nse_to_bse": {"SOMESYM": "526111"}}
out2 = NS["fetch_price_history"]("SOMESYM.NS", "6mo", cross)
assert out2 is good and calls[-1] == ("bse", "526111"), f"NSE twin via ISIN: {calls}"
calls.clear()
NS["yf"] = type("Y", (), {"Ticker": staticmethod(lambda t: type("T", (), {
    "history": lambda self, period="1y": good})())})
out3 = NS["fetch_price_history"]("AAPL", "1y", {})
assert out3 is good and not calls, "healthy yahoo data must skip every fallback"
print("   .BO falls through yf->v8->bseindia; .NS uses the ISIN twin; US healthy = no fallbacks")

# ---------------------------------------------------------------- C
print("== C. enrich_indian_info: stale/None Yahoo vs authentic sources ==")
NS["fetch_india_official_info"] = lambda t, cross: {
    "trailingPE": 61.2, "priceToBook": 5.1, "regularMarketPrice": 1315.55,
    "regularMarketPreviousClose": 1298.9}
scr_called = []
NS["fetch_screener_fundamentals"] = lambda s: scr_called.append(s) or {
    "returnOnEquity": 0.104, "profitMargins": 0.051, "trailingPE": 999.0}
NS["fetch_live_price_snapshot"] = lambda t, cross: {
    "regularMarketPrice": 1314.0, "regularMarketChangePercent": 1.16}
shell = {"regularMarketPrice": 1300.0, "previousClose": 1295.0, "trailingPE": None,
         "longName": "Hollow Shell Ltd", "returnOnEquity": None}
enr = NS["enrich_indian_info"]("RELIANCE.NS", shell, {})
assert enr["regularMarketPrice"] == 1314.0, "official LTP must beat the stale Yahoo price"
assert enr["trailingPE"] == 61.2, "official PE fills the None shell (and beats screener's 999)"
assert enr["returnOnEquity"] == 0.104 and enr["profitMargins"] == 0.051, "screener fills deep metrics"
assert enr["longName"] == "Hollow Shell Ltd" and shell.get("returnOnEquity") is None
assert scr_called == ["RELIANCE"]
# screener skipped when exchanges already delivered the big three
scr_called.clear()
NS["fetch_india_official_info"] = lambda t, cross: {
    "trailingPE": 30.0, "returnOnEquity": 0.22, "profitMargins": 0.18, "revenueGrowth": 0.11}
NS["enrich_indian_info"]("RELIANCE.NS", {}, {})
assert not scr_called, "screener must not fire when exchanges already delivered"
# .BO scrip: screener resolves via the ISIN twin's NSE symbol
NS["fetch_india_official_info"] = lambda t, cross: {"trailingPE": 18.4}
bo = NS["enrich_indian_info"]("526650.BO", {}, {"bse_to_nse": {"526650": "BSESYM"}})
assert scr_called == ["BSESYM"] and bo["trailingPE"] == 18.4 and bo["regularMarketPrice"] == 1314.0
# US tickers: untouched (except None-shell cleanup)
us = NS["enrich_indian_info"]("AAPL", {"trailingPE": 30.0, "regularMarketPrice": None})
assert us == {"trailingPE": 30.0}, f"US pass-through: {us}"
print("   stale price overridden, None-shell treated as missing, official wins, screener fills gaps")

# ---------------------------------------------------------------- D
print("== D. search ranking: codes, word-start, quality nudges, limit ==")
DB = {"RELIANCE.NS": {"name": "Reliance Industries", "region": "IN", "exchange": "NSE", "series": "EQ"},
      "RELINFRA.NS": {"name": "Reliance Infrastructure", "region": "IN", "exchange": "NSE", "series": "BE"},
      "500325.BO": {"name": "Reliance Industries Ltd", "region": "IN", "exchange": "BSE", "group": "A"},
      "544181.BO": {"name": "Reliance Spinners", "region": "IN", "exchange": "BSE", "group": "T"},
      "AAPL": {"name": "Apple Inc", "region": "US", "exchange": "NASDAQ"},
      "ANANTRAJ.NS": {"name": "Anant Raj Ltd", "region": "IN", "exchange": "NSE", "series": "EQ"}}
r = NS["rank_ticker_matches"]
q500 = [t for t, _ in r(DB, "500")]
assert q500 and q500[0] == "500325.BO", f"scrip code search must surface the code first: {q500[:2]}"
qs = [t for t, _ in r(DB, "relia")]
assert qs[0] == "RELIANCE.NS" and "RELINFRA.NS" in qs, qs
qi = [t for t, _ in r(DB, "infra")]
assert qi == ["RELINFRA.NS"], f"word-start match: {qi}"
qa = [t for t, _ in r(DB, "apple")]
assert qa == ["AAPL"], qa
assert len(r(DB, "re", limit=2)) == 2 and r(DB, "zzzz") == []
grp_first = [t for t, _ in r(DB, "544")]
assert grp_first == ["544181.BO"], grp_first
print(f"   '500'->{q500[0]}, 'infra'->{qi[0]}, 'apple'->{qa[0]}, limit+clean-miss OK")

# ---------------------------------------------------------------- E
print("== E. live probe: REAL official BSE data (informational) ==")
for nm in ("_http_get", "_bse_graph_get", "fetch_bse_history"):
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == nm:
            m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
            exec(compile(m, SRC, "exec"), NS)
            break
try:
    live = NS["fetch_bse_history"]("500325", "1mo")
    if live.empty:
        print("   LIVE-SKIP: BSE graph unreachable right now")
    else:
        assert len(live) >= 15 and live["Close"].iloc[-1] > 100
        print(f"   RELIANCE (500325.BO): {len(live)} official daily rows, "
              f"last close {live['Close'].iloc[-1]:,.2f} ({live.index[-1].date()})")
except AssertionError:
    raise
except Exception as e:
    print(f"   LIVE-SKIP: {type(e).__name__}: {str(e)[:80]}")

print("\nALL BSE SINGLE-STOCK TESTS PASSED")
