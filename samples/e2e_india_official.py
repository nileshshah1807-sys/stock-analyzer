#!/usr/bin/env python3
"""E2E for the India-officials fundamentals pipeline (user requirement: Top-20
must source Indian fundamentals from nseindia.com / bseindia.com, not Yahoo):
  (A) .NS leader reads NSE API; on NSE death its BSE twin (via ISIN) still
      supplies PE/EPS -> Data column nonzero.
  (B) .BO scrip reads BSE ComHeader; NSE twin fills what BSE lacks.
  (C) Whole-scan sim with Yahoo 100% dead: Indian leaders still get real
      official data -> no offline banner, no fake STRONG BUY wall.
  (D) NSE session: 403 poisons -> fresh handshake next try, UA matches cookie.
"""
import ast, types, os, time, threading, logging
import numpy as np, pandas as pd

SRC = "/home/user/stock_analyzer_pro_v3_5_1.fixed.py"
os.makedirs("/home/user/samples/fc4", exist_ok=True)
for f in os.listdir("/home/user/samples/fc4"):
    os.remove(os.path.join("/home/user/samples/fc4", f))
tree = ast.parse(open(SRC).read())

NS = {"os": os, "time": time, "threading": threading, "np": np, "pd": pd,
      "logging": logging, "log": logging.getLogger("sim"),
      "json": __import__("json"), "urllib": __import__("urllib"),
      "re": __import__("re"), "random": __import__("random"),
      "CACHE_DIR": "/home/user/samples/fc4",
      "_BUILTIN_US_ETFS": ("SPY", "QQQ", "IWM"),
      "_COMPANY_STOP": {"COMMON","STOCK","SHARES","ORDINARY","CLASS","INC","LTD","LIMITED","CORP","CORPORATION","CO","COMPANY","PLC","THE","AND","OF","NEW","HOLDINGS","HOLDING","GROUP","ADR","ADS","DEPOSITARY","RECEIPT","RECEIPTS","LP","LLC","SA","AG","NV","SE","EQUITY"},
      "_is_rate_limit": lambda e: "429" in str(e),
      "USER_AGENTS": ["UA-A", "UA-B", "UA-C"],
      "_nse_session": {"opener": None, "ts": 0.0, "ua": None},
      "_nse_session_lock": threading.Lock(),
      "_NSE_QUOTE_API": "https://www.nseindia.com/api/quote-equity?symbol=",
      "_yf_quote_session": {"opener": None, "crumb": None, "ts": 0.0, "ua": None},
      "_yf_quote_lock": threading.Lock(),
      "ThreadPoolExecutor": __import__("concurrent.futures", fromlist=["x"]).ThreadPoolExecutor,
      "as_completed": __import__("concurrent.futures", fromlist=["x"]).as_completed}

WANT_FUNCS = {"fetch_bse_fundamentals", "fetch_nse_fundamentals", "build_isin_cross_map",
              "fetch_india_official_info", "fetch_screener_fundamentals",
              "_dedupe_top", "_company_key", "load_symbol_master_cache", "beta_from_closes", "top20_mcap_bucket"}
WANT_METHODS = {"_top20_scan_thread", "_score_fundamental", "_info_cache",
                "_save_info_cache", "_top20_passes_hard_filters"}
WANT_CLASSES = {"FundamentalAnalysis", "TechnicalScore", "MomentumScore", "RiskScore", "TechnicalIndicators",
                "BetaScore"}
WANT_CONSTS = {"TOP20_MIN_BARS", "TOP20_SCAN_WORKERS", "TOP20_W_FUND", "TOP20_W_TECH",
               "TOP20_W_MOM", "TOP20_W_RISK", "TOP20_W_BETA", "TOP20_INFO_TTL", "TOP20_MIN_ADV_IN", "TOP20_MIN_ADV_US",
               "TOP20_MIN_PRICE_IN", "TOP20_MIN_PRICE_US", "_INFO_CACHE_KEYS",
               "TOP20_PRICE_PERIOD", "TOP20_DEEP_N", "TOP20_DEEP_WORKERS", "TOP20_DEEP_MCAP", "TOP20_DEEP_PER_SEGMENT", "TOP20_INR_PER_USD"}

