"""Shareholding tab: India pattern table, US ownership + 13F / N-PORT 1-year history."""
from __future__ import annotations
import customtkinter as ctk
import datetime
import threading
from stock_analyzer.logsetup import log
from stock_analyzer.sources.exchanges import build_isin_cross_map, load_symbol_master_cache
from stock_analyzer.sources.sec import SEC_CONTACT
from stock_analyzer.sources.shareholding import (
    fetch_shareholding_india, fetch_shareholding_us, fetch_us_13f_history, fetch_us_fund_1y)
from stock_analyzer.theme import Theme
from stock_analyzer.ui.widgets import page_heading

class ShareholdingMixin:
    """Shareholding tab: India pattern table, US ownership + 13F history."""
    # ----------------------------------------------------------------
    # SHAREHOLDING tab: quarterly Promoter / FII / DII / MF holding CHANGES
    # India: screener.in shareholding-pattern table (up to ~12 quarters).
    # US:    Yahoo quoteSummary major-holders + top institutions/funds with
    #        each entry's report date and 13F delta (last 4 reported quarters).
    # ----------------------------------------------------------------
    def _build_shareholding_tab(self):
        """Build the Shareholding (promoter/FII/DII/MF change tracker) tab."""
        tab = self.tabs.tab("Shareholding")
        for w in tab.winfo_children():
            w.destroy()
        page_heading(tab, "SHARE", "Shareholding Pattern Changes",
                     "Promoter / Owner / FII / DII / Mutual Fund holding change over the last 4 quarters - India via screener.in pattern table, US via Yahoo 13F ownership",
                     accent=Theme.PURPLE)
        control = ctk.CTkFrame(tab, fg_color=Theme.CARD, corner_radius=8)
        control.pack(fill="x", padx=10, pady=(0, 6))
        ctk.CTkLabel(control, text="Ticker:", text_color=Theme.TEXT_MUTED).pack(side="left", padx=(12, 5), pady=10)
        self.sh_var = ctk.StringVar(value=getattr(self, "current_ticker", "") or "")
        e = ctk.CTkEntry(control, textvariable=self.sh_var, width=170, font=ctk.CTkFont(size=13, weight="bold"))
        e.pack(side="left", padx=5, pady=10)
        e.bind("<Return>", lambda _e: self._fetch_shareholding())
        ctk.CTkButton(control, text="Fetch Holdings", width=130, fg_color=Theme.PURPLE,
                      text_color=Theme.ON_ACCENT, font=ctk.CTkFont(size=12, weight="bold"),
                      command=self._fetch_shareholding).pack(side="left", padx=8)
        ctk.CTkButton(control, text="Use Current Stock", width=130, fg_color=Theme.BLUE,
                      text_color=Theme.ON_ACCENT, font=ctk.CTkFont(size=12, weight="bold"),
                      command=self._shareholding_use_current).pack(side="left", padx=8)
        self.sh_status_var = ctk.StringVar(value="Enter a ticker (e.g. RELIANCE.NS, TCS.NS, NVDA) and press Fetch Holdings")
        ctk.CTkLabel(tab, textvariable=self.sh_status_var, text_color=Theme.YELLOW,
                     font=ctk.CTkFont(size=11)).pack(anchor="w", padx=14, pady=(0, 4))
        self.sh_results = ctk.CTkScrollableFrame(tab, fg_color="transparent")
        self.sh_results.pack(fill="both", expand=True, padx=8, pady=4)
    def _shareholding_autoload(self):
        """Clicking the Shareholding tab loads the analysed stock straight away
        (used to need 'Use Current Stock' and then the 13F button)."""
        tkr = getattr(self, "current_ticker", "") or self.ticker_var.get().strip().upper()
        # once per stock, so a ticker typed here isn't replaced on every visit
        if tkr and tkr != getattr(self, "_sh_auto", None):
            self._sh_auto = tkr
            self.sh_var.set(tkr)
            self._fetch_shareholding()
    def _shareholding_use_current(self):
        tkr = getattr(self, "current_ticker", "") or self.ticker_var.get().strip().upper()
        if tkr:
            self.sh_var.set(tkr)
            self._fetch_shareholding()
        else:
            self.sh_status_var.set("No stock is currently analyzed - type a ticker instead.")
    def _fetch_shareholding(self):
        tkr = self.sh_var.get().strip().upper()
        if not tkr:
            self.sh_status_var.set("Enter a ticker first.")
            return
        db = getattr(self, "ticker_db", {}) or {}
        if "." not in tkr and tkr not in db:
            for cand in (f"{tkr}.NS", f"{tkr}.BO"):
                if cand in db:
                    tkr = cand
                    self.sh_var.set(tkr)
                    break
        for w in self.sh_results.winfo_children():
            w.destroy()
        self.sh_status_var.set(f"Fetching shareholding for {tkr} (screener.in / Yahoo 13F)...")
        self._sh_req = tkr
        threading.Thread(target=self._shareholding_thread, args=(tkr,), daemon=True).start()
    def _shareholding_thread(self, ticker):
        india = ticker.endswith((".NS", ".BO"))
        # set BEFORE the fetch: if it raises, the except path still needs it
        # (the old 'out, kind = {}, kind' hit UnboundLocalError and killed the
        # thread, leaving the tab stuck on 'Fetching...')
        kind = "IN" if india else "US"
        try:
            if india:
                if not getattr(self, "_isin_cross", None):
                    try:
                        self._isin_cross = build_isin_cross_map(load_symbol_master_cache())
                    except Exception:
                        self._isin_cross = {}
                out = fetch_shareholding_india(ticker, self._isin_cross)
            else:
                out = fetch_shareholding_us(ticker)
        except Exception:
            log.exception("shareholding fetch failed")
            out = {}
        self.after(0, lambda k=kind, o=out, t=ticker: self._render_shareholding(t, k, o))
        if kind == "US" and out:
            self._shareholding_us_history(ticker, out)
    def _shareholding_us_history(self, ticker, ow):
        """1-year holder history, loaded with the tab (was a separate button):
        institutions from SEC 13F, mutual funds / ETFs from SEC N-PORT. Runs on
        the fetch thread, then re-renders the US view with the 1Y columns."""
        names = [h.get("name") for h in (ow.get("institutions") or []) if h.get("name")]
        try:
            h13f = fetch_us_13f_history(ticker, names, max_managers=8) or {}
        except Exception:
            h13f = {}
        try:
            hfund = fetch_us_fund_1y(h13f.get("cusip"), [h.get("name") for h in ow.get("funds") or []])
        except Exception:
            hfund = {}
        def show():
            if getattr(self, "_sh_req", ticker) == ticker:   # user hasn't moved on to another ticker
                self._render_shareholding(ticker, "US", dict(ow, h13f=h13f, hfund=hfund))
        self.after(0, show)
    def _render_shareholding(self, ticker, kind, out):
        for w in self.sh_results.winfo_children():
            w.destroy()
        if not out:
            self.sh_status_var.set(
                f"No shareholding data found for {ticker} (source unreachable or symbol unknown).")
            return
        if kind == "IN":
            self._render_shareholding_india(ticker, out)
        else:
            self._render_shareholding_us(ticker, out)
    def _render_shareholding_india(self, ticker, sh):
        quarters = sh.get("quarters", [])[-4:]
        rows = sh.get("rows", {})
        n = len(quarters)
        self.sh_status_var.set(
            f"{sh.get('symbol', ticker)} | source: screener.in (company shareholding pattern) | last {n} quarters")
        def delta(vals, i):
            if not vals or i >= len(vals) or i == 0:
                return None
            a, b = vals[i - 1], vals[i]
            if a is None or b is None:
                return None
            return b - a
        labels = [("Promoters / Owners", "promoters", Theme.YELLOW),
                  ("FII (Foreign Inst.)", "fii", Theme.BLUE),
                  ("DII (Domestic Inst.)", "dii", Theme.GREEN),
                  ("Government", "government", Theme.TEXT_MUTED),
                  ("Public", "public", Theme.TEXT_MUTED)]
        grid = ctk.CTkFrame(self.sh_results, fg_color=Theme.CARD, corner_radius=8)
        grid.pack(fill="x", pady=6, padx=4)
        ctk.CTkLabel(grid, text="Quarterly holding pattern (% of shares)",
                     font=ctk.CTkFont(size=13, weight="bold"), text_color=Theme.TEXT,
                     anchor="w").grid(row=0, column=0, columnspan=1 + n * 2, sticky="w", padx=12, pady=(10, 6))
        ctk.CTkLabel(grid, text="Holder", font=ctk.CTkFont(size=11, weight="bold"),
                     text_color=Theme.BLUE).grid(row=1, column=0, padx=12, pady=4, sticky="w")
        for j, q in enumerate(quarters):
            ctk.CTkLabel(grid, text=q, font=ctk.CTkFont(size=11, weight="bold"),
                         text_color=Theme.BLUE).grid(row=1, column=1 + j * 2, padx=6, pady=4)
            ctk.CTkLabel(grid, text="QoQ", font=ctk.CTkFont(size=10),
                         text_color=Theme.TEXT_MUTED).grid(row=1, column=2 + j * 2, padx=2, pady=4)
        ri = 2
        for name, key, hcolor in labels:
            vals = rows.get(key)
            if not vals:
                continue
            vals = vals[-4:]
            ctk.CTkLabel(grid, text=name, text_color=hcolor,
                         font=ctk.CTkFont(size=11, weight="bold")).grid(row=ri, column=0, padx=12, pady=3, sticky="w")
            for j in range(n):
                v = vals[j] if j < len(vals) else None
                txt = f"{v:.2f}%" if v is not None else "-"
                ctk.CTkLabel(grid, text=txt, text_color=Theme.TEXT,
                             font=ctk.CTkFont(size=11)).grid(row=ri, column=1 + j * 2, padx=6, pady=3)
                d = delta(vals, j)
                if d is None:
                    dt, dc = "-", Theme.TEXT_MUTED
                else:
                    up = d > 0.0001
                    down = d < -0.0001
                    dt = f"{d:+.2f}"   # ':+' already signs it (was printing '++0.25')
                    dc = Theme.GREEN if up else Theme.RED if down else Theme.TEXT_MUTED
                ctk.CTkLabel(grid, text=dt, text_color=dc,
                             font=ctk.CTkFont(size=10)).grid(row=ri, column=2 + j * 2, padx=2, pady=3)
            ri += 1
        hv = (sh.get("holders") or [])[-4:]
        if hv:
            ctk.CTkLabel(grid, text="No. of Shareholders", text_color=Theme.TEXT_MUTED,
                         font=ctk.CTkFont(size=11)).grid(row=ri, column=0, padx=12, pady=(6, 10), sticky="w")
            for j in range(n):
                v = hv[j] if j < len(hv) else None
                txt = f"{int(v):,}" if v is not None else "-"
                ctk.CTkLabel(grid, text=txt, text_color=Theme.TEXT_SOFT,
                             font=ctk.CTkFont(size=10)).grid(row=ri, column=1 + j * 2, padx=6, pady=(6, 10))
                dd = delta(hv, j)
                if dd is None:
                    dt, dc = "-", Theme.TEXT_MUTED
                else:
                    dt = f"{'+' if dd >= 0 else ''}{int(dd):,}"
                    d_pc = (hv[j] / hv[j - 1] - 1) * 100 if j > 0 and hv[j - 1] else 0
                    dc = Theme.RED if d_pc > 2 else Theme.GREEN if d_pc < -2 else Theme.TEXT_MUTED
                ctk.CTkLabel(grid, text=dt, text_color=dc,
                             font=ctk.CTkFont(size=10)).grid(row=ri, column=2 + j * 2, padx=2, pady=(6, 10))
        sig = []
        for key, nm in (("promoters", "Promoters"), ("fii", "FII"), ("dii", "DII")):
            v = rows.get(key)
            if v and len(v) >= 2 and None not in v[-2:]:
                base = v[-4] if len(v) >= 4 and v[-4] is not None else v[0]
                if base is None:
                    continue
                c4 = v[-1] - base
                if c4 > 0.2:
                    sig.append(f"{nm} INCREASING (+{c4:.2f}% / 4Q)")
                elif c4 < -0.2:
                    sig.append(f"{nm} DECREASING ({c4:.2f}% / 4Q)")
        if sig:
            color = Theme.GREEN if any("INCREASING" in s for s in sig) else Theme.YELLOW
            ctk.CTkLabel(self.sh_results, text="Signal: " + "  |  ".join(sig),
                         text_color=color, font=ctk.CTkFont(size=12, weight="bold"),
                         wraplength=900, justify="left").pack(anchor="w", padx=10, pady=8)
    def _render_shareholding_us(self, ticker, ow):
        self.sh_status_var.set(
            f"{ticker} | source: Yahoo Finance (13F institutional ownership, latest reported quarters)")
        loading = "h13f" not in ow          # 1Y history still on its way (see _shareholding_us_history)
        # 1Y pairs (shares now, shares a year earlier); funds also carry a span
        # label when their filing history is shorter than a year
        inst_1y, inst_by_cik = {}, {}
        for h in (ow.get("h13f") or {}).get("holders") or []:
            q = h.get("quarters") or {}
            p = max(q) if q else None
            pair = ((q[p].get("shares"), (q.get(f"{int(p[:4]) - 1}{p[4:]}") or {}).get("shares"))
                    if p else (None, None))
            inst_1y[h.get("name")] = pair
            inst_by_cik[h.get("cik")] = pair   # two Yahoo names can map to one filer: count it once
        fund_1y, fund_full = {}, []
        for nm, f in (ow.get("hfund") or {}).items():
            span = ""
            try:
                days = (datetime.date.fromisoformat(f["date"]) - datetime.date.fromisoformat(f["prior_date"])).days
                span = f" ({round(days / 30.4)}M)" if days < 330 else ""
            except Exception:
                pass
            fund_1y[nm] = (f.get("shares"), f.get("prior_shares"), span)
            if not span:
                fund_full.append((f.get("shares"), f.get("prior_shares")))
        def chg(now, then, span="", new_if_missing=False):
            """(text, colour) for a 1Y share-count change."""
            if loading:
                return "loading...", Theme.TEXT_MUTED
            if not now:
                return "n/a", Theme.TEXT_MUTED
            if not then:   # N-PORT: filing read, stock absent = new position; 13F: quarter missing
                return ("new", Theme.GREEN) if new_if_missing else ("n/a", Theme.TEXT_MUTED)
            d = (now / then - 1) * 100
            return f"{d:+.1f}%{span}", Theme.GREEN if d > 0.05 else Theme.RED if d < -0.05 else Theme.TEXT_MUTED
        def combined(pairs):
            both = [(a, b) for a, b in pairs if a and b]
            return chg(sum(a for a, _ in both), sum(b for _, b in both)) if both else chg(None, None)
        try:
            d = float(ow["insiders_1y"].rstrip("%"))
            ins_chg = ow["insiders_1y"], Theme.GREEN if d > 0 else Theme.RED if d < 0 else Theme.TEXT_MUTED
        except (KeyError, AttributeError, ValueError):
            ins_chg = "n/a", Theme.TEXT_MUTED
        fund_sum = 0.0
        for h in (ow.get("funds") or [])[:10]:
            try:
                fund_sum += float(str(h.get("pct") or "0").replace("%", ""))
            except ValueError:
                pass
        grid = ctk.CTkFrame(self.sh_results, fg_color=Theme.CARD, corner_radius=8)
        grid.pack(fill="x", pady=6, padx=4)
        ctk.CTkLabel(grid, text="Ownership summary", font=ctk.CTkFont(size=13, weight="bold"),
                     text_color=Theme.TEXT, anchor="w").pack(anchor="w", padx=12, pady=(10, 6))
        for lab, val, col, one_y, basis in [
                ("Insiders / Promoter-class held", ow.get("insiders_pct"), Theme.YELLOW,
                 ins_chg, "open-market buys minus sells (Yahoo insider transactions)"),
                ("Institutions held", ow.get("institutions_pct"), Theme.BLUE,
                 combined(inst_by_cik.values()), "top institutions combined, shares (SEC 13F)"),
                ("Institutions (float)", ow.get("float_inst_pct"), Theme.BLUE, None, ""),
                ("Institutions count", ow.get("institutions_count"), Theme.TEXT_MUTED, None, ""),
                ("Top 10 mutual funds / ETFs held", f"{fund_sum:.2f}%" if fund_sum else None, Theme.GREEN,
                 combined(fund_full), "top funds combined, shares (SEC N-PORT)")]:
            if not val:
                continue
            r = ctk.CTkFrame(grid, fg_color="transparent")
            r.pack(fill="x", padx=12, pady=1)
            ctk.CTkLabel(r, text=lab, text_color=Theme.TEXT_SOFT, width=250, anchor="w").pack(side="left")
            ctk.CTkLabel(r, text=val, text_color=col, width=80, anchor="w",
                         font=ctk.CTkFont(size=12, weight="bold")).pack(side="left")
            if one_y:
                ctk.CTkLabel(r, text=f"1Y: {one_y[0]}", text_color=one_y[1], width=120, anchor="w",
                             font=ctk.CTkFont(size=12, weight="bold")).pack(side="left")
                ctk.CTkLabel(r, text=basis, text_color=Theme.TEXT_MUTED,
                             font=ctk.CTkFont(size=10)).pack(side="left")
        def holder_table(title, rows, accent, one_year):
            rows = (rows or [])[:10]
            if not rows:
                return
            ctk.CTkLabel(self.sh_results, text=title, text_color=accent,
                         font=ctk.CTkFont(size=12, weight="bold"), anchor="w").pack(anchor="w", padx=10, pady=(12, 2))
            tbl = ctk.CTkFrame(self.sh_results, fg_color=Theme.CARD, corner_radius=8)
            tbl.pack(fill="x", padx=4, pady=2)
            for j, htxt in enumerate(("Holder", "Held", "QoQ chg", "1Y chg", "Reported")):
                ctk.CTkLabel(tbl, text=htxt, font=ctk.CTkFont(size=11, weight="bold"),
                             text_color=Theme.BLUE, anchor="w").grid(row=0, column=j, padx=12, pady=5, sticky="w")
            for i, h in enumerate(rows, 1):
                ch = h.get("change")
                ch_col = Theme.TEXT_MUTED
                if ch:
                    try:
                        f = float(str(ch).replace("%", "").replace("+", ""))
                        ch_col = Theme.GREEN if f > 0 else Theme.RED if f < 0 else Theme.TEXT_MUTED
                    except Exception:
                        pass
                y_txt, y_col = one_year(h.get("name"))
                for j, (val, c) in enumerate(((h.get("name") or "-", Theme.TEXT_SOFT), (h.get("pct") or "-", Theme.TEXT),
                                              (ch or "-", ch_col), (y_txt, y_col), (h.get("date") or "-", Theme.TEXT))):
                    fnt = ctk.CTkFont(size=10, weight="bold") if j in (2, 3) else ctk.CTkFont(size=10)
                    ctk.CTkLabel(tbl, text=str(val)[:42], text_color=c, font=fnt,
                                 anchor="w").grid(row=i, column=j, padx=12, pady=2, sticky="w")
        holder_table("Top institutional holders (FII-equivalent)", ow.get("institutions"), Theme.BLUE,
                     lambda nm: chg(*inst_1y.get(nm, (None, None))))
        holder_table("Top mutual fund holders", ow.get("funds"), Theme.GREEN,
                     lambda nm: chg(*fund_1y.get(nm, (None, None, "")), new_if_missing=True))
        # per-holder 4-quarter 13F history (SEC EDGAR data) - loaded with the tab
        self._sh13f_status = ctk.CTkLabel(
            self.sh_results,
            text=(("Loading 1-year history from SEC: 13F (institutions) + N-PORT (mutual funds / ETFs), ~20-40s..."
                   if loading else "")
                  + ("" if SEC_CONTACT["configured"] else
                     "  |  tip: add your SEC contact in Settings - SEC may throttle anonymous requests")),
            text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=10), anchor="w")
        self._sh13f_status.pack(anchor="w", padx=14, pady=(12, 4))
        ctk.CTkLabel(self.sh_results,
                     text="Note: QoQ chg = Yahoo's change vs that holder's previous filing. 1Y chg = shares held now vs a year "
                          "earlier (institutions: SEC 13F, same quarter last year; funds: SEC N-PORT, (6M) etc. = shorter "
                          "filing history). n/a = holder not matched to an SEC filer.",
                     text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=10), wraplength=900,
                     justify="left").pack(anchor="w", padx=10, pady=10)
        if not loading:
            self._render_13f_history(ticker, ow.get("h13f"))
    def _render_13f_history(self, ticker, res):
        if not res or not res.get("holders"):
            self._sh13f_status.configure(text="no 13F history matched (managers not in verified map or source unreachable)")
            return
        periods = res.get("periods", [])[:4]
        self._sh13f_status.configure(
            text=f"CUSIP {res.get('cusip')} | {len(res['holders'])} holders matched | {len(res.get('skipped', []))} skipped")
        card = ctk.CTkFrame(self.sh_results, fg_color=Theme.CARD, corner_radius=8)
        card.pack(fill="x", padx=4, pady=(6, 12))
        ctk.CTkLabel(card, text=f"{ticker} - 13F quarterly position history (shares held)",
                     font=ctk.CTkFont(size=13, weight="bold"), text_color=Theme.TEXT,
                     anchor="w").grid(row=0, column=0, columnspan=1 + len(periods) * 2,
                                      sticky="w", padx=12, pady=(10, 4))
        ctk.CTkLabel(card, text="Holder (13F filer)", font=ctk.CTkFont(size=11, weight="bold"),
                     text_color=Theme.BLUE).grid(row=1, column=0, padx=12, pady=4, sticky="w")
        for j, p in enumerate(periods):
            ctk.CTkLabel(card, text=p, font=ctk.CTkFont(size=11, weight="bold"),
                         text_color=Theme.BLUE).grid(row=1, column=1 + j * 2, padx=6, pady=4)
            ctk.CTkLabel(card, text="QoQ", font=ctk.CTkFont(size=10),
                         text_color=Theme.TEXT_MUTED).grid(row=1, column=2 + j * 2, padx=2, pady=4)
        ri = 2
        stale = set(res.get("stale") or [])
        for h in res["holders"]:
            q = h.get("quarters", {})
            nm = (h.get("name") or "")[:34] + (" *" if h.get("name") in stale else "")
            ctk.CTkLabel(card, text=nm, text_color=Theme.TEXT_SOFT,
                         font=ctk.CTkFont(size=10, weight="bold"),
                         anchor="w").grid(row=ri, column=0, padx=12, pady=2, sticky="w")
            own = sorted(q.keys(), reverse=True)   # newest -> oldest
            for j, p in enumerate(periods):
                cell = q.get(p)
                if cell and cell.get("shares"):
                    sh = cell["shares"]
                    txt = (f"{sh/1e9:.2f}B" if sh >= 1e9 else
                           f"{sh/1e6:.1f}M" if sh >= 1e6 else f"{sh:,.0f}")
                    # The grid renders newest-first, so a column's previous
                    # (older) quarter sits to its RIGHT: QoQ = this period vs
                    # the holder's own next-older reported period, not the
                    # column the walking cursor just visited (that inverted
                    # the sign for every holder).
                    dt, dc = "-", Theme.TEXT_MUTED
                    k = own.index(p) if p in own else -1
                    if 0 <= k < len(own) - 1:
                        older = (q.get(own[k + 1]) or {}).get("shares")
                        if older:
                            d = sh / older - 1.0
                            dt = f"{d*100:+.1f}%"
                            dc = Theme.GREEN if d > 0.002 else Theme.RED if d < -0.002 else Theme.TEXT_MUTED
                else:
                    txt, dt, dc = "-", "-", Theme.TEXT_MUTED
                ctk.CTkLabel(card, text=txt, text_color=Theme.TEXT,
                             font=ctk.CTkFont(size=10)).grid(row=ri, column=1 + j * 2, padx=6, pady=2)
                ctk.CTkLabel(card, text=dt, text_color=dc,
                             font=ctk.CTkFont(size=9)).grid(row=ri, column=2 + j * 2, padx=2, pady=2)
            ri += 1
        note = "* = this manager's data lags the latest quarter (its newest 13F not yet ingested by the source)"
        if res.get("stale"):
            ctk.CTkLabel(card, text=note, text_color=Theme.TEXT_MUTED,
                         font=ctk.CTkFont(size=9), anchor="w").grid(
                row=ri, column=0, columnspan=4, sticky="w", padx=12, pady=(6, 10))
        ctk.CTkLabel(card, text="Source: SEC EDGAR 13F information tables via 13f.info",
                     text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=9), anchor="w").grid(
            row=ri + 1, column=0, columnspan=4, sticky="w", padx=12, pady=(0, 10))
        # aggregate row: sum of matched holders per period
        if len(res["holders"]) >= 2:
            tot = {}
            for h in res["holders"]:
                for p, cell in h.get("quarters", {}).items():
                    tot[p] = tot.get(p, 0.0) + (cell.get("shares") or 0.0)
            ctk.CTkLabel(card, text="TOTAL (matched)", text_color=Theme.BLUE,
                         font=ctk.CTkFont(size=10, weight="bold")).grid(
                row=ri + 2, column=0, padx=12, pady=4, sticky="w")
            for j, p in enumerate(periods):
                v = tot.get(p)
                txt = f"{v/1e9:.2f}B" if v and v >= 1e9 else (f"{v/1e6:.1f}M" if v else "-")
                ctk.CTkLabel(card, text=txt, text_color=Theme.BLUE,
                             font=ctk.CTkFont(size=10, weight="bold")).grid(
                    row=ri + 2, column=1 + j * 2, padx=6, pady=4)
