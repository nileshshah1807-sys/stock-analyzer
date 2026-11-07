"""Shareholding: screener.in pattern (India), Yahoo ownership + SEC 13F history
(US), SEC contact. Ported from samples/e2e_shareholding.py plus the bug-fix
regression checks."""
import io
import json
import time
import types
import urllib.request

import pytest

from stock_analyzer.sources import sec, shareholding
from stock_analyzer.ui.shareholding_tab import ShareholdingMixin

PATTERN_HTML = """
<section id="shareholding"><table>
<tr><td></td><td>Sep 2024</td><td>Dec 2024</td><td>Mar 2025</td><td>Jun 2025</td></tr>
<tr><td>Promoters&nbsp;+</td><td>50.27%</td><td>50.30%</td><td>50.10%</td><td>49.95%</td></tr>
<tr><td>FIIs&nbsp;+</td><td>22.60%</td><td>22.13%</td><td>21.00%</td><td>20.50%</td></tr>
<tr><td>DIIs&nbsp;+</td><td>15.99%</td><td>16.59%</td><td>17.30%</td><td>18.10%</td></tr>
<tr><td>Government&nbsp;+</td><td>0.17%</td><td>0.18%</td><td>0.17%</td><td>0.17%</td></tr>
<tr><td>Public&nbsp;+</td><td>10.98%</td><td>10.80%</td><td>11.43%</td><td>11.28%</td></tr>
<tr><td>No. of Shareholders</td><td>36,98,648</td><td>36,13,814</td><td>47,14,959</td><td>47,65,728</td></tr>
</table></section>"""


@pytest.fixture
def screener(monkeypatch):
    monkeypatch.setattr(shareholding, "_http_get", lambda url, **k: PATTERN_HTML)


def test_screener_pattern_parsed(screener):
    out = shareholding.fetch_shareholding_india("RELIANCE.NS")
    assert out["quarters"] == ["Sep 2024", "Dec 2024", "Mar 2025", "Jun 2025"]
    r = out["rows"]
    assert r["promoters"] == [50.27, 50.30, 50.10, 49.95]
    assert r["fii"][-1] == 20.50 and r["dii"][-1] == 18.10 and r["public"][0] == 10.98
    assert out["holders"][-1] == 4765728 and "RELIANCE" in out["source"]
    assert abs((r["fii"][-1] - r["fii"][-4]) - (-2.10)) < 0.01


def test_ticker_resolution_and_guards(screener):
    f = shareholding.fetch_shareholding_india
    assert f("500325.BO", {"bse_to_nse": {"500325": "RELIANCE"}})["symbol"] == "RELIANCE"
    assert f("590001.BO")["symbol"] == "590001", "BSE-only scrip: screener is asked by scrip code"
    assert f("") == {} and f("BAD TICKER!!") == {}


class OwnershipOpener:
    def open(self, req, timeout=20):
        return io.BytesIO(json.dumps({"quoteSummary": {"result": [{
            "majorHoldersBreakdown": {"insidersPercentHeld": {"fmt": "4.01%"},
                                      "institutionsPercentHeld": {"fmt": "71.54%"},
                                      "institutionsFloatPercentHeld": {"fmt": "74.53%"},
                                      "institutionsCount": {"fmt": "7.7k"}},
            "institutionOwnership": {"ownershipList": [
                {"organization": "Blackrock", "pctHeld": {"fmt": "8.06%"}, "pctChange": {"fmt": "0.85%"},
                 "reportDate": {"fmt": "2026-06-30"}}]},
            "fundOwnership": {"ownershipList": [
                {"organization": "Vanguard TSM", "pctHeld": {"fmt": "3.03%"}, "reportDate": {"fmt": "2026-06-30"}}]},
            "insiderHolders": {"holders": []},
            "netSharePurchaseActivity": {"totalInsiderShares": {"raw": 940}},
            "insiderTransactions": {"transactions": [
                _tx(10, 100, "Sale at price 220.00 per share."), _tx(20, 40, "Purchase at price 150.00 per share."),
                _tx(30, 1000, "Stock Award(Grant) at price 0.00 per share."),
                _tx(400, 500, "Sale at price 90.00 per share.")]}}], "error": None}}).encode())


def _tx(days_ago, shares, text):
    return {"startDate": {"raw": int(time.time()) - days_ago * 86400}, "shares": {"raw": shares},
            "transactionText": text}


