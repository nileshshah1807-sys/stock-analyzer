"""Data sources: live price cards, NSE/BSE quote parsing, US deep fundamentals,
index chips, BSE price-history chain, Indian info merge, search ranking.
Ported from samples/e2e_overview_price.py, e2e_us_deep_fundamentals.py,
e2e_improvements.py (A) and e2e_bse_single_stock.py. Patches target the module
that LOOKS UP a name (e.g. prices.fetch_bse_history, not india.fetch_bse_history)."""
import json
import time
import types
import urllib.error
import urllib.request
from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from stock_analyzer import config, utils
from stock_analyzer.analysis.scoring import FundamentalAnalysis
from stock_analyzer.sources import india, prices, yahoo


class FakeTime:
    sleep = staticmethod(lambda s: None)
    time = staticmethod(time.time)


class Resp:
    def __init__(self, body):
        self.body = body if isinstance(body, bytes) else body.encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, *a):
        return self.body


# ------------------------------------------------------------ overview price cards
LAOPALA = pd.DataFrame({"Close": [240.0, 242.5, 245.1, np.nan], "High": [243.0, 245.0, 248.0, np.nan],
                        "Low": [238.0, 240.1, 242.0, np.nan], "Volume": [150000, 160000, 170000, np.nan]},
                       index=pd.to_datetime(["2026-08-11", "2026-08-12", "2026-08-13", "2026-08-14"]))


def test_trailing_nan_row_never_renders_nan():
    r = utils.build_overview_price_cards(LAOPALA, {}, "Rs")
    assert r["price"] == "Rs245.10" and r["dayHigh"] == "Rs248.00" and r["dayLow"] == "Rs242.00"
    assert r["change"].startswith("+2.60") and "+1.07%" in r["change"]
    assert "nan" not in json.dumps(r).lower()
    nan_only = pd.DataFrame({k: [np.nan, np.nan] for k in ("Close", "High", "Low", "Volume")})
    r0 = utils.build_overview_price_cards(nan_only, {}, "Rs")
    assert all(v == "N/A" or k == "change_val" for k, v in r0.items())


def test_live_quote_beats_history_frame():
    live = {"regularMarketPrice": 245.30, "regularMarketChange": 0.20, "regularMarketChangePercent": 0.0816,
            "regularMarketDayHigh": 249.35, "regularMarketDayLow": 241.05}
    r = utils.build_overview_price_cards(LAOPALA, live, "Rs")
    assert (r["price"], r["dayHigh"], r["dayLow"]) == ("Rs245.30", "Rs249.35", "Rs241.05")
    assert utils.build_overview_price_cards(LAOPALA, {"currentPrice": 231.44}, "$")["price"] == "$231.44"


# ------------------------------------------------------------ official Indian quotes
NSE_JSON = json.dumps({
    "info": {"companyName": "La Opala RG Limited"},
    "metadata": {"pdSymbolPe": 33.35, "industry": "Furnishings, Fixtures & Appliances",
                 "lastUpdateTime": "26-Sep-2026 16:00:00"},
    "securityInfo": {"series": "EQ", "faceValue": 2.0},
    "priceInfo": {"lastPrice": 245.30, "change": 0.20, "pChange": 0.0816, "previousClose": 245.10,
                  "open": 246.00, "intraDayHighLow": {"min": 241.05, "max": 249.35},
                  "weekHighLow": {"min": 162.10, "max": 266.40}}})
BSE_JSON = json.dumps({"CurrRate": {"LTP": "1308.00", "Chg": "-8.45", "PcChg": "-0.64"},
                       "Header": {"PrevClose": "1316.45", "Open": "1317.00", "High": "1317.00",
                                  "Low": "1302.10", "Ason": "14 Aug 26 | 16:00"}})


@pytest.fixture
def official_quotes(monkeypatch):
    class Opener:
        def open(self, req, timeout=10):
            return Resp(NSE_JSON)
    monkeypatch.setattr(india, "_nse_quote_opener", lambda force=False: Opener())
    monkeypatch.setattr(india, "time", FakeTime)
    monkeypatch.setitem(india._nse_session, "opener", Opener())
    monkeypatch.setattr(india, "_http_get", lambda *a, **k: BSE_JSON)
    monkeypatch.setattr(prices, "fetch_yahoo_quotes_batch", lambda syms, **k: {})


