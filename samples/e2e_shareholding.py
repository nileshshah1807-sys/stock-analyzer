#!/usr/bin/env python3
"""Shareholding tab fetchers: screener.in quarterly pattern (India) and Yahoo
v10 ownership (US) - parser units + live probes (informational)."""
import ast, logging, threading
import numpy as np, pandas as pd

SRC = "/home/user/stock_analyzer_pro_v3_5_1.fixed.py"
tree = ast.parse(open(SRC).read())
NS = {"np": np, "pd": pd, "log": logging.getLogger("t"), "re": __import__("re"),
      "threading": threading, "_yf_quote_session": {"opener": None, "crumb": None, "ts": 0.0},
      "_yf_quote_lock": threading.Lock()}
for node in tree.body:
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        try: exec(compile(m, SRC, "exec"), NS)
        except Exception: pass
    elif isinstance(node, ast.Assign):
        try:
            m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
            exec(compile(m, SRC, "exec"), NS)
        except Exception: pass
    elif isinstance(node, ast.FunctionDef) and node.name in (
            "fetch_shareholding_india", "fetch_shareholding_us", "_http_get",
            "_yahoo_quote_session", "_is_rate_limit",
            "fetch_us_13f_history", "_manager_cik_for", "_manager_ciks_for",
            "_manager_mode_for"):
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        try: exec(compile(m, SRC, "exec"), NS)
        except Exception as e: print("fn", node.name, e)

print("== 1. screener.in parser: quarterly pattern rows + quarter headers ==")
FAKE_HTML = """
<html><body>
<section id="shareholding"><table>
<tr><td></td><td>Sep 2024</td><td>Dec 2024</td><td>Mar 2025</td><td>Jun 2025</td></tr>
<tr><td>Promoters&nbsp;+</td><td>50.27%</td><td>50.30%</td><td>50.10%</td><td>49.95%</td></tr>
<tr><td>FIIs&nbsp;+</td><td>22.60%</td><td>22.13%</td><td>21.00%</td><td>20.50%</td></tr>
<tr><td>DIIs&nbsp;+</td><td>15.99%</td><td>16.59%</td><td>17.30%</td><td>18.10%</td></tr>
<tr><td>Government&nbsp;+</td><td>0.17%</td><td>0.18%</td><td>0.17%</td><td>0.17%</td></tr>
<tr><td>Public&nbsp;+</td><td>10.98%</td><td>10.80%</td><td>11.43%</td><td>11.28%</td></tr>
<tr><td>No. of Shareholders</td><td>36,98,648</td><td>36,13,814</td><td>47,14,959</td><td>47,65,728</td></tr>
</table></section>
</body></html>
"""
NS["_http_get"] = lambda url, timeout=20, referer="", accept="*/*": FAKE_HTML
f = NS["fetch_shareholding_india"]
out = f("RELIANCE.NS")
print("   parsed:", {k: out[k] for k in ("quarters", "holders")})
assert out["quarters"] == ["Sep 2024", "Dec 2024", "Mar 2025", "Jun 2025"], "4 quarters parsed L->R"
r = out["rows"]
assert r["promoters"] == [50.27, 50.30, 50.10, 49.95], "promoters series"
assert r["fii"][-1] == 20.50 and r["dii"][-1] == 18.10 and r["public"][0] == 10.98
assert out["holders"][-1] == 4765728, "commas stripped"
assert "RELIANCE" in out["source"]
# FII trend check the tab does: last-4Q change
c4 = r["fii"][-1] - r["fii"][-4]
assert abs(c4 - (-2.10)) < 0.01, "FII decreasing signal computable"
print(f"   promoters {r['promoters']} fii {r['fii']} dii {r['dii']}: parse OK, FII {c4:+.2f}%/4Q")

print("== 2. ticker resolution + guards ==")
assert f("500325.BO", {"bse_to_nse": {"500325": "RELIANCE"}})["symbol"] == "RELIANCE", "BSE->NSE twin resolve"
assert f("500325.BO") == {}, "BSE without cross map -> empty"
assert f("") == {} and f("BAD TICKER!!") == {}
assert f("AAPL") not in (None,) and isinstance(f("AAPL"), dict)
print("   guards: OK")

print("== 3. US ownership parser: shape on a stubbed HTTP path ==")
import json as _json, io
class _Resp(io.BytesIO):
    pass
