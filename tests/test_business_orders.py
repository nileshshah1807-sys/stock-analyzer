"""Business Orders: Indian order-win announcements (bseindia / nseindia /
stockscans), filing-PDF amounts, order-book figures from transcripts, US SEC
backlog and usaspending awards. Ported from samples/e2e_business_orders.py
(offline sections) plus the NSE-date regression check."""
import io
import json
import types
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

import pytest

from stock_analyzer.sources import orders
from stock_analyzer.utils import _fmt_market_cap


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(orders, "time", types.SimpleNamespace(sleep=lambda *a: None, time=__import__("time").time))


# ------------------------------------------------------------ parsing helpers
@pytest.mark.parametrize("head, cr", [("BEL bags order worth Rs 1,200 crore from MoD", 1200.0),
                                      ("Company wins Rs 45 million contract", 4.5),
                                      ("Secures Rs 2.5 billion order", 250.0),
                                      ("receives Letter of Award for INR 900.5 lakhs", 9.005),
                                      ("Order of Rs.1,234.50 Cr. received", 1234.5)])
def test_inr_amount_parsing(head, cr):
    assert abs(orders._inr_amount_cr(head)[0] - cr) < 1e-9


def test_inr_amount_absent():
    assert orders._inr_amount_cr("Announcement under Regulation 30 - no value mentioned") is None
    assert orders._inr_amount_cr("") is None and orders._inr_amount_cr(None) is None


def test_market_cap_labels():
    assert _fmt_market_cap(3.19e12, False) == "$3.19T" and _fmt_market_cap(121229770752, False) == "$121.23B"
    assert _fmt_market_cap(2.5e9, False) == "$2.50B" and _fmt_market_cap(4.2e8, False) == "$420.0M"
    assert _fmt_market_cap(1.77e12, True) == "Rs1,77,000 Cr" and _fmt_market_cap(5e5, True) == "Rs5.0 lakh"
    assert _fmt_market_cap(16007640054253.8, True) == "Rs16,00,764 Cr", "crores with Indian digit grouping"
    assert _fmt_market_cap(None, False) == "N/A" == _fmt_market_cap(0, True)


# ------------------------------------------------------------ BSE announcement feed
def _ann(head, dt, att):
    return {"NEWSSUB": head, "DissemDT": dt, "ATTACHMENTNAME": att, "CATEGORYNAME": "",
            "SLONGNAME": "Bharat Electronics Ltd"}


