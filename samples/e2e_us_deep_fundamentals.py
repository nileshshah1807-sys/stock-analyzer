#!/usr/bin/env python3
"""E2E for the US deep-fundamentals fix (the all-33% Fund bug in the US Top-20):
  A) quoteSummary v10 fetched via the app's OWN cookie+crumb session (not
     yfinance's broken .info): URL carries modules+crumb, raw->float mapping,
     401 forces a session rebuild;
  B) the unauthenticated fundamentals-timeseries API computes ROE / margins /
     growth / D-E / current ratio when v10 is down;
  C) both down -> {} (never raises), bulk seed still scores;
  D) every emitted scorer key survives the _INFO_CACHE_KEYS disk-cache filter;
  E) FundamentalAnalysis.get_score: bulk seed alone = 33% coverage (the bug),
     seed + deep layer = 89-100% (the fix) - plus a live network probe.
"""
import ast, json, os, time, random, threading, logging
import urllib.request, urllib.parse, urllib.error

SRC = "/home/user/stock_analyzer_pro_v3_5_1.fixed.py"
tree = ast.parse(open(SRC).read())

WANT_FUNCS = {"fetch_yahoo_quote_summary", "fetch_yahoo_timeseries_metrics",
              "fetch_us_deep_fundamentals", "_yahoo_quote_session"}
WANT_CLASSES = {"FundamentalAnalysis"}
WANT_CONSTS = {"USER_AGENTS", "_INFO_CACHE_KEYS", "_yf_quote_session"}

NS = {"json": json, "time": time, "random": random, "threading": threading,
      "urllib": urllib, "os": os,
      "log": logging.getLogger("usdeep"),
      "_yf_quote_lock": threading.Lock(),
      "_yf_quote_session": {"opener": None, "crumb": None, "ts": 0.0, "ua": None}}

for node in tree.body:
    if isinstance(node, ast.ClassDef) and node.name in WANT_CLASSES:
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        exec(compile(m, SRC, "exec"), NS)
    elif isinstance(node, ast.FunctionDef) and node.name in WANT_FUNCS:
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        exec(compile(m, SRC, "exec"), NS)
    elif isinstance(node, ast.Assign) and node.targets and isinstance(node.targets[0], ast.Name) \
            and node.targets[0].id in WANT_CONSTS:
        try:
            NS[node.targets[0].id] = ast.literal_eval(node.value)
        except Exception:
            pass

REAL_SESSION = NS["_yahoo_quote_session"]     # keep for the live probe

# ---------------------------------------------------------------- A1/A2
print("== A1. quoteSummary v10 via the app's own cookie+crumb session ==")
CANNED_V10 = {"quoteSummary": {"result": [{
    "financialData": {"returnOnEquity": {"raw": 1.4875, "fmt": "148.75%"},
                      "profitMargins": {"raw": 0.2762}, "revenueGrowth": {"raw": 0.164},
                      "debtToEquity": {"raw": 78.445}, "currentRatio": {"raw": 1.003},
                      "operatingMargins": {"raw": 0.31}, "returnOnAssets": {"raw": 0.22},
                      "earningsGrowth": {"raw": 0.27}, "grossMargins": {"raw": 0.46},
                      "quickRatio": {"raw": 0.88}, "totalCash": {"raw": 5.5e10},
                      "totalDebt": {"raw": 9.8e10}, "totalRevenue": {"raw": 4.0e11}},
    "defaultKeyStatistics": {"pegRatio": {"raw": 1.9}, "trailingEps": {"raw": 7.29},
                             "forwardEps": {"raw": 7.9}, "forwardPE": {"raw": 28.0},
                             "priceToBook": {"raw": 45.1}, "payoutRatio": {"raw": 0.15},
                             "beta": {"raw": 1.2}},
    "summaryDetail": {"trailingPE": {"raw": 31.2}, "dividendYield": {"raw": 0.0041},
                      "marketCap": {"raw": 3.2e12}, "averageDailyVolume10Day": {"raw": 5.2e7}},
    "price": {"longName": "Apple Inc.", "shortName": "Apple",
              "marketCap": {"raw": 3.2e12}, "regularMarketPrice": {"raw": 227.5}},
    "assetProfile": {"sector": "Technology", "industry": "Consumer Electronics",
                     "country": "United States"}}], "error": None}}

class FakeResp:
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self): return json.dumps(CANNED_V10).encode()

class FakeOpener:
    def __init__(self): self.urls = []
    def open(self, req, timeout=None):
        self.urls.append(req.full_url)
        return FakeResp()

fake_opener = FakeOpener()
sess = lambda force=False: (fake_opener, "TESTCRUMB")
NS["_yahoo_quote_session"] = sess
NS["_yf_quote_session"] = {"opener": fake_opener, "crumb": "TESTCRUMB",
                           "ts": time.time(), "ua": "UA-TEST"}
