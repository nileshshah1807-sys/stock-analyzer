"""Daily Top 20 scan engine."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import random
import threading
import time
import yfinance as yf
from stock_analyzer.analysis.scoring import (
    BetaScore, FundamentalAnalysis, MomentumScore, RiskScore, TechnicalScore, _dedupe_top,
    top20_is_scannable_stock, top20_mcap_bucket,
    NewsScore, OwnershipScore, blend_overall)
from stock_analyzer import scan_store
from stock_analyzer.config import (
    CACHE_DIR, INDIA_TICKERS, RATING_POSITIVE, TOP20_BSE_CAP, TOP20_BSE_FALLBACK_MAX, TOP20_BSE_FALLBACK_MIN_CR,
    TOP20_DEEP_MCAP, TOP20_DEEP_N,
    TOP20_DEEP_PER_SEGMENT, TOP20_DEEP_WORKERS, TOP20_INFO_TTL, TOP20_INR_PER_USD,
    TOP20_IN_CAP, TOP20_MIN_ADV_IN, TOP20_MIN_ADV_US, TOP20_MIN_BARS, TOP20_MIN_PRICE_IN,
    TOP20_MIN_PRICE_US, TOP20_PRICE_PERIOD, TOP20_US_CAP, TOP20_W_BETA, TOP20_W_FUND,
    TOP20_W_MOM, TOP20_W_NEWS, TOP20_W_OWN, TOP20_W_RISK, TOP20_W_TECH, US_TICKERS, _BUILTIN_US_ETFS,
    _INFO_CACHE_KEYS)
from stock_analyzer.storage import write_json_atomic
from stock_analyzer.logsetup import log
from stock_analyzer.sources.exchanges import build_isin_cross_map, load_symbol_master_cache
from stock_analyzer.sources.india import (
    fetch_bse_history, fetch_india_official_info, fetch_screener_fundamentals, unify_indian_pe)
from stock_analyzer.sources.news import NewsFetcher
from stock_analyzer.sources.symbols import yahoo_symbol
from stock_analyzer.sources.yahoo import (
    _yahoo_quote_session, fetch_us_deep_fundamentals, fetch_yahoo_quotes_batch)
from stock_analyzer.utils import _is_rate_limit, _yf_info_normalized

class Top20ScanMixin:
    """Daily Top 20 scan engine: universe, batch prices, fundamentals layers, scoring."""
    def _top20_universe(self):
        """(US, NSE, BSE) scan lists, caps applied.

        India covers BOTH exchanges: every nseindia.com equity symbol (X.NS)
        plus every ACTIVE bseindia.com scrip (numeric code .BO) that is NOT
        also listed on NSE - X / XT (BSE-only) and M / MT / MS (BSE SME)
        groups included. A dual-listed company is scanned ONCE, through its
        NSE listing: the report keeps one row per company anyway (the more
        liquid listing), so its BSE twin only doubled the downloads.
        BSE entries are ordered by official market cap (largest first) so any
        cap keeps the biggest scrips. A cap of 0 means "no cap". The built-in
        lists are the offline fallback."""
        db = getattr(self, "ticker_db", {}) or {}
        # USER RULE: only operating-company STOCKS listed on NYSE, NASDAQ,
        # NSE or BSE. ETFs are excluded (official master flags plus
        # name/symbol detection), as are US listings on NYSE American /
        # NYSE Arca / Cboe / IEX.
        us_all = sorted(t for t, m in db.items()
                        if m.get("region") == "US" and not t.endswith((".NS", ".BO"))
                        and top20_is_scannable_stock(t, m))
        nse_all = sorted(t for t, m in db.items()
                         if m.get("region") == "IN" and t.endswith(".NS")
                         and top20_is_scannable_stock(t, m))
        nse_set = set(nse_all)
        bse_all = sorted((t for t, m in db.items()
                          if m.get("region") == "IN" and t.endswith(".BO")
                          and m.get("twin") not in nse_set
                          and top20_is_scannable_stock(t, m)),
                         key=lambda t: (-(db[t].get("mcap") or 0), t))
        # Fall back to the small top-level lists if the DB somehow isn't built
        if not us_all:
            us_all = sorted(t for t in US_TICKERS if t not in _BUILTIN_US_ETFS)
        if not nse_all and not bse_all:
            nse_all = sorted(t for t in INDIA_TICKERS if ".NS" in t)
            twins = {t[:-3] for t in nse_all}
            bse_all = sorted(t for t in INDIA_TICKERS if ".BO" in t and t[:-3] not in twins)
        def cap(lst, n):
            return lst if not n or n <= 0 else lst[:n]
        return cap(us_all, TOP20_US_CAP), cap(nse_all, TOP20_IN_CAP), cap(bse_all, TOP20_BSE_CAP)
    def _top20_market_tickers(self, market="all"):
        """The Top 20 scan universe for the requested market ('us', 'in' or
        'all'), built from the ticker_db - see _top20_universe."""
        us, nse, bse = self._top20_universe()
        if market == "us":
            return us
        if market == "in":
            return nse + bse
        return us + nse + bse
    def _top20_universe_counts(self):
        """Return (us_count, nse_count, bse_only_count) actually scanned (post-cap)."""
        us, nse, bse = self._top20_universe()
        return len(us), len(nse), len(bse)
    def _run_top20_scan(self):
        """Run the scan to score all stocks."""
        # ONE scan at a time: auto-run fires on every open of the tab, so
        # re-opening it (or clicking Run Scan mid-scan) used to start another
        # full-universe scan in parallel - double the rate-limit pressure and
        # two threads overwriting the same results.
        if getattr(self, "_top20_running", False):
            from stock_analyzer.theme import Theme   # UI only: the nightly job and server have no Tk
            self.toast("Top 20 scan already running...", Theme.YELLOW)
            return
        self._top20_running = True
        market = self.score_market_var.get()
        self._top20_scan_market = market
        for widget in self.score_results_frame.winfo_children():
            widget.destroy()
        # scored_stocks is kept until the new rows arrive: a failed scan repaints the last one
        self.score_progress.set(0)
        tickers = self._top20_market_tickers(market)
        total = len(tickers)
        self.score_status_var.set(f"Scanning 0/{total} stocks...")
        def work():
            try:
                self._top20_scan_thread(tickers)
            except Exception as e:
                log.exception("Top-20 scan failed")
                msg = f"Scan failed: {e} - click 'Run Scan' to retry"
                self.after(0, lambda: self.score_status_var.set(msg))
                self.after(0, self._display_top20_results)
            finally:
                self._top20_running = False
        threading.Thread(target=work, daemon=True).start()
    def _download_with_retry(self, batch, tries=3, period=None):
        """Batch-download daily OHLCV via yf.download (1y unless `period` says
        otherwise), retrying on rate limits. 1y (vs 3mo) costs nothing in
        request count and enables the Golden Cross check, relative strength
        and 1y risk metrics."""
        delay = 1.0
        last = None
        for attempt in range(tries):
            try:
                return yf.download(batch, period=period or TOP20_PRICE_PERIOD, interval="1d", group_by="ticker",
                                   threads=True, progress=False, auto_adjust=True, prepost=False)
            except Exception as e:
                last = e
                if attempt == tries - 1:
                    break
                if _is_rate_limit(e):
                    time.sleep(delay + random.uniform(0, 0.5))
                    delay *= 2
                else:
                    time.sleep(0.5)
        if last is not None:
            raise last
        return None
    def _top20_passes_hard_filters(self, t, data):
        """Hard exclusion gates for the Top 20 scan, applied BEFORE the
        fundamentals fetch so nothing is wasted on untradeable counters:
        - penny-stock floor (last price below TOP20_MIN_PRICE_IN/US), and
        - liquidity floor (20-day avg daily traded value below
          TOP20_MIN_ADV_IN/US -> can't enter/exit such a position safely).
        A 0 threshold disables that gate. A gate never rejects on our own
        math errors (fail-open)."""
        try:
            india = t.endswith((".NS", ".BO"))
            close = data["Close"].astype(float).dropna()
            if close.empty:
                return False
            price_floor = TOP20_MIN_PRICE_IN if india else TOP20_MIN_PRICE_US
            if price_floor > 0 and float(close.iloc[-1]) < price_floor:
                return False
            adv_floor = TOP20_MIN_ADV_IN if india else TOP20_MIN_ADV_US
            if adv_floor > 0:
                vols = data["Volume"].fillna(0.0).astype(float)
                adv = float((close * vols).tail(20).mean())
                if adv < adv_floor:
                    return False
        except Exception:
            return True
        return True
    def _top20_benchmark_closes(self):
        """One small batched download of the benchmark indices (NIFTY 50,
        SENSEX, S&P 500) for the relative-strength check. Fail-soft: returns
        None values if Yahoo is throttling; scores then just skip that check."""
        out = {"IN": None, "US": None}
        try:
            data = self._download_with_retry(["^NSEI", "^BSESN", "^GSPC"], tries=2)
            if data is None or getattr(data, "empty", True):
                return out
            def closes(t):
                try:
                    sub = data[t] if t in data else None
                    if sub is None:
                        return None
                    c = sub["Close"].dropna()
                    return c if len(c) > 126 else None   # keep the DATE index
                except Exception:
                    return None
            out["IN"] = closes("^NSEI") if closes("^NSEI") is not None else closes("^BSESN")
            out["BSESN"] = closes("^BSESN")   # .BO scrips regress on their OWN index
            out["US"] = closes("^GSPC")
        except Exception as e:
            log.debug(f"benchmark download failed (relative strength off): {e}")
        return out
    def _batch_download_prices(self, tickers, batch_size=100):
        """Download price history for ALL tickers in parallel batches (fast path).

        Replaces thousands of individual .history() calls with a handful of

        internally-threaded yf.download batch calls. Returns {ticker: DataFrame}.

        """
        out = {}
        n = len(tickers)
        nbatches = (n + batch_size - 1) // batch_size if n else 0
        throttled = set()   # tickers Yahoo rate-limited (not 'no data')
        def fetch(pairs):
            """pairs: [(app ticker, Yahoo symbol)] -> fills `out`."""
            ysyms = list(dict.fromkeys(y for _, y in pairs))
            try:
                data = self._download_with_retry(ysyms)
            except Exception as e:
                log.debug(f"batch download failed: {e}")
                if _is_rate_limit(e):
                    throttled.update(t for t, _ in pairs)
                return
            try:   # yfinance swallows per-ticker failures; its error table tells
                errs = dict(getattr(getattr(yf, "shared", None), "_ERRORS", None) or {})
            except Exception:
                errs = {}
            if data is None or getattr(data, "empty", True):
                # yfinance 1.x keeps no error table: a wholly empty batch is a throttle
                throttled.update(t for t, y in pairs if not errs or _is_rate_limit(errs.get(y, "")))
                return
            for t, y in pairs:
                sub = None
                try:
                    if len(ysyms) == 1:
                        sub = data
                    elif y in data:
                        sub = data[y]
                    if sub is not None and not sub.empty:
                        # a batch shares one union date index: drop the rows
                        # this stock did not trade on (NaN close) - a trailing
                        # NaN made every 'last price' check in the scores False
                        sub = sub.dropna(how="all")
                        if "Close" in sub:
                            sub = sub.dropna(subset=["Close"])
                except Exception:
                    sub = None
                if sub is not None and len(sub) >= 2:
                    out[t] = sub
                elif _is_rate_limit(errs.get(y, "")):
                    throttled.add(t)
        for bi, i in enumerate(range(0, n, batch_size)):
            # under Yahoo's own symbols (BSE scrips are listed by scrip ID)
            fetch([(t, yahoo_symbol(t)) for t in tickers[i:i + batch_size]])
            frac = 0.05 + 0.15 * ((bi + 1) / nbatches if nbatches else 1.0)
            self.after(0, lambda f=frac: self.score_progress.set(f))
            self.after(0, lambda b=bi, nb=nbatches: self.score_status_var.set(f"Downloading prices - batch {b+1}/{nb}..."))
        # One recovery round for rate-limited tickers, after a pause - they
        # used to drop out of the scan silently.
        retry = [(t, yahoo_symbol(t)) for t in tickers if t not in out and t in throttled]
        if retry:
            self.after(0, lambda k=len(retry): self.score_status_var.set(
                f"Yahoo rate limit - retrying {k} tickers after a pause..."))
            time.sleep(min(20.0, 4.0 + len(retry) / 50.0))
            for i in range(0, len(retry), batch_size):
                fetch(retry[i:i + batch_size])
        if n:
            log.info(f"Top-20 prices: {len(out)}/{n} tickers have Yahoo history"
                     + (f" ({len(retry)} retried after a rate limit)" if retry else ""))
        return out
    def _official_history_fallback(self, tickers, price_map):
        """BSE-only companies Yahoo has no usable history for still get
        scanned: their year of daily closes + traded volume comes from
        bseindia.com itself (closes only - the scores skip the range-based
        checks for such stocks). One request per company, so it is bounded:
        market cap >= TOP20_BSE_FALLBACK_MIN_CR crore, largest first, at most
        TOP20_BSE_FALLBACK_MAX. Fills price_map in place; returns the number
        of companies recovered."""
        db = getattr(self, "ticker_db", {}) or {}
        def short(t):
            d = price_map.get(t)
            return d is None or len(d) < TOP20_MIN_BARS
        want = [t for t in tickers
                if t.endswith(".BO") and t[:-3].isdigit() and short(t)
                and ((db.get(t) or {}).get("mcap") or 0) >= TOP20_BSE_FALLBACK_MIN_CR]
        want.sort(key=lambda t: -((db.get(t) or {}).get("mcap") or 0))
        want = want[:TOP20_BSE_FALLBACK_MAX] if TOP20_BSE_FALLBACK_MAX > 0 else []
        if not want:
            return 0
        self.after(0, lambda k=len(want): self.score_status_var.set(
            f"bseindia.com price history for {k} BSE-only companies Yahoo lacks..."))
        def one(t):
            time.sleep(random.uniform(0.2, 0.5))      # politeness: 3 at a time, paced
            try:
                return t, fetch_bse_history(t[:-3], "1y")
            except Exception:
                return t, None
        got = 0
        with ThreadPoolExecutor(max_workers=3) as ex:
            for t, df in ex.map(one, want):
                if df is not None and len(df) >= TOP20_MIN_BARS:
                    price_map[t] = df
                    got += 1
        log.info(f"Top-20 prices: bseindia.com history recovered {got}/{len(want)} "
                 "BSE-only companies Yahoo has no history for")
        return got
    def _info_cache(self):
        """Fundamentals disk cache (~/.stock_analyzer_cache/fundamentals_cache.json),
        lazily loaded. Values are {'ts': epoch, 'info': {...lean whitelist...}};
        an empty info dict is a NEGATIVE cache entry (recent failure)."""
        if getattr(self, "_info_cache_data", None) is None:
            data = {}
            try:
                p = os.path.join(CACHE_DIR, "fundamentals_cache.json")
                if os.path.exists(p):
                    with open(p) as f:
                        data = json.load(f)
            except Exception:
                data = {}
            self._info_cache_data = data if isinstance(data, dict) else {}
        return self._info_cache_data
    def _save_info_cache(self):
        """Persist the fundamentals cache: drop entries older than 3 days and
        cap the file at the 8,000 most recent tickers."""
        try:
            cache = getattr(self, "_info_cache_data", None) or {}
            now = time.time()
            items = [(t, e) for t, e in cache.items()
                     if e.get("info") and now - e.get("ts", 0) < 3 * 86400]
            items.sort(key=lambda kv: kv[1].get("ts", 0), reverse=True)
            cache = dict(items[:8000])
            self._info_cache_data = cache
            write_json_atomic(os.path.join(CACHE_DIR, "fundamentals_cache.json"), cache)
        except Exception:
            pass
    def _fetch_info_with_retry(self, ticker, tries=4, deepen=False):
        """Fetch a ticker's fundamentals (.info) with exponential back-off on 429,
        fronted by a TOP20_INFO_TTL disk cache (repeat scans are instant and
        don't re-trigger Yahoo's per-ticker rate limits).

        deepen=True is used by the Top-20 leader pass: a cached entry that only
        holds bulk-quote fields (PE/EPS/PB - a LEAN entry) does NOT satisfy it,
        and it may retry past the 20-minute negative cache. Without this the
        bulk seed POISONED the cache for 12h and the rich .info data (ROE,
        margins, growth, leverage...) was never even attempted."""
        cache = self._info_cache()
        ent = cache.get(ticker)
        lean = dict(ent.get("info") or {}) if ent else {}
        lean_age = (time.time() - ent.get("ts", 0)) if ent else 1e18
        if ent:
            age = time.time() - ent.get("ts", 0)
            if lean and age < TOP20_INFO_TTL:
                rich = any(k in lean for k in (
                    "returnOnEquity", "profitMargins", "debtToEquity",
                    "revenueGrowth", "currentRatio", "pegRatio"))
                if rich or not deepen:
                    return lean
                # lean entry: fall through and try to enrich it with .info
            elif not lean and age < 1200 and not deepen:
                return {}   # negative cache: 20 minutes (deepen may retry now)
        delay = 1.0
        for attempt in range(tries if not (lean and deepen) else 2):
            try:
                if ticker.endswith((".NS", ".BO")):
                    info = _yf_info_normalized(yf.Ticker(yahoo_symbol(ticker)).info)
                else:
                    # US: yfinance's .info has been drowning in Yahoo's 401
                    # "Invalid Crumb" storms for months (the all-33% Fund bug
                    # in the US Top-20 report). Query the SAME quoteSummary v10
                    # endpoint directly with our own cookie+crumb session, the
                    # unauthenticated timeseries API as gap-filler; yf stays as
                    # a last resort only.
                    try:
                        info = fetch_us_deep_fundamentals(ticker)
                    except Exception:
                        info = {}
                    if not info:
                        info = _yf_info_normalized(yf.Ticker(yahoo_symbol(ticker)).info)
                merged = dict(lean)
                for k, v in info.items():
                    if k in _INFO_CACHE_KEYS and v is not None:
                        merged[k] = v
                cache[ticker] = {"ts": time.time(), "info": merged}
                out = dict(lean)
                out.update(info)
                return out
            except Exception as e:
                if attempt == (tries - 1) or (lean and deepen and attempt == 1):
                    log.debug(f"info fetch failed for {ticker}: {e}")
                    # last-resort: yesterday's fundamentals beat an empty dict
                    # (they drift quarterly, not hourly) - but never keep
                    # anything past the 3-day prune horizon
                    if lean and lean_age < 3 * 86400:
                        return lean
                    cache[ticker] = {"ts": time.time(), "info": {}}
                    return {}
                if _is_rate_limit(e):
                    time.sleep(delay + random.uniform(0, 0.5))
                    delay *= 2
                else:
                    time.sleep(0.4)
        return lean if lean else {}
    def _score_fundamental(self, ticker, data, t_pct, m_pct=None, deep=False):
        """Fetch fundamentals and combine with the pre-computed technical score
        into the final Top-20 result dict. Runs in a worker thread.

        deep=False (provisional pass, whole universe): NO per-ticker network
        calls - the bulk Yahoo quote seed plus the 12h disk cache only. Firing
        thousands of per-ticker requests at Yahoo/NSE/BSE is what trips their
        IP rate limits and produced the old all-0% Fund/Data report, so those
        calls are reserved for deep=True (the provisional leaders only)."""
        try:
            info = {}
            if not deep:
                ent = self._info_cache().get(ticker)
                if ent and ent.get("info") and \
                        time.time() - ent.get("ts", 0) < TOP20_INFO_TTL:
                    info.update(ent["info"])
                # bulk quote seed is fresher than the disk cache - it wins
                for k, v in ((getattr(self, "_bulk_info", None) or {}).get(ticker, {})).items():
                    if v not in (None, "", "N/A"):
                        info[k] = v
            else:
                # Deep pass (leaders only), India layered OFFICIAL-FIRST so an
                # Indian scan does not depend on Yahoo at all:
                #  (1) bulk Yahoo v7 quote seed (nice-to-have base),
                #  (2) official exchange data (nseindia.com + bseindia.com via
                #      the ISIN cross-listing) - authoritative, overrides seed,
                #  (3) yf .info only FILLS gaps the official sources lack (ROE,
                #      margins, growth...); it can no longer clobber exchange
                #      numbers and its absence never zeroes an Indian row.
                info = dict((getattr(self, "_bulk_info", None) or {}).get(ticker, {}))
                if ticker.endswith((".NS", ".BO")):
                    if info.get("trailingPE") is not None:
                        info["peYahoo"] = info["trailingPE"]   # the bulk seed is Yahoo's figure
                    # (2) official exchanges (authoritative PE/EPS/series)
                    try:
                        official = fetch_india_official_info(
                            ticker, getattr(self, "_isin_cross", None) or {})
                    except Exception:
                        official = {}
                    for k, v in official.items():
                        if v not in (None, "", "N/A"):
                            info[k] = v
                    # (3) screener.in deep metrics (ROE/D-E/margins/growth/PEG)
                    #     - fills the gaps the official quote APIs don't carry
                    #     and supplies the consolidated P/E. Keyed by NSE
                    #     symbol, and by BSE scrip code for BSE-only companies.
                    sym_for_scr = ticker[:-3] if ticker.endswith(".NS") else \
                        ((getattr(self, "_isin_cross", {}) or {}).get("bse_to_nse", {}).get(ticker[:-3])
                         or ticker[:-3])
                    if sym_for_scr:
                        try:
                            scr = fetch_screener_fundamentals(sym_for_scr) or {}
                        except Exception:
                            scr = {}
                        for k, v in scr.items():
                            if v not in (None, "", "N/A") and k not in info:
                                info[k] = v
                # (4) yf .info ONLY fills gaps the Indian sources left (ROE etc.) -
                #     it can no longer clobber exchange numbers; on a Yahoo-blocked
                #     connection this simply adds nothing and Indian rows still score.
                full = self._fetch_info_with_retry(ticker, deepen=True)
                for k, v in full.items():
                    if v not in (None, "", "N/A") and k not in info:
                        info[k] = v
                if ticker.endswith((".NS", ".BO")):
                    unify_indian_pe(info)   # one P/E per company (consolidated first)
            # Persist everything the deep pass assembled (official exchanges,
            # screener.in, yahoo) so tomorrow's scan reuses it and the
            # politeness schedule stays gentle on every source.
            if deep and len(info) >= 4:
                try:
                    self._info_cache()[ticker] = {"ts": time.time(), "info": {
                        k: v for k, v in info.items() if k in _INFO_CACHE_KEYS and v is not None}}
                except Exception:
                    pass
            # sector-aware fundamentals: family rules always, and P/E / P/B
            # vs this scan's own (market, sector) medians when enough peers
            _db_meta = (getattr(self, "ticker_db", {}) or {}).get(ticker, {}) or {}
            family = FundamentalAnalysis.sector_family(info, _db_meta)
            peers = FundamentalAnalysis.peers_for(getattr(self, "_sector_stats", None), ticker, family)
            f_score, f_max, f_pct, f_details, f_cov = FundamentalAnalysis.get_score(
                info, peers=peers, family=family)
            r_score, r_max, r_pct, r_details, r_metrics = RiskScore.get_score(
                data, is_india=ticker.endswith((".NS", ".BO")))
            # Beta bucket (10%): ONE method for every market - Dimson beta from
            # 1y daily closes DATE-ALIGNED vs the stock's own index (^NSEI for
            # NSE, ^BSESN for BSE, ^GSPC for the US); the provider's beta only
            # when the regression can't run. (Yahoo's .info beta for Indian
            # scrips is often garbage - 0.152 for RELIANCE vs a real ~0.9 - and
            # mixing its 5Y-monthly US figure with 1y-daily Indian ones put two
            # methods in one ranking.) Higher beta = higher score, per user rule.
            bmk = (getattr(self, "_bench_closes_map", None) or {}).get(BetaScore.bench_key(ticker))
            beta_val, beta_src = BetaScore.select(
                data["Close"] if data is not None else None, bmk, info.get("beta"))
            b_score, b_max, b_pct, b_details = BetaScore.get_score(beta_val)
            f_used = f_pct * f_cov
            db_name = (getattr(self, "ticker_db", {}) or {}).get(ticker, {}).get("name")
            # News (10%): headlines are one request per stock, so only the deep
            # pass reads them - the provisional ranking shares their weight out
            n_pct = None
            if deep:
                try:
                    nres = NewsScore.get_score(NewsFetcher.get_news(
                        ticker, info.get("longName") or db_name or "", max_articles=NewsScore.MAX))
                    n_pct = nres[0] if nres else None
                except Exception:
                    n_pct = None
            ores = OwnershipScore.get_score(info, ticker.endswith((".NS", ".BO")))   # Ownership (10%)
            o_pct = ores[0] if ores else None
            combined_score = blend_overall(f_used, t_pct, m_pct, r_pct, b_pct, n_pct, o_pct)
            try:
                price = float(data["Close"].iloc[-1])
            except Exception:
                price = 0
            company = info.get('longName') or info.get('shortName') or db_name or ticker
            if ticker.endswith(".BO"):
                grp = info.get("bseGroup") or (getattr(self, "ticker_db", {}) or {}).get(ticker, {}).get("group", "")
                if grp in ("M", "MT", "MS"):
                    grp = "SME"
                market = f"BSE-{grp}" if grp else "BSE"
                price_str = f"Rs{price:.2f}" if price else "N/A"
            elif ticker.endswith(".NS"):
                ser = info.get("nseSeries") or (getattr(self, "ticker_db", {}) or {}).get(ticker, {}).get("series", "")
                if ser == "SM":
                    ser = "SME"
                market = f"NSE-{ser}" if ser and ser != "EQ" else "NSE"
                price_str = f"Rs{price:.2f}" if price else "N/A"
            else:
                market = "US"
                price_str = f"${price:.2f}" if price else "N/A"
            return {'ticker': ticker, 'company': company[:40], 'market': market,
                    'price': price_str, 'price_num': price,
                    'fundamental': f_pct, 'fundamental_adj': f_used,
                    'technical': t_pct,
                    'combined': combined_score, 'risk': r_pct, 'momentum': m_pct or 0.0,
                    'beta': beta_val, 'beta_pct': b_pct, 'beta_src': beta_src,
                    'news': n_pct, 'ownership': o_pct,
                    'family': family,
                    'sector_relative': bool(peers) and max(peers.get("n_pe") or 0, peers.get("n_pb") or 0)
                    >= FundamentalAnalysis.PEER_MIN,
                    'coverage': f_cov, 'risk_metrics': r_metrics, 'data': data, 'info': info}
        except Exception as e:
            log.debug(f"fundamental scoring error for {ticker}: {e}")
            return None
    def _save_scan_snapshot(self, bench, inr_per_usd):
        """Write the finished scan to disk: the 'last scan' the Top 20 tab
        restores after a restart, and one entry in the history the track
        record is computed from (with the index levels at scan time)."""
        try:
            levels = {}
            for key, ser in (bench or {}).items():
                try:
                    levels[key] = float(ser.iloc[-1]) if ser is not None and len(ser) else None
                except Exception:
                    levels[key] = None
            snap = scan_store.make_snapshot(
                self.scored_stocks, market=getattr(self, "_top20_scan_market", "all"),
                total_scored=getattr(self, "_top20_total_scored", 0),
                buy_pool=getattr(self, "_buy_pool_size", 0), hidden=getattr(self, "_top20_hidden", 0),
                fund_off=getattr(self, "_top20_fund_off", False),
                fund_partial=getattr(self, "_top20_fund_partial", False),
                inr_per_usd=inr_per_usd, bench_levels=levels, ts=self._top20_scan_time)
            if snap["rows"]:
                scan_store.save_last_scan(snap, CACHE_DIR)
                scan_store.append_history(snap, CACHE_DIR)
        except Exception:
            log.debug("could not save the scan snapshot", exc_info=True)
    def _top20_scan_thread(self, tickers):
        """Scan + score all tickers, optimized for speed:

        Phase 1: batch-download 3mo price history for every ticker via

                 yf.download (internally threaded) -> compute technical scores.

        Phase 2: fetch fundamentals (.info) concurrently on a thread pool with

                 automatic 429 back-off/retry, then combine into final scores.

        """
        # ---- Phase 0: benchmark indices for the relative-strength check ----
        bench = self._top20_benchmark_closes()
        self._bench_closes_map = bench   # also feeds the new Beta bucket
        # Yahoo's crumb handshake BEFORE the 10k-ticker price download: after it,
        # a cloud IP is rate-limited (429 every night Nov 9-21) and the bulk
        # fundamentals seed found no session. The crumb stays valid 30 min.
        try:
            _yahoo_quote_session()
        except Exception:
            pass
        # ---- Phase 1: batched price download (1y) + technical scores ----
        price_map = self._batch_download_prices(tickers)
        self._official_history_fallback(tickers, price_map)
        if tickers and not price_map:   # a 0-stock "Complete!" hid the outage and blanked the table
            raise RuntimeError(f"Yahoo sent no prices (rate-limited or offline; yfinance "
                               f"{getattr(yf, '__version__', '?')}, this app needs 1.4.1+)")
        candidates = []  # (ticker, data, technical_pct)
        filtered_out = 0  # rejected by the penny/liquidity hard gates
        for t in tickers:
            data = price_map.get(t)
            if data is None or data.empty or len(data) < TOP20_MIN_BARS:
                continue
            if not self._top20_passes_hard_filters(t, data):
                filtered_out += 1
                continue
            try:
                # each stock vs its OWN exchange's index (SENSEX for BSE scrips),
                # the same benchmark the Beta bucket and the Score tab use
                bmk = bench.get(BetaScore.bench_key(t))
                if bmk is None:
                    bmk = bench.get("IN") if t.endswith((".NS", ".BO")) else bench.get("US")
                t_score, t_max, t_pct, t_details = TechnicalScore.get_score(data, bmk)
                m_score, m_max, m_pct, m_details = MomentumScore.get_score(data, bmk)
            except Exception:
                continue
            candidates.append((t, data, t_pct, m_pct))
        self._top20_hidden = filtered_out
        self.after(0, lambda: self.score_progress.set(0.2))
        # ---- Phase 1.5: bulk fundamentals seed (1 request per 80 tickers) ----
        # This is what keeps the scan working when Yahoo blocks per-ticker
        # .info calls: bulk quotes seed PE/EPS/PB/mktcap for every candidate.
        try:
            self.after(0, lambda: self.score_status_var.set("Seeding fundamentals (bulk quotes)..."))
            cache_now = self._info_cache()
            now = time.time()
            todo = [c[0] for c in candidates
                    if not (cache_now.get(c[0], {}).get("info")
                            and now - cache_now[c[0]].get("ts", 0) < TOP20_INFO_TTL)]
            self._bulk_info = fetch_yahoo_quotes_batch(todo) if todo else {}
            for t, inf in self._bulk_info.items():
                if t not in todo:  # safety; todo always contains it
                    continue
                cache_now[t] = {"ts": now, "info":
                                {k: v for k, v in inf.items() if k in _INFO_CACHE_KEYS and v is not None}}
            log.info(f"Top-20 bulk quote seed: {len(self._bulk_info)}/{len(todo)} candidates")
        except Exception as e:
            log.debug(f"bulk quote seed failed: {e}")
            self._bulk_info = {}
        # ---- Phase 1.6: sector peer medians - P/E and P/B per (market x
        # sector family) from THIS scan's own universe, the yardstick that
        # sector-relative valuation is judged against. Uses only data already
        # in hand (bulk seed + disk cache + exchange-master sector labels). ----
        try:
            cache_now = self._info_cache()
            db = getattr(self, "ticker_db", {}) or {}
            peer_rows = []
            for c in candidates:
                t = c[0]
                inf = dict((cache_now.get(t) or {}).get("info") or {})
                inf.update({k: v for k, v in ((self._bulk_info or {}).get(t) or {}).items()
                            if v is not None})
                peer_rows.append(("IN" if t.endswith((".NS", ".BO")) else "US",
                                  FundamentalAnalysis.sector_family(inf, db.get(t)), inf))
            self._sector_stats = FundamentalAnalysis.build_peer_stats(peer_rows)
            usable = sum(1 for e in self._sector_stats.values()
                         if max(e.get("n_pe", 0), e.get("n_pb", 0)) >= FundamentalAnalysis.PEER_MIN)
            log.info(f"Top-20 sector peer groups: {len(self._sector_stats)} ({usable} with enough peers)")
        except Exception as e:
            log.debug(f"sector peer stats failed: {e}")
            self._sector_stats = {}
        # ---- Phase 2: provisional scores for EVERY candidate, using ONLY the
        # bulk quote seed + disk cache (zero per-ticker network calls). Firing
        # .info / nseindia.com / bseindia.com at the whole universe is what
        # trips Yahoo 429s and NSE/BSE 403s - the old all-0% Fund report. ----
        scored = []
        cn = len(candidates)
        for i, (t, data, tpct, mpct) in enumerate(candidates, 1):
            try:
                res = self._score_fundamental(t, data, tpct, mpct, deep=False)
            except Exception as e:
                log.debug(f"provisional scoring error for {t}: {e}")
                res = None
            if res is not None:
                scored.append(res)
            if cn and (i % 150 == 0 or i == cn):
                frac = 0.2 + 0.4 * (i / cn)
                self.after(0, lambda f=frac: self.score_progress.set(f))
                self.after(0, lambda i=i, c=cn: self.score_status_var.set(
                    f"Provisional scores {i}/{c}..."))
        scored.sort(key=lambda x: x['combined'], reverse=True)
        # ---- Phase 3: deep fundamentals for the provisional leaders ONLY ----
        # ~60 polite per-ticker fetches survive every rate limiter; the report
        # rows all come from this leader set, so the Fund./Data columns are real.
        # Indian leaders read the OFFICIAL exchanges first (nseindia.com +
        # bseindia.com cross-listed via ISIN), Yahoo only fills gaps.
        try:
            self._isin_cross = build_isin_cross_map(load_symbol_master_cache())
        except Exception:
            self._isin_cross = {}
        leaders = scored[:min(TOP20_DEEP_N, len(scored))]
        # Market-leader guarantee: also deep-fetch the TOP20_DEEP_MCAP largest
        # companies by market cap even when their provisional rank is low.
        # The bulk quote seed carries no ROE/margins/growth, which wrongly
        # buries quality mega caps beneath cheap small caps at this stage.
        extras = []
        seen_t = {s['ticker'] for s in leaders}
        # LIVE USD/INR for the cross-market size ranking (one quote; a fixed
        # fallback drifts - 83.0 was ~15% off by late 2026, understating every Indian cap)
        inr_per_usd = TOP20_INR_PER_USD
        if any(s['ticker'].endswith((".NS", ".BO")) for s in scored):
            try:
                fxq = (fetch_yahoo_quotes_batch(["INR=X"]) or {}).get("INR=X") or {}
                fx = float(fxq.get("currentPrice") or 0.0)
                if 40.0 < fx < 200.0:
                    inr_per_usd = fx
            except Exception:
                pass
        self._inr_per_usd = inr_per_usd
        if TOP20_DEEP_MCAP:
            def _mcap_usd(s):   # normalize INR caps to USD before cross-market ranking
                mc = (s.get('info') or {}).get('marketCap') or 0.0
                try:
                    mc = float(mc)
                except Exception:
                    mc = 0.0
                if s['ticker'].endswith((".NS", ".BO")):
                    mc = mc / inr_per_usd
                return mc
            for s in sorted(scored, key=_mcap_usd, reverse=True):
                if len(extras) >= TOP20_DEEP_MCAP:
                    break
                if (s['ticker'] not in seen_t
                        and ((s.get('info') or {}).get('marketCap') or 0.0) > 0):
                    extras.append(s)
                    seen_t.add(s['ticker'])
            if extras:
                log.info(f"Top-20: +{len(extras)} market-cap giants forced into the deep pass "
                         f"(e.g. {extras[0]['ticker']})")
        # Stratified cap-segment guarantee: take the provisional leader of EVERY
        # (market x mega/large/mid/micro) bucket so the final report compares
        # mega caps, large caps, mid caps and micro caps of BOTH markets on
        # full 9-metric fundamentals - the "real gems" list the user asked for.
        if TOP20_DEEP_PER_SEGMENT:
            seg_leaders = {}
            for s in scored:   # already sorted by provisional combined desc
                inf = s.get('info') or {}
                ind = s['ticker'].endswith((".NS", ".BO"))
                mc = inf.get('marketCap')
                if not mc:
                    # bseindia.com master stores market cap in CRORES of INR
                    raw = (self.ticker_db.get(s['ticker'], {}) or {}).get('mcap')
                    mc = raw * 1e7 if raw else None
                key = ("IN" if ind else "US", top20_mcap_bucket(mc, ind))
                if key[1] == "unknown":
                    continue
                lst = seg_leaders.setdefault(key, [])
                if len(lst) < TOP20_DEEP_PER_SEGMENT and s['ticker'] not in seen_t:
                    lst.append(s)
            seg_extras = [s for lst in seg_leaders.values() for s in lst]
            if seg_extras:
                for s in seg_extras:
                    seen_t.add(s['ticker'])
                extras += seg_extras
                seg_desc = ", ".join(f"{k[0]}/{k[1]}:{len(v)}"
                                     for k, v in sorted(seg_leaders.items()))
                log.info(f"Top-20: +{len(seg_extras)} cap-segment leaders in deep pass ({seg_desc})")
        leaders = leaders + extras
        done, dn = 0, len(leaders)
        if dn:
            try:
                with ThreadPoolExecutor(max_workers=TOP20_DEEP_WORKERS) as ex:
                    futures = {ex.submit(self._score_fundamental, s['ticker'], s['data'],
                                         s['technical'], s.get('momentum', 0.0), True): s['ticker'] for s in leaders}
                    for fut in as_completed(futures):
                        done += 1
                        t = futures[fut]
                        try:
                            res = fut.result()
                        except Exception as e:
                            log.debug(f"deep scoring error for {t}: {e}")
                            res = None
                        if res is not None:
                            for j, s in enumerate(leaders):
                                if s['ticker'] == t:
                                    leaders[j] = res
                                    break
                        if done % 3 == 0 or done == dn:
                            frac = 0.6 + 0.35 * (done / dn)
                            self.after(0, lambda f=frac: self.score_progress.set(f))
                            self.after(0, lambda d=done, n=dn: self.score_status_var.set(
                                f"Deep fundamentals for leaders {d}/{n}..."))
            except Exception:
                log.exception("Top-20 deep fundamentals phase failed")
        # Rescue pass: leaders that came back with ZERO data usually hit a
        # transient timeout, not a real absence of data (exactly how J&K Bank /
        # JSW Steel once showed Fund=0%/Data=0% inside the report). One polite
        # re-run with fresh sessions rescues nearly all of them.
        weak = [i for i, s in enumerate(leaders) if (s.get('coverage') or 0) <= 0.01][:20]
        if weak:
            self.after(0, lambda n=len(weak): self.score_status_var.set(
                f"Retrying {n} leaders with missing fundamentals..."))
            for wi in weak:
                s = leaders[wi]
                try:
                    res = self._score_fundamental(s['ticker'], s['data'],
                                                  s['technical'], s.get('momentum', 0.0), deep=True)
                except Exception:
                    res = None
                if res is not None and (res.get('coverage') or 0) > (s.get('coverage') or 0):
                    leaders[wi] = res
        leader_set = {s['ticker'] for s in leaders}
        scored = leaders + [s for s in scored if s['ticker'] not in leader_set]   # splice deep rows back in
        # ---- Fundamentals-health assessment, judged on the LEADERS (the rows
        # the report actually shows). Three levels:
        #   offline  : >70% of leaders got NOTHING -> redistribute + warn loudly
        #   partial  : leaders carry official PE/EPS (coverage < 50%) but rich
        #              Yahoo metrics never arrived -> strict formula, soft note
        #   healthy  : full data on most leaders -> strict formula
        panel = leaders if leaders else scored
        n_panel = len(panel)
        have_full = sum(1 for s in panel if (s.get('coverage') or 0) >= 0.5)
        have_any = sum(1 for s in panel if (s.get('coverage') or 0) > 0.01)
        self._top20_fund_off = bool(panel) and have_any / n_panel < 0.3
        self._top20_fund_partial = bool(panel) and not self._top20_fund_off \
            and have_full / n_panel < 0.7
        if self._top20_fund_off:
            log.warning("Top-20: fundamentals broadly unavailable - redistributing weight to Tech+Mom+Risk")
            for s in scored:
                cov = s.get('coverage') or 0
                nw, ow = s.get('news'), s.get('ownership')
                avail = ((TOP20_W_FUND * cov) + TOP20_W_TECH + TOP20_W_MOM + TOP20_W_RISK
                         + (TOP20_W_BETA if s.get('beta') is not None else 0)
                         + (TOP20_W_NEWS if nw is not None else 0) + (TOP20_W_OWN if ow is not None else 0))
                if avail > 0:
                    s['combined'] = ((s.get('fundamental_adj', s['fundamental']) * TOP20_W_FUND)
                                     + s['technical'] * TOP20_W_TECH
                                     + s.get('momentum', 0.0) * TOP20_W_MOM
                                     + s['risk'] * TOP20_W_RISK
                                     + s.get('beta_pct', 0.0) * TOP20_W_BETA
                                     + (nw or 0.0) * TOP20_W_NEWS + (ow or 0.0) * TOP20_W_OWN) / avail
        elif self._top20_fund_partial:
            log.info("Top-20: partial fundamentals (official exchange PE/EPS only)")
        self._save_info_cache()
        # the single-stock Score tab reuses the latest scan's sector medians
        try:
            if self._sector_stats:
                with open(os.path.join(CACHE_DIR, "sector_peer_stats.json"), "w") as f:
                    json.dump({"ts": time.time(), "inr_per_usd": inr_per_usd,
                               "stats": self._sector_stats}, f)
        except Exception:
            pass
        scored.sort(key=lambda x: x['combined'], reverse=True)
        # De-duplicate: an investor wants 20 distinct COMPANIES. The same name
        # listed on NSE + BSE (RELIANCE.NS / 500325.BO) or as US share classes
        # (GOOG / GOOGL) must occupy one slot - the most liquid listing wins.
        # REPORT GATE: the Daily Top 20 lists only POSITIVE-or-better rows
        # (combined >= RATING_POSITIVE) - a NEUTRAL/WEAK stock inside a
        # "Top 20" report is a bug (user requirement). If fewer than 20 clear
        # the bar on a weak day, the report shows the qualifiers plus a note.
        diff_pool = _dedupe_top(scored, min(len(scored), 200))
        buy_pool = [s for s in diff_pool if s['combined'] >= RATING_POSITIVE]
        self._buy_pool_size = len(buy_pool)
        self._top20_total_scored = len(scored)
        self._top20_scan_time = time.time()
        self.scored_stocks = buy_pool[:20]
        self._save_scan_snapshot(bench, inr_per_usd)
        self.after(0, lambda: self._display_top20_results())
        hidden = getattr(self, "_top20_hidden", 0)
        n_show = len(self.scored_stocks)
        done_msg = f"Complete! Scored {len(scored)} stocks - {n_show} POSITIVE-or-better shown"
        if n_show < 20:
            done_msg += f" (only {self._buy_pool_size} cleared the 55% bar today)"
        if hidden:
            done_msg += f"  ({hidden} penny/illiquid skipped)"
        seed_n = len(getattr(self, "_bulk_info", {}) or {})
        live = sum(1 for s in (leaders if leaders else [])
                   if (s.get('coverage') or 0) >= 0.5)
        if self._top20_fund_off:
            done_msg += "  [fundamentals offline - ranked on Technical+Momentum+Risk]"
            if not seed_n:
                done_msg += "  (Yahoo bulk quotes also blocked - check connection)"
        else:
            done_msg += f"  (fundamentals: deep data {live}/{len(leaders)} leaders, bulk seed {seed_n})"
            if getattr(self, "_top20_fund_partial", False):
                done_msg += "  [official exchange data only - deep metrics thin]"
        self.after(0, lambda m=done_msg: self.score_status_var.set(m))
        self.after(0, lambda: self.score_progress.set(1.0))