# dates relative to today: the feed keeps 180 days and links filings older
# than 60 days to AttachHis (fixed dates broke the test - and the .exe build -
# once they aged past those limits)
def _ago(days):
    return (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")


W1, W2, W3 = _ago(20), _ago(30), _ago(100)
P1 = [_ann(f"Outcome of Board Meeting {i}", f"{_ago(10 + i % 10)}T10:00:00.0", f"a{i}.pdf") for i in range(48)] + \
     [_ann("Shareholding Pattern", f"{_ago(11)}T10:00:00.0", "a2.pdf"),
      _ann("NCLT court order case updates", f"{_ago(12)}T10:00:00.0", "a3.pdf")]
P2 = [_ann("Announcement under Regulation 30 (LODR)-Award_of_Order_Receipt_of_Order", f"{W1}T18:16:30.833", "w1.pdf"),
      _ann("Announcement under Regulation 30 (LODR)-Award_of_Order_Receipt_of_Order", f"{W2}T18:30:08.237", "w2.pdf"),
      _ann("BEL bags order worth Rs 1,200 crore from MoD", f"{W3}T09:00:00.0", "w3.pdf"),
      _ann("Order imposed by SEBI adjudication officer - penalty", f"{_ago(130)}T09:00:00.0", "x1.pdf")]


@pytest.fixture
def bse_feed(monkeypatch):
    calls = {"n": 0}

    def http(url, **k):
        calls["n"] += 1
        return json.dumps({"Table": P1 if "pageno=1" in url else P2, "Table1": [{"ROWCNT": len(P1) + len(P2)}]})
    monkeypatch.setattr(orders, "_http_get", http)
    monkeypatch.setattr(orders, "_pdf_amount_cr", lambda url: None)
    monkeypatch.setattr(orders, "fetch_order_announcements_stockscans", lambda sym, days_back=180: [])
    return calls


def test_bse_feed_pages_dedupe_and_excludes(bse_feed):
    rows, source = orders.fetch_order_announcements_india("500049.BO", days_back=180)
    assert bse_feed["n"] == 2, "page 2 is fetched even when page 1 had no wins"
    assert len(rows) == 3, "NCLT + SEBI-penalty excluded"
    tpl = [r for r in rows if "Award_of_Order" in r["headline"]]
    assert len(tpl) == 2 and tpl[0]["date"].startswith(W1) and tpl[1]["date"].startswith(W2)
    amt = [r for r in rows if r.get("amount_cr")]
    assert len(amt) == 1 and amt[0]["amount_cr"] == 1200.0 and "1,200" in amt[0]["amount_txt"]
    assert "amount_src" not in amt[0] and all(r["pdf"].endswith(".pdf") for r in rows)
    by_age = {r["date"][:10]: r["pdf"] for r in rows}
    assert "AttachLive" in by_age[W1] and "AttachHis" in by_age[W3]
    assert "bseindia.com" in source and "500049" in source


def test_ns_ticker_uses_bse_twin(bse_feed):
    rows, src = orders.fetch_order_announcements_india("BEL.NS", cross={"nse_to_bse": {"BEL": "500049"}}, days_back=180)
    assert len(rows) == 3 and "bseindia.com" in src


def test_nse_only_listing_dates_cutoff_and_order(monkeypatch):
    now = datetime.now()
    rows = [{"desc": "ABC bags order worth Rs 500 crore", "sort_date": (now - timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S"),
             "attchmntFile": "a.pdf"},
            {"desc": "ABC receives work order Rs 20 crore", "an_dt": (now - timedelta(days=40)).strftime("%d-%b-%Y %H:%M:%S")},
            {"desc": "ABC secures purchase order", "dt": (now - timedelta(days=10)).strftime("%d%m%Y%H%M%S")},
            {"desc": "ABC wins contract Rs 90 crore", "an_dt": (now - timedelta(days=300)).strftime("%d-%b-%Y %H:%M:%S")}]

    class Opener:
        def open(self, req, timeout=15):
            return Resp(json.dumps(rows).encode())
    monkeypatch.setattr(orders, "_nse_quote_opener", lambda force=False: Opener())
    monkeypatch.setattr(orders, "fetch_order_announcements_stockscans", lambda s, d=180: [])
    out, _ = orders.fetch_order_announcements_india("ABC.NS", {}, days_back=120)
    heads = [r["headline"] for r in out]
    assert len(out) == 3 and not any("90 crore" in h for h in heads), "the 300-day-old row is outside 120d"
    dates = [r["date"] for r in out]
    assert dates == sorted(dates, reverse=True)
    for d in dates:
        datetime.strptime(d, "%Y-%m-%d %H:%M")


# ------------------------------------------------------------ stockscans
def _ss(date, title, desc, url, created):
    return {"companyKey": "2298", "date": date, "title": title, "description": desc, "ssUrl": url,
            "createdAt": created, "name": "Bharat Electronics Ltd", "companyId": "NSE:BEL"}


AWARD = "Announcement under Regulation 30 (LODR)-Award_of_Order_Receipt_of_Order"
PRESS = "Announcement under Regulation 30 (LODR)-Press Release / Media Release"
UPD = "Announcement under Regulation 30 (LODR)-Updates"


def _ss_rows():
    today = datetime.now()
    d = lambda days: (today - timedelta(days=days)).strftime("%Y-%m-%d")
    w1 = _ss(d(30), AWARD, "Award of Order / Receipt of Order - Press Release - BEL receives orders worth Rs.730 Crore.",
             "w1.pdf", d(30) + "T15:42:28.924622")
    return {
        "order": [w1,
                  _ss(d(95), PRESS, "Press Release / Media Release - BEL receives orders worth Rs.1081 Crore.", "w2.pdf", d(95) + "T12:00:01.0"),
                  _ss(d(55), UPD, "General - We wish to inform that the Honble National Company Law Tribunal has passed an order in the matter.",
                      "x1.pdf", d(55) + "T10:00:00.0"),
                  _ss(d(54), "Announcement under Regulation 30 (LODR)-Board Meeting",
                      "Board Meeting intimation in order to consider fund raising.", "x2.pdf", d(54) + "T10:00:00.0"),
                  _ss(d(29), AWARD, "Award of Order - Company has received a Letter of Empanelment worth Rs. 353.89 Crores (inclusive of GST).",
                      "w4.pdf", d(29) + "T09:00:00.0"),
                  _ss(d(28), UPD, "Company has received a GST demand notice from the department for FY 2019-20.",
                      "x3.pdf", d(28) + "T09:00:00.0")],
        "award": [_ss(d(260), AWARD, "Award of Order - BEL receives orders worth Rs.500 Crore.", "old.pdf", d(260) + "T09:00:00.0"),
                  w1],
        "wins": [_ss(d(75), PRESS, "Press Release - BEL wins export order worth Rs. 300 crores from a friendly nation.",
                     "w3.pdf", d(75) + "T11:00:00.0")]}


def test_stockscans_parser(monkeypatch):
    data = _ss_rows()

    def urlopen(req, timeout=20):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(req.full_url).query).get("search", [""])[0]
        body = json.loads(req.data.decode())
        assert body["companyIds"] == ["NSE:BEL"] and body.get("offset", 0) % 30 == 0
        rows = data.get(q, []) if body["offset"] == 0 else []
        return Resp(json.dumps({"companyAnnouncements": rows, "offset": body["offset"], "limit": 30}).encode())
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    rows = orders.fetch_order_announcements_stockscans("BEL", days_back=120)
    assert len(rows) == 4, "NCLT + board meeting + GST notice dropped, dup merged, old row cut"
    assert any(r["amount_cr"] == 730.0 for r in rows) and any(r["amount_cr"] == 1081.0 for r in rows)
    assert any(abs((r["amount_cr"] or 0) - 353.89) < 1e-9 for r in rows), "'(inclusive of GST)' wins survive"
    assert not any("GST demand" in (r.get("summary") or "") for r in rows)
    assert all(r["title"] and r["summary"] and r["pdf"].startswith("https://stockscans-assets.s3") for r in rows)
    assert all(r["amount_src"] == "stockscans.in summary" for r in rows)


def test_stockscans_merge(monkeypatch):
    base = [{"date": "2026-08-26 15:39", "headline": AWARD, "category": "Company Update", "amount_cr": None,
             "amount_txt": None, "pdf": "https://www.bseindia.com/xml-data/corpfiling/AttachLive/u1.pdf"},
            {"date": "2026-05-05 12:00", "headline": AWARD, "category": "Company Update", "amount_cr": 1251.0,
             "amount_txt": "Rs 1,251 crore", "pdf": "https://www.bseindia.com/xml-data/corpfiling/AttachLive/u2.pdf"}]
    extra = [{"date": "2026-08-26 15:42", "headline": "BEL receives orders worth Rs.730 Crore.", "title": AWARD,
              "summary": "BEL receives orders worth Rs.730 Crore.", "category": "stockscans.in summary",
              "amount_cr": 730.0, "amount_txt": "Rs.730 Crore", "amount_src": "stockscans.in summary",
              "pdf": "https://stockscans-assets.s3.ap-south-1.amazonaws.com/company-docs/w1.pdf"},
             {"date": "2026-06-22 12:00", "headline": "BEL receives orders worth Rs.1081 Crore.", "title": PRESS,
              "summary": "BEL receives orders worth Rs.1081 Crore.", "category": "stockscans.in summary",
              "amount_cr": 1081.0, "amount_txt": "Rs.1081 Crore", "amount_src": "stockscans.in summary",
              "pdf": "https://stockscans-assets.s3.ap-south-1.amazonaws.com/company-docs/w2.pdf"}]
    monkeypatch.setattr(orders, "fetch_order_announcements_stockscans", lambda sym, days_back=180: extra)
    merged, n = orders._merge_stockscans_rows([dict(r) for r in base], "BEL", 180)
    assert n == 2 and len(merged) == 3
    r0 = merged[0]
    assert r0["amount_cr"] == 730.0 and r0["amount_src"] == "stockscans.in summary" and "bseindia" in r0["pdf"] and r0["summary"]
    kept = [r for r in merged if r["date"].startswith("2026-05-05")][0]
    assert kept["amount_cr"] == 1251.0 and kept.get("amount_src") is None
    monkeypatch.setattr(orders, "fetch_order_announcements_stockscans", lambda sym, days_back=180: 1 / 0)
    m2, n2 = orders._merge_stockscans_rows([dict(r) for r in base], "BEL", 180)
    assert n2 == 0 and [r["date"] for r in m2] == [r["date"] for r in base]


# ------------------------------------------------------------ filing PDFs
def test_pdf_amount_from_garbled_text_and_rotated_url(monkeypatch):
    def urlopen(req, timeout=25):
        url = req.full_url
        if "AttachLive" in url:
            raise OSError("404 gone")
        return Resp(b"%PDF-fake-bytes")
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(orders, "_pdf_text", lambda blob, max_pages=3: (
        "tot\n/\nTo\n,\ntor\n Pursuant to Regulation 30 ... BEL receives orders worth Rs\n.\n730\nCrore ... "
        "additional orders worth Rs\n.\n1\n,\n060\nCrore"))
    cr, txt, url = orders._pdf_amount_cr("https://www.bseindia.com/xml-data/corpfiling/AttachLive/w9.pdf")
    assert cr == 1060.0 and "AttachHis" in url, "largest figure wins; rotated archive copy used"
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=25: Resp(b"%PDF-fake"))
    monkeypatch.setattr(orders, "_pdf_text", lambda blob, max_pages=3: "no rupees here at all")
    assert orders._pdf_amount_cr("https://www.bseindia.com/xml-data/corpfiling/AttachLive/z.pdf") is None


