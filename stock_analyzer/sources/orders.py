"""Business orders: Indian order-win announcements / order-book figures, US backlog + federal awards."""
from __future__ import annotations
from datetime import datetime, timedelta
import html
import json
import random
import re
import time
import urllib.request
import urllib.parse
from stock_analyzer.config import USER_AGENTS
from stock_analyzer.logsetup import log
from stock_analyzer.sources.india import _nse_quote_opener, _nse_session
from stock_analyzer.sources.sec import SEC_CONTACT, _sec_cik_map
from stock_analyzer.sources.yahoo import fetch_yahoo_quotes_batch
from stock_analyzer.utils import _http_get, _safe_num

# --- Business order book / backlog vs market cap ---------------------------
# A company's BUSINESS order book (contracts won from customers, not yet
# executed) is published very differently by country:
#   India: no structured data exists anywhere - the official channel is the
#          exchange announcement stream (SEBI Reg. 30): every "bags order /
#          contract won / LoA" filing, usually with the contract value in the
#          headline. This fetcher lists those order-win announcements from
#          bseindia.com (and the NSE twin via ISIN when only NSE-covered),
#          with the stated amounts parsed to crore when shown.
#   US:    the ASC-606 revenue backlog IS structured data - every 10-Q/10-K
#          that discloses "remaining performance obligation" / backlog lands
#          in SEC's XBRL company-facts API (LMT shows $230.4B at Q2-2026).
# Both are shown beside the company's market cap for the classic
# order-book-to-market-cap comparison.
_BSE_ANN_API = "https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w"

_ORDER_WIN_RE = re.compile(
    r"(?i)(bags?|w(?:on|ins)\b|winning|receiv\w+|secur\w+|award|letter[s]? of "
    r"(?:award|intent)|\bloi\b|\bloa\b|work order|purchase order|supply order|"
    r"\border\b)")

_ORDER_EXCLUDE_RE = re.compile(
    # NOTE: bare "GST" is NOT an exclude - real order wins quote values
    # "(inclusive of GST)" all the time; only GST demand/notice filings are
    r"(?i)\b(NCLT|court|tribunal|penalt|SEBI|regulator|income[ -]?tax|"
    r"GST[ -]?(?:demand|notice|penalt\w*|adjudication|authority|show[ -]?cause)|"
    r"show[ -]?cause|adjudication|settlement order|appellate|arbitration|"
    r"circuit filter|surveillance|buy-?back|delisting|template|punjab national)")

_INR_AMT_RE = re.compile(
    r"(?i)(?:rs\.?|inr|[₹])\s*([\d,]+(?:\.\d+)?)\s*"
    r"(crores?|cr\.?|lakhs?|lacs?|millions?|mn\.?|billions?|bn\.?)\b")

# filing-PDF text extraction comes out fragmented ("Rs\n.\n730\nCrore") -
# this dot/dash-tolerant variant still finds such amounts after whitespace
# normalisation; standard regex is always tried first
_INR_AMT_LOOSE_RE = re.compile(
    r"(?i)\brs\b[\s.\-]*([\d,]+(?:\.\d+)?)[\s.\-]*?"
    r"(crores?|cr\.?|lakhs?|lacs?|millions?|mn\.?|billions?|bn\.?)\b")

_AMT_UNIT_CR = {"crore": 1.0, "crores": 1.0, "cr": 1.0, "lakh": 1e-2,
                "lakhs": 1e-2, "lac": 1e-2, "lacs": 1e-2,
                "million": 0.1, "millions": 0.1, "mn": 0.1,
                "billion": 1e2, "billions": 1e2, "bn": 1e2}

def _inr_amount_cr(headline):
    """Contract value in an Indian order-win headline -> (crore float, text).
    'bags order worth Rs 1,200 crore' -> (1200.0, 'Rs 1,200 crore'). None when
    the announcement does not state an amount (plenty of real ones don't)."""
    m = _INR_AMT_RE.search(str(headline or ""))
    if not m:
        return None
    num = _safe_num(m.group(1))
    unit = _AMT_UNIT_CR.get(m.group(2).lower().rstrip("."))
    if num is None or unit is None or num <= 0:
        return None
    return num * unit, m.group(0).strip()

def _pdf_text(pdf_bytes, max_pages=3):
    """Best-effort text extraction from PDF bytes (first few pages). Tries
    pypdf, then PyMuPDF (fitz); returns '' when neither library is installed
    or the text layer is garbled - callers treat '' as 'no amount found'."""
    txt = ""
    try:
        import io
        from pypdf import PdfReader
        rdr = PdfReader(io.BytesIO(pdf_bytes))
        for pg in (rdr.pages or [])[:max_pages]:
            try:
                txt += "\n" + (pg.extract_text() or "")
            except Exception:
                pass
        if txt.strip():
            return txt
    except Exception:
        pass
    try:
        import io
        import fitz   # PyMuPDF
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        txt = "\n".join((doc[i].get_text() or "") for i in range(min(max_pages, len(doc))))
        doc.close()
    except Exception:
        pass
    return txt or ""

def _pdf_amount_cr(pdf_url):
    """Order-win filings often put the contract value ONLY inside the attached
    PDF, not in the headline (that's how blue-chip Reg-30 template headlines
    read). Fetches the filing, extracts text from the first pages, and takes
    the LARGEST 'Rs X crore' style figure in it - the most prominent number
    in an order-win letter is the contract value. bseindia ROTATES old
    attachments from AttachLive/ to AttachHis/ (not at a fixed age, so we
    just try both). Returns (cr float, text, working_pdf_url) or None when
    nothing parseable is found."""
    if not pdf_url:
        return None
    urls = [pdf_url]
    if "AttachLive" in pdf_url:
        urls.append(pdf_url.replace("AttachLive", "AttachHis"))
    elif "AttachHis" in pdf_url:
        urls.append(pdf_url.replace("AttachHis", "AttachLive"))
    blob, working = None, None
    for url in urls:
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": random.choice(USER_AGENTS),
                         "Referer": "https://www.bseindia.com/",
                         "X-Requested-With": "XMLHttpRequest"})
            with urllib.request.urlopen(req, timeout=25) as resp:
                blob = resp.read(3 * 1024 * 1024)   # hard cap 3 MB
            if blob and blob.startswith(b"%PDF"):
                working = url
                break
            blob = None
        except Exception as e:
            log.debug(f"order-win pdf fetch failed {url}: {e}")
            blob = None
    if not blob:
        return None
    txt = _pdf_text(blob)
    if not txt:
        return None
    # normalise for extraction garble: "Rs\n.\n730\nCrore" -> "Rs . 730 Crore",
    # "1\n,\n200" -> "1,200"
    txt = re.sub(r"\s+", " ", txt)
    txt = re.sub(r"(?<=\d)\s*,\s*(?=\d)", ",", txt)
    best = None
    hits = list(_INR_AMT_RE.finditer(txt))
    if not hits:
        hits = list(_INR_AMT_LOOSE_RE.finditer(txt))
    for m in hits:
        num = _safe_num(m.group(1))
        unit = _AMT_UNIT_CR.get(m.group(2).lower().rstrip("."))
        if num is None or unit is None or num <= 0:
            continue
        cr = num * unit
        if best is None or cr > best[0]:
            best = (cr, m.group(0).strip())
    return (best[0], best[1], working) if best else None

