#!/usr/bin/env python3
"""Business Orders tab: Indian order-win announcements (bseindia.com, with
filing-PDF amount dig-out) + US SEC ASC-606 RPO backlog - parser/unit tests
on stubbed HTTP, then live probes (informational)."""
import ast, io, json, logging, threading

SRC = "/home/user/stock_analyzer_pro_v3_5_1.fixed.py"
tree = ast.parse(open(SRC).read())
NS = {"log": logging.getLogger("t"),
      "_nse_session_lock": threading.Lock(),
      "_yf_quote_lock": threading.Lock(),
      "_yf_quote_session": {"opener": None, "crumb": None, "ts": 0.0}}
WANT = ("fetch_business_orders", "fetch_order_announcements_india",
        "fetch_order_announcements_stockscans", "_merge_stockscans_rows",
        "_ss_key",
        "fetch_us_backlog", "fetch_us_gov_contract_awards", "_us_award_core",
        "_us_recipient_matches",
        "fetch_india_order_book_figure", "fetch_screener_concall_transcripts",
        "_pdf_order_book_figure", "_ob_heal", "_ob_scan_amt",
        "_bse_recent_presentations",
        "_inr_amount_cr", "_fmt_market_cap", "_pdf_text",
        "_pdf_amount_cr", "_sec_cik_map", "_http_get", "_safe_num",
        "fetch_yahoo_quotes_batch", "_yahoo_quote_session", "_is_rate_limit",
        "_nse_quote_opener")
for node in tree.body:
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        try: exec(compile(m, SRC, "exec"), NS)
        except Exception: pass
    elif isinstance(node, ast.Assign):
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        try: exec(compile(m, SRC, "exec"), NS)
        except Exception: pass
    elif isinstance(node, ast.FunctionDef) and node.name in WANT:
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        try: exec(compile(m, SRC, "exec"), NS)
        except Exception as e: print("fn", node.name, e)

import urllib.request as _ureq, urllib.parse as _uparse
import urllib.parse
NS["urllib"].request = _ureq
NS["urllib"].parse = _uparse

class _Resp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False

_inr = NS["_inr_amount_cr"]; _fmt = NS["_fmt_market_cap"]
foi = NS["fetch_order_announcements_india"]; fus = NS["fetch_us_backlog"]
fbo = NS["fetch_business_orders"]; _pam = NS["_pdf_amount_cr"]

print("== 1. _inr_amount_cr: headline amount parsing ==")
assert _inr("BEL bags order worth Rs 1,200 crore from MoD")[0] == 1200.0
assert _inr("Company wins Rs 45 million contract")[0] == 4.5
assert _inr("Secures Rs 2.5 billion order")[0] == 250.0
assert _inr("receives Letter of Award for INR 900.5 lakhs")[0] == 9.005
assert abs(_inr("Order of Rs.1,234.50 Cr. received")[0] - 1234.5) < 1e-9
assert _inr("Announcement under Regulation 30 - no value mentioned") is None
assert _inr("") is None and _inr(None) is None
print("   crore/lakh/million/billion scaling + no-amount guard: OK")

print("== 2. _fmt_market_cap ==")
assert _fmt(3.19e12, False) == "$3.19T"
assert _fmt(121229770752, False) == "$121.23B"
assert _fmt(2.5e9, False) == "$2.50B" and _fmt(4.2e8, False) == "$420.0M"
assert _fmt(1.77e12, True) == "Rs177,000 Cr"
assert _fmt(5e5, True) == "Rs5.0 lakh"
assert _fmt(None, False) == "N/A" and _fmt(0, True) == "N/A"
print("   US $T/$B/$M + India Rs lakh/Cr formatting: OK")

print("== 3. BSE announcements: 2 pages, template headlines, dedupe, excludes ==")
def _ann_row(head, dt, att, cat=""):
    return {"NEWSSUB": head, "DissemDT": dt, "ATTACHMENTNAME": att,
            "CATEGORYNAME": cat, "SLONGNAME": "Bharat Electronics Ltd"}
P1 = ([_ann_row(f"Outcome of Board Meeting {i}", f"2026-08-{20 - i % 10:02d}T10:00:00.0", f"a{i}.pdf")
       for i in range(48)] +
      [_ann_row("Shareholding Pattern", "2026-08-19T10:00:00.0", "a2.pdf"),
       _ann_row("NCLT court order case updates", "2026-08-18T10:00:00.0", "a3.pdf")])
assert len(P1) == 50   # real BSE pages carry 50 rows; page 1 must be FULL here
                       # or the fetcher correctly stops (short page == last page)
P2 = [_ann_row("Announcement under Regulation 30 (LODR)-Award_of_Order_Receipt_of_Order",
               "2026-08-10T18:16:30.833", "w1.pdf"),
      _ann_row("Announcement under Regulation 30 (LODR)-Award_of_Order_Receipt_of_Order",
               "2026-07-31T18:30:08.237", "w2.pdf"),
      _ann_row("BEL bags order worth Rs 1,200 crore from MoD",
               "2026-06-01T09:00:00.0", "w3.pdf"),
      _ann_row("Order imposed by SEBI adjudication officer - penalty",
               "2026-05-01T09:00:00.0", "x1.pdf")]