class _Opener:
    def open(self, req, timeout=20):
        payload = {"quoteSummary": {"result": [{
            "majorHoldersBreakdown": {"insidersPercentHeld": {"fmt": "4.01%"},
                                      "institutionsPercentHeld": {"fmt": "71.54%"},
                                      "institutionsFloatPercentHeld": {"fmt": "74.53%"},
                                      "institutionsCount": {"fmt": "7.7k"}},
            "institutionOwnership": {"ownershipList": [
                {"organization": "Blackrock", "pctHeld": {"fmt": "8.06%"},
                 "pctChange": {"fmt": "0.85%"}, "reportDate": {"fmt": "2026-06-30"}}]},
            "fundOwnership": {"ownershipList": [
                {"organization": "Vanguard TSM", "pctHeld": {"fmt": "3.03%"},
                 "reportDate": {"fmt": "2026-06-30"}}]},
            "insiderHolders": {"holders": []}
        }], "error": None}}
        return _Resp(_json.dumps(payload).encode())
NS["_yahoo_quote_session"] = lambda force=False: (_Opener(), "CRUMB")
us = NS["fetch_shareholding_us"]("NVDA")
print("   majors:", {k: us[k] for k in ("insiders_pct", "institutions_pct", "institutions_count")})
assert us["insiders_pct"] == "4.01%" and us["institutions_pct"] == "71.54%"
assert us["institutions"][0]["name"] == "Blackrock" and us["institutions"][0]["change"] == "0.85%"
assert us["institutions"][0]["date"] == "2026-06-30" and us["funds"][0]["pct"] == "3.03%"
print("   top institution + fund rows with quarter dates: OK")

print("== 4. 13F quarterly history: name matching, restatement dedupe, dual-CIK, EDGAR top-up ==")
import io as _io, json, time as _time, urllib.error as _uerr
assert NS["_manager_cik_for"]("Vanguard Capital Management LLC") == 102909
assert NS["_manager_cik_for"]("BlackRock Inc.") == 2012383          # current filer after the Nov-2024 move
assert NS["_manager_cik_for"]("FMR, LLC") == 315066
assert NS["_manager_cik_for"]("iShares Trust - Core S&P 500 ETF") == 2012383  # ISHARES alias -> BlackRock filer
assert NS["_manager_cik_for"]("State Street Corporation") == 93751
assert NS["_manager_cik_for"]("CLUBSPORT GLOBAL") is None            # no false \bUBS\b match inside words
assert NS["_manager_cik_for"]("Random Boutique LP") is None
assert NS["_manager_ciks_for"]("BlackRock Inc.") == [2012383, 1364742]
assert NS["_manager_mode_for"]("VANGUARD GROUP INC") == "nt"         # 13F-NT parent: children sum
assert NS["_manager_mode_for"]("BlackRock Inc.") == "first"
assert NS["_manager_mode_for"]("FMR, LLC") == "first"
print("   name -> CIK map + nt-mode flag: OK")

# --- deterministic 13F stub: mirror JSON + SEC EDGAR XML -------------------
def _rows(*rs):
    return json.dumps({"data": [r for r in rs]}).encode()
