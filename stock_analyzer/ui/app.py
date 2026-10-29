"""Main application window."""
from __future__ import annotations
import customtkinter as ctk
import threading
import time
import tkinter as tk
from stock_analyzer.config import APP_VERSION, RATING_NEUTRAL, RATING_POSITIVE, RATING_STRONG
from stock_analyzer.logsetup import log
from stock_analyzer.sources.sec import set_sec_contact
from stock_analyzer.storage import SettingsManager, WatchlistManager
from stock_analyzer.theme import Theme

from stock_analyzer.ui.sidebar import SidebarMixin
from stock_analyzer.ui.ticker_db import TickerDbMixin
from stock_analyzer.ui.analysis import AnalysisMixin
from stock_analyzer.ui.home import HomeMixin
from stock_analyzer.ui.stock_tabs import StockTabsMixin
from stock_analyzer.ui.charts import ChartsMixin
from stock_analyzer.ui.assistant import AssistantMixin
from stock_analyzer.ui.settings_dialog import SettingsMixin
from stock_analyzer.ui.shareholding_tab import ShareholdingMixin
from stock_analyzer.ui.orders_tab import OrdersMixin
from stock_analyzer.scanner import Top20ScanMixin
from stock_analyzer.ui.top20 import Top20Mixin
from stock_analyzer.ui.backtest_panel import BacktestMixin
from stock_analyzer.reports import ReportsMixin


