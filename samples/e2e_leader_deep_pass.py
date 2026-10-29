#!/usr/bin/env python3
"""Proves the fundamentals fix: per-ticker network fetches now run ONLY for
the TOP20_DEEP_N provisional leaders (the old universe-wide per-ticker storm
is what got Yahoo/NSE to rate-limit the connection and produced the all-0%
Fund/Data report), and the displayed rows carry real fundamentals afterwards."""
import ast, types, os, time, threading, logging
import numpy as np, pandas as pd

SRC = "/home/user/stock_analyzer_pro_v3_5_1.fixed.py"
os.makedirs("/home/user/samples/fc3", exist_ok=True)
for f in os.listdir("/home/user/samples/fc3"):
    os.remove(os.path.join("/home/user/samples/fc3", f))
tree = ast.parse(open(SRC).read())

NS = {"os": os, "time": time, "threading": threading, "np": np, "pd": pd,
      "logging": logging, "log": logging.getLogger("sim"),
      "json": __import__("json"), "urllib": __import__("urllib"), "re": __import__("re"),
      "random": __import__("random"),
      "ThreadPoolExecutor": __import__("concurrent.futures", fromlist=["ThreadPoolExecutor"]).ThreadPoolExecutor,
      "as_completed": __import__("concurrent.futures", fromlist=["as_completed"]).as_completed,
      "CACHE_DIR": "/home/user/samples/fc3",
      "_BUILTIN_US_ETFS": ("SPY", "QQQ", "IWM"),
      "_COMPANY_STOP": {"COMMON","STOCK","SHARES","ORDINARY","CLASS","INC","LTD","LIMITED","CORP","CORPORATION","CO","COMPANY","PLC","THE","AND","OF","NEW","HOLDINGS","HOLDING","GROUP","ADR","ADS","DEPOSITARY","RECEIPT","RECEIPTS","LP","LLC","SA","AG","NV","SE","EQUITY"},
      "_is_rate_limit": lambda e: "429" in str(e),
      "_yf_quote_session": {"opener": None, "crumb": None, "ts": 0.0},
      "_yf_quote_lock": threading.Lock()}

WANT_METHODS = {"_top20_scan_thread", "_score_fundamental", "_info_cache",
                "_save_info_cache", "_top20_passes_hard_filters", "_fetch_info_with_retry"}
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

d = Dummy()
for nm in WANT_METHODS:
    setattr(d, "__wrapped_" + nm, None)  # placeholders, real bindings below
for nm in WANT_METHODS - {"_fetch_info_with_retry"}:
    setattr(d, nm, types.MethodType(NS[nm], d))
d.after = lambda delay, fn: fn()
d.score_progress = Var(); d.score_status_var = Var()
d.ticker_db = {}
d._top20_benchmark_closes = lambda: {"IN": None, "US": None}
d._display_top20_results = lambda: None

# 200 ticker universe; technical strength increases with index so the
# provisional order is fully determined.
N = 200
def mkframe(drift, seed):
    rng = np.random.default_rng(seed)
    n = 260
    p = 100 * np.exp(np.cumsum(rng.normal(drift, 0.010, n)))
    return pd.DataFrame({"Close": p, "High": p * 1.01, "Low": p * 0.99,
                         "Open": p, "Volume": np.full(n, 2_000_000)})
TICKERS = [f"SIM{i:03d}" for i in range(N)]
FRAMES = {t: mkframe(0.0002 + 0.00002 * i, i) for i, t in enumerate(TICKERS)}
d._batch_download_prices = lambda tickers: dict(FRAMES)

# bulk seed: THIN fundamentals for everyone (PE only -> coverage 1/8)
g = NS["_top20_scan_thread"].__globals__
g["fetch_yahoo_quotes_batch"] = lambda syms, **k: {s: {"trailingPE": 18.0, "longName": f"{s} Corp"} for s in syms}
g["fetch_bse_fundamentals"] = lambda c: {}
g["fetch_nse_fundamentals"] = lambda s: {}

