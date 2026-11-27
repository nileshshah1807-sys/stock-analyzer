"""Regression tests for the smaller defects fixed in the 2026-10 deep scan."""
import csv
import io
import json
import logging
import threading
import time
import types
import urllib.error
from datetime import date, datetime, time as dt_time

import customtkinter as ctk
import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader

from stock_analyzer import config, logsetup, scanner
from stock_analyzer.analysis.indicators import TechnicalIndicators
from stock_analyzer.sources import news, shareholding, symbols, yahoo
from stock_analyzer.sources.market import MarketClock
from stock_analyzer.ui import home, sidebar, top20
from helpers import labels_of, make_frame, pump, run_mainloop_until

gui = pytest.mark.gui


# ------------------------------------------------------------ indicators
def test_rsi_of_an_unbroken_rally_is_100_not_50():
    up = pd.DataFrame({"Close": np.linspace(100, 160, 40)})
    assert TechnicalIndicators.RSI(up).iloc[-1] == 100.0, "no losses at all used to print a neutral 50"
    flat = pd.DataFrame({"Close": np.full(40, 100.0)})
    assert TechnicalIndicators.RSI(flat).iloc[-1] == 50.0
    down = pd.DataFrame({"Close": np.linspace(160, 100, 40)})
    assert TechnicalIndicators.RSI(down).iloc[-1] < 1.0


# ------------------------------------------------------------ news
def test_news_search_never_uses_a_numeric_bse_code(monkeypatch):
    symbols.register_master({"bse_meta": {"500325": {"sid": "RELIANCE"}}})
    asked, urls = [], []

    class FakeTicker:
        def __init__(self, t):
            asked.append(t)
            self.news = []
    monkeypatch.setattr(news, "yf", types.SimpleNamespace(Ticker=FakeTicker))
    monkeypatch.setattr(news.NewsFetcher, "fetch_url", staticmethod(lambda url, timeout=6: urls.append(url)))
    monkeypatch.setattr(news, "time", types.SimpleNamespace(sleep=lambda s: None))
    news.NewsFetcher.get_news("500325.BO", "Reliance Industries Limited")
    assert asked == ["RELIANCE.BO"], "Yahoo news under Yahoo's symbol"
    assert "q=RELIANCE%20Reliance%20Industries%20stock" in urls[0] and "500325" not in urls[0]
    urls.clear()
    news.NewsFetcher.get_news("590001.BO", "Small X Group Co Ltd")     # code with no known scrip ID
    assert "q=Small%20X%20Group%20stock" in urls[0] and "590001" not in urls[0]
    urls.clear()
    assert news.NewsFetcher.get_news("590001.BO", "") == [] and not urls, "nothing searchable -> no request"


def test_news_duplicates_across_sources_are_dropped(monkeypatch):
    class FakeTicker:
        def __init__(self, t):
            self.news = [{"content": {"title": "Apple beats estimates - again!", "provider": {"displayName": "P"}}}]
    rss = ("<rss><channel><item><title>Apple Beats Estimates, Again - Reuters</title><link>http://a</link></item>"
           "<item><title>Something new - CNBC</title><link>http://b</link></item></channel></rss>")
    monkeypatch.setattr(news, "yf", types.SimpleNamespace(Ticker=FakeTicker))
    monkeypatch.setattr(news.NewsFetcher, "fetch_url",
                        staticmethod(lambda url, timeout=6: rss if "news.google.com" in url else None))
    monkeypatch.setattr(news, "time", types.SimpleNamespace(sleep=lambda s: None))
    titles = [a["title"] for a in news.NewsFetcher.get_news("AAPL", "Apple")]
    assert titles == ["Apple beats estimates - again!", "Something new"], titles


# ------------------------------------------------------------ shareholding (US)
OWNERSHIP = json.dumps({"quoteSummary": {"result": [{
    "majorHoldersBreakdown": {"insidersPercentHeld": {"fmt": "4.01%"}},
    "institutionOwnership": {"ownershipList": []}, "fundOwnership": {"ownershipList": []}}]}}).encode()


def test_us_ownership_uses_the_session_user_agent_and_refreshes_a_stale_crumb(monkeypatch):
    seen, forced = [], []

    class Opener:
        def open(self, req, timeout=20):
            seen.append((req.get_header("User-agent"), req.full_url))
            if "crumb=STALE" in req.full_url:
                raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, io.BytesIO(b""))
            return io.BytesIO(OWNERSHIP)

    def session(force=False):
        forced.append(force)
        return Opener(), "FRESH" if force else "STALE"
    monkeypatch.setattr(shareholding, "_yahoo_quote_session", session)
    monkeypatch.setitem(yahoo._yf_quote_session, "ua", "SESSION-UA/1.0")
    out = shareholding.fetch_shareholding_us("NVDA")
    assert out["insiders_pct"] == "4.01%" and forced == [False, True]
    assert {ua for ua, _ in seen} == {"SESSION-UA/1.0"}, "Yahoo binds its cookies to the UA that got them"
    assert "crumb=FRESH" in seen[-1][1]