def test_nse_price_info_parsed(official_quotes):
    got = india.fetch_nse_fundamentals("LAOPALA")
    assert got["regularMarketPrice"] == 245.30 and got["regularMarketDayHigh"] == 249.35
    assert got["regularMarketDayLow"] == 241.05 and got["regularMarketPreviousClose"] == 245.10
    assert got["fiftyTwoWeekHigh"] == 266.40 and got["fiftyTwoWeekLow"] == 162.10
    assert got["trailingPE"] == 33.35 and got["longName"] == "La Opala RG Limited"
    assert got["quoteAsOf"] == "26-Sep-2026 16:00:00"


def test_bse_scrip_header_parsed(official_quotes):
    bq = india.fetch_bse_quote_data("500325")
    assert (bq["regularMarketPrice"], bq["regularMarketChange"]) == (1308.00, -8.45)
    assert (bq["regularMarketDayHigh"], bq["regularMarketDayLow"]) == (1317.00, 1302.10)
    assert bq["regularMarketPreviousClose"] == 1316.45


def test_snapshot_precedence_and_quote_time(official_quotes):
    snap = prices.fetch_live_price_snapshot("LAOPALA.NS", {})
    assert snap["quoteSource"] == "nseindia.com" and snap["regularMarketPrice"] == 245.30
    assert snap["quoteAsOf"] == "26-Sep-2026 16:00:00", "exchange quote time feeds the freshness labels"
    snap2 = prices.fetch_live_price_snapshot("526947.BO", {"bse_to_nse": {"526947": "LAOPALA"}})
    assert snap2["quoteSource"] == "bseindia.com" and snap2["regularMarketPrice"] == 1308.0


# ------------------------------------------------------------ US deep fundamentals
V10 = {"quoteSummary": {"result": [{
    "financialData": {"returnOnEquity": {"raw": 1.4875}, "profitMargins": {"raw": 0.2762},
                      "revenueGrowth": {"raw": 0.164}, "debtToEquity": {"raw": 78.445},
                      "currentRatio": {"raw": 1.003}, "operatingMargins": {"raw": 0.31},
                      "earningsGrowth": {"raw": 0.27}},
    "defaultKeyStatistics": {"pegRatio": {"raw": 1.9}, "trailingEps": {"raw": 7.29}, "beta": {"raw": 1.2}},
    "summaryDetail": {"trailingPE": {"raw": 31.2}, "dividendYield": {"raw": 0.0041}, "marketCap": {"raw": 3.2e12}},
    "price": {"longName": "Apple Inc.", "shortName": "Apple", "regularMarketPrice": {"raw": 227.5}},
    "assetProfile": {"sector": "Technology", "industry": "Consumer Electronics"}}], "error": None}}


class V10Opener:
    def __init__(self, fail_first=False):
        self.urls, self.fail_first = [], fail_first

    def open(self, req, timeout=None):
        if self.fail_first:
            self.fail_first = False
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)
        self.urls.append(req.full_url)
        return Resp(json.dumps(V10))


def test_quote_summary_via_own_session(monkeypatch):
    op = V10Opener()
    monkeypatch.setattr(yahoo, "_yahoo_quote_session", lambda force=False: (op, "TESTCRUMB"))
    monkeypatch.setattr(yahoo, "_yf_quote_session", {"opener": op, "crumb": "TESTCRUMB", "ts": time.time(), "ua": "UA"})
    v = yahoo.fetch_yahoo_quote_summary("AAPL")
    assert any("modules=" in u and "crumb=TESTCRUMB" in u and "/AAPL?" in u for u in op.urls)
    assert (v["returnOnEquity"], v["profitMargins"], v["debtToEquity"]) == (1.4875, 0.2762, 78.445)
    assert (v["pegRatio"], v["trailingEps"], v["trailingPE"]) == (1.9, 7.29, 31.2)
    assert v["sector"] == "Technology" and v["currentPrice"] == 227.5 and v["marketCap"] == 3.2e12