# ------------------------------------------------------------ SEC backlog
CF = {"cik": 936468, "entityName": "LOCKHEED MARTIN CORP", "facts": {"us-gaap": {
    "RevenueRemainingPerformanceObligation": {"label": "RPO", "units": {"USD": [
        {"end": "2025-03-30", "val": 173000000000, "form": "10-Q", "fp": "Q1", "filed": "2025-04-22"},
        {"end": "2025-06-29", "val": 166500000000, "form": "10-Q", "fp": "Q2", "filed": "2025-07-22"},
        {"end": "2025-06-29", "val": 999999999, "form": "10-Q/A", "fp": "Q2", "filed": "2025-07-20"},
        {"end": "2025-12-31", "val": 193600000000, "form": "10-K", "fp": "FY", "filed": "2026-01-29"},
        {"end": "2026-03-29", "val": 186400000000, "form": "10-Q", "fp": "Q1", "filed": "2026-04-21"},
        {"end": "2026-06-28", "val": 230400000000, "form": "10-Q", "fp": "Q2", "filed": "2026-07-21"}]}},
    "RevenueRemainingPerformanceObligationPercentage": {"label": "RPO %", "units": {"USD/shares": [
        {"end": "2026-06-28", "val": 0.4, "form": "10-Q", "fp": "Q2", "filed": "2026-07-21"}]}}}}}


