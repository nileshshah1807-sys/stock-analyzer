"""The Indian data layer after the 2026-10 deep scan: browser-grade transport
(nseindia.com / bseindia.com reject urllib's TLS handshake), Yahoo symbol
translation for BSE scrips, nseindia.com's new quote + history API, industry
labels, the price-history chain and the scan universe.

Payload shapes below mirror the live responses captured on 2026-10-01."""
import io
import json
import types
import urllib.error
import urllib.request
from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from stock_analyzer import browser_http, scanner, utils
from stock_analyzer.analysis.scoring import FundamentalAnalysis
from stock_analyzer.sources import exchanges, india, prices, symbols, yahoo
from stock_analyzer.ui.ticker_db import TickerDbMixin

MASTER = {
    "nse": ["RELIANCE", "TCS", "AAKAAR"],
    "nse_meta": {"RELIANCE": {"series": "EQ", "isin": "INE002A01018", "industry": "Oil Gas & Consumable Fuels"},
                 "TCS": {"series": "EQ", "isin": "INE467B01029", "industry": "Information Technology"},
                 "AAKAAR": {"series": "SM", "isin": "INE1GYP01013", "listing": "SME"}},
    "bse": ["500325", "500520", "590001", "539999"],
    "bse_meta": {"500325": {"group": "A", "mcap": 1.6e6, "isin": "INE002A01018", "sid": "RELIANCE"},
                 "500520": {"group": "A", "mcap": 3.6e5, "isin": "INE101A01026", "sid": "M&M"},
                 "590001": {"group": "X", "mcap": 150.0, "isin": "INE999X01011", "sid": "SMALLX"},
                 "539999": {"group": "B", "mcap": 90.0, "sid": "bad id!"}},
}


@pytest.fixture
def registry():
    symbols.register_master(MASTER)


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


# ------------------------------------------------------------ symbol registry
def test_yahoo_symbols_for_bse_scrips(registry):
    y = symbols.yahoo_symbol
    assert y("500325.BO") == "RELIANCE.BO" and y("500520.BO") == "M&M.BO", "Yahoo lists BSE by scrip ID"
    assert y("777777.BO") == "777777.BO", "unknown code passes through"
    assert y("539999.BO") == "539999.BO", "a scrip ID that is not a valid symbol is ignored"
    assert y("RELIANCE.BO") == "RELIANCE.BO" and y("RELIANCE.NS") == "RELIANCE.NS"
    assert y("AAKAAR.NS") == "AAKAAR.NS", "Yahoo's '-SM' symbols are quote-only stubs - not used"
    assert y("AAPL") == "AAPL" and y("^NSEI") == "^NSEI" and y(" aapl ") == "AAPL"
    assert symbols.yahoo_candidates("500325.BO") == ["RELIANCE.BO", "500325.BO"]
    assert symbols.yahoo_candidates("AAPL") == ["AAPL"]
    assert symbols.nse_series("aakaar") == "SM" and symbols.nse_series("NOPE") is None


def test_registry_loads_lazily_from_the_master_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(exchanges, "CACHE_DIR", str(tmp_path))
    (tmp_path / "symbol_master.json").write_text(json.dumps(MASTER))
    symbols._REG.update(loaded=False, bse_sid={}, nse_series={})
    assert symbols.yahoo_symbol("500325.BO") == "RELIANCE.BO"


# ------------------------------------------------------------ browser-grade transport
class FakeCurl:
    """Stands in for curl_cffi.requests."""
    def __init__(self, status=200, body=b"{}"):
        self.status, self.body, self.calls = status, body, []
        outer = self

        class Session:
            def __init__(self, impersonate=None):
                outer.impersonate = impersonate

            def get(self, url, headers=None, timeout=None):
                outer.calls.append(("GET", url, dict(headers or {})))
                return types.SimpleNamespace(status_code=outer.status, content=outer.body, reason="x", headers={})

            def post(self, url, data=None, headers=None, timeout=None):
                outer.calls.append(("POST", url, data))
                return types.SimpleNamespace(status_code=outer.status, content=outer.body, reason="x", headers={})
        self.Session = Session


def test_which_hosts_need_the_browser_transport():
    nb = browser_http.needs_browser
    assert nb("https://api.bseindia.com/BseIndiaAPI/api/ComHeader/w?x=1") and nb("https://www.nseindia.com/api/x")
    assert nb("https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv")
    assert not nb("https://query1.finance.yahoo.com/v7/finance/quote") and not nb("https://www.screener.in/")
    assert not nb("https://notbseindia.com/x") and not nb("not a url")


