"""Window-level behaviour: tab rendering, thread/busy guards, Score tab vs
Top 20, freshness labels, Forecast/Technical tabs, chart compare, theme
switch, and a WCAG contrast audit of the whole app in every theme.
Ported from verify_fixes / verify_improvements / verify_professional (GUI
parts), theme_audit.py, and samples/e2e_ui_fixes.py (static checks).

GUI tests are marked `gui` (skip them with: pytest -m "not gui")."""
import json
import pathlib
import threading
import time
import types

import customtkinter as ctk
import numpy as np
import pandas as pd
import pytest

from stock_analyzer import config
from stock_analyzer.analysis.scoring import MomentumScore, TechnicalScore
from stock_analyzer.sources.market import MarketScanner
from stock_analyzer.sources.news import NewsFetcher
from stock_analyzer.storage import SettingsManager
from stock_analyzer.theme import Theme
from stock_analyzer.ui import charts, home, sidebar, ticker_db, top20
from stock_analyzer.ui.app import StockAnalyzerApp
from conftest import close_tk_app
from test_improvements import CANNED
from helpers import labels_of, make_frame, pump, run_mainloop_until

gui = pytest.mark.gui
PKG = pathlib.Path(config.__file__).parent


@pytest.fixture(autouse=True)
def restore_theme():
    name = Theme.NAME
    yield
    Theme.apply(name)


def _price_frame(n=260):
    idx = pd.date_range(end="2026-09-25", periods=n, freq="B")
    c = np.linspace(100, 130, n) + np.sin(np.arange(n)) * 2
    return pd.DataFrame({"Open": c - 0.5, "High": c + 1, "Low": c - 1, "Close": c, "Volume": 1_000_000.0}, index=idx)


IN_BO = {"kind": "IN", "market_cap": 1e12, "company": "BEL", "days": 120, "source": "test",
         "announcements": [{"date": "2026-09-20 10:00", "headline": "BEL bags order Rs 500 crore",
                            "amount_cr": 500.0, "amount_txt": "Rs 500 crore", "pdf": ""}],
         "stated_sum_cr": 500.0, "count_with_amount": 1}


# ------------------------------------------------------------ Business Orders / Shareholding / Home
@gui
@pytest.mark.parametrize("fig", [None, {"order_book_cr": 72258.0, "as_of": "1st July 2026", "phrase": "order book ...",
                                        "source": "x", "source_url": "http://x"}])
def test_business_orders_india_renders_fully(bare_app, fig):
    app = bare_app
    app.bo_results = ctk.CTkScrollableFrame(app)
    app.bo_status_var = ctk.StringVar()
    app._render_business_orders("BEL.NS", dict(IN_BO, order_book_fig=fig))
    txt = labels_of(app.bo_results)
    assert any("Order / contract-win filings" in t for t in txt), "announcement list never rendered"
    if fig:
        assert any("ORDER BOOK vs MARKET CAP" in t for t in txt)
    assert not any("US federal contract awards" in t for t in txt), "US-only section shown for India"


@gui
def test_business_orders_us_shows_federal_awards(bare_app):
    app = bare_app
    app.bo_results = ctk.CTkScrollableFrame(app)
    app.bo_status_var = ctk.StringVar()
    app._render_business_orders("LMT", {"kind": "US", "market_cap": 1e11, "company": "LMT", "days": 120,
                                        "backlog": [], "source": "SEC", "awards": []})
    assert any("US federal contract awards" in t for t in labels_of(app.bo_results))


@gui
def test_shareholding_india_qoq_sign(bare_app):
    app = bare_app
    app.sh_results = ctk.CTkScrollableFrame(app)
    app.sh_status_var = ctk.StringVar()
    app._render_shareholding_india("X.NS", {"quarters": ["Dec 2025", "Mar 2026", "Jun 2026", "Sep 2026"],
                                            "rows": {"promoters": [50.0, 50.25, 50.10, 50.60],
                                                     "fii": [None, 18.0, 18.5, 18.2]},
                                            "holders": [1000, 1100, 1050, 1200], "symbol": "X"})
    txt = labels_of(app.sh_results)
    assert "+0.25" in txt and not any(t.startswith("++") for t in txt)


