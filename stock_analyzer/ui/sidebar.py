"""Sidebar: ticker search + autocomplete, watchlist, tools, settings switches."""
from __future__ import annotations
import customtkinter as ctk
import threading
from stock_analyzer.config import APP_VERSION_NUM
from stock_analyzer.sources.prices import fetch_live_price_snapshot
from stock_analyzer.sources.yahoo import fetch_yahoo_quotes_batch
from stock_analyzer.storage import WatchlistManager
from stock_analyzer.theme import Theme
from stock_analyzer.utils import _safe_num, currency_symbol, rank_ticker_matches, sanitize_ticker

class SidebarMixin:
    """Sidebar: ticker search + autocomplete, watchlist, tools, settings switches."""
    # ---- sidebar ----
    def _build_sidebar(self):
        self.sidebar = ctk.CTkFrame(self, width=290, corner_radius=0, fg_color=Theme.SIDEBAR_BG)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_propagate(False)
        title_block = ctk.CTkFrame(self.sidebar, fg_color=Theme.BLUE, corner_radius=0, height=90)
        title_block.pack(fill="x", pady=(0, 12))
        title_block.pack_propagate(False)
        ctk.CTkLabel(title_block, text="DR. NILESH SHAH", font=ctk.CTkFont(size=19, weight="bold"), text_color=Theme.ON_ACCENT).pack(pady=(16, 0))
        ctk.CTkLabel(title_block, text="STOCK ANALYZER", font=ctk.CTkFont(size=15, weight="bold"), text_color=Theme.ON_ACCENT).pack()
        ctk.CTkLabel(title_block, text=f"v{APP_VERSION_NUM}", font=ctk.CTkFont(size=10, weight="bold"), text_color=Theme.ON_ACCENT).pack()
        # Scrollable body so ALL sidebar buttons stay reachable even on small windows.
        self.sidebar_scroll = ctk.CTkScrollableFrame(self.sidebar, fg_color=Theme.SIDEBAR_BG)
        self.sidebar_scroll.pack(fill="both", expand=True)
        def section_label(text):
            ctk.CTkLabel(self.sidebar_scroll, text=text, anchor="w", font=ctk.CTkFont(size=11, weight="bold"), text_color=Theme.PURPLE).pack(padx=20, pady=(14, 2), fill="x")
        section_label("ANALYZE STOCK")
        ctk.CTkLabel(self.sidebar_scroll, text="Ticker Symbol:", anchor="w", text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=11)).pack(padx=20, pady=(4, 0), fill="x")
        self.ticker_var = ctk.StringVar(value="AAPL")
        self.ticker_entry = ctk.CTkEntry(self.sidebar_scroll, textvariable=self.ticker_var, font=ctk.CTkFont(size=15), placeholder_text="name, symbol or BSE code - e.g. reliance, 500325")
        self.ticker_entry.pack(padx=20, pady=5, fill="x")
        self.ticker_entry.bind("<Return>", self._ac_return)
        self.ticker_entry.bind("<KeyRelease>", self._show_autocomplete)
        self.ticker_entry.bind("<Escape>", lambda e: self._hide_autocomplete())
        self.ticker_entry.bind("<Down>", lambda e: self._ac_move(1))
        self.ticker_entry.bind("<Up>", lambda e: self._ac_move(-1))
        ctk.CTkLabel(self.sidebar_scroll, text="Period:", anchor="w", text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=11)).pack(padx=20, pady=(8, 0), fill="x")
        self.period_var = ctk.StringVar(value="1y")
        ctk.CTkOptionMenu(self.sidebar_scroll, variable=self.period_var, values=["1mo", "3mo", "6mo", "1y", "2y", "5y", "max"]).pack(padx=20, pady=5, fill="x")
        ctk.CTkButton(self.sidebar_scroll, text="ANALYZE (F5)", fg_color=Theme.ACCENT, text_color=Theme.ON_ACCENT, hover_color=Theme.BLUE, font=ctk.CTkFont(size=15, weight="bold"), height=42, corner_radius=8, command=self.fetch_data).pack(padx=20, pady=10, fill="x")
        section_label("WATCHLIST")
        wl_frame = ctk.CTkFrame(self.sidebar_scroll, fg_color="transparent")
        wl_frame.pack(padx=20, fill="x")
        self.wl_scroll = ctk.CTkScrollableFrame(wl_frame, height=160)
        self.wl_scroll.pack(fill="x")
        self.refresh_watchlist()
        wl_btns = ctk.CTkFrame(self.sidebar_scroll, fg_color="transparent")
        wl_btns.pack(padx=20, pady=5, fill="x")
        ctk.CTkButton(wl_btns, text="+ Add", width=70, fg_color=Theme.BLUE, text_color=Theme.ON_ACCENT, command=self.wl_add).pack(side="left", padx=(0, 5))
        ctk.CTkButton(wl_btns, text="- Remove", width=80, fg_color=Theme.DANGER, text_color="#ffffff",
                      command=self.wl_remove_current).pack(side="left", padx=(0, 5))
        ctk.CTkButton(wl_btns, text="Refresh", width=70, fg_color=Theme.ACCENT, text_color=Theme.ON_ACCENT, command=self.refresh_watchlist).pack(side="left")
        section_label("COMPARE")
        ctk.CTkLabel(self.sidebar_scroll, text="Compare with (comma):", anchor="w", text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=11)).pack(padx=20, pady=(4, 0), fill="x")
        ctk.CTkEntry(self.sidebar_scroll, textvariable=self.compare_var, placeholder_text="e.g. MSFT, GOOGL").pack(padx=20, pady=5, fill="x")
        section_label("TOOLS")
        ctk.CTkButton(self.sidebar_scroll, text="Load Offline", fg_color=Theme.BLUE, text_color=Theme.ON_ACCENT, command=self.load_offline).pack(padx=20, pady=(4, 5), fill="x")
        ctk.CTkButton(self.sidebar_scroll, text="Export Report", fg_color=Theme.GREEN, text_color=Theme.ON_ACCENT, command=self.export_report).pack(padx=20, pady=5, fill="x")
        ctk.CTkButton(self.sidebar_scroll, text="Settings", fg_color=Theme.ACCENT, text_color=Theme.ON_ACCENT, command=self.open_settings_dialog).pack(padx=20, pady=5, fill="x")
        ctk.CTkButton(self.sidebar_scroll, text="Daily Top 20 Scores", fg_color=Theme.YELLOW, text_color=Theme.ON_ACCENT, command=self.open_top20_scores).pack(padx=20, pady=5, fill="x")
        section_label("SETTINGS")
        settings_frame = ctk.CTkFrame(self.sidebar_scroll)
        settings_frame.pack(padx=20, pady=(4, 10), fill="x")
        self.theme_switch = ctk.CTkSwitch(settings_frame, text="Dark Mode", command=self.toggle_theme)
        self.theme_switch.pack(pady=3, anchor="w", padx=10)
        if Theme.MODE == "Dark":
            self.theme_switch.select()
        else:
            self.theme_switch.deselect()
        self.autorefresh_switch = ctk.CTkSwitch(settings_frame, text="Auto-refresh (60s)", command=self._toggle_autorefresh)
        self.autorefresh_switch.pack(pady=3, anchor="w", padx=10)
        status_box = ctk.CTkFrame(self.sidebar_scroll, fg_color=Theme.BG_PANEL, corner_radius=8, border_width=1, border_color=Theme.BORDER)
        status_box.pack(padx=15, pady=(10, 12), fill="x")
        ctk.CTkLabel(status_box, text="STATUS", font=ctk.CTkFont(size=9, weight="bold"), text_color=Theme.TEXT_MUTED).pack(anchor="w", padx=10, pady=(6, 0))
        self.status_var = ctk.StringVar(value="Ready - Press F5 to analyze")
        ctk.CTkLabel(status_box, textvariable=self.status_var, text_color=Theme.ACCENT, wraplength=235, justify="left", anchor="w", font=ctk.CTkFont(size=11, weight="bold")).pack(padx=10, pady=(0, 8), fill="x")
    def refresh_watchlist(self):
        for w in self.wl_scroll.winfo_children():
            w.destroy()
        self._wl_price_lbl = {}
        for t in self.wl_data.get("watchlist", []):
            row = ctk.CTkFrame(self.wl_scroll, fg_color="transparent")
            row.pack(fill="x", pady=1)
            ctk.CTkButton(row, text=t, anchor="w", fg_color="transparent", text_color=Theme.TEXT, hover_color=Theme.CARD_ALT, command=lambda tt=t: self.analyze_ticker(tt)).pack(side="left", fill="x", expand=True)
            ctk.CTkButton(row, text="x", width=26, height=20, fg_color=Theme.DANGER,
                          hover_color=Theme.RED, text_color="#ffffff",
                          font=ctk.CTkFont(size=11, weight="bold"),
                          command=lambda tt=t: self.wl_remove(tt)).pack(side="right", padx=(0, 2))
            price_lbl = ctk.CTkLabel(row, text="...", anchor="e", width=92,
                                     font=ctk.CTkFont(size=11, weight="bold"), text_color=Theme.TEXT_MUTED)
            price_lbl.pack(side="right", padx=(0, 4))   # sits left of the x button
            self._wl_price_lbl[t] = price_lbl
        self._refresh_watchlist_prices()
    def _refresh_watchlist_prices(self):
        """Background live-price refresh for the watchlist: ONE Yahoo v7 bulk
        request covers the US rows, Indian rows read the official exchanges
        (nseindia.com / bseindia.com via fetch_live_price_snapshot)."""
        tickers = list(self.wl_data.get("watchlist", []))
        if not tickers:
            return
        def work():
            quotes = {}
            us = [t for t in tickers if not t.endswith((".NS", ".BO"))]
            if us:
                try:
                    for t, inf in (fetch_yahoo_quotes_batch(us) or {}).items():
                        p = _safe_num(inf.get("currentPrice"))
                        pc = _safe_num(inf.get("regularMarketChangePercent"))
                        if p is not None:
                            quotes[t] = (p, pc)
                except Exception:
                    pass
            for t in tickers:
                if t in quotes:
                    continue
                try:
                    snap = fetch_live_price_snapshot(t, getattr(self, "_isin_cross", None))
                except Exception:
                    snap = {}
                p = _safe_num((snap or {}).get("regularMarketPrice"))
                pc = _safe_num((snap or {}).get("regularMarketChangePercent"))
                if p is not None:
                    quotes[t] = (p, pc)
            self.after(0, lambda q=dict(quotes): self._paint_watchlist_prices(q))
        threading.Thread(target=work, daemon=True).start()
    def _paint_watchlist_prices(self, quotes):
        for t, lbl in (getattr(self, "_wl_price_lbl", None) or {}).items():
            try:
                if not lbl.winfo_exists():
                    continue
            except Exception:
                continue
            if t in quotes:
                p, pc = quotes[t]
                sym = currency_symbol(t)
                txt = f"{sym}{p:,.2f}" + (f"  {pc:+.2f}%" if pc is not None else "")
                lbl.configure(text=txt, text_color=Theme.GREEN if (pc or 0) >= 0 else Theme.RED)
            else:
                lbl.configure(text="--", text_color=Theme.TEXT_MUTED)
    def wl_add(self):
        t = self.ticker_var.get().strip().upper()
        try:
            t = sanitize_ticker(t)
        except Exception:
            return
        if t and t not in self.wl_data["watchlist"]:
            self.wl_data["watchlist"].append(t)
            WatchlistManager.save(self.wl_data)
            self.refresh_watchlist()
            self.toast(f"Added {t}")
    def wl_remove(self, t):
        if t in self.wl_data["watchlist"]:
            self.wl_data["watchlist"].remove(t)
            WatchlistManager.save(self.wl_data)
            self.refresh_watchlist()
            self.toast(f"Removed {t}")
    def wl_remove_current(self):
        """'- Remove' button: delete the ticker currently in the search box."""
        t = self.ticker_var.get().strip().upper()
        try:
            t = sanitize_ticker(t)
        except Exception:
            return
        if t and t in self.wl_data["watchlist"]:
            self.wl_remove(t)
        elif t:
            self.toast(f"{t} is not in the watchlist")
    def wl_load_selected(self, ticker=None):
        pass  # legacy no-op
    def _show_autocomplete(self, event=None):
        """Show ticker suggestion dropdown when typing (name, symbol OR BSE
        scrip code; ranked via rank_ticker_matches; Up/Down + Enter work)."""
        if event is not None and getattr(event, "keysym", "") in (
                "Up", "Down", "Return", "Escape", "Shift_L", "Shift_R",
                "Control_L", "Control_R"):
            return   # navigation keys are handled by their own bindings
        query = self.ticker_var.get().strip().upper()
        self._hide_autocomplete()
        if len(query) < 2 or not hasattr(self, "ticker_db") or not self.ticker_db:
            return
        matches = rank_ticker_matches(self.ticker_db, query, limit=15)
        if not matches:
            return
        self._ac_matches = [t for t, _ in matches]
        self._ac_sel = -1
        self._ac_btns = []
        self._ac_popup = ctk.CTkToplevel(self)
        self._ac_popup.title("")
        self._ac_popup.attributes("-topmost", True)
        try:
            x = self.ticker_entry.winfo_rootx()
            y = self.ticker_entry.winfo_rooty() + self.ticker_entry.winfo_height()
            w = self.ticker_entry.winfo_width()
        except Exception:
            x, y, w = 200, 300, 290
        h = min(len(matches) * 42 + 55, 580)
        self._ac_popup.geometry(f"{w + 60}x{h}+{x}+{y}")
        ac_frame = ctk.CTkFrame(self._ac_popup, fg_color=Theme.CARD, corner_radius=8, border_width=1, border_color=Theme.BORDER)
        ac_frame.pack(fill="both", expand=True)
        ctk.CTkLabel(ac_frame, text=f"  {len(matches)} matches - click or Up/Down + Enter",
                     font=ctk.CTkFont(size=10, weight="bold"), text_color=Theme.BLUE).pack(anchor="w", padx=10, pady=(8, 4))
        scroll = ctk.CTkScrollableFrame(ac_frame, height=min(len(matches) * 40, 520))
        scroll.pack(fill="both", expand=True, padx=4, pady=(0, 6))
        for ticker, meta in matches:
            name = meta.get("name", "")
            region = meta.get("region", "US")
            exchange = meta.get("exchange", "")
            row = ctk.CTkFrame(scroll, fg_color="transparent")
            row.pack(fill="x", pady=1)
            rflag = "US" if region == "US" else "IN"
            tag = ""
            if exchange == "BSE":
                grp = (meta.get("group") or "").upper()
                tag = f"BSE-{grp}" if grp else "BSE"
            elif exchange == "NSE":
                ser = (meta.get("series") or "").upper()
                tag = "SME" if ser in ("SM", "ST") else "NSE"
            elif exchange and exchange != "NYSE/NASDAQ":
                tag = exchange
            tick_txt = ticker if region == "US" else f"{ticker.split('.')[0]} {tag}"
            label_text = f"  {rflag}  {tick_txt:<17s} {name[:36]}"
            btn = ctk.CTkButton(row, text=label_text, anchor="w",
                                font=ctk.CTkFont(size=12, weight="bold"),
                                fg_color="transparent", hover_color=Theme.CARD_ALT,
                                text_color=Theme.BLUE,
                                command=lambda t=ticker: self._select_ticker(t))
            btn.pack(fill="x")
            self._ac_btns.append(btn)
        self._ac_popup.bind("<Escape>", lambda e: self._hide_autocomplete())
        self._ac_popup.bind("<Down>", lambda e: self._ac_move(1))
        self._ac_popup.bind("<Up>", lambda e: self._ac_move(-1))
        self._ac_popup.bind("<Return>", self._ac_return)
        # ONE permanent click-away handler for the whole session. It used to be
        # re-bound for every popup and "removed" with unbind_all(funcid) - which
        # takes an event SEQUENCE, so nothing was ever removed: every keystroke
        # in the search box added one more global click handler.
        if not getattr(self, "_ac_click_bound", False):
            self.bind_all("<Button-1>", self._ac_check_click, add="+")
            self._ac_click_bound = True
    def _ac_highlight(self):
        for i, b in enumerate(getattr(self, "_ac_btns", []) or []):
            try:
                sel = i == self._ac_sel
                b.configure(fg_color=Theme.TAB_SEL if sel else "transparent",
                            text_color=Theme.TEXT if sel else Theme.BLUE)
            except Exception:
                pass
    def _ac_move(self, delta):
        if not self._ac_popup or not self._ac_popup.winfo_exists():
            return
        n = len(getattr(self, "_ac_matches", []) or [])
        if not n:
            return
        self._ac_sel = (self._ac_sel + delta) % n
        self._ac_highlight()
        return "break"
    def _ac_return(self, event=None):
        if self._ac_popup and self._ac_popup.winfo_exists() and \
                0 <= getattr(self, "_ac_sel", -1) < len(getattr(self, "_ac_matches", []) or []):
            self._select_ticker(self._ac_matches[self._ac_sel])
        else:
            self.fetch_data()
        return "break"
    def _ac_check_click(self, event):
        """Close popup only if click is outside the popup AND outside the entry."""
        if not self._ac_popup or not self._ac_popup.winfo_exists():
            return
        try:
            w = event.widget
            popup_str = str(self._ac_popup)
            while w is not None:
                ws = str(w)
                if ws == popup_str:
                    return  # clicked inside popup - keep open
                if w == self.ticker_entry:
                    return  # clicked in the search entry - keep open
                try:
                    w = w.master
                except Exception:
                    break
            self._hide_autocomplete()
        except Exception:
            self._hide_autocomplete()
    def _hide_autocomplete(self, event=None):
        if self._ac_popup and self._ac_popup.winfo_exists():
            try:
                self._ac_popup.destroy()
            except Exception:
                pass
            self._ac_popup = None
        self._ac_matches, self._ac_sel, self._ac_btns = [], -1, []
    def _select_ticker(self, ticker):
        # suggestion clicked / Enter on highlighted row. The popup is driven
        # ONLY by the entry's <KeyRelease> binding - a ticker_var.set() can
        # never spawn one, and exactly ONE popup can exist at a time.
        self._hide_autocomplete()
        self.ticker_var.set(ticker)
        self.fetch_data()