def test_401_forces_fresh_session(monkeypatch):
    op, forced = V10Opener(fail_first=True), []

    def session(force=False):
        forced.append(force)
        return op, "FRESHCRUMB" if force else "STALECRUMB"
    monkeypatch.setattr(yahoo, "_yahoo_quote_session", session)
    monkeypatch.setattr(yahoo, "_yf_quote_session", {"opener": op, "crumb": "STALECRUMB", "ts": time.time(), "ua": "UA"})
    assert yahoo.fetch_yahoo_quote_summary("AAPL")["returnOnEquity"] == 1.4875
    assert True in forced and any("crumb=FRESHCRUMB" in u for u in op.urls)


def test_crumb_handshake_browser_first_and_failure_cooldown(monkeypatch):
    """The nightly job's cloud IP is refused urllib's TLS handshake: Chrome's
    goes first. A failed handshake (~15 s) is not repeated on every call."""
    tries = []

    class Dead:
        addheaders = []

        def __init__(self, kind):
            self.kind = kind

        def open(self, req, timeout=None):
            tries.append(self.kind)
            raise urllib.error.URLError("refused")
    monkeypatch.setattr(yahoo, "_yf_quote_session", {"opener": None, "crumb": None, "ts": 0.0, "ua": None})
    monkeypatch.setattr(yahoo.browser_http, "available", lambda: True)
    monkeypatch.setattr(yahoo.browser_http, "BrowserOpener", lambda: Dead("browser"))
    monkeypatch.setattr(yahoo.urllib.request, "build_opener", lambda *a: Dead("urllib"))
    monkeypatch.setattr(yahoo.time, "sleep", lambda s: None)
    assert yahoo._yahoo_quote_session() == (None, None)
    assert tries[0] == "browser" and "urllib" in tries
    assert tries.count("browser") == 3 * tries.count("urllib"), "Chrome TLS on 3 of the 4 tries"
    n = len(tries)
    assert yahoo._yahoo_quote_session() == (None, None) and len(tries) == n, "retried inside the cooldown"
    yahoo._yahoo_quote_session(force=True)
    assert len(tries) > n, "force must bypass the cooldown"


def test_deep_layer_lifts_coverage_from_33_percent(monkeypatch):
    op = V10Opener()
    monkeypatch.setattr(yahoo, "_yahoo_quote_session", lambda force=False: (op, "C"))
    monkeypatch.setattr(yahoo, "_yf_quote_session", {"opener": op, "crumb": "C", "ts": time.time(), "ua": "UA"})
    seed = {"trailingPE": 21.0, "forwardPE": 19.0, "trailingEps": 3.4, "marketCap": 5e9,
            "priceToBook": 2.5, "dividendYield": 0.01}
    assert abs(FundamentalAnalysis.get_score(seed)[4] - 30 / 90) < 1e-9
    merged = dict(seed)
    for k, v in yahoo.fetch_yahoo_quote_summary("AAPL").items():
        merged.setdefault(k, v)
    assert FundamentalAnalysis.get_score(merged)[4] >= 8 / 9 - 1e-9


TS = {"timeseries": {"result": [
    {"meta": {"type": ["trailingNetIncome"]}, "trailingNetIncome": [
        {"asOfDate": "2024-09-28", "reportedValue": {"raw": 9.4e10}},
        {"asOfDate": "2025-09-27", "reportedValue": {"raw": 1.0e11}}]},
    {"meta": {"type": ["trailingTotalRevenue"]}, "trailingTotalRevenue": [
        {"asOfDate": "2025-09-27", "reportedValue": {"raw": 4.1e11}}]},
    {"meta": {"type": ["annualTotalRevenue"]}, "annualTotalRevenue": [
        {"asOfDate": "2023-09-30", "reportedValue": {"raw": 3.8e11}},
        {"asOfDate": "2024-09-28", "reportedValue": {"raw": 3.9e11}},
        {"asOfDate": "2025-09-27", "reportedValue": {"raw": 4.05e11}}]},
    {"meta": {"type": ["annualNetIncome"]}, "annualNetIncome": [
        {"asOfDate": "2024-09-28", "reportedValue": {"raw": 9.0e10}},
        {"asOfDate": "2025-09-27", "reportedValue": {"raw": 9.9e10}}]},
    {"meta": {"type": ["quarterlyStockholdersEquity"]}, "quarterlyStockholdersEquity": [
        {"asOfDate": "2025-06-28", "reportedValue": {"raw": 7.0e10}}]},
    {"meta": {"type": ["quarterlyTotalDebt"]}, "quarterlyTotalDebt": [
        {"asOfDate": "2025-06-28", "reportedValue": {"raw": 9.0e10}}]},
    {"meta": {"type": ["annualCurrentAssets"]}, "annualCurrentAssets": [
        {"asOfDate": "2025-09-27", "reportedValue": {"raw": 1.4e11}}]},
    {"meta": {"type": ["annualCurrentLiabilities"]}, "annualCurrentLiabilities": [
        {"asOfDate": "2025-09-27", "reportedValue": {"raw": 1.3e11}}]}], "error": None}}


