"""Loading one stock: fetch pipeline, scoring inputs, offline cache, data freshness."""
from __future__ import annotations
import customtkinter as ctk
from datetime import datetime
import json
from tkinter import messagebox
import os
import pandas as pd
import threading
import time
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
import yfinance as yf
from stock_analyzer.analysis.scoring import (
    BetaScore, FundamentalAnalysis, MomentumScore, RiskScore, TechnicalScore)
from stock_analyzer.config import (
    CACHE_DIR, SCORE_WINDOW_DAYS, TOP20_W_BETA, TOP20_W_FUND, TOP20_W_MOM, TOP20_W_RISK,
    TOP20_W_TECH)
from stock_analyzer.logsetup import log
from stock_analyzer.sources.calendars import nse_holidays
from stock_analyzer.sources.exchanges import build_isin_cross_map, load_symbol_master_cache
from stock_analyzer.sources.news import NewsFetcher
from stock_analyzer.sources.prices import enrich_indian_info, fetch_price_history
from stock_analyzer.sources.symbols import yahoo_symbol
from stock_analyzer.sources.yahoo import fetch_us_deep_fundamentals
from stock_analyzer.storage import DataCache
from stock_analyzer.theme import Theme
from stock_analyzer.utils import (
    _clean_price_frame, _fmt_asof, _yf_info_normalized, retry_call, sanitize_ticker)

