"""Scoring model: sector-aware fundamentals, technical, momentum, risk, beta, Top-20 universe rules."""
from __future__ import annotations
import numpy as np
import pandas as pd
import re
from stock_analyzer.analysis.indicators import TechnicalIndicators
from stock_analyzer.config import (
    TOP20_W_BETA, TOP20_W_FUND, TOP20_W_MOM, TOP20_W_NEWS, TOP20_W_OWN, TOP20_W_RISK, TOP20_W_TECH,
    _BUILTIN_US_ETFS)
from stock_analyzer.utils import _company_key, _safe_num, format_debt_equity

def beta_from_closes(closes, bench, min_pts=60):
    """Beta of a stock vs its benchmark from daily closes.

    CRITICAL: when both inputs are pandas Series, they are aligned ON DATE
    first. Naively tail-aligning raw arrays is WRONG whenever one series has
    missing sessions (^NSEI/^GSPC downloads contain NaN holes) - the return
    streams shift out of sync, the correlation collapses to ~0 and every
    beta lands near zero (the all-0% Indian Beta column bug). With date
    alignment RELIANCE vs NIFTY comes out ~0.9, as expected.

    THIN trading (>= 5% of sessions with an unchanged close - stale prices,
    common in Indian small caps) switches the dated path to a Dimson (1979)
    beta: stock returns regressed on the index's previous, same-day and
    next-day returns, slopes summed. Such stocks catch up with market moves a
    session late, and a same-day slope reads their beta far too low. Liquid
    stocks keep the plain same-day slope - for them the lag terms are pure
    noise (MSFT, 1y: 0.99 same-day vs 1.43 Dimson). The legacy undated-array
    path is always a plain same-day slope.
    None when the overlap is too small or the benchmark never moved."""
    try:
        if hasattr(closes, "index") and hasattr(bench, "index") and \
                closes is not None and bench is not None:
            def by_day(s):
                # yf.history() stamps are tz-aware, yf.download()/v8 ones naive:
                # align on the wall-clock trading DAY or they can never join
                s = s.astype(float)
                if isinstance(s.index, pd.DatetimeIndex):
                    s = s.copy()
                    if s.index.tz is not None:
                        s.index = s.index.tz_localize(None)
                    s.index = s.index.normalize()
                    s = s[~s.index.duplicated(keep="last")]
                return s
            j = pd.concat([by_day(closes), by_day(bench)],
                          axis=1, join="inner").dropna()
            if len(j) < min_pts + 1:
                return None
            r = j.pct_change().dropna()
            sr, br = r.iloc[:, 0].values, r.iloc[:, 1].values
            vb = float(np.var(br))
            if vb <= 0:
                return None
            thin = float(np.mean(sr == 0.0)) >= 0.05
            if thin and len(sr) >= min_pts + 2:
                y = sr[1:-1]
                X = np.column_stack([np.ones(len(y)), br[:-2], br[1:-1], br[2:]])
                coef = np.linalg.lstsq(X, y, rcond=None)[0]
                beta = float(coef[1] + coef[2] + coef[3])
            else:
                beta = float(np.cov(sr, br)[0, 1] / vb)
            return beta if beta == beta else None
        s = np.asarray(list(closes), dtype=float)
        if bench is None:
            return None
        b = np.asarray(list(bench), dtype=float)
        s = s[~np.isnan(s)]
        b = b[~np.isnan(b)]
        if s.size < min_pts or b.size < min_pts + 1:
            return None
        sr = np.diff(s) / s[:-1]
        br = np.diff(b) / b[:-1]
        n = min(sr.size, br.size)
        sr, br = sr[-n:], br[-n:]
        vb = float(np.var(br))
        if vb <= 0:
            return None
        beta = float(np.cov(sr, br)[0, 1] / vb)
        return beta if beta == beta else None
    except Exception:
        return None

class BetaScore:
    """Beta bucket of the Top-20 overall score (10%): HIGHER beta scores more
    (user-specified criteria). <=0.5 -> 0%, >=2.0 -> 100%, linear between.
    An unavailable beta scores 0 - a row earns nothing it cannot prove."""
    # each stock is measured against its OWN exchange's index
    BENCH_SYMBOL = {"US": "^GSPC", "IN": "^NSEI", "BSESN": "^BSESN"}
    BENCH_NAME = {"US": "S&P 500", "IN": "NIFTY 50", "BSESN": "SENSEX"}
    @staticmethod
    def bench_key(ticker):
        t = str(ticker or "")
        return "BSESN" if t.endswith(".BO") else "IN" if t.endswith(".NS") else "US"
    @staticmethod
    def select(closes, bench, info_beta=None):
        """ONE beta method for every market (the scan used to take Yahoo's
        5Y-monthly figure for US stocks but a 1y-daily regression for Indian
        ones - two methods inside one ranking). Dimson beta from ~1y of daily
        closes vs the stock's own index first; the data provider's beta only
        when that regression can't run (new listing / no index data).
        Returns (beta or None, how it was obtained)."""
        try:
            b = beta_from_closes(closes, bench)
        except Exception:
            b = None
        if b is not None and -5 < b < 10:
            return b, "1y daily vs index"
        try:
            v = float(info_beta)
            if v == v and -5 < v < 10:
                return v, "data provider"
        except Exception:
            pass
        return None, "unavailable"
    @staticmethod
    def get_score(beta_val):
        try:
            b = float(beta_val)
            if b != b:
                raise ValueError
        except Exception:
            return 0.0, 10, 0.0, [("Beta", "n/a", "unavailable", 0)]
        if b <= 0.5:
            pct = 0.0
        elif b >= 2.0:
            pct = 100.0
        else:
            pct = (b - 0.5) / 1.5 * 100.0
        label = ("Explosive" if b >= 2.0 else "Aggressive" if b >= 1.3
                 else "Active" if b >= 1.0 else "Defensive" if b >= 0.5 else "Low/neg")
        return pct / 10.0, 10, pct, [("Beta", f"{b:.2f}", label, round(pct / 10.0, 1))]

