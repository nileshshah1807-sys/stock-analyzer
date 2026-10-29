import ast, logging, numpy as np, pandas as pd
import yfinance as yf

SRC = "/home/user/stock_analyzer_pro_v3_5_1.fixed.py"
tree = ast.parse(open(SRC).read())
import threading
NS = {"np": np, "pd": pd, "log": logging.getLogger("t"), "re": __import__("re"),
      "_yf_quote_lock": threading.Lock(), "_yf_quote_session": {"opener": None, "crumb": None, "ts": 0.0},
      "TOP20_W_FUND": .5, "TOP20_W_TECH": .2, "TOP20_W_MOM": .1, "TOP20_W_RISK": .1, "TOP20_W_BETA": .1}
WANT = ("fetch_yahoo_quotes_batch", "fetch_us_deep_fundamentals", "_get_yahoo_session", "_yahoo_quote_session",
        "fetch_yahoo_quote_summary", "fetch_yahoo_timeseries_metrics", "_is_rate_limit",
        "beta_from_closes", "_clean_price_frame")
for node in tree.body:
    if isinstance(node, ast.ClassDef) and node.name in ("FundamentalAnalysis","TechnicalScore",
        "MomentumScore","RiskScore","TechnicalIndicators","BetaScore"):
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        exec(compile(m, SRC, "exec"), NS)
    elif isinstance(node, ast.FunctionDef) and node.name in WANT:
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        exec(compile(m, SRC, "exec"), NS)
    elif isinstance(node, (ast.Import, ast.ImportFrom)):
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        try: exec(compile(m, SRC, "exec"), NS)
        except Exception: pass
    elif isinstance(node, ast.Assign):
        try:
            m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
            exec(compile(m, SRC, "exec"), NS)
        except Exception:
            pass

FA, TS, MS, RS, BS = (NS[k] for k in ("FundamentalAnalysis","TechnicalScore","MomentumScore","RiskScore","BetaScore"))
bfc = NS["beta_from_closes"]

# mix: mega caps + a bunch of typical small/mid winners
tk = ["NVDA","MU","SNDK","V","GOOGL","MSFT","AAPL","AVGO","AMD","META","AMZN","TSLA",
      "CGAU","FSM","DAC","MAKO","URBN","SCSC","CACC","HBM","ERO","OMER","CSHR","KYIV"]
dl = yf.download(tk + ["^GSPC"], period="1y", interval="1d", group_by="ticker", threads=True, progress=False, auto_adjust=True)
bench = dl["^GSPC"]["Close"].dropna().values

bulk = NS["fetch_yahoo_quotes_batch"](tk)
print(f"bulk seed: {len(bulk)}/{len(tk)} tickers; keys per ticker: {len(next(iter(bulk.values()))) if bulk else 0}")
if bulk:
    print("bulk keys:", sorted(bulk[tk[0]].keys()))

# === Phase 2: PROVISIONAL scoring exactly like the app (bulk seed only) ===
prov = []
for t in tk:
    d = dl[t].dropna(how="all")
    info = dict(bulk.get(t, {}))
    f_s,f_m,f_pct,f_det,f_cov = FA.get_score(info)
    t_pct = TS.get_score(d, bench)[2]
    m_pct = MS.get_score(d, bench)[2] or 0
    r_pct = RS.get_score(d, is_india=False)[2]
    beta = info.get("beta") 
    if beta is None:
        beta = bfc(d["Close"].values, bench)
    b_pct = BS.get_score(beta)[2]
    comb = f_pct*f_cov*.5 + t_pct*.2 + m_pct*.1 + r_pct*.1 + b_pct*.1
    prov.append((comb, t, f_pct, f_cov))
prov.sort(reverse=True)
print("\n== PROVISIONAL ranking (bulk-seed only, no deep fetch) ==")
for i,(c,t,f,cv) in enumerate(prov,1):
    tag = " <== LEADER (deep pass)" if i <= 12 else ""
    print(f"  {i:2}. {t:6} comb={c:5.1f} fund={f:3.0f} cov={cv:.2f}{tag}")
leaders = [p[1] for p in prov[:12]]
megas = ["NVDA","MU","SNDK","V","GOOGL","MSFT","AAPL","AVGO","AMD","META","AMZN","TSLA"]
missed = [t for t in megas if t not in leaders]
print("\nmega-caps missing from leader pool:", missed or "none")