def test_unauthenticated_timeseries_computes_big_four(monkeypatch):
    urls = []
    monkeypatch.setattr(yahoo, "_yahoo_quote_session", lambda force=False: (None, None))
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None, **k: (urls.append(req.full_url), Resp(json.dumps(TS)))[1])
    d = yahoo.fetch_us_deep_fundamentals("AAPL")
    assert urls and "timeseries/AAPL" in urls[0] and "period1=" in urls[0]
    assert abs(d["returnOnEquity"] - 1.0e11 / 7.0e10) < 1e-9 and abs(d["profitMargins"] - 1.0e11 / 4.1e11) < 1e-9
    assert abs(d["revenueGrowth"] - (4.05e11 / 3.9e11 - 1)) < 1e-9 and abs(d["earningsGrowth"] - (9.9e10 / 9.0e10 - 1)) < 1e-9
    assert abs(d["debtToEquity"] - 9.0e10 / 7.0e10 * 100) < 1e-6 and abs(d["currentRatio"] - 1.4e11 / 1.3e11) < 1e-9


def test_negative_equity_gives_no_roe_or_debt_ratio(monkeypatch):
    neg = json.loads(json.dumps(TS))
    for entry in neg["timeseries"]["result"]:
        if "quarterlyStockholdersEquity" in entry:
            entry["quarterlyStockholdersEquity"][0]["reportedValue"]["raw"] = -7.0e9
    monkeypatch.setattr(yahoo, "_yahoo_quote_session", lambda force=False: (None, None))
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=None, **k: Resp(json.dumps(neg)))
    d = yahoo.fetch_us_deep_fundamentals("SBUX")
    assert "debtToEquity" not in d and "returnOnEquity" not in d, "D/E -1286% used to score 'Undervalued'"
    assert "profitMargins" in d and "currentRatio" in d


def test_all_yahoo_sources_down_returns_empty(monkeypatch):
    monkeypatch.setattr(yahoo, "_yahoo_quote_session", lambda force=False: (None, None))
    def dead(req, timeout=None, **k):
        raise urllib.error.URLError("connection refused")
    monkeypatch.setattr(urllib.request, "urlopen", dead)
    assert yahoo.fetch_us_deep_fundamentals("ZZZZ") == {}


def test_scorer_keys_survive_the_disk_cache_filter():
    need = {"returnOnEquity", "profitMargins", "revenueGrowth", "debtToEquity", "currentRatio", "pegRatio",
            "trailingEps", "priceToBook", "dividendYield", "trailingPE", "forwardPE", "marketCap", "sector",
            "industry", "longName", "shortName"}
    assert not need - set(config._INFO_CACHE_KEYS)


# ------------------------------------------------------------ index chips
BULK = {"^NSEI": {"currentPrice": 26480.15, "regularMarketChange": 205.40, "regularMarketChangePercent": 0.7817},
        "^BSESN": {"currentPrice": 86610.50, "regularMarketChange": -120.05, "regularMarketChangePercent": -0.1385},
        "^GSPC": {"currentPrice": 6432.10, "regularMarketChange": 41.20, "regularMarketChangePercent": 0.6445},
        "^DJI": {"currentPrice": 44910.30, "regularMarketChange": -85.10, "regularMarketChangePercent": -0.1891},
        "^IXIC": {"currentPrice": 21620.75, "regularMarketChange": 152.30, "regularMarketChangePercent": 0.7093},
        "^RUT": {"currentPrice": 2285.40, "regularMarketChange": 9.15, "regularMarketChangePercent": 0.4019},
        "^VIX": {"currentPrice": 14.85, "regularMarketChange": -0.42, "regularMarketChangePercent": -2.7508}}


