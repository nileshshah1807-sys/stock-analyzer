"""Web API (stock_analyzer/web/api.py): every endpoint with the data sources
stubbed - no network. The site is public with no sign-in, so the checks
include the trust-boundary limits and that a visitor's AI key never comes
back in a response."""
import json
import socket
import subprocess
import sys
import time

import pytest

pytest.importorskip("fastapi")
_REAL_CONNECT = socket.socket.connect   # saved before conftest's per-test network block
from fastapi.testclient import TestClient  # noqa: E402

from stock_analyzer import config, scan_store  # noqa: E402
from stock_analyzer.web import api  # noqa: E402
from helpers import make_frame, trend  # noqa: E402

DB = {"DEMO.NS": {"name": "Demo Industries Ltd", "region": "IN", "exchange": "NSE", "series": "EQ"},
      "AAPL": {"name": "Apple Inc.", "region": "US", "exchange": "NASDAQ"},
      "APLD": {"name": "Applied Digital", "region": "US", "exchange": "NASDAQ"}}
INFO = {"longName": "Demo Industries Ltd", "sector": "Industrials", "industry": "Machinery", "country": "India",
        "trailingPE": 18.0, "priceToBook": 2.1, "returnOnEquity": 0.21, "debtToEquity": 35.0,
        "profitMargins": 0.12, "revenueGrowth": 0.15, "currentRatio": 1.6, "trailingEps": 40.0,
        "marketCap": 5e11, "fundamentalsSource": "screener.in", "quoteSource": "nseindia.com"}


@pytest.fixture
def client(monkeypatch, tmp_path):
    def loopback_only(sock, addr):
        # the test client's event loop talks to itself over a local socket
        # pair (Windows); every real network address stays blocked
        if isinstance(addr, tuple) and addr[0] in ("127.0.0.1", "::1"):
            return _REAL_CONNECT(sock, addr)
        raise OSError(f"network blocked in tests: {addr}")
    monkeypatch.setattr(socket.socket, "connect", loopback_only)
    frame = make_frame(trend(300))
    calls = []

    def load_stock(ticker, period, cross=None, name=""):
        calls.append((ticker, period))
        return {"data": frame, "info": dict(INFO), "news": [{"title": "Demo bags order worth Rs 500 crore",
                                                              "link": "https://x", "publisher": "PTI"}],
                "bench": None, "score_data": frame,
                "meta": {"mode": "live", "fetched_at": time.time(), "price_src": "nseindia.com",
                         "fund_src": "screener.in", "last_bar": frame.index[-1]}}
    monkeypatch.setattr(api, "load_stock", load_stock)
    monkeypatch.setattr(api, "load_sector_stats", lambda: None)
    monkeypatch.setattr(config, "CACHE_DIR", str(tmp_path))   # scan_store reads config.CACHE_DIR
    monkeypatch.setitem(api._state, "db", DB)
    monkeypatch.setitem(api._state, "cross", {})
    api._STOCKS.clear()
    c = TestClient(api.app)
    c.calls = calls
    yield c
    api._STOCKS.clear()


def strict_json(resp):
    """Parse like a browser does: NaN / Infinity are not JSON."""
    def bad(token):
        raise AssertionError(f"non-JSON number {token} in the response")
    return json.loads(resp.text, parse_constant=bad)


def test_search_ranks_and_is_cacheable(client):
    r = client.get("/api/search", params={"q": "appl"})
    assert r.status_code == 200 and "s-maxage" in r.headers["cache-control"]
    assert [row["ticker"] for row in strict_json(r)][:2] == ["AAPL", "APLD"]


def test_bad_ticker_and_period_rejected(client):
    assert client.get("/api/stock/..%2F..%2Fetc").status_code in (400, 404)
    assert client.get("/api/stock/" + "X" * 30).status_code == 400
    assert client.get("/api/stock/AAPL", params={"period": "10y"}).status_code == 400


def test_stock_has_every_tab_and_valid_json(client):
    r = client.get("/api/stock/DEMO")          # bare Indian name -> its NSE listing
    d = strict_json(r)
    assert d["ticker"] == "DEMO.NS" and d["currency"] == "Rs" and d["name"] == "Demo Industries Ltd"
    assert len(d["chart"]["t"]) == len(d["chart"]["c"]) == 300 and d["chart"]["sma200"][-1] is not None
    assert [c[0] for c in d["cards"]][:2] == ["Current Price", "Change"]
    assert d["scores"]["rating"] in ("STRONG", "POSITIVE", "NEUTRAL", "WEAK")
    assert 0 <= d["scores"]["overall"] <= 100 and d["scores"]["fund"]["details"]
    assert any(cat["category"] == "Valuation" for cat in d["fundamentals"])
    assert d["technical"]["sma"] and d["news"][0]["title"].startswith("Demo")
    assert "LIVE" in d["freshness_utc"] and "s-maxage" in r.headers["cache-control"]
    client.get("/api/stock/DEMO.NS")
    assert client.calls == [("DEMO.NS", "1y")], "a second request reuses the in-memory copy"


def test_forecast(client):
    d = strict_json(client.get("/api/forecast/DEMO.NS", params={"days": 30}))
    assert len(d["dates"]) == len(d["median"]) == 30 and d["lower_95"][-1] <= d["median"][-1] <= d["upper_95"][-1]
    assert client.get("/api/forecast/DEMO.NS", params={"days": 999}).status_code == 400


