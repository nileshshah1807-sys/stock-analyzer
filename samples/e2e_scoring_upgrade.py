#!/usr/bin/env python3
"""Functional tests for the Top-20 scoring upgrades (items 1,2,3,4,5,7):
coverage weighting, loss-maker penalty, Golden Cross alive at 1y,
risk-adjusted blend, relative strength, coverage column data."""
import ast, types, logging
import numpy as np
import pandas as pd

SRC = "/home/user/stock_analyzer_pro_v3_5_1.fixed.py"
tree = ast.parse(open(SRC).read())
NS = {"np": np, "pd": pd, "log": logging.getLogger("t"), "re": __import__("re"),
      "_ETF_NAME_RE": None,
      "TOP20_W_FUND": 0.50, "TOP20_W_TECH": 0.20, "TOP20_W_MOM": 0.10,
      "TOP20_W_RISK": 0.10, "TOP20_W_BETA": 0.10}
for node in tree.body:
    if isinstance(node, ast.ClassDef) and node.name in ("FundamentalAnalysis", "TechnicalScore",
                                                        "MomentumScore", "RiskScore", "TechnicalIndicators",
                                                        "BetaScore"):
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        exec(compile(m, SRC, "exec"), NS)
    elif isinstance(node, ast.FunctionDef) and node.name in ("fetch_india_official_info", "build_isin_cross_map",
                                                             "beta_from_closes", "top20_is_scannable_stock", "top20_mcap_bucket"):
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        exec(compile(m, SRC, "exec"), NS)
    elif isinstance(node, ast.Assign) and node.targets and isinstance(node.targets[0], ast.Name) \
            and node.targets[0].id in ("_BUILTIN_US_ETFS", "_ETF_NAME_RE"):
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        exec(compile(m, SRC, "exec"), NS)
    elif isinstance(node, ast.ClassDef) and node.name == "StockAnalyzerApp":
        for sub in node.body:
            if isinstance(sub, ast.FunctionDef) and sub.name == "_score_fundamental":
                m = ast.Module(body=[sub], type_ignores=[]); ast.fix_missing_locations(m)
                exec(compile(m, SRC, "exec"), NS)

FA, TS, RS = NS["FundamentalAnalysis"], NS["TechnicalScore"], NS["RiskScore"]
MS = NS["MomentumScore"]

print("== (1) coverage weighting ==")
full_info = {"trailingPE": 14, "priceToBook": 2.5, "returnOnEquity": 0.25,
             "debtToEquity": 30, "profitMargins": 0.25, "revenueGrowth": 0.20,
             "currentRatio": 2.0, "pegRatio": 0.8, "trailingEps": 12.0}
thin_info = {"trailingPE": 12.0}   # the fake-100%-P/E-only case
r1 = FA.get_score(full_info); r2 = FA.get_score(thin_info)
print(f"   full data: pct={r1[2]:.0f} coverage={r1[4]:.2f} | thin P/E-only: pct={r2[2]:.0f} coverage={r2[4]:.2f}")
assert abs(r1[4] - 1.0) < 0.01, "9 metrics -> full coverage"
assert abs(r2[4] - 1/9) < 0.01, "1 metric -> low coverage"
assert r2[2] == 100.0, "raw pct still 100 (display), coverage exposes it"
w = NS["TOP20_W_FUND"]
contrib_full = r1[2] * r1[4] * w; contrib_thin = r2[2] * r2[4] * w
print(f"   blend contribution: full={contrib_full:.1f}pts vs thin={contrib_thin:.1f}pts -> thin punished")
assert contrib_full > contrib_thin * 5

print("== (2) loss-maker penalty ==")
loss_info = dict(full_info); loss_info["trailingEps"] = -5.0; loss_info["profitMargins"] = -0.10
r3 = FA.get_score(loss_info)
print(f"   winner pct={r1[2]:.0f} -> same but EPS<0: pct={r3[2]:.0f} (detail: {r3[3][-1][0]} {r3[3][-1][1]})")
assert r3[2] < r1[2] and any("Loss-making" in d[2] for d in r3[3])