calls = []
FULL = {"trailingPE": 13.0, "priceToBook": 2.0, "returnOnEquity": 0.28,
        "debtToEquity": 25.0, "profitMargins": 0.26, "revenueGrowth": 0.22,
        "currentRatio": 2.1, "pegRatio": 0.8, "trailingEps": 7.5}
def counting_fetch(ticker, **k):
    calls.append(ticker)
    return dict(FULL)
d._fetch_info_with_retry = counting_fetch

d._top20_scan_thread(TICKERS)

print("== per-ticker fetch confinement ==")
print(f"   candidates: {N} | _fetch_info_with_retry calls: {len(calls)} (cap {NS['TOP20_DEEP_N']})")
assert len(calls) == min(NS["TOP20_DEEP_N"], N), "per-ticker calls must be EXACTLY the leader count"
assert len(set(calls)) == len(calls), "no ticker fetched twice"
print("   universe-wide per-ticker storm eliminated: OK")

print("== displayed rows carry real fundamentals ==")
status = d.score_status_var.v
print("   status:", status)
assert not d._top20_fund_off, "deep pass succeeded -> strict mode"
top = d.scored_stocks[0]
print(f"   #1 {top['ticker']}: fund={top['fundamental']:.0f}% adj={top['fundamental_adj']:.1f} "
      f"cov={top['coverage']*100:.0f}% tech={top['technical']:.0f}% mom={top['momentum']:.0f}% risk={top['risk']:.0f}% overall={top['combined']:.1f}%")
assert top["coverage"] == 1.0 and top["fundamental"] >= 90, "leader rows must show full Data + Fund"
assert "momentum" in top, "result dict must carry the Momentum bucket"
for s in d.scored_stocks:
    assert s["coverage"] >= 0.5, f"displayed row {s['ticker']} still has thin data!"
    assert s["combined"] >= 55, "REPORT GATE: only STRONG BUY / BUY rows may be displayed"
strict = (top["fundamental_adj"] * 0.50 + top["technical"] * 0.20
          + top["momentum"] * 0.10 + top["risk"] * 0.10
          + top.get("beta_pct", 0.0) * 0.10)
assert abs(top["combined"] - strict) < 0.01, "healthy mode keeps the strict 50/20/10/10/10 formula"
print("   Fund./Data columns real on every displayed row (no 0% wall): OK")
print(f"   report gate: {len(d.scored_stocks)} shown of {d._buy_pool_size} BUY-grade (of {d._top20_total_scored} scored)")

print("== market-cap leader guarantee (user bug: NVDA/MU-class names never surfaced) ==")
# Rebuild: SIM000 is the WEAKEST provisional ticker but carries a mega market cap.
# Without the mcap ladder it would only ever be scored on the thin 3/9 bulk quote;
# with ladder it MUST be deep-fetched even though it is not a provisional leader.
# --- add mid/micro-cap leaders: each cap segment must reach the deep pass ---
SEED_SEG = {s: {"trailingPE": 18.0, "longName": f"{s} Corp"} for s in TICKERS}
SEED_SEG["SIM050"] = {"trailingPE": 14.0, "longName": "Mid Corp", "marketCap": 5e8}      # US mid
SEED_SEG["SIM130"] = {"trailingPE": 11.0, "longName": "Micro Corp", "marketCap": 8e7}     # US micro
SEED_SEG["RELIANCE.NS"] = {"trailingPE": 20.0, "longName": "Reliance", "marketCap": 1.6e13}  # IN mega
g["fetch_yahoo_quotes_batch"] = lambda syms, **k: dict(SEED_SEG)
TICKERS_SEG = TICKERS + ["RELIANCE.NS"]
FRAMES_SEG = dict(FRAMES); FRAMES_SEG["RELIANCE.NS"] = mkframe(0.0003, 999)
calls3 = []
d3 = Dummy()
for nm in WANT_METHODS - {"_fetch_info_with_retry"}:
    setattr(d3, nm, types.MethodType(NS[nm], d3))
