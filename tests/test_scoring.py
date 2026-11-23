"""Scoring model: fundamentals (sector-aware), technical, momentum, risk, beta,
Top-20 universe rules. Ported from samples/e2e_scoring_upgrade.py plus the
accuracy-improvement checks."""
import types

import numpy as np
import pandas as pd
import pytest

from helpers import make_frame
from stock_analyzer import config, scanner
from stock_analyzer.analysis.indicators import TechnicalIndicators
from stock_analyzer.analysis.scoring import (BetaScore, FundamentalAnalysis, MomentumScore, RiskScore,
                                             TechnicalScore, beta_from_closes, top20_is_scannable_stock,
                                             top20_mcap_bucket)
from stock_analyzer.sources import india

FA, TS, MS, RS, BS = FundamentalAnalysis, TechnicalScore, MomentumScore, RiskScore, BetaScore
FULL_INFO = {"trailingPE": 14, "priceToBook": 2.5, "returnOnEquity": 0.25, "debtToEquity": 30,
             "profitMargins": 0.25, "revenueGrowth": 0.20, "currentRatio": 2.0, "pegRatio": 0.8,
             "trailingEps": 12.0}


def plain_frame(prices, vol_val):
    n = len(prices)
    return pd.DataFrame({"Close": prices, "High": prices * 1.01, "Low": prices * 0.99,
                         "Open": prices * 0.998, "Volume": np.full(n, vol_val)})


@pytest.fixture(scope="module")
def series():
    n = 260
    rng = np.random.default_rng(7)
    calm = 100 * np.exp(np.cumsum(rng.normal(0.0008, 0.010, n)))
    wild = 40 * np.exp(np.cumsum(rng.normal(-0.001, 0.045, n)))
    idx = 100 * np.exp(np.cumsum(rng.normal(0.0002, 0.006, n)))
    up = 100 * np.exp(np.cumsum(rng.normal(0.0022, 0.004, n)))
    return {"calm": plain_frame(calm, 2_000_000), "wild": plain_frame(wild, 2_000), "idx": idx,
            "up": plain_frame(up, 2_000_000)}


# ------------------------------------------------------------ fundamentals
def test_coverage_weighting_exposes_thin_data():
    full, thin = FA.get_score(FULL_INFO), FA.get_score({"trailingPE": 12.0})
    assert abs(full[4] - 1.0) < 0.01, "9 metrics -> full coverage"
    assert abs(thin[4] - 1 / 9) < 0.01 and thin[2] == 100.0, "raw pct 100, coverage exposes it"
    assert full[2] * full[4] * config.TOP20_W_FUND > thin[2] * thin[4] * config.TOP20_W_FUND * 5


def test_loss_maker_penalty():
    loss = dict(FULL_INFO, trailingEps=-5.0, profitMargins=-0.10)
    r = FA.get_score(loss)
    assert r[2] < FA.get_score(FULL_INFO)[2] and any("Loss-making" in d[2] for d in r[3])


@pytest.mark.parametrize("info, family", [
    ({"industry": "Banks - Regional"}, "financials"), ({"industry": "Private Sector Bank"}, "financials"),
    ({"sector": "Finance", "industry": "Major Banks"}, "financials"),
    ({"industry": "Non Banking Financial Company (NBFC)"}, "financials"),
    ({"industry": "Software - Infrastructure"}, "technology"),
    ({"industry": "Computers - Software & Consulting"}, "technology"),
    ({"sector": "Technology", "industry": "Consumer Electronics"}, "technology"),
    ({"sector": "Industrials", "industry": "Biotechnology: Laboratory Analytical Instruments"}, "healthcare"),
    ({"industry": "Gas Distribution"}, "utilities"), ({"industry": "Oil & Gas Refining & Marketing"}, "energy"),
    ({"industry": "Residential, Commercial Projects"}, "real_estate"),
    ({"industry": "Cement & Cement Products"}, "materials"),
    ({"industry": "Telecom - Cellular & Fixed line services"}, "telecom"),
    ({"sector": "Consumer Defensive", "industry": "Discount Stores"}, "consumer"),
    ({"industry": "Aerospace & Defense"}, "industrials"), ({}, "default")])
def test_sector_classification(info, family):
    assert FA.sector_family(info) == family


def test_sector_family_meta_fallback():
    assert FA.sector_family({}, {"industry": "Private Sector Bank"}) == "financials"