def test_us_ownership_parser(monkeypatch):
    monkeypatch.setattr(shareholding, "_yahoo_quote_session", lambda force=False: (OwnershipOpener(), "CRUMB"))
    us = shareholding.fetch_shareholding_us("NVDA")
    assert us["insiders_pct"] == "4.01%" and us["institutions_pct"] == "71.54%"
    assert us["institutions"][0]["name"] == "Blackrock" and us["institutions"][0]["change"] == "0.85%"
    assert us["institutions"][0]["date"] == "2026-06-30" and us["funds"][0]["pct"] == "3.03%"
    # last 365d: sold 100, bought 40 (award + 400-day-old sale ignored) -> -60 on a 1000-share base
    assert us["insiders_1y"] == "-6.00%"


def test_dead_yahoo_session_returns_empty_not_typeerror(monkeypatch):
    monkeypatch.setattr(shareholding, "_yahoo_quote_session", lambda force=False: (None, None))
    assert shareholding.fetch_shareholding_us("NVDA") == {}


def test_shareholding_thread_survives_fetch_errors(monkeypatch):
    calls, rendered = [], []
    fake = types.SimpleNamespace(after=lambda ms, fn: calls.append(fn),
                                 _render_shareholding=lambda t, k, o: rendered.append((t, k, o)))
    import stock_analyzer.ui.shareholding_tab as tab
    monkeypatch.setattr(tab, "fetch_shareholding_us", lambda t: (_ for _ in ()).throw(RuntimeError("boom")))
    ShareholdingMixin._shareholding_thread(fake, "NVDA")
    calls[0]()
    assert rendered == [("NVDA", "US", {})], "used to die with UnboundLocalError and hang on 'Fetching...'"


def test_tab_click_autoloads_current_stock_once():
    fetched = []
    fake = types.SimpleNamespace(current_ticker="NVDA", sh_var=types.SimpleNamespace(set=lambda v: None))
    fake._fetch_shareholding = lambda: fetched.append(fake.current_ticker)
    for _ in range(3):
        ShareholdingMixin._shareholding_autoload(fake)
    fake.current_ticker = "AAPL"
    ShareholdingMixin._shareholding_autoload(fake)
    assert fetched == ["NVDA", "AAPL"], "one click loads; revisits don't refetch or clobber a typed ticker"


def test_us_history_loads_without_button(monkeypatch):
    seen, rendered = {}, []
    monkeypatch.setattr(shareholding, "fetch_us_13f_history",
                        lambda t, names, max_managers=8: seen.update(names=names) or {"cusip": "67066G104"})
    monkeypatch.setattr(shareholding, "fetch_us_fund_1y", lambda cusip, names: seen.update(cusip=cusip, funds=names) or {"F": 1})
    fake = types.SimpleNamespace(after=lambda ms, fn: fn(), _sh_req="NVDA",
                                 _render_shareholding=lambda t, k, o: rendered.append(o))
    ow = {"institutions": [{"name": "Blackrock"}], "funds": [{"name": "Vanguard TSM"}]}
    ShareholdingMixin._shareholding_us_history(fake, "NVDA", ow)
    assert seen == {"names": ["Blackrock"], "cusip": "67066G104", "funds": ["Vanguard TSM"]}, \
        "fund names must not be matched to their parent's 13F"
    assert rendered[0]["h13f"] == {"cusip": "67066G104"} and rendered[0]["hfund"] == {"F": 1} and "h13f" not in ow
    fake._sh_req = "AAPL"                     # user moved on: a late NVDA result must not paint over AAPL
    ShareholdingMixin._shareholding_us_history(fake, "NVDA", ow)
    assert len(rendered) == 1


# ------------------------------------------------------------ 13F history
@pytest.mark.parametrize("name, cik", [("Vanguard Capital Management LLC", 102909), ("BlackRock Inc.", 2012383),
                                       ("FMR, LLC", 315066), ("iShares Trust - Core S&P 500 ETF", 2012383),
                                       ("State Street Corporation", 93751), ("CLUBSPORT GLOBAL", None),
                                       ("Random Boutique LP", None)])
def test_manager_name_to_cik(name, cik):
    assert shareholding._manager_cik_for(name) == cik


def test_manager_ciks_and_modes():
    assert shareholding._manager_ciks_for("BlackRock Inc.") == [2012383, 1364742]
    assert shareholding._manager_mode_for("VANGUARD GROUP INC") == "nt"
    assert shareholding._manager_mode_for("BlackRock Inc.") == "first" == shareholding._manager_mode_for("FMR, LLC")