_ETF_NAME_RE = re.compile(r"(?i)\bETF\b|\bBEES\b|EXCHANGE[\s-]TRADED")

def top20_is_scannable_stock(ticker, meta):
    """Universe rule for the Daily Top 20 (user requirement): operating-
    company STOCKS listed on NYSE / NASDAQ / NSE / BSE ONLY. ETFs are excluded
    (official master flag upstream, plus name/symbol detection here for the
    Indian boards and built-ins), and US listings on NYSE American / NYSE
    Arca / Cboe / IEX are out of scope."""
    t = str(ticker)
    meta = meta or {}
    region = meta.get("region")
    if region == "US":
        if t in _BUILTIN_US_ETFS:
            return False
        exch = meta.get("exchange") or "US"
        if exch not in ("NYSE", "NASDAQ", "NYSE/NASDAQ", "US", "NYSE/Other"):
            return False
    elif region == "IN":
        if not t.endswith((".NS", ".BO")):
            return False
    else:
        return False
    name = str(meta.get("name") or "")
    if name and _ETF_NAME_RE.search(name):
        return False
    base = t.split(".")[0]
    if base.endswith(("ETF", "BEES", "IETF")):
        return False
    return True

def top20_mcap_bucket(mcap, is_india):
    """Market-cap segment for the Top-20 stratified deep pass. Currency-aware:
    Indian market caps are in INR (Reliance ~Rs 16l cr = 1.6e13), US in USD
    (Apple ~$3T = 3e12), so each market uses its own thresholds.
    mega/large/mid/micro; 'unknown' when no market cap is available."""
    try:
        m = float(mcap)
    except Exception:
        return "unknown"
    if not (m > 0) or m != m:
        return "unknown"
    if is_india:
        # SEBI-style cutoffs in INR
        if m >= 1e12:   # >= Rs 1 lakh crore  -> mega (NIFTY 50 class)
            return "mega"
        if m >= 2e11:   # >= Rs 20,000 crore   -> large
            return "large"
        if m >= 5e9:    # >= Rs 500 crore      -> mid/small
            return "mid"
        return "micro"
    if m >= 2e11:       # >= $200B -> mega
        return "mega"
    if m >= 1e10:       # >= $10B  -> large
        return "large"
    if m >= 3e8:        # >= $300M -> mid/small
        return "mid"
    return "micro"

def _dedupe_top(scored, limit=20):
    """Pick `limit` distinct companies from the combined-sorted results.
    For duplicate listings of one company, keep the most LIQUID listing
    (higher avg daily traded value) at the higher-ranked slot."""
    best, order = {}, []
    for s in scored:
        k = _company_key(s.get("company") or s.get("ticker")) or str(s.get("ticker"))
        if k not in best:
            best[k] = s
            order.append(k)
            continue
        cur = best[k]
        s_adv = (s.get("risk_metrics") or {}).get("adv", 0) or 0
        c_adv = (cur.get("risk_metrics") or {}).get("adv", 0) or 0
        if s_adv > c_adv:
            best[k] = s
    return [best[k] for k in order][:limit]