_STOCKSCANS_ANN_API = "https://www.stockscans.in/api/company/announcements"

_STOCKSCANS_DOC_BASE = ("https://stockscans-assets.s3.ap-south-1.amazonaws.com/"
                        "company-docs/")

# (search word, max pages of 30) - stockscans.in SERVER-side announcement
# search; several words because 'order' alone misses 'bags'/'LoA' phrasing
_SS_QUERIES = (("order", 4), ("bag", 2), ("award", 2), ("wins", 2), ("contract", 1))

_SS_DESC_WIN_RE = re.compile(
    r"(?i)receiv\w*|bag(?:s|ged)?\b|w(?:on|ins)\b|award\w*|secure\w*|contract\w*|"
    r"letter of (?:award|intent)|\bloa\b|\bloi\b")

def fetch_order_announcements_stockscans(symbol, days_back=180):
    """Supplementary Indian order-win feed from stockscans.in's per-company
    announcement SEARCH. Big win vs the raw exchange stream: stockscans writes
    a one-line summary for every filing (e.g. 'BEL receives orders worth
    Rs.730 Crore.') - the contract value is right there in TEXT (no PDF
    digging needed), and press-release order wins that fail the official
    headline filter are covered too. POST /api/company/announcements with
    {companyIds: ['NSE:SYM'], offset}; filing PDFs live on their S3 bucket.
    Same row shape as the bseindia feed + 'title' (exchange headline) and
    'summary' (their text). [] on any failure."""
    t = re.sub(r"\.(?:NS|BO)$", "", str(symbol or "").upper().strip())
    if not t:
        return []
    seen, out = set(), []
    cutoff = datetime.now() - timedelta(days=int(days_back))
    for q, max_pages in _SS_QUERIES:
        for page in range(max_pages):
            url = f"{_STOCKSCANS_ANN_API}?search={urllib.parse.quote(q)}"
            payload = json.dumps(
                {"companyIds": [f"NSE:{t}"], "offset": page * 30}).encode()
            try:
                req = urllib.request.Request(
                    url, data=payload, method="POST",
                    headers={"User-Agent": random.choice(USER_AGENTS),
                             "Content-Type": "application/json",
                             "Accept": "application/json",
                             "Referer": ("https://www.stockscans.in/company/"
                                         f"NSE:{urllib.parse.quote(t)}")})
                with urllib.request.urlopen(req, timeout=20) as resp:
                    d = json.loads(resp.read().decode("utf-8", "replace"))
            except Exception as e:
                log.debug(f"stockscans announcements failed {t} q={q} p={page}: {e}")
                break
            anns = d.get("companyAnnouncements") or []
            if not anns:
                break
            for a in anns:
                key = str(a.get("createdAt") or "") + "|" + str(a.get("title") or "")
                if key in seen:
                    continue
                seen.add(key)
                title = re.sub(r"\s+", " ", html.unescape(
                    str(a.get("title") or ""))).strip()
                desc = re.sub(r"\s+", " ", html.unescape(
                    str(a.get("description") or ""))).strip()
                combo = (title + " " + desc).replace("-", " ")
                if not _ORDER_WIN_RE.search(combo):
                    continue
                if _ORDER_EXCLUDE_RE.search(combo):
                    continue
                # the SUMMARY itself must read like an order win - kills
                # 'court order'/'board meeting in order to...' style hits
                if not _SS_DESC_WIN_RE.search(desc):
                    continue
                dt = str(a.get("date") or "")[:10] or str(a.get("createdAt") or "")[:10]
                try:
                    if dt and datetime.strptime(dt, "%Y-%m-%d") < cutoff:
                        continue
                except Exception:
                    pass
                amt = _inr_amount_cr(desc) or _inr_amount_cr(title)
                ssu = str(a.get("ssUrl") or "")
                tm = str(a.get("createdAt") or "")[11:16]
                out.append({"date": (dt + " " + tm).strip(), "headline": desc or title,
                            "title": title, "summary": desc,
                            "category": "stockscans.in summary",
                            "amount_cr": amt[0] if amt else None,
                            "amount_txt": amt[1] if amt else None,
                            "amount_src": "stockscans.in summary" if amt else None,
                            "pdf": (_STOCKSCANS_DOC_BASE + ssu) if ssu else ""})
            lim = int(d.get("limit")) if isinstance(d.get("limit"), (int, float)) else 30
            if len(anns) < lim:
                break
            time.sleep(0.25)   # politeness: it's a search endpoint
    out.sort(key=lambda r: r["date"], reverse=True)
    return out

def _ss_key(d10, title):
    """Merge key for stockscans<->exchange row pairing: date + normalised
    exchange headline (stockscans copies the BSE headline verbatim)."""
    return (str(d10 or "")[:10],
            re.sub(r"[^a-z0-9]+", "", str(title or "").lower())[:80])

