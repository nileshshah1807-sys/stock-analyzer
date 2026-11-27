"""PDF reports + brand/rating/version rules. The generators run in a worker
thread (as the app runs them) on a GUI-free harness. Ported from
samples/e2e_brand_and_reports.py, verify_fixes (13/14, 13b),
verify_improvements (2c/9c) and verify_professional (10a, 14)."""
import pathlib
import re
import threading
import time
import warnings

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pytest
from pypdf import PdfReader

from stock_analyzer import config, pipeline
from stock_analyzer.analysis.scoring import (BetaScore, FundamentalAnalysis, MomentumScore, NewsScore,
                                             OwnershipScore, RiskScore, TechnicalScore, blend_overall)
from stock_analyzer.config import APP_NAME, APP_VERSION, APP_VERSION_NUM
from stock_analyzer.reports import ReportsMixin
from stock_analyzer.theme import Theme
from stock_analyzer.ui.analysis import AnalysisMixin
from stock_analyzer.ui.app import StockAnalyzerApp

PKG = pathlib.Path(config.__file__).parent


class Var:
    def __init__(self, v):
        self._v = v

    def get(self):
        return self._v


class ReportHarness(ReportsMixin):
    """Just the state + helpers the two PDF generators read - no window."""
    _rating_for = StockAnalyzerApp._rating_for
    _single_stock_scores = AnalysisMixin._single_stock_scores
    _load_sector_stats = AnalysisMixin._load_sector_stats
    _freshness_text = AnalysisMixin._freshness_text

    def __init__(self):
        self.period_var = Var("1y")
        self.settings = {"ai_provider": "local"}
        self.current_news = []
        self._sector_stats = None


@pytest.fixture
def harness(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "CACHE_DIR", str(tmp_path))     # no saved sector medians
    return ReportHarness()


def run_in_worker(fn, *args):
    """Run like the app does (background thread); report errors, GUI-thread
    warnings, and any pyplot figure left behind (pyplot = Tk figure managers)."""
    box, before = {}, set(plt.get_fignums())

    def work():
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            try:
                fn(*args)
            except Exception as e:                       # noqa: BLE001 - reported below
                box["err"] = f"{type(e).__name__}: {e}"
            box["gui_warn"] = [str(x.message) for x in w if "main thread" in str(x.message)]
    th = threading.Thread(target=work)
    th.start()
    th.join(120)
    assert not th.is_alive(), "PDF generation hung"
    assert "err" not in box, box["err"]
    assert not box["gui_warn"], box["gui_warn"][:2]
    assert set(plt.get_fignums()) == before, "report used pyplot (GUI) figures in a worker thread"


def pdf_text(path):
    rdr = PdfReader(str(path))
    return rdr, "\n".join((p.extract_text() or "") for p in rdr.pages)


def _frame(n=260, seed=11):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2025-08-15", periods=n, freq="B")
    px = 100 * np.exp(np.cumsum(rng.normal(0.0011, 0.010, n)))
    return pd.DataFrame({"Close": px, "High": px * 1.01, "Low": px * 0.99, "Open": px * 0.998,
                         "Volume": np.full(n, 1_800_000)}, index=idx)


def _demo_info(px):
    return {"longName": "Demo Industries Limited", "sector": "Industrials", "industry": "Machinery",
            "country": "India", "marketCap": 21.37e9, "trailingPE": 14.0, "forwardPE": 12.5, "priceToBook": 2.4,
            "returnOnEquity": 0.21, "debtToEquity": 30.0, "profitMargins": 0.22, "revenueGrowth": 0.16,
            "currentRatio": 1.9, "pegRatio": 0.9, "trailingEps": 9.5, "beta": 0.9,
            "fiftyTwoWeekHigh": 158.6, "fiftyTwoWeekLow": 96.2, "regularMarketPrice": float(px[-1]),
            "regularMarketPreviousClose": float(px[-2])}


# ------------------------------------------------------------ constants
def test_brand_and_blend_constants():
    assert APP_NAME == "DR. NILESH SHAH - STOCK ANALYZER"
    assert APP_VERSION == f"{APP_NAME} v{APP_VERSION_NUM}"
    w = (config.TOP20_W_FUND, config.TOP20_W_TECH, config.TOP20_W_MOM, config.TOP20_W_RISK, config.TOP20_W_BETA,
         config.TOP20_W_NEWS, config.TOP20_W_OWN)
    assert abs(sum(w) - 1.0) < 1e-9 and w == (0.30, 0.20, 0.10, 0.10, 0.10, 0.10, 0.10), "user's Nov 2026 weights"
    assert not hasattr(config, "SCORE_W_MOM"), "single-stock Score/PDF use the SAME blend as the Top 20"


