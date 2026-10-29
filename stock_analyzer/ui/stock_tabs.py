"""Overview, Fundamental, Technical, Score and News tabs."""
from __future__ import annotations
import customtkinter as ctk
import pandas as pd
import threading
import webbrowser
from stock_analyzer.analysis.indicators import TechnicalIndicators
from stock_analyzer.analysis.scoring import FundamentalAnalysis
from stock_analyzer.config import APP_VERSION_NUM, RATING_NEUTRAL, RATING_POSITIVE, RATING_STRONG
from stock_analyzer.sources.news import NewsFetcher
from stock_analyzer.theme import Theme
from stock_analyzer.ui.widgets import page_heading
from stock_analyzer.utils import (
    _fmt_market_cap, _fmt_money, _safe_num, build_overview_price_cards, currency_symbol,
    format_metric, format_number)

class StockTabsMixin:
    """Overview, Fundamental, Technical, Score and News tabs."""
    # ---- Overview ----
    def _show_welcome_overview(self):
        tab = self.tabs.tab("Overview")
        for w in tab.winfo_children():
            w.destroy()
        ctk.CTkLabel(tab, text="Welcome to", font=ctk.CTkFont(size=18, weight="bold"), text_color=Theme.TEXT_MUTED).pack(pady=(60, 0))
        ctk.CTkLabel(tab, text="DR. NILESH SHAH", font=ctk.CTkFont(size=36, weight="bold"), text_color=Theme.ACCENT).pack()
        ctk.CTkLabel(tab, text="STOCK ANALYZER", font=ctk.CTkFont(size=28, weight="bold"), text_color=Theme.BLUE).pack(pady=(2, 10))
        ctk.CTkLabel(tab, text=f"v{APP_VERSION_NUM}", font=ctk.CTkFont(size=14, weight="bold"), text_color=Theme.PURPLE).pack()
        ctk.CTkLabel(tab, text="Use the Home tab for live market movers, or enter a ticker in the sidebar and press F5",
                     font=ctk.CTkFont(size=14), text_color=Theme.TEXT_MUTED).pack(pady=15)
        ctk.CTkButton(tab, text="GO TO MARKET DASHBOARD", fg_color=Theme.BLUE, text_color=Theme.ON_ACCENT,
                      height=44, width=260, font=ctk.CTkFont(size=13, weight="bold"),
                      command=lambda: self.tabs.set("Home")).pack(pady=10)
        tips = ctk.CTkFrame(tab, fg_color=Theme.CARD)
        tips.pack(pady=20, padx=40, fill="x")
        ctk.CTkLabel(tips, text="Getting started", font=ctk.CTkFont(size=15, weight="bold"),
                     text_color=Theme.PURPLE).pack(pady=(10, 5))
        for line in ["Search any stock by name, symbol or BSE code (e.g. Apple, RELIANCE, 500325), then press F5",
                     "Overview, Charts, Fundamental and Technical tabs show the full picture; Score combines them",
                     "Daily Top 20 ranks every NYSE / NASDAQ / NSE / BSE stock on the same 5-part score",
                     "Shareholding tracks promoter / FII / DII / fund holdings over the last 4 quarters",
                     "Business Orders compares a company's order book or backlog with its market cap",
                     "Export Report (Ctrl+E) creates a PDF; Settings holds the theme, AI provider and backups",
                     "Scores and projections are informational only - not investment advice"]:
            ctk.CTkLabel(tips, text=f"* {line}", anchor="w", font=ctk.CTkFont(size=12),
                         text_color=Theme.TEXT).pack(anchor="w", padx=20, pady=2)
        ctk.CTkLabel(tips, text="").pack(pady=2)
    def update_overview(self):
        tab = self._clear_tab("Overview")
        info = self.current_info or {}
        data = self.current_data
        if data is None:
            self._show_welcome_overview()
            return
        name = info.get("longName", self.current_ticker)
        header = ctk.CTkFrame(tab, fg_color=Theme.CARD, corner_radius=12, border_width=1, border_color=Theme.BORDER)
        header.pack(fill="x", padx=10, pady=(10, 8))
        inner = ctk.CTkFrame(header, fg_color="transparent")
        inner.pack(fill="x", padx=18, pady=14)
        ctk.CTkLabel(inner, text=self.current_ticker, font=ctk.CTkFont(size=32, weight="bold"), text_color=Theme.ACCENT).pack(anchor="w")
        ctk.CTkLabel(inner, text=name, font=ctk.CTkFont(size=18, weight="bold"), text_color=Theme.TEXT).pack(anchor="w", pady=(2, 0))
        ctk.CTkLabel(inner, text=f"{info.get('sector', 'N/A')} | {info.get('industry', 'N/A')} | {info.get('country', 'N/A')}", font=ctk.CTkFont(size=12), text_color=Theme.TEXT_MUTED).pack(anchor="w", pady=(4, 0))
        fresh, fclr = self._freshness_text()
        if fresh:   # where every number on this page came from, and how old it is
            ctk.CTkLabel(inner, text=fresh, font=ctk.CTkFont(size=11, weight="bold" if fclr == Theme.YELLOW else "normal"),
                         text_color=fclr, wraplength=1050, justify="left").pack(anchor="w", pady=(4, 0))
        # Live quote fields (nseindia.com / bseindia.com / Yahoo) win over the
        # history frame; the frame itself is used NaN-safe (batch downloads
        # carry a trailing all-NaN row for non-trading final dates).
        sym = currency_symbol(self.current_ticker)
        pc = build_overview_price_cards(data, info, sym)
        color = Theme.GREEN if pc["change_val"] >= 0 else Theme.RED
        grid = ctk.CTkFrame(tab, fg_color="transparent")
        grid.pack(fill="x", padx=10, pady=5)
        grid.grid_columnconfigure((0, 1, 2, 3), weight=1)
        h52 = info.get("fiftyTwoWeekHigh")
        l52 = info.get("fiftyTwoWeekLow")
        cards = [("Current Price", pc["price"], Theme.TEXT),
                 ("Change", pc["change"], color),
                 ("Day High", pc["dayHigh"], Theme.GREEN),
                 ("Day Low", pc["dayLow"], Theme.RED),
                 ("Volume", pc["volume"], Theme.BLUE),
                 ("52W High", _fmt_money(h52, sym) if _safe_num(h52) is not None else "N/A", Theme.GREEN),
                 ("52W Low", _fmt_money(l52, sym) if _safe_num(l52) is not None else "N/A", Theme.RED),
                 ("Market Cap", _fmt_market_cap(info.get("marketCap"), True) if sym == "Rs"
                  else format_number(info.get("marketCap"), sym), Theme.YELLOW)]
        for i, (label, val, clr) in enumerate(cards):
            c = ctk.CTkFrame(grid)
            c.grid(row=i // 4, column=i % 4, padx=5, pady=5, sticky="nsew")
            ctk.CTkLabel(c, text=label, text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=12)).pack(anchor="w", padx=12, pady=(10, 0))
            ctk.CTkLabel(c, text=str(val), font=ctk.CTkFont(size=18, weight="bold"), text_color=clr).pack(anchor="w", padx=12, pady=(0, 10))
        summary = info.get("longBusinessSummary", "")
        if summary:
            box = ctk.CTkFrame(tab)
            box.pack(fill="both", expand=True, padx=10, pady=10)
            ctk.CTkLabel(box, text="Business Summary", font=ctk.CTkFont(size=17, weight="bold"), text_color=Theme.BLUE).pack(anchor="w", padx=15, pady=(10, 5))
            txt = ctk.CTkTextbox(box, wrap="word", font=ctk.CTkFont(family="Segoe UI", size=15), height=200, text_color=Theme.TEXT)
            txt.pack(fill="both", expand=True, padx=15, pady=(0, 15))
            txt.insert("1.0", summary)
            txt.configure(state="disabled")
    # ---- Fundamental ----
    def _pe_basis_note(self):
        """One line naming the source of the P/E being scored and what the
        other sources report ('' when the stock has a single P/E source)."""
        info = self.current_info or {}
        src = info.get("peSource")
        if not src or _safe_num(info.get("trailingPE")) is None:
            return ""
        note = f"P/E used: {float(info['trailingPE']):.2f} - {src}"
        refs = info.get("peReferences") or {}
        if refs:
            note += "   |   other sources: " + ",  ".join(
                f"{lab} {float(v):.2f}" for lab, v in refs.items() if _safe_num(v) is not None)
        return note
    def update_fundamental(self):
        tab = self._clear_tab("Fundamental")
        page_heading(tab, "FUNDAMENTAL", f"Fundamental Analysis - {self.current_ticker}", accent=Theme.GREEN)
        if self.current_data is None:
            return
        fresh, fclr = self._freshness_text()
        if fresh:
            ctk.CTkLabel(tab, text=fresh, text_color=fclr, font=ctk.CTkFont(size=11),
                         wraplength=1050, justify="left").pack(anchor="w", padx=16, pady=(0, 4))
        pe_note = self._pe_basis_note()
        if pe_note:
            ctk.CTkLabel(tab, text=pe_note, text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=11),
                         wraplength=1050, justify="left").pack(anchor="w", padx=16, pady=(0, 4))
        scroll = ctk.CTkScrollableFrame(tab)
        scroll.pack(fill="both", expand=True, padx=5, pady=5)
        results = FundamentalAnalysis.analyze(self.current_info or {})
        grid = ctk.CTkFrame(scroll, fg_color="transparent")
        grid.pack(fill="x")
        grid.grid_columnconfigure((0, 1, 2), weight=1)
        r = c = 0
        for category, metrics in results.items():
            card = ctk.CTkFrame(grid)
            card.grid(row=r, column=c, padx=6, pady=6, sticky="nsew")
            ctk.CTkLabel(card, text=category, font=ctk.CTkFont(size=14, weight="bold"), text_color=Theme.ACCENT).pack(anchor="w", padx=12, pady=(10, 5))
            for k, v in metrics.items():
                row = ctk.CTkFrame(card, fg_color="transparent")
                row.pack(fill="x", padx=12, pady=1)
                ctk.CTkLabel(row, text=k, text_color=Theme.TEXT_MUTED, width=140, anchor="w").pack(side="left")
                ctk.CTkLabel(row, text=format_metric(k, v), anchor="e").pack(side="right")
            ctk.CTkLabel(card, text="").pack(pady=2)
            c += 1
            if c >= 3:
                c = 0
                r += 1
    # ---- Technical ----
    def update_technical(self):
        tab = self._clear_tab("Technical")
        page_heading(tab, "TECHNICAL", f"Technical Analysis - {self.current_ticker}", accent=Theme.BLUE)
        if self.current_data is None:
            return
        scroll = ctk.CTkScrollableFrame(tab)
        scroll.pack(fill="both", expand=True)
        data = self.current_data
        card = ctk.CTkFrame(scroll)
        card.pack(fill="x", padx=10, pady=6)
        ctk.CTkLabel(card, text="Moving Averages", font=ctk.CTkFont(size=14, weight="bold"), text_color=Theme.ACCENT).pack(anchor="w", padx=12, pady=8)
        close = data["Close"].iloc[-1]
        for p in [10, 20, 50, 100, 200]:
            if len(data) >= p:
                sma = TechnicalIndicators.SMA(data, p).iloc[-1]
                sig = "price above" if close > sma else "price below"
                clr = Theme.GREEN if close > sma else Theme.RED
                ctk.CTkLabel(card, text=f"SMA {p:3d}: {sma:.2f}   {sig}", text_color=clr, anchor="w").pack(anchor="w", padx=20)
        card2 = ctk.CTkFrame(scroll)
        card2.pack(fill="x", padx=10, pady=6)
        ctk.CTkLabel(card2, text="Oscillators", font=ctk.CTkFont(size=14, weight="bold"), text_color=Theme.ACCENT).pack(anchor="w", padx=12, pady=8)
        rsi = TechnicalIndicators.RSI(data).iloc[-1]
        macd_l, sig_l, _ = TechnicalIndicators.MACD(data)
        rows = [("RSI", f"{rsi:.1f}", "Oversold" if rsi < 30 else "Overbought" if rsi > 70 else "Neutral"),
                ("MACD", f"{macd_l.iloc[-1]:.2f}", "Bullish" if macd_l.iloc[-1] > sig_l.iloc[-1] else "Bearish")]
        close_only = TechnicalIndicators.is_close_only(data)
        if close_only:
            # High = Low = Close: these would print confident-looking garbage
            rows += [(nm, "n/a", "needs intraday high/low")
                     for nm in ("Stoch %K", "Williams %R", "CCI", "ATR (Volatility)")]
        else:
            k, d = TechnicalIndicators.Stochastic(data)
            atr = TechnicalIndicators.ATR(data).iloc[-1]
            rows += [("Stoch %K", f"{k.iloc[-1]:.1f}", ""),
                     ("Williams %R", f"{TechnicalIndicators.Williams_R(data).iloc[-1]:.1f}", ""),
                     ("CCI", f"{TechnicalIndicators.CCI(data).iloc[-1]:.1f}", ""),
                     ("ATR (Volatility)", f"{atr:.2f}", "")]
        for name, val, txt in rows:
            ctk.CTkLabel(card2, text=f"{name:18s} {val:>10s}  {txt}", anchor="w", font=ctk.CTkFont(family="Consolas")).pack(anchor="w", padx=20)
        if close_only:
            ctk.CTkLabel(scroll, text=("Price history for this stock is CLOSING PRICES ONLY (bseindia.com - Yahoo has no "
                                       "coverage), so range-based indicators are not shown and not scored."),
                         text_color=Theme.YELLOW, font=ctk.CTkFont(size=11), wraplength=1000,
                         justify="left").pack(anchor="w", padx=14, pady=6)
    # ---- Score ----
    def update_scorecard(self):
        tab = self._clear_tab("Score")
        page_heading(tab, "SCORE", f"Overall score - {self.current_ticker}",
                     f"Rating scale: STRONG {RATING_STRONG}+ | POSITIVE {RATING_POSITIVE}+ | NEUTRAL {RATING_NEUTRAL}+ | "
                     f"WEAK below {RATING_NEUTRAL} - a model score, not a recommendation",
                     accent=Theme.YELLOW)
        if self.current_data is None:
            return
        scroll = ctk.CTkScrollableFrame(tab)
        scroll.pack(fill="both", expand=True)
        # identical inputs + 50/20/10/10/10 blend as the Daily Top 20
        sc = self._single_stock_scores()
        f_details, f_cov = sc["f"][3], sc["f"][4]
        t_pct, t_details = sc["t"][2], sc["t"][3]
        m_pct, m_details = sc["m"][2], sc["m"][3]
        r_pct, r_details = sc["r"][2], sc["r"][3]
        b_pct, b_details = sc["b"][2], sc["b"][3]
        f_used, overall = sc["f_used"], sc["overall"]
        fam_name = FundamentalAnalysis.FAMILY_NAMES.get(sc["family"], "General")
        end = sc["window_end"]
        ctx = (f"Scored on {sc['bars']} daily bars"
               + (f" to {pd.Timestamp(end).strftime('%d %b %Y')}" if end is not None else "")
               + " (1y window, same as the Daily Top 20)  |  benchmark: "
               + (sc["bench_name"] or "unavailable - relative strength / computed beta skipped")
               + f"  |  sector rules: {fam_name}"
               + (" (P/E & P/B vs sector median)" if sc["sector_relative"] else ""))
        ctk.CTkLabel(scroll, text=ctx, text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=11),
                     wraplength=1000, justify="left").pack(anchor="w", padx=14, pady=(6, 0))
        fresh, fclr = self._freshness_text()
        if fresh:
            ctk.CTkLabel(scroll, text=fresh, text_color=fclr, font=ctk.CTkFont(size=11),
                         wraplength=1000, justify="left").pack(anchor="w", padx=14, pady=(2, 0))
        def score_card(parent, title, pct, details, zones=("EXCELLENT", "GOOD", "FAIR", "WEAK", "POOR")):
            card = ctk.CTkFrame(parent)
            card.pack(fill="x", padx=10, pady=8)
            ctk.CTkLabel(card, text=title, font=ctk.CTkFont(size=16, weight="bold"), text_color=Theme.ACCENT).pack(pady=(10, 5))
            clr = Theme.GREEN if pct >= RATING_STRONG else Theme.YELLOW if pct >= RATING_NEUTRAL else Theme.RED
            ctk.CTkLabel(card, text=f"{pct:.0f}%", font=ctk.CTkFont(size=44, weight="bold"), text_color=clr).pack()
            # zone wording - a 60% Momentum is not a call on the stock
            zone = zones[0] if pct >= 80 else zones[1] if pct >= 60 else zones[2] if pct >= 40 else zones[3] if pct >= 20 else zones[4]
            ctk.CTkLabel(card, text=zone, font=ctk.CTkFont(size=14, weight="bold"), text_color=clr).pack(pady=(0, 8))
            for m, v, sig, pts in details[:10]:
                ctk.CTkLabel(card, text=f"{m:18s} {v:>12s}  {sig}  ({pts}pts)", anchor="w", font=ctk.CTkFont(family="Consolas", size=12)).pack(anchor="w", padx=20)
            ctk.CTkLabel(card, text="").pack(pady=3)
        score_card(scroll, f"Fundamental Score ({fam_name} rules, x {f_cov * 100:.0f}% data coverage)",
                   f_used, f_details)
        score_card(scroll, "Technical Score (trend confirmation)", t_pct, t_details,
                   ("STRONG", "HEALTHY", "NEUTRAL", "WEAK", "POOR"))
        score_card(scroll, "Momentum Score", m_pct, m_details, ("STRONG", "RISING", "NEUTRAL", "FADING", "FALLING"))
        score_card(scroll, "Risk Score (higher = safer)", r_pct, r_details, ("VERY SAFE", "SAFE", "MODERATE", "RISKY", "VERY RISKY"))
        beta_rows = [(m, f"{v} ({sc['beta_src']})" if sc["beta"] is not None else v, sig, pts)
                     for m, v, sig, pts in b_details]
        score_card(scroll, "Beta Score (higher beta = higher score)", b_pct, beta_rows,
                   ("EXPLOSIVE", "AGGRESSIVE", "ACTIVE", "DEFENSIVE", "LOW"))
        overall_card = ctk.CTkFrame(scroll, border_width=2, border_color=Theme.ACCENT)
        overall_card.pack(fill="x", padx=10, pady=12)
        oclr = Theme.GREEN if overall >= RATING_STRONG else Theme.YELLOW if overall >= RATING_NEUTRAL else Theme.RED
        ctk.CTkLabel(overall_card, text="OVERALL RATING", font=ctk.CTkFont(size=18, weight="bold")).pack(pady=(12, 0))
        ctk.CTkLabel(overall_card, text=f"{overall:.0f}%", font=ctk.CTkFont(size=52, weight="bold"), text_color=oclr).pack()
        overall_rating, _ = self._rating_for(overall)   # app-wide 70/55/40 scale
        ctk.CTkLabel(overall_card, text=overall_rating, font=ctk.CTkFont(size=20, weight="bold"), text_color=oclr).pack(pady=(0, 4))
        ctk.CTkLabel(overall_card, text=("0.50 x Fundamental (coverage-adj) + 0.20 x Technical + 0.10 x Momentum"
                                         " + 0.10 x Risk + 0.10 x Beta  -  same formula as the Daily Top 20"),
                     font=ctk.CTkFont(size=11), text_color=Theme.TEXT_MUTED).pack(pady=(0, 12))
    # ---- News ----
    def update_news(self):
        tab = self._clear_tab("News")
        hdr = page_heading(tab, "NEWS", f"Latest News - {self.current_ticker}", accent=Theme.BLUE)
        ctk.CTkButton(hdr, text="Refresh News", width=140, height=32, font=ctk.CTkFont(size=12, weight="bold"),
                      fg_color=Theme.BLUE, text_color=Theme.ON_ACCENT, command=self.refresh_news_only).pack(side="right", padx=10)
        scroll = ctk.CTkScrollableFrame(tab)
        scroll.pack(fill="both", expand=True, padx=5, pady=5)
        news = getattr(self, "current_news", [])
        if not news:
            ctk.CTkLabel(scroll, text="No news found. Click Refresh News to try again.", text_color=Theme.TEXT_MUTED).pack(pady=30)
            return
        for n in news:
            card = ctk.CTkFrame(scroll)
            card.pack(fill="x", pady=5, padx=5)
            title = n.get("title", "No title")
            link = n.get("link", "")
            title_lbl = ctk.CTkLabel(card, text=title, wraplength=900, justify="left",
                                     font=ctk.CTkFont(weight="bold", size=13),
                                     cursor="hand2" if link else "",
                                     text_color=Theme.BLUE if link else Theme.TEXT)
            title_lbl.pack(anchor="w", padx=12, pady=(8, 2))
            if link:
                title_lbl.bind("<Button-1>", lambda e, url=link: webbrowser.open(url))
            meta_frame = ctk.CTkFrame(card, fg_color="transparent")
            meta_frame.pack(fill="x", padx=12, pady=(0, 4))
            source = n.get("source", "News")
            publisher = n.get("publisher", "")
            published = n.get("published", "")
            badge_color = Theme.BLUE if "Google" in source else Theme.GREEN if "Bing" in source or "MSN" in source else Theme.YELLOW
            ctk.CTkLabel(meta_frame, text=f" {source} ", fg_color=badge_color, text_color=Theme.ON_ACCENT, corner_radius=4, font=ctk.CTkFont(size=10, weight="bold")).pack(side="left", padx=(0, 8))
            ctk.CTkLabel(meta_frame, text=f"{publisher}", text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=11)).pack(side="left")
            if published:
                ctk.CTkLabel(meta_frame, text=f" | {published[:25]}", text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=11)).pack(side="left")
            if link:
                ctk.CTkButton(meta_frame, text="Open", width=70, height=24, fg_color="transparent", text_color=Theme.TEXT, border_width=1, command=lambda url=link: webbrowser.open(url)).pack(side="right")
    def refresh_news_only(self):
        if not self.current_ticker:
            return
        self.status_var.set("Refreshing news...")
        def thread():
            company_name = self.current_info.get("shortName", "") if self.current_info else ""
            news = NewsFetcher.get_news(self.current_ticker, company_name)
            self.current_news = news
            self.after(0, self.update_news)
            self.after(0, lambda: self.status_var.set(f"OK {len(news)} news articles loaded"))
        threading.Thread(target=thread, daemon=True).start()