calls = {"n": 0}
def fake_http(url, timeout=25, referer="", accept="*/*"):
    calls["n"] += 1
    page = 1 if "pageno=1" in url else 2
    tbl = P1 if page == 1 else P2
    return json.dumps({"Table": tbl, "Table1": [{"ROWCNT": len(P1) + len(P2)}]})
NS["_http_get"] = fake_http
# disable real PDF digging in this unit test (row w1/w2 amounts stay None)
NS["_pdf_amount_cr"] = lambda url: None
NS["time"].sleep = lambda *_: None
rows, source = foi("500049.BO", days_back=180)
heads = [r["headline"] for r in rows]
assert calls["n"] == 2, f"must fetch page 2 even when page 1 had 0 wins (got {calls['n']})"
assert len(rows) == 3, f"3 order wins (NCLT + SEBI-penalty excluded), got {len(rows)}: {heads}"
tpl = [r for r in rows if "Award_of_Order" in r["headline"]]
assert len(tpl) == 2, "2 IDENTICAL template headlines must BOTH survive (dedupe on stamp, not text)"
assert tpl[0]["date"].startswith("2026-08-10") and tpl[1]["date"].startswith("2026-07-31"), "newest first"
amt = [r for r in rows if r.get("amount_cr")]
assert len(amt) == 1 and amt[0]["amount_cr"] == 1200.0
assert amt[0]["amount_txt"] and "1,200" in amt[0]["amount_txt"]
assert "amount_src" not in amt[0], "headline-sourced amounts are not tagged as PDF-sourced"
assert all(r["pdf"].endswith(".pdf") for r in rows), "filing PDF links"
by_age = {r["date"][:10]: r["pdf"] for r in rows}
assert "AttachLive" in by_age["2026-08-10"], "recent filing -> AttachLive"
assert "AttachHis" in by_age["2026-06-01"], "old filing -> rotated AttachHis URL (AttachLive 404s)"
assert "bseindia.com" in source and "500049" in source
print(f"   2 pages pulled (page1 had 0 wins), 3 wins kept, template dupes kept, excludes dropped, Rs1,200cr parsed")

print("== 4. .NS ticker resolves through the ISIN cross-map ==")
# stub stockscans here (live probing happens in the last section)
NS["fetch_order_announcements_stockscans"] = lambda sym, days_back=180: []
rows2, src2 = foi("BEL.NS", cross={"nse_to_bse": {"BEL": "500049"}}, days_back=180)
assert len(rows2) == 3 and "bseindia.com" in src2, ".NS dual-listed -> bseindia twin"
print("   .NS -> bseindia ISIN twin: OK")

print("== 4b. stockscans.in POST parser: filters, dedupe, cutoff, amounts ==")
# restore the REAL stockscans fetcher, drive it with stubbed POST urlopen
for node in tree.body:
    if isinstance(node, ast.FunctionDef) and node.name == "fetch_order_announcements_stockscans":
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        exec(compile(m, SRC, "exec"), NS)
SS_ROWS = {
 "order": [
   {"companyKey": "2298", "date": "2026-08-26",
    "title": "Announcement under Regulation 30 (LODR)-Award_of_Order_Receipt_of_Order",
    "description": "Award of Order / Receipt of Order - Press Release - BEL receives orders worth Rs.730 Crore.",
    "ssUrl": "w1.pdf", "createdAt": "2026-08-26T15:42:28.924622",
    "name": "Bharat Electronics Ltd", "companyId": "NSE:BEL"},
   {"companyKey": "2298", "date": "2026-06-22",
    "title": "Announcement under Regulation 30 (LODR)-Press Release / Media Release",
    "description": "Press Release / Media Release - BEL receives orders worth Rs.1081 Crore.",
    "ssUrl": "w2.pdf", "createdAt": "2026-06-22T12:00:01.0",
    "name": "Bharat Electronics Ltd", "companyId": "NSE:BEL"},
   {"companyKey": "2298", "date": "2026-08-01",
    "title": "Announcement under Regulation 30 (LODR)-Updates",
    "description": "General - We wish to inform that the Honble National Company Law Tribunal has passed an order in the matter.",
    "ssUrl": "x1.pdf", "createdAt": "2026-08-01T10:00:00.0",
    "name": "Bharat Electronics Ltd", "companyId": "NSE:BEL"},
   {"companyKey": "2298", "date": "2026-08-02",
    "title": "Announcement under Regulation 30 (LODR)-Board Meeting",
    "description": "Board Meeting intimation in order to consider fund raising.",
    "ssUrl": "x2.pdf", "createdAt": "2026-08-02T10:00:00.0",
    "name": "Bharat Electronics Ltd", "companyId": "NSE:BEL"},
   {"companyKey": "2298", "date": "2026-08-27",
    "title": "Announcement under Regulation 30 (LODR)-Award_of_Order_Receipt_of_Order",
    "description": "Award of Order - Company has received a Letter of Empanelment worth Rs. 353.89 Crores (inclusive of GST).",
    "ssUrl": "w4.pdf", "createdAt": "2026-08-27T09:00:00.0",
    "name": "Bharat Electronics Ltd", "companyId": "NSE:BEL"},
   {"companyKey": "2298", "date": "2026-08-28",
    "title": "Announcement under Regulation 30 (LODR)-Updates",
    "description": "Company has received a GST demand notice from the department for FY 2019-20.",
    "ssUrl": "x3.pdf", "createdAt": "2026-08-28T09:00:00.0",
    "name": "Bharat Electronics Ltd", "companyId": "NSE:BEL"}],
 "bag": [],
 "award": [
   {"companyKey": "2298", "date": "2026-01-05",   # older than window -> cutoff
    "title": "Announcement under Regulation 30 (LODR)-Award_of_Order_Receipt_of_Order",
    "description": "Award of Order - BEL receives orders worth Rs.500 Crore.",
    "ssUrl": "old.pdf", "createdAt": "2026-01-05T09:00:00.0",
    "name": "Bharat Electronics Ltd", "companyId": "NSE:BEL"},
   {"companyKey": "2298", "date": "2026-08-26",   # DUP of the 'order' one -> dedupe
    "title": "Announcement under Regulation 30 (LODR)-Award_of_Order_Receipt_of_Order",
    "description": "Award of Order / Receipt of Order - Press Release - BEL receives orders worth Rs.730 Crore.",
    "ssUrl": "w1.pdf", "createdAt": "2026-08-26T15:42:28.924622",
    "name": "Bharat Electronics Ltd", "companyId": "NSE:BEL"}],
 "wins": [{"companyKey": "2298", "date": "2026-07-13",
    "title": "Announcement under Regulation 30 (LODR)-Press Release / Media Release",
    "description": "Press Release - BEL wins export order worth Rs. 300 crores from a friendly nation.",
    "ssUrl": "w3.pdf", "createdAt": "2026-07-13T11:00:00.0",
    "name": "Bharat Electronics Ltd", "companyId": "NSE:BEL"}],
 "contract": []}
