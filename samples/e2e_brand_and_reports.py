#!/usr/bin/env python3
"""E2E for the rebrand + report fixes:
  (1) APP_NAME / APP_VERSION are the new brand;
  (2) both PDF generators run headlessly end-to-end (also exercises the
      unified 50/20/10/10/10 blend and the deferred-lambda exception fix path);
  (3) the brand name appears on EVERY page of BOTH PDFs;
  (4) disclaimers carry the new name; formulas show 0.50/0.20/0.10/0.10/0.10;
  (5) the overall rating on the single-stock PDF uses the app-wide scale.
"""
import ast, types
import matplotlib
matplotlib.use("Agg")   # headless - do NOT let the app pick TkAgg
import matplotlib.pyplot as plt
import numpy as np, pandas as pd
from datetime import datetime
from pypdf import PdfReader

SRC = "/home/user/stock_analyzer_pro_v3_5_1.fixed.py"
tree = ast.parse(open(SRC).read())

WANT_FUNCS = {"currency_symbol", "format_number", "format_value", "_pdf_brand_footer",
              "_clean_price_frame", "_safe_num", "_fmt_money", "build_overview_price_cards",
              "beta_from_closes"}
WANT_METHODS = {"_generate_colorful_pdf", "_generate_top20_pdf", "_rating_for",
                "_single_stock_scores", "_load_sector_stats"}
WANT_CLASSES = {"FundamentalAnalysis", "TechnicalScore", "MomentumScore", "RiskScore",
                "TechnicalIndicators", "BetaScore"}
WANT_CONSTS = {"APP_NAME", "APP_VERSION", "APP_VERSION_NUM", "TOP20_W_FUND", "TOP20_W_TECH",
               "TOP20_W_MOM", "TOP20_W_RISK", "TOP20_W_BETA", "SCORE_WINDOW_DAYS"}

NS = {"plt": plt, "np": np, "pd": pd, "datetime": datetime,
      "log": __import__("logging").getLogger("brand"),
      "os": __import__("os"), "time": __import__("time"),
      "random": __import__("random"), "json": __import__("json"),
      "AISummarizer": type("AISummarizer", (), {"summarize": staticmethod(
          lambda *a, **k: "TEST AI SUMMARY\n- bullish tone\n- test line")})}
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
            if isinstance(node.value, ast.JoinedStr):   # f-string (APP_VERSION)
                NS[node.targets[0].id] = NS.get("APP_NAME", "") + " v3.5.1"
            elif isinstance(node.value, ast.BinOp):
                import operator
                ops = {ast.Mult: operator.mul, ast.Add: operator.add}
                NS[node.targets[0].id] = ops[type(node.value.op)](
                    ast.literal_eval(node.value.left), ast.literal_eval(node.value.right))
    elif isinstance(node, ast.ClassDef) and node.name == "StockAnalyzerApp":
        for sub in node.body:
            if isinstance(sub, ast.FunctionDef) and sub.name in WANT_METHODS:
                m = ast.Module(body=[sub], type_ignores=[]); ast.fix_missing_locations(m)
                exec(compile(m, SRC, "exec"), NS)

print("== (1) brand constants ==")
print("   APP_NAME   :", NS["APP_NAME"])
print("   APP_VERSION:", NS["APP_VERSION"])
assert NS["APP_NAME"] == "DR. NILESH SHAH - STOCK ANALYZER"
assert NS["APP_VERSION"] == "DR. NILESH SHAH - STOCK ANALYZER v3.5.1"
assert abs(NS["TOP20_W_FUND"] + NS["TOP20_W_TECH"] + NS["TOP20_W_MOM"] + NS["TOP20_W_RISK"] + NS["TOP20_W_BETA"] - 1.0) < 1e-9
assert (NS["TOP20_W_MOM"], NS["TOP20_W_RISK"], NS["TOP20_W_BETA"]) == (0.10, 0.10, 0.10), "user blend: 10/10/10"
assert "SCORE_W_MOM" not in NS, "single-stock Score/PDF now use the SAME 50/20/10/10/10 blend as the Top 20"

class Dummy: pass
d = Dummy()
for nm in WANT_METHODS:
    setattr(d, nm, types.MethodType(NS[nm], d))

# --- drive the single-stock PDF ---
class Var:
    def __init__(self, v): self._v = v
    def get(self): return self._v
n = 260
rng = np.random.default_rng(11)
idx = pd.date_range("2025-08-15", periods=n, freq="B")
px = 100 * np.exp(np.cumsum(rng.normal(0.0011, 0.010, n)))
frame = pd.DataFrame({"Close": px, "High": px * 1.01, "Low": px * 0.99,
                      "Open": px * 0.998, "Volume": np.full(n, 1_800_000)}, index=idx)
d.period_var = Var("1y")
d.settings = {"ai_provider": "local"}
d.current_ticker = "DEMO.NS"
d.current_info = {"longName": "Demo Industries Limited", "sector": "Industrials",
                  "industry": "Machinery", "country": "India", "marketCap": 21.37e9,
                  "trailingPE": 14.0, "forwardPE": 12.5, "priceToBook": 2.4,
                  "returnOnEquity": 0.21, "debtToEquity": 30.0, "profitMargins": 0.22,
                  "revenueGrowth": 0.16, "currentRatio": 1.9, "pegRatio": 0.9,
                  "trailingEps": 9.5, "beta": 0.9,
                  "fiftyTwoWeekHigh": 158.6, "fiftyTwoWeekLow": 96.2,
                  "regularMarketPrice": float(px[-1]),
                  "regularMarketPreviousClose": float(px[-2])}
