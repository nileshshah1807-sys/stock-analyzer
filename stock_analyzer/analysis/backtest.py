"""Does a high score actually precede better returns?

Two tests, both honest about what they can and cannot show:

1. PRICE-SCORE REPLAY (run_price_backtest). The price-based half of the
   Overall score - Technical 20 + Momentum 10 + Risk 10 + Beta 10 - is
   recomputed at past month-ends using ONLY the bars available on that day,
   stocks are ranked into five groups, and each group's return over the
   following 1 and 3 months is measured against the index. Fundamentals (the
   other 50%) cannot be replayed: no free source publishes what a company's
   P/E or ROE was on a past date, and using today's figures for past dates
   would be cheating (look-ahead).
2. TRACK RECORD (track_record). Every finished Top 20 scan is saved with its
   prices and index levels; later the full-score picks are compared with
   today's prices. This is the true out-of-sample test - it simply needs
   time to accumulate.

Known limits, shown with the results: the replay uses today's listed
companies (survivorship bias), months overlap for the 3-month horizon, and a
year of history is a small sample."""
from __future__ import annotations
import time

import numpy as np
import pandas as pd

from stock_analyzer.analysis.scoring import BetaScore, MomentumScore, RiskScore, TechnicalScore
from stock_analyzer.config import TOP20_W_BETA, TOP20_W_MOM, TOP20_W_RISK, TOP20_W_TECH

PRICE_WEIGHT = TOP20_W_TECH + TOP20_W_MOM + TOP20_W_RISK + TOP20_W_BETA   # 0.50 of the Overall score
GROUPS = 5