# ---------- Fundamental ----------
class FundamentalAnalysis:
    @staticmethod
    def promoter_rows(info):
        """The Fundamental tab's promoter section ({} for stocks without data)."""
        hold = _safe_num((info or {}).get("promoterHolding"))
        if hold is None:
            return {}
        if hold < 1:
            return {"Promoter Holding": f"{hold:.2f}% (no promoter group - professionally run, not scored)"}
        pled = _safe_num(info.get("promoterPledged"))
        src = " | ".join(x for x in (info.get("pledgeSource"), info.get("pledgeAsOf")) if x)
        return {"Promoter Holding": f"{hold:.2f}% of all shares",
                "Pledged (of promoter shares)": "N/A" if pled is None else f"{pled:.2f}%",
                "Pledged (of all shares)": "N/A" if pled is None else f"{hold * pled / 100:.2f}%",
                "Unpledged promoter stake": "N/A" if pled is None else f"{hold * (1 - pled / 100):.2f}% of all shares",
                "Source": src or "N/A"}
    @staticmethod
    def analyze(info):
        promoter = FundamentalAnalysis.promoter_rows(info)
        return {**({"Promoter & Pledge": promoter} if promoter else {}), "Valuation": {"P/E Ratio": info.get("trailingPE", "N/A"), "Forward P/E": info.get("forwardPE", "N/A"),
                              "P/B Ratio": info.get("priceToBook", "N/A"), "PEG Ratio": info.get("pegRatio", "N/A")},
                "Profitability": {"Profit Margin": info.get("profitMargins", "N/A"), "ROE": info.get("returnOnEquity", "N/A"),
                                  "ROA": info.get("returnOnAssets", "N/A")},
                "Financial Health": {"Current Ratio": info.get("currentRatio", "N/A"), "Debt/Equity": info.get("debtToEquity", "N/A"),
                                     "Quick Ratio": info.get("quickRatio", "N/A")},
                "Growth": {"Revenue Growth": info.get("revenueGrowth", "N/A"), "Earnings Growth": info.get("earningsGrowth", "N/A")},
                "Dividends": {"Dividend Yield": info.get("dividendYield", "N/A"), "Payout Ratio": info.get("payoutRatio", "N/A")},
                "Company Info": {"Sector": info.get("sector", "N/A"), "Industry": info.get("industry", "N/A"),
                                 "Country": info.get("country", "N/A"), "Beta": info.get("beta", "N/A")}}
    # ---- sector-aware scoring ------------------------------------------
    # One set of cut-offs mis-scores whole industries: a bank's leverage IS
    # its business, software never looks 'cheap' on P/E, utilities run on
    # debt. Per family: (good, fair) per metric; None = not meaningful for
    # that family - dropped from the score AND the coverage denominator.
    # These are starting points; tune them here.
    SECTOR_RULES = {
        "default":     {"pe": (15, 25), "pb": (3, 8),   "roe": (0.20, 0.10), "de": (50, 100),
                        "pm": (0.20, 0.10), "rg": (0.15, 0.05), "cr": (1.5, 1.0), "peg": (1, 2)},
        "financials":  {"pe": (12, 20), "pb": (1.5, 3), "roe": (0.15, 0.10), "de": None,
                        "pm": (0.20, 0.10), "rg": (0.15, 0.05), "cr": None,       "peg": (1, 2)},
        "technology":  {"pe": (25, 40), "pb": (6, 12),  "roe": (0.20, 0.12), "de": (40, 80),
                        "pm": (0.20, 0.10), "rg": (0.20, 0.08), "cr": (1.5, 1.0), "peg": (1.2, 2.2)},
        "healthcare":  {"pe": (20, 35), "pb": (4, 8),   "roe": (0.18, 0.10), "de": (50, 100),
                        "pm": (0.15, 0.08), "rg": (0.12, 0.05), "cr": (1.5, 1.0), "peg": (1.2, 2.2)},
        "consumer":    {"pe": (20, 35), "pb": (5, 10),  "roe": (0.20, 0.12), "de": (60, 120),
                        "pm": (0.10, 0.05), "rg": (0.10, 0.04), "cr": (1.2, 0.9), "peg": (1.2, 2.2)},
        "industrials": {"pe": (18, 28), "pb": (3, 6),   "roe": (0.15, 0.10), "de": (60, 120),
                        "pm": (0.10, 0.05), "rg": (0.12, 0.05), "cr": (1.3, 1.0), "peg": (1, 2)},
        "materials":   {"pe": (12, 20), "pb": (2, 4),   "roe": (0.15, 0.08), "de": (60, 120),
                        "pm": (0.12, 0.06), "rg": (0.10, 0.03), "cr": (1.5, 1.0), "peg": (1, 2)},
        "energy":      {"pe": (10, 18), "pb": (1.5, 3), "roe": (0.15, 0.08), "de": (60, 120),
                        "pm": (0.10, 0.05), "rg": (0.10, 0.02), "cr": (1.2, 0.9), "peg": (1, 2)},
        "utilities":   {"pe": (15, 22), "pb": (1.5, 3), "roe": (0.12, 0.08), "de": (120, 200),
                        "pm": (0.12, 0.06), "rg": (0.08, 0.03), "cr": (1.0, 0.7), "peg": (1.5, 3)},
        "real_estate": {"pe": (20, 35), "pb": (1.5, 3), "roe": (0.12, 0.06), "de": (100, 175),
                        "pm": (0.25, 0.10), "rg": (0.10, 0.04), "cr": (1.2, 0.8), "peg": (1.5, 3)},
        "telecom":     {"pe": (15, 25), "pb": (2.5, 5), "roe": (0.12, 0.07), "de": (100, 175),
                        "pm": (0.12, 0.06), "rg": (0.08, 0.03), "cr": (1.0, 0.7), "peg": (1.5, 3)},
    }
    FAMILY_NAMES = {"default": "General", "financials": "Financials", "technology": "Technology",
                    "healthcare": "Healthcare", "consumer": "Consumer", "industrials": "Industrials",
                    "materials": "Materials", "energy": "Energy", "utilities": "Utilities",
                    "real_estate": "Real Estate", "telecom": "Telecom"}
    # Matched against the INDUSTRY text first, then the sector (Yahoo, NASDAQ,
    # nseindia.com and bseindia.com all label differently). Order matters:
    # 'Gas Distribution' is a utility before it is energy, 'Biotechnology' is
    # healthcare before it is technology. A keyword written as a regex
    # (r"\bpower\b") must match as a whole word - plain 'iron' also sat
    # inside 'environmental'.
    FAMILY_KEYWORDS = (
        ("real_estate", ("real estate", "reit", "realty", "residential, commercial",
                         "residential commercial")),
        ("financials", ("bank", "financ", "nbfc", "non banking", "insurance", "capital market",
                        "asset management", "credit services", "lending", "broker", "mortgage",
                        "stock exchange")),
        ("consumer", ("edible oil",)),          # an FMCG label, not an oil company
        ("utilities", ("utilit", "power generation", "power distribution", "power transmission",
                       "gas distribution", "water supply", "independent power", r"\bpower\b")),
        ("telecom", ("telecom", "wireless", "cellular")),
        ("healthcare", ("health", "pharma", "biotech", "drug", "medical", "hospital",
                        "diagnostic", "life science")),
        ("technology", ("software", "semiconductor", "information technology", "it services",
                        "it - ", "computer", "internet", "electronic", "technology",
                        "edp services", "data processing")),
        ("energy", ("oil", "gas", "petroleum", "refiner", "coal", "energy", "crude")),
        ("materials", ("chemical", "metal", "steel", "mining", "cement", "paper", "alumin",
                       "copper", "gold", "silver", "fertili", "basic material", "building material",
                       "construction material", "forest material",
                       r"\biron\b", "packaging", "lumber", "agricultural input")),
        ("industrials", ("industrial", "machinery", "capital good", "engineering", "construction",
                         "aerospace", "defense", "defence", "infrastructure", "logistic", "transport",
                         "railroad", "airline", "shipping", "trucking", "electrical",
                         "conglomerate", "waste", "staffing", "building product", "cable")),
        ("consumer", ("consumer", "retail", "fmcg", "food", "beverage", "apparel", "textile",
                      "auto", "vehicle", "cars", "restaurant", "household", "personal product",
                      "leisure", "hotel", "lodging", "entertainment", "media", "tobacco",
                      "footwear", "luxury", "travel", "gaming", "education", "furnish", "jewel")),
    )
    PEER_MIN = 12   # peers of one (market, family) needed before medians are trusted
    @staticmethod
    def sector_family(info, meta=None):
        """Classify a company into a SECTOR_RULES family from the sector /
        industry labels in its info (or ticker-db meta as a fallback).
        'default' when nothing matches or no label exists."""
        info = info or {}
        meta = meta or {}
        ind = str(info.get("industry") or meta.get("industry") or "").lower()
        sec = str(info.get("sector") or meta.get("sector") or "").lower()
        for text in (ind, sec):
            if not text or text in ("n/a", "-", "none", "null"):
                continue
            for fam, words in FundamentalAnalysis.FAMILY_KEYWORDS:
                if any((re.search(w, text) is not None) if w.startswith("\\b") else (w in text)
                       for w in words):
                    return fam
        return "default"
    @staticmethod
    def build_peer_stats(rows):
        """Median P/E and P/B per (market, family) from the Top-20 scan's own
        universe - rows are (market, family, info). Keys 'US|technology'."""
        buckets = {}
        for mkt, fam, info in rows:
            if not fam or fam == "default":
                continue
            b = buckets.setdefault(f"{mkt}|{fam}", {"pe": [], "pb": []})
            for key, lst, hi in (("trailingPE", b["pe"], 300.0), ("priceToBook", b["pb"], 100.0)):
                try:
                    v = float((info or {}).get(key))
                except Exception:
                    continue
                if v == v and 0 < v < hi:
                    lst.append(v)
        out = {}
        for k, b in buckets.items():
            e = {"n_pe": len(b["pe"]), "n_pb": len(b["pb"])}
            if b["pe"]:
                e["pe"] = float(np.median(b["pe"]))
            if b["pb"]:
                e["pb"] = float(np.median(b["pb"]))
            out[k] = e
        return out
    @staticmethod
    def peers_for(stats, ticker, family):
        """The (market, family) peer medians for one stock, or None."""
        if not stats or not family or family == "default":
            return None
        mkt = "IN" if str(ticker or "").endswith((".NS", ".BO")) else "US"
        return (stats or {}).get(f"{mkt}|{family}")
    @staticmethod
    def get_score(info, peers=None, family=None, meta=None):
        """Fundamental score. family: SECTOR_RULES key (classified from the
        info/meta labels when None). peers: {'pe', 'n_pe', 'pb', 'n_pb'}
        sector medians - when enough peers exist, P/E and P/B are judged
        against the SECTOR median instead of fixed cut-offs."""
        info = info or {}
        fam = family or FundamentalAnalysis.sector_family(info, meta)
        rules = FundamentalAnalysis.SECTOR_RULES.get(fam) or FundamentalAnalysis.SECTOR_RULES["default"]
        peers = peers or {}
        score, max_score, details = 0, 0, []
        def check(val, thresholds, name, fmt="{:.2f}", low_good=False, positive_only=False,
                  peer_key=None, show=None):
            nonlocal score, max_score
            if thresholds is None:   # not meaningful for this sector family
                return
            if val is None or val == "N/A":
                return
            try:
                val = float(val)
            except Exception:
                return
            if val != val or (positive_only and val <= 0):
                return   # a negative P/E / P/B is not 'cheap' - EPS check penalises losses
            max_score += 10
            good, fair = thresholds
            med = peers.get(peer_key) if peer_key else None
            rel = (med is not None and 3.0 <= med <= 200.0
                   and (peers.get("n_" + peer_key) or 0) >= FundamentalAnalysis.PEER_MIN)
            if rel:
                good, fair = med * 0.8, med * 1.2
            if low_good:
                if val < good:
                    s, label = 10, "Cheap vs sector" if rel else "Undervalued"
                elif val < fair:
                    s, label = 6, "In line w/ sector" if rel else "Fair"
                else:
                    s, label = 2, "Rich vs sector" if rel else "High"
            else:
                if val > good:
                    s, label = 10, "Excellent"
                elif val > fair:
                    s, label = 6, "Good"
                else:
                    s, label = 2, "Poor"
            score += s
            try:
                v_str = show(val) if show else fmt.format(val) if isinstance(val, float) else str(val)
            except Exception:
                v_str = str(val)
            if rel:
                v_str += f" (sector {med:.1f})"
            details.append((name, v_str, label, s))
        check(info.get("trailingPE"), rules["pe"], "P/E Ratio", low_good=True,
              positive_only=True, peer_key="pe")
        check(info.get("priceToBook"), rules["pb"], "P/B Ratio", low_good=True,
              positive_only=True, peer_key="pb")
        check(info.get("returnOnEquity"), rules["roe"], "ROE", "{:.2%}")
        # 0.0 (debt-free) is a real, scorable value
        check(info.get("debtToEquity"), rules["de"], "Debt/Equity", low_good=True,
              show=format_debt_equity)   # thresholds are on the sources' percent scale
        check(info.get("profitMargins"), rules["pm"], "Profit Margin", "{:.2%}")
        check(info.get("revenueGrowth"), rules["rg"], "Revenue Growth", "{:.2%}")
        check(info.get("currentRatio"), rules["cr"], "Current Ratio")
        check(info.get("pegRatio"), rules["peg"], "PEG Ratio", low_good=True, positive_only=True)
        # (2) Earnings quality: EPS is hard data every exchange publishes -
        #     present = real information (counts toward coverage); negative
        #     EPS is NOT neutral (loss-makers are penalised).
        eps = info.get("trailingEps")
        if eps is not None:
            try:
                eps = float(eps)
                max_score += 10
                if eps >= 0:
                    score += 10
                    details.append(("Earnings", f"EPS {eps:.2f}", "Profitable", 10))
                else:
                    score = max(0, score - 15)
                    details.append(("Earnings", f"EPS {eps:.2f}", "Loss-making (-15)", -15))
            except Exception:
                pass
        # (1) Coverage: max_score only counts metrics that were present, so a
        #     thin-data stock could fake 100%. Coverage (0..1) tells the caller
        #     how much information the score stands on - out of the checks that
        #     APPLY to this sector (a bank isn't 'missing' a current ratio).
        applicable = 1 + sum(1 for k in ("pe", "pb", "roe", "de", "pm", "rg", "cr", "peg")
                             if rules.get(k) is not None)
        coverage = min(1.0, max_score / (applicable * 10.0))
        pct = (score / max_score * 100) if max_score > 0 else 0
        pct = max(0.0, min(100.0, pct))
        return score, max_score, pct, details, coverage

