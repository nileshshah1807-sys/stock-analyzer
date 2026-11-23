"""Daily Top 20 scan engine: degraded / healthy modes, leader-only deep pass,
cap-segment + market-cap guarantees, official Indian data, universes.
Ported from samples/e2e_degraded_scan.py, e2e_leader_deep_pass.py,
e2e_india_official.py, e2e_nse_all_listed.py and e2e_us_all_listed.py."""
import io
import json
import os
import time

import numpy as np
import pandas as pd
import pytest

from stock_analyzer import scanner
from stock_analyzer.analysis.scoring import MomentumScore, top20_is_scannable_stock
from stock_analyzer.sources import exchanges, india
from stock_analyzer.ui.ticker_db import TickerDbMixin

FULL = {"trailingPE": 13.0, "priceToBook": 2.0, "returnOnEquity": 0.28, "debtToEquity": 25.0,
        "profitMargins": 0.26, "revenueGrowth": 0.22, "currentRatio": 2.1, "pegRatio": 0.8, "trailingEps": 7.5}


class Var:
    v = None

    def set(self, v):
        self.v = v


class ScanHarness(TickerDbMixin, scanner.Top20ScanMixin):
    """The scan engine without a window: after() runs inline, no benchmarks."""
    def __init__(self, ticker_db=None):
        self.ticker_db = ticker_db or {}
        self.score_progress, self.score_status_var = Var(), Var()

    def after(self, delay, fn):
        fn()

    def _top20_benchmark_closes(self):
        return {"IN": None, "US": None}

    def _display_top20_results(self):
        pass


class DeadYF:
    class Ticker:
        def __init__(self, t):
            pass

        @property
        def info(self):
            raise Exception("HTTP 500 Internal Server Error")


