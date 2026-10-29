#!/usr/bin/env python3
"""E2E: all-listed NSE universe (EQ/BE + Emerge SME) + nseindia.com fundamentals
precedence in the Top-20 scorer. Extracts real functions from the deliverable."""
import ast, types, json, os, random, re, time, urllib.request, threading, logging
import pandas as pd

SRC = "/home/user/stock_analyzer_pro_v3_5_1.fixed.py"
tree = ast.parse(open(SRC).read())

WANT_FUNCS = {"_http_get", "_parse_nse_csv", "_nse_download", "_nse_quote_opener",
              "fetch_nse_master", "fetch_bse_master",
              "fetch_bse_fundamentals", "fetch_nse_fundamentals",
              "fetch_india_official_info", "build_isin_cross_map",
              "load_symbol_master_cache", "refresh_symbol_master",
              "top20_is_scannable_stock", "beta_from_closes"}
WANT_CONSTS = {"TOP20_US_CAP", "TOP20_IN_CAP", "TOP20_BSE_CAP", "TICKER_RE",
               "USER_AGENTS", "CACHE_DIR", "BSE_SCRIP_API", "NSE_EQUITY_CSV_URLS",
               "NSE_SME_CSV_URLS", "NSE_SERIES", "SYMBOL_MASTER_TTL",
               "TOP20_W_FUND", "TOP20_W_TECH", "TOP20_W_MOM", "TOP20_W_RISK", "TOP20_W_BETA",
               "US_TICKERS", "INDIA_TICKERS", "_BUILTIN_US_ETFS", "_ETF_NAME_RE"}
WANT_METHODS = {"_add_india_to_db", "_top20_market_tickers", "_top20_universe_counts",
                "_score_fundamental"}
WANT_CLASSES = {"FundamentalAnalysis", "RiskScore", "BetaScore"}

NS = {"os": os, "json": json, "time": time, "random": random, "re": re,
      "urllib": urllib, "logging": logging, "log": logging.getLogger("e2e"),
      "threading": threading, "pd": pd}
NS["os"].environ["HOME"] = "/home/user/samples"
NS["_nse_session"] = {"opener": None, "ts": 0.0}
NS["_nse_session_lock"] = threading.Lock()
NS["_NSE_QUOTE_API"] = "https://www.nseindia.com/api/quote-equity?symbol="

for node in tree.body:
    if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and \
            (node.name in WANT_FUNCS or node.name in WANT_CLASSES):
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        exec(compile(m, SRC, "exec"), NS)
    elif isinstance(node, ast.Assign) and node.targets and isinstance(node.targets[0], ast.Name):
        name = node.targets[0].id
        if name in WANT_CONSTS and name not in NS:
            def value_of(v):
                if isinstance(v, ast.Call) and getattr(v.func, "attr", "") == "compile":
                    return re.compile(value_of(v.args[0]))
                if isinstance(v, ast.BinOp):
                    import operator
                    ops = {ast.Mult: operator.mul, ast.Add: operator.add, ast.Sub: operator.sub}
                    return ops[type(v.op)](value_of(v.left), value_of(v.right))
                if isinstance(v, ast.Call) and getattr(v.func, "attr", "") == "join":
                    return os.path.join(*[value_of(a) for a in v.args])
                if isinstance(v, ast.Attribute) and v.attr == "path":
                    return os.path
                return ast.literal_eval(v)
            try:
                NS[name] = value_of(node.value)
            except Exception as e:
                print(f"   (skip const {name}: {e})")
    elif isinstance(node, ast.ClassDef) and node.name == "StockAnalyzerApp":
        for sub in node.body:
            if isinstance(sub, ast.FunctionDef) and sub.name in WANT_METHODS:
                m = ast.Module(body=[sub], type_ignores=[]); ast.fix_missing_locations(m)
                exec(compile(m, SRC, "exec"), NS)

class Dummy: pass
d = Dummy(); d.ticker_db = {}
for nm in WANT_METHODS:
    setattr(d, nm, types.MethodType(NS[nm], d))