v10 = NS["fetch_yahoo_quote_summary"]("AAPL")
assert any("modules=" in u and "crumb=TESTCRUMB" in u and "/AAPL?" in u for u in fake_opener.urls), \
    "v10 request must hit quoteSummary/AAPL with modules + session crumb"
assert v10["returnOnEquity"] == 1.4875 and v10["profitMargins"] == 0.2762
assert v10["debtToEquity"] == 78.445 and v10["currentRatio"] == 1.003
assert v10["pegRatio"] == 1.9 and v10["trailingEps"] == 7.29 and v10["trailingPE"] == 31.2
assert v10["sector"] == "Technology" and v10["longName"] == "Apple Inc."
assert v10["currentPrice"] == 227.5 and v10["marketCap"] == 3.2e12
print(f"   mapped {len(v10)} fields: ROE {v10['returnOnEquity']:.1f}, PM {v10['profitMargins']:.1%}, "
      f"RevG {v10['revenueGrowth']:+.1%}, D/E {v10['debtToEquity']}, currR {v10['currentRatio']}, PEG {v10['pegRatio']}")

print("== A2. 401 Invalid Crumb -> session force-rebuild, retry succeeds ==")
class FlakyOpener(FakeOpener):
    def __init__(self): super().__init__(); self.fails = 0
    def open(self, req, timeout=None):
        if self.fails == 0:
            self.fails += 1
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)
        return super().open(req, timeout)
flaky = FlakyOpener()
force_calls = []
def sess_refresh(force=False):
    force_calls.append(force)
    return flaky, "FRESHCRUMB" if force else "STALECRUMB"
NS["_yahoo_quote_session"] = sess_refresh
NS["_yf_quote_session"] = {"opener": flaky, "crumb": "STALECRUMB", "ts": time.time(), "ua": "UA-TEST"}
v10b = NS["fetch_yahoo_quote_summary"]("AAPL")
assert v10b.get("returnOnEquity") == 1.4875, "must recover after 401"
assert True in force_calls, "401 must force a fresh cookie+crumb session"
assert any("crumb=FRESHCRUMB" in u for u in flaky.urls)
print(f"   stale crumb -> 401 -> refreshed session -> OK ({len(flaky.urls)} requests)")

# ---------------------------------------------------------------- A3
print("== A3. coverage proof: 33% bulk seed -> full deep layer ==")
GS = NS["FundamentalAnalysis"].get_score
seed = {"trailingPE": 21.0, "forwardPE": 19.0, "trailingEps": 3.4,
        "marketCap": 5e9, "priceToBook": 2.5, "dividendYield": 0.01}
_, _, _, _, cov_bug = GS(seed)
assert abs(cov_bug - 30.0 / 90.0) < 1e-9, "bulk seed alone = exactly the 33% in the bug report"
merged = dict(seed)                       # replicate the deep-pass merge rule:
for k, v in v10.items():                  # exchange/seed values win; deep FILLS gaps
    if v not in (None, "", "N/A") and k not in merged:
        merged[k] = v
_, _, f_pct, _, cov_fix = GS(merged)
assert cov_fix >= 8.0 / 9.0 - 1e-9, f"deep layer must take coverage to >=89%, got {cov_fix:.0%}"
print(f"   coverage {cov_bug:.0%} (the bug) -> {cov_fix:.0%} (the fix); fund pct {f_pct:.1f}%")

# ---------------------------------------------------------------- B
print("== B. v10 down -> unauth'd timeseries still computes the big four ==")
NS["_yahoo_quote_session"] = lambda force=False: (None, None)   # quote session dead
CANNED_TS = {"timeseries": {"result": [
    {"meta": {"type": ["trailingNetIncome"]}, "trailingNetIncome": [
        {"asOfDate": "2024-09-28", "reportedValue": {"raw": 9.4e10}},
        {"asOfDate": "2025-09-27", "reportedValue": {"raw": 1.0e11}}]},
    {"meta": {"type": ["trailingTotalRevenue"]}, "trailingTotalRevenue": [
        {"asOfDate": "2025-09-27", "reportedValue": {"raw": 4.1e11}}]},
    {"meta": {"type": ["annualTotalRevenue"]}, "annualTotalRevenue": [
        {"asOfDate": "2023-09-30", "reportedValue": {"raw": 3.8e11}},
        {"asOfDate": "2024-09-28", "reportedValue": {"raw": 3.9e11}},
        {"asOfDate": "2025-09-27", "reportedValue": {"raw": 4.05e11}}]},
    {"meta": {"type": ["annualNetIncome"]}, "annualNetIncome": [
        {"asOfDate": "2024-09-28", "reportedValue": {"raw": 9.0e10}},
        {"asOfDate": "2025-09-27", "reportedValue": {"raw": 9.9e10}}]},
    {"meta": {"type": ["quarterlyStockholdersEquity"]}, "quarterlyStockholdersEquity": [
        {"asOfDate": "2025-06-28", "reportedValue": {"raw": 7.0e10}}]},
    {"meta": {"type": ["quarterlyTotalDebt"]}, "quarterlyTotalDebt": [
        {"asOfDate": "2025-06-28", "reportedValue": {"raw": 9.0e10}}]},
    {"meta": {"type": ["annualCurrentAssets"]}, "annualCurrentAssets": [
        {"asOfDate": "2025-09-27", "reportedValue": {"raw": 1.4e11}}]},
    {"meta": {"type": ["annualCurrentLiabilities"]}, "annualCurrentLiabilities": [
        {"asOfDate": "2025-09-27", "reportedValue": {"raw": 1.3e11}}]}], "error": None}}
