"""v3.5.2 improvements: one P/E per company, BSE-only scan fallback, parallel
loading, scans kept across restarts, live Home universes, Indian number
formats, live-quote PDF cover, score back-test + track record."""
import json
import re
import threading
import time
import types

import customtkinter as ctk
import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader

from stock_analyzer import config, scan_store, scanner, utils
from stock_analyzer.analysis import backtest
from stock_analyzer.analysis.scoring import FundamentalAnalysis
from stock_analyzer.sources import exchanges, india, market
from stock_analyzer.sources.market import MarketScanner, home_universe
from stock_analyzer.ui import analysis as ui_analysis, backtest_panel
from helpers import labels_of, make_frame, run_mainloop_until

gui = pytest.mark.gui


# ------------------------------------------------------------ 8  version
def test_version_is_3_5_2():
    assert config.APP_VERSION_NUM == "3.5.2" and config.APP_VERSION.endswith("v3.5.2")


# ------------------------------------------------------------ 6  Indian number formats
def test_indian_digit_grouping_and_market_cap():
    g = utils.indian_grouping
    assert [g(x) for x in (0, 999, 1000, 123456, 1234567, 12345678)] == \
        ["0", "999", "1,000", "1,23,456", "12,34,567", "1,23,45,678"]
    assert g(-1234567) == "-12,34,567" and g(1600763.6) == "16,00,764"
    assert utils._fmt_market_cap(16007640054253.8, True) == "Rs16,00,764 Cr", "was 'Rs16.01T' on the Overview"
    assert utils._fmt_market_cap(9.34e8, True) == "Rs93 Cr" and utils._fmt_market_cap(3.19e12, False) == "$3.19T"


def test_debt_equity_shown_as_a_ratio():
    assert utils.format_debt_equity(44.57) == "0.45x" and utils.format_debt_equity(0) == "0.00x"
    assert utils.format_debt_equity(None) == "N/A" and utils.format_debt_equity("junk") == "N/A"
    assert utils.format_metric("Debt/Equity", 114.83) == "1.15x" and utils.format_metric("Debt/Equity", "N/A") == "N/A"
    assert utils.format_metric("Current Ratio", 1.6) == "1.60", "other ratios unchanged"
    row = [d for d in FundamentalAnalysis.get_score({"debtToEquity": 44.57})[3] if d[0] == "Debt/Equity"][0]
    assert row[1] == "0.45x" and row[2] == "Undervalued", "display changed, thresholds did not"


# ------------------------------------------------------------ 7  one live price everywhere
def test_live_price_numbers_prefer_the_quote():
    data = make_frame([100.0, 101.0, 102.0])
    n = utils.live_price_numbers(data, {"regularMarketPrice": 110.0, "regularMarketPreviousClose": 100.0})
    assert n["price"] == 110.0 and n["change"] == 10.0 and abs(n["pct"] - 10.0) < 1e-9
    n = utils.live_price_numbers(data, {})
    assert n["price"] == 102.0 and n["prev"] == 101.0 and abs(n["pct"] - 100 / 101) < 1e-9
    assert utils.live_price_numbers(None, {})["price"] is None
    cards = utils.build_overview_price_cards(data, {"regularMarketPrice": 110.0, "regularMarketPreviousClose": 100.0}, "Rs")
    assert cards["price"] == "Rs110.00" and cards["change"] == "+10.00 (+10.00%)"


def test_pdf_cover_shows_the_live_quote_and_indian_formats(tmp_path, monkeypatch):
    from test_reports import ReportHarness, _demo_info, _frame, run_in_worker
    monkeypatch.setattr(ui_analysis, "CACHE_DIR", str(tmp_path))
    h = ReportHarness()
    frame = _frame()
    last = float(frame["Close"].iloc[-1])
    info = _demo_info(frame["Close"].values)
    info.update(regularMarketPrice=round(last * 1.05, 2), regularMarketPreviousClose=round(last, 2),
                marketCap=16007640054253.8, debtToEquity=44.57)
    info.pop("regularMarketChange", None)
    h.current_ticker, h.current_data, h.current_info = "DEMO.NS", frame, info
    out = tmp_path / "live.pdf"
    run_in_worker(h._generate_colorful_pdf, str(out))
    pages = PdfReader(str(out)).pages
    cover, summary = pages[0].extract_text(), pages[1].extract_text()
    assert f"Rs{last * 1.05:.2f}" in cover, "the cover used to print the last daily bar, not the live quote"
    assert "(+5.00%)" in cover
    assert "Rs16,00,764 Cr" in summary and "0.45x" in summary