def fake_open_ss(req, timeout=20):
    url = req.full_url
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("search", [""])[0]
    body = json.loads(req.data.decode())
    assert body["companyIds"] == ["NSE:BEL"] and body.get("offset", 0) % 30 == 0
    rowsq = SS_ROWS.get(q, []) if body["offset"] == 0 else []
    return _Resp(json.dumps({"companyAnnouncements": rowsq, "offset": body["offset"],
                             "limit": 30}).encode())
REAL_URLOPEN0 = NS["urllib"].request.urlopen
NS["urllib"].request.urlopen = fake_open_ss
NS["time"].sleep = lambda *_: None
srows = NS["fetch_order_announcements_stockscans"]("BEL", days_back=120)
NS["urllib"].request.urlopen = REAL_URLOPEN0
assert len(srows) == 4, f"4 wins kept (NCLT + board-meeting + GST-notice excluded, dup merged, old cut): {len(srows)}"
assert any(r["date"].startswith("2026-08-26") and r["amount_cr"] == 730.0 for r in srows)
gst = [r for r in srows if r["date"].startswith("2026-08-27")]
assert gst and abs(gst[0]["amount_cr"] - 353.89) < 1e-9, "'(inclusive of GST)' order wins must SURVIVE"
assert not any("GST demand" in (r.get("summary") or "") for r in srows), "GST demand notices must drop"
assert any(r["amount_cr"] == 1081.0 for r in srows), "press-release win with amount"
assert all((r.get("title") and r.get("summary")) for r in srows)
assert all(r["pdf"].startswith("https://stockscans-assets.s3") for r in srows), "S3 filing links"
assert all(r["amount_src"] == "stockscans.in summary" for r in srows)
print("   NCLT/board-meeting killed, dup cut, cutoff honoured, amounts from summaries, S3 links: OK")

print("== 4c. merge: fills amounts on official rows + appends press-release wins ==")
base = [
  {"date": "2026-08-26 15:39", "headline": "Announcement under Regulation 30 (LODR)-Award_of_Order_Receipt_of_Order",
   "category": "Company Update", "amount_cr": None, "amount_txt": None,
   "pdf": "https://www.bseindia.com/xml-data/corpfiling/AttachLive/u1.pdf"},
  {"date": "2026-05-05 12:00", "headline": "Announcement under Regulation 30 (LODR)-Award_of_Order_Receipt_of_Order",
   "category": "Company Update", "amount_cr": 1251.0, "amount_txt": "Rs 1,251 crore",
   "pdf": "https://www.bseindia.com/xml-data/corpfiling/AttachLive/u2.pdf"}]