def _by_day(obj):
    """Frame / series on a tz-naive, normalised, unique daily index."""
    out = obj.copy()
    idx = pd.DatetimeIndex(out.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    out.index = idx.normalize()
    out = out[~out.index.duplicated(keep="last")]
    return out.sort_index()


def price_score(frame, bench, is_india):
    """The price-based half of the Overall score (0-100), from the same
    scorers and weights the Daily Top 20 uses."""
    t = TechnicalScore.get_score(frame, bench)[2]
    m = MomentumScore.get_score(frame, bench)[2]
    r = RiskScore.get_score(frame, is_india=is_india)[2]
    beta, _ = BetaScore.select(frame["Close"], bench, None)
    b = BetaScore.get_score(beta)[2]
    return (t * TOP20_W_TECH + m * TOP20_W_MOM + r * TOP20_W_RISK + b * TOP20_W_BETA) / PRICE_WEIGHT


def _spearman(a, b):
    ra, rb = pd.Series(a).rank().values, pd.Series(b).rank().values
    if len(ra) < 3 or np.std(ra) == 0 or np.std(rb) == 0:
        return None
    return float(np.corrcoef(ra, rb)[0, 1])


def run_price_backtest(frames, benches, horizons=(21, 63), step=21, window=252, min_bars=200,
                       min_stocks=20, progress=None):
    """Replay the price-based score over the history in `frames`.

    frames:  {ticker: daily OHLCV frame, ideally ~2 years}
    benches: {"US": index closes, "IN": index closes} (date-indexed series)
    Returns {"horizons": {h: {...}}, "dates": [...], "stocks": n, "observations": n,
             "markets": {...}} or {"error": text}. progress(fraction) is called
    as the replay advances."""
    markets = {}
    for t, f in (frames or {}).items():
        if f is None or len(f) < min_bars + min(horizons):
            continue
        mkt = "IN" if str(t).endswith((".NS", ".BO")) else "US"
        f = _by_day(f.dropna(subset=["Close"]))
        # positions are looked up on plain arrays - label slicing per stock and
        # date was most of the run time
        markets.setdefault(mkt, {})[t] = (f, f.index.values, f["Close"].values.astype(float))
    max_h = max(horizons)
    jobs = []                                   # (market, rebalance position)
    cal = {}
    for mkt, group in markets.items():
        bench = benches.get(mkt)
        if bench is None or len(group) < min_stocks:
            continue
        b = _by_day(bench.dropna())
        last = len(b) - 1 - max_h
        pos = []
        while last >= window:
            pos.append(last)
            last -= step
        if pos:
            cal[mkt] = b
            jobs += [(mkt, p) for p in sorted(pos)]
    if not jobs:
        return {"error": "Not enough price history to replay the score (about two years are needed)."}
    per_date = []                                # one entry per (market, date)
    done, total = 0, sum(len(markets[m]) for m, _ in jobs)
    for mkt, p in jobs:
        b = cal[mkt]
        day = b.index[p]
        b_hist = b.iloc[max(0, p - window + 1):p + 1]
        b_fwd = {h: float(b.iloc[p + h] / b.iloc[p] - 1.0) for h in horizons}
        day_fwd = {h: b.index[p + h] for h in horizons}
        rows = []
        day64, stale64 = np.datetime64(day), np.datetime64(day - pd.Timedelta(days=7))
        for t, (f, idx, close) in markets[mkt].items():
            done += 1
            pos = int(idx.searchsorted(day64, side="right"))     # bars up to and including `day`
            if pos < min_bars or idx[pos - 1] < stale64:
                continue                         # not listed yet / not trading then
            c0 = close[pos - 1]
            if not (c0 > 0):
                continue
            try:
                sc = price_score(f.iloc[max(0, pos - window):pos], b_hist, mkt == "IN")
            except Exception:
                continue
            if sc != sc:
                continue
            fwd = {}
            for h in horizons:
                pos_h = int(idx.searchsorted(np.datetime64(day_fwd[h]), side="right"))
                if pos_h > pos:                  # it traded after the scoring day
                    fwd[h] = float(close[pos_h - 1] / c0 - 1.0)
            if len(fwd) == len(horizons):
                rows.append((t, sc, fwd))
        if progress and total:
            progress(done / total)
        if len(rows) >= min_stocks:
            per_date.append({"market": mkt, "date": day, "rows": rows, "bench": b_fwd})
    if not per_date:
        return {"error": "Too few stocks had enough history on the replay dates."}
    out = {"horizons": {}, "dates": sorted({d["date"].strftime("%Y-%m-%d") for d in per_date}),
           "stocks": len({t for d in per_date for t, _, _ in d["rows"]}),
           "observations": sum(len(d["rows"]) for d in per_date),
           "markets": {m: len(markets[m]) for m in cal}, "groups": GROUPS, "ts": time.time()}
    for h in horizons:
        g_ret = [[] for _ in range(GROUPS)]      # per group: one mean return per (market, date)
        g_exc = [[] for _ in range(GROUPS)]
        spreads, ics, top_beats_index = [], [], []
        for d in per_date:
            rows = sorted(d["rows"], key=lambda r: r[1])        # lowest score first
            n = len(rows)
            means = []
            for g in range(GROUPS):
                part = rows[g * n // GROUPS:(g + 1) * n // GROUPS]
                mean = float(np.mean([r[2][h] for r in part]))
                means.append(mean)
                g_ret[g].append(mean)
                g_exc[g].append(mean - d["bench"][h])
            spreads.append(means[-1] - means[0])
            top_beats_index.append(means[-1] > d["bench"][h])
            ic = _spearman([r[1] for r in rows], [r[2][h] for r in rows])
            if ic is not None:
                ics.append(ic)
        k = len(spreads)
        sd = float(np.std(spreads, ddof=1)) if k > 1 else 0.0
        out["horizons"][h] = {
            "group_return": [float(np.mean(x)) for x in g_ret],      # index 0 = lowest scores
            "group_excess": [float(np.mean(x)) for x in g_exc],
            "spread": float(np.mean(spreads)),                       # top group minus bottom group
            "spread_t": float(np.mean(spreads) / (sd / np.sqrt(k))) if sd > 0 else None,
            "top_beats_bottom": float(np.mean([s > 0 for s in spreads])),
            "top_beats_index": float(np.mean(top_beats_index)),
            "ic": float(np.mean(ics)) if ics else None,
            "periods": k}
    return out


def verdict(result, horizon=21):
    """A plain-language reading of a replay result (never a promise)."""
    h = (result.get("horizons") or {}).get(horizon)
    if not h:
        return ""
    spread, wins = h["spread"] * 100, h["top_beats_bottom"] * 100
    t = h.get("spread_t")
    months = max(1, round(horizon / 21))
    fact = (f"Over the following {months} month{'s' if months > 1 else ''}, the top-scored fifth returned "
            f"{spread:+.1f} percentage points versus the bottom fifth on average and beat it in "
            f"{wins:.0f}% of {h['periods']} market-months")
    # |t| of about 2 is the usual bar for 'unlikely to be chance'; with a year
    # of months it is rarely reached - say so instead of over-claiming
    if h["periods"] < 6 or t is None:
        return fact + ". Too few periods to judge."
    if t >= 2.0 and wins >= 60:
        return fact + f" (t = {t:.1f}). That is a consistent edge in this period - not a guarantee it continues."
    if t <= -2.0 and wins <= 40:
        return fact + f" (t = {t:.1f}). In this period the price-based score pointed the wrong way."
    lean = "better" if spread > 0 else "worse"
    return (fact + f" (t = {t:.1f}). High scores did {lean}, but a gap this size is within what chance "
            "alone produces - about 2 is the usual bar. Not proven either way.")


def track_record(history, prices, bench_now, min_age_days=5, now=None):
    """How saved scans' picks did since the scan.

    history:   scan snapshots (scan_store.load_history())
    prices:    {ticker: current price}
    bench_now: {"US": level, "IN": level, "BSESN": level}
    Returns {"scans": [...newest first], "summary": {...} or None}."""
    now = now or time.time()
    scans, all_ret, all_exc = [], [], []
    for snap in history or []:
        age = (now - float(snap.get("ts") or 0)) / 86400.0
        if age < min_age_days:
            continue
        rets, excs = [], []
        for r in snap.get("rows") or []:
            t, p0 = r.get("ticker"), r.get("price_num")
            p1 = prices.get(t)
            if not t or not p0 or not p1 or p0 <= 0 or p1 <= 0:
                continue
            ret = p1 / p0 - 1.0
            key = BetaScore.bench_key(t)
            b0 = (snap.get("bench") or {}).get(key) or \
                (snap.get("bench") or {}).get("IN" if key == "BSESN" else key)
            b1 = bench_now.get(key) or bench_now.get("IN" if key == "BSESN" else key)
            rets.append(ret)
            if b0 and b1 and b0 > 0:
                excs.append(ret - (b1 / b0 - 1.0))
        if not rets:
            continue
        scans.append({"ts": snap["ts"], "market": snap.get("market") or "all", "days": age,
                      "picks": len(rets), "avg_return": float(np.mean(rets)),
                      "avg_excess": float(np.mean(excs)) if excs else None,
                      "pct_up": float(np.mean([x > 0 for x in rets])),
                      "pct_beat_index": float(np.mean([x > 0 for x in excs])) if excs else None})
        all_ret += rets
        all_exc += excs
    scans.sort(key=lambda s: s["ts"], reverse=True)
    summary = None
    if scans:
        summary = {"scans": len(scans), "picks": len(all_ret), "avg_return": float(np.mean(all_ret)),
                   "avg_excess": float(np.mean(all_exc)) if all_exc else None,
                   "pct_up": float(np.mean([x > 0 for x in all_ret])),
                   "pct_beat_index": float(np.mean([x > 0 for x in all_exc])) if all_exc else None}
    return {"scans": scans, "summary": summary}