ts_urls = []
real_urlopen = urllib.request.urlopen
def fake_urlopen(req, timeout=None, **k):
    ts_urls.append(req.full_url)
    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return json.dumps(CANNED_TS).encode()
    return R()
urllib.request.urlopen = fake_urlopen
try:
    deep = NS["fetch_us_deep_fundamentals"]("AAPL")
finally:
    urllib.request.urlopen = real_urlopen
assert ts_urls and "period1=" in ts_urls[0] and "period2=" in ts_urls[0]
assert ts_urls and "timeseries/AAPL" in ts_urls[0]
assert abs(deep["returnOnEquity"] - 1.0e11 / 7.0e10) < 1e-9
assert abs(deep["profitMargins"] - 1.0e11 / 4.1e11) < 1e-9
assert abs(deep["revenueGrowth"] - (4.05e11 / 3.9e11 - 1.0)) < 1e-9
assert abs(deep["earningsGrowth"] - (9.9e10 / 9.0e10 - 1.0)) < 1e-9
assert abs(deep["debtToEquity"] - 9.0e10 / 7.0e10 * 100.0) < 1e-6
assert abs(deep["currentRatio"] - 1.4e11 / 1.3e11) < 1e-9
print(f"   timeseries-only: ROE {deep['returnOnEquity']:.2f}, PM {deep['profitMargins']:.1%}, "
      f"RevG {deep['revenueGrowth']:+.1%}, D/E {deep['debtToEquity']:.1f}, currR {deep['currentRatio']:.2f}")

# ---------------------------------------------------------------- C
print("== C. every Yahoo source down -> {} (row keeps its 33% seed, no crash) ==")
def dead_urlopen(req, timeout=None, **k):
    raise urllib.error.URLError("connection refused")
urllib.request.urlopen = dead_urlopen
try:
    empty = NS["fetch_us_deep_fundamentals"]("ZZZZ")
finally:
    urllib.request.urlopen = real_urlopen
assert empty == {}, "all sources down must return {} without raising"
print("   clean {} - scoring pipeline never sees an exception")

# ---------------------------------------------------------------- D
print("== D. emitted keys survive the _INFO_CACHE_KEYS disk-cache filter ==")
need = {"returnOnEquity", "profitMargins", "revenueGrowth", "debtToEquity",
        "currentRatio", "pegRatio", "trailingEps", "priceToBook", "dividendYield",
        "trailingPE", "forwardPE", "marketCap", "sector", "industry",
        "longName", "shortName"}
missing = need - set(NS["_INFO_CACHE_KEYS"])
assert not missing, f"cache filter would drop: {missing}"
print(f"   all {len(need)} scorer-critical keys cache-persist (12h reuse)")

# ---------------------------------------------------------------- E
print("== E. live probe (real Yahoo from this sandbox; informational) ==")
NS["_yahoo_quote_session"] = REAL_SESSION
NS["_yf_quote_session"] = {"opener": None, "crumb": None, "ts": 0.0, "ua": None}
try:
    live = NS["fetch_us_deep_fundamentals"]("WBS")   # row #2 in the bug screenshot
    keys = ("trailingPE", "priceToBook", "returnOnEquity", "debtToEquity",
            "profitMargins", "revenueGrowth", "currentRatio", "pegRatio", "trailingEps")
    have = sum(1 for k in keys if live.get(k) is not None)
    if not live:
        print("   LIVE-SKIP: no data (network blocked right now)")
    else:
        _, _, lp, _, lcov = GS(live)
        roe = live.get("returnOnEquity")
        pm = live.get("profitMargins")
        print(f"   WBS live: {len(live)} fields, scorer-visible {have}/9, "
              f"ROE {roe*100:.1f}% " if roe is not None else "   WBS live: thin ", end="")
        print(f"| PM {pm*100:.1f}% " if pm is not None else "", end="")
        print(f"| coverage {lcov:.0%} (bug was {cov_bug:.0%})")
        assert lcov >= 0.66, f"live coverage must beat the 33% bug: {lcov:.0%}"
except AssertionError:
    raise
except Exception as e:
    print(f"   LIVE-SKIP: {type(e).__name__}: {str(e)[:80]}")

print("\nALL US DEEP-FUNDAMENTALS TESTS PASSED")