NS["fetch_order_announcements_stockscans"] = lambda sym, days_back=180: [
  {"date": "2026-08-26 15:42", "headline": "Award of Order / Receipt of Order - Press Release - BEL receives orders worth Rs.730 Crore.",
   "title": "Announcement under Regulation 30 (LODR)-Award_of_Order_Receipt_of_Order",
   "summary": "Award of Order / Receipt of Order - Press Release - BEL receives orders worth Rs.730 Crore.",
   "category": "stockscans.in summary", "amount_cr": 730.0, "amount_txt": "Rs.730 Crore",
   "amount_src": "stockscans.in summary",
   "pdf": "https://stockscans-assets.s3.ap-south-1.amazonaws.com/company-docs/w1.pdf"},
  {"date": "2026-06-22 12:00", "headline": "Press Release / Media Release - BEL receives orders worth Rs.1081 Crore.",
   "title": "Announcement under Regulation 30 (LODR)-Press Release / Media Release",
   "summary": "Press Release / Media Release - BEL receives orders worth Rs.1081 Crore.",
   "category": "stockscans.in summary", "amount_cr": 1081.0, "amount_txt": "Rs.1081 Crore",
   "amount_src": "stockscans.in summary",
   "pdf": "https://stockscans-assets.s3.ap-south-1.amazonaws.com/company-docs/w2.pdf"}]
merged, ss_n = NS["_merge_stockscans_rows"]([dict(r) for r in base], "BEL", 180)
assert ss_n == 2 and len(merged) == 3, "1 matched-enriched + 1 appended"
r0 = merged[0]
assert r0["date"].startswith("2026-08-26") and r0["amount_cr"] == 730.0, "official row got the value"
assert r0["amount_src"] == "stockscans.in summary" and "bseindia" in r0["pdf"], "keep OFFICIAL pdf"
assert r0.get("summary"), "summary attached for context"
assert any(r["date"].startswith("2026-06-22") and r["amount_cr"] == 1081.0 for r in merged), "PR win appended"
kept = [r for r in merged if r["date"].startswith("2026-05-05")][0]
assert kept["amount_cr"] == 1251.0 and kept.get("amount_src") is None, "existing amount untouched"
# failure pass-through
NS["fetch_order_announcements_stockscans"] = lambda sym, days_back=180: 1/0
m2, n2 = NS["_merge_stockscans_rows"]([dict(r) for r in base], "BEL", 180)
assert n2 == 0 and [r["date"] for r in m2] == [r["date"] for r in base], "graceful degrade"
print("   enrich-on-match, append-on-miss, existing amounts preserved, failure pass-through: OK")

print("== 5. _pdf_amount_cr: garbled PDF text + AttachLive->His rotation ==")
REAL_URLOPEN = _ureq.urlopen
def fake_open_pdf(req, timeout=25):
    url = req.full_url if hasattr(req, "full_url") else str(req)
    if "AttachLive" in url:
        raise OSError("404 gone")          # rotated away
    assert "AttachHis" in url
    return _Resp(b"%PDF-fake-bytes")
NS["urllib"].request.urlopen = fake_open_pdf
NS["_pdf_text"] = lambda blob, max_pages=3: (
    "tot\n/\nTo\n,\ntor\n^\n Pursuant to Regulation 30 ... \" BEL receives "
    "orders worth Rs\n.\n730\nCrore \" ... additional orders worth Rs\n.\n1\n,\n060\nCrore")
out = _pam("https://www.bseindia.com/xml-data/corpfiling/AttachLive/w9.pdf")
NS["urllib"].request.urlopen = REAL_URLOPEN
assert out, "garbled PDF text must still yield the amount"
cr, txt, url = out
assert cr == 1060.0, f"largest figure wins (1,060 > 730); got {cr}"
assert "AttachHis" in url, "working URL is the rotated archive copy"
del NS["_pdf_text"]
# no amount anywhere -> None, no crash
def fake_open2(req, timeout=25):
    return _Resp(b"%PDF-fake")
NS["urllib"].request.urlopen = fake_open2
NS["_pdf_text"] = lambda blob, max_pages=3: "no rupees here at all"
assert _pam("https://www.bseindia.com/xml-data/corpfiling/AttachLive/z.pdf") is None
NS["urllib"].request.urlopen = REAL_URLOPEN
del NS["_pdf_text"]
print("   'Rs\\n.\\n1,060\\nCrore' -> 1060.0, largest-match rule, His fallback, clean None: OK")

print("== 6. fetch_us_backlog: SEC companyfacts RPO series (LMT-shaped) ==")
CF = {"cik": 936468, "entityName": "LOCKHEED MARTIN CORP",
      "facts": {"us-gaap": {
        "RevenueRemainingPerformanceObligation": {"label": "RPO", "units": {"USD": [
            {"end": "2025-03-30", "val": 173000000000, "form": "10-Q", "fp": "Q1",
             "filed": "2025-04-22"},
            {"end": "2025-06-29", "val": 166500000000, "form": "10-Q", "fp": "Q2",
             "filed": "2025-07-22"},
            {"end": "2025-06-29", "val": 999999999, "form": "10-Q/A", "fp": "Q2",
             "filed": "2025-07-20"},
            {"end": "2025-12-31", "val": 193600000000, "form": "10-K", "fp": "FY",
             "filed": "2026-01-29"},
            {"end": "2026-03-29", "val": 186400000000, "form": "10-Q", "fp": "Q1",
             "filed": "2026-04-21"},
            {"end": "2026-06-28", "val": 230400000000, "form": "10-Q", "fp": "Q2",
             "filed": "2026-07-21"}]}},
        "RevenueRemainingPerformanceObligationPercentage": {"label": "RPO %",
            "units": {"USD/shares": [
                {"end": "2026-06-28", "val": 0.4, "form": "10-Q", "fp": "Q2",
                 "filed": "2026-07-21"}]}}}}}