@pytest.fixture
def scan_env(monkeypatch, tmp_path):
    """Isolated cache dir + every network fetcher the scan could reach stubbed."""
    for mod in (scanner, exchanges):
        monkeypatch.setattr(mod, "CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(scanner, "yf", DeadYF)
    monkeypatch.setattr(scanner, "fetch_us_deep_fundamentals", lambda t: {})
    monkeypatch.setattr(scanner, "fetch_screener_fundamentals", lambda s: {})
    monkeypatch.setattr(scanner, "fetch_yahoo_quotes_batch", lambda syms, **k: {})
    monkeypatch.setattr(india, "fetch_nse_fundamentals", lambda s: {})
    monkeypatch.setattr(india, "fetch_bse_fundamentals", lambda c: {})
    return tmp_path


def mkframe(drift, seed=42, price=100.0, vol=2e6, n=260, noise=0.011):
    p = price * np.exp(np.cumsum(np.random.default_rng(seed).normal(drift, noise, n)))
    return pd.DataFrame({"Close": p, "High": p * 1.01, "Low": p * 0.99, "Open": p, "Volume": np.full(n, vol)})


def blend(s, fund_key="fundamental_adj"):
    """30/20/10/10/10/10/10; a missing News / Ownership part shares its weight out."""
    parts = [(s[fund_key], 0.30), (s["technical"], 0.20), (s["momentum"], 0.10), (s["risk"], 0.10),
             (s.get("beta_pct", 0.0), 0.10), (s.get("news"), 0.10), (s.get("ownership"), 0.10)]
    used = [(v, w) for v, w in parts if v is not None]
    return sum(v * w for v, w in used) / sum(w for _, w in used)


# ------------------------------------------------------------ degraded vs healthy
SIM = [f"SIM{i}" for i in range(6)]
SIM_FRAMES = {t: mkframe(0.0015 - i * 0.0003) for i, t in enumerate(SIM)}


def test_yahoo_outage_redistributes_weights(scan_env):
    app = ScanHarness()
    app._batch_download_prices = lambda tickers: dict(SIM_FRAMES)
    app._top20_scan_thread(SIM)
    assert app._top20_fund_off is True and "fundamentals offline" in app.score_status_var.v
    top = app.scored_stocks[0]
    assert abs(top["combined"] - (top["technical"] * 0.20 + top["momentum"] * 0.10 + top["risk"] * 0.10) / 0.40) < 0.51
    assert top["combined"] > 60 and any(s["combined"] >= 55 for s in app.scored_stocks)


def test_scan_with_no_prices_fails_loudly(scan_env):
    """Yahoo throttling every batch used to end in 'Complete! Scored 0 stocks'
    and an empty table, with no hint that the download itself had failed."""
    app = ScanHarness()
    app._batch_download_prices = lambda tickers: {}
    with pytest.raises(RuntimeError, match="no prices"):
        app._top20_scan_thread(SIM)


def test_healthy_bulk_fundamentals_use_strict_blend(scan_env, monkeypatch):
    full = dict(FULL, trailingPE=16.0, longName="Simulated Corp")
    monkeypatch.setattr(scanner, "fetch_yahoo_quotes_batch", lambda syms, **k: {s: dict(full) for s in syms})
    app = ScanHarness()
    app._batch_download_prices = lambda tickers: dict(SIM_FRAMES)
    app._top20_scan_thread(SIM)
    top = app.scored_stocks[0]
    assert app._top20_fund_off is False and "fundamentals offline" not in app.score_status_var.v
    assert top["coverage"] == 1.0 and abs(top["combined"] - blend(top)) < 0.01
    assert os.path.exists(os.path.join(scan_env, "fundamentals_cache.json"))


# ------------------------------------------------------------ leader-only deep pass
N = 200
LEAD = [f"SIM{i:03d}" for i in range(N)]
LEAD_FRAMES = {t: mkframe(0.0002 + 0.00002 * i, seed=i, noise=0.010) for i, t in enumerate(LEAD)}


def test_per_ticker_fetches_only_for_leaders_and_rows_carry_real_data(scan_env, monkeypatch):
    monkeypatch.setattr(scanner, "fetch_yahoo_quotes_batch",
                        lambda syms, **k: {s: {"trailingPE": 18.0, "longName": f"{s} Corp"} for s in syms})
    calls = []
    app = ScanHarness()
    app._batch_download_prices = lambda tickers: dict(LEAD_FRAMES)
    app._fetch_info_with_retry = lambda t, **k: (calls.append(t), dict(FULL))[1]
    app._top20_scan_thread(LEAD)
    assert len(calls) == min(scanner.TOP20_DEEP_N, N) and len(set(calls)) == len(calls)
    assert not app._top20_fund_off
    top = app.scored_stocks[0]
    assert top["coverage"] == 1.0 and top["fundamental"] >= 90 and abs(top["combined"] - blend(top)) < 0.01
    for s in app.scored_stocks:
        assert s["coverage"] >= 0.5 and s["combined"] >= 55, "report gate: POSITIVE-or-better, real data"
    assert set(LEAD) - set(calls), "most of the universe must skip the per-ticker fetch"


def test_every_cap_segment_reaches_the_deep_pass(scan_env, monkeypatch):
    seed = {s: {"trailingPE": 18.0, "longName": f"{s} Corp"} for s in LEAD}
    seed["SIM050"] = {"trailingPE": 14.0, "longName": "Mid Corp", "marketCap": 5e8}
    seed["SIM130"] = {"trailingPE": 11.0, "longName": "Micro Corp", "marketCap": 8e7}
    seed["RELIANCE.NS"] = {"trailingPE": 20.0, "longName": "Reliance", "marketCap": 1.6e13}
    monkeypatch.setattr(scanner, "fetch_yahoo_quotes_batch", lambda syms, **k: dict(seed))
    monkeypatch.setattr(scanner, "fetch_india_official_info", lambda t, c=None: {})
    frames = dict(LEAD_FRAMES, **{"RELIANCE.NS": mkframe(0.0003, seed=999, noise=0.010)})
    calls, cache = [], {}
    app = ScanHarness()
    app._info_cache, app._save_info_cache = (lambda: cache), (lambda: None)
    app._batch_download_prices = lambda tickers: frames
    app._fetch_info_with_retry = lambda t, **k: (calls.append(t), dict(FULL))[1]
    app._top20_scan_thread(LEAD + ["RELIANCE.NS"])
    assert {"SIM050", "SIM130", "RELIANCE.NS"} <= set(calls)


def test_market_cap_giants_forced_into_deep_pass(scan_env, monkeypatch):
    seed = {s: {"trailingPE": 18.0, "longName": f"{s} Corp"} for s in LEAD}
    seed["SIM000"] = {"trailingPE": 22.0, "longName": "Giant Corp", "marketCap": 3.2e12}
    seed["SIM007"] = {"trailingPE": 15.0, "longName": "Big Corp", "marketCap": 8e11}
    monkeypatch.setattr(scanner, "fetch_yahoo_quotes_batch", lambda syms, **k: dict(seed))
    calls, cache = [], {}
    app = ScanHarness()
    app._info_cache, app._save_info_cache = (lambda: cache), (lambda: None)
    app._batch_download_prices = lambda tickers: dict(LEAD_FRAMES)
    app._fetch_info_with_retry = lambda t, **k: (calls.append(t), dict(FULL))[1]
    app._top20_scan_thread(LEAD)
    assert len(calls) == min(scanner.TOP20_DEEP_N, N) + 2 and {"SIM000", "SIM007"} <= set(calls)
    shown = {s["ticker"]: s for s in app.scored_stocks}
    assert "SIM000" not in shown or shown["SIM000"]["coverage"] >= 0.5


def test_live_usd_inr_and_sector_medians_saved(scan_env, monkeypatch):
    calls = []

    def quotes(syms, **k):
        calls.append(list(syms))
        return {"INR=X": {"currentPrice": 95.82}} if syms == ["INR=X"] else \
            {s: {"trailingPE": 20.0, "marketCap": 1e11} for s in syms}
    monkeypatch.setattr(scanner, "fetch_yahoo_quotes_batch", quotes)
    monkeypatch.setattr(scanner, "fetch_india_official_info", lambda t, c=None: {})
    app = ScanHarness({"AAA": {"region": "US", "sector": "Technology"},
                       "BBB.NS": {"region": "IN", "industry": "Private Sector Bank"}})
    app._batch_download_prices = lambda tickers: {"AAA": mkframe(0.001), "BBB.NS": mkframe(0.001, price=1000)}
    app._fetch_info_with_retry = lambda t, **k: {}
    app._top20_scan_thread(["AAA", "BBB.NS"])
    assert app._inr_per_usd == 95.82 and ["INR=X"] in calls, "live FX, not the fixed 83.0"
    with open(os.path.join(scan_env, "sector_peer_stats.json")) as f:
        saved = json.load(f)["stats"]
    assert {"US|technology", "IN|financials"} <= set(saved)


# ------------------------------------------------------------ official Indian data
RELIANCE_CROSS_MASTER = {"nse": ["RELIANCE"], "bse": ["500325"], "us": [], "nse_names": {}, "bse_names": {},
                         "us_names": {}, "us_meta": {},
                         "nse_meta": {"RELIANCE": {"series": "EQ", "isin": "INE002A01018"}},
                         "bse_meta": {"500325": {"group": "A", "isin": "INE002A01018"}}}
NSE_OK = {"RELIANCE": {"trailingPE": 22.5, "nseSeries": "EQ", "industry": "Refineries",
                       "longName": "Reliance Industries Limited", "fundamentalsSource": "nseindia.com"}}
BSE_OK = {"500325": {"trailingPE": 12.66, "trailingEps": 104.37, "faceValue": 10.0, "sector": "Energy",
                     "industry": "Refineries & Marketing", "bseGroup": "A", "longName": "Reliance Industries Ltd",
                     "fundamentalsSource": "bseindia.com"}}
LINEAR = pd.DataFrame({"Close": np.linspace(500, 800, 260), "High": np.linspace(505, 805, 260),
                       "Low": np.linspace(495, 795, 260), "Open": np.linspace(500, 800, 260),
                       "Volume": np.full(260, 2_000_000)})


@pytest.fixture
def india_env(scan_env, monkeypatch):
    state = {"nse_alive": True}
    monkeypatch.setattr(india, "fetch_nse_fundamentals",
                        lambda s: dict(NSE_OK.get(s, {})) if state["nse_alive"] else {})
    monkeypatch.setattr(india, "fetch_bse_fundamentals", lambda c: dict(BSE_OK.get(c, {})))
    with open(os.path.join(scan_env, "symbol_master.json"), "w") as f:
        json.dump(dict(RELIANCE_CROSS_MASTER, timestamp=time.time()), f)
    app = ScanHarness({"RELIANCE.NS": {"name": "Reliance Industries Limited", "region": "IN", "series": "EQ"},
                       "500325.BO": {"name": "Reliance Industries Ltd", "region": "IN", "group": "A"}})
    app._isin_cross = exchanges.build_isin_cross_map(RELIANCE_CROSS_MASTER)
    app._bulk_info = {}
    app._fetch_info_with_retry = lambda t, **k: {}
    return app, state


def test_isin_cross_map():
    cross = exchanges.build_isin_cross_map(RELIANCE_CROSS_MASTER)
    assert cross["nse_to_bse"]["RELIANCE"] == "500325" and cross["bse_to_nse"]["500325"] == "RELIANCE"


def test_ns_stock_own_exchange_wins_and_bse_twin_fills(india_env):
    app, _ = india_env
    mom = MomentumScore.get_score(LINEAR)[2]
    r = app._score_fundamental("RELIANCE.NS", LINEAR, 70.0, mom, deep=True)
    assert r["info"]["trailingPE"] == 22.5 and r["info"]["trailingEps"] == 104.37 and r["coverage"] >= 2 / 9


def test_nse_down_bse_twin_still_supplies(india_env):
    app, state = india_env
    state["nse_alive"] = False
    r = app._score_fundamental("RELIANCE.NS", LINEAR, 70.0, 50.0, deep=True)
    assert r["info"]["trailingPE"] == 12.66 and r["info"]["fundamentalsSource"] == "bseindia.com"


def test_bo_scrip_reads_bse_first(india_env):
    app, _ = india_env
    r = app._score_fundamental("500325.BO", LINEAR, 65.0, 50.0, deep=True)
    assert r["info"]["trailingPE"] == 12.66 and r["info"].get("bseGroup") == "A"


def test_whole_scan_with_yahoo_dead_keeps_official_data(india_env):
    app, _ = india_env
    app._batch_download_prices = lambda tickers: {"RELIANCE.NS": LINEAR, "500325.BO": LINEAR}
    app._top20_scan_thread(["RELIANCE.NS", "500325.BO"])
    assert not app._top20_fund_off
    assert all(s["combined"] >= 55 and s["coverage"] > 0 for s in app.scored_stocks)


def test_screener_supplies_deep_metrics_when_exchanges_fail(india_env, monkeypatch):
    app, state = india_env
    state["nse_alive"] = False
    monkeypatch.setattr(india, "fetch_bse_fundamentals", lambda c: {})
    scr = {"trailingPE": 15.6, "priceToBook": 3.42, "returnOnEquity": 0.212, "debtToEquity": 3.7,
           "profitMargins": 0.33, "revenueGrowth": 0.13, "earningsGrowth": 0.26, "pegRatio": 0.6,
           "trailingEps": 152.13, "fundamentalsSource": "screener.in"}
    monkeypatch.setattr(scanner, "fetch_screener_fundamentals", lambda s: dict(scr))
    r = app._score_fundamental("LUPIN.NS", LINEAR, 70.0, 50.0, deep=True)
    assert r["coverage"] >= 0.85 and r["info"]["returnOnEquity"] == 0.212 and r["info"]["debtToEquity"] == 3.7


# ------------------------------------------------------------ NSE universe
MAIN_CSV = ("SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE\n"
            "RELIANCE,Reliance Industries Limited,EQ,29-NOV-1995,10,1,INE002A01018,10\n"
            "M&M,Mahindra & Mahindra Limited,EQ,20-JAN-1956,5,1,INE101A01026,5\n"
            "TCS,Tata Consultancy Services Limited,EQ,25-AUG-2004,1,1,INE467B01029,1\n"
            "TTOVERIFIED,Some T2T Co Limited,BE,01-JAN-2020,10,1,INE000Z01011,10\n")
SME_CSV = ("SYMBOL,NAME_OF_COMPANY,SERIES,DATE_OF_LISTING,PAID_UP_VALUE,ISIN_NUMBER,FACE_VALUE,\n"
           "AAKAAR,Aakaar Medical Technologies Limited,SM,19-MAY-2025,10,INE0XXX01010,10\n"
           "AARADHYA,Aaradhya Disposal Industries Limited,SM,15-AUG-2023,10,INE0YYY01011,10\n")


def test_nse_csv_parser_handles_main_board_and_sme_headers():
    s1, n1, m1 = exchanges._parse_nse_csv(MAIN_CSV, "EQ", "MAIN")
    s2, n2, m2 = exchanges._parse_nse_csv(SME_CSV, "SM", "SME")
    assert s1 == {"RELIANCE", "M&M", "TCS", "TTOVERIFIED"} and m1["TTOVERIFIED"]["series"] == "BE"
    assert s2 == {"AAKAAR", "AARADHYA"} and m2["AAKAAR"]["listing"] == "SME" and "AAKAAR" in n2
    assert m1["RELIANCE"]["isin"] == "INE002A01018"


@pytest.fixture
def nse_universe():
    s1, n1, m1 = exchanges._parse_nse_csv(MAIN_CSV, "EQ", "MAIN")
    s2, n2, m2 = exchanges._parse_nse_csv(SME_CSV, "SM", "SME")
    syms, names, meta = sorted(s1 | s2), {**n1, **n2}, {**m1, **m2}
    app = ScanHarness({"AAPL": {"name": "AAPL", "region": "US"}, "MSFT": {"name": "MSFT", "region": "US"}})
    app._add_india_to_db(app.ticker_db, syms, ["500325", "534109"], names,
                         {"500325": "Reliance Industries Ltd", "534109": "Pyxis Finvest Ltd"},
                         {"500325": {"group": "A", "mcap": 1.8e6, "isin": "INE002A01018", "industry": "Refineries"},
                          "534109": {"group": "MT", "mcap": 11.23}}, meta)
    return app, syms


def test_every_nse_listing_incl_sme_is_scanned(nse_universe):
    app, syms = nse_universe
    assert len([k for k in app.ticker_db if k.endswith(".NS")]) == len(syms)
    assert app.ticker_db["AAKAAR.NS"]["series"] == "SM" and app.ticker_db["AAKAAR.NS"]["listing"] == "SME"
    assert app.ticker_db["RELIANCE.NS"]["industry"] == "Refineries", "NSE inherits BSE twin's industry via ISIN"
    us_n, nse_n, bse_n = app._top20_universe_counts()
    ind = app._top20_market_tickers("in")
    assert nse_n == len(syms) and "AAKAAR.NS" in ind


def test_market_partition_is_strict(nse_universe):
    app, _ = nse_universe
    us, ind, both = (app._top20_market_tickers(m) for m in ("us", "in", "all"))
    assert us and all(not t.endswith((".NS", ".BO")) for t in us)
    assert all(t.endswith((".NS", ".BO")) for t in ind) and len(both) == len(us) + len(ind)


@pytest.mark.parametrize("nse, yahoo, market, pe, roe", [
    ({"trailingPE": 11.11, "industry": "Refineries", "nseSeries": "EQ", "faceValue": 10.0,
      "fundamentalsSource": "nseindia.com", "longName": "Reliance Industries Limited"},
     {"trailingPE": 999, "returnOnEquity": 0.21, "shortName": "YahooName"}, "NSE", 11.11, 0.21),
    ({"nseSeries": "BE", "fundamentalsSource": "nseindia.com"}, {}, "NSE-BE", None, None),
    ({}, {"returnOnEquity": 0.3}, "NSE", None, 0.3)])
def test_nse_precedence_and_series_tags(nse_universe, monkeypatch, scan_env, nse, yahoo, market, pe, roe):
    app, _ = nse_universe
    monkeypatch.setattr(india, "fetch_nse_fundamentals", lambda s: dict(nse))
    app._fetch_info_with_retry = lambda t, **k: dict(yahoo)
    r = app._score_fundamental("RELIANCE.NS", pd.DataFrame({"Close": [100.0] * 60 + [101.5]}), 60.0, deep=True)
    assert r["market"] == market
    if pe is not None:
        assert r["info"]["trailingPE"] == pe and r["company"] == "Reliance Industries Limited"
    if roe is not None:
        assert r["info"]["returnOnEquity"] == roe


def test_sme_series_tag(nse_universe, monkeypatch, scan_env):
    app, _ = nse_universe
    monkeypatch.setattr(india, "fetch_nse_fundamentals", lambda s: {"nseSeries": "SM", "fundamentalsSource": "nseindia.com"})
    app._fetch_info_with_retry = lambda t, **k: {}
    r = app._score_fundamental("AAKAAR.NS", pd.DataFrame({"Close": [100.0] * 61}), 50.0, deep=True)
    assert r["market"] == "NSE-SME"


# ------------------------------------------------------------ US universe
def _directory():
    nasdaq = ["Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares",
              "AAPL|Apple Inc. - Common Stock|Q|N|N|100|N|N",
              "MSFT|Microsoft Corporation - Common Stock|Q|N|N|100|N|N",
              "QQQ|Invesco QQQ Trust, Series 1|G|N|N|100|Y|N",
              "ZZZT|Test Issue Corp|Q|Y|N|100|N|N",
              "ABCW|ABC Corp - Warrant|Q|N|N|100|N|N"]
    nasdaq += [f"NQ{i:03d}|Nasdaq Company {i} Inc. - Common Stock|Q|N|N|100|N|N" for i in range(110)]
    nasdaq.append("File Creation Time: 0926202612:00|||||||")
    other = ["ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol",
             "JPM|JPMorgan Chase & Co. Common Stock|N|JPM|N|100|N|JPM",
             "GE|GE Aerospace Common Stock|N|GE|N|100|N|GE",
             "BRK.B|Berkshire Hathaway Inc. Class B|N|BRK.B|N|100|N|BRK=B",
             "SPY|SPDR S&P 500 ETF Trust|P|SPY|Y|100|N|SPY",
             "BAC.PRA|Bank of America 6% Preferred|N|BAC.PRA|N|100|N|BAC-A",
             "ARCX|Arca Listed Co Common Stock|P|ARCX|N|100|N|ARCX",
             "AMEX1|Amex Co Common Stock|A|AMEX1|N|100|N|AMEX1"]
    other += [f"NY{i:03d}|NYSE Company {i} Corp Common Stock|N|NY{i:03d}|N|100|N|NY{i:03d}" for i in range(110)]
    other.append("File Creation Time: 0926202612:00|||||||")
    return {"nasdaqlisted": "\n".join(nasdaq), "otherlisted": "\n".join(other)}


@pytest.fixture
def us_master(monkeypatch):
    texts = _directory()
    monkeypatch.setattr(exchanges, "_http_get",
                        lambda url, **k: texts["nasdaqlisted" if "nasdaqlisted" in url else "otherlisted"])
    monkeypatch.setattr(exchanges, "fetch_us_sectors", lambda: {"AAPL": ("Technology", "Computer Manufacturing")})
    return exchanges.fetch_us_master()


def test_us_directory_filters_and_exchanges(us_master):
    syms, names, meta = us_master
    for s in ("AAPL", "MSFT", "JPM", "GE", "BRK-B"):
        assert s in syms
    for junk in ("SPY", "QQQ", "ZZZT", "ABCW", "BAC-PRA"):
        assert junk not in syms, f"{junk} (ETF/test/warrant/preferred) leaked"
    assert "apple" in names["AAPL"].lower() and meta["AAPL"]["exchange"] == "NASDAQ"
    assert meta["JPM"]["exchange"] == "NYSE" and meta["ARCX"]["exchange"] == "NYSE Arca"
    assert meta["AAPL"]["sector"] == "Technology", "NASDAQ screener sector attached"


def test_us_db_merge_scan_gate_and_cap(us_master, monkeypatch):
    syms, names, meta = us_master
    app = ScanHarness({t: {"name": t, "region": "US", "exchange": "ETF"} for t in ("SPY", "QQQ", "IWM")})
    app._add_us_to_db(app.ticker_db, syms, names, meta)
    assert len([t for t, m in app.ticker_db.items() if m.get("region") == "US"]) == len(syms) + 3
    assert app.ticker_db["SPY"].get("live") is None and app.ticker_db["AAPL"]["live"] is True
    assert app.ticker_db["AAPL"]["sector"] == "Technology"
    us_rows = {t: m for t, m in app.ticker_db.items() if m.get("region") == "US"}
    expected = sum(1 for t, m in us_rows.items() if top20_is_scannable_stock(t, m))
    us_list = app._top20_market_tickers("us")
    assert app._top20_universe_counts()[0] == len(us_list) == expected
    assert not {"SPY", "QQQ", "IWM", "ARCX", "AMEX1"} & set(us_list) and {"AAPL", "BRK-B"} <= set(us_list)
    monkeypatch.setattr(scanner, "TOP20_US_CAP", 50)
    assert len(app._top20_market_tickers("us")) == 50


# ------------------------------------------------------------ BSE universe (e2e_bse_fundamentals, offline part)
@pytest.fixture
def bse_universe():
    codes = ["500325", "532540", "590001", "543210", "539999", "590099"]
    names = {"500325": "Reliance Industries Ltd", "532540": "Tata Consultancy Services Ltd",
             "590001": "Small X Group Co Ltd", "543210": "Tiny SME Co Ltd",
             "539999": "Nippon India ETF Nifty BeES", "590099": "No Mcap Yet Ltd"}
    meta = {"500325": {"group": "A", "mcap": 1.8e6}, "532540": {"group": "A", "mcap": 1.2e6},
            "590001": {"group": "X", "mcap": 150.0}, "543210": {"group": "MT", "mcap": 45.0},
            "539999": {"group": "F", "mcap": 900.0}, "590099": {"group": "XT"}}
    app = ScanHarness({"AAPL": {"name": "AAPL", "region": "US"}})
    app._add_india_to_db(app.ticker_db, [], codes, {}, names, meta, {})
    return app


def test_bse_all_groups_scanned_by_mcap_etfs_excluded(bse_universe):
    app, db = bse_universe, bse_universe.ticker_db
    assert db["590001.BO"]["group"] == "X" and db["543210.BO"]["group"] == "MT" and db["500325.BO"]["mcap"] > 0
    bo = [t for t in app._top20_market_tickers("in") if t.endswith(".BO")]
    assert "590001.BO" in bo and "543210.BO" in bo and "590099.BO" in bo, "X / SME / XT scrips are scanned"
    assert "539999.BO" not in bo, "ETFs are not stocks"
    assert bo[:2] == ["500325.BO", "532540.BO"], "largest market cap leads the scan"
    caps = [db[t].get("mcap") or 0 for t in bo]
    assert caps == sorted(caps, reverse=True)
    assert app._top20_universe_counts()[2] == 5


def test_bse_cap_when_set(bse_universe, monkeypatch):
    monkeypatch.setattr(scanner, "TOP20_BSE_CAP", 3)
    bo = [t for t in bse_universe._top20_market_tickers("in") if t.endswith(".BO")]
    assert bo == ["500325.BO", "532540.BO", "590001.BO"]


def test_us_directory_half_download_keeps_the_cached_list(monkeypatch):
    """Nov 2026: the Nasdaq file failed, the NYSE file arrived, and the half
    list replaced the full cache - AAPL, SEIC, MEDP, CTAS vanished from search."""
    texts = _directory()
    monkeypatch.setattr(exchanges, "_http_get", lambda url, **k: texts["otherlisted"] if "otherlisted" in url else None)
    monkeypatch.setattr(exchanges.urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(OSError("ftp down")))
    assert exchanges._fetch_us_directory() == ([], {}, {}, [])


def test_us_directory_falls_back_to_nasdaq_ftp(monkeypatch):
    texts = _directory()
    monkeypatch.setattr(exchanges, "_http_get", lambda url, **k: None)   # website answers 503
    seen = []

    def ftp(url, timeout=None):
        seen.append(url)
        return io.BytesIO(texts["nasdaqlisted" if "nasdaqlisted" in url else "otherlisted"].encode())
    monkeypatch.setattr(exchanges.urllib.request, "urlopen", ftp)
    monkeypatch.setattr(exchanges, "fetch_us_sectors", lambda: {})
    syms, names, meta, listed = exchanges._fetch_us_directory()
    assert seen[0] == "ftp://ftp.nasdaqtrader.com/symboldirectory/nasdaqlisted.txt"
    assert "JPM" in syms and any(s.startswith("NQ") for s in syms)


def test_builtin_us_rows_get_the_company_name(us_master):
    syms, names, meta = us_master
    app = ScanHarness()
    app.ticker_db = {"AAPL": {"name": "AAPL", "region": "US", "exchange": "NYSE/NASDAQ"}}
    app._add_us_to_db(app.ticker_db, syms, names, meta)
    assert app.ticker_db["AAPL"]["name"] != "AAPL" and app.ticker_db["AAPL"]["exchange"] == "NASDAQ"