def _merge_stockscans_rows(rows, symbol, days_back=180):
    """Enrich the official-exchange order-win feed with stockscans.in summaries:
    1) fill contract values + filing PDFs the official headline lacks
    2) append press-release order wins the headline filter never matched.
    Returns (merged list newest-first, extra-rows-seen). On any failure the
    input passes through unchanged."""
    try:
        extra = fetch_order_announcements_stockscans(symbol, days_back)
    except Exception as e:
        log.debug(f"stockscans merge skipped for {symbol}: {e}")
        return rows, 0
    if not extra:
        return rows, 0
    index = {}
    for r in rows:
        index.setdefault(_ss_key(r.get("date"), r.get("headline") or ""), r)
    for e in extra:
        hit = index.get(_ss_key(e.get("date"), e.get("title") or e.get("headline")))
        if hit is not None:
            if hit.get("amount_cr") is None and e.get("amount_cr") is not None:
                hit["amount_cr"], hit["amount_txt"] = e["amount_cr"], e["amount_txt"]
                hit["amount_src"] = e.get("amount_src")
            if not hit.get("pdf") and e.get("pdf"):
                hit["pdf"] = e["pdf"]
            if e.get("summary") and not hit.get("summary"):
                hit["summary"] = e["summary"]
        else:
            rows.append(e)
    rows.sort(key=lambda r: r["date"], reverse=True)
    return rows, len(extra)

_SCREENER_COMPANY = "https://www.screener.in/company/{sym}/{variant}"

_OB_NUM = r"([\d][\d,]*(?:\.\d+)?)"

_OB_CUR = r"(?:rs\.?|inr|₹)"

_OB_UNIT = r"(crores?|cr|bn|bns?|billions?|bn\b|mn\.?|millions?)\b"

_OB_UNIT_CR = {"crore": 1.0, "crores": 1.0, "cr": 1.0, "bn": 100.0,
               "bns": 100.0, "billion": 100.0, "billions": 100.0,
               "mn": 0.1, "million": 0.1, "millions": 0.1}

_OB_GROWTH_VERBS = (r"(?:im\s*proved|in\s*creased|rose|r\s*isen|"
                    r"grew|gr\s*own|jump\s*ed|reach\s*ed|touc\s*hed|"
                    r"climb\s*ed|expand\s*ed|went\s+up)\s+to")

_OB_FIG_PATS = tuple(re.compile(p, re.I) for p in (
    # speech: "order book position as on 1st July 2026 is INR 72,258 crores"
    r"order\s+book\s+position\s+as\s+on\s+([^.]{3,40}?)\s+is\s+" + _OB_CUR +
    r"?\s*" + _OB_NUM + r"\s*(lakh\s+)?" + _OB_UNIT,
    # speech totals: "the order book of the company further improved to
    # INR 2,54,538 crores" (growth verbs = totals statements, not segments)
    r"order\s+book[^.\n]{0,45}?" + _OB_GROWTH_VERBS + r"\s+" + _OB_CUR +
    r"?\s*" + _OB_NUM + r"\s*(lakh\s+)?" + _OB_UNIT,
    # deck: "ORDER BOOK ₹ 7790 bn"   (currency symbol REQUIRED for the bare
    # headline style - table cells like 'Order Book 6128 7790 27%' must not
    # bind a unitless number)
    r"order\s+book\s+" + _OB_CUR + r"\s*" + _OB_NUM + r"\s*(lakh\s+)?" + _OB_UNIT,
    # speech: "order book stood at / stands at / is at / of Rs 1,234 crore"
    r"order\s+book\s+(?:position\s+)?(?:stood\s+at|stands\s+at|stand\s+at|"
    r"is\s+at|is|of|was\s+at|was)\s+(?:about\s+|around\s+|approx\w*\s+)?"
    + _OB_CUR + r"\s*" + _OB_NUM + r"\s*(lakh\s+)?" + _OB_UNIT,
    # reversed: "Rs 5,770 crore order book"
    _OB_CUR + r"\s*" + _OB_NUM + r"\s*(lakh\s+)?(crores?|cr)\s+order\s+book",
    # "outstanding order book ... Rs X crore"
    r"outstanding\s+order\s+book[^.]{0,40}?" + _OB_CUR + r"\s*" + _OB_NUM +
    r"\s*(lakh\s+)?(crores?|cr)",
))

_OB_INFLOW_PATS = tuple(re.compile(p, re.I) for p in (
    # "orders acquired in this quarter is INR 3,754 crores"
    r"orders?\s+(?:acquired|bagged|won|received)[^.]{0,40}?(?:is|of|:)\s+"
    + _OB_CUR + r"?\s*" + _OB_NUM + r"\s*(lakh\s+)?" + _OB_UNIT,
    # deck: "ORDER INFLOW ₹ 1080 bn"
    r"order\s+inflow\s+" + _OB_CUR + r"\s*" + _OB_NUM + r"\s*(lakh\s+)?" + _OB_UNIT,
    # speech: "order inflow of Rs 3,754 crore (this year / during the quarter)"
    r"order\s+inflow\s+(?:for\s+[^.]{0,25}?\s+)?(?:is|of|was)\s+(?:about\s+|"
    r"around\s+)?" + _OB_CUR + r"\s*" + _OB_NUM + r"\s*(lakh\s+)?" + _OB_UNIT,
))

_OB_DATE_RE = re.compile(
    r"\b(\d{1,2}(?:st|nd|rd|th)?\s+"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\s+\d{4}|"
    r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\s+'?\d{2,4}|"
    r"\d{1,2}[./-]\d{1,2}[./-]\d{2,4})", re.I)

def _ob_heal(t):
    """Whitespace normalisation + transcript-garble healing for figure regexes:
    'INR 72 , 258 crores' -> 'INR 72,258 crores', '202 6' -> '2026'."""
    t = re.sub(r"\s+", " ", str(t or ""))
    t = re.sub(r"(?<=\d)\s*,\s*", ",", t)          # digit-joined commas
    t = re.sub(r"(?<=\d)\s+(?=\d)", "", t)         # split numbers show as '72 58'
    return t

