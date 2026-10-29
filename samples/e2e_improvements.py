#!/usr/bin/env python3
"""E2E for the review improvements:
  A) fetch_index_quotes: one bulk Yahoo v7 request covers every index chip;
     per-index yfinance history only for symbols the bulk call missed;
     output shape identical to the old MarketScanner.get_indices.
  B) settings/watchlist backup: export strips API keys, import validates and
     round-trips through the REAL SettingsManager/WatchlistManager.
"""
import ast, json, os, time
import numpy as np
import pandas as pd

SRC = "/home/user/stock_analyzer_pro_v3_5_1.fixed.py"
os.makedirs("/home/user/samples/fc5", exist_ok=True)
for f in os.listdir("/home/user/samples/fc5"):
    os.remove(os.path.join("/home/user/samples/fc5", f))
tree = ast.parse(open(SRC).read())

WANT_FUNCS = {"fetch_index_quotes", "_safe_num", "_fmt_money", "retry_call",
              "export_user_data_bundle", "import_user_data_bundle"}
WANT_CLASSES = {"SettingsManager", "WatchlistManager", "DataCache"}
WANT_CONSTS = {"MARKET_INDICES", "APP_NAME", "APP_VERSION_NUM", "USER_DATA_BUNDLE_VERSION", "CACHE_DIR"}

NS = {"os": os, "json": json, "time": time, "np": np, "pd": pd,
      "datetime": __import__("datetime").datetime,
      "log": __import__("logging").getLogger("imp"),
      "CACHE_DIR": "/home/user/samples/fc5",
      "get_secret": lambda s, u: None, "store_secret": lambda s, u, v: None}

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
            pass   # non-literal consts (CACHE_DIR join) are pre-seeded in NS
    elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):  # docstring
        continue

MARKET_INDICES = NS["MARKET_INDICES"]   # bare name used by the tests below

print("== A1. bulk quotes cover all index chips (zero yf calls) ==")
BULK = {"^NSEI": {"currentPrice": 26480.15, "regularMarketChange": 205.40,
                  "regularMarketChangePercent": 0.7817},
        "^BSESN": {"currentPrice": 86610.50, "regularMarketChange": -120.05,
                   "regularMarketChangePercent": -0.1385},
        "^GSPC": {"currentPrice": 6432.10, "regularMarketChange": 41.20,
                  "regularMarketChangePercent": 0.6445},
        "^DJI": {"currentPrice": 44910.30, "regularMarketChange": -85.10,
                 "regularMarketChangePercent": -0.1891},
        "^IXIC": {"currentPrice": 21620.75, "regularMarketChange": 152.30,
                  "regularMarketChangePercent": 0.7093},
        "^RUT": {"currentPrice": 2285.40, "regularMarketChange": 9.15,
                 "regularMarketChangePercent": 0.4019},
        "^VIX": {"currentPrice": 14.85, "regularMarketChange": -0.42,
                 "regularMarketChangePercent": -2.7508}}
def fake_batch(syms, **k):
    fake_batch.calls.append(list(syms))
    return {s: dict(BULK[s]) for s in syms if s in BULK}
fake_batch.calls = []
g = NS["fetch_index_quotes"].__globals__
g["fetch_yahoo_quotes_batch"] = fake_batch
class NoYF:   # any yf.Ticker construction here fails the test
    class Ticker:
        def __init__(self, s): raise AssertionError("yf fallback fired although bulk had data")