print("== 1. LIVE fetch_nse_master: ALL nseindia.com listings ==")
syms, names, meta = NS["fetch_nse_master"]()
if not syms:
    # nseindia.com Akamai-blocks datacenter IPs - expected from the sandbox.
    # Exercise the official parsers against representative fixtures instead.
    print("   (NSE hosts return 403 from this IP - using fixture parser test)")
    MAIN_FIXTURE = ("SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE\n"
                    "RELIANCE,Reliance Industries Limited,EQ,29-NOV-1995,10,1,INE002A01018,10\n"
                    "M&M,Mahindra & Mahindra Limited,EQ,20-JAN-1956,5,1,INE101A01026,5\n"
                    "TCS,Tata Consultancy Services Limited,EQ,25-AUG-2004,1,1,INE467B01029,1\n"
                    "TTOVERIFIED,Some T2T Co Limited,BE,01-JAN-2020,10,1,INE000Z01011,10\n")
    SME_FIXTURE = ("SYMBOL,NAME_OF_COMPANY,SERIES,DATE_OF_LISTING,PAID_UP_VALUE,ISIN_NUMBER,FACE_VALUE,\n"
                   "AAKAAR,Aakaar Medical Technologies Limited,SM,19-MAY-2025,10,INE0XXX01010,10\n"
                   "AARADHYA,Aaradhya Disposal Industries Limited,SM,15-AUG-2023,10,INE0YYY01011,10\n")
    s1, n1, m1 = NS["_parse_nse_csv"](MAIN_FIXTURE, "EQ", "MAIN")
    s2, n2, m2 = NS["_parse_nse_csv"](SME_FIXTURE, "SM", "SME")
    assert s1 == {"RELIANCE", "M&M", "TCS", "TTOVERIFIED"} and m1["TTOVERIFIED"]["series"] == "BE"
    assert s2 == {"AAKAAR", "AARADHYA"} and m2["AAKAAR"]["listing"] == "SME"
    assert names is not None
    print(f"   fixture parse: main={sorted(s1)} sme={sorted(s2)} -> both header styles OK")
    syms = sorted(s1 | s2); names = {**n1, **n2}
    meta = {**m1, **m2}
from collections import Counter
by_series = Counter(m.get("series") for m in meta.values())
by_listing = Counter(m.get("listing") for m in meta.values())
print(f"   total symbols: {len(syms)} | by series: {dict(by_series)} | by listing: {dict(by_listing)}")
sme_syms = [s for s in syms if meta.get(s, {}).get("series") == "SM"]
print(f"   Emerge SME symbols: {len(sme_syms)} | sample: {sme_syms[:3]}")
for s in ("RELIANCE", "M&M", "TCS"):
    assert s in syms, f"{s} missing"
if len(syms) > 100:  # live run only (fixture run is tiny by design)
    assert len(syms) > 2400, f"expected main board + SME > 2400, got {len(syms)}"
    assert len(sme_syms) > 100, "SME (Emerge) companies missing"
assert all(s in names for s in sme_syms[:10]), "SME names missing"
print("   main board + Emerge SME: OK")

print("== 2. db build + universe includes every NSE listing ==")
for t in ("AAPL", "MSFT"):
    d.ticker_db[t] = {"name": t, "region": "US"}
d._add_india_to_db(d.ticker_db, syms, ["500325", "534109"], names,
                   {"500325": "Reliance Industries Ltd", "534109": "Pyxis Finvest Ltd"},
                   {"500325": {"group": "A", "mcap": 1.8e6},
                    "534109": {"group": "MT", "mcap": 11.23}}, meta)
db = d.ticker_db
ns_all = [k for k in db if k.endswith(".NS")]
print(f"   .NS entries: {len(ns_all)} (expect {len(syms)})")
assert len(ns_all) == len(syms)
e = db[f"{sme_syms[0]}.NS"]
print(f"   SME entry {sme_syms[0]}.NS ->", {k: e.get(k) for k in ('name','series','listing')})
assert e.get("series") == "SM" and e.get("listing") == "SME"
e = db["RELIANCE.NS"]
print(f"   main entry RELIANCE.NS -> series={e.get('series')} listing={e.get('listing')}")
us_n, nse_n, bse_n = d._top20_universe_counts()
ind = d._top20_market_tickers("in")
print(f"   counts: US={us_n} NSE={nse_n} BSE={bse_n} | india list={len(ind)}")
assert nse_n == len(syms), "cap=0 must scan EVERY listed NSE stock"
assert all(f"{s}.NS" in ind for s in sme_syms[:20]), "SME not in scan list"
print("   uncapped NSE universe incl. SME: OK")