def test_banks_skip_leverage_and_liquidity_and_coverage_uses_applicable_checks():
    bank = {"trailingPE": 11, "priceToBook": 1.4, "returnOnEquity": 0.16, "debtToEquity": 900,
            "profitMargins": 0.25, "revenueGrowth": 0.12, "currentRatio": 0.2, "pegRatio": 0.9,
            "trailingEps": 50, "industry": "Banks - Diversified"}
    s = FA.get_score(bank)
    names = [d[0] for d in s[3]]
    assert "Debt/Equity" not in names and "Current Ratio" not in names
    assert abs(s[4] - 1.0) < 1e-9
    assert s[2] > FA.get_score(bank, family="default")[2] + 10


def test_tech_pe_judged_against_tech_norms():
    lab = lambda r: [d for d in r[3] if d[0] == "P/E Ratio"][0][2]
    assert lab(FA.get_score({"trailingPE": 30})) == "High"
    assert lab(FA.get_score({"trailingPE": 30, "sector": "Technology"})) == "Fair"


def test_peer_relative_valuation_needs_enough_peers():
    info = {"trailingPE": 30, "sector": "Technology"}
    row = [d for d in FA.get_score(info, peers={"pe": 40.0, "n_pe": 25})[3] if d[0] == "P/E Ratio"][0]
    assert row[2] == "Cheap vs sector" and "(sector 40.0)" in row[1]
    thin = [d for d in FA.get_score(info, peers={"pe": 40.0, "n_pe": 5})[3] if d[0] == "P/E Ratio"][0]
    assert thin[2] == "Fair"


def test_peer_stats_per_market_and_family():
    rows = [("US", "technology", {"trailingPE": v, "priceToBook": 5}) for v in range(20, 40)] + \
           [("IN", "technology", {"trailingPE": 60})] * 3 + [("US", "default", {"trailingPE": 5})]
    st = FA.build_peer_stats(rows)
    assert abs(st["US|technology"]["pe"] - 29.5) < 1e-9 and st["US|technology"]["n_pe"] == 20
    assert "US|default" not in st and FA.peers_for(st, "AAPL", "technology")["pe"] == 29.5
    assert FA.peers_for(st, "TCS.NS", "technology")["n_pe"] == 3


def test_negative_pe_not_undervalued():
    assert not any(d[0] == "P/E Ratio" for d in FA.get_score({"trailingPE": -8.0, "trailingEps": -2})[3])


# ------------------------------------------------------------ technical / momentum / risk
def test_risk_calm_beats_wild(series):
    rc, rw = RS.get_score(series["calm"], is_india=True), RS.get_score(series["wild"], is_india=True)
    assert rc[2] >= 60 and rw[2] < 40


def test_golden_cross_needs_1y_and_lives_in_momentum(series):
    cross = MS.get_score(series["calm"])
    assert [d for d in cross[3] if "SMA50" in d[0]]
    assert not any("SMA50" in d[0] for d in MS.get_score(series["calm"].iloc[:63])[3])
    assert not any("Rel. Strength" in d[0] or "SMA50" in d[0] for d in TS.get_score(series["calm"], series["idx"])[3])


def test_uptrend_momentum_and_relative_strength(series):
    up = MS.get_score(series["up"], series["idx"])
    cross = [d for d in up[3] if "SMA50" in d[0]]
    assert cross and cross[0][2].startswith("Golden Cross")
    assert up[2] > MS.get_score(series["calm"])[2] + 30
    rs = [d for d in up[3] if "Rel. Strength" in d[0]]
    assert rs and rs[0][2] in ("Crushing index", "Beating index")


def test_technical_rewards_confirmed_uptrends():
    rng = np.random.default_rng(3)
    up = 100 * np.exp(np.cumsum(rng.normal(0.004, 0.008, 150)))
    down = 100 * np.exp(np.cumsum(rng.normal(-0.004, 0.008, 150)))
    assert TS.get_score(make_frame(up))[2] > TS.get_score(make_frame(down))[2] + 30
    f = make_frame(up)
    f.iloc[-1, f.columns.get_loc("Close")] = f["Close"].iloc[-2] * 0.97
    f.iloc[-1, f.columns.get_loc("Volume")] = 6e6
    vol = [d for d in TS.get_score(f)[3] if d[0] == "Volume"][0]
    assert vol[3] <= 2 and "distribution" in vol[2], "heavy volume on a down day is distribution"


def test_relative_strength_compares_same_dates():
    idx = pd.bdate_range(end="2026-09-25", periods=300)
    b = pd.Series(100 * np.exp(np.arange(300) * 0.01), index=idx)
    s = b.drop(idx[-120:-110])            # stock-only holidays; identical on shared days
    rs = [d for d in MS.get_score(make_frame(s.values, s.index), b)[3] if d[0].startswith("Rel. Strength")][0]
    assert rs[2] == "Keeping pace" and abs(float(rs[1].rstrip("%"))) < 0.5