# ------------------------------------------------------------ 1  one P/E per company
def test_unified_pe_order_and_references():
    info = {"trailingPE": 11.3, "peBSE": 11.3, "peNSE": 18.2, "peYahoo": 19.2, "peScreener": 21.4,
            "accountsBasis": "consolidated", "trailingEps": 104.4, "epsScreener": 55.1}
    out = india.unify_indian_pe(dict(info))
    assert out["trailingPE"] == 21.4 and out["peSource"] == "screener.in (consolidated accounts)"
    assert out["peReferences"] == {"nseindia.com": 18.2, "bseindia.com": 11.3, "Yahoo Finance": 19.2}
    assert out["trailingEps"] == 55.1, "EPS on the same basis as the P/E"
    out = india.unify_indian_pe({"trailingPE": 11.3, "peBSE": 11.3, "peYahoo": 19.2, "trailingEps": 104.4})
    assert out["trailingPE"] == 11.3 and out["peSource"] == "bseindia.com" and out["trailingEps"] == 104.4
    assert out["peReferences"] == {"Yahoo Finance": 19.2}
    out = india.unify_indian_pe({"peScreener": -4.0, "peNSE": "junk", "peYahoo": 25.0})
    assert out["trailingPE"] == 25.0 and out["peSource"] == "Yahoo Finance" and out["peReferences"] == {}
    untouched = {"trailingPE": 30.0, "longName": "X"}
    assert india.unify_indian_pe(dict(untouched)) == untouched, "no source figures -> nothing changes"


def test_every_source_records_its_own_pe(monkeypatch):
    monkeypatch.setattr(india, "_http_get", lambda url, **k: json.dumps(
        {"SecurityCode": "500325", "PE": "11.31", "EPS": "104.37", "Group": "A"}))
    monkeypatch.setattr(india, "time", types.SimpleNamespace(sleep=lambda s: None, time=time.time))
    assert india.fetch_bse_fundamentals("500325")["peBSE"] == 11.31
    nse = india._parse_nse_quote({"equityResponse": [{"metaData": {}, "tradeInfo": {}, "priceInfo": {},
                                                      "secInfo": {"pdSymbolPe": 18.22}}]})
    assert nse["peNSE"] == 18.22 and nse["trailingPE"] == 18.22


def test_scan_leader_gets_the_unified_pe(monkeypatch, tmp_path):
    monkeypatch.setattr(scanner, "CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(scanner, "fetch_india_official_info",
                        lambda t, c: {"trailingPE": 11.3, "peBSE": 11.3, "peNSE": 18.2})
    monkeypatch.setattr(scanner, "fetch_screener_fundamentals", lambda s: {
        "trailingPE": 21.4, "peScreener": 21.4, "accountsBasis": "consolidated", "returnOnEquity": 0.09})
    app = types.SimpleNamespace(_bulk_info={"500325.BO": {"trailingPE": 19.2, "marketCap": 1.6e13}},
                                _isin_cross={"bse_to_nse": {"500325": "RELIANCE"}}, ticker_db={},
                                _sector_stats=None, _bench_closes_map={}, _info_cache_data={})
    app._info_cache = lambda: app._info_cache_data
    app._fetch_info_with_retry = lambda t, deepen=False: {}
    row = scanner.Top20ScanMixin._score_fundamental(app, "500325.BO", make_frame(np.linspace(100, 120, 260)),
                                                    60.0, 60.0, deep=True)
    assert row["info"]["trailingPE"] == 21.4 and row["info"]["peSource"].startswith("screener.in")
    assert row["info"]["peReferences"] == {"nseindia.com": 18.2, "bseindia.com": 11.3, "Yahoo Finance": 19.2}
    assert row["price_num"] == 120.0, "numeric price kept for the track record"