class TechnicalScore:
    @staticmethod
    def get_score(data, bench=None):
        """Technical score: indicator STATE (SMA20/RSI/MACD/Bollinger/Stochastic/
        Volume, max 60 pts), read as TREND CONFIRMATION - the same direction the
        Momentum bucket rewards. (It used to pay full points for 'oversold'
        readings, i.e. for falling stocks, which cancelled Momentum out.)
        Close-only histories (bseindia.com fallback: High = Low = Close) skip
        the range-based Stochastic check. The 'bench' argument is vestigial -
        relative strength lives in MomentumScore."""
        score, max_score, details = 0, 0, []
        if len(data) < 50:
            return 0, 0, 0, details
        close_only = TechnicalIndicators.is_close_only(data)
        close = data["Close"].iloc[-1]
        sma20 = TechnicalIndicators.SMA(data, 20).iloc[-1]
        if pd.notna(sma20):
            max_score += 10
            if close > sma20:
                score += 10
                details.append(("Price > SMA20", f"{close:.2f}", "Bullish", 10))
            else:
                score += 2
                details.append(("Price < SMA20", f"{close:.2f}", "Bearish", 2))
        # (Golden-cross and index relative-strength checks now live in
        #  MomentumScore - they are trend-continuation, not oscillator state.)
        # RSI as strength: healthy uptrends run 55-70; above 80 is stretched;
        # below 45 the stock is losing strength (not a bargain)
        rsi = TechnicalIndicators.RSI(data).iloc[-1]
        if pd.notna(rsi):
            max_score += 10
            if rsi > 80:
                pts, lab = 4, "Overbought (stretched)"
            elif rsi >= 70:
                pts, lab = 7, "Strong, near overbought"
            elif rsi >= 55:
                pts, lab = 10, "Bullish strength"
            elif rsi >= 45:
                pts, lab = 6, "Neutral"
            elif rsi >= 30:
                pts, lab = 3, "Weak"
            else:
                pts, lab = 1, "Oversold (downtrend)"
            score += pts
            details.append(("RSI", f"{rsi:.1f}", lab, pts))
        macd_l, sig_l, _ = TechnicalIndicators.MACD(data)
        if pd.notna(macd_l.iloc[-1]) and pd.notna(sig_l.iloc[-1]):
            max_score += 10
            if macd_l.iloc[-1] > sig_l.iloc[-1]:
                score += 10
                details.append(("MACD", "Above Signal", "Bullish", 10))
            else:
                score += 2
                details.append(("MACD", "Below Signal", "Bearish", 2))
        # Bollinger position: riding the upper half = uptrend
        upper, mid, lower = TechnicalIndicators.BollingerBands(data)
        if pd.notna(lower.iloc[-1]) and pd.notna(upper.iloc[-1]):
            max_score += 10
            if close > upper.iloc[-1]:
                pts, lab, pos = 7, "Stretched", "Above Upper Band"
            elif close >= mid.iloc[-1]:
                pts, lab, pos = 10, "Uptrend", "Upper Half"
            elif close > lower.iloc[-1]:
                pts, lab, pos = 4, "Weak", "Lower Half"
            else:
                pts, lab, pos = 1, "Breakdown", "Below Lower Band"
            score += pts
            details.append(("Bollinger", pos, lab, pts))
        if not close_only:
            k, d = TechnicalIndicators.Stochastic(data)
            kv = k.iloc[-1]
            if pd.notna(kv):
                max_score += 10
                if kv > 80:
                    pts, lab = 7, "Strong, stretched"
                elif kv >= 50:
                    pts, lab = 10, "Bullish"
                elif kv >= 20:
                    pts, lab = 4, "Weak"
                else:
                    pts, lab = 1, "Oversold (weak)"
                score += pts
                details.append(("Stochastic", f"{kv:.1f}", lab, pts))
        # Volume only means something WITH direction: heavy volume on an up
        # day is accumulation, on a down day it's distribution (close-to-close,
        # since close-only data has Open == Close)
        avg_vol = data["Volume"].rolling(20).mean().iloc[-1]
        curr_vol = data["Volume"].iloc[-1]
        prev_close = data["Close"].iloc[-2]
        if pd.notna(avg_vol) and avg_vol > 0 and pd.notna(curr_vol):
            max_score += 10
            up_day = not (pd.notna(prev_close) and close < prev_close)
            if curr_vol > avg_vol * 1.5:
                pts, lab = (10, "High, up day (accumulation)") if up_day else \
                           (1, "High, down day (distribution)")
            elif curr_vol > avg_vol:
                pts, lab = (7, "Above avg, up day") if up_day else (4, "Above avg, down day")
            else:
                pts, lab = 5, "Normal / light"
            score += pts
            details.append(("Volume", f"{curr_vol / 1e6:.1f}M", lab, pts))
        if close_only:
            details.append(("Price data", "close only", "range checks skipped", 0))
        pct = (score / max_score * 100) if max_score > 0 else 0
        return score, max_score, pct, details