def test_browser_opener_behaves_like_a_urllib_opener(monkeypatch):
    fake = FakeCurl(200, b'{"ok": 1}')
    monkeypatch.setattr(browser_http, "_cr", fake)
    op = browser_http.BrowserOpener()
    req = urllib.request.Request("https://www.nseindia.com/api/x", headers={
        "User-Agent": "python-urllib", "Referer": "https://www.nseindia.com/"})
    with op.open(req, timeout=5) as resp:
        assert json.loads(resp.read()) == {"ok": 1} and resp.status == 200
    method, url, headers = fake.calls[-1]
    assert method == "GET" and fake.impersonate == "chrome"
    assert "User-agent" not in headers and "User-Agent" not in headers, "the browser sends its own UA"
    assert headers.get("Referer") == "https://www.nseindia.com/"
    fake.status = 403
    with pytest.raises(urllib.error.HTTPError) as ei:
        op.open("https://www.nseindia.com/api/x")
    assert ei.value.code == 403, "callers' 401/403 handling keeps working"
    ei.value.close()


def test_http_get_routes_bse_through_the_browser_and_falls_back(monkeypatch):
    fake = FakeCurl(200, b"from-browser")
    monkeypatch.setattr(browser_http, "_cr", fake)
    urllib_calls = []
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda req, timeout=None: (urllib_calls.append(req.full_url), Resp(b"from-urllib"))[1])
    assert utils._http_get("https://api.bseindia.com/x", referer="https://www.bseindia.com/") == "from-browser"
    assert not urllib_calls, "urllib is 403'd there - it is not even tried first"
    assert utils._http_get("https://www.screener.in/company/TCS/") == "from-urllib", "other hosts stay on urllib"
    fake.status = 403
    assert utils._http_get("https://api.bseindia.com/x") == "from-urllib", "browser failed -> urllib fallback"
    monkeypatch.setattr(browser_http, "_cr", None)
    assert utils._http_get("https://api.bseindia.com/x") == "from-urllib", "no curl_cffi -> urllib only"


def test_nse_session_uses_the_browser_transport_when_available(monkeypatch):
    fake = FakeCurl(200, b"<html>home</html>")
    monkeypatch.setattr(browser_http, "_cr", fake)
    monkeypatch.setitem(india._nse_session, "opener", None)
    monkeypatch.setitem(india._nse_session, "ts", 0.0)
    op = india._nse_quote_opener(force=True)
    assert isinstance(op, browser_http.BrowserOpener)
    assert fake.calls[0][1] == "https://www.nseindia.com/", "cookie handshake on the homepage first"


# ------------------------------------------------------------ nseindia.com quote API
NEXT_QUOTE = {"equityResponse": [{
    "orderBook": {"buyPrice1": 1182.8},
    "metaData": {"companyName": "Reliance Industries Limited", "isinCode": "INE002A01018", "symbol": "RELIANCE",
                 "series": "EQ", "open": 1180.1, "dayHigh": 1183, "dayLow": 1177, "previousClose": 1187,
                 "change": -4.1, "pChange": -0.35, "closePrice": 0},
    "tradeInfo": {"totalTradedVolume": 2659773, "lastPrice": 1182.9, "faceValue": 10,
                  "totalMarketCap": 16007640054253.8},
    "priceInfo": {"yearHigh": 1611.8, "yearLow": 1177},
    "secInfo": {"pdSectorInd": "NIFTY 500", "pdSymbolPe": 18.22, "basicIndustry": "Refineries & Marketing",
                "macro": "Energy", "sector": "Oil Gas & Consumable Fuels", "industryInfo": "Petroleum Products"},
    "lastUpdateTime": "01-Oct-2026 10:03:21"}]}


def test_new_nse_quote_payload_parsed():
    got = india._parse_nse_quote(NEXT_QUOTE)
    assert got["regularMarketPrice"] == 1182.9 and got["regularMarketPreviousClose"] == 1187
    assert got["regularMarketChange"] == -4.1 and got["regularMarketChangePercent"] == -0.35
    assert (got["regularMarketDayHigh"], got["regularMarketDayLow"], got["regularMarketOpen"]) == (1183, 1177, 1180.1)
    assert (got["fiftyTwoWeekHigh"], got["fiftyTwoWeekLow"]) == (1611.8, 1177)
    assert got["trailingPE"] == 18.22 and got["marketCap"] == 16007640054253.8 and got["faceValue"] == 10
    assert got["industry"] == "Refineries & Marketing" and got["sector"] == "Oil Gas & Consumable Fuels"
    assert got["nseSeries"] == "EQ" and got["longName"] == "Reliance Industries Limited"
    assert got["quoteAsOf"] == "01-Oct-2026 10:03:21" and got["fundamentalsSource"] == "nseindia.com"
    assert FundamentalAnalysis.sector_family(got) == "energy"
    assert india._parse_nse_quote({"error": "x"}) == {} and india._parse_nse_quote(None) == {}


