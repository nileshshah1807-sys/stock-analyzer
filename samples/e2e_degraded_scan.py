#!/usr/bin/env python3
"""Simulated full scan: (A) Yahoo outage mode -> weights redistribute, stocks
can still be BUY/STRONG BUY; (B) healthy bulk-fundamentals mode -> strict blend."""
import ast, types, json, os, time, random, re, threading, logging, urllib.request
import numpy as np, pandas as pd
from concurrent.futures import ThreadPoolExecutor, as_completed

SRC = "/home/user/stock_analyzer_pro_v3_5_1.fixed.py"
os.makedirs("/home/user/samples/fc2", exist_ok=True)
tree = ast.parse(open(SRC).read())

NS = {"os": os, "json": json, "time": time, "random": random, "re": re,
      "urllib": urllib, "logging": logging, "log": logging.getLogger("sim"),
      "threading": threading, "np": np, "pd": pd,
      "ThreadPoolExecutor": ThreadPoolExecutor, "as_completed": as_completed,
      "CACHE_DIR": "/home/user/samples/fc2", "_BUILTIN_US_ETFS": ("SPY", "QQQ", "IWM"),
      "_COMPANY_STOP": {"COMMON","STOCK","SHARES","ORDINARY","CLASS","INC","LTD","LIMITED","CORP","CORPORATION","CO","COMPANY","PLC","THE","AND","OF","NEW","HOLDINGS","HOLDING","GROUP","ADR","ADS","DEPOSITARY","RECEIPT","RECEIPTS","LP","LLC","SA","AG","NV","SE","EQUITY"},
      "_is_rate_limit": lambda e: "429" in str(e),
      "_yf_quote_session": {"opener": None, "crumb": None, "ts": 0.0},
      "_yf_quote_lock": threading.Lock()}

WANT_METHODS = {"_top20_scan_thread", "_score_fundamental", "_fetch_info_with_retry",
                "_info_cache", "_save_info_cache", "_top20_passes_hard_filters"}
WANT_CLASSES = {"FundamentalAnalysis", "TechnicalScore", "MomentumScore", "RiskScore", "TechnicalIndicators",
                "BetaScore"}
WANT_CONSTS = {"TOP20_MIN_BARS", "TOP20_SCAN_WORKERS", "TOP20_W_FUND", "TOP20_W_TECH",
               "TOP20_W_MOM", "TOP20_W_RISK", "TOP20_W_BETA", "TOP20_INFO_TTL", "TOP20_MIN_ADV_IN", "TOP20_MIN_ADV_US",
               "TOP20_MIN_PRICE_IN", "TOP20_MIN_PRICE_US", "_INFO_CACHE_KEYS",
               "TOP20_PRICE_PERIOD", "TOP20_DEEP_N", "TOP20_DEEP_WORKERS", "TOP20_DEEP_MCAP", "TOP20_DEEP_PER_SEGMENT", "TOP20_INR_PER_USD"}

for node in tree.body:
    if isinstance(node, ast.ClassDef) and node.name in WANT_CLASSES or isinstance(node, ast.FunctionDef) and node.name in ("_dedupe_top", "_company_key", "beta_from_closes", "top20_mcap_bucket"):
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
                NS[node.targets[0].id] = ops[type(node.value.op)](ast.literal_eval(node.value.left),
                                                                   ast.literal_eval(node.value.right))
    elif isinstance(node, ast.ClassDef) and node.name == "StockAnalyzerApp":
        for sub in node.body:
            if isinstance(sub, ast.FunctionDef) and sub.name in WANT_METHODS:
                m = ast.Module(body=[sub], type_ignores=[]); ast.fix_missing_locations(m)
                exec(compile(m, SRC, "exec"), NS)

class Var:
    def set(self, v): self.v = v
class Dummy: pass

def make_app():
    d = Dummy()
    for nm in WANT_METHODS:
        setattr(d, nm, types.MethodType(NS[nm], d))
    d.after = lambda delay, fn: fn()
    d.score_progress = Var(); d.score_status_var = Var()
    d.ticker_db = {}
    d._top20_benchmark_closes = lambda: {"IN": None, "US": None}
    d._display_top20_results = lambda: None
    return d