@gui
def test_fundamental_tab_names_the_pe_source(bare_app, tmp_path, monkeypatch):
    monkeypatch.setattr(ui_analysis, "CACHE_DIR", str(tmp_path))
    app = bare_app
    app.tabs = ctk.CTkTabview(app)
    for t in ("Fundamental", "Overview"):
        app.tabs.add(t)
    app.current_ticker, app.current_data = "RELIANCE.NS", make_frame(np.linspace(100, 120, 60))
    app.current_info = {"trailingPE": 21.4, "peSource": "screener.in (consolidated accounts)",
                        "peReferences": {"nseindia.com": 18.22, "bseindia.com": 11.31}, "debtToEquity": 44.57,
                        "marketCap": 16007640054253.8}
    app.current_meta = None
    app.update_fundamental()
    txt = " || ".join(labels_of(app.tabs.tab("Fundamental")))
    assert "P/E used: 21.40 - screener.in (consolidated accounts)" in txt
    assert "nseindia.com 18.22" in txt and "bseindia.com 11.31" in txt and "0.45x" in txt
    app.update_overview()
    assert "Rs16,00,764 Cr" in labels_of(app.tabs.tab("Overview"))
    app.current_info = {"trailingPE": 30.0}
    assert app._pe_basis_note() == "", "a US stock has a single P/E source - no note"


# ------------------------------------------------------------ 3  parallel loading
def test_run_parallel_overlaps_jobs_and_isolates_failures():
    spans = {}

    def job(name, fail=False):
        def run():
            spans[name] = [time.time(), None]
            time.sleep(0.3)
            spans[name][1] = time.time()
            if fail:
                raise RuntimeError("boom")
            return name.upper()
        return run
    got = utils.run_parallel({"a": job("a"), "b": job("b"), "c": job("c", fail=True)})
    assert got == {"a": "A", "b": "B", "c": None}
    first_end = min(s[1] for s in spans.values())
    assert all(s[0] < first_end for s in spans.values()), "every job started before the first one finished"
    assert utils.run_parallel({}) == {}


@gui
def test_stock_load_fetches_its_sources_side_by_side(bare_app, monkeypatch, tmp_path):
    app, spans = bare_app, {}

    def timed(name, result):
        def run(*a, **k):
            spans[name] = [time.time(), None]
            time.sleep(0.4)
            spans[name][1] = time.time()
            return result
        return run
    frame = make_frame(np.linspace(100, 130, 260))
    monkeypatch.setattr(ui_analysis, "fetch_price_history", timed("history", frame))
    monkeypatch.setattr(ui_analysis, "yf", types.SimpleNamespace(Ticker=lambda t: types.SimpleNamespace(info={})))
    monkeypatch.setattr(ui_analysis, "enrich_indian_info", timed("fundamentals", {"longName": "Demo", "trailingPE": 20.0}))
    monkeypatch.setattr(ui_analysis.NewsFetcher, "get_news", staticmethod(timed("news", [{"title": "x"}])))
    monkeypatch.setattr(ui_analysis, "nse_holidays", lambda fetch=False: None)
    monkeypatch.setattr(ui_analysis, "build_isin_cross_map", lambda m: {"nse_to_bse": {}})
    monkeypatch.setattr(ui_analysis.DataCache, "CACHE_DIR", str(tmp_path))
    app.period_var = ctk.StringVar(value="1y")
    app.ticker_db, app._fetch_lock, app._fetching = {"DEMO.NS": {"name": "Demo Ltd"}}, threading.Lock(), True
    app.update_all_tabs = lambda: None
    app.autorefresh_switch, app.auto_refresh_job = types.SimpleNamespace(get=lambda: 0), None
    t = threading.Thread(target=app._fetch_thread, args=("DEMO.NS",))
    run_mainloop_until(app, t.start, lambda: not t.is_alive(), timeout=30)
    assert app.current_ticker == "DEMO.NS" and len(app.current_data) == 260 and app.current_news == [{"title": "x"}]
    assert app.current_info["trailingPE"] == 20.0 and not app._fetching
    assert set(spans) >= {"history", "fundamentals", "news"}
    first_end = min(s[1] for n, s in spans.items() if n in ("history", "fundamentals", "news"))
    assert all(spans[n][0] < first_end for n in ("history", "fundamentals", "news")), \
        "history, fundamentals and news used to run one after another"


# ------------------------------------------------------------ 2  BSE-only companies Yahoo lacks
class FallbackHarness(scanner.Top20ScanMixin):
    def __init__(self, db):
        self.ticker_db = db
        self.score_status_var = types.SimpleNamespace(set=lambda v: None)

    def after(self, ms, fn):
        fn()