class MomentumScore:
    """Price-trend CONTINUATION score (the Top-20 'Momentum' 15% bucket; the
    classic-academic momentum effect is one of the most robust return
    predictors). Pure price action: multi-horizon returns, position vs the
    52-week high, the 50/200-day trend structure, and strength vs the index."""
    @staticmethod
    def get_score(data, bench=None):
        score, max_score, details = 0, 0, []
        if len(data) < 50:
            return 0, 0, 0, details
        try:
            c = data["Close"].astype(float).values
        except Exception:
            return 0, 0, 0, details
        last = float(c[-1])
        # --- 6-month return --- (the workhorse momentum lookback)
        if len(c) >= 127:
            r6 = last / float(c[-127]) - 1.0
            max_score += 20
            if r6 > 0.25: pts, lab = 20, "Very strong"
            elif r6 > 0.10: pts, lab = 16, "Strong"
            elif r6 > 0.0: pts, lab = 11, "Positive"
            elif r6 > -0.10: pts, lab = 5, "Fading"
            else: pts, lab = 1, "Falling"
            score += pts
            details.append(("6M Return", f"{r6 * 100:+.1f}%", lab, pts))
        # --- 3-month return ---
        if len(c) >= 64:
            r3 = last / float(c[-64]) - 1.0
            max_score += 15
            if r3 > 0.12: pts, lab = 15, "Very strong"
            elif r3 > 0.05: pts, lab = 12, "Strong"
            elif r3 > 0.0: pts, lab = 8, "Positive"
            elif r3 > -0.05: pts, lab = 4, "Fading"
            else: pts, lab = 1, "Falling"
            score += pts
            details.append(("3M Return", f"{r3 * 100:+.1f}%", lab, pts))
        # --- 1-month return (trend still alive RIGHT NOW) ---
        r1 = last / float(c[-22]) - 1.0
        max_score += 10
        if r1 > 0.05: pts, lab = 10, "Accelerating"
        elif r1 > 0.0: pts, lab = 7, "Rising"
        elif r1 > -0.03: pts, lab = 4, "Flat"
        else: pts, lab = 1, "Slipping"
        score += pts
        details.append(("1M Return", f"{r1 * 100:+.1f}%", lab, pts))
        # --- distance from the 52-week high: trending stocks hug the highs ---
        hi52 = float(np.max(c[-252:])) if len(c) >= 60 else float(np.max(c))
        if hi52 > 0:
            prox = last / hi52
            max_score += 15
            if prox >= 0.95: pts, lab = 15, "At highs"
            elif prox >= 0.85: pts, lab = 12, "Near highs"
            elif prox >= 0.70: pts, lab = 7, "Off highs"
            else: pts, lab = 2, "Deep pullback"
            score += pts
            details.append(("vs 52W High", f"{prox * 100:.0f}%", lab, pts))
        # --- 50/200-day trend structure (Golden/Death Cross) ---
        if len(data) >= 200:
            sma50 = TechnicalIndicators.SMA(data, 50).iloc[-1]
            sma200 = TechnicalIndicators.SMA(data, 200).iloc[-1]
            max_score += 20
            if pd.notna(sma50) and pd.notna(sma200):
                if sma50 > sma200:
                    above = (last / float(sma50) - 1.0) if sma50 else 0.0
                    if above > 0:
                        pts, lab = 20, "Golden Cross, above SMA50"
                    else:
                        pts, lab = 15, "Golden Cross"
                elif sma50 < sma200:
                    pts, lab = 3, "Death Cross structure"
                else:
                    pts, lab = 8, "Flat structure"
                score += pts
                details.append(("SMA50/200 Trend", "SMA50 > SMA200" if sma50 > sma200 else "SMA50 < SMA200", lab, pts))
        # --- relative strength vs the benchmark index (~6M excess return) ---
        if bench is not None:
            try:
                s_ser, b_ser = data["Close"], bench
                if isinstance(getattr(s_ser, "index", None), pd.DatetimeIndex) and \
                        isinstance(getattr(b_ser, "index", None), pd.DatetimeIndex):
                    # dated inputs: compare the SAME trading days. '126 bars
                    # ago' in each series separately drifts apart whenever the
                    # exchange and the index have different holidays / gaps.
                    def by_day(x):
                        x = x.astype(float).copy()
                        if x.index.tz is not None:
                            x.index = x.index.tz_localize(None)
                        x.index = x.index.normalize()
                        return x[~x.index.duplicated(keep="last")]
                    j = pd.concat([by_day(s_ser), by_day(b_ser)], axis=1, join="inner").dropna()
                    sc, b = j.iloc[:, 0].values, j.iloc[:, 1].values
                else:
                    sc, b = c, np.asarray(bench, dtype=float)
                if len(b) > 126 and len(sc) > 126:
                    rs = float((sc[-1] / sc[-126]) - (b[-1] / b[-126]))
                    max_score += 20
                    if rs > 0.10: pts, lab = 20, "Crushing index"
                    elif rs > 0.03: pts, lab = 15, "Beating index"
                    elif rs > -0.03: pts, lab = 9, "Keeping pace"
                    else: pts, lab = 3, "Lagging index"
                    score += pts
                    details.append(("Rel. Strength 6m", f"{rs * 100:+.1f}%", lab, pts))
            except Exception:
                pass
        pct = (score / max_score * 100) if max_score > 0 else 0
        return score, max_score, pct, details