US_OW = {"insiders_pct": "4.01%", "institutions_pct": "71.50%", "insiders_1y": "-0.92%",
         "institutions": [{"name": "Blackrock Inc.", "pct": "8.06%", "change": "0.85%", "date": "2026-06-30"},
                          {"name": "Price (T.Rowe) Associates Inc", "pct": "1.53%", "change": "-0.07%"}],
         "funds": [{"name": "Vanguard TSM", "pct": "3.03%", "change": "-0.44%"},
                   {"name": "QQQ", "pct": "0.76%"}, {"name": "New Fund", "pct": "0.10%"}]}


@gui
def test_shareholding_us_one_year_columns(bare_app):
    app = bare_app
    app.sh_results = ctk.CTkScrollableFrame(app)
    app.sh_status_var = ctk.StringVar()
    app._render_shareholding_us("NVDA", US_OW)
    txt = labels_of(app.sh_results)
    assert "1Y chg" in txt and "loading..." in txt and "1Y: -0.92%" in txt, "first paint: Yahoo data, 1Y pending"
    for w in app.sh_results.winfo_children():
        w.destroy()
    q = {"2026-06-30": {"shares": 1100.0}, "2026-03-31": {"shares": 1050.0}, "2025-06-30": {"shares": 1000.0}}
    app._render_shareholding_us("NVDA", dict(US_OW, h13f={"cusip": "67066G104", "periods": list(q), "holders": [
        {"name": "Blackrock Inc.", "cik": 2012383, "quarters": q, "latest": "2026-06-30"}]}, hfund={
        "Vanguard TSM": {"shares": 980.0, "date": "2026-06-30", "prior_shares": 1000.0, "prior_date": "2025-06-30"},
        "QQQ": {"shares": 120.0, "date": "2026-06-30", "prior_shares": 100.0, "prior_date": "2025-12-31"},
        "New Fund": {"shares": 5.0, "date": "2026-06-30", "prior_shares": None, "prior_date": "2025-06-30"}}))
    txt = labels_of(app.sh_results)
    assert "+10.0%" in txt and "1Y: +10.0%" in txt, "institution 1Y = latest quarter vs same quarter last year"
    assert "n/a" in txt, "unmatched holder (T. Rowe) has no 1Y"
    assert "-2.0%" in txt and "+20.0% (6M)" in txt and "new" in txt
    assert "1Y: -2.0%" in txt, "fund combined 1Y counts only full-year funds"
    assert any("13F quarterly position history" in t for t in txt), "4-quarter table shown without a button"


@gui
def test_home_movers_bse_prices_in_rupees(bare_app):
    fr = ctk.CTkFrame(bare_app)
    bare_app.render_market_column(fr, [{"ticker": "RELIANCE.BO", "price": 1300.0, "change": 5, "change_pct": 0.4,
                                        "volume": 10, "turnover": 13000}])
    assert "Rs 1300.00" in labels_of(fr)


# ------------------------------------------------------------ AI Summary tab
@gui
def test_ai_summary_tab_shows_the_brief_and_openai_without_key_stays_local(bare_app, tmp_path, monkeypatch):
    from stock_analyzer import pipeline
    monkeypatch.setattr(pipeline, "CACHE_DIR", str(tmp_path))
    app = bare_app
    app.tabs = ctk.CTkTabview(app)
    app.tabs.add("AI Summary")
    app.settings = {"ai_provider": "openai", "openai_key": "", "gemini_key": "fake-key"}
    app.current_data, app.current_info, app.current_ticker = make_frame(np.linspace(100, 130, 260)), {}, "AAPL"
    app.current_news = [{"title": "Apple beats estimates, raises guidance", "publisher": "Reuters"}]
    app.current_ai_summary = None
    shown_now = lambda: " ".join(labels_of(app.tabs.tab("AI Summary")))
    run_mainloop_until(app, app.update_ai_summary, lambda: "Score at a glance" in shown_now())
    res = app.current_ai_summary
    assert res and res["engine"] == "local" and res["ai_text"] is None, "OpenAI chosen without its key must stay local"
    shown = shown_now()
    assert "Score at a glance" in shown and "Price trend" in shown and "What the news says" in shown
    assert res["brief"]["headline"] in shown and "Apple beats estimates" in shown