print("== (4) RiskScore: calm vs wild ==")
n = 260
rng = np.random.default_rng(7)
calm = 100 * np.exp(np.cumsum(rng.normal(0.0008, 0.010, n)))   # steady riser, ~16% vol
wild = 40 * np.exp(np.cumsum(rng.normal(-0.001, 0.045, n)))    # wild, ~70% vol, falls
def frame(prices, vol_val):
    return pd.DataFrame({"Close": prices, "High": prices * 1.01,
                         "Low": prices * 0.99, "Open": prices * 0.998,
                         "Volume": np.full(n, vol_val)})
calm_d = frame(calm, 2_000_000)   # ~Rs 2cr+ daily value -> liquid (IN)
wild_d = frame(wild, 2_000)       # illiquid
rc = RS.get_score(calm_d, is_india=True); rw = RS.get_score(wild_d, is_india=True)
print(f"   calm/liquid: risk={rc[2]:.0f}% (vol {rc[4]['vol']*100:.0f}%, DD {rc[4]['max_dd']*100:.0f}%, ADV {rc[4]['adv']/1e7:.1f} cr)")
print(f"   wild/illiquid: risk={rw[2]:.0f}% (vol {rw[4]['vol']*100:.0f}%, DD {rw[4]['max_dd']*100:.0f}%, ADV {rw[4]['adv']/1e7:.2f} cr)")
assert rc[2] >= 60 and rw[2] < 40, "calm must outscore wild"

print("== (3) Golden Cross alive with 1y data + (5) relative strength (now in MomentumScore) ==")
idx = 100 * np.exp(np.cumsum(rng.normal(0.0002, 0.006, n)))  # index
t_cross = MS.get_score(calm_d)                     # 260 bars -> SMA200 evaluated
t_short = MS.get_score(calm_d.iloc[:63])           # 3mo-only: cross check absent
crosses = [d for d in t_cross[3] if "SMA50" in d[0]]
print(f"   1y detail rows: {[d[0] for d in t_cross[3]]}")
assert crosses, "Golden Cross check must appear with 1y data"
assert not any("SMA50" in d[0] for d in t_short[3]), "3mo data must not fake a cross"
# oscillator-only TechnicalScore must NOT carry the trend-continuation checks
assert not any("Rel. Strength" in d[0] or "SMA50" in d[0] for d in TS.get_score(calm_d, idx)[3]), \
    "Golden Cross / RS must live in MomentumScore, not TechnicalScore"
# a REAL persistent uptrend must show Golden Cross + high momentum
trend = 100 * np.exp(np.cumsum(rng.normal(0.0022, 0.004, n)))
t_up = MS.get_score(frame(trend, 2_000_000), idx)
up_cross = [d for d in t_up[3] if "SMA50" in d[0]]
print(f"   uptrend momentum: pct={t_up[2]:.0f}% rows={[(d[0], d[2]) for d in t_up[3]]}")
assert up_cross and up_cross[0][2].startswith("Golden Cross"), "persistent uptrend must show Golden Cross"
assert t_up[2] > t_cross[2] + 30, "trending stock's momentum must crush a falling one"
rs_rows = [d for d in t_up[3] if "Rel. Strength" in d[0]]
print(f"   relative strength row: {rs_rows}")
assert rs_rows and rs_rows[0][2] in ("Crushing index", "Beating index"), "outperformer must be detected"