class RiskScore:
    """Risk composite from ~1y of daily OHLCV: annualized volatility, maximum
    drawdown and average daily traded value (liquidity). The returned
    percentage is a SAFETY score: higher = lower risk. Liquidity thresholds
    differ by market (rupee vs dollar daily turnover)."""
    @staticmethod
    def get_score(data, is_india=False):
        score, max_score, details = 0, 0, []
        metrics = {}
        try:
            close = data["Close"].astype(float).dropna()
            vols = data["Volume"].fillna(0.0).astype(float)
            rets = close.pct_change().dropna()
            if len(rets) < 30:
                return 0, 0, 0.0, details, metrics
            ann_vol = float(rets.std(ddof=1) * np.sqrt(252))
            wealth = (1.0 + rets).cumprod()
            max_dd = float((wealth / wealth.cummax() - 1.0).min())
            adv = float((close * vols).tail(20).mean())
            metrics = {"vol": ann_vol, "max_dd": max_dd, "adv": adv}
            max_score += 10  # volatility: calmer = safer
            if ann_vol <= 0.25:
                s, lab = 10, "Calm"
            elif ann_vol <= 0.40:
                s, lab = 7, "Moderate"
            elif ann_vol <= 0.60:
                s, lab = 4, "Volatile"
            else:
                s, lab = 1, "Wild"
            score += s
            details.append(("Volatility 1y", f"{ann_vol * 100:.0f}% annualized", lab, s))
            max_score += 10  # worst peak-to-trough loss in the year
            if max_dd >= -0.15:
                s, lab = 10, "Shallow"
            elif max_dd >= -0.30:
                s, lab = 7, "Typical"
            elif max_dd >= -0.50:
                s, lab = 4, "Deep"
            else:
                s, lab = 1, "Severe"
            score += s
            details.append(("Max Drawdown 1y", f"{max_dd * 100:.0f}%", lab, s))
            max_score += 10  # liquidity: can you actually exit?
            if is_india:
                steps = [(5e7, 10, "Very liquid"), (1e7, 7, "Liquid"),
                         (2e6, 3, "Thin"), (0, 0, "Illiquid")]
                unit = "Rs"
            else:
                steps = [(1e6, 10, "Very liquid"), (1e5, 7, "Liquid"),
                         (1e4, 3, "Thin"), (0, 0, "Illiquid")]
                unit = "$"
            adv_h = f"{adv / 1e7:.1f} cr" if is_india else f"{adv / 1e6:.1f}M"
            for lim, s, lab in steps:
                if adv >= lim:
                    break
            score += s
            details.append(("Liquidity (avg daily)", f"{unit}{adv_h}", lab, s))
        except Exception:
            return 0, 0, 0.0, details, metrics
        pct = (score / max_score * 100) if max_score > 0 else 0.0
        return score, max_score, pct, details, metrics