def _rows(*rs):
    return json.dumps({"data": list(rs)}).encode()


def _row(per, slug, val, sh, filed):
    return [[per, slug], val, 4.2, sh, None, filed, [int(per[:4]), (int(per[5:7]) + 2) // 3]]


def _idx(fn):
    return json.dumps({"directory": {"item": [{"name": "primary_doc.xml"}, {"name": fn}]}}).encode()


def _xml(*rows):
    body = "".join(f"<infoTable><cusip>{c}</cusip><shrsOrPrnAmt><sshPrnamt>{s}</sshPrnamt></shrsOrPrnAmt></infoTable>"
                   for c, s in rows)
    return ("<?xml version='1.0'?><informationTable xmlns='http://www.sec.gov/edgar/document/thirteenf/"
            "informationtable'>" + body + "</informationTable>").encode()


E = "https://www.sec.gov/Archives/edgar/data"
STUB = {
    "https://13f.info/search/autocomplete?q=NVDA": "".join(   # the site's HTML drop-down, a lookalike ETF first
        f'<a href="/cusip/{c}">\n <div class="px-3">\n  <div class="text-xl">\n   {label}\n  </div>\n'
        f'  <div class="text-base">{c} - COM</div>\n </div>\n</a>\n'
        for c, label in (("38747R827", "NVDL - GraniteShares 2x Long NVDA"),
                         ("67066G104", "NVDA - NVIDIA Corporation &amp; Co"))).encode(),
    "https://13f.info/data/manager/0002012383/cusip/67066G104": _rows(
        _row("2026-06-30", "a-q2", 10, 1000, "2026-08-10"), _row("2026-06-30", "a-q2", 5, 500, "2026-08-10"),
        _row("2026-03-31", "a-q1", 9, 1400, "2026-05-08"), _row("2025-12-31", "a-q4", 8, 1300, "2026-01-30"),
        _row("2025-12-31", "a-q4-restated", 8, 1350, "2026-02-06"), _row("2025-09-30", "a-q3", 7, 1200, "2025-11-05")),
    "https://13f.info/data/manager/0001364742/cusip/67066G104": _rows(_row("2025-06-30", "old-q2", 6, 1100, "2025-08-08")),
    "https://13f.info/data/manager/0000093751/cusip/67066G104": _rows(
        _row("2025-12-31", "s-q4", 5, 900, "2026-02-10"), _row("2025-09-30", "s-q3", 5, 850, "2025-11-10")),
    "https://13f.info/data/manager/0000895421/cusip/67066G104": _rows(
        _row("2026-06-30", "m-q2", 4, 400, "2026-08-10"), _row("2025-12-31", "m-q4", 4, 380, "2026-02-04"),
        _row("2025-09-30", "m-q3", 4, 375, "2025-11-05")),
    "https://13f.info/data/manager/0000102909/cusip/67066G104": _rows(
        _row("2025-12-31", "v-q4", 9, 2000, "2026-01-29"), _row("2025-09-30", "v-q3", 9, 1950, "2025-10-30"),
        _row("2025-03-31", "v-q1", 9, 1900, "2025-04-29")),
    "https://13f.info/data/manager/0002100119/cusip/67066G104": _rows(_row("2026-03-31", "vc-q1", 1, 60, "2026-05-10")),
    "https://13f.info/data/manager/0001680208/cusip/67066G104": _rows(
        _row("2026-03-31", "c1-q1", 1, 100, "2026-05-10"), _row("2025-12-31", "c1-q4", 1, 3, "2026-02-01")),
    "https://13f.info/data/manager/0001811242/cusip/67066G104": _rows(_row("2026-03-31", "c2-q1", 1, 50, "2026-05-10")),
    "https://data.sec.gov/submissions/CIK0000093751.json": json.dumps({"filings": {"recent": {
        "form": ["13F-HR", "13F-HR", "SC 13G"], "reportDate": ["2026-06-30", "2026-03-31", "2025-01-01"],
        "accessionNumber": ["0000093751-26-000222", "0000093751-26-000111", "x"]}}}).encode(),
    "https://data.sec.gov/submissions/CIK0000895421.json": json.dumps({"filings": {"recent": {
        "form": ["13F-HR"], "reportDate": ["2026-03-31"], "accessionNumber": ["0000895421-26-000333"]}}}).encode(),
    f"{E}/93751/000009375126000222/index.json": _idx("info.xml"),
    f"{E}/93751/000009375126000222/info.xml": _xml(("67066G104", 950), ("XXXXXXXX1", 5)),
    f"{E}/93751/000009375126000111/index.json": _idx("info.xml"),
    f"{E}/93751/000009375126000111/info.xml": _xml(("67066G104", 930)),
    f"{E}/895421/000089542126000333/index.json": _idx("info.xml"),
    f"{E}/895421/000089542126000333/info.xml": (   # namespace-PREFIXED document
        "<?xml version='1.0'?><n1:informationTable><n1:infoTable><n1:cusip>67066G104</n1:cusip>"
        "<n1:shrsOrPrnAmt><n1:sshPrnamt>390</n1:sshPrnamt></n1:shrsOrPrnAmt></n1:infoTable>"
        "<n1:infoTable><n1:cusip>594918104</n1:cusip><n1:shrsOrPrnAmt><n1:sshPrnamt>99</n1:sshPrnamt>"
        "</n1:shrsOrPrnAmt></n1:infoTable></n1:informationTable>").encode()}
HOLDERS = ["BlackRock Inc.", "State Street Corporation", "Morgan Stanley", "Vanguard Group Inc"]


@pytest.fixture
def edgar(monkeypatch):
    turns = {"n": 0}

    def urlopen(req, timeout=25):
        turns["n"] += 1
        return io.BytesIO(STUB.get(getattr(req, "full_url", str(req)), b""))
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(shareholding, "time", types.SimpleNamespace(sleep=lambda *a: None, time=time.time))
    shareholding._SH_13F_CACHE.clear()
    yield turns
    shareholding._SH_13F_CACHE.clear()


def test_13f_quarter_history(edgar):
    res = shareholding.fetch_us_13f_history("NVDA", HOLDERS, max_managers=4)
    assert res["cusip"] == "67066G104"
    h = {x["name"]: x for x in res["holders"]}
    assert len(h) == 4 and res["skipped"] == []
    blk = h["BlackRock Inc."]["quarters"]
    assert blk["2026-06-30"]["shares"] == 1500, "same-filing share-class rows are summed"
    assert blk["2025-12-31"]["shares"] == 1350, "a restatement replaces the original, no double count"
    assert blk["2025-06-30"]["shares"] == 1100 and h["BlackRock Inc."]["ciks"] == [2012383, 1364742]
    assert blk["2026-06-30"]["value_k"] == 15
    ss = h["State Street Corporation"]["quarters"]
    assert ss["2026-06-30"]["shares"] == 950 and ss["2026-03-31"]["shares"] == 930, "EDGAR top-up"
    assert res["stale"] == ["Vanguard Group Inc"]
    assert h["Morgan Stanley"]["quarters"]["2026-03-31"]["shares"] == 390, "mid-window gap from EDGAR"
    vg = h["Vanguard Group Inc"]["quarters"]
    assert (vg["2026-03-31"]["shares"], vg["2025-12-31"]["shares"], vg["2025-09-30"]["shares"]) == (210, 2000, 1950)
    assert res["periods"][:4] == ["2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30"]


def test_13f_subsidiary_row_is_its_own_filings_with_the_group_1y(edgar):
    """Yahoo lists Vanguard Capital Management by itself: its row is its own
    13F (60 shares), not the whole group's 210; its 1Y is the group's, since a
    year ago the parent filed for every Vanguard company together."""
    res = shareholding.fetch_us_13f_history("NVDA", ["Vanguard Capital Management LLC"])
    (h,) = res["holders"]
    assert h["cik"] == 2100119 and h["quarters"] == {"2026-03-31": {"value_k": 1.0, "shares": 60.0}}
    y = shareholding.us_one_year({"h13f": res})
    assert y["inst"]["Vanguard Capital Management LLC"] == (210.0, 1900.0, " (group)")
    assert y["inst_total"] == (210.0, 1900.0)


def test_13f_cusip_from_sec_when_the_search_fails(edgar, monkeypatch):
    monkeypatch.delitem(STUB, "https://13f.info/search/autocomplete?q=NVDA")   # search gone / changed
    monkeypatch.setattr(shareholding, "sec_cusip", lambda t: "67066G104" if t == "NVDA" else None)
    res = shareholding.fetch_us_13f_history("NVDA", ["Morgan Stanley"])
    assert res["cusip"] == "67066G104" and res["holders"][0]["quarters"]["2026-06-30"]["shares"] == 400


def test_sec_cusip_reads_13g_about_this_company_only(monkeypatch):
    def form(issuer, *cusips):
        return (f"<edgarSubmission><issuerInfo><issuerCik>{issuer:010d}</issuerCik><issuerCusips>"
                + "".join(f"<issuerCusipNumber>{c}</issuerCusipNumber>" for c in cusips)
                + "</issuerCusips></issuerInfo></edgarSubmission>").encode()

    def sub(rows):
        return json.dumps({"filings": {"recent": {"form": [r[0] for r in rows], "accessionNumber": [r[1] for r in rows],
                                                  "primaryDocument": [r[2] for r in rows]}}}).encode()
    x = "xslSCHEDULE_13G_X02/primary_doc.xml"
    a = "https://www.sec.gov/Archives/edgar/data"
    pages = {
        "https://data.sec.gov/submissions/CIK0001045810.json": sub([
            ("SCHEDULE 13G", "0001-26-1", x), ("SC 13G/A", "0001-24-9", "old.htm"), ("SCHEDULE 13G/A", "0001-26-2", x)]),
        f"{a}/1045810/0001261/primary_doc.xml": form(920760, "526057104"),     # a 13G NVIDIA filed about Lennar
        f"{a}/1045810/0001262/primary_doc.xml": form(1045810, "67066G104"),
        "https://data.sec.gov/submissions/CIK0001652044.json": sub([
            ("SCHEDULE 13G", "0002-26-1", x), ("SCHEDULE 13G", "0002-26-2", x)]),
        f"{a}/1652044/0002261/primary_doc.xml": form(1652044, "02079K305"),
        f"{a}/1652044/0002262/primary_doc.xml": form(1652044, "02079K107")}
    monkeypatch.setattr(sec, "_sec_cik_map", lambda: {"NVDA": 1045810, "GOOGL": 1652044})
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=20: io.BytesIO(pages.get(req.full_url, b"")))
    monkeypatch.setattr(sec.time, "sleep", lambda s: None)
    assert sec.sec_cusip("NVDA") == "67066G104", "the form about another company is skipped"
    assert sec.sec_cusip("GOOGL") is None, "two share classes: no guess"
    assert sec.sec_cusip("ZZZZ") is None


def test_13f_cache_and_guards(edgar):
    res = shareholding.fetch_us_13f_history("NVDA", HOLDERS, max_managers=4)
    n = edgar["n"]
    assert shareholding.fetch_us_13f_history("NVDA", HOLDERS, max_managers=4) == res and edgar["n"] == n
    assert shareholding.fetch_us_13f_history("", ["x"]) == {} and shareholding.fetch_us_13f_history("NVDA", []) == {}


# ------------------------------------------------------------ fund 1Y (N-PORT)
SERIES_CSV = ("﻿Reporting File Number,CIK Number,Entity Name,Entity Org Type,Series ID,Series Name,Class ID\r\n"
              "811-02652,0000036405,VANGUARD INDEX FUNDS,30,S000002848,Vanguard Total Stock Market Index Fund,C1\r\n"
              "811-02652,0000036405,VANGUARD INDEX FUNDS,30,S000002848,Vanguard Total Stock Market Index Fund,C2\r\n"
              "811-1,0000000001,TRUST A,30,S000000001,Growth Index Fund,C3\r\n"
              "811-2,0000000002,TRUST B,30,S000000002,Growth Index Fund,C4\r\n"
              "811-3,0000000003,AMERICAN FUNDS,30,S000009228,Growth Fund of America,C5\r\n")


def test_fund_series_map(monkeypatch, tmp_path):
    monkeypatch.setattr(shareholding, "CACHE_DIR", str(tmp_path))
    monkeypatch.setitem(shareholding._SH_SERIES_MAP, "map", {})
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=60: io.BytesIO(SERIES_CSV.encode()))
    m = shareholding._fund_series_map()
    k = shareholding._fund_key
    assert m[k("VANGUARD INDEX FUNDS-Vanguard Total Stock Market Index Fund")] == "S000002848"
    assert m[k("Growth Fund of America")] == "S000009228"
    assert m[k("Growth Index Fund")] is None, "a bare series name two trusts share is ambiguous"
    assert m[k("TRUST B-Growth Index Fund")] == "S000000002"
    assert (tmp_path / "sec_fund_series.json").exists()