def test_us_backlog_series(monkeypatch):
    monkeypatch.setattr(orders, "_sec_cik_map", lambda: {"LMT": 936468, "FOO": 1})

    def urlopen(req, timeout=40):
        cik = int(req.full_url.split("CIK")[1][:10])
        return Resp(json.dumps({"facts": {"us-gaap": {}}} if cik == 1 else CF).encode())
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    b = orders.fetch_us_backlog("LMT")
    assert b["concept"] == "us-gaap:RevenueRemainingPerformanceObligation" and b["cik"] == 936468
    rows = b["backlog"]
    assert len(rows) == 5 and rows[0]["end"] == "2026-06-28" and rows[-1]["end"] == "2025-03-30"
    assert rows[0]["val"] == 230400000000 and rows[2]["form"] == "10-K"
    assert [r for r in rows if r["end"] == "2025-06-29"][0]["val"] == 166500000000, "later-filed wins"
    empty = orders.fetch_us_backlog("FOO")
    assert empty["backlog"] == [] and empty["concept"] is None and orders.fetch_us_backlog("")["backlog"] == []


# ------------------------------------------------------------ usaspending
def test_recipient_name_rules():
    mk, rm = orders._us_award_core, orders._us_recipient_matches
    assert mk("Lockheed Martin Corporation") == "LOCKHEED MARTIN" and mk("The Boeing Company") == "BOEING"
    assert mk("Apple Inc.") == "APPLE" and mk("Northrop Grumman Corporation") == "NORTHROP GRUMMAN"
    assert rm("LOCKHEED MARTIN CORPORATION", ["LOCKHEED MARTIN"]) and rm("LOCKHEED MARTIN GLOBAL, INC.", ["LOCKHEED MARTIN"])
    assert rm("THE BOEING COMPANY", ["BOEING"]) and rm("RAYTHEON COMPANY", ["RAYTHEON"])
    assert rm("RAYTHEON MISSILE SYSTEMS COMPANY", ["RAYTHEON"]) and rm("GENERAL DYNAMICS LAND SYSTEMS, INC.", ["GENERAL DYNAMICS"])
    assert rm("GENERAL DYNAMICS MISSION SYSTEMS, INC.", ["NORTHROP GRUMMAN"]) is False
    assert not rm("GENERAL ATOMICS AERONAUTICAL SYSTEMS, INC.", ["GENERAL DYNAMICS"])
    assert not rm("APPLE FORD, INC.", ["APPLE"]) and not rm("APPLE BLOSSOM COMMERCE LLC", ["APPLE"])
    assert not rm("AMAZING WEB SOLUTIONS LLC", ["AMAZON"]) and rm("APPLE INC", ["APPLE"])