def test_bse_only_scrips_without_yahoo_history_use_bseindia(monkeypatch):
    asked = []
    hist = make_frame(np.linspace(50, 60, 240))

    def bse_history(code, period):
        asked.append(code)
        return hist if code != "590003" else pd.DataFrame()
    monkeypatch.setattr(scanner, "fetch_bse_history", bse_history)
    monkeypatch.setattr(scanner, "time", types.SimpleNamespace(sleep=lambda s: None, time=time.time))
    db = {"590001.BO": {"mcap": 900.0}, "590002.BO": {"mcap": 120.0}, "590003.BO": {"mcap": 5000.0},
          "590004.BO": {"mcap": 400.0}, "590005.BO": {"mcap": 700.0}, "AAKAAR.NS": {}, "NAMEONLY.BO": {"mcap": 9e5}}
    app = FallbackHarness(db)
    price_map = {"590005.BO": hist, "590004.BO": make_frame([1.0, 2.0])}   # 590004: Yahoo's short stub
    got = app._official_history_fallback(list(db), price_map)
    assert sorted(asked) == ["590001", "590003", "590004"], \
        "missing or stub-length BSE codes above the market-cap floor only - not small caps, not NSE"
    assert asked[0] == "590003", "largest company first"
    assert got == 2 and len(price_map["590001.BO"]) == 240 and len(price_map["590004.BO"]) == 240
    assert "590003.BO" not in price_map and "590002.BO" not in price_map
    monkeypatch.setattr(scanner, "TOP20_BSE_FALLBACK_MAX", 1)
    asked.clear()
    app._official_history_fallback(["590001.BO", "590003.BO"], {})
    assert asked == ["590003"], "bounded: one request per company"


# ------------------------------------------------------------ 4  scans kept across restarts
ROWS = [dict(ticker="AAA", company="Alpha Inc", market="US", price="$10.00", price_num=np.float64(10.0),
             fundamental=70.0, fundamental_adj=60.0, technical=65.0, combined=np.float64(66.0), risk=70.0,
             momentum=60.0, beta=1.2, beta_pct=46.0, coverage=0.8, sector_relative=np.bool_(True),
             data=make_frame([1.0, 2.0]), info={"x": object()}),
        dict(ticker="BBB.NS", company="Beta Ltd", market="NSE", price="Rs20.00", price_num=20.0, fundamental=60.0,
             fundamental_adj=55.0, technical=50.0, combined=58.0, risk=60.0, momentum=55.0, beta=None,
             beta_pct=0.0, coverage=0.7)]


def test_scan_snapshot_round_trip(tmp_path):
    snap = scan_store.make_snapshot(ROWS, market="all", total_scored=5134, buy_pool=47, hidden=95,
                                    inr_per_usd=np.float64(95.96), bench_levels={"US": 6432.1, "IN": None})
    json.dumps(snap)                                       # numpy scalars and frames must not leak in
    assert "data" not in snap["rows"][0] and "info" not in snap["rows"][0] and snap["bench"] == {"US": 6432.1}
    assert scan_store.save_last_scan(snap, str(tmp_path))
    back = scan_store.load_last_scan(str(tmp_path))
    assert back["rows"][0]["ticker"] == "AAA" and back["rows"][0]["sector_relative"] is True
    assert back["rows"][1]["beta"] is None and back["total_scored"] == 5134
    assert scan_store.load_last_scan(str(tmp_path), max_age=-1) is None, "too old -> not offered"
    (tmp_path / scan_store.LAST_SCAN_FILE).write_text("{broken")
    assert scan_store.load_last_scan(str(tmp_path)) is None
    assert scan_store.load_last_scan(str(tmp_path / "nowhere")) is None


def test_history_keeps_one_scan_per_day_and_market(tmp_path):
    d = str(tmp_path)
    day = time.mktime((2026, 10, 1, 11, 0, 0, 0, 0, -1))
    for ts, mkt, combined in ((day, "all", 60.0), (day + 3600, "all", 61.0), (day + 7200, "in", 62.0),
                              (day + 86400, "all", 63.0)):
        rows = [dict(ROWS[1], combined=combined)]
        assert scan_store.append_history(scan_store.make_snapshot(rows, market=mkt, ts=ts), d)
    hist = scan_store.load_history(d)
    assert [(h["market"], h["rows"][0]["combined"]) for h in hist] == [("all", 61.0), ("in", 62.0), ("all", 63.0)], \
        "a second scan of the same market on the same day replaces the first"
    assert not scan_store.append_history(scan_store.make_snapshot([]), d) and scan_store.load_history(d + "x") == []