def _row(per, slug, val, sh, filed, opt=None):
    return [[per, slug], val, 4.2, sh, opt, filed, [int(per[:4]), (int(per[5:7]) + 2) // 3]]
AC = json.dumps({"managers": [], "cusips": [
    {"name": "NVDA - NVIDIA Corporation", "url": "/cusip/67066G104"}]}).encode()
BLK_NEW = _rows(  # 2012383 (current BlackRock filer)
    _row("2026-06-30", "a-q2", 10, 1000, "2026-08-10"),
    _row("2026-06-30", "a-q2", 5, 500, "2026-08-10"),          # same slug -> share-class split, SUM
    _row("2026-03-31", "a-q1", 9, 1400, "2026-05-08"),
    _row("2025-12-31", "a-q4", 8, 1300, "2026-01-30"),
    _row("2025-12-31", "a-q4-restated", 8, 1350, "2026-02-06"),# restatement REPLACES 1300 -> 1350
    _row("2025-09-30", "a-q3", 7, 1200, "2025-11-05"))
BLK_OLD = _rows(_row("2025-06-30", "old-q2", 6, 1100, "2025-08-08"))  # legacy CIK history
SS_MIR = _rows(_row("2025-12-31", "s-q4", 5, 900, "2026-02-10"),
               _row("2025-09-30", "s-q3", 5, 850, "2025-11-10"))
MS_MIR = _rows(_row("2026-06-30", "m-q2", 4, 400, "2026-08-10"),
               _row("2025-12-31", "m-q4", 4, 380, "2026-02-04"),
               _row("2025-09-30", "m-q3", 4, 375, "2025-11-05"))
VG_PARENT = _rows(_row("2025-12-31", "v-q4", 9, 2000, "2026-01-29"),
                  _row("2025-09-30", "v-q3", 9, 1950, "2025-10-30"))
VG_C1 = _rows(_row("2026-03-31", "c1-q1", 1, 100, "2026-05-10"),
              _row("2025-12-31", "c1-q4", 1, 3, "2026-02-01"))     # tiny legacy child sliver
VG_C2 = _rows(_row("2026-03-31", "c2-q1", 1, 50, "2026-05-10"))
IDX = lambda acc, fn: json.dumps({"directory": {"item": [
    {"name": "primary_doc.xml"}, {"name": fn}]}}).encode()
def _xml(*rows):
    body = "".join(f"<infoTable><cusip>{c}</cusip>"
                   f"<shrsOrPrnAmt><sshPrnamt>{s}</sshPrnamt></shrsOrPrnAmt></infoTable>"
                   for c, s in rows)
    return ("<?xml version='1.0'?>" \
            "<informationTable xmlns='http://www.sec.gov/edgar/document/thirteenf/informationtable'>"
            + body + "</informationTable>").encode()
SUBS_SS = json.dumps({"filings": {"recent": {
    "form": ["13F-HR", "13F-HR", "SC 13G"],
    "reportDate": ["2026-06-30", "2026-03-31", "2025-01-01"],
    "accessionNumber": ["0000093751-26-000222", "0000093751-26-000111", "x"]}}}).encode()
SUBS_MS = json.dumps({"filings": {"recent": {
    "form": ["13F-HR"], "reportDate": ["2026-03-31"],
    "accessionNumber": ["0000895421-26-000333"]}}}).encode()
STUB = {
    "https://13f.info/data/autocomplete?q=NVDA": AC,
    "https://13f.info/data/manager/0002012383/cusip/67066G104": BLK_NEW,
    "https://13f.info/data/manager/0001364742/cusip/67066G104": BLK_OLD,
    "https://13f.info/data/manager/0000093751/cusip/67066G104": SS_MIR,
    "https://13f.info/data/manager/0000895421/cusip/67066G104": MS_MIR,
    "https://13f.info/data/manager/0000102909/cusip/67066G104": VG_PARENT,
    "https://13f.info/data/manager/0001680208/cusip/67066G104": VG_C1,
    "https://13f.info/data/manager/0001811242/cusip/67066G104": VG_C2,
    "https://data.sec.gov/submissions/CIK0000093751.json": SUBS_SS,
    "https://data.sec.gov/submissions/CIK0000895421.json": SUBS_MS,
    "https://www.sec.gov/Archives/edgar/data/93751/000009375126000222/index.json":
        IDX("0000093751-26-000222", "info.xml"),
    "https://www.sec.gov/Archives/edgar/data/93751/000009375126000222/info.xml":
        _xml(("67066G104", 950), ("XXXXXXXX1", 5)),
    "https://www.sec.gov/Archives/edgar/data/93751/000009375126000111/index.json":
        IDX("0000093751-26-000111", "info.xml"),
    "https://www.sec.gov/Archives/edgar/data/93751/000009375126000111/info.xml":
        _xml(("67066G104", 930)),
    "https://www.sec.gov/Archives/edgar/data/895421/000089542126000333/index.json":
        IDX("0000895421-26-000333", "info.xml"),
    # namespace-PREFIXED document (the prefix-strip regex must handle this)
    "https://www.sec.gov/Archives/edgar/data/895421/000089542126000333/info.xml":
        ("<?xml version='1.0'?><n1:informationTable>"
         "<n1:infoTable><n1:cusip>67066G104</n1:cusip>"
         "<n1:shrsOrPrnAmt><n1:sshPrnamt>390</n1:sshPrnamt></n1:shrsOrPrnAmt>"
         "</n1:infoTable><n1:infoTable><n1:cusip>594918104</n1:cusip>"
         "<n1:shrsOrPrnAmt><n1:sshPrnamt>99</n1:sshPrnamt></n1:shrsOrPrnAmt>"
         "</n1:infoTable></n1:informationTable>").encode(),
}
_turns = {"n": 0}
_orig_urlopen = NS["urllib"].request.urlopen
def _fake_urlopen(req, timeout=25):
    _turns["n"] += 1
    url = req.full_url if hasattr(req, "full_url") else str(req)
    if url in STUB:
        return _io.BytesIO(STUB[url])
    return _io.BytesIO(b"")   # unknown EDGAR/child URLs: empty -> parse-miss, not crash
NS["urllib"].request.urlopen = _fake_urlopen
_orig_sleep = _time.sleep; _time.sleep = lambda *a, **k: None
NS["_SH_13F_CACHE"].clear()
try:
    res = NS["fetch_us_13f_history"]("NVDA", ["BlackRock Inc.", "State Street Corporation",
                                              "Morgan Stanley", "Vanguard Group Inc"],
                                     max_managers=4)
    assert res["cusip"] == "67066G104", "CUSIP resolved"
    h = {x["name"]: x for x in res["holders"]}
    assert len(h) == 4 and res["skipped"] == [], "all 4 holders matched"
    blk = h["BlackRock Inc."]["quarters"]
    assert blk["2026-06-30"]["shares"] == 1500, "same-slug share-class rows summed (not deduped)"
    assert blk["2025-12-31"]["shares"] == 1350, "restatement row WINS over original (no double count)"
    assert blk["2025-06-30"]["shares"] == 1100, "legacy filer CIK merged for old quarters"
    assert h["BlackRock Inc."]["ciks"] == [2012383, 1364742]
    assert blk["2026-06-30"]["value_k"] == 15, "value_ks summed inside the filing"
    ss = h["State Street Corporation"]["quarters"]
    assert ss["2026-06-30"]["shares"] == 950, "EDGAR top-up filled the missing newest quarter"
    assert ss["2026-03-31"]["shares"] == 930, "EDGAR top-up filled the second missing quarter"
    # Vanguard is genuinely behind in this stub universe (its children stop at
    # 2026-03-31 and its EDGAR has no 13F-HR) -> it keeps the stale flag
    assert res["stale"] == ["Vanguard Group Inc"], "stale flags only the truly-lagging holder"
    ms = h["Morgan Stanley"]["quarters"]
    assert ms["2026-03-31"]["shares"] == 390, "mid-window mirror gap filled from EDGAR"
    vg = h["Vanguard Group Inc"]["quarters"]
    assert vg["2026-03-31"]["shares"] == 150, "nt-mode: covered quarter = SUM of the children"
    assert vg["2025-12-31"]["shares"] == 2000, "nt-mode: parent table wins over tiny child sliver"
    assert vg["2025-09-30"]["shares"] == 1950
    assert res["periods"][:4] == ["2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30"]
    n1 = _turns["n"]
    res2 = NS["fetch_us_13f_history"]("NVDA", ["BlackRock Inc.", "State Street Corporation",
                                               "Morgan Stanley", "Vanguard Group Inc"],
                                      max_managers=4)
    assert res2 is res or res2 == res, "same payload from cache"
    assert _turns["n"] == n1, "12h cache: zero additional HTTP calls"
    print(f"   holders=4 stale={res['stale']} periods={res['periods'][:4]} | BLK split-sum 1500, restated 1350, legacy 1100")
    print(f"   SS EDGAR top-up 930->950, MS gap 390, Vanguard nt-sum 150 / parent 2000, cache TTL OK")
    # guards
    assert NS["fetch_us_13f_history"]("", ["x"]) == {}
    assert NS["fetch_us_13f_history"]("NVDA", []) == {}
    print("   guards: OK")
finally:
    NS["urllib"].request.urlopen = _orig_urlopen
    _time.sleep = _orig_sleep

print("== 5. LIVE probes (real sites, informational; may be throttled) ==")
NS["_http_get"] = NS__http = None
# re-extract the real _http_get
for node in tree.body:
    if isinstance(node, ast.FunctionDef) and node.name == "_http_get":
        m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
        exec(compile(m, SRC, "exec"), NS)
lv = NS["fetch_shareholding_india"]("RELIANCE.NS")
if lv:
    q = lv["quarters"][-4:]
    pr = lv["rows"].get("promoters", [])[-4:]
    fi = lv["rows"].get("fii", [])[-4:]
    print(f"   LIVE screener RELIANCE: {q} promoters={pr} fii={fi}")
    assert len(q) >= 4 and pr and fi, "live 4-quarter pattern present"
else:
    print("   (screener throttled this sandbox - parser proven on fixture above)")
try:
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "_yahoo_quote_session":
            m = ast.Module(body=[node], type_ignores=[]); ast.fix_missing_locations(m)
            exec(compile(m, SRC, "exec"), NS)
    NS["_yf_quote_session"] = {"opener": None, "crumb": None, "ts": 0.0}
    lu = NS["fetch_shareholding_us"]("NVDA")
    if lu:
        print(f"   LIVE Yahoo NVDA: insiders={lu['insiders_pct']} inst={lu['institutions_pct']} top={lu['institutions'][0]['name'] if lu['institutions'] else '-'}")
        assert lu["institutions"], "live ownership rows"
    else:
        print("   (Yahoo throttled - parser proven on fixture above)")
except Exception as e:
    print("   (live Yahoo probe skipped:", e, ")")

print("\nALL SHAREHOLDING TESTS PASSED")
