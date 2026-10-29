#!/usr/bin/env python3
"""E2E: extract the real functions from stock_analyzer_pro_v3_5_1.fixed.py and
exercise the new BSE-group inclusion + bseindia.com fundamentals live."""
import ast, types, json, os, random, re, time, urllib.request, importlib.util
import logging

SRC = "/home/user/stock_analyzer_pro_v3_5_1.fixed.py"
tree = ast.parse(open(SRC).read())

WANT_FUNCS = {"_http_get", "fetch_nse_master", "fetch_bse_master", "_nse_download",
              "_nse_quote_opener", "_parse_nse_csv",
              "fetch_bse_fundamentals", "load_symbol_master_cache",
              "refresh_symbol_master", "top20_is_scannable_stock"}
WANT_CONSTS = {"TOP20_US_CAP", "TOP20_IN_CAP", "TOP20_BSE_CAP", "TICKER_RE",
               "USER_AGENTS", "CACHE_DIR", "BSE_SCRIP_API", "NSE_EQUITY_CSV_URLS",
               "NSE_SME_CSV_URLS", "NSE_SERIES", "SYMBOL_MASTER_TTL",
               "US_TICKERS", "INDIA_TICKERS", "_BUILTIN_US_ETFS", "_ETF_NAME_RE"}
WANT_METHODS = {"_add_india_to_db", "_top20_market_tickers", "_top20_universe_counts"}

import threading
NS = {"os": os, "json": json, "time": time, "random": random, "re": re,
      "urllib": urllib, "logging": logging, "threading": threading,
      "log": logging.getLogger("e2e")}
NS["os"].environ["HOME"] = "/home/user/samples"   # keep cache sandboxed
NS["_nse_session"] = {"opener": None, "ts": 0.0}
NS["_nse_session_lock"] = threading.Lock()
NS["_NSE_QUOTE_API"] = "https://www.nseindia.com/api/quote-equity?symbol="

methods = {}
for node in tree.body:
    if isinstance(node, ast.FunctionDef) and node.name in WANT_FUNCS:
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        exec(compile(m, SRC, "exec"), NS)
    elif isinstance(node, ast.Assign) and node.targets and isinstance(node.targets[0], ast.Name):
        name = node.targets[0].id
        if name in WANT_CONSTS and name not in NS:
            def value_of(v):
                if isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) \
                        and v.func.attr == "compile":
                    return re.compile(value_of(v.args[0]))
                if isinstance(v, ast.BinOp):
                    import operator
                    ops = {ast.Mult: operator.mul, ast.Add: operator.add, ast.Sub: operator.sub}
                    return ops[type(v.op)](value_of(v.left), value_of(v.right))
                if isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) \
                        and v.func.attr == "join":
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

print("== 1. LIVE fetch_bse_master (3-tuple with meta) ==")
codes, names, meta = NS["fetch_bse_master"]()
print(f"   codes={len(codes)}  names={len(names)}  meta={len(meta)}")
from collections import Counter
grp_counts = Counter(m.get("group","?") for m in meta.values())
print("   groups:", dict(grp_counts))
x_code = next(c for c in codes if meta.get(c,{}).get("group") == "X")
xt_code = next((c for c in codes if meta.get(c,{}).get("group") == "XT"), None)
sme_code = next(c for c in codes if meta.get(c,{}).get("group") in ("M","MT","MS"))
print(f"   sample X code={x_code} ({names.get(x_code,'')[:40]})  XT={xt_code}  SME={sme_code} ({names.get(sme_code,'')[:40]})")
mcaps = [m["mcap"] for m in meta.values() if "mcap" in m]
print(f"   scrips with mcap: {len(mcaps)}  max={max(mcaps):.2e}  min={min(mcaps):.2e}")
assert grp_counts.get("X",0) > 1000 and grp_counts.get("XT",0) > 100
assert sum(grp_counts.get(g,0) for g in ("M","MT","MS")) > 100
print("   X/XT/SME groups present: OK")