@pytest.fixture
def nse_api(monkeypatch):
    """A fake nseindia.com session: routes by URL, records every request."""
    state = types.SimpleNamespace(urls=[], routes={})

    class Opener:
        def open(self, req, timeout=10):
            url = req.full_url
            state.urls.append(url)
            for key, val in state.routes.items():
                if key in url:
                    val = val(url) if callable(val) else val
                    if isinstance(val, int):
                        raise urllib.error.HTTPError(url, val, "err", {}, io.BytesIO(b""))
                    return Resp(json.dumps(val).encode())
            raise urllib.error.HTTPError(url, 404, "not routed", {}, io.BytesIO(b""))
    monkeypatch.setattr(india, "_nse_quote_opener", lambda force=False: Opener())
    monkeypatch.setitem(india._nse_session, "opener", Opener())
    monkeypatch.setattr(india, "time", types.SimpleNamespace(sleep=lambda s: None, time=__import__("time").time))
    return state


def test_nse_quote_uses_master_series_and_recovers_from_a_wrong_one(nse_api, registry):
    sm_quote = json.loads(json.dumps(NEXT_QUOTE))
    sm_quote["equityResponse"][0]["metaData"]["series"] = "SM"
    nse_api.routes = {"series=SM&symbol=AAKAAR": sm_quote}
    got = india.fetch_nse_fundamentals("AAKAAR")
    assert got["nseSeries"] == "SM" and len(nse_api.urls) == 1, "series comes from the symbol master"
    # unknown symbol -> assumes EQ, NSE says 404, metadata names the live series
    nse_api.urls.clear()
    nse_api.routes = {"getSymbolData&marketType=N&series=EQ&symbol=NEWSME": 404,
                      "getMetaData&symbol=NEWSME": {"symbol": "NEWSME", "activeSeries": ["ST"]},
                      "series=ST&symbol=NEWSME": sm_quote}
    got = india.fetch_nse_fundamentals("NEWSME")
    assert got["regularMarketPrice"] == 1182.9
    assert [u.split("functionName=")[1].split("&")[0] for u in nse_api.urls] == \
        ["getSymbolData", "getMetaData", "getSymbolData"]
    nse_api.routes = {}
    assert india.fetch_nse_fundamentals("GHOST") == {} and india.fetch_nse_fundamentals("") == {}
    nse_api.routes = {"symbol=M%26M": NEXT_QUOTE}
    assert india.fetch_nse_fundamentals("M&M")["trailingPE"] == 18.22, "'&' in a symbol is URL-quoted"


# ------------------------------------------------------------ nseindia.com history
def _hist_rows(start, n, step=1, price=100.0):
    days = pd.bdate_range(start, periods=n)
    return [{"mtimestamp": d.strftime("%d-%b-%Y"), "chOpeningPrice": price + i, "chTradeHighPrice": price + i + 2,
             "chTradeLowPrice": price + i - 2, "chClosingPrice": price + i + 1, "chTotTradedQty": 1000 + i,
             "chSeries": "EQ"} for i, d in enumerate(days)][::-1][::step]


def test_nse_history_walks_back_in_windows(nse_api, registry):
    served = []

    def rows(url):
        a = datetime.strptime(url.split("fromDate=")[1][:10], "%d-%m-%Y")
        b = datetime.strptime(url.split("toDate=")[1][:10], "%d-%m-%Y")
        served.append((b - a).days)
        days = [d for d in pd.bdate_range(a, b)]
        return [{"mtimestamp": d.strftime("%d-%b-%Y"), "chOpeningPrice": 10, "chTradeHighPrice": 12,
                 "chTradeLowPrice": 9, "chClosingPrice": 11, "chTotTradedQty": 500} for d in days][::-1]
    nse_api.routes = {"getHistoricalTradeData&symbol=RELIANCE&series=EQ": rows}
    df = india.fetch_nse_history("RELIANCE", "1y")
    assert list(df.columns) == ["Open", "High", "Low", "Close", "Volume"]
    assert 250 <= len(df) <= 265 and df.index.is_monotonic_increasing and df.index.is_unique
    assert (df["High"] > df["Low"]).all(), "real intraday range, unlike the BSE reach graph"
    assert len(served) == 5 and max(served) <= 90, "70 sessions per request -> 90-day windows"
    assert len(india.fetch_nse_history("RELIANCE", "3mo")) < 80