def test_close_only_history_skips_range_checks():
    c = 100 * np.exp(np.cumsum(np.random.default_rng(2).normal(0.001, 0.01, 120)))
    co = pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1e5},
                      index=pd.bdate_range(end="2026-09-25", periods=120))
    assert TechnicalIndicators.is_close_only(co) and not TechnicalIndicators.is_close_only(make_frame(c))
    rows = [d[0] for d in TS.get_score(co)[3]]
    assert "Stochastic" not in rows and "Price data" in rows


# ------------------------------------------------------------ beta
@pytest.mark.parametrize("beta, want", [(0.3, 0.0), (0.5, 0.0), (1.25, 50.0), (2.0, 100.0), (2.7, 100.0)])
def test_beta_score_bands(beta, want):
    assert abs(BS.get_score(beta)[2] - want) < 1e-9


def test_beta_score_monotone_and_unknown_scores_zero():
    pcts = [BS.get_score(x)[2] for x in (0.6, 0.9, 1.2, 1.5, 1.9)]
    assert all(b > a for a, b in zip(pcts, pcts[1:]))
    assert BS.get_score(None) == (0.0, 10, 0.0, [("Beta", "n/a", "unavailable", 0)])


def test_beta_from_closes_arrays():
    rng = np.random.default_rng(11)
    r = rng.normal(0.0005, 0.010, 140)
    bench = 100 * np.exp(np.cumsum(r))
    levered, calmish = 50 * np.exp(np.cumsum(2.0 * r)), 50 * np.exp(np.cumsum(0.5 * r))
    assert abs(beta_from_closes(levered, bench) - 2.0) < 0.25
    assert abs(beta_from_closes(calmish, bench) - 0.5) < 0.2
    assert beta_from_closes(levered[:30], bench[:30]) is None and beta_from_closes(levered, None) is None
    holey = levered.copy(); holey[10:15] = np.nan
    assert beta_from_closes(holey, bench) is not None


def test_beta_date_aligned_vs_benchmark_nan_holes():
    idx = pd.bdate_range("2025-01-02", periods=260)
    bser = pd.Series(24000 * np.exp(np.cumsum(np.random.default_rng(7).normal(0.0004, 0.008, 260))), index=idx)
    sret = pd.Series(np.where(np.random.default_rng(11).random(260) > 0.15, bser.pct_change() * 1.5, 0.0),
                     index=idx).fillna(0)
    sser = pd.Series(100 * np.exp(np.log1p(sret).cumsum()), index=idx)
    holey = bser.copy()
    for d in idx[[40, 121, 205]]:
        holey[d] = float("nan")
    assert 1.0 < beta_from_closes(sser, holey) < 2.2
    assert beta_from_closes(sser.values, holey.dropna().values) < 0.6, "tail-aligned arrays drift (why dates matter)"


def test_dimson_beta_for_thin_trading_plain_beta_for_liquid():
    rng = np.random.default_rng(5)
    idx = pd.bdate_range(end="2026-09-25", periods=260)
    br = rng.normal(0.0004, 0.01, 260)
    true = 1.2 * br + rng.normal(0, 0.004, 260)
    traded = rng.random(260) > 0.35
    sr, acc = np.zeros(260), 0.0
    for i in range(260):              # stale price, then catch-up
        acc += true[i]
        if traded[i]:
            sr[i], acc = acc, 0.0
    bench = pd.Series(100 * np.exp(np.cumsum(br)), index=idx)
    thin = pd.Series(50 * np.exp(np.cumsum(sr)), index=idx.tz_localize("Asia/Kolkata"))   # tz-aware vs naive
    assert abs(beta_from_closes(thin, bench) - 1.2) < 0.25
    liquid = pd.Series(50 * np.exp(np.cumsum(true)), index=idx)
    assert abs(beta_from_closes(liquid, bench) - 1.2) < 0.1


def test_one_beta_method_for_every_market():
    idx = pd.bdate_range(end="2026-09-25", periods=260)
    br = np.random.default_rng(8).normal(0, 0.01, 260)
    bench = pd.Series(100 * np.exp(np.cumsum(br)), index=idx)
    stock = pd.Series(100 * np.exp(np.cumsum(1.5 * br)), index=idx)
    b, src = BS.select(stock, bench, info_beta=0.3)
    assert abs(b - 1.5) < 0.1 and src == "1y daily vs index"
    assert BS.select(stock, None, info_beta=0.3) == (0.3, "data provider")
    assert (BS.bench_key("500325.BO"), BS.bench_key("TCS.NS"), BS.bench_key("AAPL")) == ("BSESN", "IN", "US")