class AnalysisMixin:
    """Loading one stock: fetch pipeline, scoring inputs, offline cache, data freshness."""
    def analyze_ticker(self, ticker):
        self.ticker_var.set(ticker)
        self.tabs.set("Overview")
        self.fetch_data()
    # ---- fetch ----
    def fetch_data(self):
        if self._fetching:
            self.toast("Already fetching...", Theme.YELLOW)
            return
        raw = self.ticker_var.get().strip().upper()
        # smart resolve: a bare Indian name or a BSE scrip code needs no suffix
        # (the official ticker db knows the listing); US tickers are untouched.
        db = getattr(self, "ticker_db", {}) or {}
        if raw and "." not in raw and raw not in db:
            for cand in (f"{raw}.NS", f"{raw}.BO"):
                if cand in db:
                    raw = cand
                    self.ticker_var.set(raw)
                    break
        try:
            ticker = sanitize_ticker(raw)
        except ValueError as e:
            messagebox.showwarning("Warning", str(e))
            return
        self.status_var.set(f"Fetching {ticker}...")
        # claim the flag HERE, on the Tk thread - set inside the worker, a
        # quick double F5/Enter could start two fetches before either ran
        with self._fetch_lock:
            self._fetching = True
        threading.Thread(target=self._fetch_thread, args=(ticker,), daemon=True).start()
    def _rearm_autorefresh(self):
        """(Re)schedule the 60s auto-refresh on the Tk thread after EVERY fetch,
        success or failure - re-arming only on success meant one network error
        silently ended the auto-refresh loop."""
        if self.auto_refresh_job:
            try:
                self.after_cancel(self.auto_refresh_job)
            except Exception:
                pass
            self.auto_refresh_job = None
        try:
            on = bool(self.autorefresh_switch.get())
        except Exception:
            on = False
        if on:
            self.auto_refresh_job = self.after(60000, self.fetch_data)
    def _fetch_thread(self, ticker):
        try:
            india = ticker.endswith((".NS", ".BO"))
            if india and not getattr(self, "_isin_cross", None):
                # needed BEFORE the price history: the official fallbacks reach
                # a listing's twin on the other exchange through this map
                try:
                    self._isin_cross = build_isin_cross_map(load_symbol_master_cache()) or {}
                except Exception:
                    self._isin_cross = {}
            cross = getattr(self, "_isin_cross", None) or {}
            period = self.period_var.get()
            db_name = ((getattr(self, "ticker_db", {}) or {}).get(ticker) or {}).get("name") or ""
            def job_history():
                # yfinance first, then Yahoo's open v8 chart API, then the
                # OFFICIAL nseindia.com / bseindia.com histories (Yahoo has no
                # history for many BSE scrips and SME listings).
                def getit():
                    data = _clean_price_frame(fetch_price_history(ticker, period, cross))
                    if data.empty:
                        raise ValueError("No data")
                    return data
                return retry_call(getit, tries=3)
            def job_info():
                try:
                    info = _yf_info_normalized(yf.Ticker(yahoo_symbol(ticker)).info)
                except Exception:
                    info = {}
                if india:
                    # OFFICIAL-FIRST stack for Indian stocks: nseindia.com +
                    # bseindia.com override Yahoo's hollow .info, screener.in
                    # fills deep metrics and the consolidated P/E, and the
                    # official live quote always wins for price.
                    return enrich_indian_info(ticker, info, cross)
                if not info.get("returnOnEquity"):
                    # US single-stock view: yf .info is crumb-blocked on many
                    # connections - pull the SAME quoteSummary modules with the
                    # app's own cookie+crumb session (timeseries fills any gaps).
                    try:
                        deep = fetch_us_deep_fundamentals(ticker)
                    except Exception:
                        deep = {}
                    for k, v in (deep or {}).items():
                        if v is not None and k not in info:
                            info[k] = v
                return info
            def job_holidays():
                if india:
                    nse_holidays(fetch=True)   # Forecast-tab calendar; cached for a week
            # Price history, fundamentals, news and the benchmark index come
            # from different servers: fetched side by side (one after another
            # an Indian stock took ~20 s to load).
            with ThreadPoolExecutor(max_workers=5) as ex:
                f_hist = ex.submit(job_history)
                f_info = ex.submit(job_info)
                f_news = ex.submit(NewsFetcher.get_news, ticker, db_name)
                f_bench = ex.submit(self._fetch_benchmark, ticker)
                f_hol = ex.submit(job_holidays)
                data = f_hist.result()          # no prices = nothing to show: raises
                def soft(fut, default):
                    try:
                        r = fut.result()
                        return default if r is None else r
                    except Exception as e:
                        log.debug(f"fetch part failed for {ticker}: {e}")
                        return default
                info, news, bench = soft(f_info, {}), soft(f_news, []), soft(f_bench, None)
                soft(f_hol, None)
            DataCache.save_stock_data(ticker, data, info)
            score_data = self._fetch_score_window(ticker, data)
            self.current_data = data
            self.current_info = info
            self.current_ticker = ticker
            self.current_news = news
            self.current_score_data, self.current_bench = score_data, bench
            self.current_meta = {"mode": "live", "fetched_at": time.time(),
                                 "price_src": info.get("quoteSource") or "Yahoo Finance",
                                 "price_asof": info.get("quoteAsOf") or info.get("regularMarketTime"),
                                 "fund_src": info.get("fundamentalsSource") or "Yahoo Finance",
                                 "last_bar": data.index[-1]}
            self.after(0, self.update_all_tabs)
            self.after(0, lambda: self.status_var.set(f"OK {ticker} | {len(data)} bars | {len(news)} news"))
            self.after(0, lambda: self.toast(f"{ticker} loaded", Theme.GREEN))
        except Exception as e:
            log.exception("fetch failed")
            data, info = DataCache.load_stock_data(ticker, allow_stale=True)
            if data is not None:
                self.current_data = _clean_price_frame(data)
                self.current_info = info
                self.current_ticker = ticker
                self.current_news = []
                self.current_score_data, self.current_bench = None, None
                self.current_meta = {"mode": "offline", "cached_at": DataCache.cache_time(ticker),
                                     "last_bar": self.current_data.index[-1] if len(self.current_data) else None}
                self.after(0, self.update_all_tabs)
                self.after(0, lambda: self.status_var.set(f"Offline {ticker} loaded"))
            else:
                err = str(e)
                self.after(0, lambda: messagebox.showerror("Error", f"Failed: {err}"))
                self.after(0, lambda: self.status_var.set("Error"))
        finally:
            with self._fetch_lock:
                self._fetching = False
            self.after(0, self._rearm_autorefresh)
    def _fetch_score_window(self, ticker, data):
        """The bars the single-stock scores use - the same >= 1y of daily bars
        the Daily Top 20 scores on; a 1mo-6mo chart view fetches the 1y
        window separately. Worker thread (network)."""
        try:
            span = (data.index[-1] - data.index[0]).days if len(data) > 1 else 0
        except Exception:
            span = 0
        if span < 300:
            try:
                d1 = _clean_price_frame(fetch_price_history(
                    ticker, "1y", getattr(self, "_isin_cross", None) or {}))
                if d1 is not None and len(d1) > len(data):
                    return d1
            except Exception:
                pass
        return data
    def _fetch_benchmark(self, ticker):
        """Closes of the stock's own exchange index (relative strength + beta),
        cached for 1h. Worker thread (network); None when unavailable."""
        key = BetaScore.bench_key(ticker)
        cache = getattr(self, "_bench_cache", None)
        if cache is None:
            cache = self._bench_cache = {}
        hit = cache.get(key)
        if hit and time.time() - hit[0] < 3600:
            return hit[1]
        try:
            bdf = _clean_price_frame(fetch_price_history(BetaScore.BENCH_SYMBOL[key], "1y"))
            if bdf is not None and len(bdf) > 60:
                cache[key] = (time.time(), bdf["Close"])
                return bdf["Close"]
        except Exception:
            pass
        return None
    def _fetch_scoring_inputs(self, ticker, data):
        """(score window, own-index closes) for the single-stock scores."""
        return self._fetch_score_window(ticker, data), self._fetch_benchmark(ticker)
    def _load_sector_stats(self):
        """Sector medians from the latest Top-20 scan (in memory, else its
        disk copy when under 7 days old); None before any scan has run."""
        st = getattr(self, "_sector_stats", None)
        if st:
            return st
        try:
            p = os.path.join(CACHE_DIR, "sector_peer_stats.json")
            if os.path.exists(p) and time.time() - os.path.getmtime(p) < 7 * 86400:
                with open(p) as f:
                    return (json.load(f) or {}).get("stats") or None
        except Exception:
            pass
        return None
    def _single_stock_scores(self):
        """Score the analysed stock with the SAME inputs and blend as the
        Daily Top 20 - last ~1y of bars, own-index benchmark (momentum
        relative strength + Dimson beta), sector-aware fundamentals, and the
        50/20/10/10/10 weights. One stock, one score, on every screen."""
        ticker = str(self.current_ticker or "")
        info = self.current_info or {}
        data = getattr(self, "current_score_data", None)
        if data is None or len(data) == 0:
            data = self.current_data
        if isinstance(data.index, pd.DatetimeIndex) and len(data) > 1:
            data = data[data.index >= data.index[-1] - pd.Timedelta(days=SCORE_WINDOW_DAYS)]
        bench = getattr(self, "current_bench", None)
        db_meta = (getattr(self, "ticker_db", {}) or {}).get(ticker, {}) or {}
        family = FundamentalAnalysis.sector_family(info, db_meta)
        peers = FundamentalAnalysis.peers_for(self._load_sector_stats(), ticker, family)
        f = FundamentalAnalysis.get_score(info, peers=peers, family=family)
        t = TechnicalScore.get_score(data, bench)
        m = MomentumScore.get_score(data, bench)
        r = RiskScore.get_score(data, is_india=ticker.endswith((".NS", ".BO")))
        beta, beta_src = BetaScore.select(data["Close"], bench, info.get("beta"))
        b = BetaScore.get_score(beta)
        f_used = f[2] * f[4]
        overall = (f_used * TOP20_W_FUND + t[2] * TOP20_W_TECH + m[2] * TOP20_W_MOM
                   + r[2] * TOP20_W_RISK + b[2] * TOP20_W_BETA)
        rel = bool(peers) and max(peers.get("n_pe") or 0, peers.get("n_pb") or 0) \
            >= FundamentalAnalysis.PEER_MIN
        return {"f": f, "t": t, "m": m, "r": r, "b": b, "beta": beta, "beta_src": beta_src,
                "f_used": f_used, "overall": overall, "family": family, "sector_relative": rel,
                "bars": len(data), "window_end": data.index[-1] if len(data) else None,
                "bench_name": (BetaScore.BENCH_NAME.get(BetaScore.bench_key(ticker))
                               if bench is not None else None)}
    def _freshness_text(self):
        """(one-line data-freshness label, colour) for the analysed stock:
        live vs offline vs Top-20 scan data, price source + as-of time,
        fundamentals source, fetch time and the last daily bar."""
        meta = getattr(self, "current_meta", None) or {}
        def when(ts):
            if not ts:
                return "unknown time"
            age = time.time() - ts
            ago = (f"{int(age // 60)} min ago" if age < 3600 else
                   f"{age / 3600:.0f} h ago" if age < 86400 else f"{age / 86400:.0f} days ago")
            return f"{datetime.fromtimestamp(ts).strftime('%d %b %Y %H:%M')} ({ago})"
        lb = meta.get("last_bar")
        bar = f"last daily bar {pd.Timestamp(lb).strftime('%d %b %Y')}" if lb is not None else ""
        mode = meta.get("mode")
        if mode == "offline":
            return (f"OFFLINE DATA - cached {when(meta.get('cached_at'))} - prices and "
                    f"fundamentals may be stale  |  {bar}", Theme.YELLOW)
        asof = _fmt_asof(meta.get("price_asof"))
        src = {"yahoo": "Yahoo Finance"}.get(meta.get("price_src"), meta.get("price_src"))
        price = f"Price: {src or 'n/a'}" + (f", as of {asof}" if asof else "")
        if mode == "scan":
            return (f"From the Top 20 scan run {when(meta.get('fetched_at'))}  |  {price}  |  "
                    f"Fundamentals: {meta.get('fund_src') or 'n/a'}  |  {bar}", Theme.TEXT_MUTED)
        if mode == "live":
            return (f"LIVE  |  {price}  |  Fundamentals: {meta.get('fund_src') or 'n/a'}  |  "
                    f"fetched {when(meta.get('fetched_at'))}  |  {bar}", Theme.TEXT_MUTED)
        return ("", Theme.TEXT_MUTED)
    def load_offline(self):
        cached = DataCache.get_cached_tickers()
        if not cached:
            messagebox.showinfo("Info", "No offline cache yet.")
            return
        win = ctk.CTkToplevel(self)
        win.title("Load Offline")
        win.geometry("350x400")
        box = tk.Listbox(win, bg=Theme.CARD_ALT, fg=Theme.TEXT, selectbackground=Theme.ACCENT, font=("Segoe UI", 12))
        box.pack(fill="both", expand=True, padx=15, pady=15)
        for t in cached:
            box.insert(tk.END, t)
        def load_sel():
            sel = box.curselection()
            if sel:
                t = box.get(sel[0])
                data, info = DataCache.load_stock_data(t, allow_stale=True)
                if data is None or data.empty:
                    messagebox.showerror("Error", f"Offline cache for {t} is unreadable.", parent=win)
                    return
                self.current_data = _clean_price_frame(data)
                self.current_info = info
                self.current_ticker = t
                self.current_news = []
                self.current_score_data, self.current_bench = None, None
                self.current_meta = {"mode": "offline", "cached_at": DataCache.cache_time(t),
                                     "last_bar": self.current_data.index[-1] if len(self.current_data) else None}
                self.ticker_var.set(t)
                self.update_all_tabs()
                self.status_var.set(f"Offline {t}")
                win.destroy()
                self.tabs.set("Overview")
        ctk.CTkButton(win, text="Load", fg_color=Theme.ACCENT, text_color=Theme.ON_ACCENT, command=load_sel).pack(pady=10)
        self._raise_toplevel(win)