class StockAnalyzerApp(SidebarMixin, TickerDbMixin, AnalysisMixin, HomeMixin, StockTabsMixin,
                       ChartsMixin, AssistantMixin, SettingsMixin, ShareholdingMixin, OrdersMixin,
                       Top20ScanMixin, Top20Mixin, BacktestMixin, ReportsMixin, ctk.CTk):
    """Main window. Each tab / area lives in its own mixin module; this class
    wires them together and holds the shared window-level behaviour."""
    def report_callback_exception(self, exc, val, tb):
        """Errors inside Tk callbacks (button handlers, after() jobs) used to go
        to a console nobody sees - they now land in the log file."""
        log.error("Error in a UI callback", exc_info=(exc, val, tb))
    def after(self, ms, func=None, *args):
        """Tk's after(), safe for the worker threads that hand their results
        back with it. Tk refuses the call while the main thread is not inside
        mainloop(): briefly at start-up (the result used to be lost, with an
        'uncaught exception in thread' in the log) and for good once the window
        is closing (nothing left to update - the result is dropped quietly)."""
        if threading.current_thread() is threading.main_thread():
            return super().after(ms, func, *args)
        for _ in range(10):
            if getattr(self, "_closing", False):
                return None
            try:
                return super().after(ms, func, *args)
            except tk.TclError:          # window destroyed
                return None
            except RuntimeError:         # 'main thread is not in main loop' (already waited ~1s)
                time.sleep(0.25)
        return None
    def destroy(self):
        self._closing = True             # workers still running stop scheduling UI updates
        super().destroy()
    def __init__(self):
        super().__init__()
        self.title(APP_VERSION)
        self.geometry("1500x920")
        self.minsize(1200, 700)
        self.current_data = None
        self.current_info = None
        self.current_ticker = ""
        self.current_news = []
        self.current_score_data = None   # >= 1y window the scores use
        self.current_bench = None        # own-exchange index closes
        self.current_meta = None         # data freshness (live / offline / scan)
        self.wl_data = WatchlistManager.load()
        self.settings = SettingsManager.load()
        set_sec_contact(self.settings.get("sec_contact"))   # SEC EDGAR requests name the user
        Theme.apply(self.settings.get("theme", "Neon Pro"))
        self.auto_refresh_job = None
        self.current_ai_summary = ""
        self.current_forecast = None
        self.chat_history = []
        self.show_sma20 = tk.BooleanVar(value=True)
        self.show_sma50 = tk.BooleanVar(value=True)
        self.show_sma200 = tk.BooleanVar(value=False)
        self.show_bollinger = tk.BooleanVar(value=False)
        self.show_ema = tk.BooleanVar(value=False)
        self.compare_var = ctk.StringVar(value="")
        self._fetch_lock = threading.Lock()
        self._fetching = False
        self._ac_popup = None
        self.chart_type = ctk.StringVar(value="Line")
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()
        self._build_tabs()
        self.bind_all("<F5>", self._on_f5)
        self.bind_all("<Control-r>", self._on_f5)
        self.bind_all("<Control-e>", lambda e: self.export_report())
        self._load_ticker_db()
        self._show_welcome_overview()
    def toggle_theme(self):
        """Dark-mode switch: Light Pro <-> the last dark palette used. (It used
        to flip only CustomTkinter's mode, leaving e.g. neon text on a light
        background.)"""
        if self.theme_switch.get():
            name = self.settings.get("last_dark_theme") or "Neon Pro"
        else:
            if Theme.MODE == "Dark":
                self.settings["last_dark_theme"] = Theme.NAME
            name = "Light Pro"
        if name == Theme.NAME:
            return
        self.settings["theme"] = name
        SettingsManager.save(self.settings)
        Theme.apply(name)
        # rebuild after this callback returns - the switch itself is rebuilt
        self.after(10, self._refresh_theme)
    def _refresh_theme(self):
        """Rebuild sidebar + tabview so a newly applied Theme takes effect live,
        without restarting the app. State (ticker, period, compare box,
        auto-refresh) is captured before teardown and restored afterwards."""
        try:
            tkr = self.ticker_var.get()
            per = self.period_var.get()
            cmp_ = self.compare_var.get()
            auto = bool(self.autorefresh_switch.get())
        except Exception:
            tkr, per, cmp_, auto = "AAPL", "1y", "", False
        # stop a pending auto-refresh job cleanly before its widgets are destroyed
        if auto and self.auto_refresh_job:
            try:
                self.after_cancel(self.auto_refresh_job)
            except Exception:
                pass
            self.auto_refresh_job = None
        # teardown the themed containers
        for w in (getattr(self, "tabs", None), getattr(self, "sidebar", None)):
            if w is not None:
                try:
                    w.destroy()
                except Exception:
                    pass
        # rebuild with the new palette. compare_var outlives the sidebar, and
        # CTkEntry never unhooks from its textvariable - every rebuild left a
        # dead entry that threw a TclError on each later .set(). Fresh var.
        self.compare_var = ctk.StringVar(value=cmp_)
        self._build_sidebar()
        self._build_tabs()
        # restore state (before attaching the autocomplete trace, so no popup)
        self.ticker_var.set(tkr)
        self.period_var.set(per)
        self.compare_var.set(cmp_)
        if auto:
            self.autorefresh_switch.select()
            self.auto_refresh_job = self.after(60000, self.fetch_data)
        # repopulate data tabs with whatever was loaded
        self.update_all_tabs()
        self.tabs.set("Overview")
    def _toggle_autorefresh(self):
        if self.autorefresh_switch.get():
            if self.auto_refresh_job:
                self.after_cancel(self.auto_refresh_job)
            self.auto_refresh_job = self.after(60000, self.fetch_data)
            self.toast("Auto-refresh started (60s)")
        else:
            if self.auto_refresh_job:
                self.after_cancel(self.auto_refresh_job)
                self.auto_refresh_job = None
            self.toast("Auto-refresh stopped")
    def _on_f5(self, event=None):
        try:
            w = self.focus_get()
            if w and w != self.ticker_entry:
                wc = getattr(w, "winfo_class", lambda: "")()
                if wc in ("Entry", "TEntry", "Text", "CTkEntry"):
                    return "break"
        except Exception:
            pass
        self.fetch_data()
        return "break"
    # ---- tabs ----
    def _build_tabs(self):
        self.tabs = ctk.CTkTabview(self, anchor="w", segmented_button_fg_color=Theme.CARD_ALT,
                                   segmented_button_selected_color=Theme.TAB_SEL,
                                   segmented_button_selected_hover_color=Theme.TAB_SEL,
                                   segmented_button_unselected_color=Theme.CARD_ALT,
                                   segmented_button_unselected_hover_color=Theme.CARD_ALT,
                                   text_color=Theme.TEXT, corner_radius=12, border_width=1, border_color=Theme.BORDER,
                                   command=self._on_tab_selected)
        self.tabs.grid(row=0, column=1, sticky="nsew", padx=15, pady=15)
        try:
            self.tabs._segmented_button.configure(font=ctk.CTkFont(size=14, weight="bold"), height=40)
        except Exception:
            pass
        # NOTE: Backtest tab removed
        for name in ["Home", "Overview", "Charts", "Fundamental", "Technical", "Score",
                     "News", "AI Summary", "Chat", "Forecast", "Top 20",
                     "Shareholding", "Business Orders"]:
            self.tabs.add(name)
        self._build_home_tab()
        self._build_top20_tab()      # build the in-app Top 20 scores tab
        self._build_shareholding_tab()  # promoter/FII/DII/MF holding-change tab
        self._build_business_orders_tab()  # business order-book / backlog + market-cap tab
    def _on_tab_selected(self):
        """User clicked a tab (tabs.set() does not call this)."""
        if self.tabs.get() == "Shareholding":
            self._shareholding_autoload()
        elif self.tabs.get() == "Business Orders":
            self._business_orders_autoload()
    def update_all_tabs(self):
        for fn in [self.update_overview, self.update_charts, self.update_fundamental, self.update_technical,
                   self.update_scorecard, self.update_news, self.update_ai_summary,
                   self.update_chat_tab, self.update_forecast_tab]:
            try:
                fn()
            except Exception as e:
                log.exception(e)
    def _clear_tab(self, name):
        tab = self.tabs.tab(name)
        for w in tab.winfo_children():
            w.destroy()
        return tab
    def toast(self, msg, color=None):
        self.status_var.set(msg)
        # clear only if THIS toast is still showing - an old toast's timer used
        # to wipe a newer status ("Fetching AAPL..." became "Ready" mid-fetch)
        def clear():
            try:
                if self.status_var.get() == msg:
                    self.status_var.set("Ready")
            except Exception:
                pass
        self.after(4000, clear)
    def _raise_toplevel(self, win):
        """Force a CTkToplevel to appear visibly on top of the main window.

        CustomTkinter toplevels (especially modal ones with grab_set) often open

        BEHIND the main CTk window or at the same (0,0) corner, making them look

        invisible/frozen. We explicitly position the window offset from the main

        window, then deiconify/lift/topmost/focus so it is guaranteed visible.

        """
        try:
            self.update_idletasks()
            win.update_idletasks()
            # Position it offset from the main window so it can NEVER be hidden behind it.
            try:
                mx = self.winfo_x(); my = self.winfo_y()
                x = mx + 80; y = my + 80
                sw = self.winfo_screenwidth(); sh = self.winfo_screenheight()
                x = min(max(0, x), max(0, sw - 600))
                y = min(max(0, y), max(0, sh - 300))
            except Exception:
                x, y = 120, 120
            win.geometry(f"+{x}+{y}")
            win.deiconify()
            try:
                win.state("normal")
            except Exception:
                pass
            win.lift()
            win.attributes("-topmost", True)
            win.focus_force()
            # release topmost after the window is up so it doesn't stay always-on-top
            win.after(250, lambda: win.attributes("-topmost", False))
        except Exception as e:
            log.warning(f"_raise_toplevel failed: {e}")
    def _rating_for(self, combined, ui=False):
        """Return (rating_text, rating_color) for a combined score. The colour
        is the fixed PRINT palette (PDF reports) unless ui=True, which gives
        the current on-screen theme's colour."""
        # Neutral wording on purpose: these describe the MODEL SCORE, not an
        # instruction to buy or sell (in India, buy/sell calls are regulated
        # research-analyst activity). Thresholds: config.RATING_*.
        if combined >= RATING_STRONG:
            return "STRONG", (Theme.GREEN if ui else '#00cc00')
        if combined >= RATING_POSITIVE:
            return "POSITIVE", (Theme.GREEN if ui else '#66ff33')
        if combined >= RATING_NEUTRAL:
            return "NEUTRAL", (Theme.YELLOW if ui else '#ffcc00')
        return "WEAK", (Theme.RED if ui else '#ff3333')