print("== (4)+(7) end-to-end blend: quality stock beats thin-data junk ==")
class Dummy: pass
d = Dummy(); d.ticker_db = {"500001.BO": {"name": "JunkCo", "region": "IN", "group": "X"}}
d._score_fundamental = types.MethodType(NS["_score_fundamental"], d)
NS["_score_fundamental"].__globals__["fetch_bse_fundamentals"] = lambda c: {"trailingPE": 8, "fundamentalsSource": "bseindia.com"}  # thin BSE junk
NS["_score_fundamental"].__globals__["fetch_nse_fundamentals"] = lambda s: {}
d._fetch_info_with_retry = lambda t, **k: {} if t.endswith(".BO") else full_info
# compute technicals AND momentum properly, then score both (deep=True: the leader pass)
tJ = TS.get_score(wild_d, idx)[2]; tQ = TS.get_score(calm_d, idx)[2]
mJ = MS.get_score(wild_d, idx)[2]; mQ = MS.get_score(calm_d, idx)[2]
print(f"   momentum: junk={mJ:.0f}% vs quality={mQ:.0f}%")
# beta bucket flows end-to-end: full_info carries Yahoo's official beta
full_info["beta"] = 1.8
junk = d._score_fundamental("500001.BO", wild_d, tJ, mJ, deep=True)
qual = d._score_fundamental("RELIANCE.NS", calm_d, tQ, mQ, deep=True)
for r in (junk, qual):
    print(f"   {r['ticker']:14s} market={r['market']:8s} fund={r['fundamental']:4.0f}% cov={r['coverage']*100:3.0f}% mom={r['momentum']:4.0f}% risk={r['risk']:4.0f}% beta={r.get('beta')} combined={r['combined']:5.1f}%")
    exp = (r['fundamental'] * r['coverage'] * 0.50 + r['technical'] * 0.20
           + r['momentum'] * 0.10 + r['risk'] * 0.10 + r.get('beta_pct', 0.0) * 0.10)
    assert abs(r['combined'] - exp) < 0.05, "50/20/10/10/10 blend formula must hold exactly"
assert abs(qual["beta"] - 1.8) < 1e-9 and qual["beta_pct"] > 80, "beta=1.8 must score ~87% of the bucket"
assert junk["beta"] is None and junk["beta_pct"] == 0.0, "unknown beta earns 0, never a free pass"
assert qual["combined"] > junk["combined"] + 20, "quality stock must crush thin wild junk"
assert junk["coverage"] < 0.3, "BSE-only P/E junk must show low coverage"
assert "risk" in junk and "coverage" in junk and "momentum" in junk, "result dict carries (7) columns data"

print("== (8) BetaScore bands: strictly higher beta -> higher score ==")
BS = NS["BetaScore"]
band = [(0.3, 0.0), (0.5, 0.0), (1.25, 50.0), (2.0, 100.0), (2.7, 100.0)]
for b, want in band:
    got = BS.get_score(b)[2]
    assert abs(got - want) < 1e-9, f"beta {b}: {got} != {want}"
pcts = [BS.get_score(x)[2] for x in (0.6, 0.9, 1.2, 1.5, 1.9)]
assert all(b > a for a, b in zip(pcts, pcts[1:])), "monotone: higher beta must always score more"
assert BS.get_score(None) == (0.0, 10, 0.0, [("Beta", "n/a", "unavailable", 0)])
print(f"   0.3->0%, 1.25->50%, 2.0->100%, None->0; monotone over (0.5, 2.0)")

print("== (9) beta_from_closes: slope math from 1y returns ==")
n2 = 140
rng2 = np.random.default_rng(11)
idxr = rng2.normal(0.0005, 0.010, n2)                    # benchmark daily returns
bench_c = 100 * np.exp(np.cumsum(idxr))
levered = 50 * np.exp(np.cumsum(2.0 * idxr))             # synthetic 2x-beta mover
calmish = 50 * np.exp(np.cumsum(0.5 * idxr))             # synthetic 0.5x mover
b2 = NS["beta_from_closes"](levered, bench_c)
b05 = NS["beta_from_closes"](calmish, bench_c)
assert b2 and abs(b2 - 2.0) < 0.25, f"2x mover must read beta~2, got {b2}"
assert b05 and abs(b05 - 0.5) < 0.2, f"0.5x mover must read beta~0.5, got {b05}"
assert NS["beta_from_closes"](levered[:30], bench_c[:30]) is None, "too-short overlap -> None"
assert NS["beta_from_closes"](levered, None) is None
spn = levered.copy(); spn[10:15] = np.nan                # NaN holes must be tolerated
assert NS["beta_from_closes"](spn, bench_c) is not None
print(f"   2x mover beta={b2:.2f}, 0.5x beta={b05:.2f}, short/None/NaN-safe")