def _atom(*filings):
    return "".join(f"<entry><content><accession-number>{a}</accession-number><filing-date>{d}</filing-date>"
                   f"<filing-href>{E}/1/{a}/{a}-index.htm</filing-href><filing-type>{t}</filing-type></content></entry>"
                   for a, d, t in filings).encode()


def _nport(period, *holdings):
    body = "".join(f"<invstOrSec><name>x</name><cusip>{c}</cusip><balance>{b}</balance><units>NS</units></invstOrSec>"
                   for c, b in holdings)
    return f"<edgarSubmission><genInfo><repPdDate>{period}</repPdDate></genInfo>{body}</edgarSubmission>".encode()


B = "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={}&type=NPORT-P&dateb=&owner=include&count=12&output=atom"
FUND_STUB = {
    B.format("S1"): _atom(("n4", "2026-08-28", "NPORT-P"), ("n3", "2026-05-28", "NPORT-P"),
                          ("n2a", "2025-09-02", "NPORT-P/A"), ("n1", "2025-08-27", "NPORT-P"),
                          ("n0", "2024-08-27", "NPORT-P")),
    f"{E}/1/n4/primary_doc.xml": _nport("2026-06-30", ("67066G104", "700.0"), ("594918104", "5")),
    f"{E}/1/n1/primary_doc.xml": _nport("2025-06-30", ("67066G104", "500.0"), ("67066G104", "100.0")),
    B.format("S2"): _atom(("m2", "2026-08-28", "NPORT-P"), ("m1", "2026-02-27", "NPORT-P")),
    f"{E}/1/m2/primary_doc.xml": _nport("2026-06-30", ("67066G104", "50")),
    f"{E}/1/m1/primary_doc.xml": _nport("2025-12-31", ("594918104", "9"))}


