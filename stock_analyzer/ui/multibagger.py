"""Multibagger Screen tab: small, profitable, cash-generating companies with
good returns on capital at a modest P/E (rules in analysis/multibagger.py)."""
from __future__ import annotations
import customtkinter as ctk
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import os
import threading
import time
from stock_analyzer.analysis import multibagger as mb
from stock_analyzer.config import CACHE_DIR
from stock_analyzer.logsetup import log
from stock_analyzer.sources.india import fetch_screener_fundamentals
from stock_analyzer.sources.yahoo import fetch_yahoo_quotes_batch, fetch_yahoo_timeseries_metrics
from stock_analyzer.storage import write_json_atomic
from stock_analyzer.theme import Theme
from stock_analyzer.ui.widgets import page_heading
from stock_analyzer.utils import currency_symbol

MB_DEEP_TTL = 3 * 86400          # deep figures change with quarterly results
MB_WORKERS = 2                   # polite: screener.in throttles bursts
# heading + width for every column; check columns follow evaluate()'s order
MB_COLS = [("#", 30), ("Ticker", 96), ("Company", 120), ("Mkt", 40), ("Price", 70), ("Result", 56),
           ("Mkt value", 70), ("P/E", 44), ("ROCE/ROE", 84), ("Sales gr.", 64), ("Profit gr.", 64),
           ("Debt/Eq", 52), ("FCF 3y", 66), ("Owners", 52), ("Assets/profit", 84)]