print("== (9b) beta_from_closes: DATE-ALIGNED vs benchmark NaN holes (Indian 0% bug) ==")
# REGRESSION: the old tail-aligned version fed raw arrays; a handful of NaN
# sessions in ^NSEI shifted the return streams out of sync, crushed the
# correlation to ~0 and put Beta Score = 0% on EVERY Indian row.
idx = pd.bdate_range("2025-01-02", periods=260)
rngb = np.random.default_rng(7)
bser = pd.Series(24000 * np.exp(np.cumsum(rngb.normal(0.0004, 0.008, 260))), index=idx)
sser = pd.Series(np.where(np.random.default_rng(11).random(260) > 0.15,
                          bser.pct_change() * 1.5, 0.0), index=idx).fillna(0)
sser = pd.Series(100 * np.exp((np.log1p(sser)).cumsum()), index=idx)
b_holey = bser.copy()
for d in idx[[40, 121, 205]]:            # 3 missing sessions, like real ^NSEI
    b_holey[d] = float("nan")
b_new = NS["beta_from_closes"](sser, b_holey)         # dated Series path (fixed)
b_old_off = NS["beta_from_closes"](sser.values, b_holey.dropna().values)  # old array path
print(f"   true slope ~1.5 | date-aligned beta={b_new:.2f} | old broken path={b_old_off:.2f}")
assert b_new is not None and 1.0 < b_new < 2.2, "date-aligned beta must be near the true 1.5"
assert b_old_off < 0.6, "demo: the old path (still kept for arrays) is what zeroed Indian betas"

print("== (10) universe rule: STOCKS only from NYSE/NASDAQ/NSE/BSE, NO ETFs ==")
ok = NS["top20_is_scannable_stock"]
cases = [
    (("RELIANCE.NS", {"region": "IN", "exchange": "NSE", "series": "EQ"}), True),
    (("500325.BO", {"region": "IN", "exchange": "BSE", "group": "A", "name": "Reliance Industries Ltd"}), True),
    (("AAPL", {"region": "US", "exchange": "NASDAQ"}), True),
    (("BAC", {"region": "US", "exchange": "NYSE"}), True),
    (("NIFTYBEES.NS", {"region": "IN", "exchange": "NSE", "name": "Nippon India ETF Nifty BeES"}), False),
    (("MOM100.NS", {"region": "IN", "exchange": "NSE", "name": "Motilal Oswal NASDAQ 100 ETF"}), False),
    (("543999.BO", {"region": "IN", "exchange": "BSE", "name": "Some Exchange Traded Fund"}), False),
    (("SILVERIETF.NS", {"region": "IN", "exchange": "NSE", "name": "Silver Fund"}), False),
    (("SBIETF.NS", {"region": "IN", "exchange": "NSE", "name": ""}), False),
    (("XYZ", {"region": "US", "exchange": "NYSE American"}), False),
    (("ARC1", {"region": "US", "exchange": "NYSE Arca"}), False),
    (("SPY", {"region": "US", "exchange": "NYSE Arca", "name": "SPDR S&P 500 ETF Trust"}), False),
    (("GLD", {"region": "US", "exchange": "NYSE Arca", "name": "SPDR Gold Shares"}), False),
    (("BRK-B", {"region": "US", "exchange": "Cboe BZX"}), False),
]
for (t, meta), want in cases:
    got = ok(t, meta)
    assert got == want, f"{t}: got {got}, want {want}"
print(f"   {sum(1 for _, w in cases if w)}/{len(cases)} admitted; ETFs / Arca / Amex / Cboe excluded everywhere")
print("== (11) cap-segment buckets are currency-aware ==")
mb = NS["top20_mcap_bucket"]
assert mb(3.2e12, False) == "mega" and mb(5e10, False) == "large"
assert mb(1.5e10, False) == "large" and mb(5e9, False) == "mid" and mb(4e8, False) == "mid" and mb(5e7, False) == "micro"
assert mb(1.769e13, True) == "mega", "Reliance Rs17.7 lakh cr is mega"
assert mb(3e11, True) == "large" and mb(1e10, True) == "mid" and mb(1e8, True) == "micro"
assert mb(None, False) == "unknown" and mb(0, True) == "unknown" and mb(float("nan"), True) == "unknown"
print("   US: $3.2T=mega $15B=large $5B=mid $50M=micro | IN: Reliance=mega | unknown-safe: OK")

print("\nALL SCORING UPGRADE TESTS PASSED")
