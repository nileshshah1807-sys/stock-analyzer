#!/usr/bin/env python3
"""E2E: full US listed-stock universe from nasdaqtrader.com symbol directory."""
import ast, types, json, os, random, re, time, urllib.request, threading, logging

SRC = "/home/user/stock_analyzer_pro_v3_5_1.fixed.py"
tree = ast.parse(open(SRC).read())
WANT_FUNCS = {"_http_get", "fetch_nse_master", "fetch_bse_master", "fetch_us_master",
              "_pretty_company", "_company_key", "_dedupe_top",
              "load_symbol_master_cache", "refresh_symbol_master", "top20_is_scannable_stock"}
WANT_CONSTS = {"TOP20_US_CAP", "TOP20_IN_CAP", "TOP20_BSE_CAP", "TICKER_RE",
               "USER_AGENTS", "BSE_SCRIP_API", "NSE_EQUITY_CSV_URLS",
               "NSE_SME_CSV_URLS", "NSE_SERIES", "US_LISTED_URLS", "_US_NAME_SKIP",
               "US_TICKERS", "INDIA_TICKERS", "_COMPANY_STOP", "_BUILTIN_US_ETFS", "_ETF_NAME_RE"}
WANT_METHODS = {"_add_us_to_db", "_add_india_to_db", "_top20_market_tickers",
                "_top20_universe_counts"}
NS = {"os": os, "json": json, "time": time, "random": random, "re": re,
      "urllib": urllib, "logging": logging, "log": logging.getLogger("e2e"),
      "threading": threading}
for node in tree.body:
    if isinstance(node, ast.FunctionDef) and node.name in WANT_FUNCS:
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        exec(compile(m, SRC, "exec"), NS)
    elif isinstance(node, ast.Assign) and node.targets and isinstance(node.targets[0], ast.Name):
        name = node.targets[0].id
        if name in WANT_CONSTS and name not in NS:
            def value_of(v):
                if isinstance(v, ast.Call) and getattr(v.func, "attr", "") == "compile":
                    return re.compile(value_of(v.args[0]))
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

print("== 1. LIVE fetch_us_master (nasdaqtrader.com symbol directory) ==")
syms, names, meta = NS["fetch_us_master"]()
from collections import Counter
by_exch = Counter(m.get("exchange") for m in meta.values())
print(f"   US listed stocks: {len(syms)} | by exchange: {dict(by_exch)}")
for s in ("AAPL", "MSFT", "NVDA", "BRK-B", "JPM", "GE"):
    print(f"   {s:8s} -> {names.get(s, 'MISSING')[:55]:55s} [{meta.get(s,{}).get('exchange','?')}]")
for s in ("AAPL", "MSFT", "BRK-B", "JPM", "GE"):
    assert s in syms, f"{s} missing from US master"
assert "AAPL" in names and "apple" in names["AAPL"].lower()
assert by_exch.get("NASDAQ", 0) > 2500, f"NASDAQ count suspicious: {by_exch}"
assert by_exch.get("NYSE", 0) > 1500, f"NYSE count suspicious: {by_exch}"
# junk filters
assert "SPY" not in syms, "ETF leaked"
assert not any("%" in names[s].upper() for s in syms), "preferred leaked"
print("   ETF/test/warrant/unit/preferred filters: OK")

print("== 2. db merge: built-ins survive, master adds thousands ==")
for t in ("SPY", "QQQ", "IWM"):  # built-in ETFs must survive the swap
    d.ticker_db[t] = {"name": t, "region": "US", "exchange": "ETF"}
d._add_us_to_db(d.ticker_db, syms, names, meta)
us_n_db = len([t for t, m in d.ticker_db.items() if m.get("region") == "US"])
print(f"   db US entries: {us_n_db} (master {len(syms)} + built-in ETFs)")
assert us_n_db == len(syms) + 3
assert d.ticker_db["SPY"].get("live") is None          # built-in: not flagged
assert d.ticker_db["AAPL"]["live"] is True              # master-added: flagged
assert d.ticker_db["AAPL"]["exchange"] == "NASDAQ"
assert d.ticker_db["JPM"]["exchange"] == "NYSE"
print("   live-flag separation: OK")

print("== 3. uncapped US universe in scanner ==")
us_n, nse_n, bse_n = d._top20_universe_counts()
us_list = d._top20_market_tickers("us")
ind = d._top20_market_tickers("in")  # empty india db here
allm = d._top20_market_tickers("all")
print(f"   counts: US={us_n} NSE={nse_n} BSE={bse_n} | us list={len(us_list)} | all={len(allm)}")
gate = NS["top20_is_scannable_stock"]
us_rows = {t: m for t, m in d.ticker_db.items() if m.get("region") == "US"}
expected = sum(1 for t, m in us_rows.items() if gate(t, m))
excluded = sorted(t for t, m in us_rows.items() if not gate(t, m))
n_exch = sum(1 for t in excluded if (us_rows[t].get("exchange") or "") not in ("NYSE", "NASDAQ", "NYSE/NASDAQ", "US", "NYSE/Other", "ETF"))
print(f"   gate admits {expected}/{us_n_db} US rows; excluded {len(excluded)} "
      f"(non-NYSE/NASDAQ exchanges: {n_exch}, ETFs/flags: {len(excluded) - n_exch})")
assert us_n == len(us_list) == expected, f"scan list must equal gate-admitted US stocks: {us_n} vs {expected}"
assert len(allm) == us_n + len(ind)
assert "SPY" not in us_list and "QQQ" not in us_list and "IWM" not in us_list, "built-in ETFs are not stocks - excluded from scan"
assert n_exch > 0, "gate must actually drop NYSE American / Arca / Cboe listings"
assert not any(gate(t, us_rows[t]) and NS["_ETF_NAME_RE"].search(us_rows[t].get("name") or "") for t in us_rows), "an ETF-named row leaked through the gate"
assert "AAPL" in us_list and "BRK-B" in us_list
print("   US uncapped scan list: stocks-only NYSE/NASDAQ gate OK")

print("== 4. cap override still bounds the US run ==")
NS["_top20_market_tickers"].__globals__["TOP20_US_CAP"] = 500
try:
    capped = d._top20_market_tickers("us")
    print(f"   cap=500 -> {len(capped)} US tickers")
    assert len(capped) == 500
finally:
    NS["_top20_market_tickers"].__globals__["TOP20_US_CAP"] = 0
print("   cap semantics: OK")
print("\nALL E2E CHECKS PASSED")