def test_finished_scan_is_written_to_disk(tmp_path, monkeypatch):
    monkeypatch.setattr(scanner, "CACHE_DIR", str(tmp_path))
    app = types.SimpleNamespace(scored_stocks=ROWS, _top20_scan_market="in", _top20_total_scored=1688,
                                _buy_pool_size=31, _top20_hidden=12, _top20_fund_off=False,
                                _top20_fund_partial=True, _top20_scan_time=time.time())
    bench = {"IN": pd.Series([22000.0, 22557.0]), "US": None}
    scanner.Top20ScanMixin._save_scan_snapshot(app, bench, 95.96)
    snap = scan_store.load_last_scan(str(tmp_path))
    assert snap["market"] == "in" and snap["bench"] == {"IN": 22557.0} and snap["fund_partial"] is True
    assert len(scan_store.load_history(str(tmp_path))) == 1


@gui
def test_top20_tab_restores_the_last_scan_and_says_when_it_ran(bare_app, tmp_path, monkeypatch):
    from test_deepscan_fixes import _top20_app
    monkeypatch.setattr(scan_store.config, "CACHE_DIR", str(tmp_path))
    ts = time.time() - 3 * 3600
    scan_store.save_last_scan(scan_store.make_snapshot(ROWS, market="in", total_scored=1688, buy_pool=31, ts=ts))
    app = bare_app
    _top20_app(app)
    assert [r["ticker"] for r in app.scored_stocks] == ["AAA", "BBB.NS"] and app._top20_scan_time == ts
    info = app.top20_scan_info_var.get()
    assert info.startswith("Last scan: ") and "(3 h ago)" in info and "India only" in info and "1,688 stocks scored" in info
    assert "AAA" in labels_of(app.score_results_frame) and "last saved scan" in app.score_status_var.get()
    # a restored row has no price frame: clicking it loads the stock normally
    asked = []
    monkeypatch.setattr(app, "analyze_ticker", lambda t: asked.append(t))
    app._analyze_ticker_from_score(app.scored_stocks[0])
    assert asked == ["AAA"]
    # restored once per session - a later rebuild (theme change) must not undo a cleared list
    app.scored_stocks = []
    app._build_top20_tab()
    assert app.scored_stocks == [] and app.top20_scan_info_var.get() == ""


# ------------------------------------------------------------ 5  Home movers
def _home_master():
    us = [f"U{i:03d}" for i in range(70)] + ["GOOGL", "GOOG", "BRK-A", "BRK-B"]
    meta = {t: {"exchange": "NYSE", "mcap": 1e9 * (70 - i)} for i, t in enumerate(us[:70])}
    meta.update({"GOOGL": {"mcap": 4.1e12}, "GOOG": {"mcap": 4.0e12}, "BRK-A": {"mcap": 9e11}, "BRK-B": {"mcap": 9.5e11}})
    names = {t: f"Company {t} Inc. Common Stock" for t in us[:70]}
    names.update({"GOOGL": "Alphabet Inc. Class A Common Stock", "GOOG": "Alphabet Inc. Class C Capital Stock",
                  "BRK-A": "Berkshire Hathaway Inc. Class A", "BRK-B": "Berkshire Hathaway Inc. Class B"})
    return {"us": us + ["NOCAP"], "us_meta": meta, "us_names": names,
            "nse_index": ["RELIANCE", "TCS"] + [f"N{i:02d}" for i in range(30)], "nse_index_name": "NIFTY 200"}


def test_home_universe_is_live_and_lists_each_company_once(monkeypatch):
    monkeypatch.setattr(market, "HOME_US_COUNT", 60)
    us, ind, us_label, in_label = home_universe(_home_master())
    assert us[:3] == ["GOOGL", "BRK-B", "U000"], "largest first; one share class per company"
    assert "GOOG" not in us and "BRK-A" not in us and "NOCAP" not in us and len(us) == 60
    assert us_label == "60 largest companies by market cap"
    assert ind[:2] == ["RELIANCE.NS", "TCS.NS"] and in_label == "NIFTY 200 (32 companies)"
    us, ind, us_label, in_label = home_universe({})          # first run / offline
    assert "built-in list" in us_label and "built-in list" in in_label
    assert len({t.split(".")[0] for t in ind}) == len(ind), "no company twice (NSE + BSE)"
    assert not {"SPY", "QQQ", "IWM"} & set(us)