def _award(i, aid, rec, start, amt, sub, desc, gid):
    return {"internal_id": i, "Award ID": aid, "Recipient Name": rec, "Start Date": start, "End Date": "2032-06-30",
            "Award Amount": amt, "Awarding Agency": "Department of Defense", "Awarding Sub Agency": sub,
            "Description": desc, "generated_internal_id": gid}


def test_usaspending_awards(monkeypatch):
    today = datetime.now()
    d = lambda days: (today - timedelta(days=days)).strftime("%Y-%m-%d")
    f22 = _award(1, "FA861123F0002", "LOCKHEED MARTIN CORPORATION", d(20), 314490639.33, "Department of the Air Force",
                 "F-22 SEE EMD PART B", "CONT_AWD_FA861123F0002_9700_FA861122D0001_9700")
    page = [f22,
            _award(2, "W58RGZ23C0001", "LOCKHEED MARTIN GLOBAL, INC.", d(60), 12500000.0, "Department of the Army",
                   "LOGISTICS SUPPORT SERVICES", "CONT_AWD_W58RGZ23C0001_9200_-NONE-_-NONE-"),
            _award(3, "FA770120C0009", "LOCKHEED LUMBER COMPANY", d(45), 999999999.0, "Department of the Navy",
                   "GENERIC FALSE-POSITIVE KEYWORD HIT", "CONT_AWD_FA770120C0009_9700_-NONE-_-NONE-"),
            dict(f22),
            _award(9, "FA861130F0007", "LOCKHEED MARTIN CORPORATION", "2030-06-30", 59300000.0,
                   "Department of the Air Force", "F-22 LONG HORIZON SUPPORT", "CONT_AWD_FA861130F0007_9700_-NONE-_-NONE-")]

    def urlopen(req, timeout=40):
        body = json.loads(req.data.decode())
        assert body["filters"]["recipient_search_text"] == ["LOCKHEED MARTIN CORPORATION"]
        assert body["filters"]["award_type_codes"] == ["A", "B", "C", "D"]
        return Resp(json.dumps({"results": page if body["page"] == 1 else [],
                                "page_metadata": {"hasNext": False}}).encode())
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    aw = orders.fetch_us_gov_contract_awards(["LOCKHEED MARTIN CORPORATION"], days_back=180)
    assert aw["count"] == 3 and abs(aw["total_usd"] - (314490639.33 + 12500000.0 + 59300000.0)) < 1e-6
    dates = [r["date"] for r in aw["rows"]]
    assert dates[0] == d(20) and dates[-1] == "2030-06-30", "future-dated awards sorted below current ones"
    assert "LOCKHEED MARTIN CORPORATION" in aw["matched_recipients"]
    assert aw["rows"][0]["agency"] == "Department of the Air Force"
    assert aw["rows"][0]["url"].startswith("https://www.usaspending.gov/award/CONT_AWD_")
    assert orders.fetch_us_gov_contract_awards([], 180)["rows"] == []