d3.after = lambda delay, fn: fn()
d3.score_progress = Var(); d3.score_status_var = Var()
d3.ticker_db = {}
d3._top20_benchmark_closes = lambda: {"IN": None, "US": None}
d3._display_top20_results = lambda: None
_c3 = {}
d3._info_cache = lambda: _c3
d3._save_info_cache = lambda: None
d3._batch_download_prices = lambda tickers: FRAMES_SEG
d3._fetch_info_with_retry = lambda ticker, **k: (calls3.append(ticker), dict(FULL))[1]
d3._top20_scan_thread(TICKERS_SEG)
exp_seg = {"SIM050", "SIM130", "RELIANCE.NS"}
got = exp_seg & set(calls3)
print(f"   segment leaders deep-fetched: {sorted(got)} of {sorted(exp_seg)}")
assert got == exp_seg, "every cap segment (incl. IN mega) must reach the deep pass"
print(f"   per-ticker calls: {len(calls3)} | US mid + US micro + IN mega all covered: OK")

calls2 = []
d2 = Dummy()
for nm in WANT_METHODS - {"_fetch_info_with_retry"}:
    setattr(d2, nm, types.MethodType(NS[nm], d2))
d2.after = lambda delay, fn: fn()
d2.score_progress = Var(); d2.score_status_var = Var()
d2.ticker_db = {}
d2._top20_benchmark_closes = lambda: {"IN": None, "US": None}
d2._display_top20_results = lambda: None
d2._batch_download_prices = lambda tickers: dict(FRAMES)
# isolated in-memory info cache: d's run-1 saved fresh disk entries, which would
# otherwise skip the bulk seed in run 2 (the real app keeps mcap in ITS cache)
_d2_cache = {}
d2._info_cache = lambda: _d2_cache
d2._save_info_cache = lambda: None
SEED = {s: {"trailingPE": 18.0, "longName": f"{s} Corp"} for s in TICKERS}
SEED["SIM000"] = {"trailingPE": 22.0, "longName": "Giant Corp", "marketCap": 3.2e12}
SEED["SIM007"] = {"trailingPE": 15.0, "longName": "Big Corp", "marketCap": 8e11}
g["fetch_yahoo_quotes_batch"] = lambda syms, **k: dict(SEED)
d2._fetch_info_with_retry = lambda ticker, **k: (calls2.append(ticker), dict(FULL))[1]
d2._top20_scan_thread(TICKERS)
ladder = NS["TOP20_DEEP_MCAP"]
print(f"   per-ticker calls: {len(calls2)} (expected {min(NS['TOP20_DEEP_N'], N)} + 2 mcap giants)")
assert len(calls2) == min(NS["TOP20_DEEP_N"], N) + 2, "mcap giants must extend the deep pass"
assert "SIM000" in calls2 and "SIM007" in calls2, "giant-mcap non-leaders forced into deep pass"
shown = {s["ticker"]: s for s in d2.scored_stocks}
assert "SIM000" not in shown or shown["SIM000"]["coverage"] >= 0.5, \
    "a leaderboard row must never carry thin 3-metric data"
print(f"   SIM000 deep-fetched={'SIM000' in calls2}; shown rows all carry deep data")
print("   market-cap leader guarantee: OK")

# restore thin seed for any later code
g["fetch_yahoo_quotes_batch"] = lambda syms, **k: {s: {"trailingPE": 18.0, "longName": f"{s} Corp"} for s in syms}

print("== provisional-only tail stays honestly thin ==")
tail_cov = []
# rebuild provisional picture: non-leader tickers were never deep-fetched
nonleaders = set(TICKERS) - set(calls)
print(f"   non-leader tickers never per-ticker fetched: {len(nonleaders)}")
assert nonleaders, "with 200 candidates most must skip deep fetch"
print("\nALL LEADER DEEP-PASS TESTS PASSED")