def test_movers_come_from_bulk_quotes_with_a_download_fallback(monkeypatch):
    calls = []

    def quotes(syms, **k):
        calls.append(len(syms))
        return {s: {"currentPrice": 100.0 + i, "regularMarketChangePercent": i - 1.0, "regularMarketChange": 0.5,
                    "regularMarketVolume": 1000 * (i + 1)} for i, s in enumerate(syms)}
    monkeypatch.setattr(market, "fetch_yahoo_quotes_batch", quotes)
    monkeypatch.setattr(MarketScanner, "_scan_download", staticmethod(lambda *a, **k: 1 / 0))
    rows = MarketScanner.scan_market(["AAA", "BBB", "CCC"], "US")
    assert calls == [3] and [r["ticker"] for r in rows] == ["AAA", "BBB", "CCC"]
    assert rows[2] == {"ticker": "CCC", "price": 102.0, "change": 0.5, "change_pct": 1.0, "volume": 3000,
                       "turnover": 306000.0}
    gainers, losers, volume, turnover = MarketScanner.get_movers(rows)
    assert gainers[0]["ticker"] == "CCC" and losers[0]["ticker"] == "AAA" and turnover[0]["ticker"] == "CCC"
    # quote service down -> the history download still fills the tables
    monkeypatch.setattr(market, "fetch_yahoo_quotes_batch", lambda syms, **k: {})
    monkeypatch.setattr(MarketScanner, "_scan_download",
                        staticmethod(lambda tickers, name="", batch_size=12: [{"ticker": "via-download"}]))
    assert MarketScanner.scan_market(["AAA", "BBB", "CCC"], "US") == [{"ticker": "via-download"}]


def test_masters_carry_market_cap_and_index_members(monkeypatch):
    monkeypatch.setattr(exchanges, "_http_get", lambda url, **k: json.dumps({"data": {"rows": [
        {"symbol": "AAPL", "sector": "Technology", "industry": "Computer Manufacturing", "marketCap": "4807000000000.00"},
        {"symbol": "BRK/B", "sector": "", "industry": "", "marketCap": "950000000000"},
        {"symbol": "NOCAP", "sector": "Finance", "industry": "Banks", "marketCap": ""}]}}))
    secs = exchanges.fetch_us_sectors()
    assert secs["AAPL"] == ("Technology", "Computer Manufacturing", 4.807e12) and secs["BRK-B"][2] == 9.5e11
    assert secs["NOCAP"][2] is None
    csv_text = ("Company Name,Industry,Symbol,Series,ISIN Code\n"
                + "".join(f"Company {i},Chemicals,SYM{i},EQ,INE{i:09d}\n" for i in range(25))
                + "Some REIT,Realty,REITX,RR,INE999999999\n")
    monkeypatch.setattr(exchanges, "_nse_download", lambda url: csv_text)
    name, syms = exchanges.fetch_nse_index_members()
    assert name == "NIFTY 200" and len(syms) == 25 and "REITX" not in syms
    monkeypatch.setattr(exchanges, "_nse_download", lambda url: None)
    assert exchanges.fetch_nse_index_members() == ("", [])


# ------------------------------------------------------------ 9  score back-test
def _bt_universe(n_days=520, n_stocks=30, seed=7):
    """Half the stocks trend up all the way, half trend down: a market in
    which the price-based score (trend following) must look predictive."""
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range(end="2026-09-30", periods=n_days)
    bench = pd.Series(1000 * np.exp(np.cumsum(rng.normal(0.0002, 0.006, n_days))), index=idx)
    frames = {}
    for i in range(n_stocks):
        drift = 0.0018 if i % 2 == 0 else -0.0012
        frames[f"S{i:02d}"] = make_frame(100 * np.exp(np.cumsum(rng.normal(drift, 0.012, n_days))), idx)
    return frames, {"US": bench}


def test_backtest_finds_a_built_in_edge_and_is_json_safe():
    frames, benches = _bt_universe()
    seen = []
    res = backtest.run_price_backtest(frames, benches, progress=seen.append)
    json.dumps(res)
    assert set(res["horizons"]) == {21, 63} and res["stocks"] == 30 and res["markets"] == {"US": 30}
    assert len(res["dates"]) >= 6 and res["dates"] == sorted(res["dates"]) and seen and seen[-1] == 1.0
    for h in (21, 63):
        r = res["horizons"][h]
        assert len(r["group_return"]) == 5 and r["group_return"][4] > r["group_return"][0]
        assert r["spread"] > 0 and r["top_beats_bottom"] == 1.0 and r["ic"] > 0.3 and r["spread_t"] > 2
    v = backtest.verdict(res, 21)
    assert "consistent edge" in v and "not a guarantee" in v


