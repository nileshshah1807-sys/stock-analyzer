"""Multibagger screen rules (stock_analyzer.analysis.multibagger)."""
from stock_analyzer.analysis import multibagger as mb

GOOD_IN = {"marketCap": 1200e7, "trailingPE": 18, "roce": 0.22, "roce3yAvg": 0.2, "salesGrowth5y": 0.2,
           "profitGrowth5y": 0.25, "debtToEquity": 20, "fcf3y": 90e7, "fcfLatest": 40e7,
           "promoterHolding": 62, "promoterPledged": 0, "assetGrowth3y": 0.12, "ebitdaGrowth3y": 0.2}


def test_quick_pass_bands_and_no_price_floor():
    assert mb.quick_pass({"marketCap": 1000e7, "trailingPE": 12, "currentPrice": 4.0}, "IN"), "no price floor"
    assert not mb.quick_pass({"marketCap": 9000e7, "trailingPE": 12}, "IN")        # too big
    assert not mb.quick_pass({"marketCap": 1000e7, "trailingPE": -3}, "IN")        # loss-maker
    assert not mb.quick_pass({"marketCap": 1000e7, "trailingPE": 40}, "IN")
    assert mb.quick_pass({"marketCap": 500e6, "trailingPE": 28, "currentPrice": 2.1}, "US")
    assert not mb.quick_pass({"marketCap": 5e9, "trailingPE": 15}, "US") and not mb.quick_pass({}, "US")
    assert mb.market_of("ABC.NS") == mb.market_of("500325.BO") == "IN" and mb.market_of("CROX") == "US"


def test_a_clean_small_compounder_passes_every_check():
    r = mb.evaluate(GOOD_IN, "IN")
    assert r["passed"] and r["known"] == r["score"] == 9 and not r["flags"]
    assert abs(r["fcf_yield"] - 40 / 1200) < 1e-9
    assert dict((n, t) for n, t, _ in r["checks"])["Market value"] == "1,200 cr"


def test_each_failure_and_red_flag_blocks_a_pass():
    for key, bad in (("roce", 0.09), ("roce3yAvg", 0.1), ("salesGrowth5y", 0.05), ("profitGrowth5y", 0.1),
                     ("debtToEquity", 80), ("fcf3y", -5e7), ("promoterHolding", 30), ("ebitdaGrowth3y", 0.05)):
        r = mb.evaluate(dict(GOOD_IN, **{key: bad}), "IN")
        assert not r["passed"] and r["score"] == r["known"] - 1, key
    r = mb.evaluate(dict(GOOD_IN, promoterPledged=12.5), "IN")
    assert not r["passed"] and r["flags"] == ["Promoters pledged 12.5% of their shares"]
    r = mb.evaluate(dict(GOOD_IN, fcfLatest=-1e7, fcf3y=-2e7), "IN")
    assert "Burning cash (free cash flow negative)" in r["flags"]


def test_missing_data_is_not_checked_rather_than_failed():
    thin = {k: GOOD_IN[k] for k in ("marketCap", "trailingPE", "roce", "salesGrowth5y", "profitGrowth5y",
                                    "debtToEquity")}
    r = mb.evaluate(thin, "IN")
    assert r["known"] == 6 and r["passed"], "6 known checks, all passed"
    assert dict((n, ok) for n, _, ok in r["checks"])["Free cash flow (3y)"] is None
    r = mb.evaluate({k: thin[k] for k in list(thin)[:5]}, "IN")
    assert not r["passed"], "too little data to list it"


def test_us_rules_use_roe_insiders_and_cap_hypergrowth():
    us = {"marketCap": 800e6, "trailingPE": 22, "returnOnEquity": 0.18, "salesGrowth5y": 0.2,
          "profitGrowth5y": 0.3, "debtToEquity": 60, "fcf3y": 50e6, "fcfLatest": 20e6,
          "heldPercentInsiders": 0.12, "assetGrowth3y": 0.05, "ebitdaGrowth3y": 0.15}
    r = mb.evaluate(us, "US")
    assert r["passed"] and dict((n, t) for n, t, _ in r["checks"])["Insider holding"] == "12.0%"
    assert not mb.evaluate(dict(us, salesGrowth5y=0.7), "US")["passed"], "Lynch: wary of 50%+ growth"