def _load_json(name):
    import json
    try:
        with open(os.path.join(CACHE_DIR, name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


class MultibaggerMixin:
    """Multibagger Screen tab."""
    def _build_multibagger_tab(self):
        tab = self.tabs.tab("Multibagger")
        for w in tab.winfo_children():
            w.destroy()
        page_heading(tab, "MULTI", "Multibagger Screen",
                     "Small, profitable, cash-generating companies with good returns on capital at a modest P/E",
                     accent=Theme.GREEN)
        ctrl = ctk.CTkFrame(tab, fg_color=Theme.CARD, corner_radius=8)
        ctrl.pack(fill="x", padx=10, pady=(0, 6))
        ctk.CTkLabel(ctrl, text="Market:", text_color=Theme.TEXT_SOFT).pack(side="left", padx=(12, 6), pady=8)
        self.mb_market_var = getattr(self, "mb_market_var", None) or ctk.StringVar(value="all")
        for txt, val in (("All Markets", "all"), ("US Only", "us"), ("India Only", "in")):
            ctk.CTkRadioButton(ctrl, text=txt, variable=self.mb_market_var, value=val).pack(side="left", padx=8)
        self.mb_run_btn = ctk.CTkButton(ctrl, text="Run Screen", fg_color=Theme.GREEN, text_color=Theme.ON_ACCENT,
                                        font=ctk.CTkFont(size=13, weight="bold"), width=120,
                                        command=self._run_multibagger)
        self.mb_run_btn.pack(side="left", padx=(16, 6), pady=6)
        ctk.CTkButton(ctrl, text="Stop", width=70, fg_color=Theme.CARD_ALT, text_color=Theme.TEXT,
                      command=self._stop_multibagger).pack(side="left", padx=4)
        self.mb_status_var = getattr(self, "mb_status_var", None) or ctk.StringVar(value="")
        ctk.CTkLabel(tab, textvariable=self.mb_status_var, text_color=Theme.TEXT_SOFT, anchor="w", justify="left",
                     wraplength=1000, font=ctk.CTkFont(size=11, weight="bold")).pack(fill="x", padx=12, pady=(0, 2))
        ctk.CTkLabel(tab, justify="left", anchor="w", wraplength=1000, font=ctk.CTkFont(size=10),
                     text_color=Theme.TEXT_MUTED,
                     text=("Rules - India / US: market value Rs300-5,000 cr / $150M-2B; P/E above 0 and up to 25 / 30; "
                           "ROCE 15%+ (also 3-yr average) / ROE 12%+; 5-yr sales growth 12%+ / 10-50% (US data "
                           "covers about 3-4 years); 5-yr profit growth 15%+; debt-to-equity below 0.5 / 1.0; positive "
                           "3-yr free cash flow; promoter holding 50%+ / insiders 5%+; assets not growing faster than "
                           "operating profit. Removed: promoter pledging, negative net worth, cash burn. '-' = no data "
                           "(not counted). PASS = every check with data passed; '1 miss' = all but one. Sorted by free-"
                           "cash-flow yield. No share-price floor. Past winners only - a model screen, not advice.")
                     ).pack(fill="x", padx=12, pady=(0, 4))
        self.mb_progress = ctk.CTkProgressBar(tab, progress_color=Theme.GREEN, fg_color=Theme.CARD_ALT, height=8)
        self.mb_progress.pack(fill="x", padx=10, pady=(0, 5))
        self.mb_progress.set(0)
        hdr = ctk.CTkFrame(tab, fg_color=Theme.CARD_ALT, corner_radius=5)
        hdr.pack(fill="x", padx=10, pady=(0, 2))
        for text, width in MB_COLS:
            ctk.CTkLabel(hdr, text=text, width=width, font=ctk.CTkFont(size=11, weight="bold"),
                         text_color=Theme.BLUE).pack(side="left", padx=1, pady=8)
        self.mb_results_frame = ctk.CTkScrollableFrame(tab, fg_color="transparent")
        self.mb_results_frame.pack(fill="both", expand=True, padx=10, pady=(0, 6))
        last = _load_json("multibagger_last.json")
        if last.get("rows") is not None:
            self.mb_status_var.set(f"Last screen: {last.get('when', '?')} - {last.get('label', '')}")
            self._render_multibagger(last["rows"])
        else:
            ctk.CTkLabel(self.mb_results_frame, text="Press Run Screen. It reads market values for the whole "
                         "market, then the full figures of the companies that fit (about 20-40 minutes).",
                         text_color=Theme.TEXT_MUTED).pack(pady=40)

    def _stop_multibagger(self):
        self._mb_stop = True

    def _run_multibagger(self):
        if getattr(self, "_mb_running", False):
            self.toast("The Multibagger screen is already running", Theme.YELLOW)
            return
        self._mb_running, self._mb_stop = True, False
        market = self.mb_market_var.get()
        threading.Thread(target=self._mb_scan_thread, args=(market,), daemon=True).start()

    def _mb_ui(self, status=None, progress=None):
        def go():
            if status is not None:
                self.mb_status_var.set(status)
            if progress is not None:
                self.mb_progress.set(progress)
        self.after(0, go)

    def _mb_scan_thread(self, market):
        try:
            rows, label = self._mb_scan(market)
            if rows is None:
                return
            when = datetime.now().strftime("%d %b %Y %H:%M")
            write_json_atomic(os.path.join(CACHE_DIR, "multibagger_last.json"),
                              {"when": when, "label": label, "rows": rows})
            self._mb_ui(f"Done {when} - {label}", 1.0)
            self.after(0, lambda: self._render_multibagger(rows))
        except Exception as e:
            log.exception(e)
            self._mb_ui(f"Screen failed: {e}")
        finally:
            self._mb_running = False

    def _mb_scan(self, market):
        """Stage 1: bulk quotes for the universe -> market value / P/E band.
        Stage 2: deep figures for the survivors (screener.in for India, Yahoo's
        yearly figures for the US), cached for 3 days. -> (rows, label)."""
        tickers = self._top20_market_tickers(market)
        self._mb_ui(f"Reading market values for {len(tickers):,} stocks...", 0.02)
        quotes = fetch_yahoo_quotes_batch(tickers) or {}
        cached = self._info_cache() if hasattr(self, "_info_cache") else {}
        base = {}
        for t in tickers:
            q = quotes.get(t) or (cached.get(t) or {}).get("info") or {}
            if mb.quick_pass(q, mb.market_of(t)):
                base[t] = dict(q)
            elif mb.market_of(t) == "IN" and not q.get("marketCap"):
                # Yahoo has no figures (mostly NSE SME): screener.in supplies market value and P/E
                base[t] = dict(q)
        stage1 = list(base)
        log.info(f"Multibagger: {len(stage1)} of {len(tickers)} pass the market value / P/E band "
                 "or have no Yahoo figures (India, checked on screener.in)")
        deep_cache = _load_json("multibagger_cache.json")
        now, done, rows, no_data = time.time(), 0, [], 0

        def deep(t):
            ent = deep_cache.get(t)
            if ent and now - ent.get("ts", 0) < MB_DEEP_TTL:
                return t, ent.get("info") or {}
            if self._mb_stop:
                return t, None
            got = (fetch_screener_fundamentals(t.split(".")[0]) if mb.market_of(t) == "IN"
                   else fetch_yahoo_timeseries_metrics(t)) or {}
            if got:
                deep_cache[t] = {"ts": time.time(), "info": got}
            return t, got

        with ThreadPoolExecutor(max_workers=MB_WORKERS) as ex:
            futs = [ex.submit(deep, t) for t in stage1]
            for fut in as_completed(futs):
                t, got = fut.result()
                done += 1
                if done % 10 == 0 or done == len(stage1):
                    self._mb_ui(f"Checked {done:,} of {len(stage1):,} candidates - {len(rows)} fit so far"
                                + (" - stopping..." if self._mb_stop else ""), 0.05 + 0.95 * done / max(1, len(stage1)))
                    if done % 50 == 0:
                        write_json_atomic(os.path.join(CACHE_DIR, "multibagger_cache.json"), deep_cache)
                if got is None:
                    continue
                if not got:
                    no_data += 1
                info = dict(base[t], **got)
                if not mb.quick_pass(info, mb.market_of(t)):
                    continue              # screener.in's own market value / P/E is outside the band
                ev = mb.evaluate(info, mb.market_of(t))
                if not ev["flags"] and ev["known"] >= mb.MIN_KNOWN and ev["score"] >= ev["known"] - 1:
                    px = info.get("currentPrice") or info.get("regularMarketPrice")
                    rows.append({"ticker": t, "company": str(info.get("longName") or info.get("shortName") or "")[:40],
                                 "market": "US" if mb.market_of(t) == "US" else ("BSE" if t.endswith(".BO") else "NSE"),
                                 "price": f"{currency_symbol(t)}{px:,.2f}" if isinstance(px, (int, float)) else "-",
                                 "passed": ev["passed"], "score": ev["score"], "known": ev["known"],
                                 "checks": [list(c) for c in ev["checks"]], "fcf_yield": ev["fcf_yield"]})
        write_json_atomic(os.path.join(CACHE_DIR, "multibagger_cache.json"),
                          {t: e for t, e in deep_cache.items() if now - e.get("ts", 0) < MB_DEEP_TTL})
        rows.sort(key=lambda r: (not r["passed"], -(r["fcf_yield"] if r["fcf_yield"] is not None else -9)))
        n_pass = sum(r["passed"] for r in rows)
        stopped = " (stopped early)" if self._mb_stop else ""
        if no_data:
            stopped += f" - {no_data} could not be read (no figures, or the data source was busy - run again later to retry them)"
        return rows, (f"{ {'all': 'All markets', 'us': 'US', 'in': 'India'}[market] }: {n_pass} pass, "
                      f"{len(rows) - n_pass} miss one check, from {len(stage1):,} candidates{stopped}")

    def _render_multibagger(self, rows):
        fr = getattr(self, "mb_results_frame", None)
        if fr is None or not fr.winfo_exists():
            return
        for w in fr.winfo_children():
            w.destroy()
        if not rows:
            ctk.CTkLabel(fr, text="No company fits the rules right now.", text_color=Theme.TEXT_MUTED).pack(pady=40)
            return
        widths = [w for _, w in MB_COLS]
        tone = {True: Theme.GREEN, False: Theme.RED, None: Theme.TEXT_MUTED}
        for n, r in enumerate(rows, 1):
            row = ctk.CTkFrame(fr, fg_color=Theme.ROW_TOP if r["passed"] else Theme.CARD_ALT, corner_radius=3)
            row.pack(fill="x", pady=2)
            cell = lambda text, w, color=Theme.TEXT, bold=False, size=11: ctk.CTkLabel(
                row, text=text, width=w, wraplength=w - 6, text_color=color,
                font=ctk.CTkFont(size=size, weight="bold" if bold else "normal")).pack(side="left", padx=1, pady=5)
            cell(str(n), widths[0], Theme.TEXT_MUTED, True)
            ctk.CTkButton(row, text=r["ticker"], width=widths[1], height=26, fg_color=Theme.BLUE,
                          text_color=Theme.ON_ACCENT, font=ctk.CTkFont(size=11, weight="bold"),
                          command=lambda t=r["ticker"]: self.analyze_ticker(t)).pack(side="left", padx=1, pady=4)
            cell(r["company"], widths[2], Theme.TEXT_SOFT, size=10)
            cell(r["market"], widths[3], Theme.GREEN if r["market"] == "US" else Theme.YELLOW, True, 10)
            cell(r["price"], widths[4])
            cell("PASS" if r["passed"] else "1 miss", widths[5], Theme.GREEN if r["passed"] else Theme.YELLOW, True)
            for (name, text, ok), w in zip(r["checks"], widths[6:]):
                cell(text, w, tone[ok], ok is True, 10)