# fake 1y price data: liquid uptrends of varying strength
def mkframe(drift, price=100.0, vol=2e6):
    rng = np.random.default_rng(42)
    n = 260
    p = price * np.exp(np.cumsum(rng.normal(drift, 0.011, n)))
    return pd.DataFrame({"Close": p, "High": p * 1.01, "Low": p * 0.99,
                         "Open": p, "Volume": np.full(n, vol)})
TICKERS = [f"SIM{i}" for i in range(6)]
FRAMES = {t: mkframe(0.0015 - i * 0.0003) for i, t in enumerate(TICKERS)}

print("== A. YAHOO OUTAGE: .info raises, bulk empty ==")
for f in os.listdir("/home/user/samples/fc2"):   # cold machine, no cache
    os.remove(os.path.join("/home/user/samples/fc2", f))
class OutageYF:
    class Ticker:
        def __init__(self, t): self.t = t
        @property
        def info(self): raise Exception("HTTP 500 Internal Server Error")
NS["top_thread_globals"] = None
g = NS["_top20_scan_thread"].__globals__
g["yf"] = OutageYF
g["fetch_yahoo_quotes_batch"] = lambda syms, **k: {}          # bulk also dead
g["fetch_bse_fundamentals"] = lambda c: {}
g["fetch_nse_fundamentals"] = lambda s: {}

app = make_app()
app._batch_download_prices = lambda tickers: dict(FRAMES)
app._top20_scan_thread(TICKERS)
print("   status:", app.score_status_var.v)
assert app._top20_fund_off is True, "outage must be detected"
assert "fundamentals offline" in app.score_status_var.v
top = app.scored_stocks[0]
t_expect = (top['technical'] * 0.20 + top['momentum'] * 0.10 + top['risk'] * 0.10) / 0.40
print(f"   #1 {top['ticker']}: fund={top['fundamental']:.0f}% cov={top['coverage']:.2f} tech={top['technical']:.0f}% mom={top['momentum']:.0f}% risk={top['risk']:.0f}% combined={top['combined']:.1f}%")
assert abs(top['combined'] - t_expect) < 0.51, "weights must redistribute to Tech+Mom+Risk"
assert top['combined'] > 60, "best stocks must clear HOLD under redistribution"
n_buy = sum(1 for s in app.scored_stocks if s['combined'] >= 55)
print(f"   ratings breakdown: {n_buy} BUY-or-better out of {len(app.scored_stocks)} shown")
assert n_buy > 0, "outage mode must still surface BUY ratings"

print("== B. HEALTHY: bulk quotes carry full fundamentals ==")
FULL = {"trailingPE": 16.0, "priceToBook": 2.5, "returnOnEquity": 0.22,
        "debtToEquity": 35, "profitMargins": 0.24, "revenueGrowth": 0.18,
        "currentRatio": 1.8, "pegRatio": 0.9, "trailingEps": 6.2, "longName": "Simulated Corp"}
g["fetch_yahoo_quotes_batch"] = lambda syms, **k: {s: dict(FULL) for s in syms}
for f in os.listdir("/home/user/samples/fc2"):   # fresh cache
    os.remove(os.path.join("/home/user/samples/fc2", f))
app2 = make_app()
app2._batch_download_prices = lambda tickers: dict(FRAMES)
app2._top20_scan_thread(TICKERS)
print("   status:", app2.score_status_var.v)
assert app2._top20_fund_off is False, "healthy scan must not trigger redistribution"
top2 = app2.scored_stocks[0]
strict = (top2['fundamental_adj'] * 0.50 + top2['technical'] * 0.20
          + top2['momentum'] * 0.10 + top2['risk'] * 0.10
          + top2.get('beta_pct', 0.0) * 0.10)
print(f"   #1 {top2['ticker']}: fund={top2['fundamental']:.0f}% cov={top2['coverage']:.2f} mom={top2['momentum']:.0f}% combined={top2['combined']:.1f}% (strict={strict:.1f})")
assert top2['coverage'] == 1.0 and abs(top2['combined'] - strict) < 0.01
assert "fundamentals offline" not in app2.score_status_var.v
print("   cache written:", os.path.exists("/home/user/samples/fc2/fundamentals_cache.json"))
assert os.path.exists("/home/user/samples/fc2/fundamentals_cache.json")
print("\nALL SCAN-MODE TESTS PASSED")