def test_backtest_never_looks_ahead(monkeypatch):
    frames, benches = _bt_universe(n_stocks=24)
    seen = []
    real = backtest.price_score

    def spy(frame, bench, is_india):
        seen.append((frame.index[-1], bench.index[-1], len(frame)))
        return real(frame, bench, is_india)
    monkeypatch.setattr(backtest, "price_score", spy)
    res = backtest.run_price_backtest(frames, benches)
    last_bar = max(f.index[-1] for f in frames.values())
    assert seen and all(f_end == b_end for f_end, b_end, _ in seen), "stock and index end on the scoring day"
    assert max(f_end for f_end, _, _ in seen) <= last_bar - pd.Timedelta(days=80), \
        "the newest scoring day leaves room for the 3-month outcome"
    assert all(n <= 252 for _, _, n in seen)
    assert pd.Timestamp(res["dates"][-1]) == max(f_end for f_end, _, _ in seen)


def test_backtest_refuses_thin_data_and_stays_modest():
    frames, benches = _bt_universe(n_days=200)
    assert "error" in backtest.run_price_backtest(frames, benches)
    assert "error" in backtest.run_price_backtest({}, {})
    weak = {"horizons": {21: {"spread": 0.0143, "spread_t": 0.86, "top_beats_bottom": 0.61, "periods": 18, "ic": 0.02}}}
    v = backtest.verdict(weak, 21)
    assert "+1.4 percentage points" in v and "within what chance alone produces" in v and "Not proven" in v
    few = {"horizons": {21: {"spread": 0.05, "spread_t": 3.0, "top_beats_bottom": 1.0, "periods": 3, "ic": 0.5}}}
    assert "Too few periods" in backtest.verdict(few, 21)
    bad = {"horizons": {21: {"spread": -0.03, "spread_t": -2.4, "top_beats_bottom": 0.2, "periods": 12, "ic": -0.1}}}
    assert "wrong way" in backtest.verdict(bad, 21) and backtest.verdict({}, 21) == ""


def test_track_record_compares_saved_picks_with_todays_prices():
    now = time.time()
    old = scan_store.make_snapshot(
        [dict(ticker="AAA", price_num=100.0, combined=70.0), dict(ticker="BBB.NS", price_num=200.0, combined=65.0),
         dict(ticker="500001.BO", price_num=50.0, combined=60.0), dict(ticker="GONE", price_num=10.0, combined=58.0)],
        market="all", bench_levels={"US": 5000.0, "IN": 20000.0}, ts=now - 30 * 86400)
    young = scan_store.make_snapshot([dict(ticker="AAA", price_num=118.0, combined=71.0)], ts=now - 2 * 86400,
                                     bench_levels={"US": 5400.0})
    prices = {"AAA": 120.0, "BBB.NS": 190.0, "500001.BO": 55.0}
    out = backtest.track_record([old, young], prices, {"US": 5500.0, "IN": 21000.0, "BSESN": None}, now=now)
    assert len(out["scans"]) == 1, "a scan under 5 days old is not judged yet"
    s = out["scans"][0]
    assert s["picks"] == 3 and abs(s["avg_return"] - np.mean([0.20, -0.05, 0.10])) < 1e-12
    # each pick against its OWN index: US +10%, India +5% (a BSE pick falls back to the NIFTY level)
    assert abs(s["avg_excess"] - np.mean([0.20 - 0.10, -0.05 - 0.05, 0.10 - 0.05])) < 1e-12
    assert abs(s["pct_up"] - 2 / 3) < 1e-12 and abs(s["days"] - 30) < 0.01
    assert out["summary"]["picks"] == 3 and out["summary"]["scans"] == 1
    assert backtest.track_record([], prices, {}) == {"scans": [], "summary": None}


CANNED = {"ts": time.time(), "replay": {
    "horizons": {"21": {"group_return": [0.0184, 0.012, 0.0196, 0.0168, 0.0326], "group_excess": [0.0148, 0.0084, 0.016, 0.0132, 0.029],
                        "spread": 0.0143, "spread_t": 0.86, "top_beats_bottom": 0.61, "top_beats_index": 0.72, "ic": 0.024, "periods": 18},
                 "63": {"group_return": [0.04, 0.0529, 0.0558, 0.0487, 0.0704], "group_excess": [0.0352, 0.0481, 0.051, 0.0439, -0.01],
                        "spread": 0.0305, "spread_t": 1.18, "top_beats_bottom": 0.5, "top_beats_index": 0.78, "ic": 0.014, "periods": 18}},
    "dates": ["2025-10-24", "2026-07-03"], "stocks": 390, "observations": 3502, "markets": {"US": 198, "IN": 197}, "groups": 5},
    "track": {"saved": 4, "scans": [{"ts": time.time() - 12 * 86400, "market": "in", "days": 12.0, "picks": 20,
                                     "avg_return": 0.031, "avg_excess": -0.004, "pct_up": 0.65, "pct_beat_index": 0.45}],
              "summary": {"scans": 1, "picks": 20, "avg_return": 0.031, "avg_excess": -0.004, "pct_up": 0.65,
                          "pct_beat_index": 0.45}}}