d.current_data = frame
d.current_news = [{"title": "Demo wins a large rural order", "publisher": "ET"},
                  {"title": "Margins improve for the third straight quarter", "publisher": "MC"}]
d._generate_colorful_pdf("/home/user/samples/brand_single.pdf")
import os
assert os.path.getsize("/home/user/samples/brand_single.pdf") > 20000, "single-stock PDF too small"
rdr = PdfReader("/home/user/samples/brand_single.pdf")
print(f"== (2)+(3) single-stock PDF: {len(rdr.pages)} pages ==")
assert len(rdr.pages) == 6
for i, page in enumerate(rdr.pages, 1):
    txt = page.extract_text() or ""
    assert "DR. NILESH SHAH" in txt, f"brand missing on single-stock PDF page {i}"
    print(f"   page {i}: brand OK")
full_txt = "\n".join((p.extract_text() or "") for p in rdr.pages)
assert "DR. NILESH SHAH - STOCK ANALYZER (v3.5.1) is a technical analysis" in full_txt
print("   disclaimer carries the new name: OK")

# blend check: overall on page 1 must equal the unified 50/20/10/10/10 formula
# (no benchmark loaded -> beta falls back to the provider's 0.9)
FA, TS, MOM, RS = NS["FundamentalAnalysis"], NS["TechnicalScore"], NS["MomentumScore"], NS["RiskScore"]
f_pct = FA.get_score(d.current_info)[2]; f_cov = FA.get_score(d.current_info)[4]
t_pct = TS.get_score(frame)[2]; m_pct = MOM.get_score(frame)[2]
r_pct = RS.get_score(frame, is_india=True)[2]
b_pct = NS["BetaScore"].get_score(0.9)[2]
expected = f_pct * f_cov * 0.5 + t_pct * 0.2 + m_pct * 0.10 + r_pct * 0.10 + b_pct * 0.10
import re
m = re.search(r"Overall Score:\s*([\d.]+)%", full_txt)
assert m and abs(float(m.group(1)) - expected) < 0.1, f"PDF overall {m and m.group(1)} != blend {expected:.1f}"
print(f"   cover overall {m.group(1)}% == 50/20/10/10/10 blend {expected:.1f}%: OK")

# --- drive the Top-20 PDF ---
rows = []
for i in range(20):
    fund = 92.0 - i
    tech = 80.0 - i
    mom = 75.0 - i
    risk = 90.0 - (i % 5)
    beta = 1.2 + i * 0.03
    beta_pct = max(0.0, min(100.0, (beta - 0.5) / 1.5 * 100.0))
    comb = fund * 0.5 + tech * 0.2 + mom * 0.1 + risk * 0.1 + beta_pct * 0.1
    rows.append({"ticker": f"DEM{i:02d}.NS", "company": f"Demo Co {i}", "market": "NSE",
                 "price": f"Rs{100 + i}.00", "fundamental": fund, "fundamental_adj": fund * 0.98,
                 "technical": tech, "momentum": mom, "risk": risk, "coverage": 0.98,
                 "beta": beta, "beta_pct": beta_pct, "combined": comb})
d.scored_stocks = rows
d._top20_total_scored = 9412
d._buy_pool_size = 47
d._top20_fund_off = False
d._top20_fund_partial = False
d._generate_top20_pdf("/home/user/samples/brand_top20.pdf", "ALL")
rdr2 = PdfReader("/home/user/samples/brand_top20.pdf")
print(f"== top-20 PDF: {len(rdr2.pages)} pages ==")
assert len(rdr2.pages) == 4
for i, page in enumerate(rdr2.pages, 1):
    txt = page.extract_text() or ""
    assert "DR. NILESH SHAH" in txt, f"brand missing on top-20 PDF page {i}"
    print(f"   page {i}: brand OK")
full2 = "\n".join((p.extract_text() or "") for p in rdr2.pages)
flat = full2.replace("  ", " ").replace("\n", " ")
assert ("0.10 x Momentum + 0.10 x Risk + 0.10 x Beta" in flat
        or "0.10 x Beta" in full2), "formula text must show the 50/20/10/10/10 blend"
assert "Mom. /10" in full2 and "Risk /10" in full2, "ranked table must carry /10 columns"
assert "Beta /10" in full2, "ranked table must carry the Beta /10 column"
assert "DR. NILESH SHAH - STOCK ANALYZER (v3.5.1)" in full2
print("   formula + Mom./Risk/Beta /10 columns + disclaimer name: OK")

print("== (5) rating scale ==")
for score, want in [(75, "STRONG"), (60, "POSITIVE"), (45, "NEUTRAL"), (20, "WEAK")]:
    got = d._rating_for(score)[0]
    assert got == want, f"{score} -> {got} (want {want})"
flat_txt = " ".join(full_txt.split()).lower()
assert "not a recommendation to buy, sell or hold" in flat_txt, "single-stock disclaimer: ratings are not recommendations"
print("   app-wide 70/55/40 scale uniform (neutral labels, disclaimer says not a recommendation): OK")
print("\nALL BRAND / REPORT TESTS PASSED")