# ------------------------------------------------------------ busy guards
@gui
def test_top20_second_run_refused_while_running(bare_app):
    app = bare_app
    app.score_market_var = ctk.StringVar(value="all")
    app.score_results_frame = ctk.CTkScrollableFrame(app)
    app.score_progress = ctk.CTkProgressBar(app)
    app.score_status_var = ctk.StringVar()
    app.ticker_db = {}
    started = []

    def fake_scan(tickers):
        started.append(1)
        time.sleep(0.8)
    app._top20_scan_thread = fake_scan
    app._run_top20_scan()
    app._run_top20_scan()
    pump(app, 0.3)
    assert len(started) == 1, "two scans ran at once"
    t0 = time.time()
    while getattr(app, "_top20_running", False) and time.time() - t0 < 5:
        pump(app, 0.1)
    assert not getattr(app, "_top20_running", False), "running flag never reset"
    app._run_top20_scan()
    pump(app, 0.3)
    assert len(started) == 2, "could not start a new scan after the first finished"
    t0 = time.time()
    while getattr(app, "_top20_running", False) and time.time() - t0 < 5:
        pump(app, 0.1)


@gui
def test_top20_click_repaints_news_and_ai(bare_app, monkeypatch):
    app, calls = bare_app, []
    app.current_ticker, app.current_info = "AAPL", {}
    app.update_news = lambda: calls.append("news")
    app.update_ai_summary = lambda: calls.append("ai")
    monkeypatch.setattr(NewsFetcher, "get_news", staticmethod(lambda t, c="", max_articles=25: [{"title": "x"}]))
    app._fetch_news_for_ticker("AAPL")
    t0 = time.time()
    while ("ai" not in calls) and time.time() - t0 < 5:
        pump(app, 0.1)
    assert app.current_news == [{"title": "x"}] and "news" in calls and "ai" in calls


@gui
def test_fetch_data_claims_busy_flag_first(bare_app):
    app, runs = bare_app, []
    app.ticker_var = ctk.StringVar(value="AAPL")
    app._fetching, app._fetch_lock, app.ticker_db = False, threading.Lock(), {}
    app._fetch_thread = lambda t: (runs.append(t), time.sleep(0.5))
    app.fetch_data()
    app.fetch_data()
    pump(app, 0.8)
    assert len(runs) == 1, f"{len(runs)} fetch threads started"


@gui
def test_autorefresh_rearms(bare_app):
    app = bare_app
    app.auto_refresh_job = None
    app.autorefresh_switch = types.SimpleNamespace(get=lambda: 1)
    app._rearm_autorefresh()
    assert app.auto_refresh_job
    app.after_cancel(app.auto_refresh_job)
    app.autorefresh_switch = types.SimpleNamespace(get=lambda: 0)
    app._rearm_autorefresh()
    assert app.auto_refresh_job is None


# ------------------------------------------------------------ analysed-stock tabs
@pytest.fixture
def tab_app(bare_app, tmp_path, monkeypatch):
    from stock_analyzer import pipeline
    monkeypatch.setattr(pipeline, "CACHE_DIR", str(tmp_path))
    app = bare_app
    app.tabs = ctk.CTkTabview(app)
    for t in ("Overview", "Score", "Technical", "Forecast", "Fundamental", "Charts"):
        app.tabs.add(t)
    app.period_var = ctk.StringVar(value="1y")
    app.settings = {"ai_provider": "local"}
    app.ticker_db, app.current_news = {}, []
    rng = np.random.default_rng(21)
    idx = pd.bdate_range(end="2026-09-25", periods=252, tz="America/New_York")
    br = rng.normal(0.0004, 0.01, 252)
    app.t_bench = pd.Series(5000 * np.exp(np.cumsum(br)), index=idx.tz_localize(None))
    app.t_px = 100 * np.exp(np.cumsum(1.3 * br + rng.normal(0.0008, 0.008, 252)))
    app.t_data = make_frame(app.t_px, idx)
    app.t_info = {"trailingPE": 24.0, "priceToBook": 5.0, "returnOnEquity": 0.28, "debtToEquity": 45,
                  "profitMargins": 0.22, "revenueGrowth": 0.14, "currentRatio": 1.6, "pegRatio": 1.4,
                  "trailingEps": 6.1, "beta": 0.4, "sector": "Technology", "industry": "Software - Application",
                  "longName": "Demo Software Inc", "regularMarketPrice": float(app.t_px[-1])}
    app.current_ticker, app.current_info, app.current_data = "DEMO", dict(app.t_info), app.t_data
    app.current_score_data, app.current_bench = app.t_data, app.t_bench
    app._sector_stats = {"US|technology": {"pe": 32.0, "n_pe": 40, "pb": 7.0, "n_pb": 40}}
    return app