def test_index_chips_from_one_bulk_request(monkeypatch):
    calls = []
    monkeypatch.setattr(yahoo, "fetch_yahoo_quotes_batch",
                        lambda syms, **k: (calls.append(list(syms)), {s: dict(BULK[s]) for s in syms if s in BULK})[1])

    class NoYF:
        class Ticker:
            def __init__(self, s):
                raise AssertionError("yfinance fallback fired although the bulk call had data")
    monkeypatch.setattr(yahoo, "yf", NoYF)
    q = yahoo.fetch_index_quotes()
    assert q["Nifty 50"]["price"] == 26480.15 and abs(q["Nifty 50"]["change_pct"] - 0.7817) < 1e-6
    assert q["Sensex"]["change_pct"] < 0 and len(calls) == 1
    assert set(q["Nifty 50"]) == {"symbol", "price", "change", "change_pct"}


def test_index_chips_fall_back_per_index(monkeypatch):
    class FakeYF:
        class Ticker:
            def __init__(self, s):
                self.s = s

            def history(self, period="5d"):
                if self.s == "^VIX":
                    raise Exception("down")
                return pd.DataFrame({"Close": [100.0, 102.0]})
    monkeypatch.setattr(yahoo, "fetch_yahoo_quotes_batch", lambda *a, **k: {})
    monkeypatch.setattr(yahoo, "yf", FakeYF)
    monkeypatch.setattr(utils, "time", FakeTime)
    q = yahoo.fetch_index_quotes()
    assert q["S&P 500"]["price"] == 102.0 and abs(q["S&P 500"]["change_pct"] - 2.0) < 1e-9
    assert "VIX" not in q


# ------------------------------------------------------------ BSE history + price chain
GRAPH = json.dumps({"Data": json.dumps([
    {"dttm": "Wed Aug 19 2026 00:00:00", "vale1": "1290.35", "vole": "812344"},
    {"dttm": "Thu Aug 20 2026 00:00:00", "vale1": "1298.90", "vole": "640210"},
    {"dttm": "Fri Aug 21 2026 00:00:00", "vale1": "1315.55", "vole": "701003"},
    {"dttm": "Fri Aug 21 2026 15:59:00", "vale1": "1314.00", "vole": "22"},
    {"dttm": "bad row", "vale1": "x", "vole": "0"}]), "Scripname": "RELIANCE"})


def test_bse_graph_payload_to_daily_frame(monkeypatch):
    urls = []
    monkeypatch.setattr(india, "_http_get", lambda url, **k: (urls.append(url), GRAPH)[1])
    df = india.fetch_bse_history("500325", "1y")
    assert "flag=12M" in urls[-1] and "scripcode=500325" in urls[-1]
    assert list(df.columns) == ["Open", "High", "Low", "Close", "Volume"] and len(df) == 3
    assert df["Close"].iloc[-1] == 1314.00 and df["Volume"].iloc[0] == 812344.0 and df.index.is_monotonic_increasing
    india.fetch_bse_history("500325", "1mo")
    assert "flag=1M" in urls[-1]
    monkeypatch.setattr(india, "_bse_graph_get", lambda url: None)
    assert india.fetch_bse_history("500325", "1y").empty


def test_price_history_fallback_chain(monkeypatch):
    calls = []
    good = pd.DataFrame({"Open": [1.0], "High": [1.0], "Low": [1.0], "Close": [1314.0], "Volume": [123.0]},
                        index=pd.DatetimeIndex([datetime(2026, 8, 21)]))

    class ShallowYF:
        class Ticker:
            def __init__(self, t):
                self.t = t

            def history(self, period="1y"):
                calls.append(("yf", self.t))
                return pd.DataFrame()
    monkeypatch.setattr(prices, "yf", ShallowYF)
    monkeypatch.setattr(prices, "fetch_yahoo_chart_history", lambda t, p: calls.append(("v8", t)) or pd.DataFrame())
    monkeypatch.setattr(prices, "fetch_nse_history", lambda s, p: calls.append(("nse", s)) or pd.DataFrame())
    monkeypatch.setattr(prices, "fetch_bse_history", lambda c, p: calls.append(("bse", c)) or good)
    assert prices.fetch_price_history("500325.BO", "1y", {}) is good
    assert [c[0] for c in calls] == ["yf", "v8", "bse"] and calls[-1][1] == "500325"
    calls.clear()
    assert prices.fetch_price_history("SOMESYM.NS", "6mo", {"nse_to_bse": {"SOMESYM": "526111"}}) is good
    assert [c[0] for c in calls] == ["yf", "v8", "nse", "bse"], "official NSE history before the BSE graph"
    assert calls[-2] == ("nse", "SOMESYM") and calls[-1] == ("bse", "526111")
    calls.clear()
    monkeypatch.setattr(prices, "yf", type("Y", (), {"Ticker": staticmethod(
        lambda t: type("T", (), {"history": lambda self, period="1y": good})())}))
    assert prices.fetch_price_history("AAPL", "1y", {}) is good and not calls


