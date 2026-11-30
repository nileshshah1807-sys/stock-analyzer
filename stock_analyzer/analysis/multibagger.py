"""Multibagger screen: small, profitable, cash-generating companies with good
returns on capital, bought at a modest P/E (the evidence summarised in
reports/Multibagger stock screening parameters.md). A model screen, not advice.

Two stages: quick_pass() on the cheap bulk quote (market value, P/E) for the
whole universe, then evaluate() on the deep figures of the survivors."""
from __future__ import annotations

# thresholds per market; money in the listing currency (INR / USD)
RULES = {
    "IN": {"mcap": (300e7, 5000e7), "pe_max": 25, "roce": 0.15, "sales_g": 0.12, "profit_g": 0.15,
           "de_max": 50.0, "owner_min": 50.0},
    "US": {"mcap": (150e6, 2e9), "pe_max": 30, "roce": 0.12, "sales_g": 0.10, "profit_g": 0.15,
           "de_max": 100.0, "owner_min": 5.0},
}
MIN_KNOWN = 6       # a stock needs at least this many checks with data to be listed


def market_of(ticker):
    return "IN" if str(ticker).upper().endswith((".NS", ".BO")) else "US"


def _num(v):
    try:
        v = float(v)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def quick_pass(info, market):
    """Stage 1 on the bulk quote: market value in the band and a positive P/E
    within the cap (a positive P/E also means the company is profitable)."""
    r = RULES[market]
    mc, pe = _num((info or {}).get("marketCap")), _num((info or {}).get("trailingPE"))
    return mc is not None and r["mcap"][0] <= mc <= r["mcap"][1] and pe is not None and 0 < pe <= r["pe_max"]


def evaluate(info, market):
    """Every check on the deep figures -> {"checks": [(name, value text, True/False/None)],
    "flags": [red-flag text], "passed": bool, "known": n, "score": n passed, "fcf_yield"}.
    None = no data for that check: it neither passes nor fails the stock."""
    i, r = info or {}, RULES[market]
    pct = lambda v: f"{v * 100:.0f}%"
    checks = []

    def add(name, value, ok, text):
        checks.append((name, text if value is not None else "-", None if value is None else bool(ok)))

    mc, pe = _num(i.get("marketCap")), _num(i.get("trailingPE"))
    unit = 1e7 if market == "IN" else 1e6
    add("Market value", mc, mc is not None and r["mcap"][0] <= mc <= r["mcap"][1],
        f"{mc / unit:,.0f} {'cr' if market == 'IN' else 'M'}" if mc else "")
    add("P/E", pe, pe is not None and 0 < pe <= r["pe_max"], f"{pe:.1f}" if pe else "")
    roce = _num(i.get("roce"))
    if roce is None:
        roce = _num(i.get("returnOnEquity"))      # US: ROE stands in for ROCE / ROIC
    avg = _num(i.get("roce3yAvg"))
    add("ROCE / ROE", roce, roce is not None and roce >= r["roce"] and (avg is None or avg >= r["roce"]),
        pct(roce) + (f" (3y {pct(avg)})" if avg is not None else "") if roce is not None else "")
    sg, pg = _num(i.get("salesGrowth5y")), _num(i.get("profitGrowth5y"))
    yrs = i.get("growthYears") or 5
    add("Sales growth", sg, sg is not None and sg >= r["sales_g"] and (market == "IN" or sg <= 0.5),
        f"{pct(sg)} ({yrs}y)" if sg is not None else "")
    add("Profit growth", pg, pg is not None and pg >= r["profit_g"],
        f"{pct(pg)} ({yrs}y)" if pg is not None else "")
    de = _num(i.get("debtToEquity"))              # Yahoo scale: 50 = 0.5x
    add("Debt / equity", de, de is not None and de < r["de_max"], f"{de / 100:.2f}" if de is not None else "")
    fcf3, fcf = _num(i.get("fcf3y")), _num(i.get("fcfLatest"))
    add("Free cash flow (3y)", fcf3, fcf3 is not None and fcf3 > 0,
        f"{fcf3 / unit:,.0f} {'cr' if market == 'IN' else 'M'}" if fcf3 is not None else "")
    own = _num(i.get("promoterHolding")) if market == "IN" else (
        _num(i.get("heldPercentInsiders")) * 100 if _num(i.get("heldPercentInsiders")) is not None else None)
    add("Promoter holding" if market == "IN" else "Insider holding", own,
        own is not None and own >= r["owner_min"], f"{own:.1f}%" if own is not None else "")
    ag, eg = _num(i.get("assetGrowth3y")), _num(i.get("ebitdaGrowth3y"))
    add("Assets vs profit growth", ag if eg is not None else None, ag is not None and eg is not None and ag <= eg,
        f"{pct(ag)} vs {pct(eg)}" if ag is not None and eg is not None else "")

    flags = []
    pled = _num(i.get("promoterPledged"))
    if market == "IN" and pled:
        flags.append(f"Promoters pledged {pled:.1f}% of their shares")
    if de is not None and de < 0:
        flags.append("Negative net worth")
    if fcf is not None and fcf < 0 and fcf3 is not None and fcf3 < 0:
        flags.append("Burning cash (free cash flow negative)")
    known = sum(1 for _, _, ok in checks if ok is not None)
    score = sum(1 for _, _, ok in checks if ok)
    return {"checks": checks, "flags": flags, "known": known, "score": score,
            "passed": known >= MIN_KNOWN and score == known and not flags,
            "fcf_yield": (fcf / mc) if fcf is not None and mc else None}