def test_nse_history_corrects_series_and_gives_up_cleanly(nse_api):
    nse_api.routes = {"getHistoricalTradeData&symbol=NEWSME&series=EQ": [],
                      "getMetaData&symbol=NEWSME": {"activeSeries": ["SM"]},
                      "getHistoricalTradeData&symbol=NEWSME&series=SM": _hist_rows("2026-08-03", 40)}
    df = india.fetch_nse_history("NEWSME", "3mo")
    assert len(df) == 40 and df["Close"].iloc[-1] == 140.0 and df["Volume"].iloc[0] == 1000.0
    nse_api.urls.clear()
    nse_api.routes = {"getHistoricalTradeData&symbol=GHOST": [], "getMetaData&symbol=GHOST": {"activeSeries": []}}
    assert india.fetch_nse_history("GHOST", "1y").empty
    assert len(nse_api.urls) == 2, "one empty window + the series lookup - not a year of empty requests"
    assert india.fetch_nse_history("", "1y").empty


# ------------------------------------------------------------ price-history chain
def _bars(n, flat=False):
    c = np.linspace(100, 120, n)
    idx = pd.bdate_range(end="2026-09-30", periods=n)
    return pd.DataFrame({"Open": c, "High": c if flat else c + 1, "Low": c if flat else c - 1,
                         "Close": c, "Volume": 1e5}, index=idx)


def test_yahoo_one_bar_stub_falls_through_to_official_history(monkeypatch, registry):
    asked = []
    stub, official, graph = _bars(1), _bars(248), _bars(243, flat=True)

    class YF:
        class Ticker:
            def __init__(self, t):
                asked.append(t)

            def history(self, period="1y"):
                return stub
    monkeypatch.setattr(prices, "yf", YF)
    monkeypatch.setattr(prices, "fetch_yahoo_chart_history", lambda t, p: pd.DataFrame())
    monkeypatch.setattr(prices, "fetch_nse_history", lambda s, p: official if s == "RELIANCE" else pd.DataFrame())
    monkeypatch.setattr(prices, "fetch_bse_history", lambda c, p: graph)
    cross = {"bse_to_nse": {"500325": "RELIANCE"}, "nse_to_bse": {"RELIANCE": "500325"}}
    got = prices.fetch_price_history("500325.BO", "1y", cross)
    assert got is official, "dual-listed BSE scrip: real OHLC from its NSE twin"
    assert asked == ["RELIANCE.BO", "500325.BO"], "Yahoo is asked under the scrip ID first"
    assert prices.fetch_price_history("590001.BO", "1y", cross) is graph, "BSE-only: the official reach graph"
    # every official source down: the stub is still better than nothing
    monkeypatch.setattr(prices, "fetch_bse_history", lambda c, p: pd.DataFrame())
    assert prices.fetch_price_history("590001.BO", "1y", cross) is stub
    # a US ticker is never second-guessed
    assert prices.fetch_price_history("AAPL", "1y") is stub


# ------------------------------------------------------------ Yahoo bulk quotes
def test_bulk_quotes_ask_yahoo_symbols_and_answer_app_tickers(monkeypatch, registry):
    urls = []

    class Opener:
        def open(self, req, timeout=15):
            urls.append(req.full_url)
            return Resp(json.dumps({"quoteResponse": {"result": [
                {"symbol": "RELIANCE.BO", "regularMarketPrice": 1182.9, "trailingPE": 19.2, "marketCap": 1.6e13},
                {"symbol": "AAPL", "regularMarketPrice": 333.0}]}}).encode())
    monkeypatch.setattr(yahoo, "_yahoo_quote_session", lambda force=False: (Opener(), "CRUMB"))
    out = yahoo.fetch_yahoo_quotes_batch(["500325.BO", "AAPL"])
    assert "RELIANCE.BO" in urllib.request.unquote(urls[0]) and "500325" not in urls[0]
    assert set(out) == {"500325.BO", "AAPL"}, "callers look results up by their own ticker"
    assert out["500325.BO"]["currentPrice"] == 1182.9 and out["500325.BO"]["trailingPE"] == 19.2