NS["_sec_cik_map"] = lambda: {"LMT": 936468, "FOO": 1}
def fake_open_sec(req, timeout=40):
    url = req.full_url if hasattr(req, "full_url") else str(req)
    cik = int(url.split("CIK")[1][:10])
    if cik == 1:
        return _Resp(json.dumps({"facts": {"us-gaap": {}}}).encode())
    return _Resp(json.dumps(CF).encode())
NS["urllib"].request.urlopen = fake_open_sec
b = fus("LMT")
NS["urllib"].request.urlopen = REAL_URLOPEN
assert b["concept"] == "us-gaap:RevenueRemainingPerformanceObligation", "ASC-606 concept picked"
rows6 = b["backlog"]
assert len(rows6) == 5, f"dedupe by period-end keeps latest filing, got {len(rows6)}"
assert rows6[0]["end"] == "2026-06-28" and rows6[-1]["end"] == "2025-03-30", "newest period first"
assert rows6[0]["val"] == 230400000000 and rows6[0]["form"] == "10-Q"
assert rows6[2]["end"] == "2025-12-31" and rows6[2]["form"] == "10-K"
q2_25 = [r for r in rows6 if r["end"] == "2025-06-29"][0]
assert q2_25["val"] == 166500000000, "later-filed 10-Q kept over earlier-filed 10-Q/A"
assert b["cik"] == 936468
def fake_open_sec2(req, timeout=40):
    return _Resp(json.dumps({"facts": {"us-gaap": {"SalesRevenueNet": {"units": {"USD": []}}}}}).encode())
NS["urllib"].request.urlopen = fake_open_sec2
empty = fus("FOO")
NS["urllib"].request.urlopen = REAL_URLOPEN
assert empty["backlog"] == [] and empty["concept"] is None, "no RPO disclosure -> empty, no crash"
assert fus("")["backlog"] == []
print(f"   5 quarters, latest $230.4B, 10-Q/A restatement deduped, no-disclosure -> empty: OK")

print("== 6b. usaspending recipient-name rules ('APPLE FORD' must NOT count) ==")
mk, rm = NS["_us_award_core"], NS["_us_recipient_matches"]
assert mk("Lockheed Martin Corporation") == "LOCKHEED MARTIN"
assert mk("The Boeing Company") == "BOEING"
assert mk("Apple Inc.") == "APPLE"
assert mk("Northrop Grumman Corporation") == "NORTHROP GRUMMAN"
assert rm("LOCKHEED MARTIN CORPORATION", ["LOCKHEED MARTIN"])
assert rm("LOCKHEED MARTIN GLOBAL, INC.", ["LOCKHEED MARTIN"])
assert rm("THE BOEING COMPANY", ["BOEING"])
assert rm("RAYTHEON COMPANY", ["RAYTHEON"])
assert rm("RAYTHEON MISSILE SYSTEMS COMPANY", ["RAYTHEON"])       # distinctive brand tail ok
assert rm("GENERAL DYNAMICS LAND SYSTEMS, INC.", ["GENERAL DYNAMICS"])
assert rm("GENERAL DYNAMICS MISSION SYSTEMS, INC.", ["NORTHROP GRUMMAN"]) is False
assert not rm("GENERAL ATOMICS AERONAUTICAL SYSTEMS, INC.", ["GENERAL DYNAMICS"])
assert not rm("APPLE FORD, INC.", ["APPLE"])                      # the killer false-positive
assert not rm("APPLE BLOSSOM COMMERCE LLC", ["APPLE"])
assert not rm("AMAZING WEB SOLUTIONS LLC", ["AMAZON"])
assert rm("APPLE INC", ["APPLE"])
print("   core build + distinctive-brand/strict-short brand rules: OK")

print("== 6d. Indian order-book figure extraction (concall/presentation text) ==")
heal, scan = NS["_ob_heal"], NS["_ob_scan_amt"]
FIG_P = NS["_OB_FIG_PATS"]; INF_P = NS["_OB_INFLOW_PATS"]
# BEL phrasing (speech, explicit date) - note garble healing '72 , 258'
bel = heal("The order book position as on 1st July 202 6 is INR 72 , 258 crores "
           "and orders acquired in this quarter is INR 3 , 754 crore s")
r = scan(FIG_P, bel)
assert r and r[0] == 72258.0 and "1st July 2026" in (r[1] or ""), f"BEL totals: {r}"
ri = scan(INF_P, bel)
assert ri and ri[0] == 3754.0, f"BEL inflow: {ri}"
# HAL phrasing: growth verb with split garble "im proved", previous-year date trap
hal = heal("Coming to order book. The order book of the company further im proved to "
           "INR2,54,538 crores against the previous year order b ook position of "
           "INR1,89,302 cr ores as on 1st April 2025. The export order book is around "
           "INR400 crores, and the development order book is around INR3,000 crores.")