def _ob_scan_amt(pats, txt):
    """Best order-book/inflow figure from healed transcript/deck text.
    Ranking: explicit 'as on <date>' context first (a dated statement is a
    TOTALS statement, not a segment aside), then the management-summary zone
    (first 35% of the document - Q&A mentions like 'the EXPORT order book is
    INR400 crores' lose to the company total in opening remarks), then pattern
    confidence, and among equals the LARGEST figure (the total is bigger than
    any segment). Returns (cr, as_of, phrase, pos_frac)."""
    n = max(len(txt), 1)
    cands = []
    for rank, pat in enumerate(pats):
        for m in pat.finditer(txt):
            try:
                groups = [g for g in m.groups() if g]
                num = None; unit = None; lakh = False; date = None
                for g in groups:
                    gl = str(g).lower().strip()
                    if re.fullmatch(r"[\d][\d,]*(\.\d+)?", gl) and num is None:
                        num = float(gl.replace(",", ""))
                    elif "lakh" in gl:
                        lakh = True
                    elif gl.rstrip(".") in _OB_UNIT_CR and unit is None:
                        unit = gl.rstrip(".")
                    elif date is None and re.search(r"[a-z]", gl) and not re.search(
                            r"(?:order|book|inflow|crore|lakh|rsthand)", gl):
                        date = re.sub(r"\s+", " ", str(g)).strip()
                if num is None or unit is None:
                    continue
                cr = num * _OB_UNIT_CR[unit] * (1e5 if lakh else 1.0)
                if not (1.0 <= cr <= 2e6):
                    continue
                if date is None:
                    # date attaches only within a short span around the figure,
                    # and never past the NEXT money number (in 'improved to
                    # X crores against previous year book of Y as on <date>',
                    # that date belongs to Y, not X)
                    ctx_after = txt[m.end():m.end() + 120]
                    nxt = re.search(r"[\d][\d][\d,]{2,}", ctx_after)
                    if nxt:
                        ctx_after = ctx_after[:nxt.start()]
                    # the pre-window must stay inside the SAME sentence - a
                    # date just before a full stop belongs to the previous
                    # statement (the previous-year figure), not this one
                    pre = txt[max(0, m.start() - 40):m.start()]
                    pre = re.split(r"[.;:!?]\s+|\n", pre)[-1]
                    ctx = pre + txt[m.start():m.end()] + ctx_after
                    dm = _OB_DATE_RE.search(ctx)
                    date = dm.group(0) if dm else None
                pos = m.start() / n
                cands.append((date is None, pos >= 0.35, rank, -cr, cr, date,
                              re.sub(r"\s+", " ", m.group(0))[:170], pos))
            except Exception:
                continue
    if not cands:
        return None
    cands.sort(key=lambda c: (c[0], c[1], c[2], c[3]))
    _, _, _, _, cr, date, phrase, pos = cands[0]
    return cr, date, phrase, pos

def _pdf_order_book_figure(pdf_url, max_pages=30):
    """Downloads a concall transcript / investor presentation PDF and pulls the
    total ORDER BOOK figure (and quarter order inflow) out of its text.
    Presentations/transcripts are digitally generated - text comes out far
    cleaner than scanned filing letters. None when no figure shows up."""
    try:
        hdrs = {"User-Agent": random.choice(USER_AGENTS)}
        if "bseindia.com" in pdf_url:
            hdrs.update({"Referer": "https://www.bseindia.com/",
                         "X-Requested-With": "XMLHttpRequest"})
        req = urllib.request.Request(pdf_url, headers=hdrs)
        with urllib.request.urlopen(req, timeout=45) as resp:
            blob = resp.read(9 * 1024 * 1024)
        if not blob or not blob.startswith(b"%PDF"):
            return None
    except Exception as e:
        log.debug(f"order-book pdf fetch failed {pdf_url}: {e}")
        # entity-escaped IR links are common; one retry with & restored
        if "&amp;" in pdf_url:
            return _pdf_order_book_figure(pdf_url.replace("&amp;", "&"),
                                          max_pages=max_pages)
        return None
    txt = _ob_heal(_pdf_text(blob, max_pages=max_pages))
    if not txt:
        return None
    fig = _ob_scan_amt(_OB_FIG_PATS, txt)
    inf = _ob_scan_amt(_OB_INFLOW_PATS, txt)
    if not fig:
        return None
    out = {"order_book_cr": fig[0], "as_of": fig[1], "phrase": fig[2],
           "early": fig[3] < 0.35}
    if inf:
        out["inflow_cr"] = inf[0]
    return out

def fetch_screener_concall_transcripts(symbol, consolidated=False):
    """[(quarter_label, transcript_pdf_url), ...] newest-first, from the
    company's screener.in Concalls block. The Transcript links point at the
    official BSE-hosted PDF (speech transcript OR the results presentation).
    [] on bad input / parse failure."""
    t = re.sub(r"\.(?:NS|BO)$", "", str(symbol or "").upper().strip())
    if not t:
        return []
    for variant in (("consolidated/",) if consolidated else ("", "consolidated/",))[
                   :1 if consolidated else 2]:
        body = _http_get(_SCREENER_COMPANY.format(sym=t, variant=variant),
                         timeout=20)
        if not body:
            continue
        i = body.find("concalls flex-column")
        if i < 0:
            continue
        block = body[i:i + 20000]
        out = []
        for li in re.findall(r"<li[^>]*>(.*?)</li>", block, re.S):
            dt = re.search(r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
                           r"\s+(\d{4})", re.sub(r"<[^>]+>", " ", li))
            hrefs = [html.unescape(h) for h in
                     re.findall(r"href=\"([^\"]+)\"", li)]
            tr = [h for h in hrefs if "AnnPdfOpen" in h]
            if not tr:   # IR-site hosted presentation/transcript PDFs also work
                tr = [h for h in hrefs if h.lower().endswith(".pdf")]
            if dt and tr:
                out.append((dt.group(0), tr[0]))
        if out:
            return out
    return []

_BSE_PRESENTATION_RE = re.compile(
    r"(?i)\b(concall|earnings\s+call|transcript\w*)\b|"
    r"(investor|analyst|earnings|quarterly|results?|business\s+update)\s*"
    r"[^-]{0,25}presentation|presentation")

