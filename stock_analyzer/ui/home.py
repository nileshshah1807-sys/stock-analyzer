"""Home tab: market clocks, index chips, US / India movers."""
from __future__ import annotations
import customtkinter as ctk
from datetime import datetime
import threading
from stock_analyzer.logsetup import log
from stock_analyzer.sources.calendars import nse_holidays
from stock_analyzer.sources.exchanges import load_symbol_master_cache
from stock_analyzer.sources.market import MarketClock, MarketScanner, home_universe
from stock_analyzer.sources.yahoo import fetch_index_quotes
from stock_analyzer.theme import Theme
from stock_analyzer.ui.widgets import page_heading

class HomeMixin:
    """Home tab: market clocks, index chips, US / India movers."""
    # ---- Home Dashboard ----
    def _build_home_tab(self):
        tab = self.tabs.tab("Home")
        for w in tab.winfo_children():
            w.destroy()
        hdr = page_heading(tab, "HOME", "Market Dashboard",
                           "Live US & India movers - indices - market clocks",
                           accent=Theme.ACCENT)
        ctk.CTkButton(hdr, text="Daily Top 20 Scores", fg_color=Theme.YELLOW, text_color=Theme.ON_ACCENT,
                      font=ctk.CTkFont(size=12, weight="bold"), height=32,
                      command=self.open_top20_scores).pack(side="right", padx=10)
        refresh_btn = ctk.CTkButton(hdr, text="REFRESH", fg_color=Theme.BLUE, text_color=Theme.ON_ACCENT,
                                    font=ctk.CTkFont(size=12, weight="bold"),
                                    height=32, command=self.refresh_market_data)
        refresh_btn.pack(side="right", padx=10)
        self.market_status = ctk.CTkLabel(hdr, text="Ready", text_color=Theme.TEXT_MUTED,
                                          font=ctk.CTkFont(size=12))
        self.market_status.pack(side="right", padx=10)
        self.home_scroll = ctk.CTkScrollableFrame(tab, fg_color="transparent")
        self.home_scroll.pack(fill="both", expand=True, padx=10, pady=5)
        clock_row = ctk.CTkFrame(self.home_scroll, fg_color="transparent")
        clock_row.pack(fill="x", pady=(0, 10))
        clock_row.grid_columnconfigure(0, weight=1)
        clock_row.grid_columnconfigure(1, weight=1)
        for idx, (title, tz, hours_str, pfx, clr) in enumerate([
            ("NYSE  -  New York", "Eastern Time (ET)", "9:30 AM - 4:00 PM", "ny", Theme.BLUE),
            ("NSE  -  Mumbai", "India Standard Time (IST)", "9:15 AM - 3:30 PM", "in", Theme.PURPLE),
        ]):
            card = ctk.CTkFrame(clock_row, fg_color=Theme.CARD, corner_radius=10,
                                border_width=1, border_color=Theme.BORDER)
            card.grid(row=0, column=idx, sticky="nsew", padx=(0, 5) if idx == 0 else (5, 0))
            ctk.CTkLabel(card, text=title, font=ctk.CTkFont(size=17, weight="bold"), text_color=clr).pack(anchor="w", padx=18, pady=(14, 2))
            ctk.CTkLabel(card, text=tz, font=ctk.CTkFont(size=10), text_color=Theme.TEXT_MUTED).pack(anchor="w", padx=18)
            sf = ctk.CTkFrame(card, fg_color="transparent")
            sf.pack(anchor="w", padx=18, pady=(10, 4))
            setattr(self, f"{pfx}_dot", ctk.CTkFrame(sf, width=12, height=12, corner_radius=6, fg_color=Theme.ACCENT))
            getattr(self, f"{pfx}_dot").pack(side="left", padx=(0, 8))
            lbl = ctk.CTkLabel(sf, text="CHECKING...", font=ctk.CTkFont(size=13, weight="bold"), text_color=Theme.TEXT_MUTED)
            lbl.pack(side="left")
            setattr(self, f"{pfx}_status_label", lbl)
            tl = ctk.CTkLabel(card, text="--:--:--", font=ctk.CTkFont(family="Consolas", size=34, weight="bold"), text_color=Theme.TEXT)
            tl.pack(anchor="w", padx=18, pady=(6, 2))
            setattr(self, f"{pfx}_time_label", tl)
            cd = ctk.CTkLabel(card, text="--", font=ctk.CTkFont(size=11), text_color=Theme.TEXT_MUTED)
            cd.pack(anchor="w", padx=18, pady=(0, 4))
            setattr(self, f"{pfx}_countdown_label", cd)
            ctk.CTkLabel(card, text=f"Trading: {hours_str}", font=ctk.CTkFont(size=10), text_color=Theme.TEXT_MUTED).pack(anchor="w", padx=18, pady=(2, 14))
        # bump the clock generation so any previous 1-second clock loop (from a
        # theme rebuild) stops rescheduling itself instead of stacking up
        self._clock_gen = getattr(self, "_clock_gen", 0) + 1
        self.update_market_clock(self._clock_gen)
        self.indices_frame = ctk.CTkFrame(self.home_scroll, fg_color="transparent")
        self.indices_frame.pack(fill="x", pady=(0, 12))
        # NIFTY 50 / SENSEX / S&P 500 ... chips render IMMEDIATELY (one bulk
        # quote request), independent of the slower movers scan below them.
        self._chips_gen = getattr(self, "_chips_gen", 0) + 1
        self._index_chip_tick(self._chips_gen)
        grid = ctk.CTkFrame(self.home_scroll, fg_color="transparent")
        grid.pack(fill="both", expand=True)
        grid.grid_columnconfigure(0, weight=1)
        grid.grid_columnconfigure(1, weight=1)
        # which stocks the movers are drawn from (filled in by each scan)
        self.home_universe_vars = (ctk.StringVar(value=""), ctk.StringVar(value=""))
        for idx, (section_title, attr_name, accent_color) in enumerate([
            ("US MARKET", "us_tables_frame", Theme.BLUE),
            ("INDIA MARKET", "in_tables_frame", Theme.PURPLE),
        ]):
            col = ctk.CTkFrame(grid, fg_color="transparent")
            col.grid(row=0, column=idx, sticky="nsew", padx=(0, 5) if idx == 0 else (5, 0))
            head = ctk.CTkFrame(col, fg_color="transparent")
            head.pack(fill="x", pady=(0, 8))
            ctk.CTkLabel(head, text=section_title, font=ctk.CTkFont(size=16, weight="bold"), text_color=accent_color).pack(side="left")
            ctk.CTkLabel(head, textvariable=self.home_universe_vars[idx], font=ctk.CTkFont(size=11),
                         text_color=Theme.TEXT_MUTED).pack(side="left", padx=10)
            tbl = ctk.CTkFrame(col, fg_color="transparent")
            tbl.pack(fill="both", expand=True)
            setattr(self, attr_name, tbl)
        self.after(400, self.refresh_market_data)
    def _index_chip_tick(self, gen):
        """Self-rescheduling index-chip refresher (every 75s). The generation
        guard stops loops orphaned by a Home rebuild / theme change."""
        if gen != getattr(self, "_chips_gen", 0):
            return
        def work():
            try:
                data = fetch_index_quotes()
            except Exception:
                data = {}
            self.after(0, lambda d=data, g=gen: self._paint_index_chips(d, g))
        threading.Thread(target=work, daemon=True).start()
        try:
            self.after(75_000, lambda g=gen: self._index_chip_tick(g))
        except Exception:
            pass
    def _paint_index_chips(self, indices, gen=None):
        if gen is not None and gen != getattr(self, "_chips_gen", 0):
            return  # stale fetch from an older Home build - drop it
        if not indices:
            return   # keep whatever is already on screen
        self._indices_cache = indices
        try:
            if not self.indices_frame.winfo_exists():
                return
        except Exception:
            return
        for w in self.indices_frame.winfo_children():
            w.destroy()
        strip = ctk.CTkFrame(self.indices_frame, fg_color=Theme.CARD, corner_radius=10, border_width=1, border_color=Theme.BORDER)
        strip.pack(fill="x")
        inner = ctk.CTkFrame(strip, fg_color="transparent")
        inner.pack(fill="x", padx=10, pady=10)
        for name, d in indices.items():
            pct = d["change_pct"]
            clr = Theme.GREEN if pct >= 0 else Theme.RED
            chip = ctk.CTkFrame(inner, fg_color="transparent")
            chip.pack(side="left", padx=12, pady=2)
            ctk.CTkLabel(chip, text=name, font=ctk.CTkFont(size=10), text_color=Theme.TEXT_MUTED).pack()
            ctk.CTkLabel(chip, text=f"{d['price']:,.2f}", font=ctk.CTkFont(size=18, weight="bold"), text_color=Theme.TEXT).pack()
            chg = d.get("change", 0) or 0
            arrow = "^" if pct >= 0 else "v"
            ctk.CTkLabel(chip, text=f"{arrow} {abs(chg):,.2f}  ({pct:+.2f}%)", font=ctk.CTkFont(size=12, weight="bold"), text_color=clr).pack()
    def update_market_clock(self, gen=None):
        if gen is not None and gen != getattr(self, "_clock_gen", 0):
            return  # superseded by a newer clock loop (theme rebuild) - stop rescheduling
        try:
            ny = MarketClock.get_nyse_status()
            self.ny_time_label.configure(text=ny["now"].strftime("%I:%M:%S %p"))
            is_open = ny["is_open"]
            self.ny_status_label.configure(text="LIVE" if is_open else "HOLIDAY" if ny.get("holiday") else "CLOSED",
                                           text_color=Theme.GREEN if is_open else Theme.RED)
            self.ny_dot.configure(fg_color=Theme.GREEN if is_open else Theme.RED)
            self.ny_countdown_label.configure(text=f"{ny['event_name']} {MarketClock.format_delta(ny['delta'])}")
            ns = MarketClock.get_nse_status()
            self.in_time_label.configure(text=ns["now"].strftime("%I:%M:%S %p"))
            is_open2 = ns["is_open"]
            self.in_status_label.configure(text="LIVE" if is_open2 else "HOLIDAY" if ns.get("holiday") else "CLOSED",
                                           text_color=Theme.GREEN if is_open2 else Theme.RED)
            self.in_dot.configure(fg_color=Theme.GREEN if is_open2 else Theme.RED)
            self.in_countdown_label.configure(text=f"{ns['event_name']} {MarketClock.format_delta(ns['delta'])}")
        except Exception:
            pass
        self.after(1000, lambda: self.update_market_clock(gen))
    def refresh_market_data(self):
        # one scan at a time: every extra click on REFRESH used to start
        # another ~40 Yahoo downloads in parallel
        if getattr(self, "_market_scanning", False):
            return
        self._market_scanning = True
        self.market_status.configure(text="Scanning markets...", text_color=Theme.ACCENT)
        threading.Thread(target=self._market_scan_thread, daemon=True).start()
    def _market_scan_thread(self):
        try:
            indices = MarketScanner.get_indices()
            us_list, in_list, us_label, in_label = home_universe(load_symbol_master_cache())
            us = MarketScanner.scan_market(us_list, "US")
            inr = MarketScanner.scan_market(in_list, "India")
            self.after(0, lambda: self.render_market_dashboard(indices, us, inr, (us_label, in_label)))
        except Exception:
            log.exception("market scan failed")
            try:
                self.after(0, self._market_scan_failed)
            except Exception:
                pass      # window already closing
        finally:
            self._market_scanning = False
        try:
            nse_holidays(fetch=True)   # for the NSE clock; cached for a week
        except Exception:
            pass
    def _market_scan_failed(self):
        try:
            self.market_status.configure(text="Scan failed - click REFRESH", text_color=Theme.RED)
        except Exception:
            pass
    def render_market_dashboard(self, indices, us_results, in_results, universe=None):
        try:   # the Home tab may have been rebuilt (theme change) mid-scan
            if not (self.us_tables_frame.winfo_exists() and self.in_tables_frame.winfo_exists()):
                return
        except Exception:
            return
        # chips: newest data wins (the fast chip loop keeps its own cache too)
        self._paint_index_chips(indices or getattr(self, "_indices_cache", None))
        self.render_market_column(self.us_tables_frame, us_results)
        self.render_market_column(self.in_tables_frame, in_results)
        for var, label in zip(getattr(self, "home_universe_vars", ()), universe or ()):
            var.set(label)
        total = len(us_results) + len(in_results)
        self.market_status.configure(text=f"Updated {datetime.now().strftime('%H:%M')}  -  {total} stocks",
                                     text_color=Theme.GREEN)
    def render_market_column(self, parent, results, market_prefix=""):
        for w in parent.winfo_children():
            w.destroy()
        if not results:
            ctk.CTkLabel(parent, text="No data - click Refresh", text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=13)).pack(pady=30)
            return
        gainers, losers, volume, turnover = MarketScanner.get_movers(results)
        def _tbl(title, rows, key, accent):
            card = ctk.CTkFrame(parent, fg_color=Theme.CARD, corner_radius=8, border_width=1, border_color=Theme.BORDER)
            card.pack(fill="x", pady=3)
            hf = ctk.CTkFrame(card, fg_color="transparent")
            hf.pack(fill="x", padx=12, pady=(8, 4))
            ctk.CTkLabel(hf, text=title, font=ctk.CTkFont(size=12, weight="bold"), text_color=accent).pack(side="left")
            ctk.CTkLabel(hf, text="PRICE", font=ctk.CTkFont(size=9), text_color=Theme.TEXT_MUTED, width=65).pack(side="right")
            ctk.CTkLabel(hf, text="CHANGE", font=ctk.CTkFont(size=9), text_color=Theme.TEXT_MUTED, width=65).pack(side="right", padx=(0, 2))
            for i, r in enumerate(rows[:8]):
                chg = r["change_pct"]
                clr = Theme.GREEN if chg >= 0 else Theme.RED
                row = ctk.CTkFrame(card, fg_color=Theme.CARD_ALT if i % 2 == 0 else "transparent", corner_radius=4)
                row.pack(fill="x", padx=6, pady=1)
                btn = ctk.CTkButton(row, text=r["ticker"], width=75, anchor="w",
                                    font=ctk.CTkFont(size=12, weight="bold"),
                                    fg_color="transparent", hover_color=Theme.CARD_ALT,
                                    text_color=Theme.BLUE,
                                    command=lambda t=r["ticker"]: self.analyze_ticker(t))
                btn.pack(side="left", padx=(6, 0), pady=2)
                sym = "Rs " if r["ticker"].endswith((".NS", ".BO")) else "$"   # .BO movers showed '$'
                ctk.CTkLabel(row, text=f"{sym}{r['price']:.2f}", width=65, anchor="e", font=ctk.CTkFont(size=11), text_color=Theme.TEXT_SOFT).pack(side="right", pady=4)
                ctk.CTkLabel(row, text=f"{chg:+.2f}%", width=65, anchor="e", font=ctk.CTkFont(size=11, weight="bold"), text_color=clr).pack(side="right", padx=4, pady=4)
            ctk.CTkLabel(card, text="").pack(pady=2)
        _tbl("TOP GAINERS", gainers, "change_pct", Theme.GREEN)
        _tbl("TOP LOSERS", losers, "change_pct", Theme.RED)
        _tbl("TOP VOLUME", volume, "volume", Theme.BLUE)
        _tbl("TOP TURNOVER", turnover, "turnover", Theme.YELLOW)