def test_13f_network_failure_is_not_cached(monkeypatch):
    calls = []

    def boom(req, timeout=25):
        calls.append(req.full_url)
        raise OSError("network down")
    monkeypatch.setattr(shareholding.urllib.request, "urlopen", boom)
    monkeypatch.setattr(shareholding, "_SH_13F_CACHE", {})
    search = "https://13f.info/search/autocomplete?q=NVDA"   # (the SEC CUSIP fallback is tried too)
    first = shareholding.fetch_us_13f_history("NVDA", ["Vanguard Group Inc"])
    assert first["holders"] == [] and calls.count(search) == 1
    shareholding.fetch_us_13f_history("NVDA", ["Vanguard Group Inc"])
    assert calls.count(search) == 2, "a blip used to cache an empty table for 12 hours"


# ------------------------------------------------------------ market clocks
def test_market_clock_knows_holidays():
    hol = {date(2026, 10, 2), date(2026, 12, 25)}
    opn, cls = dt_time(9, 15), dt_time(15, 30)
    s = MarketClock._status(datetime(2026, 10, 2, 11, 0), opn, cls, hol)        # Friday, Gandhi Jayanti
    assert not s["is_open"] and s["holiday"] and s["event_name"] == "Opens in"
    assert (datetime(2026, 10, 2, 11, 0) + s["delta"]) == datetime(2026, 10, 5, 9, 15), "next open: Monday"
    s = MarketClock._status(datetime(2026, 10, 1, 16, 0), opn, cls, hol)        # Thursday after close
    assert (datetime(2026, 10, 1, 16, 0) + s["delta"]) == datetime(2026, 10, 5, 9, 15), "skips holiday + weekend"
    s = MarketClock._status(datetime(2026, 10, 1, 11, 0), opn, cls, hol)
    assert s["is_open"] and not s["holiday"] and s["event_name"] == "Closes in"
    s = MarketClock._status(datetime(2026, 10, 3, 11, 0), opn, cls, None)       # Saturday, no list loaded
    assert not s["is_open"] and not s["holiday"]


def test_nyse_clock_closed_on_thanksgiving(monkeypatch):
    monkeypatch.setattr(MarketClock, "now_in_tz", staticmethod(lambda tz, off: datetime(2026, 11, 26, 11, 0)))
    monkeypatch.setattr(MarketClock, "_nyse_hol", {"day": None, "dates": ()})
    s = MarketClock.get_nyse_status()
    assert not s["is_open"] and s["holiday"], "the clock used to show LIVE on NYSE holidays"
    assert (datetime(2026, 11, 26, 11, 0) + s["delta"]) == datetime(2026, 11, 27, 9, 30)