# ------------------------------------------------------------ exchange masters
BSE_ROWS = [{"SCRIP_CD": "500325", "Scrip_Name": "Reliance Industries Ltd", "GROUP": "A", "ISIN_NUMBER": "INE002A01018",
             "INDUSTRY": None, "scrip_id": "RELIANCE", "Mktcap": "1600764.01"},
            {"SCRIP_CD": "590001", "Scrip_Name": "Small X Co", "GROUP": "X", "ISIN_NUMBER": "INE999X01011",
             "INDUSTRY": None, "scrip_id": "SMALLX", "Mktcap": None}]
INDEX_CSV = ("Company Name,Industry,Symbol,Series,ISIN Code\n"
             "Reliance Industries Ltd.,Oil Gas & Consumable Fuels,RELIANCE,EQ,INE002A01018\n"
             "Tata Consultancy Services Ltd.,Information Technology,TCS,EQ,INE467B01029\n")


def test_bse_master_keeps_the_scrip_id(monkeypatch):
    monkeypatch.setattr(exchanges, "_http_get", lambda url, **k: json.dumps(BSE_ROWS))
    codes, names, meta = exchanges.fetch_bse_master()
    assert codes == ["500325", "590001"] and meta["500325"]["sid"] == "RELIANCE"
    assert meta["500325"]["mcap"] == 1600764.01 and "industry" not in meta["500325"], "BSE publishes no industry now"
    assert meta["590001"] == {"group": "X", "isin": "INE999X01011", "sid": "SMALLX"}


def test_nse_industries_from_the_index_constituents(monkeypatch):
    monkeypatch.setattr(exchanges, "_nse_download", lambda url: INDEX_CSV)
    assert exchanges.fetch_nse_industries() == {"RELIANCE": "Oil Gas & Consumable Fuels",
                                                "TCS": "Information Technology"}
    monkeypatch.setattr(exchanges, "_nse_download", lambda url: None)
    assert exchanges.fetch_nse_industries() == {}


@pytest.mark.parametrize("label, family", [
    ("Capital Goods", "industrials"), ("Financial Services", "financials"), ("Healthcare", "healthcare"),
    ("Automobile and Auto Components", "consumer"), ("Fast Moving Consumer Goods", "consumer"),
    ("Chemicals", "materials"), ("Information Technology", "technology"), ("Consumer Durables", "consumer"),
    ("Metals & Mining", "materials"), ("Construction", "industrials"), ("Construction Materials", "materials"),
    ("Power", "utilities"), ("Realty", "real_estate"), ("Oil Gas & Consumable Fuels", "energy"),
    ("Telecommunication", "telecom"), ("Textiles", "consumer"), ("Media Entertainment & Publication", "consumer"),
    ("Utilities", "utilities"), ("Services", "default"), ("Diversified", "default"),
    # whole-word keywords / orderings fixed in the same pass
    ("Environmental Services", "default"), ("Iron & Steel", "materials"), ("Edible Oil", "consumer"),
    ("Power Generation", "utilities")])
def test_nse_industry_labels_map_to_sector_families(label, family):
    assert FundamentalAnalysis.sector_family({}, {"industry": label}) == family


def test_stale_master_upgrades_once_then_waits(tmp_path, monkeypatch):
    monkeypatch.setattr(exchanges, "CACHE_DIR", str(tmp_path))
    calls = []
    monkeypatch.setattr(exchanges, "fetch_nse_master", lambda: (calls.append("nse"), ([], {}, {}))[1])
    monkeypatch.setattr(exchanges, "fetch_bse_master", lambda: (calls.append("bse"), ([], {}, {}))[1])
    monkeypatch.setattr(exchanges, "_fetch_us_directory", lambda: (calls.append("us"), ([], {}, {}, []))[1])
    import time as _t
    old = {"nse": ["RELIANCE"], "bse": ["500325"], "us": ["AAPL"], "timestamp": _t.time(),
           "nse_meta": {"RELIANCE": {"series": "EQ", "isin": "INE002A01018"}},
           "bse_meta": {"500325": {"group": "A", "isin": "INE002A01018"}}}     # no sid / industry / us_listed
    (tmp_path / "symbol_master.json").write_text(json.dumps(old))
    updated, m = exchanges.refresh_symbol_master()
    assert calls == ["nse", "bse", "us"] and not updated, "fresh but incomplete cache -> one upgrade attempt"
    assert m["bse"] == ["500325"], "a failed side keeps its old list"
    exchanges.refresh_symbol_master()
    assert len(calls) == 3, "sources still down: no retry on every start (6h back-off)"
    # a complete, fresh cache never refetches
    full = dict(MASTER, us=["AAPL"], us_listed=["AAPL", "SPY"], timestamp=_t.time())
    (tmp_path / "symbol_master.json").write_text(json.dumps(full))
    assert exchanges.refresh_symbol_master() == (False, exchanges.load_symbol_master_cache()) and len(calls) == 3


