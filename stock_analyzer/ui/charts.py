"""Charts tab (price/indicator panels, compare overlay) and the Forecast tab."""
from __future__ import annotations
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
import customtkinter as ctk
import matplotlib.dates as mdates
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import threading
import time
from stock_analyzer.analysis.forecast import monte_carlo_forecast
from stock_analyzer.analysis.indicators import TechnicalIndicators
from stock_analyzer.config import FORECAST_TREND_WEIGHT
from stock_analyzer.logsetup import log
from stock_analyzer.sources.prices import fetch_price_history
from stock_analyzer.theme import Theme
from stock_analyzer.ui.widgets import page_heading
from stock_analyzer.utils import _clean_price_frame, currency_symbol

class ChartsMixin:
    """Charts tab (price/indicator panels, compare overlay) and the Forecast tab."""
    # ---- Charts ----
    def update_charts(self):
        tab = self._clear_tab("Charts")
        if self.current_data is None:
            return
        page_heading(tab, "CHARTS", f"Professional charts - {self.current_ticker}", accent=Theme.BLUE)
        ctrl = ctk.CTkFrame(tab)
        ctrl.pack(fill="x", padx=10, pady=5)
        ctk.CTkLabel(ctrl, text="Chart Style:", font=ctk.CTkFont(size=12, weight="bold"), text_color=Theme.BLUE).pack(side="left", padx=(12, 8), pady=8)
        self.chart_type = ctk.StringVar(value=self.chart_type.get())
        seg = ctk.CTkSegmentedButton(ctrl, values=["Candlestick", "Line", "Mountain", "RSI Panel", "MACD Panel", "All-in-One"],
                                     variable=self.chart_type, font=ctk.CTkFont(size=12, weight="bold"), command=lambda x: self.draw_chart())
        seg.pack(padx=10, pady=8, side="left")
        overlay = ctk.CTkFrame(tab)
        overlay.pack(fill="x", padx=5, pady=(0, 5))
        ctk.CTkLabel(overlay, text="Overlays:", font=ctk.CTkFont(weight="bold")).pack(side="left", padx=10)
        for txt, var, color in [("SMA 20", self.show_sma20, Theme.BLUE), ("SMA 50", self.show_sma50, Theme.YELLOW),
                                ("SMA 200", self.show_sma200, Theme.PURPLE), ("EMA 21", self.show_ema, Theme.GREEN),
                                ("Bollinger", self.show_bollinger, Theme.RED)]:
            cb = ctk.CTkCheckBox(overlay, text=txt, variable=var, command=self.draw_chart, checkbox_width=18, checkbox_height=18, fg_color=color)
            cb.pack(side="left", padx=8)
        self.chart_frame = ctk.CTkFrame(tab)
        self.chart_frame.pack(fill="both", expand=True, padx=5, pady=5)
        self.draw_chart()
    def _compare_series(self, sym, period):
        """Closes for a chart 'Compare with' symbol: from a 15-minute cache,
        else None while a BACKGROUND download runs - the chart redraws itself
        when it lands. (The old synchronous yfinance call inside draw_chart
        froze the whole window for every compare symbol on every redraw.)"""
        cache = getattr(self, "_compare_cache", None)
        if cache is None:
            cache = self._compare_cache = {}
        loading = getattr(self, "_compare_loading", None)
        if loading is None:
            loading = self._compare_loading = set()
        key = (sym, period)
        hit = cache.get(key)
        if hit and time.time() - hit[0] < 900:
            return hit[1]
        if key in loading:
            return None
        loading.add(key)
        def work():
            try:
                df = _clean_price_frame(fetch_price_history(sym, period, getattr(self, "_isin_cross", None)))
                s = df["Close"].astype(float) if df is not None and len(df) else pd.Series(dtype=float)
                if isinstance(s.index, pd.DatetimeIndex) and s.index.tz is not None:
                    s.index = s.index.tz_localize(None)
            except Exception:
                s = pd.Series(dtype=float)
            cache[key] = (time.time(), s)
            loading.discard(key)
            self.after(0, self._redraw_chart_after_compare)
        threading.Thread(target=work, daemon=True).start()
        return None
    def _redraw_chart_after_compare(self):
        try:
            if getattr(self, "chart_frame", None) is not None and self.chart_frame.winfo_exists():
                self.draw_chart()
        except Exception:
            log.debug("compare redraw skipped", exc_info=True)
    def draw_chart(self):
        if not hasattr(self, "chart_frame") or self.current_data is None:
            return
        for w in self.chart_frame.winfo_children():
            w.destroy()
        plt.close('all')
        data = self.current_data
        ct = self.chart_type.get()
        plt.style.use(Theme.mpl_style())
        if ct == "All-in-One":
            fig, axes = plt.subplots(4, 1, figsize=(12, 8), height_ratios=[3, 1, 1, 1], sharex=True)
        elif ct in ("RSI Panel", "MACD Panel"):
            fig, axes = plt.subplots(3, 1, figsize=(12, 7), height_ratios=[3, 1, 1], sharex=True)
        else:
            fig, axes = plt.subplots(2, 1, figsize=(12, 6.5), height_ratios=[3, 1], sharex=True)
        face, axface = Theme.chart_face()
        fig.patch.set_facecolor(face)
        if not isinstance(axes, np.ndarray):
            axes = np.array([axes])
        text_color = Theme.TEXT if Theme.MODE == "Dark" else "black"
        for ax in axes:
            ax.set_facecolor(axface)
            ax.tick_params(colors=text_color, labelsize=9)
            ax.grid(True, alpha=0.15, linestyle="--")
        ax_price = axes[0]
        x = data.index
        close_only = TechnicalIndicators.is_close_only(data)
        if ct == "Candlestick" and close_only:
            # no open/high/low exist - flat candles would pretend otherwise
            ax_price.plot(x, data["Close"], color=Theme.GREEN, linewidth=1.8, label=self.current_ticker)
            ax_price.text(0.99, 0.02, "closing prices only (bseindia.com) - candlesticks unavailable",
                          transform=ax_price.transAxes, ha="right", va="bottom", fontsize=9,
                          color=Theme.YELLOW)
        elif ct == "Candlestick":
            if len(data) > 1:
                avg_gap = (data.index[-1] - data.index[0]).days / max(1, len(data) - 1)
                width = max(avg_gap * 0.7, 0.6)
            else:
                width = 1.0
            wick_w = width * 0.12
            up = data[data["Close"] >= data["Open"]]
            down = data[data["Close"] < data["Open"]]
            ax_price.bar(up.index, up["High"] - up["Low"], width=wick_w, bottom=up["Low"], color=Theme.GREEN, edgecolor=Theme.GREEN, zorder=2)
            ax_price.bar(down.index, down["High"] - down["Low"], width=wick_w, bottom=down["Low"], color=Theme.RED, edgecolor=Theme.RED, zorder=2)
            ax_price.bar(up.index, up["Close"] - up["Open"], width=width, bottom=up["Open"], color=Theme.GREEN, edgecolor=Theme.GREEN, zorder=3)
            ax_price.bar(down.index, down["Close"] - down["Open"], width=width, bottom=down["Open"], color=Theme.RED, edgecolor=Theme.RED, zorder=3)
        elif ct == "Mountain":
            ax_price.fill_between(x, data["Close"], alpha=0.3, color=Theme.GREEN)
            ax_price.plot(x, data["Close"], color=Theme.GREEN, linewidth=1.8)
        else:
            ax_price.plot(x, data["Close"], color=Theme.GREEN, linewidth=1.8, label=self.current_ticker)
        # compare
        compare_str = self.compare_var.get().strip().upper()
        if compare_str:
            base_price = data["Close"].iloc[0]
            colors_pool = [Theme.YELLOW, Theme.PURPLE, Theme.BLUE]
            start = pd.Timestamp(data.index[0])
            start = start.tz_localize(None) if start.tz is not None else start
            pending, missing = [], []
            for i, ct_sym in enumerate([s.strip() for s in compare_str.split(",") if s.strip()][:3]):
                if ct_sym == self.current_ticker:
                    continue
                series = self._compare_series(ct_sym, self.period_var.get())
                if series is None:           # downloading in the background
                    pending.append(ct_sym)
                    continue
                s = series[series.index >= start] if len(series) else series
                if s.empty:
                    missing.append(ct_sym)
                    continue
                # rebased to this chart's first bar, so the lines share a start
                normalized = s / float(s.iloc[0]) * base_price
                ax_price.plot(normalized.index, normalized, color=colors_pool[i % len(colors_pool)],
                              alpha=0.75, linewidth=1.3, label=ct_sym)
            note = ((f"loading compare: {', '.join(pending)}...  " if pending else "")
                    + (f"no data: {', '.join(missing)}" if missing else ""))
            if note:
                ax_price.text(0.99, 0.97, note.strip(), transform=ax_price.transAxes, ha="right", va="top",
                              fontsize=9, color=Theme.TEXT_MUTED)
            # (legend is drawn once, after the overlays, so compare entries aren't dropped)
        if self.show_sma20.get() and len(data) >= 20:
            ax_price.plot(x, TechnicalIndicators.SMA(data, 20), color=Theme.BLUE, linewidth=1.1, alpha=0.85, label="SMA 20")
        if self.show_sma50.get() and len(data) >= 50:
            ax_price.plot(x, TechnicalIndicators.SMA(data, 50), color=Theme.YELLOW, linewidth=1.1, alpha=0.85, label="SMA 50")
        if self.show_sma200.get() and len(data) >= 200:
            ax_price.plot(x, TechnicalIndicators.SMA(data, 200), color=Theme.PURPLE, linewidth=1.3, alpha=0.85, label="SMA 200")
        if self.show_ema.get() and len(data) >= 21:
            ax_price.plot(x, TechnicalIndicators.EMA(data, 21), color=Theme.GREEN, linewidth=1.1, alpha=0.75, linestyle="--", label="EMA 21")
        if self.show_bollinger.get() and len(data) >= 20:
            upper, mid, lower = TechnicalIndicators.BollingerBands(data)
            ax_price.plot(x, upper, color=Theme.RED, linewidth=1, alpha=0.6)
            ax_price.plot(x, lower, color=Theme.GREEN, linewidth=1, alpha=0.6)
            ax_price.fill_between(x, upper, lower, color=Theme.BLUE, alpha=0.06)
        # one unified legend for everything (compare symbols + overlays). Calling
        # ax_price.legend() twice would discard the first set of entries.
        handles, labels = ax_price.get_legend_handles_labels()
        if handles:
            ax_price.legend(loc="upper left", framealpha=0.3, fontsize=8)
        ax_price.set_title(f"{self.current_ticker} - {self.period_var.get().upper()}", color=text_color, fontsize=13, fontweight="bold", loc="left")
        ax_price.set_ylabel("Price", color="gray", fontsize=10)
        def panel_rsi(ax, data):
            rsi = TechnicalIndicators.RSI(data)
            ax.plot(data.index, rsi, color=Theme.BLUE, linewidth=1.3)
            ax.axhline(70, color=Theme.RED, linestyle="--", alpha=0.5, linewidth=0.8)
            ax.axhline(30, color=Theme.GREEN, linestyle="--", alpha=0.5, linewidth=0.8)
            ax.fill_between(data.index, 70, 100, color=Theme.RED, alpha=0.05)
            ax.fill_between(data.index, 0, 30, color=Theme.GREEN, alpha=0.05)
            ax.set_ylim(0, 100)
            ax.set_ylabel("RSI", color="gray", fontsize=9)
        def panel_macd(ax, data):
            macd_l, sig_l, hist = TechnicalIndicators.MACD(data)
            ax.plot(data.index, macd_l, color=Theme.BLUE, linewidth=1.2, label="MACD")
            ax.plot(data.index, sig_l, color=Theme.YELLOW, linewidth=1.2, label="Signal")
            colors = [Theme.GREEN if v >= 0 else Theme.RED for v in hist]
            ax.bar(data.index, hist, color=colors, alpha=0.5, width=1.0)
            ax.axhline(0, color="gray", linewidth=0.5)
            ax.set_ylabel("MACD", color="gray", fontsize=9)
            ax.legend(loc="upper left", fontsize=8, framealpha=0.3)
        def panel_volume(ax, data):
            if close_only:   # Open == Close: colour by close-to-close move instead
                chg = data["Close"].diff().fillna(0.0)
                colors = [Theme.GREEN if v >= 0 else Theme.RED for v in chg]
            else:
                colors = [Theme.GREEN if data["Close"].iloc[i] >= data["Open"].iloc[i] else Theme.RED for i in range(len(data))]
            ax.bar(data.index, data["Volume"], color=colors, alpha=0.6, width=1.0)
            ax.set_ylabel("Volume", color="gray", fontsize=9)
            ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda xv, _: f"{xv / 1e6:.0f}M" if xv >= 1e6 else f"{xv / 1e3:.0f}K" if xv >= 1e3 else f"{xv:.0f}"))
        if ct == "All-in-One":
            panel_rsi(axes[1], data)
            panel_macd(axes[2], data)
            panel_volume(axes[3], data)
        elif ct == "RSI Panel":
            panel_rsi(axes[1], data)
            panel_volume(axes[2], data)
        elif ct == "MACD Panel":
            panel_macd(axes[1], data)
            panel_volume(axes[2], data)
        else:
            panel_volume(axes[1], data)
        axes[-1].xaxis.set_major_locator(mdates.AutoDateLocator(maxticks=10))
        axes[-1].xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
        fig.tight_layout()
        canvas = FigureCanvasTkAgg(fig, master=self.chart_frame)
        canvas.draw()
        canvas.get_tk_widget().pack(fill="both", expand=True)
        toolbar_frame = ctk.CTkFrame(self.chart_frame, fg_color="transparent", height=30)
        toolbar_frame.pack(fill="x")
        NavigationToolbar2Tk(canvas, toolbar_frame).update()
        plt.close(fig)
    # ---- Forecast ----
    def _forecast_frame(self):
        """Bars the projection is computed from: the ~1y score window when it
        is loaded - the note promises 'the last year's volatility', but a 1mo
        or 3mo chart period used to feed it 20-60 bars (or refuse with 'need
        30 days') - else the chart's own bars."""
        data = self.current_data
        score = getattr(self, "current_score_data", None)
        if data is not None and score is not None and len(score) > len(data):
            return score
        return data
    def update_forecast_tab(self):
        tab = self._clear_tab("Forecast")
        page_heading(tab, "FORECAST", "Projected Price Range",
                     f"Monte Carlo range of likely prices (not a price call) - {self.current_ticker}", accent=Theme.BLUE)
        if self.current_data is None or len(self._forecast_frame()) < 30:
            ctk.CTkLabel(tab, text="Need at least 30 days of data to forecast.", text_color=Theme.TEXT_MUTED).pack(pady=40)
            return
        ctrl = ctk.CTkFrame(tab)
        ctrl.pack(fill="x", padx=10, pady=5)
        ctk.CTkLabel(ctrl, text="Sessions:", text_color=Theme.TEXT_MUTED).pack(side="left", padx=(10, 2), pady=8)
        self.forecast_days_var = ctk.StringVar(value="30")
        seg = ctk.CTkSegmentedButton(ctrl, values=["7", "14", "30", "60"], variable=self.forecast_days_var,
                                     font=ctk.CTkFont(size=12, weight="bold"), command=lambda x: self._run_forecast())
        seg.pack(side="left", padx=5, pady=8)
        ctk.CTkLabel(ctrl, text="Trend assumption:", text_color=Theme.TEXT_MUTED).pack(side="left", padx=(18, 2), pady=8)
        self.forecast_drift_var = ctk.StringVar(value="No trend")
        ctk.CTkSegmentedButton(ctrl, values=["No trend", "Recent trend x0.25"],
                               variable=self.forecast_drift_var, font=ctk.CTkFont(size=12, weight="bold"),
                               command=lambda x: self._run_forecast()).pack(side="left", padx=5, pady=8)
        ctk.CTkButton(ctrl, text="Recompute", width=110, height=32, fg_color=Theme.BLUE, text_color=Theme.ON_ACCENT, command=self._run_forecast).pack(side="right", padx=10, pady=8)
        self.forecast_stats = ctk.CTkFrame(tab, fg_color="transparent")
        self.forecast_stats.pack(fill="x", padx=10, pady=(5, 0))
        self.forecast_chart_frame = ctk.CTkFrame(tab)
        self.forecast_chart_frame.pack(fill="both", expand=True, padx=10, pady=10)
        self.forecast_note = ctk.CTkLabel(tab, text="", text_color=Theme.TEXT_MUTED,
                                          font=ctk.CTkFont(size=10, slant="italic"), wraplength=1100, justify="left")
        self.forecast_note.pack(pady=(0, 10), padx=15, anchor="w")
        self._run_forecast()
    def _run_forecast(self):
        if self.current_data is None or len(self._forecast_frame()) < 30:
            return
        frame = self._forecast_frame()
        try:
            days = int(self.forecast_days_var.get())
        except Exception:
            days = 30
        dv = getattr(self, "forecast_drift_var", None)
        drift_mode = "trend" if dv is not None and "trend x" in dv.get() else "neutral"
        market = "IN" if str(self.current_ticker).endswith((".NS", ".BO")) else "US"
        try:
            r = monte_carlo_forecast(frame, days=days, paths=2000,
                                     drift_mode=drift_mode, market=market)
        except Exception as e:
            for w in self.forecast_chart_frame.winfo_children():
                w.destroy()
            ctk.CTkLabel(self.forecast_chart_frame, text=f"Forecast error: {e}", text_color=Theme.RED).pack(pady=20)
            return
        self.current_forecast = r
        for w in self.forecast_stats.winfo_children():
            w.destroy()
        med_end = r["median"][-1]
        move = (med_end / r["last_price"] - 1) * 100
        clr = Theme.GREEN if move >= 0 else Theme.RED
        sym = currency_symbol(self.current_ticker)
        cards = [("Current", f"{sym}{r['last_price']:.2f}", Theme.TEXT),
                 (f"Median in {days} sessions", f"{sym}{med_end:.2f} ({move:+.1f}%)", clr),
                 ("Likely range (68%)", f"{sym}{r['lower_68'][-1]:.2f} - {sym}{r['upper_68'][-1]:.2f}", Theme.BLUE),
                 ("Wide range (95%)", f"{sym}{r['lower_95'][-1]:.2f} - {sym}{r['upper_95'][-1]:.2f}", Theme.YELLOW),
                 ("Annualized Vol", f"{r['volatility']:.1f}%", Theme.YELLOW),
                 ("Assumed drift", f"{r['drift_annual_pct']:+.1f}% / yr", Theme.TEXT_MUTED)]
        try:
            drift_txt = ("no directional trend assumed (median is ~flat; slightly below spot "
                         "because volatility drags the median)" if drift_mode == "neutral" else
                         f"{int(FORECAST_TREND_WEIGHT * 100)}% of the last ~6 months' trend kept")
            self.forecast_note.configure(text=(
                f"Statistical range from the last year's volatility - GBM, {r['paths']:,} simulated paths, "
                f"{drift_txt}. Dates: {r['calendar']}. This is a range of plausible prices, "
                f"not a prediction - not financial advice."))
        except Exception:
            pass
        grid = ctk.CTkFrame(self.forecast_stats, fg_color="transparent")
        grid.pack(fill="x")
        for i, (lab, v, c) in enumerate(cards):
            grid.grid_columnconfigure(i, weight=1)
            card = ctk.CTkFrame(grid)
            card.grid(row=0, column=i, padx=4, pady=4, sticky="nsew")
            ctk.CTkLabel(card, text=lab, text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=10)).pack(pady=(8, 0))
            ctk.CTkLabel(card, text=v, font=ctk.CTkFont(size=15, weight="bold"), text_color=c).pack(pady=(0, 8))
        for w in self.forecast_chart_frame.winfo_children():
            w.destroy()
        plt.close('all')
        plt.style.use(Theme.mpl_style())
        fig, ax = plt.subplots(figsize=(11, 5))
        face, axface = Theme.chart_face()
        fig.patch.set_facecolor(face)
        ax.set_facecolor(axface)
        hist = frame.iloc[-90:]
        ax.plot(hist.index, hist["Close"], color=Theme.TEXT if Theme.MODE == "Dark" else "black", linewidth=1.6, label="Historical")
        ax.plot(r["dates"], r["median"], color=Theme.BLUE, linewidth=2, label="Median path")
        ax.fill_between(r["dates"], r["lower_68"], r["upper_68"], color=Theme.ACCENT, alpha=0.20, label="68% range")
        ax.fill_between(r["dates"], r["lower_95"], r["upper_95"], color=Theme.ACCENT, alpha=0.10, label="95% range")
        ax.axvline(frame.index[-1], color=Theme.YELLOW, linestyle="--", linewidth=0.8, alpha=0.7)
        ax.set_title(f"{self.current_ticker} - {days}-session projected price range", color=Theme.TEXT if Theme.MODE == "Dark" else "black", fontsize=13, fontweight="bold", loc="left")
        ax.legend(loc="upper left", framealpha=0.3, fontsize=10)
        ax.grid(True, alpha=0.15, linestyle="--")
        ax.tick_params(colors=Theme.TEXT if Theme.MODE == "Dark" else "black")
        ax.xaxis.set_major_locator(mdates.AutoDateLocator(maxticks=8))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))
        fig.tight_layout()
        canvas = FigureCanvasTkAgg(fig, master=self.forecast_chart_frame)
        canvas.draw()
        canvas.get_tk_widget().pack(fill="both", expand=True)
        plt.close(fig)