@gui
def test_score_tab_equals_top20_row(tab_app):
    app = tab_app
    sc = app._single_stock_scores()
    app._bench_closes_map = {"US": app.t_bench}
    app._bulk_info, app._info_cache_data = {"DEMO": dict(app.t_info)}, {}
    t = TechnicalScore.get_score(app.t_data, app.t_bench)[2]
    m = MomentumScore.get_score(app.t_data, app.t_bench)[2]
    row = app._score_fundamental("DEMO", app.t_data, t, m, deep=False)
    assert row is not None
    assert abs(row["combined"] - sc["overall"]) < 1e-9, "one stock must get one score on every screen"
    assert sc["beta_src"] == "1y daily vs index" and abs(sc["beta"] - row["beta"]) < 1e-12
    assert sc["sector_relative"] and row["sector_relative"] and sc["family"] == "technology"


@gui
def test_score_tab_context_lines(tab_app):
    app = tab_app
    app.current_meta = {"mode": "live", "fetched_at": time.time() - 120, "price_src": "Yahoo Finance",
                        "price_asof": time.time() - 300, "fund_src": "yahoo quoteSummary",
                        "last_bar": app.t_data.index[-1]}
    app.update_scorecard()
    txt = " || ".join(labels_of(app.tabs.tab("Score")))
    for s in ("Beta Score", "same formula as the Daily Top 20", "benchmark: S&P 500",
              "sector rules: Technology (P/E & P/B vs sector median)", "LIVE  |  Price: Yahoo Finance"):
        assert s in txt, f"missing: {s}"


@gui
def test_freshness_labels(tab_app):
    app = tab_app
    app.current_meta = {"mode": "offline", "cached_at": time.time() - 3 * 86400, "last_bar": app.t_data.index[-1]}
    t, c = app._freshness_text()
    assert t.startswith("OFFLINE DATA - cached") and "3 days ago" in t and c == Theme.YELLOW
    app.current_meta = {"mode": "scan", "fetched_at": time.time() - 7200, "price_src": "nseindia.com",
                        "price_asof": "26-Sep-2026 16:00:00", "fund_src": "screener.in",
                        "last_bar": app.t_data.index[-1]}
    t, _ = app._freshness_text()
    assert "Top 20 scan" in t and "as of 26-Sep-2026 16:00:00" in t and "2 h ago" in t
    app.update_overview()
    assert any("Top 20 scan" in s for s in labels_of(app.tabs.tab("Overview")))


@gui
def test_technical_tab_close_only_stock(tab_app):
    app, c = tab_app, tab_app.t_px
    app.current_data = pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1e5},
                                    index=app.t_data.index)
    app.update_technical()
    txt = " || ".join(labels_of(app.tabs.tab("Technical")))
    assert "needs intraday high/low" in txt and "CLOSING PRICES ONLY" in txt


@gui
def test_forecast_tab_ranges_and_calendar(tab_app):
    tab_app.update_forecast_tab()
    txt = " || ".join(labels_of(tab_app.tabs.tab("Forecast")))
    for s in ("Likely range (68%)", "Wide range (95%)", "Assumed drift", "NYSE holiday calendar", "not a prediction"):
        assert s in txt, f"missing: {s}"


@gui
def test_chart_compare_does_not_block(tab_app, monkeypatch):
    app, figs = tab_app, []
    real = charts.FigureCanvasTkAgg
    monkeypatch.setattr(charts, "FigureCanvasTkAgg",
                        lambda fig, master=None: (figs.append(fig), real(fig, master=master))[1])

    downloaded = []

    def slow(t, period="1y", cross=None):
        time.sleep(3.0)
        downloaded.append(time.time())
        return app.t_data.assign(Close=app.t_data["Close"] * 1.1)
    monkeypatch.setattr(charts, "fetch_price_history", slow)
    app.compare_var = ctk.StringVar(value="MSFT")
    for v in ("show_sma20", "show_sma50", "show_sma200", "show_bollinger", "show_ema"):
        setattr(app, v, ctk.BooleanVar(value=False))
    app.chart_type = ctk.StringVar(value="Line")
    app._compare_cache, app._compare_loading = {}, set()
    app.update_charts()
    drawn = time.time()
    labels0 = [ln.get_label() for ln in figs[-1].axes[0].get_lines()]
    run_mainloop_until(app, lambda: None, lambda: len(figs) >= 2, timeout=20)
    # (judged against the download itself, not a stopwatch: a busy laptop
    # takes anywhere from 0.3 s to 1.5 s to draw a chart)
    assert downloaded and drawn < downloaded[0], "the first draw waited for the compare download"
    assert "MSFT" not in labels0 and len(figs) >= 2
    assert "MSFT" in [ln.get_label() for ln in figs[-1].axes[0].get_lines()]