@gui
def test_backtest_panel_opens_renders_and_closes(bare_app, tmp_path, monkeypatch):
    from test_deepscan_fixes import _top20_app
    monkeypatch.setattr(scan_store.config, "CACHE_DIR", str(tmp_path))
    app = bare_app
    _top20_app(app)
    app.open_backtest_panel()
    txt = " || ".join(labels_of(app.bt_panel))
    assert "SCORE BACK-TEST" in txt and "No back-test has been run yet" in txt and "Run back-test (1-2 min)" in txt
    assert not app.top20_results_container.winfo_manager(), "results table hidden while the panel is open"
    assert app.bt_panel._parent_frame.winfo_manager() == "pack"
    app._bt_result = json.loads(json.dumps(CANNED))            # as reloaded from disk (string keys)
    app._render_backtest()
    txt = " || ".join(labels_of(app.bt_panel))
    for s in ("390 stocks (US 198, India 197)", "from 2025-10-24 to 2026-07-03", "Top fifth (highest scores)",
              "+3.26%", "+1.84%", "Next 1 month", "Next 3 months", "within what chance alone produces",
              "20 picks from 1 scans", "India only", "Fundamentals cannot be replayed", "not investment advice"):
        assert s in txt, f"missing: {s}"
    app.close_backtest_panel()
    assert app.top20_results_container.winfo_manager() == "pack"
    assert not app.bt_panel._parent_frame.winfo_manager(), "panel hidden again"


@gui
def test_backtest_run_downloads_replays_and_saves(bare_app, tmp_path, monkeypatch):
    from test_deepscan_fixes import _top20_app
    monkeypatch.setattr(scan_store.config, "CACHE_DIR", str(tmp_path))
    frames, benches = _bt_universe(n_stocks=24)
    tickers = list(frames)
    monkeypatch.setattr(backtest_panel, "home_universe", lambda m: (tickers, [], "", ""))
    monkeypatch.setattr(backtest_panel, "load_symbol_master_cache", lambda: {})
    monkeypatch.setattr(backtest_panel, "fetch_yahoo_quotes_batch", lambda syms, **k: {
        "AAA": {"currentPrice": 12.0}, "^GSPC": {"currentPrice": 6600.0}})
    scan_store.append_history(scan_store.make_snapshot(
        [dict(ticker="AAA", price_num=10.0, combined=66.0)], bench_levels={"US": 6000.0}, ts=time.time() - 9 * 86400))
    app, asked = bare_app, []
    _top20_app(app)

    def download(batch, tries=3, period=None):
        asked.append((len(batch), period))
        if batch[0].startswith("^"):
            return pd.concat({"^GSPC": pd.DataFrame({"Close": benches["US"]}),
                              "^NSEI": pd.DataFrame({"Close": benches["US"] * np.nan})}, axis=1)
        return pd.concat({t: frames[t] for t in batch}, axis=1)
    app._download_with_retry = download
    app.open_backtest_panel()
    run_mainloop_until(app, app._run_backtest, lambda: not app._bt_running and app._bt_result is not None, timeout=120)
    res = app._bt_result
    assert asked[0] == (24, "2y") and "error" not in res["replay"], res["replay"]
    assert res["replay"]["stocks"] == 24 and res["replay"]["markets"] == {"US": 24}
    assert res["track"]["scans"][0]["picks"] == 1 and abs(res["track"]["scans"][0]["avg_return"] - 0.2) < 1e-9
    assert abs(res["track"]["scans"][0]["avg_excess"] - 0.1) < 1e-9
    assert scan_store.load_backtest()["replay"]["stocks"] == 24, "kept on disk - it takes a minute to compute"
    assert re.search(r"Computed \d\d \w+ \d{4}", " || ".join(labels_of(app.bt_panel)))
