import ast, logging, numpy as np, pandas as pd
import yfinance as yf

SRC = "/home/user/stock_analyzer_pro_v3_5_1.fixed.py"
tree = ast.parse(open(SRC).read())
NS = {"np": np, "pd": pd, "log": logging.getLogger("t"), "re": __import__("re"),
      "TOP20_W_FUND": .5, "TOP20_W_TECH": .2, "TOP20_W_MOM": .1, "TOP20_W_RISK": .1, "TOP20_W_BETA": .1}
for node in tree.body:
    if isinstance(node, ast.ClassDef) and node.name in ("FundamentalAnalysis","TechnicalScore",
        "MomentumScore","RiskScore","TechnicalIndicators","BetaScore"):
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        exec(compile(m, SRC, "exec"), NS)
    elif isinstance(node, ast.FunctionDef) and node.name == "beta_from_closes":
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        exec(compile(m, SRC, "exec"), NS)

FA, TS, MS, RS, BS = (NS[k] for k in ("FundamentalAnalysis","TechnicalScore","MomentumScore","RiskScore","BetaScore"))
bfc = NS["beta_from_closes"]

tk = ["NVDA","MU","SNDK","V","GOOGL","MSFT","AAPL","AVGO","CGAU","FSM","DAC","MAKO"]
dl = yf.download(tk + ["^GSPC"], period="1y", interval="1d", group_by="ticker", threads=True, progress=False, auto_adjust=True)
bench = dl["^GSPC"]["Close"].dropna().values

print(f"{'tk':6} {'fund':>5} {'cov':>4} {'fundAdj':>7} {'tech':>5} {'mom':>5} {'risk':>5} {'beta':>5} {'b%':>4} {'comb':>6}")
rows = []
for t in tk:
    d = dl[t].dropna(how="all")
    info = dict(yf.Ticker(t).info or {})
    f_s,f_m,f_pct,f_det,f_cov = FA.get_score(info)
    t_s,t_m,t_pct,t_det = TS.get_score(d, bench)
    m_s,m_m,m_pct,m_det = MS.get_score(d, bench)
    r_s,r_m,r_pct,r_det,_rm = RS.get_score(d, is_india=False)
    beta = info.get("beta") or bfc(d["Close"].values, bench)
    b_pct = BS.get_score(beta)[2]
    f_used = f_pct * f_cov
    comb = f_used*.5 + t_pct*.2 + (m_pct or 0)*.1 + r_pct*.1 + b_pct*.1
    rows.append((comb, t, f_pct, f_cov, f_used, t_pct, m_pct or 0, r_pct, beta, b_pct))
    pe = info.get("trailingPE"); pb = info.get("priceToBook"); roe = info.get("returnOnEquity")
    print(f"{t:6} {f_pct:5.0f} {f_cov:4.2f} {f_used:7.1f} {t_pct:5.0f} {(m_pct or 0):5.0f} {r_pct:5.0f} {beta if beta else float('nan'):5.2f} {b_pct:4.0f} {comb:6.1f}   PE={pe} PB={pb} ROE={roe}")
rows.sort(reverse=True)
print("\nranking:", ", ".join(f"{r[1]}={r[0]:.0f}" for r in rows))