# ------------------------------------------------------------ ticker DB + scan universe
class DbHarness(TickerDbMixin, scanner.Top20ScanMixin):
    def __init__(self, db):
        self.ticker_db = db


def test_delisted_builtin_us_tickers_are_dropped():
    db = {t: {"name": t, "region": "US"} for t in ("AAPL", "SQ", "SPLK", "NTRS", "SPY")}
    app = DbHarness(db)
    # NTRS: listed, but the stock filter drops ' TRUST' names - it must stay
    app._add_us_to_db(db, ["AAPL", "XYZ"], {"XYZ": "Block, Inc. Class A Common Stock"},
                      {"AAPL": {"exchange": "NASDAQ"}, "XYZ": {"exchange": "NYSE"}},
                      us_listed=["AAPL", "XYZ", "NTRS", "SPY"])
    assert "SQ" not in db and "SPLK" not in db, "left the US market -> no longer offered or scanned"
    assert {"AAPL", "XYZ", "NTRS", "SPY"} <= set(db) and db["XYZ"]["live"] is True
    assert set(app._top20_market_tickers("us")) == {"AAPL", "XYZ", "NTRS"}
    db2 = {"SQ": {"name": "SQ", "region": "US"}}
    app._add_us_to_db(db2, ["AAPL"], {}, {})
    assert "SQ" in db2, "no directory available (offline) -> built-ins are left alone"


def test_dual_listed_company_is_scanned_once_and_industries_flow():
    app = DbHarness({})
    app._add_india_to_db(app.ticker_db, MASTER["nse"], MASTER["bse"], {}, {"590001": "Small X Co"},
                         MASTER["bse_meta"], MASTER["nse_meta"])
    db = app.ticker_db
    assert db["500325.BO"]["twin"] == "RELIANCE.NS" and "twin" not in db["590001.BO"]
    assert db["RELIANCE.NS"]["industry"] == "Oil Gas & Consumable Fuels"
    assert db["500325.BO"]["industry"] == "Oil Gas & Consumable Fuels", "BSE listing inherits it via the ISIN"
    us, nse, bse = app._top20_universe()
    assert nse == ["AAKAAR.NS", "RELIANCE.NS", "TCS.NS"]
    assert bse == ["500520.BO", "590001.BO", "539999.BO"], "BSE-only scrips, largest market cap first"
    assert "500325.BO" not in app._top20_market_tickers("in"), "the NSE listing already covers Reliance"
    assert app._top20_universe_counts() == (len(us), 3, 3)


# ------------------------------------------------------------ scan price download
class BatchHarness(scanner.Top20ScanMixin):
    def __init__(self):
        self.score_progress = types.SimpleNamespace(set=lambda v: None)
        self.score_status_var = types.SimpleNamespace(set=lambda v: None)

    def after(self, ms, fn):
        fn()


def _multi(frames):
    return pd.concat(frames, axis=1, keys=list(frames))


def test_scan_downloads_under_yahoo_symbols_and_trims_nan_closes(monkeypatch, registry):
    asked = []
    idx = pd.bdate_range(end="2026-09-30", periods=6)
    good = pd.DataFrame({"Open": 1.0, "High": 2.0, "Low": 0.5, "Close": [10, 11, 12, 13, 14, np.nan],
                         "Volume": [5, 5, 5, 5, 5, 0]}, index=idx)
    full = good.assign(Close=[1, 2, 3, 4, 5, 6])
    app = BatchHarness()

    def download(batch, tries=3):
        asked.append(list(batch))
        return _multi({"RELIANCE.BO": good, "AAPL": full, "SMALLX.BO": full.iloc[:1]})
    app._download_with_retry = download
    monkeypatch.setattr(scanner, "yf", types.SimpleNamespace(shared=types.SimpleNamespace(_ERRORS={})))
    out = app._batch_download_prices(["500325.BO", "AAPL", "590001.BO"])
    assert asked == [["RELIANCE.BO", "AAPL", "SMALLX.BO"]], "one pass, Yahoo's symbols"
    assert set(out) == {"500325.BO", "AAPL"}, "keyed by the app's tickers; the 1-bar stub is not history"
    assert len(out["500325.BO"]) == 5 and out["500325.BO"]["Close"].iloc[-1] == 14, "trailing NaN close removed"


