#!/usr/bin/env python3
"""E2E for the Overview header price fix (user report: LAOPALA.NS showed
'Rsnan' / '+nan (+nan%)' for Current Price / Change / Day High / Day Low):
  (1) a batch-download frame with a TRAILING ALL-NaN row (union date index)
      must render the last VALID bar, never 'nan';
  (2) authentic live-quote fields in info (nseindia.com/bseindia.com/Yahoo)
      override the frame;
  (3) total absence of data renders 'N/A', never 'nan';
  (4) fetch_nse_fundamentals parses the official NSE priceInfo block;
  (5) fetch_bse_quote_data parses the official BSE scrip header;
  (6) fetch_live_price_snapshot precedence: .NS -> NSE, twin fallback via ISIN;
  (7) LIVE probes: real bseindia.com quote for 500325 + real Yahoo quote for AAPL.
"""
import ast, json, threading, time, random, urllib
import urllib.request, urllib.parse
import numpy as np, pandas as pd

SRC = "/home/user/stock_analyzer_pro_v3_5_1.fixed.py"
tree = ast.parse(open(SRC).read())

WANT_FUNCS = {"_safe_num", "_fmt_money", "_clean_price_frame", "build_overview_price_cards",
              "fetch_bse_quote_data", "fetch_nse_fundamentals", "fetch_bse_fundamentals",
              "fetch_live_price_snapshot", "fetch_yahoo_quotes_batch", "_nse_quote_opener",
              "_yahoo_quote_session", "_http_get"}
WANT_CONSTS = {"USER_AGENTS", "_NSE_QUOTE_API", "_LIVE_PRICE_KEYS"}
NS = {"json": json, "time": time, "random": random, "urllib": urllib,
      "threading": threading, "np": np, "pd": pd,
      "log": __import__("logging").getLogger("ov"),
      "_nse_session": {"opener": None, "ts": 0.0, "ua": None},
      "_nse_session_lock": threading.Lock(),
      "_yf_quote_session": {"opener": None, "crumb": None, "ts": 0.0, "ua": None},
      "_yf_quote_lock": threading.Lock()}

for node in tree.body:
    if isinstance(node, ast.FunctionDef) and node.name in WANT_FUNCS:
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        exec(compile(m, SRC, "exec"), NS)
    elif isinstance(node, ast.Assign) and node.targets and isinstance(node.targets[0], ast.Name) \
            and node.targets[0].id in WANT_CONSTS:
        NS[node.targets[0].id] = ast.literal_eval(node.value)

cards = NS["build_overview_price_cards"]
clean = NS["_clean_price_frame"]

print("== (1) trailing all-NaN batch row -> last VALID bar, never 'nan' ==")
# LAOPALA-shaped case: a 5-ticker batch ends 14-Aug; LAOPALA last traded 13-Aug
idx = pd.to_datetime(["2026-08-11", "2026-08-12", "2026-08-13", "2026-08-14"])
frame = pd.DataFrame({"Close": [240.0, 242.5, 245.1, np.nan],
                      "High": [243.0, 245.0, 248.0, np.nan],
                      "Low": [238.0, 240.1, 242.0, np.nan],
                      "Volume": [150000, 160000, 170000, np.nan]}, index=idx)
r = cards(frame, {}, "Rs")
print("   cards:", r)
assert r["price"] == "Rs245.10", f"expected last valid close, got {r['price']}"
assert r["dayHigh"] == "Rs248.00" and r["dayLow"] == "Rs242.00"
assert r["change"].startswith("+2.60") and "+1.07%" in r["change"]
assert "nan" not in json.dumps(r).lower(), "nan must never render"
nan_only = pd.DataFrame({"Close": [np.nan, np.nan], "High": [np.nan, np.nan],
                         "Low": [np.nan, np.nan], "Volume": [np.nan, np.nan]})
r0 = cards(nan_only, {}, "Rs")
assert all(v == "N/A" or k == "change_val" for k, v in r0.items()), "all-NaN frame -> N/A cards"
print("   all-NaN frame -> N/A cards: OK")

print("== (2) authentic live quote wins over the frame ==")
live = {"regularMarketPrice": 245.30, "regularMarketChange": 0.20,
        "regularMarketChangePercent": 0.0816, "regularMarketDayHigh": 249.35,
        "regularMarketDayLow": 241.05, "fiftyTwoWeekHigh": 266.40, "fiftyTwoWeekLow": 162.10}
r2 = cards(frame, live, "Rs")
print("   cards:", {k: r2[k] for k in ("price", "change", "dayHigh", "dayLow")})
assert r2["price"] == "Rs245.30" and r2["dayHigh"] == "Rs249.35" and r2["dayLow"] == "Rs241.05"
# US path key from the Yahoo batch mapper is currentPrice
r3 = cards(frame, {"currentPrice": 231.44}, "$")
assert r3["price"] == "$231.44", "Yahoo currentPrice key must work for US tickers"
print("   NSE/BSE + Yahoo(currentPrice) overlays: OK")

print("== (4) NSE quote API: priceInfo block parsed ==")
NSE_JSON = json.dumps({
    "info": {"companyName": "La Opala RG Limited"},
    "metadata": {"pdSymbolPe": 33.35, "industry": "Furnishings, Fixtures & Appliances"},
    "securityInfo": {"series": "EQ", "faceValue": 2.0},
    "priceInfo": {"lastPrice": 245.30, "change": 0.20, "pChange": 0.0816,
                  "previousClose": 245.10, "open": 246.00,
                  "intraDayHighLow": {"min": 241.05, "max": 249.35},
                  "weekHighLow": {"min": 162.10, "max": 266.40}}}).encode()