# ------------------------------------------------------------ BSE-only deep fundamentals
def test_bse_only_leader_reads_screener_by_scrip_code(monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(scanner, "CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(scanner, "fetch_india_official_info", lambda t, c: {"trailingPE": 12.0})
    monkeypatch.setattr(scanner, "fetch_screener_fundamentals",
                        lambda s: (asked.append(s), {"returnOnEquity": 0.2})[1])
    app = types.SimpleNamespace(_bulk_info={}, _isin_cross={"bse_to_nse": {"500325": "RELIANCE"}},
                                ticker_db={}, _sector_stats=None, _bench_closes_map={}, _info_cache_data={})
    app._info_cache = lambda: app._info_cache_data
    app._fetch_info_with_retry = lambda t, deepen=False: {}
    data = make_frame(np.linspace(100, 120, 260))
    for t in ("590001.BO", "500325.BO"):
        assert scanner.Top20ScanMixin._score_fundamental(app, t, data, 60.0, 60.0, deep=True) is not None
    assert asked == ["590001", "RELIANCE"], "BSE-only -> scrip code; dual-listed -> NSE symbol"


# ------------------------------------------------------------ logging
def test_yfinance_per_ticker_errors_stay_out_of_the_log(tmp_path, monkeypatch):
    root = logging.getLogger()
    saved = (root.handlers[:], root.level, threading.excepthook, logging.getLogger("yfinance").level)
    monkeypatch.setattr(logsetup, "LOG_DIR", str(tmp_path))
    monkeypatch.setattr(logsetup, "LOG_FILE", str(tmp_path / "stock_analyzer.log"))
    monkeypatch.setattr("sys.excepthook", __import__("sys").excepthook)
    import warnings
    try:
        with warnings.catch_warnings():
            logsetup.setup_logging()
            logging.getLogger("yfinance").error("$500112.BO: possibly delisted; no price data found")
            logsetup.log.info("Top-20 prices: 4810/5134 tickers have Yahoo history")
            for h in root.handlers:
                h.flush()
            logging.captureWarnings(False)
        text = (tmp_path / "stock_analyzer.log").read_text(encoding="utf-8")
        assert "possibly delisted" not in text, "92% of the first real log was this line"
        assert "4810/5134 tickers" in text, "the scan's own one-line summary replaces it"
    finally:
        for h in root.handlers[:]:
            if h not in saved[0]:
                root.removeHandler(h)
                h.close()
        root.setLevel(saved[1])
        threading.excepthook = saved[2]
        logging.getLogger("yfinance").setLevel(saved[3])
        if hasattr(root, "_stock_analyzer_configured"):
            del root._stock_analyzer_configured


def test_dead_home_tickers_removed_from_builtin_lists():
    for dead in ("SQ", "SPLK", "NKLA", "FSR", "BITF"):
        assert dead not in config.US_TICKERS
    assert "XYZ" in config.US_TICKERS, "Block trades as XYZ"
    assert not [t for t in config.INDIA_TICKERS if t.startswith("TATAMOTORS")], "demerged in 2025"
    assert "TMPV.NS" in config.INDIA_TICKERS and len(set(config.US_TICKERS)) == len(config.US_TICKERS)


# ------------------------------------------------------------ GUI: status line / search box
@gui
def test_old_toast_timer_does_not_wipe_a_newer_status(bare_app, monkeypatch):
    app, jobs = bare_app, []
    monkeypatch.setattr(app, "after", lambda ms, fn: jobs.append(fn))
    app.toast("AAPL loaded")
    app.status_var.set("Fetching MSFT...")
    jobs[0]()
    assert app.status_var.get() == "Fetching MSFT...", "the toast's reset used to print 'Ready' mid-fetch"
    app.toast("Added MSFT")
    jobs[1]()
    assert app.status_var.get() == "Ready"


@gui
def test_autocomplete_keeps_one_click_handler(bare_app, monkeypatch):
    app = bare_app

    class FakeTop(ctk.CTkFrame):            # no real window: nothing pops up during the test
        def title(self, *a): pass
        def attributes(self, *a): pass
        def geometry(self, *a): pass
    monkeypatch.setattr(sidebar.ctk, "CTkToplevel", FakeTop)
    app.ticker_var = ctk.StringVar(value="REL")
    app.ticker_entry = ctk.CTkEntry(app, textvariable=app.ticker_var)
    app._ac_popup = None
    app.ticker_db = {"RELIANCE.NS": {"name": "Reliance Industries", "region": "IN", "exchange": "NSE"},
                     "RELI": {"name": "Reliance Global", "region": "US"}}
    def handlers():
        return str(app.bind_all("<Button-1>")).count("_ac_check_click")
    for _ in range(6):                      # six keystrokes
        app._show_autocomplete()
    assert app._ac_popup is not None and handlers() == 1, "every keystroke used to add one more"
    app._hide_autocomplete()
    assert app._ac_popup is None and handlers() == 1
    app._show_autocomplete()
    assert handlers() == 1


# ------------------------------------------------------------ AI Summary brief
def _brief(info, news=({"title": "Demo wins order"},)):
    from stock_analyzer import ai, pipeline
    data = make_frame(np.linspace(100, 130, 260))
    sc = pipeline.single_stock_scores("DEMO", info, data, news=list(news))
    return sc, ai.stock_brief("DEMO", info, data, list(news), sc, 1.5)


def _texts(brief, title):
    return [i["text"] for s in brief["sections"] if s["title"] == title for i in s["items"]]


def test_brief_covers_valuation_risks_trend_and_news():
    sc, b = _brief({"trailingPE": 30.0, "priceToBook": 2.0, "pegRatio": 0.8, "sector": "Technology"})
    val = _texts(b, "Valuation & business quality")
    assert any(t.startswith("P/E Ratio: 30.00") for t in val) and any(t.startswith("PEG Ratio: 0.80") for t in val), val
    risks = " ".join(_texts(b, "Risks to know"))
    assert "Beta" in risks and "Volatility 1y" in risks and "Max Drawdown 1y" in risks
    trend = " ".join(_texts(b, "Price trend"))
    assert "Today: +1.50%" in trend and "Last 3 months: +" in trend and "200-day average" in trend
    assert "Demo wins order" in " ".join(_texts(b, "What the news says"))
    assert "not investment advice" in b["headline"] and "BUY" not in str(b) and "SELL" not in str(b)
    for s in b["sections"]:
        assert s["items"] and all(i["tone"] in ("up", "down", "flat") for i in s["items"])


def test_brief_quotes_the_score_tab_numbers_and_survives_missing_data():
    # a bank: sector rules + coverage change the fundamental score a lot
    sc, b = _brief({"trailingPE": 11, "priceToBook": 1.4, "returnOnEquity": 0.16, "debtToEquity": 900,
                    "industry": "Banks - Diversified"})
    assert b["overall"] == round(sc["overall"], 1) and f"{sc['overall']:.0f}/100" in b["headline"]
    sc, b = _brief({}, news=())
    assert _texts(b, "Valuation & business quality") == ["The data source gave no company figures for this stock"]
    assert _texts(b, "What the news says") == ["No recent headlines found"]


def test_ai_summary_uses_the_cloud_ai_only_with_its_key(monkeypatch):
    from stock_analyzer import ai, pipeline
    data = make_frame(np.linspace(100, 130, 260))
    sc = pipeline.single_stock_scores("DEMO", {}, data)
    seen = {}
    monkeypatch.setattr(ai, "llm_complete", lambda s, system, prompt, max_tokens=1024: seen.update(prompt=prompt) or "Plain words.")
    r = ai.ai_summary("DEMO", {}, data, [], sc, 0.0, {"ai_provider": "gemini", "gemini_key": "k"})
    assert r["ai_text"] == "Plain words." and r["engine"] == "gemini" and "SCORE AT A GLANCE" in seen["prompt"]
    r = ai.ai_summary("DEMO", {}, data, [], sc, 0.0, {"ai_provider": "gemini", "gemini_key": ""})
    assert r["ai_text"] is None and r["engine"] == "local"
    monkeypatch.setattr(ai, "llm_complete", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("quota")))
    r = ai.ai_summary("DEMO", {}, data, [], sc, 0.0, {"ai_provider": "openai", "openai_key": "k"})
    assert r["ai_error"] == "OpenAI error: quota" and r["brief"]["sections"], "the built-in brief still shows"


# ------------------------------------------------------------ GUI: Top 20 tab
def _top20_app(app):
    app.tabs = ctk.CTkTabview(app)
    app.tabs.add("Top 20")
    app.settings = {"top20_autorun": True}
    app.ticker_db = {}
    app._build_top20_tab()


ROW = dict(ticker="AAA", company="Alpha, Inc. \"A\"", market="US", price="$10.00", fundamental=70.0,
           fundamental_adj=60.0, technical=65.0, combined=66.0, risk=70.0, momentum=60.0, beta=1.2,
           beta_pct=46.0, coverage=0.8)


@gui
def test_theme_rebuild_keeps_the_scan_results(bare_app):
    app = bare_app
    _top20_app(app)
    assert app.scored_stocks == []
    app.scored_stocks = [dict(ROW)]
    app._build_top20_tab()                      # what a theme change does
    assert app.scored_stocks and app.scored_stocks[0]["ticker"] == "AAA", "a 20-minute scan used to be thrown away"
    assert "AAA" in labels_of(app.score_results_frame)


@gui
def test_opening_top20_reuses_a_recent_scan(bare_app, monkeypatch):
    app, started = bare_app, []
    _top20_app(app)
    monkeypatch.setattr(app, "_run_top20_scan", lambda: started.append(1))
    monkeypatch.setattr(app, "_update_universe_label", lambda: None)
    app.open_top20_scores()
    pump(app, 0.5)
    assert started == [1], "no results yet -> auto-run"
    app.scored_stocks, app._top20_scan_time = [dict(ROW)], time.time() - 600
    app.open_top20_scores()
    pump(app, 0.5)
    assert started == [1] and "Showing the scan finished at" in app.score_status_var.get()
    app._top20_scan_time = time.time() - config.TOP20_RESULT_FRESH - 60
    app.open_top20_scores()
    pump(app, 0.5)
    assert started == [1, 1], "a stale result is refreshed"
    app._top20_running = True
    app.open_top20_scores()
    pump(app, 0.5)
    assert started == [1, 1], "never a second scan on top of a running one"


@gui
def test_top20_csv_export_quotes_commas(bare_app, tmp_path, monkeypatch):
    app = bare_app
    _top20_app(app)
    app.scored_stocks = [dict(ROW)]
    out = tmp_path / "top20.csv"
    monkeypatch.setattr(top20.filedialog, "asksaveasfilename", lambda **k: str(out))
    monkeypatch.setattr(top20.messagebox, "showinfo", lambda *a, **k: None)
    app._export_top20()
    rows = list(csv.reader(io.StringIO(out.read_text(encoding="utf-8-sig"))))
    assert len(rows[0]) == len(rows[1]) == 17, "a comma in the company name used to shift every column"
    assert rows[1][2] == 'Alpha, Inc. "A"' and rows[1][15] == "66.0" and rows[1][16] == "POSITIVE"


# ------------------------------------------------------------ GUI: forecast window, Home refresh
@gui
def test_forecast_uses_the_one_year_window_on_a_short_chart(bare_app):
    app = bare_app
    year = make_frame(np.linspace(100, 130, 252))
    app.current_data, app.current_score_data, app.current_ticker = year.iloc[-21:], year, "DEMO"
    assert len(app._forecast_frame()) == 252, "a 1mo chart used to forecast from 21 bars (or refuse)"
    app.tabs = ctk.CTkTabview(app)
    app.tabs.add("Forecast")
    app.update_forecast_tab()
    txt = " || ".join(labels_of(app.tabs.tab("Forecast")))
    assert "Need at least 30 days" not in txt and "Likely range (68%)" in txt
    app.current_score_data = None
    assert len(app._forecast_frame()) == 21


@gui
def test_home_refresh_runs_one_scan_at_a_time(bare_app, monkeypatch):
    app, runs = bare_app, []
    app.market_status = ctk.CTkLabel(app, text="")
    release = threading.Event()

    def slow_scan(tickers, name="", batch_size=12):
        runs.append(name)
        release.wait(5)
        return []
    monkeypatch.setattr(home.MarketScanner, "scan_market", staticmethod(slow_scan))
    monkeypatch.setattr(home.MarketScanner, "get_indices", staticmethod(lambda: {}))
    monkeypatch.setattr(home, "nse_holidays", lambda fetch=False: None)
    monkeypatch.setattr(app, "render_market_dashboard", lambda *a: None)
    def clicks():
        app.refresh_market_data()
        app.refresh_market_data()
        app.refresh_market_data()
        app.after(300, release.set)
    # the real mainloop: the worker hands its result back through after()
    run_mainloop_until(app, clicks, lambda: release.is_set() and not app._market_scanning, timeout=10)
    assert runs == ["US", "India"], "three clicks on REFRESH = ONE scan (US list, then India list)"
    assert not app._market_scanning
    app.refresh_market_data()
    run_mainloop_until(app, lambda: None, lambda: not app._market_scanning, timeout=10)
    assert len(runs) == 4, "and a new scan can start once the first has finished"


# ------------------------------------------------------------ PDF: long AI answers
def test_pdf_wraps_a_one_paragraph_ai_summary(tmp_path, monkeypatch):
    from stock_analyzer import reports
    from test_reports import ReportHarness, _demo_info, _frame, run_in_worker
    from stock_analyzer import pipeline
    monkeypatch.setattr(pipeline, "CACHE_DIR", str(tmp_path))
    paragraph = ("The news mood is cautiously positive as the company reported orders above expectations. " * 12).strip()
    monkeypatch.setattr(reports.AISummarizer, "summarize", staticmethod(lambda *a, **k: paragraph))
    h = ReportHarness()
    frame = _frame()
    h.current_ticker, h.current_data, h.current_info = "DEMO.NS", frame, _demo_info(frame["Close"].values)
    h.current_news = [{"title": f"Headline number {i} about Demo Industries", "publisher": "X"} for i in range(10)]
    out = tmp_path / "wrapped.pdf"
    run_in_worker(h._generate_colorful_pdf, str(out))
    page = PdfReader(str(out)).pages[4]
    assert float(page.mediabox.width) < 700, "an unwrapped paragraph stretched the page to several widths"
    text = page.extract_text()
    assert "cautiously positive" in text and "RECENT NEWS HEADLINES" in text


@gui
def test_worker_results_after_the_window_closed_are_dropped_quietly(bare_app):
    """Closing the app mid-fetch used to leave 'uncaught exception in thread'
    tracebacks (and at start-up a worker's result could be lost)."""
    app, got, errors = bare_app, [], []

    def worker():
        try:
            got.append(app.after(0, lambda: None))
        except Exception as e:                      # noqa: BLE001 - the test reports it
            errors.append(e)
    app.destroy()
    t = threading.Thread(target=worker)
    t.start()
    t.join(10)
    assert not t.is_alive() and not errors and got == [None]