# ------------------------------------------------------------ the tab (GUI, data stubbed)
import pytest
gui = pytest.mark.gui


@gui
def test_screen_runs_two_stages_saves_and_renders(bare_app, tmp_path, monkeypatch):
    import customtkinter as ctk
    from stock_analyzer.ui import multibagger as ui
    from helpers import labels_of, run_mainloop_until
    monkeypatch.setattr(ui, "CACHE_DIR", str(tmp_path))
    quotes = {"GOOD.NS": dict(GOOD_IN, longName="Good Co", currentPrice=4.5),        # a Rs 4.50 share: kept
              "BIG.NS": {"marketCap": 9e11, "trailingPE": 10},                         # stage 1 drops it
              "PLEDGED.NS": dict(GOOD_IN, longName="Pledged Co", currentPrice=50),
              "SMALLUS": {"marketCap": 600e6, "trailingPE": 20, "longName": "Small US", "currentPrice": 3.2},
              "BUSY.NS": {"marketCap": 1000e7, "trailingPE": 15, "longName": "Busy Co"}}   # source refuses it
    deep_calls = []
    monkeypatch.setattr(ui, "fetch_yahoo_quotes_batch", lambda t: quotes)
    monkeypatch.setattr(ui, "fetch_screener_fundamentals", lambda s: deep_calls.append(s) or (
        {} if s == "BUSY" else dict(GOOD_IN, promoterPledged=20) if s == "PLEDGED"
        else dict(GOOD_IN, marketCap=9e11) if s == "SMEHUGE" else dict(GOOD_IN)))
    monkeypatch.setattr(ui, "fetch_yahoo_timeseries_metrics", lambda t: deep_calls.append(t) or {
        "returnOnEquity": 0.2, "salesGrowth5y": 0.15, "profitGrowth5y": 0.2, "debtToEquity": 30,
        "fcf3y": 40e6, "fcfLatest": 15e6, "assetGrowth3y": 0.05, "ebitdaGrowth3y": 0.02})   # misses one
    app = bare_app
    app.tabs = ctk.CTkTabview(app)
    app.tabs.add("Multibagger")
    # no Yahoo figures: an NSE SME stock that fits, one too big on screener.in, and a US stock (no source)
    app._top20_market_tickers = lambda m: list(quotes) + ["SMEGOOD.NS", "SMEHUGE.NS", "NOQUOTEUS"]
    app.analyze_ticker = lambda t: None
    app.toast = lambda *a, **k: None
    app._build_multibagger_tab()
    run_mainloop_until(app, app._run_multibagger, lambda: not app._mb_running and "Done" in app.mb_status_var.get(),
                       timeout=30)
    assert sorted(deep_calls) == ["BUSY", "GOOD", "PLEDGED", "SMALLUS", "SMEGOOD", "SMEHUGE"],         "big company never deep-fetched; Indian stocks Yahoo lacks go to screener.in"
    shown = " ".join(labels_of(app.mb_results_frame))
    assert "GOOD.NS" in shown and "PASS" in shown and "Rs4.50" in shown, "no share-price floor"
    assert "SMALLUS" in shown and "1 miss" in shown and "PLEDGED.NS" not in shown
    assert "SMEGOOD.NS" in shown and "SMEHUGE.NS" not in shown, "screener.in's market value decides the band"
    assert "2 pass, 1 miss one check, from 6 candidates" in app.mb_status_var.get()
    assert "1 could not be read" in app.mb_status_var.get()
    # second run comes from the 3-day cache; a rebuilt tab shows the saved result
    deep_calls.clear()
    run_mainloop_until(app, app._run_multibagger, lambda: not app._mb_running, timeout=30)
    assert deep_calls == ["BUSY"], "only the refused stock is fetched again; the rest come from the cache"
    app._build_multibagger_tab()
    assert "Last screen:" in app.mb_status_var.get() and "GOOD.NS" in " ".join(labels_of(app.mb_results_frame))