# ------------------------------------------------------------ order-book figures
def test_order_book_figure_extraction():
    heal, scan = orders._ob_heal, orders._ob_scan_amt
    fig, inf = orders._OB_FIG_PATS, orders._OB_INFLOW_PATS
    bel = heal("The order book position as on 1st July 202 6 is INR 72 , 258 crores "
               "and orders acquired in this quarter is INR 3 , 754 crore s")
    r = scan(fig, bel)
    assert r[0] == 72258.0 and "1st July 2026" in (r[1] or "") and scan(inf, bel)[0] == 3754.0
    hal = heal("Coming to order book. The order book of the company further im proved to INR2,54,538 crores against "
               "the previous year order b ook position of INR1,89,302 cr ores as on 1st April 2025. The export order "
               "book is around INR400 crores, and the development order book is around INR3,000 crores.")
    r = scan(fig, hal)
    assert r[0] == 254538.0 and r[1] is None, "company total, and the previous-year date does not attach"
    lt = heal("ORDER INFLOW ₹ 1080 bn 14% YoY Growth ORDER BOOK ₹ 7790 bn REVENUE ₹ 679 bn")
    assert abs(scan(fig, lt)[0] - 779000.0) < 1e-6 and abs(scan(inf, lt)[0] - 108000.0) < 1e-6
    assert abs(scan(fig, heal("the consolidated order book stood at Rs 5.64 lakh crore this year"))[0] - 564000.0) < 1e-9
    assert scan(fig, heal("Rs 5,770 crore order book for the full year ending capacity"))[0] == 5770.0
    for trap in ("Order Inflow 945 1080 14% Order Book 6128 7790 27% Revenue",
                 "we expect the order book to be strong going forward", "order intake grew 20% "):
        assert scan(fig, heal(trap)) is None