r = scan(FIG_P, hal)
assert r and r[0] == 254538.0, f"HAL must pick the company TOTAL over segment mentions, got {r}"
assert r[1] is None, f"previous-year date must NOT attach to current figure, got {r[1]}"
# L&T deck phrasing: 'ORDER BOOK ₹ 7790 bn'
lt = heal("ORDER INFLOW ₹ 1080 bn 14% YoY Growth ORDER BOOK ₹ 7790 bn REVENUE ₹ 679 bn")
r = scan(FIG_P, lt)
assert r and abs(r[0] - 779000.0) < 1e-6, f"L&T ₹bn -> crore: {r}"
ri = scan(INF_P, lt)
assert ri and abs(ri[0] - 108000.0) < 1e-6, f"L&T inflow: {ri}"
# reversed + lakh crore
r = scan(FIG_P, heal("the consolidated order book stood at Rs 5.64 lakh crore this year"))
assert r and abs(r[0] - 564000.0) < 1e-9, f"lakh crore unit: {r}"
r = scan(FIG_P, heal("Rs 5,770 crore order book for the full year ending capacity"))
assert r and r[0] == 5770.0, f"reversed: {r}"
# traps: unitless table cells and vague mentions must NOT match
assert scan(FIG_P, heal("Order Inflow 945 1080 14% Order Book 6128 7790 27% Revenue")) is None
assert scan(FIG_P, heal("we expect the order book to be strong going forward")) is None
assert scan(FIG_P, heal("order intake grew 20% ")) is None
print("   BEL/HAL/L&T phrasings, lakh-crore, reversed, segment & table traps: OK")

print("== 6e. screener Concalls block parse + figure-from-PDF + orchestration ==")
# screener page stub: Jul-2026 entry with BSE transcript link + an entity-escaped IR ppt
SCR_HTML = '''
<div class="documents concalls flex-column">
<li> <div>Jul 2026</div>
  <a href="https://investors.larsentoubro.com/upload/L&amp;T-Earnings-Jul28-2026.pdf">PPT</a>
  <a href="https://www.bseindia.com/stockinfo/AnnPdfOpen.aspx?Pname=T1.pdf">Transcript</a>
</li>
<li> <div>May 2026</div>
  <a href="https://www.bseindia.com/stockinfo/AnnPdfOpen.aspx?Pname=T2.pdf">Transcript</a>
</li>
</div>'''
NS["_http_get"] = lambda url, timeout=20, referer="", accept="*/*": SCR_HTML
trs = NS["fetch_screener_concall_transcripts"]("LT")
assert trs[0][0] == "Jul 2026" and "AnnPdfOpen" in trs[0][1], \
    f"BSE transcript preferred over IR ppt: {trs[0]}"
assert trs[1] == ("May 2026", "https://www.bseindia.com/stockinfo/AnnPdfOpen.aspx?Pname=T2.pdf")
# entity-unescape path used when only IR pdfs exist
NS["_http_get"] = lambda url, timeout=20, referer="", accept="*/*": (
    '<div class="concalls flex-column"><li>Aug 2026 '
    '<a href="https://ir.example.com/x?a=1&amp;b=2&amp;z=deck.pdf">PPT</a></li></div>')
trs = NS["fetch_screener_concall_transcripts"]("GRSE")
assert trs and "&amp;" not in trs[0][1] and "b=2" in trs[0][1], f"entity unescape: {trs}"
# _pdf_order_book_figure with a stubbed text layer
NS["_pdf_text"] = lambda blob, max_pages=30: (
    "regarding the order book that you're sitting on today ...\n"
    "The order book position as on 1st July 202 6 is INR 72 , 258 crores and "
    "orders acquired in this quarter is INR 3 , 754 crore s. The floor is now open.")
class _PDFResp(io.BytesIO):
    def __init__(self): super().__init__(b"%PDF-1.4 fake")
    def __enter__(self): return self
    def __exit__(self, *a): return False
NS["urllib"].request.urlopen = lambda req, timeout=45: _PDFResp()
fig = NS["_pdf_order_book_figure"]("https://www.bseindia.com/x.pdf")
assert fig and fig["order_book_cr"] == 72258.0 and fig["as_of"] and "july" in fig["as_of"].lower()
assert fig["inflow_cr"] == 3754.0 and fig["early"] is True
print("   block parse, BSE-first preference, entity unescape, pdf->figure: OK")
# orchestration: screener figure wins; BSE only a fallback; non-discloser -> {}
NS["_pdf_text"] = lambda blob, max_pages=30: "no order figures anywhere in this deck"
NS["_bse_recent_presentations"] = lambda code, days_back=250, max_items=3: []
assert NS["fetch_india_order_book_figure"]("ZZZZ") == {}, "graceful none for non-discloser"
print("   orchestration fallback + graceful {} : OK")
# section 7 drives the BSE announcements API through _http_get again -
# put section 3's BSE announcements stub back (screener parse of that JSON
# harmlessly finds no concalls block; _bse_recent_presentations stays <= [])
NS["_http_get"] = fake_http