# ------------------------------------------------------------ theme switch
@gui
def test_dark_mode_switch_swaps_whole_palettes(bare_app):
    app = bare_app
    app._refresh_theme = lambda: None
    app.settings = {"theme": "Midnight"}
    Theme.apply("Midnight")
    app.theme_switch = types.SimpleNamespace(get=lambda: 0)
    app.toggle_theme()
    assert Theme.NAME == "Light Pro" and ctk.get_appearance_mode() == "Light"
    assert app.settings["last_dark_theme"] == "Midnight"
    app.theme_switch = types.SimpleNamespace(get=lambda: 1)
    app.toggle_theme()
    assert Theme.NAME == "Midnight" and ctk.get_appearance_mode() == "Dark"
    seg = ctk.ThemeManager.theme["CTkSegmentedButton"]
    assert seg["selected_color"][0] == Theme.TAB_SEL and seg["text_color"][0] == Theme.TEXT


# ------------------------------------------------------------ contrast audit (whole app, every theme)
def _rgb(app, c):
    if isinstance(c, (list, tuple)):
        c = c[0] if ctk.get_appearance_mode() == "Light" else c[1]
    if c in (None, "", "transparent"):
        return None
    r, g, b = app.winfo_rgb(c)
    return (r / 65535, g / 65535, b / 65535)


def _contrast(a, b):
    def lum(c):
        f = lambda v: v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
        return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2])
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _bg_of(app, w):
    x = w
    while x is not None:
        try:
            c = _rgb(app, x.cget("fg_color"))
            if c is not None:
                return c
        except Exception:
            try:
                c = _rgb(app, x.cget("bg"))
                if c is not None and not isinstance(x, (ctk.CTkLabel, ctk.CTkButton)):
                    return c
            except Exception:
                pass
        x = x.master
    return _rgb(app, app.cget("fg_color"))


def _audit(app, root, where, out):
    for w in root.winfo_children():
        try:
            visible = w.winfo_ismapped()
        except Exception:
            visible = False
        if visible and isinstance(w, (ctk.CTkLabel, ctk.CTkButton, ctk.CTkCheckBox, ctk.CTkRadioButton, ctk.CTkSwitch)):
            txt = str(w.cget("text") or "").strip()
            if txt:
                try:
                    tc = _rgb(app, w.cget("text_color"))
                    if isinstance(w, ctk.CTkButton):
                        bc = _rgb(app, w.cget("fg_color")) or _bg_of(app, w.master)
                    else:
                        bc = (_rgb(app, w.cget("fg_color")) if isinstance(w, ctk.CTkLabel) else None) \
                            or _bg_of(app, w.master)
                    out.append((_contrast(tc, bc), where, type(w).__name__, txt[:48]))
                except Exception:
                    pass
        _audit(app, w, where, out)


def _fill(app, data, info):
    app.current_ticker, app.current_data, app.current_info = "DEMO", data, dict(info)
    app.current_score_data, app.current_bench = data, None
    app.current_news = [{"title": "Demo Software beats estimates, raises guidance", "publisher": "Reuters",
                         "link": "http://x", "source": "Yahoo"},
                        {"title": "Analyst downgraded to sell on valuation", "publisher": "MarketWatch",
                         "link": "", "source": "Google News"}]
    app.current_meta = {"mode": "live", "fetched_at": time.time(), "price_src": "Yahoo Finance", "fund_src": "Yahoo",
                        "last_bar": data.index[-1]}
    app.update_all_tabs()
    app.bo_var.set("DEMO")
    app._render_business_orders("BEL.NS", dict(IN_BO, company="Bharat Electronics", source="bseindia.com",
                                               order_book_fig={"order_book_cr": 72258.0, "as_of": "1st July 2026",
                                                               "phrase": "order book ...", "source": "x",
                                                               "source_url": "http://x"}))
    app._render_shareholding_india("X.NS", {"quarters": ["Dec 2025", "Mar 2026", "Jun 2026", "Sep 2026"],
                                            "rows": {"promoters": [50.0, 50.25, 50.1, 50.6],
                                                     "fii": [18.0, 18.2, 18.5, 18.2], "dii": [12.0, 12.4, 12.1, 12.9]},
                                            "holders": [1000, 1100, 1050, 1200], "symbol": "X"})
    app.scored_stocks = [dict(ticker=f"T{i}", company=f"Company {i}", market="US" if i % 2 else "NSE",
                              price="$10.00", fundamental=80 - i, fundamental_adj=75 - i, technical=70,
                              combined=74 - i * 2, risk=65, momentum=60, beta=1.2, beta_pct=46, coverage=0.9)
                         for i in range(12)]
    app._display_top20_results()