# ---------- News (10%) ----------
class NewsScore:
    """Positive minus negative headlines, from the newest MAX headlines
    through the app's local headline engine (AI Summary): 50 = balanced or no
    sentiment words. SHRINK pulls a thin signal toward neutral - 3 positive
    words used to score a flat 100: now 3/0 = 67, 10/0 = 81, 5/5 = 50."""
    MAX = 15
    SHRINK = 6
    @staticmethod
    def get_score(news):
        """(pct, details, positive, negative), or None when there is no news."""
        from stock_analyzer.ai import AISummarizer   # ai imports this module
        titles = [str((n or {}).get("title") or "") for n in (news or [])][:NewsScore.MAX]
        titles = [t for t in titles if t and t != "No title"]
        if not titles:
            return None
        pos = neg = 0
        for t in titles:
            p, q = AISummarizer.headline_sentiment(t)
            pos, neg = pos + p, neg + q
        pct = 50.0 + 50.0 * (pos - neg) / (pos + neg + NewsScore.SHRINK)
        label = ("Positive" if pct >= 60 else "Negative" if pct <= 40 else "Mixed / neutral")
        det = [("Headlines read", str(len(titles)), "", 0),
               ("Positive points", str(pos), "", 0), ("Negative points", str(neg), "", 0),
               ("News tone", f"{pct:.0f}%", label, round(pct / 10))]
        return pct, det, pos, neg