# ------------------------------------------------------------ single-stock PDF
def test_single_stock_pdf_brand_blend_and_disclaimer(harness, tmp_path):
    frame = _frame()
    harness.current_ticker, harness.current_data = "DEMO.NS", frame
    harness.current_info = _demo_info(frame["Close"].values)
    harness.current_news = [{"title": "Demo wins a large rural order", "publisher": "ET"},
                            {"title": "Margins improve for the third straight quarter", "publisher": "MC"}]
    out = tmp_path / "brand_single.pdf"
    run_in_worker(harness._generate_colorful_pdf, str(out))
    assert out.stat().st_size > 20000
    rdr, full = pdf_text(out)
    assert len(rdr.pages) == 6
    for i, page in enumerate(rdr.pages, 1):
        assert "DR. NILESH SHAH" in (page.extract_text() or ""), f"brand missing on page {i}"
    assert f"{APP_NAME} (v{APP_VERSION_NUM}) is a technical analysis" in full
    info = harness.current_info
    f = FundamentalAnalysis.get_score(info)
    n, o = NewsScore.get_score(harness.current_news), OwnershipScore.get_score(info, True)
    expected = blend_overall(f[2] * f[4], TechnicalScore.get_score(frame)[2], MomentumScore.get_score(frame)[2],
                             RiskScore.get_score(frame, is_india=True)[2], BetaScore.get_score(0.9)[2],
                             n[0] if n else None, o[0] if o else None)
    m = re.search(r"Overall Score:\s*([\d.]+)%", full)
    assert m and abs(float(m.group(1)) - expected) < 0.1, "cover overall must be the 30/20/10/10/10/10/10 blend"
    assert "not a recommendation to buy, sell or hold" in " ".join(full.split()).lower()


def test_single_stock_pdf_survives_bad_provider_values(harness, tmp_path):
    frame = _frame(seed=3)
    harness.current_ticker, harness.current_data = "TEST", frame
    harness.current_info = {"trailingPE": "Infinity", "longName": "Test Co", "beta": 0.9,
                            "fiftyTwoWeekHigh": 200.123, "returnOnEquity": 0.21}
    harness.current_news = [{"title": "Test shares rise on record profit", "publisher": "X"}]
    out = tmp_path / "single.pdf"
    run_in_worker(harness._generate_colorful_pdf, str(out))
    assert out.stat().st_size > 20000


def test_single_stock_pdf_matches_score_tab_with_benchmark(harness, tmp_path):
    rng = np.random.default_rng(21)
    idx = pd.bdate_range(end="2026-09-25", periods=252, tz="America/New_York")
    br = rng.normal(0.0004, 0.01, 252)
    bench = pd.Series(5000 * np.exp(np.cumsum(br)), index=idx.tz_localize(None))
    px = 100 * np.exp(np.cumsum(1.3 * br + rng.normal(0.0008, 0.008, 252)))
    data = pd.DataFrame({"Open": px * 0.999, "High": px * 1.01, "Low": px * 0.99, "Close": px, "Volume": 2e6}, index=idx)
    harness.current_ticker, harness.current_data = "DEMO", data
    harness.current_info = {"trailingPE": 24.0, "priceToBook": 5.0, "returnOnEquity": 0.28, "debtToEquity": 45,
                            "profitMargins": 0.22, "revenueGrowth": 0.14, "currentRatio": 1.6, "pegRatio": 1.4,
                            "trailingEps": 6.1, "beta": 0.4, "sector": "Technology",
                            "industry": "Software - Application", "longName": "Demo Software Inc",
                            "regularMarketPrice": float(px[-1])}
    harness.current_score_data, harness.current_bench = data, bench
    harness._sector_stats = {"US|technology": {"pe": 32.0, "n_pe": 40, "pb": 7.0, "n_pb": 40}}
    harness.current_meta = {"mode": "live", "fetched_at": time.time(), "price_src": "Yahoo Finance",
                            "fund_src": "yahoo quoteSummary", "last_bar": data.index[-1]}
    harness.current_news = [{"title": "Demo beats estimates", "publisher": "X"}]
    out = tmp_path / "imp.pdf"
    run_in_worker(harness._generate_colorful_pdf, str(out))
    _, txt = pdf_text(out)
    sc = harness._single_stock_scores()
    m = re.search(r"Overall Score:\s*([\d.]+)%", txt)
    assert m and abs(float(m.group(1)) - sc["overall"]) < 0.06
    assert "BETA SCORE" in txt and "Data: LIVE" in txt and "0.10 x Beta" in txt