TAB_NAMES = ["Home", "Overview", "Charts", "Fundamental", "Technical", "Score", "News", "AI Summary",
             "Forecast", "Top 20", "Multibagger", "Shareholding", "Business Orders"]
THEMES = ["Neon Pro", "Light Pro", "Dark Pro", "Dark Blue", "Midnight", "High Contrast"]


@gui
def test_every_theme_keeps_text_readable(monkeypatch):
    """Launch the REAL window (fetchers stubbed), fill every tab, and measure
    the contrast of every visible text against what is actually behind it."""
    from stock_analyzer.sources.exchanges import load_symbol_master_cache
    monkeypatch.setattr(MarketScanner, "scan_market", staticmethod(lambda tickers, name="", batch_size=12: [
        {"ticker": t, "price": 100 + i, "change": (-1) ** i * 1.5, "change_pct": (-1) ** i * (i % 7 + 0.5),
         "volume": 1e6 * (i + 1), "turnover": 1e8 * (i + 1)} for i, t in enumerate(tickers[:12])]))
    monkeypatch.setattr(MarketScanner, "get_indices", staticmethod(lambda: {}))
    monkeypatch.setattr(home, "fetch_index_quotes", lambda: {
        "S&P 500": {"symbol": "^GSPC", "price": 6500.0, "change": 12.0, "change_pct": 0.2},
        "Nifty 50": {"symbol": "^NSEI", "price": 25000.0, "change": -40.0, "change_pct": -0.16}})
    monkeypatch.setattr(ticker_db, "refresh_symbol_master", lambda force=False: (False, load_symbol_master_cache()))
    monkeypatch.setattr(sidebar, "fetch_watchlist_quotes", lambda tickers, cross=None: {})
    monkeypatch.setattr(top20, "fetch_live_price_snapshot", lambda t, cross=None: {})
    monkeypatch.setattr(SettingsManager, "save", staticmethod(lambda data: None))

    rng = np.random.default_rng(4)
    idx = pd.bdate_range(end="2026-09-25", periods=252, tz="America/New_York")
    px = 100 * np.exp(np.cumsum(rng.normal(0.0008, 0.012, 252)))
    data = pd.DataFrame({"Open": px * 0.998, "High": px * 1.01, "Low": px * 0.99, "Close": px,
                         "Volume": rng.integers(1_000_000, 3_000_000, 252).astype(float)}, index=idx)
    info = {"longName": "Demo Software Inc", "sector": "Technology", "industry": "Software - Application",
            "country": "United States", "trailingPE": 24.0, "priceToBook": 5.0, "returnOnEquity": 0.28,
            "debtToEquity": 45, "profitMargins": 0.22, "revenueGrowth": 0.14, "currentRatio": 1.6,
            "pegRatio": 1.4, "trailingEps": 6.1, "beta": 1.1, "marketCap": 1.2e11, "dividendYield": 0.012,
            "longBusinessSummary": "Demo Software builds planning tools for mid-size companies.",
            "regularMarketPrice": float(px[-1]), "fiftyTwoWeekHigh": float(px.max()),
            "fiftyTwoWeekLow": float(px.min())}
    report, errors = {}, []
    app = StockAnalyzerApp()
    app.geometry("1500x920+-3200+-3200")          # off-screen: widgets map, nothing pops up

    def run():
        try:
            for theme in THEMES:
                Theme.apply(theme)
                app.settings["theme"] = theme
                app._refresh_theme()
                _fill(app, data, info)
                rows = []
                app.update()
                _audit(app, app.sidebar, "Sidebar", rows)
                for t in TAB_NAMES:
                    app.tabs.set(t)
                    app.update()
                    _audit(app, app.tabs.tab(t), t, rows)
                    if t == "Top 20":           # the back-test panel lives inside this tab
                        app._bt_result = json.loads(json.dumps(CANNED))
                        app.open_backtest_panel()
                        app.update()
                        _audit(app, app.tabs.tab(t), "Back-test", rows)
                        app.close_backtest_panel()
                        app.update()
                report[theme] = (len(rows), sorted(r for r in rows if r[0] < 3.0))
        except Exception as e:                           # noqa: BLE001 - reported below
            errors.append(f"{type(e).__name__}: {e}")
        finally:
            app.quit()
    app.after(1500, run)
    app.mainloop()
    close_tk_app(app)
    assert not errors, errors
    assert set(report) == set(THEMES)
    for theme, (checked, bad) in report.items():
        assert checked > 150, f"{theme}: only {checked} text widgets found - tabs not filled?"
        assert not bad, f"{theme}: {len(bad)} texts below 3:1, e.g. " + \
            "; ".join(f"{r[0]:.2f} {r[1]}/{r[2]}: {r[3]}" for r in bad[:5])