# ------------------------------------------------------------ the Top-20 blend
def test_blend_formula_and_quality_beats_thin_junk(series, monkeypatch):
    d = types.SimpleNamespace(ticker_db={"500001.BO": {"name": "JunkCo", "region": "IN", "group": "X"}})
    d._score_fundamental = types.MethodType(scanner.Top20ScanMixin._score_fundamental, d)
    monkeypatch.setattr(india, "fetch_bse_fundamentals", lambda c: {"trailingPE": 8, "fundamentalsSource": "bseindia.com"})
    monkeypatch.setattr(india, "fetch_nse_fundamentals", lambda s: {})
    monkeypatch.setattr(scanner, "fetch_screener_fundamentals", lambda s: {})
    full = dict(FULL_INFO, beta=1.8)
    d._fetch_info_with_retry = lambda t, **k: {} if t.endswith(".BO") else full
    idx = series["idx"]
    tj, tq = TS.get_score(series["wild"], idx)[2], TS.get_score(series["calm"], idx)[2]
    mj, mq = MS.get_score(series["wild"], idx)[2], MS.get_score(series["calm"], idx)[2]
    junk = d._score_fundamental("500001.BO", series["wild"], tj, mj, deep=True)
    qual = d._score_fundamental("RELIANCE.NS", series["calm"], tq, mq, deep=True)
    for r in (junk, qual):
        parts = [(r["fundamental"] * r["coverage"], 0.30), (r["technical"], 0.20), (r["momentum"], 0.10),
                 (r["risk"], 0.10), (r.get("beta_pct", 0.0), 0.10), (r.get("news"), 0.10), (r.get("ownership"), 0.10)]
        used = [(v, w) for v, w in parts if v is not None]
        exp = sum(v * w for v, w in used) / sum(w for _, w in used)
        assert abs(r["combined"] - exp) < 0.05, "30/20/10/10/10/10/10 blend must hold exactly"
    assert abs(qual["beta"] - 1.8) < 1e-9 and qual["beta_pct"] > 80
    assert junk["beta"] is None and junk["beta_pct"] == 0.0
    assert qual["combined"] > junk["combined"] + 20 and junk["coverage"] < 0.3


# ------------------------------------------------------------ universe rules
@pytest.mark.parametrize("ticker, meta, want", [
    ("RELIANCE.NS", {"region": "IN", "exchange": "NSE", "series": "EQ"}, True),
    ("500325.BO", {"region": "IN", "exchange": "BSE", "group": "A", "name": "Reliance Industries Ltd"}, True),
    ("AAPL", {"region": "US", "exchange": "NASDAQ"}, True),
    ("BAC", {"region": "US", "exchange": "NYSE"}, True),
    ("NIFTYBEES.NS", {"region": "IN", "exchange": "NSE", "name": "Nippon India ETF Nifty BeES"}, False),
    ("MOM100.NS", {"region": "IN", "exchange": "NSE", "name": "Motilal Oswal NASDAQ 100 ETF"}, False),
    ("543999.BO", {"region": "IN", "exchange": "BSE", "name": "Some Exchange Traded Fund"}, False),
    ("SILVERIETF.NS", {"region": "IN", "exchange": "NSE", "name": "Silver Fund"}, False),
    ("SBIETF.NS", {"region": "IN", "exchange": "NSE", "name": ""}, False),
    ("XYZ", {"region": "US", "exchange": "NYSE American"}, False),
    ("ARC1", {"region": "US", "exchange": "NYSE Arca"}, False),
    ("SPY", {"region": "US", "exchange": "NYSE Arca", "name": "SPDR S&P 500 ETF Trust"}, False),
    ("GLD", {"region": "US", "exchange": "NYSE Arca", "name": "SPDR Gold Shares"}, False),
    ("BRK-B", {"region": "US", "exchange": "Cboe BZX"}, False)])
def test_universe_is_stocks_on_nyse_nasdaq_nse_bse(ticker, meta, want):
    assert top20_is_scannable_stock(ticker, meta) == want


def test_market_cap_buckets_are_currency_aware():
    mb = top20_mcap_bucket
    assert mb(3.2e12, False) == "mega" and mb(5e10, False) == "large" and mb(1.5e10, False) == "large"
    assert mb(5e9, False) == "mid" and mb(4e8, False) == "mid" and mb(5e7, False) == "micro"
    assert mb(1.769e13, True) == "mega", "Reliance Rs17.7 lakh cr is mega"
    assert mb(3e11, True) == "large" and mb(1e10, True) == "mid" and mb(1e8, True) == "micro"
    assert mb(None, False) == mb(0, True) == mb(float("nan"), True) == "unknown"