g["yf"] = NoYF
quotes = NS["fetch_index_quotes"]()
nse = [k for k in MARKET_INDICES if MARKET_INDICES[k] in BULK]
assert quotes["Nifty 50"]["price"] == 26480.15 and abs(quotes["Nifty 50"]["change_pct"] - 0.7817) < 1e-6
assert quotes["Sensex"]["change_pct"] < 0
assert all(k in quotes["Nifty 50"] for k in ("symbol", "price", "change", "change_pct")), "shape parity with MarketScanner.get_indices"
assert len(fake_batch.calls) == 1, "all chips must come from ONE bulk request"
print(f"   one request for {len(fake_batch.calls[0])} symbols; Nifty 50 {quotes['Nifty 50']['price']:,.2f} ({quotes['Nifty 50']['change_pct']:+.2f}%), Sensex {quotes['Sensex']['price']:,.2f} ({quotes['Sensex']['change_pct']:+.2f}%)")

print("== A2. bulk dead -> per-index yfinance fallback ==")
class FakeHist:
    def __init__(self, closes): self._d = pd.DataFrame({"Close": closes})
    @property
    def empty(self): return self._d.empty
    def __len__(self): return len(self._d)
    def dropna(self, subset=None): return self
    def __getitem__(self, k): return self._d[k]
class FakeYF:
    calls = []
    class Ticker:
        def __init__(self, s): FakeYF.calls.append(s); self._s = s
        def history(self, period="5d"):
            if self._s == "^VIX": raise Exception("down")
            return FakeHist([100.0, 102.0])
g["fetch_yahoo_quotes_batch"] = lambda *a, **k: {}
g["yf"] = FakeYF
NS["retry_call"].__globals__["time"] = time
quotes2 = NS["fetch_index_quotes"]()
spx = quotes2.get("S&P 500")
assert spx and spx["price"] == 102.0 and abs(spx["change_pct"] - 2.0) < 1e-9
assert "VIX" not in quotes2, "failed index must be skipped, not crash the strip"
print(f"   fallback: S&P 500 {spx['price']} ({spx['change_pct']:+.1f}%), VIX skipped cleanly; yf calls={len(FakeYF.calls)}")

print("== B. backup export/import round-trip (keys never leave the PC) ==")
SM, WM = NS["SettingsManager"], NS["WatchlistManager"]
settings = SM.load()
settings.update({"ai_provider": "gemini", "openai_key": "sk-TESTSECRET", "gemini_key": "AIzaTEST",
                 "theme": "Dark Pro"})
wl = WM.load(); wl["watchlist"] = ["RELIANCE.NS", "AAPL"]; wl["portfolio"] = {"AAPL": 5}
out = "/home/user/samples/fc5/backup.json"
NS["export_user_data_bundle"](out, settings, wl)
raw = open(out).read()
assert "sk-TESTSECRET" not in raw and "AIzaTEST" not in raw, "API keys must NEVER be exported"
b = json.loads(raw)
assert b["app"] == NS["APP_NAME"] and b["bundle"] == NS["USER_DATA_BUNDLE_VERSION"]
assert b["settings"]["theme"] == "Dark Pro" and b["watchlist"]["watchlist"] == ["RELIANCE.NS", "AAPL"]
print("   exported: theme/provider/watchlist in, keys out: OK")
imp_s, imp_w = NS["import_user_data_bundle"](out)
assert imp_s.get("ai_provider") == "gemini" and "openai_key" not in imp_s
SM.save({**imp_s, **settings})           # save via the real manager (strips secrets again)
WM.save(imp_w)
with open(SM.FILE) as f:
    on_disk = json.load(f)
assert "openai_key" not in on_disk and "gemini_key" not in on_disk, "settings.json must stay secret-free"
assert WM.load()["watchlist"] == ["RELIANCE.NS", "AAPL"]
print("   import through real managers: OK (settings.json secret-free, watchlist restored)")
# corrupt / foreign files must raise a clean ValueError, not crash
bad = "/home/user/samples/fc5/bad.json"
open(bad, "w").write('{"foo": 1}')
try:
    NS["import_user_data_bundle"](bad)
    raise SystemExit("corrupt bundle accepted!")
except ValueError:
    print("   corrupt bundle rejected with ValueError: OK")
print("\nALL IMPROVEMENT TESTS PASSED")