# REGRESSION (user bug report): a "us" market scan must contain US tickers ONLY -
# Indian rows must never leak into it (and vice versa).
usl = d._top20_market_tickers("us")
assert usl and all(not t.endswith((".NS", ".BO")) for t in usl), \
    f"US scan contaminated with Indian tickers: {[t for t in usl if t.endswith(('.NS','.BO'))][:5]}"
assert all(not t.endswith((".NS", ".BO")) for t in d._top20_market_tickers("us")), "US list leak"
assert all(t.endswith((".NS", ".BO")) for t in ind), "India scan contaminated with US tickers"
allm2 = d._top20_market_tickers("all")
assert len(allm2) == len(usl) + len(ind) and nse_n + bse_n == len(ind), "all = us + in partition broken"
print(f"   market partition strict: us={len(usl)} in={len(ind)} all={len(allm2)} - no cross-market leak")

print("== 3. nseindia.com fundamentals precedence (stubbed API, sandIP-blocked) ==")
data = pd.DataFrame({"Close": [100.0]*60 + [101.5]})
# stub the NSE API (nseindia.com blocks datacenter IPs; real path exercised on user machine)
def fake_nse(sym):
    return {"trailingPE": 11.11, "industry": "Refineries", "nseSeries": "EQ",
            "faceValue": 10.0, "fundamentalsSource": "nseindia.com", "longName": "Reliance Industries Limited"}
NS["_score_fundamental"].__globals__["fetch_nse_fundamentals"] = fake_nse
d._fetch_info_with_retry = lambda t, **k: {"trailingPE": 999, "returnOnEquity": 0.21, "shortName": "YahooName"}
r = d._score_fundamental("RELIANCE.NS", data, 60.0, deep=True)
print(f"   RELIANCE.NS: market={r['market']} PE={r['info']['trailingPE']} ROE={r['info']['returnOnEquity']} src={r['info']['fundamentalsSource']} company={r['company']}")
assert r["info"]["trailingPE"] == 11.11, "nseindia.com PE must override Yahoo"
assert r["info"]["returnOnEquity"] == 0.21, "Yahoo fill-ins must survive"
assert r["market"] == "NSE" and r["company"] == "Reliance Industries Limited"
# SME series tag
def fake_nse_sme(sym):
    return {"nseSeries": "SM", "fundamentalsSource": "nseindia.com"}
NS["_score_fundamental"].__globals__["fetch_nse_fundamentals"] = fake_nse_sme
d._fetch_info_with_retry = lambda t, **k: {}
r = d._score_fundamental(f"{sme_syms[0]}.NS", data, 50.0, deep=True)
print(f"   {sme_syms[0]}.NS: market={r['market']} src={r['info'].get('fundamentalsSource')} company={r['company']}")
assert r["market"] == "NSE-SME"
# BE (trade-to-trade) tag
NS["_score_fundamental"].__globals__["fetch_nse_fundamentals"] = lambda s: {"nseSeries": "BE", "fundamentalsSource": "nseindia.com"}
r = d._score_fundamental("RELIANCE.NS", data, 50.0, deep=True)
assert r["market"] == "NSE-BE"
# offline / blocked: empty NSE result -> Yahoo still works, tag from db meta
NS["_score_fundamental"].__globals__["fetch_nse_fundamentals"] = lambda s: {}
d._fetch_info_with_retry = lambda t, **k: {"returnOnEquity": 0.3}
r = d._score_fundamental("RELIANCE.NS", data, 50.0, deep=True)
print(f"   fallback: market={r['market']} ROE={r['info']['returnOnEquity']} src={r['info'].get('fundamentalsSource')}")
assert r["market"] == "NSE" and r["info"]["returnOnEquity"] == 0.3
print("   precedence + series tags + offline fallback: OK")
print("\nALL E2E CHECKS PASSED")