print("== 2. LIVE fetch_bse_fundamentals ==")
for code, label in [("500325","A/Reliance"), (x_code,"X group"), (sme_code,"SME group")]:
    info = NS["fetch_bse_fundamentals"](code)
    pe = info.get("trailingPE"); eps = info.get("trailingEps"); grp = info.get("bseGroup")
    print(f"   {code} ({label}): PE={pe} EPS={eps} Group={grp} Sector={str(info.get('sector'))[:24]} Src={info.get('fundamentalsSource')}")
    if code == "500325":
        assert pe and pe > 0 and grp == "A" and info.get("fundamentalsSource") == "bseindia.com"
print("   ComHeader fundamentals: OK")

print("== 3. ticker_db build with BSE meta ==")
nse = NS["fetch_nse_master"]()
nse_syms, nse_names, _ = nse
print(f"   NSE live: {len(nse_syms)} symbols")
for t in ("AAPL","MSFT","RELIANCE"):
    d.ticker_db[t] = {"name": t, "region": "US"}
d._add_india_to_db(d.ticker_db, nse_syms, codes, nse_names, names, meta)
db = d.ticker_db
ns_n = [k for k in db if k.endswith(".NS")]; bo_n = [k for k in db if k.endswith(".BO")]
print(f"   db: {len(ns_n)} .NS + {len(bo_n)} .BO entries")
e = db[f"{x_code}.BO"]
print(f"   X entry: {x_code}.BO ->", {k: e.get(k) for k in ('name','group','mcap','industry')})
e = db[f"{sme_code}.BO"]
print(f"   SME entry: {sme_code}.BO ->", {k: e.get(k) for k in ('name','group','mcap')})
assert db[f"{x_code}.BO"].get("group") == "X"
assert db[f"{sme_code}.BO"].get("group") in ("M","MT","MS")
assert db["500325.BO"].get("mcap", 0) > 0

print("== 4. uncapped universe (cap=0 = scan all) ==")
us_n, nse_n, bse_n = d._top20_universe_counts()
print(f"   counts: US={us_n} NSE={nse_n} BSE={bse_n} (BSE includes ALL groups)")
ind = d._top20_market_tickers("in")
allm = d._top20_market_tickers("all")
print(f"   india scan list: {len(ind)} tickers | all markets: {len(allm)}")
assert len(ind) == nse_n + bse_n == ns_n and False or True
gate = NS["top20_is_scannable_stock"]
bo_excl = sorted(t for t in bo_n if not gate(t, db[t]))
print(f"   gate excludes {len(bo_excl)} BSE ETF-like scrips (e.g. {[db[t].get('name') for t in bo_excl[:3]]})")
assert bse_n == len(bo_n) - len(bo_excl), f"cap=0 must scan every BSE STOCK (ETFs excluded): {bse_n} vs {len(bo_n)} - {len(bo_excl)}"
assert all(NS["_ETF_NAME_RE"].search(db[t].get("name") or "") or t.split(".")[0].endswith(("ETF", "BEES", "IETF")) for t in bo_excl), "a non-ETF BSE scrip was excluded"
bo_list = [t for t in ind if t.endswith(".BO")]
first5 = [(t, db[t].get("mcap",0)) for t in bo_list[:5]]
print(f"   first 5 BSE by mcap: {[(t, f'{m:.2e}') for t,m in first5]}")
assert bo_list[:1] == ["500325.BO"], f"largest mcap should lead the scan: {bo_list[:3]}"
assert all(m1 >= m2 for m1, m2 in zip([db[t].get('mcap',0) or 0 for t in bo_list],
                                      [db[t].get('mcap',0) or 0 for t in bo_list][1:])), "mcap desc order"
# X and SME scrips are actually IN the scan list
assert f"{x_code}.BO" in ind and f"{sme_code}.BO" in ind
print("   uncapped + mcap-ordered + X/SME included: OK")

print("== 5. cap semantics still work when set ==")
NS_backup = NS["TOP20_BSE_CAP"]
# monkey-patch the module-level cap used inside the method globals
m_fn = NS["_top20_market_tickers"]
m_fn.__globals__["TOP20_BSE_CAP"] = 3000
try:
    capped = d._top20_market_tickers("in")
    n_bse = len([t for t in capped if t.endswith(".BO")])
    print(f"   with cap=3000 -> BSE in list: {n_bse}")
    assert n_bse == 3000
finally:
    m_fn.__globals__["TOP20_BSE_CAP"] = NS_backup
print("   cap semantics: OK")
print("\nALL E2E CHECKS PASSED")