def test_fund_1y_from_nport(monkeypatch):
    monkeypatch.setattr(shareholding, "_fund_series_map",
                        lambda: {"TRUSTFUNDA": "S1", "FUNDB": "S2", "AMBIG": None})
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda req, timeout=60: io.BytesIO(FUND_STUB.get(req.full_url, b"")))
    monkeypatch.setattr(shareholding, "time", types.SimpleNamespace(sleep=lambda *a: None, time=time.time))
    shareholding._SH_FUND_CACHE.clear()
    out = shareholding.fetch_us_fund_1y("67066G104", ["Trust-Fund A", "Other-Fund B", "Ambig", "Unknown"])
    assert out["Trust-Fund A"] == {"shares": 700.0, "date": "2026-06-30", "prior_shares": 600.0,
                                   "prior_date": "2025-06-30"}, "year-ago filing picked, amendment skipped, classes summed"
    assert out["Other-Fund B"]["prior_shares"] is None, "not held in the older filing = new position"
    assert set(out) == {"Trust-Fund A", "Other-Fund B"}
    assert shareholding.fetch_us_fund_1y("", ["x"]) == {} and shareholding.fetch_us_fund_1y("67066G104", []) == {}
    shareholding._SH_FUND_CACHE.clear()


# ------------------------------------------------------------ SEC contact
def test_sec_contact_validated_and_sent(monkeypatch):
    assert not sec.set_sec_contact("") and sec.SEC_CONTACT["ua"] == sec.SEC_DEFAULT_UA
    assert not sec.set_sec_contact("just a name")
    assert sec.set_sec_contact("Jane Doe jane.doe@example.org")
    sent = {}

    class R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"0": {"ticker": "LMT", "cik_str": 936468}}).encode()
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=30: (sent.update(ua=req.get_header("User-agent")), R())[1])
    monkeypatch.setitem(sec._SEC_TICKER_CIK_CACHE, "map", {})
    monkeypatch.setitem(sec._SEC_TICKER_CIK_CACHE, "ts", 0.0)
    try:
        assert sec._sec_cik_map().get("LMT") == 936468 and "jane.doe@example.org" in sent["ua"]
    finally:
        sec.set_sec_contact("")


@pytest.mark.live
def test_live_screener_pattern():
    lv = shareholding.fetch_shareholding_india("RELIANCE.NS")
    assert len(lv.get("quarters", [])) >= 4 and lv["rows"].get("promoters")