# ---------- Ownership (10%) ----------
class OwnershipScore:
    """India: the promoter group's stake after removing pledged shares (60% or
    more of all shares = 100). US: institutions + mutual funds holding (Yahoo's
    'held by institutions', which counts every 13F filer - fund companies
    included; 80% or more = 100). Linear below. None when there is no figure,
    or (India) no promoter group at all - professionally run companies such
    as ITC (0.02%) are not marked down for it."""
    IN_FULL = 60.0
    US_FULL = 80.0
    @staticmethod
    def get_score(info, is_india):
        """(pct, details), or None."""
        info = info or {}
        if is_india:
            hold = _safe_num(info.get("promoterHolding"))
            if hold is None or hold < 1:
                return None
            pled = _safe_num(info.get("promoterPledged"))
            free = hold * (1 - (pled or 0) / 100)
            pct = min(100.0, free / OwnershipScore.IN_FULL * 100)
            det = [("Promoter holding", f"{hold:.2f}%", "", 0),
                   ("Pledged (of promoter shares)", "N/A" if pled is None else f"{pled:.2f}%",
                    "" if not pled else "reduces the stake", 0),
                   ("Unpledged promoter stake", f"{free:.2f}%", f"full marks at {OwnershipScore.IN_FULL:.0f}%",
                    round(pct / 10))]
            return pct, det
        inst = _safe_num(info.get("heldPercentInstitutions"))
        if inst is None or inst <= 0:
            return None
        held = min(inst * 100, 100.0)    # a fraction; above 100% happens with short interest
        pct = min(100.0, held / OwnershipScore.US_FULL * 100)
        return pct, [("Institutions + mutual funds", f"{held:.1f}%",
                      f"full marks at {OwnershipScore.US_FULL:.0f}%", round(pct / 10))]


def blend_overall(f_used, tech, mom, risk, beta, news=None, own=None):
    """The Overall score on every screen: 30% Fundamentals (coverage-adjusted)
    + 20% Technical + 10% each Momentum, Risk, Beta, News and Ownership. A
    News / Ownership part with no data (None) is left out and its weight
    shared over the others."""
    parts = [(f_used, TOP20_W_FUND), (tech, TOP20_W_TECH), (mom or 0.0, TOP20_W_MOM),
             (risk, TOP20_W_RISK), (beta, TOP20_W_BETA), (news, TOP20_W_NEWS), (own, TOP20_W_OWN)]
    used = [(v, w) for v, w in parts if v is not None]
    total = sum(w for _, w in used)
    return sum(v * w for v, w in used) / total if total else 0.0

