"""Loading one stock: fetch pipeline, scoring inputs, offline cache, data freshness."""
from __future__ import annotations
import customtkinter as ctk
from tkinter import messagebox
import threading
import tkinter as tk
from stock_analyzer.logsetup import log
from stock_analyzer.pipeline import freshness_text, load_sector_stats, load_stock, single_stock_scores
from stock_analyzer.sources.exchanges import build_isin_cross_map, load_symbol_master_cache
from stock_analyzer.storage import DataCache
from stock_analyzer.theme import Theme
from stock_analyzer.utils import _clean_price_frame, sanitize_ticker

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
        if hasattr(self, "_hide_autocomplete"):
            self._hide_autocomplete()   # F5 / ANALYZE left the always-on-top suggestion list floating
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
            if ticker.endswith((".NS", ".BO")) and not getattr(self, "_isin_cross", None):
                # needed BEFORE the price history: the official fallbacks reach
                # a listing's twin on the other exchange through this map
                try:
                    self._isin_cross = build_isin_cross_map(load_symbol_master_cache()) or {}
                except Exception:
                    self._isin_cross = {}
            db_name = ((getattr(self, "ticker_db", {}) or {}).get(ticker) or {}).get("name") or ""
            r = load_stock(ticker, self.period_var.get(), getattr(self, "_isin_cross", None) or {}, db_name)
            data, info, news = r["data"], r["info"], r["news"]
            DataCache.save_stock_data(ticker, data, info)
            self.current_data = data
            self.current_info = info
            self.current_ticker = ticker
            self.current_news = news
            self.current_score_data, self.current_bench = r["score_data"], r["bench"]
            self.current_meta = r["meta"]
            self.after(0, self.update_all_tabs)
            self.after(0, lambda: self.status_var.set(f"OK {ticker} | {len(data)} bars | {len(news)} news"))
            self.after(0, lambda: self.toast(f"{ticker} loaded", Theme.GREEN))
        except Exception as e:
            log.exception(f"fetch failed for {ticker}")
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
                if err == "No data":   # every price source came back empty
                    err = (f"No price history for {ticker} right now. The data sites may be limiting "
                           f"requests - try again in a minute. If it keeps failing, check the symbol.")
                self.after(0, lambda: messagebox.showerror("Error", f"Failed: {err}"))
                self.after(0, lambda: self.status_var.set("Error"))
        finally:
            with self._fetch_lock:
                self._fetching = False
            self.after(0, self._rearm_autorefresh)
    def _load_sector_stats(self):
        """Sector medians from the latest Top-20 scan (in memory, else its
        disk copy when under 7 days old); None before any scan has run."""
        return getattr(self, "_sector_stats", None) or load_sector_stats()
    def _single_stock_scores(self):
        """The analysed stock scored exactly like the Daily Top 20 (pipeline)."""
        ticker = str(self.current_ticker or "")
        return single_stock_scores(
            ticker, self.current_info, self.current_data, getattr(self, "current_score_data", None),
            getattr(self, "current_bench", None), (getattr(self, "ticker_db", {}) or {}).get(ticker),
            self._load_sector_stats(), getattr(self, "current_news", None))
    def _freshness_text(self):
        """(one-line data-freshness label, colour) for the analysed stock."""
        meta = getattr(self, "current_meta", None) or {}
        return freshness_text(meta), Theme.YELLOW if meta.get("mode") == "offline" else Theme.TEXT_MUTED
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