def _bse_recent_presentations(code, days_back=250, max_items=3):
    """[(date, pdf_url)] of presentation/transcript filings found in the
    scrip's recent bseindia announcement stream - the fallback order-book-figure
    source for companies screener.in doesn't map transcripts for."""
    d2 = datetime.now().strftime("%Y%m%d")
    d1 = (datetime.now() - timedelta(days=int(days_back))).strftime("%Y%m%d")
    out, seen_head = [], set()
    for page in (1, 2):
        url = (f"{_BSE_ANN_API}?pageno={page}&strCat=-1&strPrevDate={d1}"
               f"&strScrip={urllib.parse.quote(str(code))}&strSearch=P"
               f"&strToDate={d2}&strType=C&subcategory=-1")
        raw = _http_get(url, timeout=20, referer="https://www.bseindia.com/",
                        accept="application/json,*/*")
        if not raw:
            break
        try:
            d = json.loads(raw)
        except Exception:
            break
        tbl = d.get("Table") or []
        if not isinstance(tbl, list) or not tbl:
            break
        for a in tbl:
            head = re.sub(r"\s+", " ", html.unescape(
                str(a.get("NEWSSUB") or ""))).strip()
            if not head or head in seen_head:
                continue
            seen_head.add(head)
            if not _BSE_PRESENTATION_RE.search(head.replace("-", " ")):
                continue
            if re.search(r"(?i)newspaper|publication|adverti", head):
                continue
            att = str(a.get("ATTACHMENTNAME") or "")
            if att:
                out.append((str(a.get("DissemDT") or "")[:10],
                            "https://www.bseindia.com/xml-data/corpfiling/"
                            f"AttachLive/{att}"))
        rowcnt = int(((d.get("Table1") or [{}])[0]).get("ROWCNT") or 0)
        if not rowcnt or len(out) >= max_items or len(tbl) < 50:
            break
        time.sleep(0.3)
    out.sort(key=lambda x: x[0], reverse=True)
    return out[:max_items]

def fetch_india_order_book_figure(symbol, bse_code=None):
    """The TOTAL business order book (outstanding contracted work) of an Indian
    company, dug from PRIMARY disclosures - newer companies' concall transcripts
    and results presentations state it as 'order book position as on <date> is
    Rs X crore' (BEL) or 'ORDER BOOK ₹ 7,790 bn' (L&T). Source 1: screener.in
    Concalls transcript links (official BSE PDFs). Source 2: the latest
    presentation/transcript filing on bseindia.com. Returns
    {order_book_cr, inflow_cr?, as_of, phrase, quarter?, source, source_url};
    {} when the company discloses none in recent documents."""
    sym = re.sub(r"\.(?:NS|BO)$", "", str(symbol or "").upper().strip())
    best = None
    docs = [(f"screener.in Concalls ({label}) - official filing PDF", label, url)
            for label, url in fetch_screener_concall_transcripts(sym)[:2]]
    if bse_code:
        docs += [(f"bseindia.com presentation filed {dt}", None, url)
                 for dt, url in (_bse_recent_presentations(bse_code) or [])[:2]]
    for src, label, url in docs[:3]:
        fig = _pdf_order_book_figure(url)
        if fig and fig.get("order_book_cr"):
            fig.update(quarter=label, source=src, source_url=url)
            # a dated or management-summary figure is authoritative - stop;
            # otherwise remember it and keep looking at the next document
            if fig.get("as_of") or fig.get("early"):
                return fig
            best = best or fig
    return best or {}

def _nse_ann_datetime(a):
    """Filing time of an nseindia.com corporate-announcement row. NSE carries
    it in several shapes ('sort_date' 2026-09-26 18:30:00, 'an_dt'
    26-Sep-2026 18:30:00, 'dt' 26092026183000); the first one that parses
    wins. None when nothing parses."""
    for key in ("sort_date", "an_dt", "dt", "an_date", "exchdisstime"):
        raw = str(a.get(key) or "").strip()
        if not raw:
            continue
        for fmt in ("%Y-%m-%d %H:%M:%S", "%d-%b-%Y %H:%M:%S", "%d%m%Y%H%M%S",
                    "%d-%b-%Y %H:%M", "%Y-%m-%d", "%d-%b-%Y"):
            try:
                return datetime.strptime(raw, fmt)
            except Exception:
                continue
    return None

