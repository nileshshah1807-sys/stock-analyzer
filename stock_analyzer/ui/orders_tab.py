"""Business Orders tab: order book / backlog vs market cap."""
from __future__ import annotations
import customtkinter as ctk
import threading
import webbrowser
from stock_analyzer.sources.exchanges import build_isin_cross_map, load_symbol_master_cache
from stock_analyzer.sources.orders import fetch_business_orders
from stock_analyzer.sources.sec import SEC_CONTACT
from stock_analyzer.theme import Theme
from stock_analyzer.ui.widgets import page_heading
from stock_analyzer.utils import _fmt_market_cap

class OrdersMixin:
    """Business Orders tab: order book / backlog vs market cap."""
    # ----------------------------------------------------------------
    # BUSINESS ORDERS tab: the company's BUSINESS order book (contracts won
    # from customers, not yet executed) compared with market capitalization.
    # India: official exchange announcement stream filtered to order/contract
    #        wins (with stated contract values parsed to crore when shown) -
    #        a true total backlog figure is not published as data.
    # US:    ASC-606 revenue backlog (remaining performance obligation) from
    #        SEC XBRL company facts - real $ values per 10-K/10-Q.
    # ----------------------------------------------------------------
    def _build_business_orders_tab(self):
        tab = self.tabs.tab("Business Orders")
        for w in tab.winfo_children():
            w.destroy()
        page_heading(tab, "ORDERS", "Business Order Book vs Market Cap",
                     "Company's contracts WON from customers (order book / backlog): India via official exchange announcements, US via SEC-filed ASC-606 backlog (RPO) - next to market cap",
                     accent=Theme.GREEN)
        control = ctk.CTkFrame(tab, fg_color=Theme.CARD, corner_radius=8)
        control.pack(fill="x", padx=10, pady=(0, 6))
        ctk.CTkLabel(control, text="Ticker:", text_color=Theme.TEXT_MUTED).pack(side="left", padx=(12, 5), pady=10)
        self.bo_var = ctk.StringVar(value=getattr(self, "current_ticker", "") or "")
        e = ctk.CTkEntry(control, textvariable=self.bo_var, width=170,
                         font=ctk.CTkFont(size=13, weight="bold"))
        e.pack(side="left", padx=5, pady=10)
        e.bind("<Return>", lambda _e: self._fetch_business_orders())
        ctk.CTkButton(control, text="Fetch Orders", width=130, fg_color=Theme.GREEN,
                      text_color=Theme.ON_ACCENT, font=ctk.CTkFont(size=12, weight="bold"),
                      command=self._fetch_business_orders).pack(side="left", padx=8)
        ctk.CTkButton(control, text="Use Current Stock", width=130, fg_color=Theme.BLUE,
                      text_color=Theme.ON_ACCENT, font=ctk.CTkFont(size=12, weight="bold"),
                      command=self._business_orders_use_current).pack(side="left", padx=8)
        self.bo_status_var = ctk.StringVar(
            value="Enter a ticker (e.g. BEL.NS, LT.NS, 500034.BO, LMT, MSFT) and press Fetch Orders")
        ctk.CTkLabel(tab, textvariable=self.bo_status_var, text_color=Theme.YELLOW,
                     font=ctk.CTkFont(size=11)).pack(anchor="w", padx=14, pady=(0, 4))
        self.bo_results = ctk.CTkScrollableFrame(tab, fg_color="transparent")
        self.bo_results.pack(fill="both", expand=True, padx=8, pady=4)
    def _business_orders_autoload(self):
        """Clicking the Business Orders tab loads the analysed stock straight
        away (used to need 'Use Current Stock' as well)."""
        tkr = getattr(self, "current_ticker", "") or self.ticker_var.get().strip().upper()
        # once per stock, so a ticker typed here isn't replaced on every visit
        if tkr and tkr != getattr(self, "_bo_auto", None):
            self._bo_auto = tkr
            self.bo_var.set(tkr)
            self._fetch_business_orders()
    def _business_orders_use_current(self):
        tkr = getattr(self, "current_ticker", "") or self.ticker_var.get().strip().upper()
        if tkr:
            self.bo_var.set(tkr)
            self._fetch_business_orders()
        else:
            self.bo_status_var.set("No stock is currently analyzed - type a ticker instead.")
    def _fetch_business_orders(self):
        tkr = self.bo_var.get().strip().upper()
        if not tkr:
            self.bo_status_var.set("Enter a ticker first.")
            return
        db = getattr(self, "ticker_db", {}) or {}
        if "." not in tkr and tkr not in db:
            for cand in (f"{tkr}.NS", f"{tkr}.BO"):
                if cand in db:
                    tkr = cand
                    self.bo_var.set(tkr)
                    break
        for w in self.bo_results.winfo_children():
            w.destroy()
        self.bo_status_var.set(f"Fetching business orders / backlog for {tkr}...")
        threading.Thread(target=self._business_orders_thread, args=(tkr,), daemon=True).start()
    def _business_orders_thread(self, ticker):
        try:
            if ticker.endswith((".NS", ".BO")) and not getattr(self, "_isin_cross", None):
                try:
                    self._isin_cross = build_isin_cross_map(load_symbol_master_cache())
                except Exception:
                    self._isin_cross = {}
            out = fetch_business_orders(ticker, getattr(self, "_isin_cross", None) or {})
        except Exception:
            out = {}
        # market-cap fallback: the local ticker_db (BSE master mcap is crores)
        if out and not out.get("market_cap"):
            meta = (getattr(self, "ticker_db", {}) or {}).get(ticker, {}) or {}
            if meta.get("mcap") and ticker.endswith((".NS", ".BO")):
                out["market_cap"] = float(meta["mcap"]) * 1e7
            if not out.get("company") and meta.get("name"):
                out["company"] = meta["name"]
        self.after(0, lambda o=out, t=ticker: self._render_business_orders(t, o))
    def _render_business_orders(self, ticker, bo):
        for w in self.bo_results.winfo_children():
            w.destroy()
        if not bo:
            self.bo_status_var.set(f"No business-order data found for {ticker} (source unreachable or symbol unknown).")
            return
        india = bo.get("kind") == "IN"
        self.bo_status_var.set(f"{ticker} | {bo.get('source')}")
        # ---- comparison card: business order book vs market cap ------------
        card = ctk.CTkFrame(self.bo_results, fg_color=Theme.CARD, corner_radius=8)
        card.pack(fill="x", pady=6, padx=4)
        comp = ctk.CTkFrame(card, fg_color="transparent")
        comp.pack(fill="x", padx=12, pady=(10, 4))
        comp.grid_columnconfigure(0, weight=1)
        comp.grid_columnconfigure(1, weight=2)
        comp.grid_columnconfigure(2, weight=1)
        ctk.CTkLabel(comp, text="MARKET CAP", text_color=Theme.TEXT_MUTED,
                     font=ctk.CTkFont(size=10)).grid(row=0, column=0)
        ctk.CTkLabel(comp, text=_fmt_market_cap(bo.get("market_cap"), india),
                     text_color=Theme.BLUE, font=ctk.CTkFont(size=20, weight="bold")).grid(row=1, column=0, sticky="w")
        ctk.CTkLabel(comp, text=bo.get("company") or ticker, text_color=Theme.TEXT,
                     font=ctk.CTkFont(size=12), anchor="w").grid(row=0, column=1, sticky="w")
        if india:
            days = bo.get("days", 120)
            stated = bo.get("stated_sum_cr") or 0.0
            cnt = bo.get("count_with_amount") or 0
            tot = bo.get("announcements") or []
            ctk.CTkLabel(comp, text=f"ORDER WINS ANNOUNCED (last {days}d)", text_color=Theme.TEXT_MUTED,
                         font=ctk.CTkFont(size=10)).grid(row=0, column=2)
            vtxt = f"Rs{stated:,.0f} Cr*" if stated else "see list below"
            ctk.CTkLabel(comp, text=vtxt, text_color=Theme.GREEN,
                         font=ctk.CTkFont(size=20, weight="bold")).grid(row=1, column=2, sticky="w")
            note = (f"*sum of the {cnt} announcement{'s' if cnt != 1 else ''} (of {len(tot)}) "
                    "whose contract value is stated in the headline, in a stockscans.in summary "
                    "(marked '(SS)') or dug out of the filing PDF (marked '(PDF)').")
            note2 = ("India: the TOTAL order book is only ever stated in concall transcripts / "
                     "results presentations - dug out and shown below when found. The official "
                     "exchange filing stream lists every announced order win (Reg. 30); the * sum "
                     "is those with findable amounts, an incomplete-but-official floor.")
            ratio_note = ""
            mc = bo.get("market_cap")
            if mc and stated:
                pct = stated * 1e7 / mc * 100.0
                ratio_note = (f"Announced-stated sum is {pct:.2f}% of market cap "
                              f"(valid comparison only as 'new business flow', not backlog).")
            ctk.CTkLabel(card, text=note, text_color=Theme.TEXT_MUTED,
                         font=ctk.CTkFont(size=10), wraplength=980, justify="left").pack(anchor="w", padx=12)
            if ratio_note:
                ctk.CTkLabel(card, text=ratio_note, text_color=Theme.GREEN,
                             font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", padx=12)
            ctk.CTkLabel(card, text=note2, text_color=Theme.TEXT_MUTED,
                         font=ctk.CTkFont(size=10), wraplength=980, justify="left").pack(anchor="w", padx=12, pady=(0, 8))
            self._render_india_order_book_fig(bo.get("order_book_fig"),
                                              bo.get("market_cap"))
            self._render_india_order_announcements(ticker, bo.get("announcements") or [])
        else:
            rows = bo.get("backlog") or []
            if rows:
                latest = rows[0]
                ctk.CTkLabel(comp, text="REVENUE BACKLOG (RPO, latest filed)", text_color=Theme.TEXT_MUTED,
                             font=ctk.CTkFont(size=10)).grid(row=0, column=2)
                ctk.CTkLabel(comp, text=f"${latest['val']/1e9:,.1f}B", text_color=Theme.GREEN,
                             font=ctk.CTkFont(size=20, weight="bold")).grid(row=1, column=2, sticky="w")
                mc = bo.get("market_cap")
                line = f"as of {latest['end']} ({latest['form']}) - {bo.get('concept')}"
                if mc:
                    pct = latest["val"] / mc * 100.0
                    line += f"   |   BACKLOG vs MARKET CAP: {pct:.1f}%"
                ctk.CTkLabel(card, text=line, text_color=Theme.GREEN,
                             font=ctk.CTkFont(size=11, weight="bold")).pack(anchor="w", padx=12)
                ctk.CTkLabel(card,
                             text=("RPO = remaining performance obligation (ASC 606): contracted revenue "
                                   "not yet delivered - the SEC-filed version of 'order book'. Higher "
                                   "backlog vs market cap = more future business already signed per dollar of value."),
                             text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=10),
                             wraplength=980, justify="left").pack(anchor="w", padx=12, pady=(0, 8))
                self._render_us_backlog_table(rows)
            else:
                ctk.CTkLabel(comp, text="REVENUE BACKLOG", text_color=Theme.TEXT_MUTED,
                             font=ctk.CTkFont(size=10)).grid(row=0, column=2)
                ctk.CTkLabel(comp, text="not disclosed", text_color=Theme.TEXT_MUTED,
                             font=ctk.CTkFont(size=16, weight="bold")).grid(row=1, column=2, sticky="w")
                ctk.CTkLabel(card,
                             text=("This company does not disclose an RPO/backlog figure in its XBRL filings "
                                   "(common for banks, retailers, pure software with short contracts). Try a "
                                   "defense/aerospace/industrial name (LMT, NOC, RTX, PLTR) - they report big backlogs."),
                             text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=10),
                             wraplength=980, justify="left").pack(anchor="w", padx=12, pady=(0, 10))
            if not SEC_CONTACT["configured"]:
                ctk.CTkLabel(card, text=("Tip: add your name + email under Settings -> SEC EDGAR contact. SEC "
                                         "requires it and may throttle anonymous backlog lookups."),
                             text_color=Theme.YELLOW, font=ctk.CTkFont(size=10),
                             wraplength=980, justify="left").pack(anchor="w", padx=12, pady=(0, 8))
            # usaspending.gov is a US-only registry - Indian tickers never get it
            self._render_us_gov_awards(bo)
    def _render_us_gov_awards(self, bo):
        """Federal contract awards section for US names - the only structured
        public registry of new US 'order wins' (usaspending.gov)."""
        rows = bo.get("awards") or []
        days = bo.get("days", 180)
        total = bo.get("awards_total_usd") or 0.0
        n = bo.get("awards_count") or len(rows)
        ctk.CTkLabel(self.bo_results,
                     text=f"US federal contract awards (usaspending.gov, last {days}d)",
                     text_color=Theme.GREEN, font=ctk.CTkFont(size=12, weight="bold"),
                     anchor="w").pack(anchor="w", padx=10, pady=(14, 2))
        if not rows:
            ctk.CTkLabel(self.bo_results,
                         text=("No federal contract awards on record for this name in the window - normal for "
                               "consumer/commercial companies (the US has NO central registry of commercial "
                               "order wins; the SEC backlog above is the aggregate). Defense, aerospace and "
                               "gov-IT names (LMT, NOC, RTX, GD, PLTR, LDOS, BAH, CACI) show richly here."),
                         text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=11),
                         wraplength=980, justify="left").pack(anchor="w", padx=10, pady=4)
            return
        head = f"{n} award{'s' if n != 1 else ''} recorded, {_fmt_market_cap(total, False)} total obligations"
        mc = bo.get("market_cap")
        if mc and total:
            head += f"  |  awards in window = {total / mc * 100.0:.1f}% of market cap (new-business flow)"
        ctk.CTkLabel(self.bo_results, text=head, text_color=Theme.BLUE,
                     font=ctk.CTkFont(size=11, weight="bold"),
                     anchor="w").pack(anchor="w", padx=10)
        ctk.CTkLabel(self.bo_results,
                     text=("Official US-government award records (obligations on awards whose performance "
                           "began in the window; subsidiary recipients of the same group are included). "
                           "Commercial order wins have no public US registry."),
                     text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=10),
                     wraplength=980, justify="left").pack(anchor="w", padx=10, pady=(0, 4))
        tbl = ctk.CTkFrame(self.bo_results, fg_color=Theme.CARD, corner_radius=8)
        tbl.pack(fill="x", padx=4, pady=2)
        for j, htxt in enumerate(("Start", "Awarding agency", "Amount", "Description", "Record")):
            ctk.CTkLabel(tbl, text=htxt, text_color=Theme.BLUE,
                         font=ctk.CTkFont(size=11, weight="bold")).grid(row=0, column=j, padx=10, pady=5, sticky="w")
        for i, r in enumerate(rows[:30], 1):
            ctk.CTkLabel(tbl, text=r.get("date") or "-", text_color=Theme.TEXT_SOFT,
                         font=ctk.CTkFont(size=10)).grid(row=i, column=0, padx=10, pady=2, sticky="nw")
            ctk.CTkLabel(tbl, text=(r.get("agency") or "-")[:34], text_color=Theme.TEXT_SOFT,
                         font=ctk.CTkFont(size=10), anchor="w").grid(row=i, column=1, padx=10, pady=2, sticky="w")
            ctk.CTkLabel(tbl, text=_fmt_market_cap(r.get("amount_usd"), False), text_color=Theme.GREEN,
                         font=ctk.CTkFont(size=10, weight="bold")).grid(row=i, column=2, padx=10, pady=2, sticky="w")
            ctk.CTkLabel(tbl, text=(r.get("desc") or "-")[:90], text_color=Theme.TEXT,
                         font=ctk.CTkFont(size=10), wraplength=430, justify="left",
                         anchor="w").grid(row=i, column=3, padx=10, pady=2, sticky="w")
            if r.get("url"):
                ctk.CTkButton(tbl, text="Open", width=44, height=20, fg_color=Theme.CARD_ALT, text_color=Theme.TEXT,
                              font=ctk.CTkFont(size=10),
                              command=lambda u=r["url"]: webbrowser.open(u)).grid(
                    row=i, column=4, padx=6, pady=2)
            else:
                ctk.CTkLabel(tbl, text="-", text_color=Theme.TEXT_MUTED,
                             font=ctk.CTkFont(size=10)).grid(row=i, column=4, padx=6)
    def _render_us_backlog_table(self, rows):
        ctk.CTkLabel(self.bo_results, text="Backlog history (per 10-K / 10-Q, latest first)",
                     text_color=Theme.GREEN, font=ctk.CTkFont(size=12, weight="bold"),
                     anchor="w").pack(anchor="w", padx=10, pady=(12, 2))
        tbl = ctk.CTkFrame(self.bo_results, fg_color=Theme.CARD, corner_radius=8)
        tbl.pack(fill="x", padx=4, pady=2)
        for j, htxt in enumerate(("Period end", "Backlog (RPO)", "Filing", "Fiscal period", "vs latest")):
            ctk.CTkLabel(tbl, text=htxt, text_color=Theme.BLUE,
                         font=ctk.CTkFont(size=11, weight="bold")).grid(row=0, column=j, padx=14, pady=5, sticky="w")
        ref = rows[0]["val"]
        for i, r in enumerate(rows, 1):
            chg = ""
            if r["val"] != ref and ref:
                d = (r["val"] - ref) / ref * 100.0
                chg = f"{d:+.1f}%"
            for j, (val, col) in enumerate((
                    (r["end"], Theme.TEXT_SOFT), (f"${r['val']/1e9:,.1f}B", Theme.GREEN),
                    (r["form"], Theme.TEXT_MUTED), (r["fp"], Theme.TEXT_MUTED), (chg, Theme.YELLOW))):
                ctk.CTkLabel(tbl, text=val or "-", text_color=col,
                             font=ctk.CTkFont(size=11, weight="bold" if j == 1 else "normal")).grid(
                    row=i, column=j, padx=14, pady=2, sticky="w")
    def _render_india_order_book_fig(self, fig, market_cap):
        """Total-order-book card for India: the concall/presentation-disclosed
        outstanding order book + quarter inflow, vs market cap."""
        if not fig:
            ctk.CTkLabel(self.bo_results,
                         text=("Total order book: not found in this company's recent concall "
                               "transcripts / presentations (checked screener.in Concalls + latest "
                               "bseindia filings). EPC, defence, capital-goods and construction "
                               "companies disclose it; most IT/FMCG/banks don't."),
                         text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=11),   # Tk needs an int size (10.5 raised TclError)
                         wraplength=980, justify="left").pack(anchor="w", padx=10, pady=(10, 2))
            return
        card = ctk.CTkFrame(self.bo_results, fg_color=Theme.CARD, corner_radius=8)
        card.pack(fill="x", pady=(10, 2), padx=4)
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=12, pady=(8, 2))
        row.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(row, text="TOTAL ORDER BOOK (latest disclosed)", text_color=Theme.TEXT_MUTED,
                     font=ctk.CTkFont(size=10)).grid(row=0, column=0, sticky="w")
        ob_cr = fig.get("order_book_cr") or 0.0
        ctk.CTkLabel(row, text=f"Rs{ob_cr:,.0f} Cr", text_color=Theme.GREEN,
                     font=ctk.CTkFont(size=22, weight="bold")).grid(row=1, column=0, sticky="w")
        bits = []
        if fig.get("as_of"):
            bits.append(f"as on {fig['as_of']}")
        if fig.get("quarter"):
            bits.append(f"{fig['quarter']} concall period")
        if fig.get("inflow_cr"):
            bits.append(f"quarter order inflow Rs{fig['inflow_cr']:,.0f} Cr")
        src = fig.get("source") or "company filing"
        ctk.CTkLabel(row, text="  |  ".join(bits) if bits else " ",
                     text_color=Theme.TEXT_SOFT, font=ctk.CTkFont(size=11),
                     anchor="w", justify="left", wraplength=560).grid(
            row=1, column=1, sticky="w", padx=14)
        if fig.get("source_url"):
            ctk.CTkButton(row, text="Source PDF", width=90, height=24, fg_color=Theme.CARD_ALT, text_color=Theme.TEXT,
                          font=ctk.CTkFont(size=10),
                          command=lambda u=fig["source_url"]: webbrowser.open(u)).grid(
                row=1, column=2, padx=4)
        line = f"per: {src}"
        if market_cap and ob_cr:
            pct = ob_cr * 1e7 / market_cap * 100.0
            line = (f"ORDER BOOK vs MARKET CAP: {pct:.1f}%   |   per: {src}\n"
                    f"exact disclosure: \"{fig.get('phrase')}\"")
        ctk.CTkLabel(card, text=line, text_color=Theme.GREEN if market_cap else Theme.TEXT_MUTED,
                     font=ctk.CTkFont(size=11, weight="bold" if market_cap else "normal"),
                     wraplength=980, justify="left", anchor="w").pack(
            anchor="w", padx=12, pady=(0, 8))
    def _render_india_order_announcements(self, ticker, rows):
        n = len(rows)
        ctk.CTkLabel(self.bo_results,
                     text=f"Order / contract-win filings ({n} found - includes 'bags', 'won', 'awarded', 'LoA', 'work/purchase order'...)",
                     text_color=Theme.GREEN, font=ctk.CTkFont(size=12, weight="bold"),
                     wraplength=980, justify="left", anchor="w").pack(anchor="w", padx=10, pady=(12, 2))
        if not rows:
            ctk.CTkLabel(self.bo_results,
                         text="No order-win announcements in this window (or source unreachable). "
                              "Companies without contract flow (banks, pharma, IT) legitimately show none.",
                         text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=11),
                         wraplength=980, justify="left").pack(anchor="w", padx=10, pady=6)
            return
        tbl = ctk.CTkFrame(self.bo_results, fg_color=Theme.CARD, corner_radius=8)
        tbl.pack(fill="x", padx=4, pady=2)
        for j, htxt in enumerate(("Date", "Announcement", "Stated value", "Filing")):
            ctk.CTkLabel(tbl, text=htxt, text_color=Theme.BLUE,
                         font=ctk.CTkFont(size=11, weight="bold")).grid(row=0, column=j, padx=10, pady=5, sticky="w")
        for i, r in enumerate(rows[:30], 1):
            ctk.CTkLabel(tbl, text=r.get("date") or "-", text_color=Theme.TEXT_SOFT,
                         font=ctk.CTkFont(size=10)).grid(row=i, column=0, padx=10, pady=2, sticky="nw")
            ctk.CTkLabel(tbl, text=(r.get("headline") or "")[:120], text_color=Theme.TEXT,
                         font=ctk.CTkFont(size=10), wraplength=560, justify="left",
                         anchor="w").grid(row=i, column=1, padx=10, pady=2, sticky="w")
            amt = r.get("amount_txt") or "-"
            if r.get("amount_cr"):
                if r.get("amount_src") == "filing PDF":
                    amt += " (PDF)"
                elif r.get("amount_src") == "stockscans.in summary":
                    amt += " (SS)"
            c = Theme.GREEN if r.get("amount_cr") else Theme.TEXT_MUTED
            ctk.CTkLabel(tbl, text=amt, text_color=c,
                         font=ctk.CTkFont(size=10, weight="bold" if r.get("amount_cr") else "normal")
                         ).grid(row=i, column=2, padx=10, pady=2, sticky="w")
            if r.get("pdf"):
                ctk.CTkButton(tbl, text="PDF", width=44, height=20, fg_color=Theme.CARD_ALT, text_color=Theme.TEXT,
                              font=ctk.CTkFont(size=10),
                              command=lambda u=r["pdf"]: webbrowser.open(u)).grid(
                    row=i, column=3, padx=6, pady=2)
            else:
                ctk.CTkLabel(tbl, text="-", text_color=Theme.TEXT_MUTED,
                             font=ctk.CTkFont(size=10)).grid(row=i, column=3, padx=6)