# ------------------------------------------------------------ static checks (no window)
def _package_source():
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(PKG.rglob("*.py")))


def test_autocomplete_has_one_trigger():
    src = _package_source()
    assert 'ticker_entry.bind("<KeyRelease>", self._show_autocomplete)' in src
    for banned in ("_start_autocomplete", "_ac_trace", "trace_add"):
        assert banned not in src, f"{banned}: the leaky trace trigger is back"
    i = src.index("def _show_autocomplete")
    assert "self._hide_autocomplete()" in src[i:i + 700], "show must destroy any open popup first"
    assert "self._ac_popup = ctk.CTkToplevel(self)" in src and src.count("CTkToplevel(self)") <= 3
    i = src.index("def _select_ticker")
    assert "self.ticker_var.set(ticker)" in src[i:i + 420] and "trace" not in src[i:i + 420]


def test_watchlist_delete_wired():
    src = _package_source()
    i = src.index("def wl_remove(self, t):")
    body = src[i:i + 320]
    assert 'self.wl_data["watchlist"].remove(t)' in body and "WatchlistManager.save" in body
    assert "self.refresh_watchlist()" in body
    assert "command=lambda tt=t: self.wl_remove(tt)" in src
    assert 'text="- Remove"' in src and "command=self.wl_remove_current" in src
    i = src.index("def wl_remove_current")
    assert "wl_remove(t)" in src[i:i + 500]


def test_trending_tab_fully_removed():
    src = _package_source()
    tab_line = [ln for ln in src.splitlines() if '"Home", "Overview"' in ln][0]
    assert '"Trending"' not in tab_line
    for gone in ("TrendingScanner", "fetch_yahoo_trending", "fetch_stocktwits_trending", "update_trending_tab",
                 "_refresh_trending", "_trending_fetch_thread", "_render_trending", "_render_trending_row",
                 "trending_status", "trending_scroll"):
        assert gone not in src, gone


# ------------------------------------------------------------ F5 shortcut
@gui
def test_f5_in_the_ticker_box_analyses_but_not_in_other_boxes(bare_app):
    app = bare_app
    app.ticker_entry = ctk.CTkEntry(app)
    other = ctk.CTkEntry(app)
    calls = []
    app.fetch_data = lambda: calls.append(1)
    app.focus_get = lambda: app.ticker_entry._entry   # Tk focuses the INNER entry of a CTkEntry
    assert app._on_f5() == "break" and calls == [1], "F5 typed in the ticker box used to do nothing"
    app.focus_get = lambda: other._entry               # e.g. the Compare box: F5 must not analyse
    app._on_f5()
    assert calls == [1]


@gui
def test_analyze_closes_the_floating_suggestion_list(bare_app):
    app = bare_app
    app._fetching = False
    app._ac_popup = ctk.CTkToplevel(app)
    app._ac_matches, app._ac_sel, app._ac_btns = ["AAPL"], -1, []
    app.ticker_var = ctk.StringVar(value="AAPL")
    app._fetch_lock, app.ticker_db = threading.Lock(), {}
    app._fetch_thread = lambda t: None             # no network: only the start of fetch_data matters
    app.toast = lambda *a, **k: None
    app.fetch_data()
    assert app._ac_popup is None, "the always-on-top suggestion list stayed open after F5 / ANALYZE"