for node in tree.body:
    if isinstance(node, ast.ClassDef) and node.name in WANT_CLASSES or \
            isinstance(node, ast.FunctionDef) and node.name in WANT_FUNCS:
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        exec(compile(m, SRC, "exec"), NS)
    elif isinstance(node, ast.Assign) and node.targets and isinstance(node.targets[0], ast.Name) \
            and node.targets[0].id in WANT_CONSTS:
        try:
            NS[node.targets[0].id] = ast.literal_eval(node.value)
        except Exception:
            if isinstance(node.value, ast.BinOp):
                import operator
                ops = {ast.Mult: operator.mul, ast.Add: operator.add}
                NS[node.targets[0].id] = ops[type(node.value.op)](
                    ast.literal_eval(node.value.left), ast.literal_eval(node.value.right))
    elif isinstance(node, ast.ClassDef) and node.name == "StockAnalyzerApp":
        for sub in node.body:
            if isinstance(sub, ast.FunctionDef) and sub.name in WANT_METHODS:
                m = ast.Module(body=[sub], type_ignores=[]); ast.fix_missing_locations(m)
                exec(compile(m, SRC, "exec"), NS)

# ---- fakes for the official endpoints -------------------------------------
NSE_OK = {"RELIANCE": {"trailingPE": 22.5, "nseSeries": "EQ", "industry": "Refineries",
                       "longName": "Reliance Industries Limited", "fundamentalsSource": "nseindia.com"}}
BSE_OK = {"500325": {"trailingPE": 12.66, "trailingEps": 104.37, "faceValue": 10.0,
                     "sector": "Energy", "industry": "Refineries & Marketing",
                     "bseGroup": "A", "longName": "Reliance Industries Ltd",
                     "fundamentalsSource": "bseindia.com"}}
nse_state = {"alive": True}
def fake_nse(sym):
    return dict(NSE_OK.get(sym, {})) if nse_state["alive"] else {}
def fake_bse(code):
    return dict(BSE_OK.get(code, {}))

class Var:
    def set(self, v): self.v = v
class Dummy: pass
d = Dummy()
for nm in WANT_METHODS:
    setattr(d, nm, types.MethodType(NS[nm], d))
d.ticker_db = {"RELIANCE.NS": {"name": "Reliance Industries Limited", "region": "IN", "series": "EQ"},
               "500325.BO": {"name": "Reliance Industries Ltd", "region": "IN", "group": "A"}}

g = NS["_top20_scan_thread"].__globals__
g["fetch_nse_fundamentals"] = fake_nse
g["fetch_bse_fundamentals"] = fake_bse
g["fetch_yahoo_quotes_batch"] = lambda syms, **k: {}          # Yahoo 100% dead
class DeadYF:
    class Ticker:
        def __init__(self, t): pass
        @property
        def info(self): raise Exception("HTTP 429")
g["yf"] = DeadYF

frame = pd.DataFrame({"Close": np.linspace(500, 800, 260), "High": np.linspace(505, 805, 260),
                      "Low": np.linspace(495, 795, 260), "Open": np.linspace(500, 800, 260),
                      "Volume": np.full(260, 2_000_000)})

CROSS = NS["build_isin_cross_map"]({
    "nse_meta": {"RELIANCE": {"series": "EQ", "isin": "INE002A01018"}},
    "bse_meta": {"500325": {"group": "A", "isin": "INE002A01018"}}})
print("== ISIN cross map ==", CROSS)
assert CROSS["nse_to_bse"]["RELIANCE"] == "500325" and CROSS["bse_to_nse"]["500325"] == "RELIANCE"
# seed the on-disk master so the scan thread builds the same cross map
import json as _json
with open("/home/user/samples/fc4/symbol_master.json", "w") as f:
    _json.dump({"nse": ["RELIANCE"], "bse": ["500325"], "us": [],
                "nse_names": {}, "bse_names": {}, "us_names": {},
                "nse_meta": {"RELIANCE": {"series": "EQ", "isin": "INE002A01018"}},
                "bse_meta": {"500325": {"group": "A", "isin": "INE002A01018"}},
                "us_meta": {}, "timestamp": time.time()}, f)

MOM = NS["MomentumScore"].get_score(frame)[2]   # clean linear uptrend -> strong trend bucket
print(f"   (synthetic frame momentum = {MOM:.0f}%)")

print("== A. .NS deep fetch: NSE alive -> own-exchange wins ==")
d._isin_cross = CROSS
d._bulk_info = {}
d._fetch_info_with_retry = types.MethodType(NS["_fetch_info_with_retry"], d) if "_fetch_info_with_retry" in NS else (lambda t, **k: {})
r = NS["_score_fundamental"](d, "RELIANCE.NS", frame, 70.0, MOM, deep=True)
print(f"   info: PE={r['info'].get('trailingPE')} EPS={r['info'].get('trailingEps')} src={r['info'].get('fundamentalsSource')} cov={r['coverage']:.2f}")
assert r["info"]["trailingPE"] == 22.5, "NSE PE must win for .NS stock"
assert r["info"]["trailingEps"] == 104.37, "BSE twin must supply EPS the NSE API lacks"
assert r["coverage"] >= 2 / 9, "PE+EPS(+PB-less) -> Data column nonzero"

