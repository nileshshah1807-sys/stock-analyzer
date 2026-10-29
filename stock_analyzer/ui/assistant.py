"""AI Summary and Chat tabs."""
from __future__ import annotations
import customtkinter as ctk
from tkinter import messagebox
import re
import threading
import tkinter as tk
from stock_analyzer.ai import AISummarizer, llm_complete
from stock_analyzer.analysis.indicators import TechnicalIndicators
from stock_analyzer.analysis.scoring import FundamentalAnalysis, TechnicalScore
from stock_analyzer.theme import Theme
from stock_analyzer.ui.widgets import page_heading
from stock_analyzer.utils import _clean_price_frame, format_debt_equity, live_price_numbers

class AssistantMixin:
    """AI Summary and Chat tabs."""
    # ---- AI Summary ----
    def update_ai_summary(self):
        tab = self._clear_tab("AI Summary")
        provider = self.settings.get("ai_provider", "local")
        hdr = page_heading(tab, "AI", "AI News Summary",
                           f"Why is {self.current_ticker} moving? - Engine: {provider.upper()}", accent=Theme.PURPLE)
        ctk.CTkButton(hdr, text="Provider", width=100, height=30, fg_color=Theme.ACCENT, text_color=Theme.ON_ACCENT, command=self.open_settings_dialog).pack(side="right", padx=5)
        ctk.CTkButton(hdr, text="Regenerate", width=110, height=30, fg_color=Theme.BLUE, text_color=Theme.ON_ACCENT, command=self._regenerate_ai_summary).pack(side="right", padx=5)
        scroll = ctk.CTkScrollableFrame(tab)
        scroll.pack(fill="both", expand=True, padx=10, pady=5)
        if not self.current_news:
            ctk.CTkLabel(scroll, text="No news loaded yet. Analyze a ticker first.", text_color=Theme.TEXT_MUTED).pack(pady=60)
            return
        loading = ctk.CTkLabel(scroll, text="Analyzing news with AI...", text_color=Theme.ACCENT, font=ctk.CTkFont(size=14))
        loading.pack(pady=40)
        def worker():
            data = self.current_data
            if data is None or len(data) == 0:
                self.after(0, lambda: loading.configure(text="No price data loaded for this ticker."))
                return
            closes = _clean_price_frame(data)["Close"]
            if closes.empty:   # all-NaN frame: iloc[-1] would kill the thread mid-'Analyzing...'
                self.after(0, lambda: loading.configure(text="No valid prices loaded for this ticker."))
                return
            chg_pct = live_price_numbers(data, self.current_info).get("pct") or 0
            summary = AISummarizer.summarize(self.current_ticker, self.current_news, chg_pct, self.settings)
            self.current_ai_summary = summary
            self.after(0, lambda: self._render_ai_summary(scroll, loading, summary))
        threading.Thread(target=worker, daemon=True).start()
    def _render_ai_summary(self, scroll, loading_label, summary):
        # tab rebuilt meanwhile (new ticker / theme switch): drop the stale
        # render - destroy() on a dead label doesn't raise, so the old guard
        # never fired and the textbox creation hit a TclError instead
        try:
            if not scroll.winfo_exists():
                return
            loading_label.destroy()
        except Exception:
            return
        tb = ctk.CTkTextbox(scroll, wrap="word", font=ctk.CTkFont(family="Consolas", size=13), height=500)
        tb.pack(fill="both", expand=True, padx=5, pady=5)
        tb.insert("1.0", summary)
        tb.configure(state="disabled")
        ctk.CTkLabel(scroll, text="Tip: For higher-quality summaries, set up OpenAI or Gemini in Settings", text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=11), wraplength=900).pack(pady=8, padx=10, anchor="w")
    def _regenerate_ai_summary(self):
        self.toast("Regenerating AI summary...")
        self.update_ai_summary()
    # ---- Chat ----
    def update_chat_tab(self):
        tab = self._clear_tab("Chat")
        provider = self.settings.get("ai_provider", "local")
        page_heading(tab, "CHAT", "AI Chat", f"Ask anything about {self.current_ticker} - Engine: {provider.upper()}", accent=Theme.PURPLE)
        self.chat_display = ctk.CTkScrollableFrame(tab)
        self.chat_display.pack(fill="both", expand=True, padx=10, pady=(0, 8))
        suggestions = ctk.CTkFrame(tab, fg_color="transparent")
        suggestions.pack(fill="x", padx=10, pady=(0, 4))
        ctk.CTkLabel(suggestions, text="Quick:", text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=11)).pack(side="left", padx=(0, 6))
        for q in ["How strong is it?", "Why is it moving?", "What are the risks?", "Is it overvalued?"]:
            ctk.CTkButton(suggestions, text=q, height=26, fg_color=Theme.CARD_ALT, text_color=Theme.TEXT, hover_color=Theme.ACCENT, font=ctk.CTkFont(size=10), command=lambda qq=q: self._chat_send(qq)).pack(side="left", padx=3)
        input_row = ctk.CTkFrame(tab)
        input_row.pack(fill="x", padx=10, pady=10)
        self.chat_input_var = tk.StringVar()
        chat_entry = ctk.CTkEntry(input_row, textvariable=self.chat_input_var, font=ctk.CTkFont(size=13), placeholder_text=f"Ask about {self.current_ticker}...", height=40)
        chat_entry.pack(side="left", fill="x", expand=True, padx=(8, 6), pady=8)
        chat_entry.bind("<Return>", lambda e: self._chat_send())
        ctk.CTkButton(input_row, text="Send", width=80, height=40, fg_color=Theme.ACCENT, text_color=Theme.ON_ACCENT, command=self._chat_send).pack(side="right", padx=(0, 8), pady=8)
        ctk.CTkButton(input_row, text="Clear", width=60, height=40, fg_color=Theme.ACCENT, text_color=Theme.ON_ACCENT, command=self._chat_clear).pack(side="right", padx=(0, 4), pady=8)
        for role, text in self.chat_history:
            self._chat_render_message(role, text)
        if not self.chat_history:
            ctk.CTkLabel(self.chat_display, text=f"Hi! I am your AI analyst for {self.current_ticker}.\n\nAsk me anything!", text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=13), justify="center").pack(pady=40)
    def _chat_render_message(self, role, text):
        is_user = (role == "user")
        bubble_frame = ctk.CTkFrame(self.chat_display, fg_color="transparent")
        bubble_frame.pack(fill="x", padx=4, pady=4)
        bubble = ctk.CTkFrame(bubble_frame, fg_color=Theme.ACCENT if is_user else Theme.CARD, corner_radius=12, border_width=1, border_color=Theme.BORDER)
        if is_user:
            bubble.pack(side="right", padx=(80, 0))
        else:
            bubble.pack(side="left", padx=(0, 80))
        ctk.CTkLabel(bubble, text=("You" if is_user else "AI"), font=ctk.CTkFont(size=10, weight="bold"), text_color=Theme.ON_ACCENT if is_user else Theme.PURPLE).pack(anchor="w", padx=12, pady=(8, 0))
        ctk.CTkLabel(bubble, text=text, justify="left", anchor="w", wraplength=750, font=ctk.CTkFont(size=12), text_color=Theme.ON_ACCENT if is_user else Theme.TEXT).pack(padx=12, pady=(2, 10), anchor="w")
    def _chat_send(self, override_text=None):
        question = (override_text or self.chat_input_var.get()).strip()
        if not question:
            return
        if self.current_data is None:
            messagebox.showwarning("Warning", "Load a stock first (F5)!")
            return
        self.chat_input_var.set("")
        self.chat_history.append(("user", question))
        self._chat_render_message("user", question)
        typing = ctk.CTkLabel(self.chat_display, text="Thinking...", text_color=Theme.ACCENT, font=ctk.CTkFont(size=12, slant="italic"))
        typing.pack(anchor="w", padx=10, pady=4)
        def worker():
            try:
                # the Score tab's own numbers (sector rules, coverage, 1y window)
                # - the chat used to quote a second, different pair of scores
                try:
                    sc = self._single_stock_scores()
                    f_pct, t_pct, f_details = sc["f_used"], sc["t"][2], sc["f"][3]
                    r_details, beta_val = sc["r"][3], sc["beta"]
                except Exception:
                    f_pct, f_details = FundamentalAnalysis.get_score(self.current_info or {})[2:4]
                    t_pct = TechnicalScore.get_score(self.current_data)[2]
                    r_details, beta_val = [], (self.current_info or {}).get("beta")
                q = question.lower()
                # whole WORDS: 'up' also sat inside 'support' and 'group'
                words = set(re.findall(r"[a-z']+", q))
                # the chosen provider needs ITS OWN key - 'openai' + only a Gemini
                # key used to silently call Gemini (and the reverse sent None)
                prov = self.settings.get("ai_provider")
                use_llm = (prov == "openai" and self.settings.get("openai_key")) or \
                          (prov == "gemini" and self.settings.get("gemini_key"))
                if use_llm:
                    try:
                        # same context for both providers (Gemini used to get a
                        # one-line prompt without the news)
                        ctx = (f"Stock {self.current_ticker}. Fundamental score {f_pct:.0f}/100, "
                               f"Technical score {t_pct:.0f}/100. Recent headlines: "
                               + "; ".join(n.get("title", "") for n in (self.current_news or [])[:5]))
                        answer = llm_complete(
                            self.settings,
                            "You are a careful stock analyst. Answer in under 150 words, describe the "
                            "evidence neutrally and never give buy, sell or hold recommendations.",
                            ctx + "\n\nQuestion: " + question)
                    except Exception as e:
                        answer = f"LLM error: {e}"
                else:
                    if words & {"buy", "strong", "strength", "good", "invest", "score", "rating"}:
                        if f_pct >= 70 and t_pct >= 70:
                            mood = "Both scores are strong"
                        elif f_pct >= 50 or t_pct >= 50:
                            mood = "Mixed picture"
                        else:
                            mood = "Both scores are weak"
                        answer = (f"{mood} - Fundamental {f_pct:.0f}%, Technical {t_pct:.0f}%. See the Score "
                                  "tab for the full breakdown. This is a model score, not a recommendation.")
                    elif words & {"overvalued", "undervalued", "valuation", "valued", "cheap",
                                  "expensive", "pe", "p/e"} or "p/e" in q:
                        # 'Is it overvalued?' is a Quick button - it used to
                        # fall through to the generic 'Key stats' line
                        val = [(m, v, sig) for m, v, sig, _ in f_details
                               if m in ("P/E Ratio", "P/B Ratio", "PEG Ratio")]
                        if val:
                            answer = ("Valuation checks:\n"
                                      + "\n".join(f"* {m}: {v} - {sig}" for m, v, sig in val)
                                      + "\nJudged against this stock's sector rules (see the Score tab). "
                                        "A model reading, not a recommendation.")
                        else:
                            answer = ("No valuation ratios (P/E, P/B, PEG) are available for "
                                      f"{self.current_ticker} right now - the data source did not supply them.")
                    elif "sell" in words:
                        rsi = TechnicalIndicators.RSI(self.current_data).iloc[-1]
                        if rsi > 70:
                            answer = f"RSI shows OVERBOUGHT at {rsi:.1f} - short-term sell signal. Not financial advice."
                        elif rsi < 30:
                            answer = f"RSI shows OVERSOLD at {rsi:.1f} - selling here may be late. Not financial advice."
                        else:
                            answer = f"RSI is neutral at {rsi:.1f} - no urgent sell signal. Not financial advice."
                    elif words & {"why", "moving", "move", "moved", "up", "down", "news"}:
                        answer = "Recent news headlines:\n" + "\n".join(f"* {n.get('title', '')}" for n in (self.current_news or [])[:5])
                    elif words & {"risk", "risks", "risky", "safe", "safety", "volatile", "volatility"}:
                        info = self.current_info or {}
                        beta_txt = f"{float(beta_val):.2f}" if isinstance(beta_val, (int, float)) else "N/A"
                        lines = [f"Beta: {beta_txt} (1.0 = market risk, above 1 = more volatile)"]
                        lines += [f"{m}: {v} - {sig}" for m, v, sig, _ in r_details]
                        lines.append(f"Debt/Equity: {format_debt_equity(info.get('debtToEquity'))}")
                        answer = "\n".join("* " + ln for ln in lines) + "\nNot financial advice."
                    else:
                        answer = f"Key stats for {self.current_ticker}: Fundamental {f_pct:.0f}/100, Technical {t_pct:.0f}/100.\nFor a smarter answer, set up Gemini or OpenAI in Settings."
            except Exception as e:
                answer = f"Error: {e}"
            self.after(0, lambda: self._chat_receive(answer, typing))
        threading.Thread(target=worker, daemon=True).start()
    def _chat_receive(self, answer, typing_label):
        try:
            typing_label.destroy()
        except Exception:
            pass
        self.chat_history.append(("ai", answer))
        self._chat_render_message("ai", answer)
        try:
            self.chat_display._parent_canvas.yview_moveto(1.0)
        except Exception:
            pass
    def _chat_clear(self):
        self.chat_history = []
        self.update_chat_tab()