def test_scan_retries_rate_limited_tickers_once(monkeypatch):
    idx = pd.bdate_range(end="2026-09-30", periods=5)
    frame = pd.DataFrame({"Open": 1.0, "High": 2.0, "Low": 0.5, "Close": [1.0, 2, 3, 4, 5], "Volume": 9.0}, index=idx)
    errors, asked = {}, []
    app = BatchHarness()

    def download(batch, tries=3):
        asked.append(list(batch))
        if len(asked) == 1:
            errors.update({"MSFT": "YFRateLimitError('Too Many Requests. Rate limited. Try after a while.')",
                           "DEAD": "possibly delisted; no price data found"})
            return _multi({"AAPL": frame})
        errors.clear()
        return _multi({"MSFT": frame})
    app._download_with_retry = download
    monkeypatch.setattr(scanner, "yf", types.SimpleNamespace(shared=types.SimpleNamespace(_ERRORS=errors)))
    monkeypatch.setattr(scanner, "time", types.SimpleNamespace(sleep=lambda s: None, time=__import__("time").time))
    out = app._batch_download_prices(["AAPL", "MSFT", "DEAD"])
    assert asked == [["AAPL", "MSFT", "DEAD"], ["MSFT"]], "only the throttled ticker is retried - not the dead one"
    assert set(out) == {"AAPL", "MSFT"}


def test_scan_retries_empty_batch_without_error_table(monkeypatch):
    """yfinance 1.x keeps no shared error table, so a wholly empty batch (how
    Yahoo's throttle looks there) must still get the recovery round."""
    idx = pd.bdate_range(end="2026-09-30", periods=5)
    frame = pd.DataFrame({"Open": 1.0, "High": 2.0, "Low": 0.5, "Close": [1.0, 2, 3, 4, 5], "Volume": 9.0}, index=idx)
    asked = []
    app = BatchHarness()

    def download(batch, tries=3):
        asked.append(list(batch))
        return pd.DataFrame() if len(asked) == 1 else _multi({"AAPL": frame, "MSFT": frame})
    app._download_with_retry = download
    monkeypatch.setattr(scanner, "yf", types.SimpleNamespace())
    monkeypatch.setattr(scanner, "time", types.SimpleNamespace(sleep=lambda s: None, time=__import__("time").time))
    out = app._batch_download_prices(["AAPL", "MSFT"])
    assert asked == [["AAPL", "MSFT"], ["AAPL", "MSFT"]] and set(out) == {"AAPL", "MSFT"}


def test_bulk_quotes_accept_yahoos_canonical_symbol(monkeypatch):
    """Yahoo sometimes answers 'INR=X' as 'USDINR=X'; the scan then missed the
    live rate and silently used the fixed 83.0 (real rate that day: 95.96)."""
    class Opener:
        def open(self, req, timeout=15):
            return Resp(json.dumps({"quoteResponse": {"result": [
                {"symbol": "USDINR=X", "regularMarketPrice": 95.965},
                {"symbol": "AAPL", "regularMarketPrice": 333.0},
                {"symbol": "STRANGER", "regularMarketPrice": 1.0}]}}).encode())
    monkeypatch.setattr(yahoo, "_yahoo_quote_session", lambda force=False: (Opener(), "CRUMB"))
    out = yahoo.fetch_yahoo_quotes_batch(["INR=X", "AAPL"])
    assert out["INR=X"]["currentPrice"] == 95.965 and out["AAPL"]["currentPrice"] == 333.0
    assert "STRANGER" in out and "USDINR=X" not in out


# ------------------------------------------------------------ live probes (pytest -m live)
@pytest.mark.live
def test_live_nse_quote_and_official_history():
    q = india.fetch_nse_fundamentals("RELIANCE")
    assert q.get("regularMarketPrice", 0) > 0 and q.get("trailingPE", 0) > 0 and q.get("industry")
    assert q.get("marketCap", 0) > 1e12 and q.get("quoteAsOf")
    h = india.fetch_nse_history("RELIANCE", "3mo")
    assert len(h) > 40 and (h["High"] >= h["Low"]).all() and h["Volume"].sum() > 0