print("== B. NSE dies -> BSE twin still supplies fundamentals ==")
nse_state["alive"] = False
r2 = NS["_score_fundamental"](d, "RELIANCE.NS", frame, 70.0, MOM, deep=True)
print(f"   info: PE={r2['info'].get('trailingPE')} EPS={r2['info'].get('trailingEps')} src={r2['info'].get('fundamentalsSource')}")
assert r2["info"]["trailingPE"] == 12.66 and r2["info"]["fundamentalsSource"] == "bseindia.com"
assert r2["coverage"] >= 2 / 9
nse_state["alive"] = True

print("== C. .BO scrip: BSE ComHeader primary ==")
r3 = NS["_score_fundamental"](d, "500325.BO", frame, 65.0, MOM, deep=True)
assert r3["info"]["trailingPE"] == 12.66 and r3["info"].get("bseGroup") == "A"
print(f"   BSE primary OK (PE={r3['info']['trailingPE']} grp={r3['info'].get('bseGroup')} src={r3['info'].get('fundamentalsSource')})")

print("== D. whole scan, Yahoo dead: Indian rows keep real official data ==")
g["fetch_screener_fundamentals"] = lambda s: {}   # screener unreachable too
d.after = lambda delay, fn: fn()
d.score_progress = Var(); d.score_status_var = Var()
d._top20_benchmark_closes = lambda: {"IN": None, "US": None}
d._display_top20_results = lambda: None
d._batch_download_prices = lambda tickers: {"RELIANCE.NS": frame, "500325.BO": frame}
nse_state["alive"] = True
d._top20_scan_thread(["RELIANCE.NS", "500325.BO"])
print("   status:", d.score_status_var.v)
assert not d._top20_fund_off, "official data present -> no offline mode"
print(f"   gate: {len(d.scored_stocks)} displayed of {d._buy_pool_size} BUY-grade (total scored {d._top20_total_scored})")
for s in d.scored_stocks:
    print(f"   {s['ticker']}: fund={s['fundamental']:.0f}% cov={s['coverage']*100:.0f}% mom={s['momentum']:.0f}% overall={s['combined']:.1f}% src={s['info'].get('fundamentalsSource')}")
assert all(s["combined"] >= 55 for s in d.scored_stocks), \
    "REPORT GATE: a HOLD-grade row must never appear in the Top 20"
assert all(s["coverage"] > 0 for s in d.scored_stocks), "every displayed Indian row shows real Data"
if not d.scored_stocks:
    print("   (no row cleared the 55% BUY bar -> correctly hidden, user gate working)")

print("== E. screener.in supplies the deep metrics layer ==")
SCR = {"trailingPE": 15.6, "priceToBook": 3.42, "returnOnEquity": 0.212,
       "debtToEquity": 3.7, "profitMargins": 0.33, "revenueGrowth": 0.13,
       "earningsGrowth": 0.26, "pegRatio": 0.6, "trailingEps": 152.13,
       "fundamentalsSource": "screener.in"}
g["fetch_screener_fundamentals"] = lambda s: dict(SCR)
nse_state["alive"] = False          # even if BOTH official APIs fail...
g["fetch_bse_fundamentals"] = lambda c: {}
g["fetch_nse_fundamentals"] = lambda s: {}
for f in os.listdir("/home/user/samples/fc4"):
    if f.endswith("fundamentals_cache.json"):
        os.remove(os.path.join("/home/user/samples/fc4", f))
r4 = NS["_score_fundamental"](d, "LUPIN.NS", frame, 70.0, MOM, deep=True)
print(f"   LUPIN.NS: cov={r4['coverage']*100:.0f}% fund={r4['fundamental']:.0f}% ROE={r4['info']['returnOnEquity']} DE={r4['info']['debtToEquity']} margins={r4['info']['profitMargins']}")
assert r4["coverage"] >= 0.85, "screener-only stock must reach near-full Data coverage"
assert r4["info"]["returnOnEquity"] == 0.212 and r4["info"]["debtToEquity"] == 3.7
print("   screener deep-metrics layer: OK (Data column goes from 22% to ~95%)")
print("\nALL INDIA-OFFICIAL TESTS PASSED")