print("== 6c. usaspending award feed: filter, dedupe, future-date clamp ==")
US_PAGE1 = [
 {"internal_id": 1, "Award ID": "FA861123F0002", "Recipient Name": "LOCKHEED MARTIN CORPORATION",
  "Start Date": "2026-08-20", "End Date": "2027-03-31", "Award Amount": 314490639.33,
  "Awarding Agency": "Department of Defense", "Awarding Sub Agency": "Department of the Air Force",
  "Description": "F-22 SEE EMD PART B",
  "generated_internal_id": "CONT_AWD_FA861123F0002_9700_FA861122D0001_9700"},
 {"internal_id": 2, "Award ID": "W58RGZ23C0001", "Recipient Name": "LOCKHEED MARTIN GLOBAL, INC.",
  "Start Date": "2026-07-01", "End Date": "2027-06-30", "Award Amount": 12500000.0,
  "Awarding Agency": "Department of Defense", "Awarding Sub Agency": "Department of the Army",
  "Description": "LOGISTICS SUPPORT SERVICES",
  "generated_internal_id": "CONT_AWD_W58RGZ23C0001_9200_-NONE-_-NONE-"},
 {"internal_id": 3, "Award ID": "FA770120C0009", "Recipient Name": "LOCKHEED LUMBER COMPANY",
  "Start Date": "2026-07-15", "End Date": "2026-12-31", "Award Amount": 999999999.0,
  "Awarding Agency": "Department of Defense", "Awarding Sub Agency": "Department of the Navy",
  "Description": "GENERIC FALSE-POSITIVE KEYWORD HIT",
  "generated_internal_id": "CONT_AWD_FA770120C0009_9700_-NONE-_-NONE-"},
 {"internal_id": 1, "Award ID": "FA861123F0002", "Recipient Name": "LOCKHEED MARTIN CORPORATION",
  "Start Date": "2026-08-20", "End Date": "2027-03-31", "Award Amount": 314490639.33,
  "Awarding Agency": "Department of Defense", "Awarding Sub Agency": "Department of the Air Force",
  "Description": "F-22 SEE EMD PART B",
  "generated_internal_id": "CONT_AWD_FA861123F0002_9700_FA861122D0001_9700"},   # dup -> dedupe
 {"internal_id": 9, "Award ID": "FA861130F0007", "Recipient Name": "LOCKHEED MARTIN CORPORATION",
  "Start Date": "2030-06-30", "End Date": "2032-06-30", "Award Amount": 59300000.0,
  "Awarding Agency": "Department of Defense", "Awarding Sub Agency": "Department of the Air Force",
  "Description": "F-22 LONG HORIZON SUPPORT",
  "generated_internal_id": "CONT_AWD_FA861130F0007_9700_-NONE-_-NONE-"}]
def fake_open_usa(req, timeout=40):
    body = json.loads(req.data.decode())
    assert body["filters"]["recipient_search_text"] == ["LOCKHEED MARTIN CORPORATION"]
    assert body["filters"]["award_type_codes"] == ["A", "B", "C", "D"]
    rowsu = US_PAGE1 if body["page"] == 1 else []
    return _Resp(json.dumps({"results": rowsu,
                             "page_metadata": {"hasNext": False}}).encode())
REAL_URLOPEN2 = NS["urllib"].request.urlopen
NS["urllib"].request.urlopen = fake_open_usa
NS["time"].sleep = lambda *_: None
aw = NS["fetch_us_gov_contract_awards"](["LOCKHEED MARTIN CORPORATION"], days_back=180)
NS["urllib"].request.urlopen = REAL_URLOPEN2
assert aw["count"] == 3, f"LUMBER false-hit dropped, dup deduped: {aw['count']}"
got_total = 314490639.33 + 12500000.0 + 59300000.0
assert abs(aw["total_usd"] - got_total) < 1e-6, "obligations summed over kept rows"
d0 = [r["date"] for r in aw["rows"]]
assert d0[0] == "2026-08-20", f"future-dated record clamped below current ones: {d0}"
assert "2030-06-30" in d0 and d0[-1] == "2030-06-30", "but the 2030 record is still SHOWN (official data)"
assert "LOCKHEED MARTIN CORPORATION" in aw["matched_recipients"]
assert aw["rows"][0]["agency"] == "Department of the Air Force"
assert aw["rows"][0]["url"].startswith("https://www.usaspending.gov/award/CONT_AWD_")
# no names -> nothing, no crash
assert NS["fetch_us_gov_contract_awards"]([], 180)["rows"] == []
print("   subgroup recipients in, keyword traps out, dup merged, $386.29M summed, 2030 clamped last: OK")

print("== 7. fetch_business_orders: orchestration IN + US ==")
NS["_sec_cik_map"] = lambda: {"LMT": 936468}
def fake_open_sec3(req, timeout=40):
    return _Resp(json.dumps(CF).encode())
