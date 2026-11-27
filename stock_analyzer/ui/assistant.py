"""AI Summary tab."""
from __future__ import annotations
import customtkinter as ctk
import threading
from stock_analyzer.ai import ai_summary
from stock_analyzer.theme import Theme
from stock_analyzer.ui.widgets import page_heading
from stock_analyzer.utils import _clean_price_frame, live_price_numbers

class AssistantMixin:
    """AI Summary tab: a plain-English brief of the analysed stock."""
    def update_ai_summary(self):
        tab = self._clear_tab("AI Summary")
        provider = self.settings.get("ai_provider", "local")
        if provider not in ("openai", "gemini") or not self.settings.get(f"{provider}_key"):
            provider = "built-in"   # a cloud AI without its key never runs
        hdr = page_heading(tab, "AI", f"AI Summary - {self.current_ticker}",
                           f"Score, price trend, valuation, risks and news in plain words - Engine: {provider.upper()}",
                           accent=Theme.PURPLE)
        ctk.CTkButton(hdr, text="Provider", width=100, height=30, fg_color=Theme.ACCENT, text_color=Theme.ON_ACCENT, command=self.open_settings_dialog).pack(side="right", padx=5)
        ctk.CTkButton(hdr, text="Regenerate", width=110, height=30, fg_color=Theme.BLUE, text_color=Theme.ON_ACCENT, command=self._regenerate_ai_summary).pack(side="right", padx=5)
        scroll = ctk.CTkScrollableFrame(tab)
        scroll.pack(fill="both", expand=True, padx=10, pady=5)
        data = self.current_data
        if data is None or len(data) == 0:
            ctk.CTkLabel(scroll, text="Analyze a ticker first.", text_color=Theme.TEXT_MUTED).pack(pady=60)
            return
        loading = ctk.CTkLabel(scroll, text="Writing the summary...", text_color=Theme.ACCENT, font=ctk.CTkFont(size=14))
        loading.pack(pady=40)
        def worker():
            if _clean_price_frame(data)["Close"].dropna().empty:
                self.after(0, lambda: loading.configure(text="No valid prices loaded for this ticker."))
                return
            try:
                scores = self._single_stock_scores()
                chg_pct = live_price_numbers(data, self.current_info).get("pct")
                res = ai_summary(self.current_ticker, self.current_info, data, self.current_news,
                                 scores, chg_pct, self.settings)
            except Exception as e:
                msg = f"Could not build the summary: {e}"   # 'e' is gone once the except block ends
                self.after(0, lambda: loading.configure(text=msg))
                return
            self.current_ai_summary = res
            self.after(0, lambda: self._render_ai_summary(scroll, loading, res))
        threading.Thread(target=worker, daemon=True).start()
    def _render_ai_summary(self, scroll, loading_label, res):
        # tab rebuilt meanwhile (new ticker / theme switch): drop the stale render
        try:
            if not scroll.winfo_exists():
                return
            loading_label.destroy()
        except Exception:
            return
        brief = res["brief"]
        tone_color = {"up": Theme.GREEN, "down": Theme.RED, "flat": Theme.TEXT_MUTED}
        tone_mark = {"up": "▲", "down": "▼", "flat": "•"}
        rating_col = self._rating_for(brief["overall"], ui=True)[1]
        top = ctk.CTkFrame(scroll, fg_color=Theme.CARD, corner_radius=10, border_width=1, border_color=rating_col)
        top.pack(fill="x", padx=5, pady=(5, 8))
        ctk.CTkLabel(top, text=f"{brief['overall']:.0f}", font=ctk.CTkFont(size=34, weight="bold"),
                     text_color=rating_col, width=90).pack(side="left", padx=(14, 4), pady=12)
        ctk.CTkLabel(top, text=brief["rating"], font=ctk.CTkFont(size=13, weight="bold"),
                     text_color=rating_col, width=90).pack(side="left", padx=4)
        ctk.CTkLabel(top, text=brief["headline"], font=ctk.CTkFont(size=13), text_color=Theme.TEXT,
                     wraplength=760, justify="left", anchor="w").pack(side="left", fill="x", expand=True, padx=12, pady=12)
        if res.get("ai_text"):
            card = ctk.CTkFrame(scroll, fg_color=Theme.CARD, corner_radius=10)
            card.pack(fill="x", padx=5, pady=4)
            ctk.CTkLabel(card, text=f"AI write-up ({res['engine'].upper()})", font=ctk.CTkFont(size=13, weight="bold"),
                         text_color=Theme.PURPLE).pack(anchor="w", padx=14, pady=(10, 2))
            ctk.CTkLabel(card, text=res["ai_text"], font=ctk.CTkFont(size=13), text_color=Theme.TEXT,
                         wraplength=1000, justify="left", anchor="w").pack(anchor="w", padx=14, pady=(0, 12))
        if res.get("ai_error"):
            ctk.CTkLabel(scroll, text=res["ai_error"] + " - showing the built-in summary only.",
                         text_color=Theme.RED, font=ctk.CTkFont(size=11), wraplength=1000,
                         justify="left").pack(anchor="w", padx=10, pady=4)
        for sec in brief["sections"]:
            card = ctk.CTkFrame(scroll, fg_color=Theme.CARD, corner_radius=10)
            card.pack(fill="x", padx=5, pady=4)
            ctk.CTkLabel(card, text=sec["title"], font=ctk.CTkFont(size=14, weight="bold"),
                         text_color=Theme.BLUE).pack(anchor="w", padx=14, pady=(10, 4))
            for it in sec["items"]:
                row = ctk.CTkFrame(card, fg_color="transparent")
                row.pack(fill="x", padx=14, pady=1)
                ctk.CTkLabel(row, text=tone_mark[it["tone"]], width=18, font=ctk.CTkFont(size=12, weight="bold"),
                             text_color=tone_color[it["tone"]]).pack(side="left", anchor="n")
                ctk.CTkLabel(row, text=it["text"], font=ctk.CTkFont(size=12), text_color=Theme.TEXT,
                             wraplength=980, justify="left", anchor="w").pack(side="left", fill="x", padx=(4, 0))
            ctk.CTkFrame(card, fg_color="transparent", height=8).pack()
        if res["engine"] == "local":
            ctk.CTkLabel(scroll, text="Tip: add an OpenAI or Gemini key (Provider button) for an extra written summary on top.",
                         text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=11), wraplength=900).pack(pady=8, padx=10, anchor="w")
    def _regenerate_ai_summary(self):
        self.toast("Regenerating AI summary...")
        self.update_ai_summary()
