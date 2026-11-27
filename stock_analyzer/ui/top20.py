"""Daily Top 20 tab: controls, results table, drill-down, export."""
from __future__ import annotations
import customtkinter as ctk
from datetime import datetime
from tkinter import filedialog, messagebox
import csv
import os
import threading
import time
import tkinter as tk
from stock_analyzer import scan_store
from stock_analyzer.analysis.scoring import BetaScore
from stock_analyzer.config import RATING_POSITIVE, TOP20_RESULT_FRESH
from stock_analyzer.logsetup import log
from stock_analyzer.sources.news import NewsFetcher
from stock_analyzer.sources.prices import fetch_live_price_snapshot
from stock_analyzer.storage import SettingsManager
from stock_analyzer.theme import Theme
from stock_analyzer.ui.widgets import page_heading
from stock_analyzer.utils import _clean_price_frame


# One width list for the heading row and every result row, so they line up.
# Sized to fit a 1366-px-wide window at 125% scaling (the Rating used to fall off the edge).
TOP20_COLS = [("Rank", 36), ("Ticker", 104), ("Company Name", 136), ("Market", 46), ("Price", 80),
              ("Fund.", 46), ("Tech.", 46), ("Mom.", 46), ("Risk", 46), ("Beta", 46), ("News", 46),
              ("Own.", 46), ("Overall", 60), ("Data", 44), ("Rating", 74)]
_W = dict(TOP20_COLS)