def test_concalls_parse_and_figure_from_pdf(monkeypatch):
    scr = ('<div class="documents concalls flex-column"><li> <div>Jul 2026</div>'
           '<a href="https://investors.larsentoubro.com/upload/L&amp;T-Earnings-Jul28-2026.pdf">PPT</a>'
           '<a href="https://www.bseindia.com/stockinfo/AnnPdfOpen.aspx?Pname=T1.pdf">Transcript</a></li>'
           '<li> <div>May 2026</div><a href="https://www.bseindia.com/stockinfo/AnnPdfOpen.aspx?Pname=T2.pdf">'
           'Transcript</a></li></div>')
    monkeypatch.setattr(orders, "_http_get", lambda url, **k: scr)
    trs = orders.fetch_screener_concall_transcripts("LT")
    assert trs[0][0] == "Jul 2026" and "AnnPdfOpen" in trs[0][1]
    assert trs[1] == ("May 2026", "https://www.bseindia.com/stockinfo/AnnPdfOpen.aspx?Pname=T2.pdf")
    monkeypatch.setattr(orders, "_http_get", lambda url, **k: (
        '<div class="concalls flex-column"><li>Aug 2026 <a href="https://ir.example.com/x?a=1&amp;b=2&amp;z=deck.pdf">'
        'PPT</a></li></div>'))
    trs = orders.fetch_screener_concall_transcripts("GRSE")
    assert "&amp;" not in trs[0][1] and "b=2" in trs[0][1]
    monkeypatch.setattr(orders, "_pdf_text", lambda blob, max_pages=30: (
        "regarding the order book that you're sitting on today ...\nThe order book position as on 1st July 202 6 is "
        "INR 72 , 258 crores and orders acquired in this quarter is INR 3 , 754 crore s. The floor is now open."))
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=45: Resp(b"%PDF-1.4 fake"))
    fig = orders._pdf_order_book_figure("https://www.bseindia.com/x.pdf")
    assert fig["order_book_cr"] == 72258.0 and "july" in fig["as_of"].lower() and fig["inflow_cr"] == 3754.0 and fig["early"]
    monkeypatch.setattr(orders, "_pdf_text", lambda blob, max_pages=30: "no order figures anywhere in this deck")
    monkeypatch.setattr(orders, "_bse_recent_presentations", lambda code, days_back=250, max_items=3: [])
    assert orders.fetch_india_order_book_figure("ZZZZ") == {}


# ------------------------------------------------------------ orchestration
def test_business_orders_orchestration(bse_feed, monkeypatch):
    monkeypatch.setattr(orders, "_sec_cik_map", lambda: {"LMT": 936468})
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=40: Resp(json.dumps(CF).encode()))
    monkeypatch.setattr(orders, "fetch_yahoo_quotes_batch", lambda tk, chunk=999: {
        t: {"marketCap": 121229770752 if t == "LMT" else 1.77e12,
            "longName": "Lockheed Martin Corporation" if t == "LMT" else "Bharat Electronics Ltd"} for t in tk})
    monkeypatch.setattr(orders, "fetch_india_order_book_figure", lambda s, bse_code=None: {})
    us = orders.fetch_business_orders("LMT")
    assert us["kind"] == "US" and us["market_cap"] == 121229770752 and us["company"] == "Lockheed Martin Corporation"
    assert us["backlog"][0]["val"] == 230400000000 and "SEC EDGAR" in us["source"]
    assert us.get("awards") == [] and us.get("awards_count") == 0
    assert 1.5 < us["backlog"][0]["val"] / us["market_cap"] < 2.5
    inn = orders.fetch_business_orders("500049.BO", days_back=180)
    assert inn["kind"] == "IN" and inn["market_cap"] == 1.77e12 and len(inn["announcements"]) == 3
    assert inn["stated_sum_cr"] == 1200.0 and inn["count_with_amount"] == 1 and inn["company"] == "Bharat Electronics Ltd"
    assert orders.fetch_business_orders("") == {} and orders.fetch_business_orders(None) == {}


@pytest.mark.live
def test_live_us_backlog():
    assert len(orders.fetch_us_backlog("LMT")["backlog"]) >= 3


def test_tab_click_autoloads_current_stock_once():
    from stock_analyzer.ui.orders_tab import OrdersMixin
    fetched = []
    fake = types.SimpleNamespace(current_ticker="BEL.NS", bo_var=types.SimpleNamespace(set=lambda v: None))
    fake._fetch_business_orders = lambda: fetched.append(fake.current_ticker)
    for _ in range(3):
        OrdersMixin._business_orders_autoload(fake)
    fake.current_ticker = "LMT"
    OrdersMixin._business_orders_autoload(fake)
    assert fetched == ["BEL.NS", "LMT"], "one click loads; revisits don't refetch or clobber a typed ticker"