@pytest.mark.live
def test_live_bse_scrip_resolves_on_yahoo_by_scrip_id():
    symbols.register_master({"bse_meta": {"532540": {"sid": "TCS"}}})
    df = prices.fetch_price_history("532540.BO", "6mo")
    assert len(df) > 80, "TCS on BSE: Yahoo serves it as TCS.BO, never as 532540.BO"
    assert yahoo.fetch_yahoo_quotes_batch(["532540.BO"])["532540.BO"]["currentPrice"] > 0


# ------------------------------------------------------------ screener.in: consolidated accounts
def _screener_page(pe, bv, profit_cells):
    cells = "".join(f"<td>{c}</td>" for c in profit_cells)
    return ('<ul id="top-ratios">'
            '<li><span class="name">Current Price</span><span class="number">1,180</span></li>'
            f'<li><span class="name">Stock P/E</span><span class="number">{pe}</span></li>'
            f'<li><span class="name">Book Value</span><span class="number">{bv}</span></li>'
            '<li><span class="name">ROE</span><span class="number">8.91</span></li></ul>'
            '<section id="profit-loss"><table>'
            '<tr><td>Sales</td><td>9,00,000</td><td>9,80,000</td></tr>'
            f'<tr><td>Net Profit</td>{cells}</tr></table></section>')


def test_screener_reads_consolidated_accounts_first(monkeypatch):
    """The default screener.in page is STANDALONE (Reliance: P/E 40.8, profit
    Rs 39,219 cr) - the market quotes the consolidated 21.4 / Rs 88,167 cr."""
    urls = []
    pages = {"consolidated/": _screener_page("21.4", "668", ["79,020", "88,167"]),
             "": _screener_page("40.8", "418", ["42,042", "39,219"])}

    def http(url, **k):
        urls.append(url)
        return pages["consolidated/" if url.endswith("consolidated/") else ""]
    monkeypatch.setattr(india, "_http_get", http)
    monkeypatch.setattr(india, "time", types.SimpleNamespace(sleep=lambda s: None, time=__import__("time").time))
    got = india.fetch_screener_fundamentals("RELIANCE")
    assert got["trailingPE"] == 21.4 and got["accountsBasis"] == "consolidated" and len(urls) == 1
    assert got["priceToBook"] == round(1180 / 668, 2) and abs(got["profitMargins"] - 88167 / 980000) < 1e-3
    # no subsidiaries: the consolidated page exists but is empty -> standalone
    urls.clear()
    pages["consolidated/"] = _screener_page("", "", [])
    got = india.fetch_screener_fundamentals("AAKAAR")
    assert got["trailingPE"] == 40.8 and got["accountsBasis"] == "standalone"
    assert [u.endswith("consolidated/") for u in urls] == [True, False]


def test_master_refresh_swaps_in_a_new_list(monkeypatch, tmp_path):
    from stock_analyzer.ui import ticker_db as tdb
    monkeypatch.setattr(tdb, "refresh_symbol_master",
                        lambda force=False: (True, {"nse": ["NEW"], "bse": ["500001"], "us": []}))
    monkeypatch.setattr(tdb, "CACHE_DIR", str(tmp_path))
    old = {"OLD.NS": {"region": "IN"}, "500325.BO": {"region": "IN"}, "AAPL": {"region": "US"}}
    during = []

    def add_india(db, nse, bse, *a):
        during.append(set(old))                       # what a running scan sees mid-rebuild
        db.update({f"{s}.NS": {"region": "IN"} for s in nse})
        db.update({f"{s}.BO": {"region": "IN"} for s in bse})
    fake = types.SimpleNamespace(ticker_db=old, after=lambda ms, fn: fn(), toast=lambda *a: None,
                                 _update_universe_label=lambda: None, _add_us_to_db=lambda *a: None,
                                 _add_india_to_db=add_india)
    TickerDbMixin._symbol_master_refresh_thread(fake)
    assert set(fake.ticker_db) == {"NEW.NS", "500001.BO", "AAPL"}
    assert during == [{"OLD.NS", "500325.BO", "AAPL"}] and set(old) == {"OLD.NS", "500325.BO", "AAPL"}, \
        "the list in use used to lose every .NS/.BO stock while it was rebuilt"
    assert (tmp_path / "ticker_db.json").exists()