class Top20Mixin:
    """Daily Top 20 tab: controls, results table, drill-down, export."""
    # ---- Daily Top 20 Scores ----
    def open_top20_scores(self):
        """Show the Daily Top 20 scores inside the app (as a tab) instead of a popup window."""
        # Make sure the tab content exists
        if not getattr(self, "_top20_built", False):
            self._build_top20_tab()
        # Refresh universe counts now that the ticker DB is loaded
        try:
            self._update_universe_label()
        except Exception:
            pass
        self.tabs.set("Top 20")
        # Auto-run the scan shortly after opening, if enabled - but never
        # throw away a recent result: every click on this button used to wipe
        # the table and start another full-universe scan.
        if getattr(self, "top20_autorun_var", None) is not None and self.top20_autorun_var.get() \
                and not getattr(self, "_top20_running", False):
            done = getattr(self, "_top20_scan_time", None)
            if self.scored_stocks and done and time.time() - done < TOP20_RESULT_FRESH:
                self.score_status_var.set(
                    f"Showing the scan finished at {datetime.fromtimestamp(done).strftime('%H:%M')}"
                    " - click 'Run Scan' for a fresh one")
            else:
                self.after(300, self._run_top20_scan)
    def _build_top20_tab(self):
        """Build the Daily Top 20 scores UI inside the 'Top 20' tab."""
        tab = self.tabs.tab("Top 20")
        for w in tab.winfo_children():
            w.destroy()
        # Header
        hdr = page_heading(tab, "TOP 20", "Daily Top 20 Stock Scores",
                           "Best-scoring stocks today - STRONG / POSITIVE rows only (full formula below)",
                           accent=Theme.YELLOW)
        us_n, nse_n, bse_n = self._top20_universe_counts()
        self.top20_universe_var = ctk.StringVar(
            value=f"Universe: US ({us_n}) + NSE ({nse_n}) + BSE-only ({bse_n}) = {us_n + nse_n + bse_n}")
        ctk.CTkLabel(hdr, textvariable=self.top20_universe_var,
                     font=ctk.CTkFont(size=11), text_color=Theme.TEXT_MUTED).pack(side="right", padx=10)
        # Control frame: market selection + auto-run + status
        control_frame = ctk.CTkFrame(tab, fg_color=Theme.CARD, corner_radius=8)
        control_frame.pack(fill="x", padx=10, pady=(0, 5))
        self.score_market_var = ctk.StringVar(value="all")
        ctk.CTkLabel(control_frame, text="Market:", text_color=Theme.TEXT_MUTED).pack(side="left", padx=(12, 5), pady=10)
        market_frame = ctk.CTkFrame(control_frame, fg_color="transparent")
        market_frame.pack(side="left", padx=5)
        ctk.CTkRadioButton(market_frame, text="All Markets", variable=self.score_market_var, value="all", command=self.update_top20_results).pack(side="left", padx=5)
        ctk.CTkRadioButton(market_frame, text="US Only", variable=self.score_market_var, value="us", command=self.update_top20_results).pack(side="left", padx=5)
        ctk.CTkRadioButton(market_frame, text="India Only", variable=self.score_market_var, value="in", command=self.update_top20_results).pack(side="left", padx=5)
        self.top20_autorun_var = tk.BooleanVar(value=bool(self.settings.get("top20_autorun", True)))
        ctk.CTkCheckBox(control_frame, text="Auto-run scan on open", variable=self.top20_autorun_var,
                        command=self._save_top20_autorun, fg_color=Theme.ACCENT, text_color=Theme.TEXT,
                        font=ctk.CTkFont(size=12)).pack(side="left", padx=15)
        self.score_status_var = ctk.StringVar(value="Ready - Click 'Run Scan' to analyze")
        self.top20_scan_info_var = ctk.StringVar(value="")
        ctk.CTkLabel(control_frame, textvariable=self.score_status_var, text_color=Theme.ACCENT,
                     font=ctk.CTkFont(size=11)).pack(side="right", padx=12)
        # Scoring formula banner
        ctk.CTkLabel(tab, text=("RISK-ADJUSTED SCORING  -  Overall = 0.30 x Fundamental (coverage-adjusted) "
                                "+ 0.20 x Technical + 0.10 x News (positive minus negative headlines) "
                                "+ 0.10 x Ownership (India: promoter stake after pledged shares; US: institutions + "
                                "mutual funds holding) + 0.10 x Momentum (price-trend continuation: 6M/3M/1M returns, "
                                "52-week high, Golden Cross, index relative strength) + 0.10 x Risk "
                                "(volatility / max-drawdown / liquidity; lower risk = higher score) + 0.10 x Beta "
                                "(1y daily vs the stock's own index - S&P 500 / NIFTY 50 / SENSEX; higher beta = higher score).   "
                                "Fundamentals use sector-aware rules, with P/E and P/B judged against this scan's own sector medians.   "
                                "Universe: FULL market - every operating-company STOCK (mega, large, mid & micro caps) on NYSE, NASDAQ, NSE and BSE - ETFs excluded; a company listed on both NSE and BSE is scanned once (NSE).   "
                                "Hard gates: penny stocks < Rs10 / $5 and illiquid counters < Rs50 lakh / $100k "
                                f"avg daily value are excluded.   Only STRONG / POSITIVE rows (Overall >= {RATING_POSITIVE}) are listed.   "
                                "Fund. column shows the coverage-adjusted value actually scored."),
                     font=ctk.CTkFont(size=10), text_color=Theme.TEXT_MUTED,
                     wraplength=1000, justify="left", anchor="w").pack(fill="x", padx=12, pady=(0, 4))
        # Action buttons
        button_frame = ctk.CTkFrame(tab, fg_color="transparent")
        button_frame.pack(fill="x", padx=10, pady=(0, 5))
        ctk.CTkButton(button_frame, text="Run Scan", fg_color=Theme.BLUE, text_color=Theme.ON_ACCENT,
                      font=ctk.CTkFont(size=13, weight="bold"), height=36,
                      command=self._run_top20_scan).pack(side="left", padx=5)
        ctk.CTkButton(button_frame, text="Export Top 20", fg_color=Theme.ACCENT, text_color=Theme.ON_ACCENT,
                      font=ctk.CTkFont(size=13, weight="bold"), height=36,
                      command=self._export_top20).pack(side="left", padx=5)
        ctk.CTkButton(button_frame, text="Analyze #1", fg_color=Theme.PURPLE, text_color=Theme.ON_ACCENT,
                      font=ctk.CTkFont(size=13, weight="bold"), height=36,
                      command=self._analyze_selected_from_top20).pack(side="left", padx=5)
        ctk.CTkButton(button_frame, text="Score Back-test", fg_color=Theme.CARD_ALT, text_color=Theme.TEXT,
                      border_width=1, border_color=Theme.BORDER,
                      font=ctk.CTkFont(size=13, weight="bold"), height=36,
                      command=self.open_backtest_panel).pack(side="left", padx=5)
        ctk.CTkLabel(button_frame, textvariable=self.top20_scan_info_var, text_color=Theme.TEXT_SOFT,
                     font=ctk.CTkFont(size=11, weight="bold")).pack(side="right", padx=8)
        # Progress bar
        self.score_progress = ctk.CTkProgressBar(tab, progress_color=Theme.BLUE, fg_color=Theme.CARD_ALT, height=8)
        self.score_progress.pack(fill="x", padx=10, pady=(0, 5))
        self.score_progress.set(0)
        # Results container
        results_container = ctk.CTkFrame(tab, fg_color="transparent")
        results_container.pack(fill="both", expand=True, padx=10, pady=5)
        self.top20_results_container = results_container   # swapped out for the back-test panel
        self.bt_panel = None
        header_row = ctk.CTkFrame(results_container, fg_color=Theme.CARD_ALT, corner_radius=5)
        header_row.pack(fill="x", pady=(0, 2))
        for text, width in TOP20_COLS:
            ctk.CTkLabel(header_row, text=text, font=ctk.CTkFont(size=11, weight="bold"), text_color=Theme.BLUE, width=width).pack(side="left", padx=3, pady=8)
        self.score_results_frame = ctk.CTkScrollableFrame(results_container, fg_color="transparent")
        self.score_results_frame.pack(fill="both", expand=True)
        # keep the last scan's rows: this tab is rebuilt on every theme change,
        # and resetting them here threw a 20-minute scan away
        self.scored_stocks = getattr(self, "scored_stocks", None) or []
        if not self.scored_stocks and not getattr(self, "_top20_restored", False):
            self._restore_last_scan()
        self._top20_built = True
        self._display_top20_results()
    def _restore_last_scan(self):
        """Bring back the last finished scan from disk (once per session), so
        closing the app does not throw the results away."""
        self._top20_restored = True
        snap = scan_store.load_last_scan()
        if not snap:
            return
        self.scored_stocks = list(snap["rows"])
        self._top20_scan_time = snap.get("ts")
        self._top20_scan_market = snap.get("market") or "all"
        self._top20_total_scored = snap.get("total_scored") or len(self.scored_stocks)
        self._buy_pool_size = snap.get("buy_pool") or len(self.scored_stocks)
        self._top20_hidden = snap.get("hidden") or 0
        self._top20_fund_off = bool(snap.get("fund_off"))
        self._top20_fund_partial = bool(snap.get("fund_partial"))
        self.score_status_var.set("Showing the last saved scan - click 'Run Scan' for a fresh one")
    def _scan_time_text(self):
        """'Last scan: 01 Oct 2026 11:05 (2 h ago) | All markets | 5,134 stocks
        scored' - when the numbers on screen were produced."""
        ts = getattr(self, "_top20_scan_time", None)
        if not ts or not self.scored_stocks:
            return ""
        age = max(0.0, time.time() - ts)
        ago = ("just now" if age < 90 else f"{int(age // 60)} min ago" if age < 3600 else
               f"{age / 3600:.0f} h ago" if age < 86400 else f"{age / 86400:.0f} days ago")
        market = {"us": "US only", "in": "India only"}.get(getattr(self, "_top20_scan_market", "all"),
                                                         "All markets")
        total = getattr(self, "_top20_total_scored", 0) or 0
        return (f"Last scan: {datetime.fromtimestamp(ts).strftime('%d %b %Y %H:%M')} ({ago})  |  {market}"
                + (f"  |  {total:,} stocks scored" if total else ""))
    def _save_top20_autorun(self):
        """Persist the Top 20 auto-run checkbox state."""
        self.settings["top20_autorun"] = bool(self.top20_autorun_var.get())
        SettingsManager.save(self.settings)
    def update_top20_results(self, window=None):
        """Update results display (called when market filter changes)."""
        self._display_top20_results()
    def _display_top20_results(self):
        """Display the scored stocks in the results frame."""
        for widget in self.score_results_frame.winfo_children():
            widget.destroy()
        info_var = getattr(self, "top20_scan_info_var", None)
        if info_var is not None:
            info_var.set(self._scan_time_text())
        # Strict market partition (user rule): the results table shows only the
        # selected market's stocks. "us" = NYSE/NASDAQ tickers (never .NS/.BO),
        # "in" = NSE/BSE tickers only, "all" = everything.
        sel = getattr(self, "score_market_var", None)
        sel = sel.get() if sel is not None else "all"
        if sel == "us":
            shown = [s for s in self.scored_stocks if not s['ticker'].endswith((".NS", ".BO"))]
        elif sel == "in":
            shown = [s for s in self.scored_stocks if s['ticker'].endswith((".NS", ".BO"))]
        else:
            shown = list(self.scored_stocks)
        if not shown:
            msg = ("No results. Click 'Run Scan' to analyze stocks." if not self.scored_stocks
                   else "No stocks from the selected market in this scan. Run Scan again.")
            ctk.CTkLabel(self.score_results_frame, text=msg,
                         text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=14)).pack(pady=50)
            return
        self._top20_shown = shown   # view filter only; full list kept for export
        if getattr(self, "_top20_fund_off", False):
            # Never let a fundamentals outage look like a silent wall of 0%s.
            ctk.CTkLabel(self.score_results_frame,
                         text=("WARNING: fundamentals sources were unavailable this run "
                               "(Fund./Data columns are empty) - ranking used the other parts only (Technical, News, Momentum, Risk, Beta, Ownership)."),
                         text_color=Theme.YELLOW, font=ctk.CTkFont(size=12, weight="bold"),
                         wraplength=900, justify="left").pack(fill="x", pady=(0, 6), padx=4)
        elif getattr(self, "_top20_fund_partial", False):
            ctk.CTkLabel(self.score_results_frame,
                         text=("Note: official exchange fundamentals (PE/EPS from nseindia.com / bseindia.com) "
                               "loaded; Yahoo's deep metrics (ROE, margins, growth) were unreachable this run, "
                               "so Data % stays low but the numbers shown are real."),
                         text_color=Theme.BLUE, font=ctk.CTkFont(size=11),
                         wraplength=900, justify="left").pack(fill="x", pady=(0, 6), padx=4)
        for rank, stock in enumerate(shown, 1):
            if rank <= 5:
                bg_color = Theme.ROW_TOP  # Dark green for top 5
            elif rank <= 10:
                bg_color = Theme.ROW_HI  # Dark blue for 6-10
            else:
                bg_color = Theme.CARD_ALT  # Default dark
            row = ctk.CTkFrame(self.score_results_frame, fg_color=bg_color, corner_radius=3)
            row.pack(fill="x", pady=2)
            combined = stock['combined']
            rating, rating_color = self._rating_for(combined, ui=True)
            fund_show = stock.get('fundamental_adj', stock['fundamental'])
            f_color = Theme.GREEN if fund_show >= 60 else Theme.YELLOW if fund_show >= 40 else Theme.RED
            t_color = Theme.GREEN if stock['technical'] >= 60 else Theme.YELLOW if stock['technical'] >= 40 else Theme.RED
            c_color = Theme.GREEN if combined >= 60 else Theme.YELLOW if combined >= 40 else Theme.RED
            if rank == 1:
                rank_text = "1st"
            elif rank == 2:
                rank_text = "2nd"
            elif rank == 3:
                rank_text = "3rd"
            else:
                rank_text = f"{rank}th"
            rank_color = Theme.YELLOW if rank == 1 else Theme.TEXT_SOFT if rank == 2 else ("#e0a066" if Theme.MODE == "Dark" else "#8a4b14") if rank == 3 else Theme.TEXT_MUTED
            ctk.CTkLabel(row, text=rank_text, font=ctk.CTkFont(size=11, weight="bold"), text_color=rank_color, width=_W["Rank"]).pack(side="left", padx=3, pady=6)
            ctk.CTkButton(row, text=stock['ticker'], width=_W["Ticker"], height=28, font=ctk.CTkFont(size=11, weight="bold"),
                          fg_color=Theme.BLUE, text_color=Theme.ON_ACCENT, command=lambda s=stock: self._analyze_ticker_from_score(s)).pack(side="left", padx=3, pady=4)
            # long names wrap onto a second line instead of widening the row out of line with the headings
            ctk.CTkLabel(row, text=stock['company'], font=ctk.CTkFont(size=10), text_color=Theme.TEXT_SOFT, width=_W["Company Name"],
                         wraplength=_W["Company Name"] - 8, justify="center").pack(side="left", padx=3, pady=6)
            market_color = Theme.GREEN if stock['market'] == "US" else Theme.YELLOW
            ctk.CTkLabel(row, text=stock['market'], font=ctk.CTkFont(size=10, weight="bold"), text_color=market_color, width=_W["Market"]).pack(side="left", padx=3, pady=6)
            ctk.CTkLabel(row, text=stock['price'], font=ctk.CTkFont(size=11), text_color=Theme.TEXT, width=_W["Price"]).pack(side="left", padx=3, pady=6)
            ctk.CTkLabel(row, text=f"{fund_show:.0f}%", font=ctk.CTkFont(size=11, weight="bold"), text_color=f_color, width=_W["Fund."]).pack(side="left", padx=3, pady=6)
            ctk.CTkLabel(row, text=f"{stock['technical']:.0f}%", font=ctk.CTkFont(size=11, weight="bold"), text_color=t_color, width=_W["Tech."]).pack(side="left", padx=3, pady=6)
            # momentum column: price-trend continuation (6M/3M/1M returns, 52w-high, cross, RS)
            mom_v = stock.get('momentum', 0) or 0
            m_col2 = Theme.GREEN if mom_v >= 60 else Theme.YELLOW if mom_v >= 40 else Theme.RED
            ctk.CTkLabel(row, text=f"{mom_v:.0f}%", font=ctk.CTkFont(size=11, weight="bold"), text_color=m_col2, width=_W["Mom."]).pack(side="left", padx=3, pady=6)
            # (4/7) risk (safety) column + data-coverage column: higher is safer / better informed
            risk_v = stock.get('risk', 0) or 0
            r_col2 = Theme.GREEN if risk_v >= 60 else Theme.YELLOW if risk_v >= 40 else Theme.RED
            ctk.CTkLabel(row, text=f"{risk_v:.0f}%", font=ctk.CTkFont(size=11, weight="bold"), text_color=r_col2, width=_W["Risk"]).pack(side="left", padx=3, pady=6)
            # beta column (10% of overall): shows the beta SCORE in % (higher
            # beta -> higher score), same scale as the other pillars; the raw
            # beta is kept in the CSV export and used to derive this %.
            beta_v = stock.get('beta')
            b_pctv = stock.get('beta_pct', 0) or 0
            b_txt = f"{b_pctv:.0f}%" if beta_v is not None else "-"
            b_col2 = Theme.GREEN if b_pctv >= 60 else Theme.YELLOW if b_pctv >= 40 else Theme.RED
            ctk.CTkLabel(row, text=b_txt, font=ctk.CTkFont(size=11, weight="bold"), text_color=b_col2, width=_W["Beta"]).pack(side="left", padx=3, pady=6)
            for v in (stock.get('news'), stock.get('ownership')):   # '-' = no data: weight shared out
                vc = Theme.TEXT_MUTED if v is None else Theme.GREEN if v >= 60 else Theme.YELLOW if v >= 40 else Theme.RED
                ctk.CTkLabel(row, text="-" if v is None else f"{v:.0f}%", font=ctk.CTkFont(size=11, weight="bold"),
                             text_color=vc, width=_W["News"]).pack(side="left", padx=3, pady=6)
            ctk.CTkLabel(row, text=f"{stock['combined']:.1f}%", font=ctk.CTkFont(size=12, weight="bold"), text_color=c_color, width=_W["Overall"]).pack(side="left", padx=3, pady=6)
            cov_v = (stock.get('coverage', 0) or 0) * 100
            cov_color = Theme.GREEN if cov_v >= 85 else Theme.YELLOW if cov_v >= 55 else Theme.RED
            ctk.CTkLabel(row, text=f"{cov_v:.0f}%", font=ctk.CTkFont(size=10, weight="bold"), text_color=cov_color, width=_W["Data"]).pack(side="left", padx=3, pady=6)
            ctk.CTkLabel(row, text=rating, font=ctk.CTkFont(size=11, weight="bold"), text_color=rating_color, width=_W["Rating"]).pack(side="left", padx=3, pady=6)
    def _analyze_ticker_from_score(self, stock):
        """Analyze a stock from the top 20 list."""
        ticker = stock['ticker']
        if stock.get('data') is None:      # row restored from disk after a restart
            self.analyze_ticker(ticker)
            return
        self.ticker_var.set(ticker)
        # The scan's 1y batch frame can end in an all-NaN union-index row for
        # a stock that did not trade on the batch's last date - strip it so
        # the Overview header never shows 'Rsnan'.
        self.current_data = _clean_price_frame(stock.get('data'))
        self.current_info = stock.get('info', {})
        self.current_ticker = ticker
        self.current_news = []
        # same 1y frame + own index the scan scored on -> identical Score tab
        self.current_score_data = self.current_data
        self.current_bench = (getattr(self, "_bench_closes_map", None) or {}).get(BetaScore.bench_key(ticker))
        info0 = self.current_info or {}
        self.current_meta = {"mode": "scan", "fetched_at": getattr(self, "_top20_scan_time", None),
                             "price_src": "scan's daily bars (live refresh pending)",
                             "fund_src": info0.get("fundamentalsSource") or "Yahoo Finance",
                             "last_bar": self.current_data.index[-1] if self.current_data is not None
                             and len(self.current_data) else None}
        threading.Thread(target=self._fetch_news_for_ticker, args=(ticker,), daemon=True).start()
        threading.Thread(target=self._refresh_live_price, args=(ticker,), daemon=True).start()
        self.after(100, lambda: self.tabs.set("Overview"))
        self.after(200, lambda: self.update_all_tabs())
        self.after(300, lambda: self.toast(f"Analyzing {ticker}"))
    def _refresh_live_price(self, ticker):
        """Background live-price top-up after a Top-20 click: refreshes LTP /
        day-high-low / 52w from the AUTHENTIC source (nseindia.com /
        bseindia.com for India, Yahoo quote for US) and re-renders the
        Overview if the user is still looking at this ticker. Official values
        WIN over the scan's 1y batch frame - they are current, and they fix
        the case where that frame's last bar is a stale/union-index row."""
        try:
            snap = fetch_live_price_snapshot(ticker, getattr(self, "_isin_cross", None))
        except Exception:
            snap = {}
        if not snap or ticker != getattr(self, "current_ticker", None):
            return
        info = dict(self.current_info or {})
        for k, v in snap.items():
            if v is not None:
                info[k] = v
        self.current_info = info
        meta = getattr(self, "current_meta", None)
        if isinstance(meta, dict):
            meta["price_src"] = snap.get("quoteSource") or "live quote"
            meta["price_asof"] = snap.get("quoteAsOf") or snap.get("regularMarketTime") or time.time()
        try:
            self.after(0, self.update_overview)
        except Exception:
            pass
    def _fetch_news_for_ticker(self, ticker):
        """Fetch news for a ticker."""
        try:
            company_name = self.current_info.get('shortName', '') if self.current_info else ''
            news = NewsFetcher.get_news(ticker, company_name)
        except Exception:
            return
        if ticker != getattr(self, "current_ticker", None):
            return   # user moved on - don't paint stale news over another stock
        self.current_news = news
        # update_all_tabs already ran (before the news arrived) and left the
        # News / AI Summary tabs on 'no news' - repaint them now
        self.after(0, self.update_news)
        self.after(0, self.update_ai_summary)
    def _analyze_selected_from_top20(self):
        """Analyze the top-ranked stock of the currently displayed view."""
        shown = getattr(self, "_top20_shown", None) or self.scored_stocks
        if shown:
            self._analyze_ticker_from_score(shown[0])
    def _export_top20(self):
        """Export top 20 stocks to a colorful PDF (or CSV as a fallback)."""
        if not self.scored_stocks:
            messagebox.showwarning("Warning", "No results to export. Run a scan first!")
            return
        ts = datetime.now().strftime('%Y%m%d_%H%M')
        fpath = filedialog.asksaveasfilename(
            defaultextension=".pdf",
            filetypes=[("Colorful PDF Report", "*.pdf"), ("CSV Data", "*.csv")],
            initialfile=f"top20_scores_{ts}")
        if not fpath:
            return
        # CSV path (unchanged, quick export)
        if fpath.lower().endswith(".csv"):
            try:
                # csv.writer quotes fields: a comma in a company name
                # ("Alphabet Inc., Class A") used to shift every later column
                with open(fpath, 'w', encoding='utf-8-sig', newline='') as f:
                    w = csv.writer(f)
                    w.writerow(["Rank", "Ticker", "Company", "Market", "Price",
                                "Fundamental % (coverage-adj)", "Fundamental % (raw)", "Technical %",
                                "Momentum % (trend)", "Risk % (higher=safer)", "Beta",
                                "Beta % (higher=higher score)", "News %", "Ownership %",
                                "Data Coverage %", "Combined Score %",
                                "Rating"])
                    for rank, stock in enumerate(self.scored_stocks, 1):
                        combined = stock['combined']
                        rating = self._rating_for(combined)[0]
                        fund_adj = stock.get('fundamental_adj', stock['fundamental'])
                        beta = stock.get('beta')
                        w.writerow([rank, stock['ticker'], stock['company'], stock['market'],
                                    stock['price'], f"{fund_adj:.1f}", f"{stock['fundamental']:.1f}",
                                    f"{stock['technical']:.1f}", f"{(stock.get('momentum', 0) or 0):.1f}",
                                    f"{stock.get('risk', 0):.1f}", f"{beta:.2f}" if beta is not None else "",
                                    f"{(stock.get('beta_pct', 0) or 0):.1f}",
                                    *("" if stock.get(k) is None else f"{stock[k]:.1f}" for k in ("news", "ownership")),
                                    f"{(stock.get('coverage', 0) or 0) * 100:.0f}",
                                    f"{stock['combined']:.1f}", rating])
                messagebox.showinfo("Success", f"CSV exported to:\n{fpath}")
            except Exception as e:
                messagebox.showerror("Error", f"Failed to export:\n{str(e)}")
            return
        # Colorful PDF path
        self.score_status_var.set("Generating colorful PDF...")
        market = getattr(self, "score_market_var", None)
        market_label = market.get().upper() if market else "ALL"
        def worker():
            try:
                self._generate_top20_pdf(fpath, market_label)
                self.after(0, lambda: self.score_status_var.set(
                    f"PDF saved: {os.path.basename(fpath)}"))
                self.after(0, lambda: self.toast("Top 20 PDF exported", Theme.GREEN))
                self.after(0, lambda: messagebox.showinfo(
                    "Success", f"Colorful Top 20 PDF saved to:\n{fpath}"))
            except Exception as e:
                log.exception("Top 20 PDF export failed")
                err = str(e)   # 'e' is unbound when the deferred lambda runs (PEP 3110)
                self.after(0, lambda: self.score_status_var.set("Export failed"))
                self.after(0, lambda err=err: messagebox.showerror(
                    "Error", f"Failed to generate PDF:\n{err}"))
        threading.Thread(target=worker, daemon=True).start()
