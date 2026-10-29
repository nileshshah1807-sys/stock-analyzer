"""Score back-test panel (inside the Top 20 tab): replay of the price-based
score + the track record of saved scans."""
from __future__ import annotations
from datetime import datetime
import threading
import time

import customtkinter as ctk

from stock_analyzer import scan_store
from stock_analyzer.analysis.backtest import run_price_backtest, track_record, verdict
from stock_analyzer.logsetup import log
from stock_analyzer.sources.exchanges import load_symbol_master_cache
from stock_analyzer.sources.market import home_universe
from stock_analyzer.sources.yahoo import fetch_yahoo_quotes_batch
from stock_analyzer.theme import Theme

BT_US_STOCKS = 150        # replay universe: the largest US companies ...
BT_IN_STOCKS = 150        # ... and NSE index members (each scored at ~9 month-ends)
BT_PERIOD = "2y"          # 1y to score on + the months that are replayed
GROUP_NAMES = ("Bottom fifth (lowest scores)", "2nd fifth", "Middle fifth", "4th fifth",
               "Top fifth (highest scores)")
BENCH_SYMBOLS = {"US": "^GSPC", "IN": "^NSEI", "BSESN": "^BSESN"}


class BacktestMixin:
    """Score back-test: does a high score precede better returns?"""
    def open_backtest_panel(self):
        """Swap the Top 20 results table for the back-test panel."""
        box = getattr(self, "top20_results_container", None)
        if box is None:
            return
        if getattr(self, "bt_panel", None) is None or not self.bt_panel.winfo_exists():
            self.bt_panel = ctk.CTkScrollableFrame(box.master, fg_color="transparent")
        box.pack_forget()
        self.bt_panel.pack(fill="both", expand=True, padx=10, pady=5)
        if getattr(self, "_bt_result", None) is None:
            self._bt_result = scan_store.load_backtest()
        self._render_backtest()
    def close_backtest_panel(self):
        panel = getattr(self, "bt_panel", None)
        if panel is not None and panel.winfo_exists():
            panel.pack_forget()
        box = getattr(self, "top20_results_container", None)
        if box is not None:
            box.pack(fill="both", expand=True, padx=10, pady=5)
    # ---- running it ----
    def _run_backtest(self):
        if getattr(self, "_bt_running", False):
            return
        self._bt_running = True
        self._bt_status = "Starting..."
        self._render_backtest()
        threading.Thread(target=self._backtest_thread, daemon=True).start()
    def _bt_progress(self, text):
        self._bt_status = text
        self.after(0, self._paint_bt_status)
    def _paint_bt_status(self):
        var = getattr(self, "bt_status_var", None)
        if var is not None:
            try:
                var.set(self._bt_status or "")
            except Exception:
                pass
    def _backtest_thread(self):
        try:
            result = {"replay": self._bt_replay(), "track": self._bt_track_record(), "ts": time.time()}
            self._bt_result = result
            scan_store.save_backtest(result)
        except Exception as e:
            log.exception("score back-test failed")
            self._bt_result = {"replay": {"error": f"The back-test could not run: {e}"},
                               "track": {"scans": [], "summary": None}, "ts": time.time()}
        finally:
            self._bt_running = False
            self._bt_status = ""
            self.after(0, self._render_backtest)
    def _bt_replay(self):
        """Download ~2 years of daily bars for the replay universe and run it."""
        us, india, _, _ = home_universe(load_symbol_master_cache())
        tickers = us[:BT_US_STOCKS] + india[:BT_IN_STOCKS]
        frames, n = {}, len(tickers)
        for i in range(0, n, 100):
            batch = tickers[i:i + 100]
            self._bt_progress(f"Downloading two years of prices - {min(i + 100, n)}/{n} stocks...")
            try:
                data = self._download_with_retry(batch, period=BT_PERIOD)
            except Exception as e:
                log.debug(f"back-test batch download failed: {e}")
                continue
            for t in batch:
                try:
                    sub = data[t] if len(batch) > 1 else data
                    sub = sub.dropna(how="all").dropna(subset=["Close"])
                    if len(sub) > 60:
                        frames[t] = sub
                except Exception:
                    continue
        self._bt_progress("Downloading the index history...")
        benches = {}
        try:
            idx = self._download_with_retry([BENCH_SYMBOLS["US"], BENCH_SYMBOLS["IN"]], period=BT_PERIOD)
            for key in ("US", "IN"):
                try:
                    benches[key] = idx[BENCH_SYMBOLS[key]]["Close"].dropna()
                except Exception:
                    pass
        except Exception as e:
            log.debug(f"back-test index download failed: {e}")
        last = [0.0]
        def progress(frac):
            if frac - last[0] >= 0.02 or frac >= 1.0:
                last[0] = frac
                self._bt_progress(f"Replaying the score at past month-ends - {frac * 100:.0f}%...")
        result = run_price_backtest(frames, benches, progress=progress)
        if "error" not in result:
            log.info(f"Score back-test: {result['stocks']} stocks, {len(result['dates'])} dates, "
                     f"{result['observations']} observations")
        return result
    def _bt_track_record(self):
        """Saved scans' picks vs today's prices (bulk quotes)."""
        history = scan_store.load_history()
        tickers = sorted({r.get("ticker") for h in history for r in h.get("rows") or [] if r.get("ticker")})
        if not tickers:
            return {"scans": [], "summary": None, "saved": 0}
        self._bt_progress("Pricing the picks of your saved scans...")
        try:
            quotes = fetch_yahoo_quotes_batch(tickers + list(BENCH_SYMBOLS.values())) or {}
        except Exception:
            quotes = {}
        prices = {t: q.get("currentPrice") for t, q in quotes.items() if q.get("currentPrice")}
        bench_now = {k: prices.get(sym) for k, sym in BENCH_SYMBOLS.items()}
        out = track_record(history, prices, bench_now)
        out["saved"] = len(history)
        return out
    # ---- drawing it ----
    def _render_backtest(self):
        panel = getattr(self, "bt_panel", None)
        if panel is None or not panel.winfo_exists():
            return
        for w in panel.winfo_children():
            w.destroy()
        head = ctk.CTkFrame(panel, fg_color="transparent")
        head.pack(fill="x", pady=(0, 6))
        ctk.CTkLabel(head, text="SCORE BACK-TEST", font=ctk.CTkFont(size=16, weight="bold"),
                     text_color=Theme.YELLOW).pack(side="left", padx=(4, 12))
        ctk.CTkLabel(head, text="Did high-scoring stocks go on to do better?",
                     font=ctk.CTkFont(size=12), text_color=Theme.TEXT_MUTED).pack(side="left")
        ctk.CTkButton(head, text="Back to Top 20", width=120, height=30, fg_color=Theme.CARD_ALT,
                      text_color=Theme.TEXT, command=self.close_backtest_panel).pack(side="right", padx=4)
        running = getattr(self, "_bt_running", False)
        ctk.CTkButton(head, text="Running..." if running else "Run back-test (1-2 min)", width=190, height=30,
                      fg_color=Theme.BLUE, text_color=Theme.ON_ACCENT, state="disabled" if running else "normal",
                      font=ctk.CTkFont(size=12, weight="bold"), command=self._run_backtest).pack(side="right", padx=4)
        self.bt_status_var = ctk.StringVar(value=getattr(self, "_bt_status", "") or "")
        ctk.CTkLabel(panel, textvariable=self.bt_status_var, text_color=Theme.ACCENT,
                     font=ctk.CTkFont(size=11)).pack(anchor="w", padx=6)
        res = getattr(self, "_bt_result", None)
        if not res:
            ctk.CTkLabel(panel, text=("No back-test has been run yet. It replays the price-based half of the score "
                                      f"on {BT_US_STOCKS} large US and {BT_IN_STOCKS} large Indian companies at past "
                                      "month-ends, then measures what the stocks did next. It also checks how the "
                                      "picks of your saved Top 20 scans have done since."),
                         text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=12), wraplength=1000,
                         justify="left").pack(anchor="w", padx=6, pady=20)
            return
        if res.get("ts"):
            ctk.CTkLabel(panel, text=f"Computed {datetime.fromtimestamp(res['ts']).strftime('%d %b %Y %H:%M')}",
                         text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=10)).pack(anchor="w", padx=6)
        self._render_bt_replay(panel, res.get("replay") or {})
        self._render_bt_track(panel, res.get("track") or {})
        notes = ctk.CTkFrame(panel, fg_color=Theme.CARD, corner_radius=8, border_width=1, border_color=Theme.BORDER)
        notes.pack(fill="x", pady=8, padx=2)
        ctk.CTkLabel(notes, text="What this can and cannot tell you", font=ctk.CTkFont(size=13, weight="bold"),
                     text_color=Theme.TEXT).pack(anchor="w", padx=12, pady=(10, 4))
        for line in (
                "The replay covers only the price-based half of the score (Technical, Momentum, Risk, Beta). "
                "Fundamentals cannot be replayed: no free source records what a company's P/E or ROE was on a past date.",
                "The replay uses today's large companies. Firms that shrank or were delisted are missing, which "
                "flatters every group - that is why all five groups can beat the index at once.",
                "About a year of month-ends is a small sample, and the 3-month windows overlap. Treat a gap with "
                "t below about 2 as unproven.",
                "The track record is the real test of the full score, and it grows with every scan you run.",
                "Past results do not predict future returns. This is not investment advice."):
            ctk.CTkLabel(notes, text="* " + line, text_color=Theme.TEXT_SOFT, font=ctk.CTkFont(size=11),
                         wraplength=1000, justify="left", anchor="w").pack(anchor="w", padx=14, pady=1)
        ctk.CTkLabel(notes, text="").pack(pady=1)
    def _bt_card(self, panel, title):
        card = ctk.CTkFrame(panel, fg_color=Theme.CARD, corner_radius=8, border_width=1, border_color=Theme.BORDER)
        card.pack(fill="x", pady=6, padx=2)
        ctk.CTkLabel(card, text=title, font=ctk.CTkFont(size=13, weight="bold"),
                     text_color=Theme.BLUE).pack(anchor="w", padx=12, pady=(10, 4))
        return card
    @staticmethod
    def _pct_cell(v):
        """('+1.84%', colour) for a fraction; ('-', muted) when unknown."""
        if v is None:
            return "-", Theme.TEXT_MUTED
        return f"{v * 100:+.2f}%", (Theme.GREEN if v >= 0 else Theme.RED)
    def _render_bt_replay(self, panel, rep):
        card = self._bt_card(panel, "1. Replay of the price-based half of the score")
        if rep.get("error") or not rep.get("horizons"):
            ctk.CTkLabel(card, text=rep.get("error") or "No replay result.", text_color=Theme.YELLOW,
                         font=ctk.CTkFont(size=12), wraplength=1000, justify="left").pack(anchor="w", padx=12, pady=(0, 10))
            return
        dates = rep.get("dates") or []
        mk = rep.get("markets") or {}
        periods = max((int(v.get("periods") or 0) for v in rep["horizons"].values()), default=0)
        ctk.CTkLabel(card, text=(f"{rep.get('stocks', 0)} stocks (US {mk.get('US', 0)}, India {mk.get('IN', 0)}), "
                                 f"scored about once a month from {dates[0]} to {dates[-1]} - {periods} market-months, "
                                 f"{rep.get('observations', 0):,} observations. Each month the stocks of a market "
                                 "are split into five equal groups by score."),
                     text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=11), wraplength=1000,
                     justify="left").pack(anchor="w", padx=12)
        hz = {int(k): v for k, v in rep["horizons"].items()}
        order = sorted(hz)
        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(anchor="w", padx=12, pady=8)
        cols = ["Group"]
        for h in order:
            m = max(1, round(h / 21))
            cols += [f"Next {m} month{'s' if m > 1 else ''}", "vs index"]
        for j, name in enumerate(cols):
            ctk.CTkLabel(grid, text=name, font=ctk.CTkFont(size=11, weight="bold"), text_color=Theme.BLUE,
                         width=230 if j == 0 else 110, anchor="w" if j == 0 else "e").grid(row=0, column=j, padx=6, pady=3)
        groups = rep.get("groups") or 5
        for row, g in enumerate(reversed(range(groups)), 1):          # top fifth first
            ctk.CTkLabel(grid, text=GROUP_NAMES[g] if groups == 5 else f"Group {g + 1}", width=230, anchor="w",
                         font=ctk.CTkFont(size=11, weight="bold" if g in (0, groups - 1) else "normal"),
                         text_color=Theme.TEXT).grid(row=row, column=0, padx=6, pady=2)
            col = 1
            for h in order:
                for key in ("group_return", "group_excess"):
                    txt, clr = self._pct_cell(hz[h][key][g])
                    ctk.CTkLabel(grid, text=txt, width=110, anchor="e", text_color=clr,
                                 font=ctk.CTkFont(size=11, weight="bold")).grid(row=row, column=col, padx=6, pady=2)
                    col += 1
        for h in order:
            ctk.CTkLabel(card, text=verdict({"horizons": hz}, h), text_color=Theme.TEXT, font=ctk.CTkFont(size=12),
                         wraplength=1000, justify="left").pack(anchor="w", padx=12, pady=2)
        ctk.CTkLabel(card, text="").pack(pady=1)
    def _render_bt_track(self, panel, track):
        card = self._bt_card(panel, "2. Track record of your saved Top 20 scans (the full score)")
        scans, summary = track.get("scans") or [], track.get("summary")
        if not scans:
            saved = track.get("saved", 0)
            ctk.CTkLabel(card, text=(f"{saved} scan{'s' if saved != 1 else ''} saved so far, none older than 5 days. "
                                     "Every finished scan is recorded with its prices and index levels; once a scan "
                                     "is a week old its picks are compared with today's prices here."),
                         text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=12), wraplength=1000,
                         justify="left").pack(anchor="w", padx=12, pady=(0, 10))
            return
        if summary:
            ret, rc = self._pct_cell(summary["avg_return"])
            exc, _ = self._pct_cell(summary.get("avg_excess"))
            ctk.CTkLabel(card, text=(f"{summary['picks']} picks from {summary['scans']} scans: average return {ret} "
                                     f"since the scan, {exc} versus the index, {summary['pct_up'] * 100:.0f}% of picks up."),
                         text_color=rc, font=ctk.CTkFont(size=12, weight="bold"), wraplength=1000,
                         justify="left").pack(anchor="w", padx=12)
        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(anchor="w", padx=12, pady=8)
        for j, (name, w) in enumerate((("Scan", 150), ("Market", 90), ("Age", 70), ("Picks", 60),
                                       ("Avg return", 100), ("vs index", 100), ("Picks up", 80))):
            ctk.CTkLabel(grid, text=name, width=w, anchor="w" if j < 2 else "e", text_color=Theme.BLUE,
                         font=ctk.CTkFont(size=11, weight="bold")).grid(row=0, column=j, padx=6, pady=3)
        names = {"us": "US only", "in": "India only"}
        for row, s in enumerate(scans[:15], 1):
            ret, rc = self._pct_cell(s["avg_return"])
            exc, ec = self._pct_cell(s.get("avg_excess"))
            cells = ((datetime.fromtimestamp(s["ts"]).strftime("%d %b %Y %H:%M"), 150, "w", Theme.TEXT),
                     (names.get(s["market"], "All markets"), 90, "w", Theme.TEXT_SOFT),
                     (f"{s['days']:.0f} d", 70, "e", Theme.TEXT_SOFT), (str(s["picks"]), 60, "e", Theme.TEXT_SOFT),
                     (ret, 100, "e", rc), (exc, 100, "e", ec),
                     (f"{s['pct_up'] * 100:.0f}%", 80, "e", Theme.TEXT_SOFT))
            for j, (txt, w, anchor, clr) in enumerate(cells):
                ctk.CTkLabel(grid, text=txt, width=w, anchor=anchor, text_color=clr,
                             font=ctk.CTkFont(size=11)).grid(row=row, column=j, padx=6, pady=2)
        ctk.CTkLabel(card, text="Price return since the scan, not adjusted for dividends or splits.",
                     text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=10)).pack(anchor="w", padx=12, pady=(0, 10))