def fetch_order_announcements_india(ticker, cross=None, days_back=120):
    """Order-win / contract-announcement feed for an Indian stock (business
    order book proxy) from the OFFICIAL exchange announcement stream.
    .BO -> bseindia.com AnnSubCategory API directly; .NS -> its bseindia.com
    ISIN twin when dual-listed, else nseindia.com corporate announcements.
    Each row: date, headline, category, parsed amount in crore when the
    headline states it, and the filing PDF link."""
    t = str(ticker or "").upper().strip()
    cross = cross or {}
    code = None
    if t.endswith(".BO"):
        code = t[:-3]
    elif t.endswith(".NS"):
        code = (cross.get("nse_to_bse") or {}).get(t[:-3])
    rows, source = [], None
    if code:
        d2 = datetime.now().strftime("%Y%m%d")
        d1 = (datetime.now() - timedelta(days=int(days_back))).strftime("%Y%m%d")
        seen = set()
        fetched = 0   # RAW rows pulled so far - page-stop logic must count raw
        for page in range(1, 12):   # 50 rows/page; big scrips file ~40-150/90d
            url = (f"{_BSE_ANN_API}?pageno={page}&strCat=-1&strPrevDate={d1}"
                   f"&strScrip={urllib.parse.quote(code)}&strSearch=P"
                   f"&strToDate={d2}&strType=C&subcategory=-1")
            raw = _http_get(url, timeout=25, referer="https://www.bseindia.com/",
                            accept="application/json,*/*")
            if not raw:
                break
            try:
                d = json.loads(raw)
            except Exception:
                break
            tbl = d.get("Table") or []
            if not isinstance(tbl, list) or not tbl:
                break
            fetched += len(tbl)
            for a in tbl:
                head = re.sub(r"\s+", " ", html.unescape(
                    str(a.get("NEWSSUB") or a.get("HEADLINE") or ""))).strip()
                if not head:
                    continue
                # big-cap order wins re-use the IDENTICAL Reg-30 template
                # headline every time - dedupe on (headline, filing stamp),
                # never on the headline alone, or 9 real wins collapse to 1
                key = head + "||" + str(a.get("ATTACHMENTNAME") or "") + \
                    "|" + str(a.get("DissemDT") or "")[:16]
                if key in seen:
                    continue
                if not _ORDER_WIN_RE.search(head.replace("-", " ")):
                    continue
                if _ORDER_EXCLUDE_RE.search(head):
                    continue
                seen.add(key)
                dt = str(a.get("DissemDT") or a.get("DT_TM") or "")[:19]
                amt = _inr_amount_cr(head)
                attach = str(a.get("ATTACHMENTNAME") or "")
                rows.append({"date": dt.replace("T", " ")[:16], "headline": head,
                             "category": str(a.get("CATEGORYNAME") or ""),
                             "amount_cr": amt[0] if amt else None,
                             "amount_txt": amt[1] if amt else None,
                             "pdf": ("https://www.bseindia.com/xml-data/corpfiling/"
                                     f"AttachLive/{attach}") if attach else ""})
            rowcnt = ((d.get("Table1") or [{}])[0]).get("ROWCNT")
            try:
                rowcnt = int(rowcnt or 0)
            except Exception:
                rowcnt = 0
            # stop when the exchange says there's nothing, we've pulled the
            # whole window, or the last page came back short (old behaviour
            # quit after page 1 whenever page 1 had no order-WIN rows, which
            # skipped real wins sitting on later pages)
            if not rowcnt or fetched >= rowcnt or len(tbl) < 50:
                break
            time.sleep(0.35)   # politeness: burst-calling bseindia trips its gate
        rows.sort(key=lambda r: r["date"], reverse=True)
        # stockscans.in enrichment: their per-filing summaries state the
        # contract value in plain text (no PDF digging) and catch press-
        # release order wins the exchange headline filter misses
        nse_sym = t[:-3] if t.endswith(".NS") else \
            (cross.get("bse_to_nse") or {}).get(code)
        ss_n = 0
        if nse_sym:
            rows, ss_n = _merge_stockscans_rows(rows, nse_sym, days_back)
        # Blue-chip Reg-30 template headlines carry no amount; dig it out of
        # the attached filing PDF. Capped so this stays fast on heavy filers.
        pdfs_tried = 0
        for r in rows:
            if r.get("amount_cr") is not None or not r.get("pdf"):
                continue
            if pdfs_tried >= 10:
                break
            pdfs_tried += 1
            amt = _pdf_amount_cr(r["pdf"])
            if amt:
                r["amount_cr"], r["amount_txt"] = amt[:2]
                r["pdf"] = amt[2]   # AttachLive<->AttachHis resolution
                r["amount_src"] = "filing PDF"
            time.sleep(0.3)
        # old attachments live under AttachHis; point un-probed links at the
        # right directory so the PDF button doesn't 404 (rotation is not at a
        # fixed age - this is a 60-day heuristic only for links we didn't
        # already resolve above)
        for r in rows:
            if r.get("pdf") and r.get("amount_src") != "filing PDF":
                try:
                    age = (datetime.now() - datetime.strptime(
                        r["date"][:10], "%Y-%m-%d")).days
                except Exception:
                    age = 0
                if age > 60 and "AttachLive" in r["pdf"]:
                    r["pdf"] = r["pdf"].replace("AttachLive", "AttachHis")
        source = f"bseindia.com announcements (scrip {code}, last {days_back}d)"
        if ss_n:
            source += f" + stockscans.in summaries ({ss_n} indexed)"
    elif t.endswith(".NS"):
        # NSE-only listing: nseindia.com corporate-announcements API.
        try:
            opener = _nse_quote_opener()
        except Exception:
            opener = None
        sym = urllib.parse.quote(t[:-3])
        if opener is not None:
            try:
                req = urllib.request.Request(
                    ("https://www.nseindia.com/api/corporate-announcements"
                     f"?index=equities&symbol={sym}"),
                    headers={"User-Agent": _nse_session.get("ua") or USER_AGENTS[0],
                             "Accept": "application/json,*/*",
                             "Referer": "https://www.nseindia.com/companies-listing/"
                                        "corporate-filings-company-announcements"})
                with opener.open(req, timeout=15) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                cats = data if isinstance(data, list) else (data.get("data") or [])
                cutoff = datetime.now() - timedelta(days=int(days_back))
                seen = set()
                for a in cats:
                    head = re.sub(r"\s+", " ", html.unescape(
                        str(a.get("desc") or a.get("headline") or ""))).strip()
                    if not head:
                        continue
                    # template headlines repeat - dedupe on headline+stamp
                    key = head + "||" + str(a.get("attchmntFile") or "") + \
                        "|" + str(a.get("dt") or "")[:16]
                    if key in seen:
                        continue
                    if not _ORDER_WIN_RE.search(head.replace("-", " ")):
                        continue
                    if _ORDER_EXCLUDE_RE.search(head):
                        continue
                    # the old dt[:10] slice cut '26-Sep-2026' to '26-Sep-202', so
                    # nothing parsed: the days_back cutoff never applied and rows
                    # sorted by raw day-of-month text instead of by date
                    d = _nse_ann_datetime(a)
                    if d and d < cutoff:
                        continue
                    dt = d.strftime("%Y-%m-%d %H:%M") if d else \
                        str(a.get("an_dt") or a.get("dt") or "")[:16]
                    seen.add(key)
                    amt = _inr_amount_cr(head)
                    rows.append({"date": dt, "headline": head,
                                 "category": str(a.get("category") or ""),
                                 "amount_cr": amt[0] if amt else None,
                                 "amount_txt": amt[1] if amt else None,
                                 "pdf": ("https://nsearchives.nseindia.com/corporate/"
                                         + str(a.get("attchmntFile") or ""))
                                 if a.get("attchmntFile") else ""})
                rows.sort(key=lambda r: r["date"], reverse=True)
                source = f"nseindia.com announcements ({t[:-3]}, last {days_back}d)"
            except Exception:
                pass
        # same stockscans enrichment for NSE-only listings - runs even when
        # nseindia.com is unreachable (its bot wall blocks datacentre IPs),
        # so NSE-only names still get their order wins from stockscans alone
        rows, ss_n = _merge_stockscans_rows(rows, t[:-3], days_back)
        if ss_n:
            source = ((source + " + ") if source else "") + \
                f"stockscans.in summaries ({ss_n} indexed)"
    return rows[:40], source

_USASPENDING_API = "https://api.usaspending.gov/api/v2/search/spending_by_award/"

_US_AWARD_CONTRACT_TYPES = ("A", "B", "C", "D")   # definitive/PO/delivery/BPA contracts

# words allowed AFTER the company core name inside a federal recipient string
# (subsidiaries/entities of the same group); "APPLE FORD" style false hits die here
_US_AWARD_SUFFIXES = {"INC", "CORP", "CORPORATION", "CO", "COMPANY", "LLC",
                      "LTD", "LP", "LLP", "HOLDINGS", "HOLDING", "TECHNOLOGIES",
                      "TECHNOLOGY", "SYSTEMS", "SERVICES", "SOLUTIONS", "GLOBAL",
                      "AERONAUTICS", "SPACE", "DEFENSE", "DEFENCE", "INTERNATIONAL",
                      "INTL", "USA", "US", "U", "S", "OF", "AMERICA", "GROUP",
                      "INDUSTRIES", "INDUSTRY", "ENTERPRISES", "AND", "THE", "&"}