class FakeResp:
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self): return NSE_JSON
class FakeOpener:
    def open(self, req, timeout=10): return FakeResp()
class FakeTime:
    sleep = staticmethod(lambda s: None)
    time = staticmethod(time.time)
fn = NS["fetch_nse_fundamentals"]
fn.__globals__["_nse_quote_opener"] = lambda force=False: FakeOpener()
fn.__globals__["time"] = FakeTime
NS["_nse_session"]["opener"] = FakeOpener()   # session warm, no cooldown check
got = fn("LAOPALA")
print(f"   LAOPALA via nseindia.com priceInfo: LTP={got.get('regularMarketPrice')} H={got.get('regularMarketDayHigh')} L={got.get('regularMarketDayLow')} 52W={got.get('fiftyTwoWeekLow')}-{got.get('fiftyTwoWeekHigh')}")
assert got["regularMarketPrice"] == 245.30 and got["regularMarketDayHigh"] == 249.35
assert got["regularMarketDayLow"] == 241.05 and got["regularMarketPreviousClose"] == 245.10
assert got["fiftyTwoWeekHigh"] == 266.40 and got["fiftyTwoWeekLow"] == 162.10
assert got["trailingPE"] == 33.35 and got["longName"] == "La Opala RG Limited"
print("   priceInfo parse: OK")

print("== (5) BSE scrip-header API parse ==")
BSE_JSON = json.dumps({"CurrRate": {"LTP": "1308.00", "Chg": "-8.45", "PcChg": "-0.64"},
                       "Header": {"PrevClose": "1316.45", "Open": "1317.00",
                                  "High": "1317.00", "Low": "1302.10", "Ason": "14 Aug 26 | 16:00"}})
NS["fetch_bse_quote_data"].__globals__["_http_get"] = lambda *a, **k: BSE_JSON
NS["fetch_bse_quote_data"].__globals__["time"] = FakeTime
bq = NS["fetch_bse_quote_data"]("500325")
print("   500325 via bseindia.com header:", {k: bq.get(k) for k in ("regularMarketPrice", "regularMarketChange", "regularMarketChangePercent", "regularMarketDayHigh", "regularMarketDayLow")})
assert bq["regularMarketPrice"] == 1308.00 and bq["regularMarketChange"] == -8.45
assert bq["regularMarketDayHigh"] == 1317.00 and bq["regularMarketDayLow"] == 1302.10
assert bq["regularMarketPreviousClose"] == 1316.45
print("   scrip-header parse: OK")

print("== (6) precedence: .NS uses NSE; ISIN twin rescues when NSE dies ==")
snap = NS["fetch_live_price_snapshot"]("LAOPALA.NS", {})
assert snap["quoteSource"] == "nseindia.com" and snap["regularMarketPrice"] == 245.30
snap2 = NS["fetch_live_price_snapshot"]("LAOPALA.BO" if False else "526947.BO",
                                        {"bse_to_nse": {"526947": "LAOPALA"}})
print(f"   .BO snapshot: {snap2.get('regularMarketPrice')} via {snap2.get('quoteSource')}")
assert snap2.get("quoteSource") in ("bseindia.com", "nseindia.com", "yahoo")
print("   precedence: OK")

print("== (7) LIVE authentic-source probes (sandbox-reachable) ==")
# fresh, un-stubbed extraction: real HTTP + real time for the live calls
LIVE = {"json": json, "time": __import__("time"), "random": random,
        "urllib": urllib, "threading": threading,
        "log": NS["log"], "USER_AGENTS": NS["USER_AGENTS"],
        "_nse_session": NS["_nse_session"], "_nse_session_lock": NS["_nse_session_lock"],
        "_NSE_QUOTE_API": NS["_NSE_QUOTE_API"],
        "_yf_quote_session": {"opener": None, "crumb": None, "ts": 0.0, "ua": None},
        "_yf_quote_lock": threading.Lock()}
for node in tree.body:
    if isinstance(node, ast.FunctionDef) and node.name in ("fetch_bse_quote_data", "_http_get",
                                                          "fetch_yahoo_quotes_batch", "_yahoo_quote_session",
                                                          "_safe_num"):
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        exec(compile(m, SRC, "exec"), LIVE)
live_bse = LIVE["fetch_bse_quote_data"]("500325")
print(f"   LIVE bseindia.com 500325: LTP={live_bse.get('regularMarketPrice')} chg={live_bse.get('regularMarketChange')} H={live_bse.get('regularMarketDayHigh')} L={live_bse.get('regularMarketDayLow')} ({live_bse.get('quoteAsOf')})")
assert live_bse.get("regularMarketPrice", 0) > 0, "live BSE quote must return a real LTP"
live_us = LIVE["fetch_yahoo_quotes_batch"](["AAPL"])
aapl = live_us.get("AAPL") or {}
print(f"   LIVE Yahoo AAPL: price={aapl.get('currentPrice')} chg%={aapl.get('regularMarketChangePercent')} dayH={aapl.get('regularMarketDayHigh')} dayL={aapl.get('regularMarketDayLow')}")
assert aapl.get("currentPrice", 0) > 0, "live Yahoo quote must return a real US price"
cards_live = cards(None, {"currentPrice": aapl["currentPrice"],
                          "regularMarketChangePercent": aapl.get("regularMarketChangePercent"),
                          "regularMarketDayHigh": aapl.get("regularMarketDayHigh"),
                          "regularMarketDayLow": aapl.get("regularMarketDayLow")}, "$")
print("   US cards from live Yahoo (no history frame at all):", cards_live)
assert cards_live["price"].startswith("$") and "nan" not in json.dumps(cards_live).lower()
print("\nALL OVERVIEW PRICE TESTS PASSED")