# ------------------------------------------------------------ Top-20 PDF
def _top20_rows(n=20):
    rows = []
    for i in range(n):
        fund, tech, mom, risk, beta = 92.0 - i, 80.0 - i, 75.0 - i, 90.0 - (i % 5), 1.2 + i * 0.03
        beta_pct = max(0.0, min(100.0, (beta - 0.5) / 1.5 * 100.0))
        rows.append({"ticker": f"DEM{i:02d}.NS", "company": f"Demo Co {i}", "market": "NSE", "price": f"Rs{100 + i}.00",
                     "fundamental": fund, "fundamental_adj": fund * 0.98, "technical": tech, "momentum": mom,
                     "risk": risk, "coverage": 0.98, "beta": beta, "beta_pct": beta_pct,
                     "combined": fund * 0.5 + tech * 0.2 + mom * 0.1 + risk * 0.1 + beta_pct * 0.1})
    return rows


def test_top20_pdf_brand_formula_and_columns(harness, tmp_path):
    harness.scored_stocks = _top20_rows()
    harness._top20_total_scored, harness._buy_pool_size = 9412, 47
    harness._top20_fund_off = harness._top20_fund_partial = False
    out = tmp_path / "brand_top20.pdf"
    run_in_worker(harness._generate_top20_pdf, str(out), "ALL")
    rdr, full = pdf_text(out)
    assert len(rdr.pages) == 4
    for i, page in enumerate(rdr.pages, 1):
        assert "DR. NILESH SHAH" in (page.extract_text() or ""), f"brand missing on page {i}"
    assert "0.10 x Beta" in full and "Mom." in full and "Risk" in full and "Beta" in full and "out of 30" in full
    assert f"{APP_NAME} (v{APP_VERSION_NUM})" in full


def test_top20_pdf_small_list(harness, tmp_path):
    harness.scored_stocks = [dict(ticker=t, company=f"{t} Co", market="US", price="$10.00", fundamental=70,
                                  fundamental_adj=60, technical=65, combined=66 - i, risk=70, momentum=60,
                                  beta=1.2, beta_pct=46, coverage=0.8) for i, t in enumerate(("AAA", "BBB", "CCC"))]
    harness._top20_total_scored = 100
    out = tmp_path / "top20.pdf"
    run_in_worker(harness._generate_top20_pdf, str(out), "ALL")
    assert out.stat().st_size > 20000


# ------------------------------------------------------------ rating scale + wording
def test_one_neutral_rating_scale():
    rf = lambda c, ui=False: StockAnalyzerApp._rating_for(None, c, ui)
    assert [rf(x)[0] for x in (75, 70, 60, 55, 45, 40, 20)] == \
        ["STRONG", "STRONG", "POSITIVE", "POSITIVE", "NEUTRAL", "NEUTRAL", "WEAK"]
    assert rf(75)[1] == "#00cc00" and rf(20)[1] == "#ff3333", "PDFs keep the fixed print palette"
    assert rf(75, True)[1] == Theme.GREEN and rf(45, True)[1] == Theme.YELLOW and rf(20, True)[1] == Theme.RED


def _sources(*parts):
    for p in sorted(PKG.rglob("*.py")):
        rel = p.relative_to(PKG).as_posix()
        if not parts or rel.startswith(parts):
            yield rel, p.read_text(encoding="utf-8")


def test_no_buy_sell_calls_in_user_facing_text():
    for rel, src in _sources("ui/", "reports.py", "scanner.py"):
        assert not re.findall(r'"(STRONG BUY|BUY|SELL|HOLD)"', src), rel
    for rel, src in _sources():
        for phrase in ("Suggests BUY", "AVOID", "is the #1 pick"):
            assert phrase not in src, f"{phrase!r} in {rel}"


def test_one_version_constant_and_no_dev_notes_in_ui():
    for rel, src in _sources():
        if rel in ("__init__.py", "config.py"):          # package docstring = dev history
            continue
        hard = [ln for ln in src.splitlines() if not ln.strip().startswith("#")
                and ("3.5.1" in ln or APP_VERSION_NUM in ln)]
        assert not hard, f"{rel}: {hard[:2]}"
    for rel, src in _sources("ui/", "reports.py", "scanner.py"):
        for dev in ("markdown-link corruption", "plt.close() memory leak", "What's new in", '"AI Settings"'):
            assert dev not in src, f"{dev!r} in {rel}"