_US_AWARD_STRIP = {"THE", "INC", "CORP", "CORPORATION", "CO", "COMPANY", "LLC",
                   "LTD", "LP", "LLP", "HOLDINGS", "HOLDING", "PLC", "SA"}

# legal-name aliases whose federal recipients differ from the Yahoo longName
_US_GOV_AWARD_ALIASES = {
    "RTX": ("RAYTHEON", "RTX"),
    "NOC": ("NORTHROP GRUMMAN",),
    "GD": ("GENERAL DYNAMICS",),
    "BA": ("BOEING",),
    "LHX": ("L3HARRIS", "L3HARRIS TECHNOLOGIES", "HARRIS CORPORATION"),
    "GE": ("GE AEROSPACE", "GENERAL ELECTRIC"),
    "HON": ("HONEYWELL",),
    "PLTR": ("PALANTIR",),
    "LDOS": ("LEIDOS",),
    "BAH": ("BOOZ ALLEN",),
    "CACI": ("CACI",),
    "SAIC": ("SAIC", "SCIENCE APPLICATIONS"),
    "TXT": ("TEXTRON", "BELL HELICOPTER"), "TDG": ("TRANSDIGM",),
}

def _us_award_core(name):
    """'Lockheed Martin Corporation' -> 'LOCKHEED MARTIN' (core token phrase
    used to sanity-match federal recipient names)."""
    toks = re.sub(r"[^A-Z0-9& ]", " ", str(name or "").upper()).split()
    toks = [t for t in toks if t not in _US_AWARD_STRIP and t not in (".",)]
    return " ".join(toks[:3])

_US_AWARD_END_OK = {"INC", "CORP", "CORPORATION", "CO", "COMPANY", "LLC",
                    "LTD", "LP", "LLP", "USA", "US", "U", "S"}

def _us_recipient_matches(recipient, cores):
    """Recipient-name sanity check for usaspending keyword results: the
    recipient must START with a core phrase (after 'THE '). Distinctive cores
    (2+ words, or a 6+ letter brand like RAYTHEON/BOEING/LEIDOS) may carry
    arbitrary subsidiary words as long as the name ENDS with a corporate
    suffix; short single-word brands (APPLE) must be followed by whitelist
    words only - else 'APPLE FORD, INC.' would count as Apple Inc. wins."""
    r = re.sub(r"[^A-Z0-9& ]", " ", str(recipient or "").upper())
    words = [w for w in r.split() if w]
    if words and words[0] == "THE":
        words = words[1:]
    r = " ".join(words)
    for core in cores:
        core = core.strip()
        if not core:
            continue
        if r == core:
            return True
        if not r.startswith(core + " "):
            continue
        rest = r[len(core) + 1:].split()
        distinctive = " " in core or len(core) >= 6
        if distinctive:
            if rest and rest[-1] in _US_AWARD_END_OK:
                return True
        elif all(w in _US_AWARD_SUFFIXES for w in rest):
            return True
    return False

def fetch_us_gov_contract_awards(names, days_back=180):
    """US 'order wins' from the ONLY structured public registry that exists:
    usaspending.gov federal AWARD RECORDS (award-level search, official .gov
    API, no key). One or more legal-name candidates (Yahoo longName + alias
    map) are keyword-searched; results are recipient-verified against the
    core name so keyword false-positives drop. Returns
    ({rows:[{date, agency, desc, amount_usd, url}] ...}, meta) - count and
    window total in meta. Rows sorted newest first, capped at 30."""
    out = {"rows": [], "count": 0, "total_usd": 0.0, "matched_recipients": []}
    name_list = [n for n in (names or []) if n]
    if not name_list:
        return out
    cores = []
    seen_c = set()
    for n in name_list:
        c = _us_award_core(n)
        if c and c not in seen_c:
            seen_c.add(c)
            cores.append(c)
    d2 = datetime.now().strftime("%Y-%m-%d")
    d1 = (datetime.now() - timedelta(days=int(days_back))).strftime("%Y-%m-%d")
    seen_ids, matched = set(), set()
    rows = []
    for n in name_list[:2]:   # top candidate + first alias is plenty
        for page in (1, 2, 3):
            payload = {
                "filters": {"recipient_search_text": [str(n).upper()],
                            "award_type_codes": list(_US_AWARD_CONTRACT_TYPES),
                            "time_period": [{"start_date": d1, "end_date": d2}]},
                "fields": ["Award ID", "Recipient Name", "Start Date", "End Date",
                           "Award Amount", "Awarding Agency", "Awarding Sub Agency",
                           "Description"],
                "page": page, "limit": 100, "sort": "Start Date", "order": "desc"}
            try:
                req = urllib.request.Request(
                    _USASPENDING_API, data=json.dumps(payload).encode(), method="POST",
                    headers={"User-Agent": random.choice(USER_AGENTS),
                             "Content-Type": "application/json",
                             "Accept": "application/json",
                             "Referer": "https://www.usaspending.gov/"})
                with urllib.request.urlopen(req, timeout=40) as resp:
                    d = json.loads(resp.read().decode("utf-8", "replace"))
            except Exception as e:
                log.debug(f"usaspending search failed {n} p{page}: {e}")
                break
            res = d.get("results") or []
            if not res:
                break
            oldest_in_page = None
            for a in res:
                gid = str(a.get("generated_internal_id") or a.get("internal_id") or "")
                rec = str(a.get("Recipient Name") or "")
                if not gid or gid in seen_ids:
                    continue
                if not _us_recipient_matches(rec, cores):
                    continue
                seen_ids.add(gid)
                matched.add(rec)
                amt = _safe_num(a.get("Award Amount")) or 0.0
                start = str(a.get("Start Date") or "")[:10]
                if start and (not oldest_in_page or start < oldest_in_page):
                    oldest_in_page = start
                url = ("https://www.usaspending.gov/award/"
                       + urllib.parse.quote(gid)) if gid.startswith("CONT") else ""
                rows.append({"date": start,
                             "agency": (str(a.get("Awarding Sub Agency") or "").strip()
                                        or str(a.get("Awarding Agency") or "")),
                             "desc": str(a.get("Description") or "").strip(),
                             "amount_usd": amt,
                             "award_id": str(a.get("Award ID") or ""),
                             "url": url})
            pm = d.get("page_metadata") or {}
            # stop when the page is exhausted or we've gone past the window
            if not pm.get("hasNext") or (oldest_in_page and oldest_in_page < d1):
                break
            time.sleep(0.3)
    rows = [r for r in rows if (r["date"] or d2) >= d1]   # page 2+ can drift older
    # newest first, but long-horizon IDIQ records with FUTURE start dates
    # (e.g. 2030 F-22 support) sit BELOW genuinely current awards
    rows.sort(key=lambda r: (r["date"] <= d2, r["date"]), reverse=True)
    out["rows"] = rows[:30]
    out["count"] = len(rows)
    out["total_usd"] = sum(r["amount_usd"] for r in rows)
    out["matched_recipients"] = sorted(matched)
    return out