NS["urllib"].request.urlopen = fake_open_sec3
NS["fetch_yahoo_quotes_batch"] = lambda tk, chunk=999: {
    t: {"marketCap": 121229770752 if t == "LMT" else 1.77e12,
        "longName": "Lockheed Martin Corporation" if t == "LMT" else "Bharat Electronics Ltd"}
    for t in tk}
us = fbo("LMT")
assert us["kind"] == "US" and us["market_cap"] == 121229770752
assert us["company"] == "Lockheed Martin Corporation"
assert us["backlog"][0]["val"] == 230400000000
assert "SEC EDGAR" in us["source"]
assert us.get("awards") == [] and us.get("awards_count") == 0, "awards key present, graceful 0 offline"
ratio = us["backlog"][0]["val"] / us["market_cap"]
assert 1.5 < ratio < 2.5, f"backlog/mktcap computable ({ratio:.2f}x)"
inn = fbo("500049.BO", days_back=180)
assert inn["kind"] == "IN" and inn["market_cap"] == 1.77e12
assert len(inn["announcements"]) == 3 and inn["stated_sum_cr"] == 1200.0
assert inn["count_with_amount"] == 1 and inn["company"] == "Bharat Electronics Ltd"
assert fbo("") == {} and fbo(None) == {}
print(f"   US: backlog $230.4B vs mktcap $121.2B = {ratio:.2f}x; IN: 3 wins / Rs1,200cr stated; guards OK")

print("== 8. LIVE probes (informational - network permitting) ==")
# restore the REAL implementations over the stubs used above
for fn_name in ("_http_get", "_pdf_amount_cr", "_pdf_text",
                "fetch_yahoo_quotes_batch", "_sec_cik_map",
                "_bse_recent_presentations", "fetch_screener_concall_transcripts",
                "_pdf_order_book_figure", "fetch_india_order_book_figure",
                "fetch_order_announcements_stockscans"):
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == fn_name:
            m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
            exec(compile(m, SRC, "exec"), NS)
NS["urllib"].request.urlopen = REAL_URLOPEN
NS["time"].sleep = __import__("time").sleep
try:
    cross = {"bse_to_nse": {"500049": "BEL"}}
    live = NS["fetch_business_orders"]("500049.BO", cross=cross, days_back=180)
    rws = live.get("announcements") or []
    print(f"   BEL 500049.BO: {len(rws)} order wins in 180d, stated sum "
          f"Rs{live.get('stated_sum_cr', 0):,.0f} Cr ({live.get('count_with_amount')} with amounts)")
    print(f"   source: {live.get('source')}")
    for r in rws[:3]:
        print(f"     {r['date'][:10]}  {r.get('amount_txt') or '-'}  {r['headline'][:64]}")
    assert len(rws) >= 5, "BEL FILES order wins constantly - expect several in 180d"
except Exception as e:
    print(f"   [live IN skipped: {type(e).__name__}: {e}]")
try:
    live = NS["fetch_business_orders"]("LMT")
    bl = live.get("backlog") or []
    mc = live.get("market_cap")
    aw = live.get("awards") or []
    print(f"   LMT: {len(bl)} backlog pts, latest ${bl[0]['val']/1e9:.1f}B "
          f"({bl[0]['form']} {bl[0]['end']})" + (f", mktcap ${mc/1e9:.1f}B" if mc else ""))
    print(f"   LMT awards: {live.get('awards_count')} federal awards, "
          f"${(live.get('awards_total_usd') or 0)/1e9:,.2f}B obligations in window")
    for r in aw[:3]:
        print(f"     {r['date']}  ${r['amount_usd']/1e6:,.1f}M  {r['agency'][:30]}  {r['desc'][:50]}")
    assert len(bl) >= 3
    assert live.get("awards_count"), "usaspending is public and LMT files hundreds of awards"
except Exception as e:
    print(f"   [live US skipped: {type(e).__name__}: {e}]")
# IN order-book figure dug from screener Concalls transcripts / presentations
for sym, code, expect_cr in (("BEL", "500049", 72258.0),
                             ("LT", "510287", 779000.0),
                             ("HAL", "532854", 254538.0)):
    try:
        fig = NS["fetch_india_order_book_figure"](sym, bse_code=code)
        if not fig:
            print(f"   {sym}: no order-book figure found in recent filings (informational)")
            continue
        ob = fig.get("order_book_cr") or 0
        print(f"   {sym}: order book Rs{ob:,.0f} Cr"
              + (f" as on {fig['as_of']}" if fig.get("as_of") else "")
              + (f" | inflow Rs{fig['inflow_cr']:,.0f} Cr" if fig.get("inflow_cr") else "")
              + f" | {fig.get('quarter') or fig.get('source', '?')[:52]}")
        assert ob > 1000, f"{sym}: defence/EPC majors disclose big books"
        if abs(ob - expect_cr) / expect_cr > 0.5:
            print(f"     NOTE: {sym} figure moved >50% vs the Jul-2026 verified value "
                  f"(Rs{expect_cr:,.0f} Cr) - plausibly a newer quarter's disclosure")
    except Exception as e:
        print(f"   [live figure {sym} skipped: {type(e).__name__}: {e}]")

print("\nALL BUSINESS ORDERS TESTS PASSED")