# ------------------------------------------------------------ promoter holding + pledge (India)
def test_nse_pledge_filing_parsed_newest_quarter_first():
    """Real nseindia.com row shape (GMR Airports, Sep-2026): percPromoterShares
    is the share of the PROMOTERS' OWN holding that is pledged."""
    d = {"data": [
        {"shp": "30-Jun-2026", "percPromoterHolding": "    66.90", "percPromoterShares": "    20.00"},
        {"shp": "30-Sep-2026", "percPromoterHolding": "    67.48", "percPromoterShares": "    16.47",
         "percTotShares": "    11.12", "totPromoterHolding": "7193579906", "totPromoterShares": "1185000000"}]}
    assert india.parse_nse_pledge(d) == {"promoterHolding": 67.48, "promoterPledged": 16.47,
                                         "pledgeSource": "nseindia.com", "pledgeAsOf": "30-Sep-2026"}
    assert india.parse_nse_pledge({"comNameList": [], "data": []}) == {} == india.parse_nse_pledge(None)


def test_ownership_part_promoter_after_pledge_and_us_institutions():
    """User rule (Nov 2026): Ownership is its own 10% - India = promoter stake
    after pledged shares (60%+ = full marks), US = institutions + funds (80%+)."""
    from stock_analyzer.analysis.scoring import OwnershipScore as OS
    assert OS.get_score({"promoterHolding": 67.48, "promoterPledged": 0.0}, True)[0] == 100
    gmr = OS.get_score({"promoterHolding": 67.48, "promoterPledged": 16.47}, True)
    assert abs(gmr[0] - 67.48 * (1 - 0.1647) / 60 * 100) < 1e-6 and gmr[0] < 100, "pledge lowers the stake"
    assert abs(OS.get_score({"promoterHolding": 24.19, "promoterPledged": 39.8}, True)[0] - 24.27) < 0.01
    assert OS.get_score({"promoterHolding": 30.0}, True)[0] == 50, "pledge unknown: the holding as reported"
    assert OS.get_score({"promoterHolding": 0.02}, True) is None, "ITC: no promoter group - not scored"
    assert OS.get_score({"heldPercentInstitutions": 0.62}, False)[0] == 77.5
    assert OS.get_score({"heldPercentInstitutions": 0.95}, False)[0] == 100
    assert OS.get_score({}, False) is None and OS.get_score({}, True) is None
    # promoter data no longer moves the FUNDAMENTAL score (it is counted once, here)
    base = dict(FULL_INFO)
    assert FA.get_score(base)[:2] == FA.get_score(dict(base, promoterHolding=67.48, promoterPledged=50))[:2]
    sec = FA.analyze(dict(base, promoterHolding=67.48, promoterPledged=16.47, pledgeSource="nseindia.com",
                          pledgeAsOf="30-Sep-2026"))["Promoter & Pledge"]
    assert sec["Promoter Holding"] == "67.48% of all shares" and sec["Pledged (of promoter shares)"] == "16.47%"
    assert sec["Pledged (of all shares)"] == "11.11%" and sec["Unpledged promoter stake"] == "56.37% of all shares"
    assert "Promoter & Pledge" not in FA.analyze(base)


def test_news_tone_and_the_shared_blend():
    from stock_analyzer.analysis.scoring import NewsScore, blend_overall
    good = [{"title": "Company beats estimates, shares surge"}, {"title": "Record profit as orders soar"}]
    bad = [{"title": "Shares plunge after weak results"}]
    g, b_ = NewsScore.get_score(good), NewsScore.get_score(bad)
    assert g[0] > 60 and b_[0] < 40 and g[0] < 100 and b_[0] > 0, "a few headlines never score 0 / 100"
    assert abs(g[0] - (50 + 50 * (g[2] - g[3]) / (g[2] + g[3] + 6))) < 1e-9
    assert NewsScore.get_score(good + bad)[0] > 50 and NewsScore.get_score([{"title": "AGM on Friday"}])[0] == 50
    assert NewsScore.get_score([]) is None and NewsScore.get_score(None) is None
    assert abs(blend_overall(80, 60, 50, 40, 30, 90, 70) - (24 + 12 + 5 + 4 + 3 + 9 + 7)) < 1e-9
    # no news, no ownership: their 20% is shared out over the other 80%
    assert abs(blend_overall(80, 60, 50, 40, 30) - (24 + 12 + 5 + 4 + 3) / 0.8) < 1e-9