def fetch_us_backlog(ticker):
    """US revenue backlog ("remaining performance obligation" per ASC 606 /
    'backlog' in defense disclosures) straight from SEC XBRL company facts -
    the ASC-606 figure US companies disclose in every 10-Q/10-K that has one
    (e.g. Lockheed Martin: $230.4B at Q2-2026, $176.0B at FY-2024).
    Returns {"backlog": [{end, val, form, fp}], "concept": tag, "cik": n};
    backlog empty when the company never disclosed one."""
    tkr = str(ticker or "").upper().strip()
    out = {"backlog": [], "concept": None, "cik": None}
    if not tkr:
        return out
    cik = _sec_cik_map().get(tkr)
    if not cik:
        return out
    out["cik"] = cik
    try:
        req = urllib.request.Request(
            f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json",
            headers={"User-Agent": SEC_CONTACT["ua"]})
        with urllib.request.urlopen(req, timeout=40) as resp:
            d = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:
        return out
    facts = d.get("facts") or {}
    cands = []
    for tax, concepts in facts.items():
        for concept in concepts:
            cl = concept.lower()
            if concept == "RevenueRemainingPerformanceObligation":
                cands.append((0, f"{tax}:{concept}", concepts[concept]))
            elif re.search(r"remainingperformanceobligation|backlog", cl) and \
                    not re.search(r"percentage|pressurerelease|tocost", cl):
                cands.append((1, f"{tax}:{concept}", concepts[concept]))
    if not cands:
        return out
    cands.sort(key=lambda c: c[0])
    out["concept"] = cands[0][1]
    by_end = {}
    for entry in ((cands[0][2].get("units") or {}).get("USD") or []):
        try:
            val = float(entry.get("val"))
            end = str(entry.get("end") or "")
            filed = str(entry.get("filed") or "")
            form = str(entry.get("form") or "")
            fp = str(entry.get("fp") or "")
        except Exception:
            continue
        cur = by_end.get(end)
        if cur is None or filed >= cur[1]:
            by_end[end] = (val, filed, form, fp)
    rows = [{"end": e, "val": v, "form": fm, "fp": fp}
            for e, (v, _, fm, fp) in sorted(by_end.items(), reverse=True)]
    out["backlog"] = rows[:6]
    return out

def fetch_business_orders(ticker, cross=None, days_back=120, meta=None):
    """Orchestrator for the Business Orders tab: India announces order wins
    (bseindia/nseindia), the US discloses RPO backlog (SEC XBRL). Always tries
    to attach the market cap (Yahoo bulk quote) for the comparison card;
    meta (the ticker_db entry) fills a missing Indian market cap / name.
    {} on bad input."""
    t = str(ticker or "").upper().strip()
    if not t:
        return {}
    india = t.endswith((".NS", ".BO"))
    out = {"kind": "IN" if india else "US", "ticker": t,
           "market_cap": None, "days": int(days_back)}
    try:
        yq = (fetch_yahoo_quotes_batch([t], chunk=1) or {}).get(t) or {}
        mc = _safe_num(yq.get("marketCap"))
        if mc:
            out["market_cap"] = mc
        if yq.get("longName") or yq.get("shortName"):
            out["company"] = yq.get("longName") or yq.get("shortName")
    except Exception:
        pass
    if india:
        rows, source = fetch_order_announcements_india(t, cross, days_back)
        out["announcements"] = rows
        out["source"] = source
        stated = [r["amount_cr"] for r in rows if r.get("amount_cr")]
        out["stated_sum_cr"] = sum(stated) if stated else 0.0
        out["count_with_amount"] = len(stated)
        # TOTAL order book, dug from concall transcripts / results
        # presentations (screener.in Concalls links + bseindia filings) -
        # the figure brokerage trackers compare across peers
        nse_sym = t[:-3] if t.endswith(".NS") else \
            ((cross or {}).get("bse_to_nse") or {}).get(t[:-3])
        code = t[:-3] if t.endswith(".BO") else \
            ((cross or {}).get("nse_to_bse") or {}).get(t[:-3])
        try:
            fig = fetch_india_order_book_figure(nse_sym or t[:-3], bse_code=code)
        except Exception:
            fig = {}
        out["order_book_fig"] = fig or None
    else:
        try:
            out.update(fetch_us_backlog(t))
        except Exception:
            pass
        out["source"] = "SEC EDGAR XBRL (ASC-606 RPO from 10-K/10-Q filings)"
        names = [out["company"]] if out.get("company") else []
        names += list(_US_GOV_AWARD_ALIASES.get(t, ()))
        try:
            aw = fetch_us_gov_contract_awards(names, days_back)
            out["awards"] = aw["rows"]
            out["awards_count"] = aw["count"]
            out["awards_total_usd"] = aw["total_usd"]
        except Exception:
            out["awards"], out["awards_count"], out["awards_total_usd"] = [], 0, 0.0
        if out.get("awards"):
            out["source"] += " + usaspending.gov federal award records"
    meta = meta or {}
    if not out.get("market_cap") and meta.get("mcap") and india:
        out["market_cap"] = float(meta["mcap"]) * 1e7   # BSE master market cap is in crores
    if not out.get("company") and meta.get("name"):
        out["company"] = meta["name"]
    return out