def test_ai_local_and_visitor_key_never_echoed(client, monkeypatch):
    r = client.post("/api/ai-summary", json={"ticker": "DEMO.NS"})
    assert r.status_code == 200 and "local engine" in r.json()["text"] and r.headers["cache-control"] == "no-store"
    assert "Fundamental" in client.post("/api/chat", json={"ticker": "DEMO.NS", "question": "Is it a good score?"}).json()["answer"]
    seen = {}
    monkeypatch.setattr("stock_analyzer.ai.llm_complete",
                        lambda settings, system, prompt, max_tokens=1024: seen.update(settings) or "LLM says hi")
    r = client.post("/api/chat", json={"ticker": "DEMO.NS", "question": "why?", "provider": "openai",
                                       "key": "sk-VISITOR-SECRET"})
    assert r.json()["answer"] == "LLM says hi" and seen["openai_key"] == "sk-VISITOR-SECRET"
    assert "sk-VISITOR-SECRET" not in r.text
    assert client.post("/api/chat", json={"ticker": "DEMO.NS", "question": "x" * 501}).status_code == 422


def test_quotes_capped(client, monkeypatch):
    monkeypatch.setattr(api, "fetch_watchlist_quotes", lambda tickers, cross=None: {t: (10.0, 1.5) for t in tickers})
    d = strict_json(client.get("/api/quotes", params={"symbols": "AAPL,DEMO.NS,AAPL"}))
    assert d == {"AAPL": {"price": 10.0, "pct": 1.5}, "DEMO.NS": {"price": 10.0, "pct": 1.5}}
    many = ",".join(f"T{i}" for i in range(51))
    assert client.get("/api/quotes", params={"symbols": many}).status_code == 400


def test_shareholding_orders_home(client, monkeypatch):
    monkeypatch.setattr(api, "fetch_shareholding_us", lambda t: {"institutions": [{"name": "Blackrock"}], "funds": []})
    monkeypatch.setattr(api, "fetch_us_holder_history", lambda t, ow: {
        "h13f": {"holders": [{"name": "Blackrock", "cik": 1, "quarters": {
            "2026-06-30": {"shares": 110.0}, "2025-06-30": {"shares": 100.0}}}]}, "hfund": {}})
    assert strict_json(client.get("/api/shareholding/AAPL"))["kind"] == "US"
    r = client.get("/api/shareholding/AAPL/history")
    h = strict_json(r)
    assert h["one_year"]["inst"]["Blackrock"] == [110.0, 100.0, ""] and h["one_year"]["inst_total"] == [110.0, 100.0]
    assert "s-maxage=600," in r.headers["cache-control"], "no fund data = a failed source: not cached for 12 h"
    monkeypatch.setattr(api, "fetch_shareholding_us", lambda t: {})
    assert "s-maxage=300," in client.get("/api/shareholding/MSFT").headers["cache-control"]
    assert client.get("/api/shareholding/DEMO.NS/history").status_code == 400
    monkeypatch.setattr(api, "fetch_business_orders", lambda t, cross=None, meta=None: {"kind": "US", "ticker": t,
                                                                                        "name": meta["name"]})
    assert strict_json(client.get("/api/orders/AAPL"))["name"] == "Apple Inc."
    monkeypatch.setattr(api, "load_symbol_master_cache", lambda: {})
    monkeypatch.setattr(api, "home_universe", lambda m: (["AAPL"], ["DEMO.NS"], "US 1", "India 1"))
    monkeypatch.setattr(api.MarketScanner, "get_indices", staticmethod(lambda: {"S&P 500": {"price": 6500.0}}))
    monkeypatch.setattr(api.MarketScanner, "scan_market", staticmethod(lambda tickers, name="", batch_size=12: [
        {"ticker": t, "price": 10.0, "change": 0.1, "change_pct": 1.0, "volume": 5.0, "turnover": 50.0}
        for t in tickers]))
    d = strict_json(client.get("/api/home"))
    assert d["us"]["gainers"][0]["ticker"] == "AAPL" and set(d["clocks"]) == {"NYSE", "NSE"}


def test_top20_and_pdfs(client):
    assert strict_json(client.get("/api/top20"))["scan"] == {}
    assert client.get("/api/top20.pdf").status_code == 404
    rows = [dict(ticker=f"T{i}", company=f"Co {i}", market="US", price="$10.00", fundamental=80 - i,
                 fundamental_adj=75 - i, technical=70, momentum=60, risk=65, beta=1.1, beta_pct=40,
                 combined=74 - i, coverage=0.9) for i in range(5)]
    scan_store.save_last_scan(scan_store.make_snapshot(rows, market="all", total_scored=900))
    d = strict_json(client.get("/api/top20"))
    assert len(d["scan"]["rows"]) == 5 and d["positive_min"] == 55
    pdf = client.get("/api/top20.pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and pdf.headers["content-type"] == "application/pdf"
    rep = client.get("/api/report/DEMO.NS.pdf")
    assert rep.status_code == 200 and rep.content.startswith(b"%PDF")


def test_server_imports_without_tkinter():
    """Vercel's Python has no Tk: the API must import with tkinter missing."""
    code = ("import sys; sys.modules['tkinter'] = None; sys.modules['customtkinter'] = None; "
            "import stock_analyzer.web.api as a; print(len(a.app.routes))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-1500:]