def test_indian_info_merge_official_first(monkeypatch):
    scr_called = []
    official = {"trailingPE": 18.2, "peNSE": 18.2, "priceToBook": 5.1, "regularMarketPrice": 1315.55}
    screener = {"returnOnEquity": 0.104, "profitMargins": 0.051, "priceToBook": 9.9, "trailingPE": 21.4,
                "peScreener": 21.4, "accountsBasis": "consolidated", "trailingEps": 55.0, "epsScreener": 55.0}
    monkeypatch.setattr(prices, "fetch_india_official_info", lambda t, cross: dict(official))
    monkeypatch.setattr(prices, "fetch_screener_fundamentals", lambda s: scr_called.append(s) or dict(screener))
    monkeypatch.setattr(prices, "fetch_live_price_snapshot", lambda t, cross: {
        "regularMarketPrice": 1314.0, "regularMarketChangePercent": 1.16})
    shell = {"regularMarketPrice": 1300.0, "trailingPE": 19.2, "longName": "Hollow Shell Ltd", "returnOnEquity": None}
    enr = prices.enrich_indian_info("RELIANCE.NS", shell, {})
    assert enr["regularMarketPrice"] == 1314.0, "the official live quote always wins"
    assert enr["priceToBook"] == 5.1, "exchange figures beat screener.in for everything but the P/E"
    assert enr["returnOnEquity"] == 0.104 and enr["longName"] == "Hollow Shell Ltd" and scr_called == ["RELIANCE"]
    # ONE P/E per company: consolidated first, the rest kept for reference
    assert enr["trailingPE"] == 21.4 and enr["peSource"] == "screener.in (consolidated accounts)"
    assert enr["peReferences"] == {"nseindia.com": 18.2, "Yahoo Finance": 19.2}
    assert enr["trailingEps"] == 55.0, "EPS on the same basis as the P/E"
    # the same company opened through its BSE listing gets the SAME P/E
    scr_called.clear()
    official.update(trailingPE=11.3, peBSE=11.3)          # own (BSE) figure overrode the merged key
    bo = prices.enrich_indian_info("500325.BO", {}, {"bse_to_nse": {"500325": "RELIANCE"}})
    assert scr_called == ["RELIANCE"] and bo["trailingPE"] == 21.4
    assert bo["peReferences"] == {"nseindia.com": 18.2, "bseindia.com": 11.3}
    # screener.in down: nseindia.com before bseindia.com, whichever listing was opened
    monkeypatch.setattr(prices, "fetch_screener_fundamentals", lambda s: scr_called.append(s) or {})
    bo = prices.enrich_indian_info("500325.BO", {}, {"bse_to_nse": {"500325": "RELIANCE"}})
    assert bo["trailingPE"] == 18.2 and bo["peSource"] == "nseindia.com" and bo["peReferences"] == {"bseindia.com": 11.3}
    # a BSE-only company: screener.in is asked by scrip code
    scr_called.clear()
    monkeypatch.setattr(prices, "fetch_india_official_info", lambda t, cross: {"trailingPE": 18.4, "peBSE": 18.4})
    bo = prices.enrich_indian_info("526650.BO", {}, {})
    assert scr_called == ["526650"] and bo["trailingPE"] == 18.4 and bo["peSource"] == "bseindia.com"
    # one source failing never sinks the others
    monkeypatch.setattr(prices, "fetch_live_price_snapshot", lambda t, cross: 1 / 0)
    assert prices.enrich_indian_info("526650.BO", {}, {})["trailingPE"] == 18.4
    assert prices.enrich_indian_info("AAPL", {"trailingPE": 30.0, "regularMarketPrice": None}) == {"trailingPE": 30.0}


def test_official_info_reads_both_exchanges_and_own_wins(monkeypatch):
    seen = []
    monkeypatch.setattr(india, "fetch_nse_fundamentals",
                        lambda s: (seen.append(("nse", s)), {"trailingPE": 18.2, "peNSE": 18.2, "industry": "Refineries"})[1])
    monkeypatch.setattr(india, "fetch_bse_fundamentals",
                        lambda c: (seen.append(("bse", c)), {"trailingPE": 11.3, "peBSE": 11.3, "trailingEps": 104.4})[1])
    cross = {"nse_to_bse": {"RELIANCE": "500325"}, "bse_to_nse": {"500325": "RELIANCE"}}
    ns = india.fetch_india_official_info("RELIANCE.NS", cross)
    assert sorted(seen) == [("bse", "500325"), ("nse", "RELIANCE")]
    assert ns["trailingPE"] == 18.2 and ns["trailingEps"] == 104.4 and ns["peBSE"] == 11.3
    bo = india.fetch_india_official_info("500325.BO", cross)
    assert bo["trailingPE"] == 11.3 and bo["peNSE"] == 18.2 and bo["industry"] == "Refineries"
    monkeypatch.setattr(india, "fetch_nse_fundamentals", lambda s: 1 / 0)
    assert india.fetch_india_official_info("RELIANCE.NS", cross)["trailingPE"] == 11.3, "twin still supplies"
    assert india.fetch_india_official_info("AAPL", cross) == {}


def test_search_ranking():
    db = {"RELIANCE.NS": {"name": "Reliance Industries", "region": "IN", "exchange": "NSE", "series": "EQ"},
          "RELINFRA.NS": {"name": "Reliance Infrastructure", "region": "IN", "exchange": "NSE", "series": "BE"},
          "500325.BO": {"name": "Reliance Industries Ltd", "region": "IN", "exchange": "BSE", "group": "A"},
          "544181.BO": {"name": "Reliance Spinners", "region": "IN", "exchange": "BSE", "group": "T"},
          "AAPL": {"name": "Apple Inc", "region": "US", "exchange": "NASDAQ"},
          "ANANTRAJ.NS": {"name": "Anant Raj Ltd", "region": "IN", "exchange": "NSE", "series": "EQ"}}
    r = lambda q, **k: [t for t, _ in utils.rank_ticker_matches(db, q, **k)]
    assert r("500")[0] == "500325.BO" and r("relia")[0] == "RELIANCE.NS" and "RELINFRA.NS" in r("relia")
    assert r("infra") == ["RELINFRA.NS"] and r("apple") == ["AAPL"] and r("544") == ["544181.BO"]
    assert len(r("re", limit=2)) == 2 and r("zzzz") == []


# ------------------------------------------------------------ live probes (opt-in)
@pytest.mark.live
def test_live_yahoo_quote():
    q = yahoo.fetch_yahoo_quotes_batch(["AAPL"]).get("AAPL") or {}
    assert q.get("currentPrice", 0) > 0


@pytest.mark.live
def test_live_bse_quote():
    assert india.fetch_bse_quote_data("500325").get("regularMarketPrice", 0) > 0


# ------------------------------------------------------------ news
def test_yahoo_news_item_with_null_links_kept(monkeypatch):
    """A Yahoo-hosted story has clickThroughUrl/provider = null; it used to
    abort the whole list."""
    from stock_analyzer.sources import news

    class FakeTicker:
        def __init__(self, t):
            good = [{"content": {"title": f"T{i}", "clickThroughUrl": {"url": f"http://x/{i}"},
                                 "provider": {"displayName": "P"}, "pubDate": "d"}} for i in range(8)]
            self.news = [{"content": {"title": "Hosted", "clickThroughUrl": None, "canonicalUrl": {"url": "http://c"},
                                      "provider": None, "pubDate": "d"}}] + good
    monkeypatch.setattr(news, "yf", types.SimpleNamespace(Ticker=FakeTicker))
    monkeypatch.setattr(news.NewsFetcher, "fetch_url", staticmethod(lambda url, timeout=6: None))
    arts = news.NewsFetcher.get_news("AAPL", "Apple")
    assert len(arts) == 9
    assert arts[0]["link"] == "http://c" and arts[0]["publisher"] == "Yahoo Finance"


@pytest.mark.live
def test_live_bse_master_groups_and_fundamentals():
    from collections import Counter
    from stock_analyzer.sources.exchanges import fetch_bse_master
    codes, names, meta = fetch_bse_master()
    groups = Counter(m.get("group", "?") for m in meta.values())
    assert groups.get("X", 0) > 1000 and groups.get("XT", 0) > 100
    assert sum(groups.get(g, 0) for g in ("M", "MT", "MS")) > 100
    info = india.fetch_bse_fundamentals("500325")
    assert (info.get("trailingPE") or 0) > 0 and info.get("bseGroup") == "A"
    assert info.get("fundamentalsSource") == "bseindia.com"


def test_search_us_company_not_buried_by_indian_tickers():
    """'med' listed ten Indian MED* tickers above Medpace: NSE EQ / BSE A got a
    bonus no US row can earn."""
    db = {f"MED{c}ICA.NS": {"name": f"Med {c} Ltd", "region": "IN", "series": "EQ"} for c in "ABCDEFGHIJKLMNOPQ"}
    db.update({"MEDP": {"name": "Medpace Holdings, Inc.", "region": "US"},
               "CTAS": {"name": "Cintas Corporation", "region": "US"},
               "CINEX.NS": {"name": "Cine Exhibit Ltd", "region": "IN", "series": "BE"}})
    r = lambda q: [t for t, _ in utils.rank_ticker_matches(db, q, limit=15)]
    assert "MEDP" in r("med") and r("medp")[0] == "MEDP"
    assert r("cin")[:2] == ["CINEX.NS", "CTAS"] and r("cintas") == ["CTAS"]


def test_us_prices_fall_back_to_nasdaq_when_yahoo_is_throttled(monkeypatch):
    """Nov 2026: SEIC / MEDP failed with 'No data' - Yahoo throttled both
    yfinance and its v8 chart API, and US stocks had no other source."""
    from stock_analyzer.sources import prices
    monkeypatch.setattr(prices, "yf", types.SimpleNamespace(
        Ticker=lambda s: types.SimpleNamespace(history=lambda **k: pd.DataFrame())))
    monkeypatch.setattr(prices, "fetch_yahoo_chart_history", lambda *a, **k: pd.DataFrame())
    asked = []
    rows = [{"date": "11/20/2026", "open": "$103.44", "high": "$104.38", "low": "$100.48", "close": "$100.75",
             "volume": "944,357"},
            {"date": "11/19/2026", "open": "$101.00", "high": "$103.90", "low": "$100.10", "close": "$103.10",
             "volume": "N/A"}]
    monkeypatch.setattr(prices, "_http_get", lambda url, **k: asked.append(url) or json.dumps(
        {"data": {"tradesTable": {"rows": rows}}}))
    df = prices.fetch_price_history("BRK-B", "1y")
    assert "/quote/BRK.B/historical" in asked[0], "Nasdaq spells share classes with a dot"
    assert list(df["Close"]) == [103.10, 100.75] and df["Volume"].iloc[0] == 0.0 and df.index.is_monotonic_increasing


def test_crumb_handshake_waits_out_a_rate_limit(monkeypatch):
    """Nov 9-21 2026: four 429s inside 8 seconds - the nightly seed got 0 stocks."""
    class Limited:
        def open(self, req, timeout=None):
            if "getcrumb" in getattr(req, "full_url", str(req)):
                raise urllib.error.HTTPError("u", 429, "Too Many Requests", {}, None)
    waits = []
    monkeypatch.setattr(yahoo, "_yf_quote_session", {"opener": None, "crumb": None, "ts": 0.0, "ua": None})
    monkeypatch.setattr(yahoo.browser_http, "available", lambda: True)
    monkeypatch.setattr(yahoo.browser_http, "BrowserOpener", Limited)
    monkeypatch.setattr(yahoo.urllib.request, "build_opener", lambda *a: Limited())
    monkeypatch.setattr(yahoo.time, "sleep", waits.append)
    assert yahoo._yahoo_quote_session() == (None, None)
    assert [round(w) for w in waits] == [10, 20, 30, 40]
