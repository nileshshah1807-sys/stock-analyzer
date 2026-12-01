"""PDF report generation (single stock + Daily Top 20)."""
from __future__ import annotations
from datetime import datetime
import numpy as np
import os
import matplotlib.pyplot as plt
import textwrap
import threading
from stock_analyzer.ai import AISummarizer
from stock_analyzer.analysis.indicators import TechnicalIndicators
from stock_analyzer.analysis.scoring import FundamentalAnalysis
from stock_analyzer.config import (
    APP_NAME, APP_VERSION, APP_VERSION_NUM, RATING_NEUTRAL, RATING_POSITIVE, RATING_STRONG, SCORE_FORMULA)
from stock_analyzer.logsetup import log
from stock_analyzer.utils import (
    _fmt_market_cap, _fmt_money, _safe_num, currency_symbol, format_debt_equity, format_number,
    live_price_numbers)

def _pdf_brand_footer(fig, note=""):
    """Stamp the product brand on a PDF page. Every generated report page
    carries the app's name (per the owner's branding requirement)."""
    ax_b = fig.add_axes([0.0, 0.004, 1.0, 0.026]); ax_b.axis("off")
    ax_b.set_xlim(0, 1); ax_b.set_ylim(0, 1)
    ax_b.text(0.5, 0.5, APP_NAME + (f"  |  {note}" if note else ""),
              fontsize=7.5, color="#777777", ha="center", va="center",
              family="sans-serif")
    return ax_b

class ReportsMixin:
    """PDF / CSV report generation (runs in worker threads - GUI-free figures)."""
    # ---- Export ----
    def export_report(self):
        from tkinter import filedialog, messagebox   # here, not at the top: the web server has no Tk
        if self.current_data is None:
            messagebox.showwarning("Warning", "Analyze a stock first!")
            return
        fpath = filedialog.asksaveasfilename(defaultextension=".pdf",
                                             filetypes=[("PDF Report", "*.pdf"), ("CSV Data", "*.csv")],
                                             initialfile=f"{self.current_ticker}_report")
        if not fpath:
            return
        if fpath.endswith(".csv"):
            try:
                self.current_data.to_csv(fpath)
            except Exception as e:   # e.g. the file is open in Excel, which locks it
                log.warning(f"CSV export failed: {e}")
                messagebox.showerror("Error", f"Could not save the CSV:\n{e}\n\nIs the file open in another program?")
                return
            messagebox.showinfo("Success", f"Data exported to:\n{fpath}")
            return
        self.status_var.set("Generating PDF report...")
        def worker():
            try:
                self._generate_colorful_pdf(fpath)
                self.after(0, lambda: self.status_var.set(f"PDF saved: {os.path.basename(fpath)}"))
                self.after(0, lambda: messagebox.showinfo("Success", f"Colorful PDF report saved to:\n{fpath}"))
            except Exception as e:
                log.exception("PDF export failed")
                err = str(e)   # 'e' is unbound when the deferred lambda runs (PEP 3110)
                self.after(0, lambda err=err: messagebox.showerror("Error", f"Failed to generate PDF:\n{err}"))
                self.after(0, lambda: self.status_var.set("Export failed"))
        threading.Thread(target=worker, daemon=True).start()
    def _generate_colorful_pdf(self, fpath):
        """Generate a colorful, comprehensive PDF report."""
        from matplotlib.backends.backend_pdf import PdfPages
        from matplotlib.figure import Figure   # GUI-free: this runs in a worker thread
        import matplotlib.patches as mpatches
        info = self.current_info or {}
        data = self.current_data
        ticker = self.current_ticker
        company_name = info.get('longName', info.get('shortName', ticker))
        # Scores: the Score tab's numbers exactly - same inputs, same
        # 30/20/10/10/10/10/10 blend as the Daily Top 20
        sc = self._single_stock_scores()
        f_pct, f_details, f_cov = sc["f"][2], sc["f"][3], sc["f"][4]
        t_pct, t_details = sc["t"][2], sc["t"][3]
        m_pct, m_details = sc["m"][2], sc["m"][3]
        r_pct, r_details = sc["r"][2], sc["r"][3]
        b_pct = sc["b"][2]
        overall = sc["overall"]
        # Current price info: the live quote, exactly as the Overview shows it
        # (the cover used to print the last daily bar - a different price)
        quote = live_price_numbers(data, info)
        cp = quote["price"] if quote["price"] is not None else float(data["Close"].iloc[-1])
        change = quote["change"] or 0.0
        change_pct = quote["pct"] or 0.0
        sym = currency_symbol(ticker)
        # Rating via the app-wide scale (70 STRONG / 55 POSITIVE / 40 NEUTRAL)
        rating_text, rating_color = self._rating_for(overall)
        with PdfPages(fpath) as pdf:
            # ========== PAGE 1: COVER ==========
            fig = Figure(figsize=(8.5, 11))
            fig.patch.set_facecolor("#1a1a2e")
            ax_header = fig.add_axes([0.0, 0.85, 1.0, 0.15])
            ax_header.set_xlim(0, 1); ax_header.set_ylim(0, 1); ax_header.axis('off')
            ax_header.add_patch(mpatches.Rectangle((0, 0), 1, 1, facecolor="#00e5ff"))   # axis('off') never paints set_facecolor
            ax_header.text(0.5, 0.68, APP_NAME, fontsize=23, fontweight='bold', color='white', ha='center', va='center', family='sans-serif')
            ax_header.text(0.5, 0.22, f"v{APP_VERSION_NUM} - Professional Stock Analysis Report", fontsize=12, color='#1a1a2e', ha='center', va='center', family='sans-serif')
            ax_main = fig.add_axes([0.05, 0.35, 0.9, 0.48])
            ax_main.axis('off')
            ax_main.add_patch(mpatches.Rectangle((0, 0), 1, 1, facecolor="#16213e"))
            ax_main.text(0.5, 0.95, ticker, fontsize=48, fontweight='bold', color='#00e5ff', ha='center', va='top', family='sans-serif')
            ax_main.text(0.5, 0.85, company_name, fontsize=18, color='white', ha='center', va='top', family='sans-serif')
            ax_main.text(0.5, 0.68, rating_text, fontsize=36, fontweight='bold', color=rating_color, ha='center', va='center', family='sans-serif')
            ax_main.text(0.5, 0.52, f"Overall Score: {overall:.1f}%", fontsize=20, color='white', ha='center', va='center', family='sans-serif')
            change_color = '#00cc00' if change >= 0 else '#ff3333'
            ax_main.text(0.5, 0.35, f"{sym}{cp:.2f}", fontsize=28, fontweight='bold', color='white', ha='center', va='center', family='sans-serif')
            ax_main.text(0.5, 0.25, f"{change:+.2f} ({change_pct:+.2f}%)", fontsize=16, color=change_color, ha='center', va='center', family='sans-serif')
            ax_footer = fig.add_axes([0.0, 0.0, 1.0, 0.08])
            ax_footer.set_xlim(0, 1); ax_footer.set_ylim(0, 1); ax_footer.axis('off')
            ax_footer.add_patch(mpatches.Rectangle((0, 0), 1, 1, facecolor="#0f0f23"))
            ax_footer.text(0.5, 0.5, f"Generated on {datetime.now().strftime('%B %d, %Y at %H:%M')}  |  {APP_VERSION}",
                           fontsize=10, color='#888888', ha='center', va='center', family='sans-serif')
            pdf.savefig(fig, bbox_inches='tight', facecolor=fig.get_facecolor())
            plt.close(fig)
            # ========== PAGE 2: EXECUTIVE SUMMARY ==========
            fig2 = Figure(figsize=(8.5, 11)); fig2.patch.set_facecolor("white")
            ax_h2 = fig2.add_axes([0.0, 0.92, 1.0, 0.08]); ax_h2.axis('off')
            ax_h2.add_patch(mpatches.Rectangle((0, 0), 1, 1, facecolor="#1a1a2e"))   # axis('off') never paints set_facecolor - draw the band explicitly
            ax_h2.text(0.5, 0.5, f"EXECUTIVE SUMMARY - {ticker}", fontsize=20, fontweight='bold', color='white', ha='center', va='center', family='sans-serif')
            ax_c2 = fig2.add_axes([0.05, 0.15, 0.9, 0.75]); ax_c2.set_facecolor("white"); ax_c2.axis('off')
            y_pos = 0.98; line_height = 0.06
            ax_c2.text(0.0, y_pos, "COMPANY INFORMATION", fontsize=14, fontweight='bold', color='#00e5ff', family='sans-serif')
            y_pos -= line_height * 1.5
            company_info = [
                ("Sector", info.get('sector', 'N/A')),
                ("Industry", info.get('industry', 'N/A')),
                ("Country", info.get('country', 'N/A')),
                ("Market Cap", _fmt_market_cap(info.get('marketCap'), True) if sym == "Rs"
                 else format_number(info.get('marketCap'), sym)),
                ("52W High", _fmt_money(info.get('fiftyTwoWeekHigh'), sym)),
                ("52W Low", _fmt_money(info.get('fiftyTwoWeekLow'), sym)),
            ]
            for label, value in company_info:
                ax_c2.text(0.02, y_pos, f"* {label}:", fontsize=11, color='#333333', family='sans-serif')
                ax_c2.text(0.35, y_pos, str(value), fontsize=11, color='#1a1a2e', fontweight='bold', family='sans-serif')
                y_pos -= line_height
            y_pos -= line_height * 0.5
            ax_c2.text(0.0, y_pos, "KEY METRICS", fontsize=14, fontweight='bold', color='#00e5ff', family='sans-serif')
            y_pos -= line_height * 1.5
            # _safe_num guard: a non-numeric value (yfinance sometimes sends
            # trailingPE='Infinity') hit ':.2f' on a str and aborted the export
            def _num_txt(key, fmt, scale=1.0, suffix=""):
                v = _safe_num(info.get(key))
                return f"{v * scale:{fmt}}{suffix}" if v is not None else "N/A"
            metrics = [
                ("P/E Ratio", _num_txt('trailingPE', ".2f")),
                ("Forward P/E", _num_txt('forwardPE', ".2f")),
                ("P/B Ratio", _num_txt('priceToBook', ".2f")),
                ("ROE", _num_txt('returnOnEquity', ".1f", 100.0, "%")),
                ("Debt/Equity", format_debt_equity(info.get('debtToEquity'))),
                ("Beta", _num_txt('beta', ".2f")),
            ]
            for i, (label, value) in enumerate(metrics):
                col = i % 2; row = i // 2
                box_x = col * 0.48; box_y = y_pos - row * line_height * 2
                rect = mpatches.FancyBboxPatch((box_x, box_y - line_height * 1.5), 0.45, line_height * 1.8,
                                               boxstyle="round,pad=0.02", facecolor='#e8f4f8', edgecolor='#00e5ff', linewidth=1.5)
                ax_c2.add_patch(rect)
                ax_c2.text(box_x + 0.225, box_y - line_height * 0.5, label, fontsize=9, color='#666666', ha='center', family='sans-serif')
                ax_c2.text(box_x + 0.225, box_y - line_height * 1.2, value, fontsize=12, fontweight='bold', color='#1a1a2e', ha='center', family='sans-serif')
            fresh = self._freshness_text()[0] if hasattr(self, "_freshness_text") else ""
            if fresh:
                fig2.text(0.05, 0.045, "Data: " + fresh, fontsize=7.5, color='#555555',
                          family='sans-serif', wrap=True)
            _pdf_brand_footer(fig2, "Executive Summary")
            pdf.savefig(fig2, bbox_inches='tight', facecolor='white'); plt.close(fig2)
            # ========== PAGE 3: SCORES ==========
            fig3 = Figure(figsize=(8.5, 11)); fig3.patch.set_facecolor("white")
            ax_h3 = fig3.add_axes([0.0, 0.92, 1.0, 0.08]); ax_h3.axis('off')
            ax_h3.add_patch(mpatches.Rectangle((0, 0), 1, 1, facecolor="#1a1a2e"))
            ax_h3.text(0.5, 0.5, f"ANALYSIS SCORES - {ticker}", fontsize=20, fontweight='bold', color='white', ha='center', va='center', family='sans-serif')
            ax_c3 = fig3.add_axes([0.05, 0.12, 0.9, 0.78]); ax_c3.set_facecolor("white"); ax_c3.axis('off')
            ax_c3.set_xlim(0, 1); ax_c3.set_ylim(0, 1)
            def _band_color(p):
                return '#00cc00' if p >= RATING_STRONG else '#ffcc00' if p >= RATING_NEUTRAL else '#ff3333'
            by = 0.87
            fam_name = FundamentalAnalysis.FAMILY_NAMES.get(sc["family"], "General")
            beta_row = ([("Beta", f"{sc['beta']:.2f}",
                          f"{sc['beta_src']}" + (f", vs {sc['bench_name']}" if sc["bench_name"] and
                                                 sc["beta_src"] != "data provider" else ""), 0)]
                        if sc["beta"] is not None else [("Beta", "n/a", "unavailable", 0)])
            blocks = [(f"FUNDAMENTAL SCORE ({fam_name} rules, x data coverage)", f_pct * f_cov, f_details[:2], '#00cc00'),
                      ("TECHNICAL SCORE (trend confirmation)", t_pct, t_details[:2], '#00e5ff'),
                      ("MOMENTUM SCORE", m_pct, m_details[:2], '#ff6600'),
                      ("RISK SCORE  (higher = safer)", r_pct, r_details[:2], '#ff2d95'),
                      ("BETA SCORE  (higher beta = higher)", b_pct, beta_row, '#8a2be2')]
            # News / Ownership: shown when scored (no data = weight shared out)
            if sc.get("n"):
                blocks.append(("NEWS SCORE  (positive - negative headlines)", sc["n"][0], sc["n"][1][-1:], '#0077cc'))
            if sc.get("o"):
                blocks.append(("OWNERSHIP SCORE", sc["o"][0], sc["o"][1][-1:], '#996600'))
            # 6-7 blocks must still fit the page: thinner bars, one detail line each, tighter gaps
            tight = len(blocks) > 5
            bh, gap = (0.036, 0.05) if tight else (0.05, 0.066)
            if tight:
                blocks = [(t, p, d[:1], a) for t, p, d, a in blocks]
            for title, pct, det_rows, accent in blocks:
                ax_c3.text(0.0, by + bh + 0.018, title, fontsize=12, fontweight='bold', color=accent, family='sans-serif')
                ax_c3.add_patch(mpatches.FancyBboxPatch((0.0, by), 0.62, bh, boxstyle="round,pad=0.01", facecolor='#eeeeee', edgecolor='#cccccc', linewidth=1))
                col = _band_color(pct)
                ax_c3.add_patch(mpatches.FancyBboxPatch((0.0, by), max(min(pct, 100), 0) / 100 * 0.62, bh, boxstyle="round,pad=0.01", facecolor=col, edgecolor='none'))
                ax_c3.text(0.635, by + bh / 2, f"{pct:.0f}%", fontsize=12, fontweight='bold', color=col, va='center', family='sans-serif')
                dy = by - 0.03
                for metric, value, sig, pts in det_rows:
                    ax_c3.text(0.04, dy, f"* {metric}: {value} ({sig})", fontsize=9, color='#333333', family='sans-serif')
                    dy -= 0.032
                by = by - bh - gap - len(det_rows) * 0.032
            # Overall badge in the right column (no vertical budget cost)
            ax_c3.text(0.83, 0.80, "OVERALL RATING", fontsize=15, fontweight='bold', color='#1a1a2e', ha='center', family='sans-serif')
            ax_c3.add_patch(mpatches.FancyBboxPatch((0.69, 0.585), 0.28, 0.15, boxstyle="round,pad=0.02", facecolor=rating_color, edgecolor='none'))
            ax_c3.text(0.83, 0.66, f"{overall:.0f}% - {rating_text}", fontsize=16, fontweight='bold', color='white', ha='center', va='center', family='sans-serif')
            ax_c3.text(0.83, 0.52, "0.30 x Fund (coverage-adj)\n+ 0.20 x Tech + 0.10 x News\n+ 0.10 x Mom + 0.10 x Risk\n+ 0.10 x Beta + 0.10 x Own\n(same as the Daily Top 20)", fontsize=9, color='#666666', ha='center', va='top', family='sans-serif')
            ax_c3.text(0.83, 0.37, f"data coverage: {f_cov * 100:.0f}%", fontsize=9, color='#888888', ha='center', family='sans-serif')
            ax_c3.text(0.83, 0.33, f"1y window, {sc['bars']} daily bars", fontsize=9, color='#888888', ha='center', family='sans-serif')
            _pdf_brand_footer(fig3, "Analysis Scores")
            pdf.savefig(fig3, bbox_inches='tight', facecolor='white'); plt.close(fig3)
            # ========== PAGE 4: PRICE CHART ==========
            fig4 = Figure(figsize=(8.5, 11)); fig4.patch.set_facecolor('#1a1a2e')
            ax_h4 = fig4.add_axes([0.0, 0.92, 1.0, 0.08]); ax_h4.axis('off')
            ax_h4.add_patch(mpatches.Rectangle((0, 0), 1, 1, facecolor="#00e5ff"))
            ax_h4.text(0.5, 0.5, f"PRICE CHART - {ticker}", fontsize=20, fontweight='bold', color='white', ha='center', va='center', family='sans-serif')
            ax_c4 = fig4.add_axes([0.08, 0.12, 0.84, 0.78]); ax_c4.set_facecolor('#16213e')
            ax_c4.plot(data.index, data['Close'], color='#00e5ff', linewidth=1.5, label='Close Price')
            if len(data) >= 20:
                ax_c4.plot(data.index, TechnicalIndicators.SMA(data, 20), color='#ffcc00', linewidth=1, alpha=0.7, label='SMA 20')
            if len(data) >= 50:
                ax_c4.plot(data.index, TechnicalIndicators.SMA(data, 50), color='#ff6600', linewidth=1, alpha=0.7, label='SMA 50')
            ax_c4.set_xlabel('Date', color='white', fontsize=10); ax_c4.set_ylabel('Price', color='white', fontsize=10)
            ax_c4.set_title(f'{ticker} - {self.period_var.get().upper()} Price History', color='white', fontsize=12, fontweight='bold')
            ax_c4.tick_params(colors='white', labelsize=8)
            ax_c4.spines['top'].set_visible(False); ax_c4.spines['right'].set_visible(False)
            ax_c4.spines['bottom'].set_color('#666666'); ax_c4.spines['left'].set_color('#666666')
            ax_c4.grid(True, alpha=0.2, color='gray')
            ax_c4.legend(loc='upper left', facecolor='#16213e', edgecolor='#00e5ff', labelcolor='white', fontsize=9)
            fig4.autofmt_xdate()
            _pdf_brand_footer(fig4, "Price Chart")
            pdf.savefig(fig4, bbox_inches='tight', facecolor=fig4.get_facecolor()); plt.close(fig4)
            # ========== PAGE 5: NEWS & AI SUMMARY ==========
            fig5 = Figure(figsize=(8.5, 11)); fig5.patch.set_facecolor("white")
            ax_h5 = fig5.add_axes([0.0, 0.92, 1.0, 0.08]); ax_h5.axis('off')
            ax_h5.add_patch(mpatches.Rectangle((0, 0), 1, 1, facecolor="#1a1a2e"))
            ax_h5.text(0.5, 0.5, f"NEWS & AI SUMMARY - {ticker}", fontsize=20, fontweight='bold', color='white', ha='center', va='center', family='sans-serif')
            ax_c5 = fig5.add_axes([0.05, 0.10, 0.9, 0.80]); ax_c5.set_facecolor("white"); ax_c5.axis('off')
            y = 0.98; line_h = 0.045
            ax_c5.text(0.0, y, "AI NEWS SUMMARY", fontsize=14, fontweight='bold', color='#ff2d95', family='sans-serif')
            y -= line_h * 1.5
            if self.current_news:
                summary = AISummarizer.summarize(ticker, self.current_news, change_pct, self.settings)
                # wrap to the page: a cloud-AI answer is one long paragraph, and
                # with bbox_inches='tight' an unwrapped line stretched the page
                # itself to several times its width
                lines = []
                for line in summary.split('\n'):
                    if line.strip():
                        lines += textwrap.wrap(line, width=92) or [line]
                if len(lines) > 14:
                    lines = lines[:13] + ["..."]
                for line in lines:
                    ax_c5.text(0.02, y, line, fontsize=9, color='#333333', family='monospace')
                    y -= line_h * 0.85
            else:
                ax_c5.text(0.02, y, "No news data available.", fontsize=10, color='#888888', family='sans-serif', style='italic')
                y -= line_h
            y -= line_h
            ax_c5.text(0.0, y, "RECENT NEWS HEADLINES", fontsize=14, fontweight='bold', color='#00e5ff', family='sans-serif')
            y -= line_h * 1.5
            if self.current_news:
                for i, news in enumerate(self.current_news[:10]):
                    if y < 0.06:        # page full - never draw below the content area
                        break
                    title = news.get('title', 'No title')
                    publisher = news.get('publisher', 'Unknown')
                    if len(title) > 80:
                        title = title[:77] + '...'
                    ax_c5.text(0.02, y, f"{i+1}. {title}", fontsize=9, color='#1a1a2e', family='sans-serif')
                    y -= line_h * 0.8
                    ax_c5.text(0.04, y, f"   Source: {publisher}", fontsize=8, color='#888888', family='sans-serif', style='italic')
                    y -= line_h * 1.2
            else:
                ax_c5.text(0.02, y, "No news available.", fontsize=10, color='#888888', family='sans-serif', style='italic')
            _pdf_brand_footer(fig5, "News & AI Summary")
            pdf.savefig(fig5, bbox_inches='tight', facecolor='white'); plt.close(fig5)
            # ========== PAGE 6: DISCLAIMER ==========
            fig6 = Figure(figsize=(8.5, 11)); fig6.patch.set_facecolor('#f5f5f5')
            ax_c6 = fig6.add_axes([0.1, 0.3, 0.8, 0.4]); ax_c6.set_facecolor('#ffffff'); ax_c6.axis('off')
            ax_c6.text(0.5, 1.02, "IMPORTANT DISCLAIMER", fontsize=16, fontweight='bold', color='#ff3333', ha='center', family='sans-serif')
            disclaimer = (
                "This report is provided for informational purposes only and should NOT be\n"
                "construed as financial advice. The analysis and predictions contained\n"
                "herein are based on historical data and technical indicators which do\n"
                "not guarantee future results.\n\n"
                "Stock prices are subject to market risks and can be volatile. Past\n"
                "performance is not indicative of future returns.\n\n"
                "Ratings (STRONG / POSITIVE / NEUTRAL / WEAK) summarise a model score.\n"
                "They are NOT a recommendation to buy, sell or hold any security.\n\n"
                "Always conduct your own research and consult with a qualified financial\n"
                "advisor before making any investment decisions.\n\n"
                f"{APP_NAME} (v{APP_VERSION_NUM}) is a technical analysis\n"
                "tool and should be used responsibly. The developer assumes no liability\n"
                "for any investment losses incurred through the use of this application."
            )
            ax_c6.text(0.5, 0.45, disclaimer, fontsize=10, color='#333333', ha='center', va='center', family='sans-serif', linespacing=1.5)
            _pdf_brand_footer(fig6, "Disclaimer")
            pdf.savefig(fig6, bbox_inches='tight', facecolor='#f5f5f5'); plt.close(fig6)
    def _generate_top20_pdf(self, fpath, market_label="ALL"):
        """Generate a colorful multi-page Top 20 scores PDF report."""
        from matplotlib.backends.backend_pdf import PdfPages
        from matplotlib.figure import Figure   # GUI-free: this runs in a worker thread
        import matplotlib.patches as mpatches
        stocks = self.scored_stocks
        n = len(stocks)
        avg_combined = sum(s['combined'] for s in stocks) / n if n else 0
        avg_fund = sum(s['fundamental'] for s in stocks) / n if n else 0
        avg_tech = sum(s['technical'] for s in stocks) / n if n else 0
        buy_count = sum(1 for s in stocks if s['combined'] >= RATING_POSITIVE)
        top_rating, top_color = self._rating_for(stocks[0]['combined']) if stocks else ("N/A", '#888888')
        now_str = datetime.now().strftime('%B %d, %Y at %H:%M')
        with PdfPages(fpath) as pdf:
            # ===================== PAGE 1: COVER =====================
            fig = Figure(figsize=(8.5, 11))
            fig.patch.set_facecolor("#1a1a2e")
            # Top banner
            ax_h = fig.add_axes([0.0, 0.86, 1.0, 0.14]); ax_h.axis('off')
            ax_h.set_xlim(0, 1); ax_h.set_ylim(0, 1)
            ax_h.add_patch(mpatches.Rectangle((0, 0), 1, 1, facecolor="#00e5ff"))
            ax_h.text(0.5, 0.62, APP_NAME, fontsize=22, fontweight='bold',
                      color='white', ha='center', va='center', family='sans-serif')
            ax_h.text(0.5, 0.20, "DAILY TOP 20 STOCK SCORES", fontsize=15, fontweight='bold',
                      color='#0f1e2e', ha='center', va='center', family='sans-serif')
            # Main panel
            ax_m = fig.add_axes([0.05, 0.30, 0.9, 0.52]); ax_m.axis('off')
            ax_m.set_xlim(0, 1); ax_m.set_ylim(0, 1)
            ax_m.add_patch(mpatches.FancyBboxPatch((0, 0), 1, 1, boxstyle="round,pad=0.02",
                                                   facecolor="#16213e", edgecolor="#00e5ff", linewidth=2))
            ax_m.text(0.5, 0.90, f"{stocks[0]['ticker']}  ranks #1 today", fontsize=20,
                      fontweight='bold', color='#00e5ff', ha='center', va='center', family='sans-serif')
            ax_m.text(0.5, 0.78, stocks[0].get('company', '')[:48], fontsize=12, color='white',
                      ha='center', va='center', family='sans-serif')
            # Rating badge
            ax_m.add_patch(mpatches.FancyBboxPatch((0.30, 0.55), 0.40, 0.14,
                                                   boxstyle="round,pad=0.02", facecolor=top_color, edgecolor='none'))
            ax_m.text(0.50, 0.62, top_rating, fontsize=22, fontweight='bold', color='white',
                      ha='center', va='center', family='sans-serif')
            # Headline metrics row
            ax_m.text(0.25, 0.38, f"{avg_combined:.1f}%", fontsize=26, fontweight='bold',
                      color='#39ff14', ha='center', family='sans-serif')
            ax_m.text(0.25, 0.28, "AVG SCORE", fontsize=9, color='#aaaaaa', ha='center', family='sans-serif')
            ax_m.text(0.50, 0.38, f"{buy_count}", fontsize=26, fontweight='bold',
                      color='#00cc00', ha='center', family='sans-serif')
            ax_m.text(0.50, 0.28, "POSITIVE OR BETTER", fontsize=9, color='#aaaaaa', ha='center', family='sans-serif')
            ax_m.text(0.75, 0.38, f"{getattr(self, '_top20_total_scored', n)}", fontsize=26, fontweight='bold',
                      color='#00e5ff', ha='center', family='sans-serif')
            ax_m.text(0.75, 0.28, "SCANNED", fontsize=9, color='#aaaaaa', ha='center', family='sans-serif')
            ax_m.text(0.5, 0.12, textwrap.fill(f"Market: {market_label}  |  Overall = " + SCORE_FORMULA, 90),
                      fontsize=9, color='#888888', ha='center', family='sans-serif')
            # Footer
            ax_f = fig.add_axes([0.0, 0.0, 1.0, 0.07]); ax_f.axis('off')
            ax_f.set_xlim(0, 1); ax_f.set_ylim(0, 1)
            ax_f.add_patch(mpatches.Rectangle((0, 0), 1, 1, facecolor="#0f0f23"))
            ax_f.text(0.5, 0.5, f"Generated {now_str}  |  {APP_VERSION}  |  Not investment advice",
                      fontsize=9, color='#888888', ha='center', va='center', family='sans-serif')
            pdf.savefig(fig, bbox_inches='tight', facecolor=fig.get_facecolor()); plt.close(fig)
            # ===================== PAGE 2+: RANKED TABLE (landscape, print-friendly) =====================
            # Column widths in inches, normalised to the page so nothing overlaps.
            # align: l = left, c = centre, r = right
            cols = [("#", "", 0.35, "c"), ("Ticker", "", 1.50, "l"), ("Company", "", 1.90, "l"),
                    ("Mkt", "", 0.50, "c"), ("Price", "", 0.95, "r"),
                    ("Fund.", "out of 30", 0.58, "c"), ("Tech.", "out of 20", 0.58, "c"),
                    ("Mom.", "out of 10", 0.58, "c"), ("Risk", "out of 10", 0.58, "c"),
                    ("Beta", "out of 10", 0.58, "c"), ("News", "out of 10", 0.58, "c"),
                    ("Own.", "out of 10", 0.58, "c"), ("Overall", "out of 100", 0.72, "c"),
                    ("Rating", "", 0.95, "c")]
            tot_in = sum(c[2] for c in cols)
            widths = [c[2] / tot_in for c in cols]
            xs = [sum(widths[:i]) for i in range(len(cols))]
            usable_in = 11 * 0.94

            def _fit(text, col, size, bold=False):
                # shortcut: average-glyph width estimate, not exact text metrics
                room = int(widths[col] * usable_in * 72 / (size * (0.66 if bold else 0.56))) - 1
                text = str(text)
                if len(text) > room:
                    text = text[:max(1, room - 1)].rstrip() + "…"
                return text.replace("$", r"\$")   # "$" would switch matplotlib to maths mode

            def _cell(ax, col, cy, text, size=9, color='#1b1b1b', bold=False, fit=True):
                align = cols[col][3]
                pad = 0.006
                x = (xs[col] + pad if align == "l" else xs[col] + widths[col] - pad if align == "r"
                     else xs[col] + widths[col] / 2)
                ax.text(x, cy, _fit(text, col, size, bold) if fit else str(text), fontsize=size, color=color, va='center',
                        ha={"l": "left", "r": "right", "c": "center"}[align],
                        fontweight='bold' if bold else 'normal', family='sans-serif')

            def _band(v):
                if v is None:
                    return '#9e9e9e'
                return '#13823a' if v >= 60 else '#b36b00' if v >= 40 else '#c62828'

            medals = {1: '#b8860b', 2: '#607080', 3: '#a0522d'}
            per_page = 20
            pages = [stocks[i:i + per_page] for i in range(0, max(n, 1), per_page)]
            for pg, chunk in enumerate(pages):
                fig2 = Figure(figsize=(11, 8.5)); fig2.patch.set_facecolor('white')
                ax2 = fig2.add_axes([0.03, 0.05, 0.94, 0.91]); ax2.axis('off')
                ax2.set_xlim(0, 1); ax2.set_ylim(0, 1)
                ax2.text(0.0, 0.975, "TOP 20 RANKED STOCKS" + (f"  (page {pg + 1})" if len(pages) > 1 else ""),
                         fontsize=18, fontweight='bold', color='#1a1a2e', va='center', family='sans-serif')
                ax2.text(1.0, 0.975, f"{market_label} market  |  {now_str}", fontsize=9, color='#555555',
                         ha='right', va='center', family='sans-serif')
                ax2.text(0.0, 0.935, "Overall = " + SCORE_FORMULA, fontsize=8.5, color='#333333',
                         va='center', family='sans-serif')
                _sub = "STRONG / POSITIVE rows only  -  duplicate listings merged, most liquid kept"
                if getattr(self, "_top20_fund_off", False):
                    _sub += "  |  FUNDAMENTALS OFFLINE THIS RUN - ranked on the other parts only"
                ax2.text(0.0, 0.908, _sub, fontsize=8.5, color='#555555', va='center', family='sans-serif')
                # header band: name on top, scale ("out of 30") underneath
                hdr_top, hdr_h, row_h = 0.885, 0.06, 0.035
                hdr_y = hdr_top - hdr_h
                ax2.add_patch(mpatches.Rectangle((0, hdr_y), 1, hdr_h, facecolor='#1a1a2e', edgecolor='none'))
                for i, (name, unit, _, _) in enumerate(cols):
                    _cell(ax2, i, hdr_y + hdr_h * (0.64 if unit else 0.5), name, 9.5, 'white', True, False)
                    if unit:
                        _cell(ax2, i, hdr_y + hdr_h * 0.26, unit, 7, '#b8c7d9', fit=False)
                for j, stock in enumerate(chunk):
                    rank = pg * per_page + j + 1
                    y = hdr_y - (j + 1) * row_h
                    bg = '#e9f6ec' if rank <= 3 else '#f3f6fa' if j % 2 else 'white'
                    ax2.add_patch(mpatches.Rectangle((0, y), 1, row_h, facecolor=bg, edgecolor='none'))
                    ax2.plot([0, 1], [y, y], color='#d5dce4', linewidth=0.6)
                    cy = y + row_h / 2
                    combined = stock['combined']
                    rating, rcol = self._rating_for(combined)
                    fund = stock.get('fundamental_adj', stock['fundamental'])
                    tech = stock['technical']
                    mom = stock.get('momentum', 0) or 0
                    risk = stock.get('risk', 0) or 0
                    beta_pct = stock.get('beta_pct', 0) or 0
                    # weighted points under the 30/20/10/10/10/10/10 blend; a part with
                    # no data shares its weight out, so the points still add up to Overall
                    nw, ow = stock.get('news'), stock.get('ownership')
                    scale = 1 / (0.80 + (0.10 if nw is not None else 0) + (0.10 if ow is not None else 0))
                    _cell(ax2, 0, cy, rank, 10, medals.get(rank, '#555555'), True)
                    _cell(ax2, 1, cy, stock['ticker'], 9.5, '#0b5ea8', True)
                    _cell(ax2, 2, cy, stock.get('company', ''), 8.5, '#333333')
                    _cell(ax2, 3, cy, stock['market'], 8.5,
                          '#13823a' if stock['market'] == "US" else '#d35400', True)
                    _cell(ax2, 4, cy, stock['price'], 9)
                    for col, raw, w in ((5, fund, 0.30), (6, tech, 0.20), (7, mom, 0.10), (8, risk, 0.10),
                                        (9, beta_pct, 0.10), (10, nw, 0.10), (11, ow, 0.10)):
                        _cell(ax2, col, cy, "-" if raw is None else f"{raw * w * scale:.1f}", 9.5, _band(raw), True)
                    _cell(ax2, 12, cy, f"{combined:.1f}", 10.5, _band(combined), True)
                    # rating pill, full column width minus a margin so the word always fits
                    ax2.add_patch(mpatches.FancyBboxPatch((xs[13] + 0.008, y + 0.0055), widths[13] - 0.016,
                                                          row_h - 0.011, boxstyle="round,pad=0.002",
                                                          facecolor=rcol, edgecolor='none'))
                    ax2.text(xs[13] + widths[13] / 2, cy, rating, fontsize=8.5, fontweight='bold',
                             color='#0a0a0a', ha='center', va='center', family='sans-serif')
                # thin column dividers so values never run into each other
                rows_bottom = hdr_y - len(chunk) * row_h
                for x in xs[1:]:
                    ax2.plot([x, x], [rows_bottom, hdr_y], color='#d5dce4', linewidth=0.6)
                ax2.plot([0, 1], [rows_bottom, rows_bottom], color='#9aa6b2', linewidth=0.8)
                notes = [
                    "Score columns show weighted points earned; '-' = no data, its weight is shared over the other parts. Overall = total points out of 100.",
                    "Fundamental points = raw score x data coverage x 0.30 (loss-makers are penalized). Higher Risk points = safer stock.",
                    r"Excluded before scoring: penny stocks (< Rs10 / \$5) and illiquid counters (< Rs50 lakh / \$100k average daily value).",
                    "Colours: green = strong (60+), amber = middling (40-60), red = weak (< 40). Informational only, not investment advice.",
                ]
                for k, line in enumerate(notes):
                    ax2.text(0.0, 0.085 - k * 0.024, line, fontsize=8, color='#555555', family='sans-serif')
                _pdf_brand_footer(fig2, "Daily Top 20 - Ranked Stocks")
                pdf.savefig(fig2, facecolor='white'); plt.close(fig2)
            # ===================== PAGE 3: SCORE BARS + DISTRIBUTION =====================
            fig3 = Figure(figsize=(8.5, 11)); fig3.patch.set_facecolor('white')
            ax_h3 = fig3.add_axes([0.0, 0.93, 1.0, 0.07]); ax_h3.axis('off')
            ax_h3.set_xlim(0, 1); ax_h3.set_ylim(0, 1)
            ax_h3.add_patch(mpatches.Rectangle((0, 0), 1, 1, facecolor="#1a1a2e"))
            ax_h3.text(0.5, 0.5, "SCORE BREAKDOWN", fontsize=18, fontweight='bold',
                       color='white', ha='center', va='center', family='sans-serif')
            # Horizontal score bars (one per stock)
            ax_bar = fig3.add_axes([0.20, 0.42, 0.74, 0.47])
            ax_bar.set_facecolor('white')
            tickers_lbl = [s['ticker'] for s in stocks][::-1]
            combined_vals = [s['combined'] for s in stocks][::-1]
            fund_vals = [s['fundamental'] for s in stocks][::-1]
            tech_vals = [s['technical'] for s in stocks][::-1]
            yidx = np.arange(len(tickers_lbl))
            h = 0.27
            ax_bar.barh(yidx + h, combined_vals, h, label='Overall', color='#00e5ff')
            ax_bar.barh(yidx, fund_vals, h, label='Fundamental', color='#00cc00')
            ax_bar.barh(yidx - h, tech_vals, h, label='Technical', color='#ff6600')
            ax_bar.set_yticks(yidx)
            ax_bar.set_yticklabels(tickers_lbl, fontsize=8)
            ax_bar.set_xlim(0, 100)
            ax_bar.set_xlabel("Score (%)", fontsize=9)
            ax_bar.set_title("Per-stock scores", fontsize=12, fontweight='bold')
            ax_bar.legend(loc='lower right', fontsize=8)
            ax_bar.grid(True, axis='x', alpha=0.2)
            for spine in ax_bar.spines.values():
                spine.set_color('#cccccc')
            # Distribution donut of ratings
            counts = {"STRONG": 0, "POSITIVE": 0, "NEUTRAL": 0, "WEAK": 0}
            for s in stocks:
                counts[self._rating_for(s['combined'])[0]] += 1
            labels = [k for k in counts if counts[k] > 0]
            sizes = [counts[k] for k in labels]
            dcolors = {'STRONG': '#00cc00', 'POSITIVE': '#66ff33', 'NEUTRAL': '#ffcc00', 'WEAK': '#ff3333'}
            colors = [dcolors[k] for k in labels]
            # below the bars (not beside them, where it covered the ticker names);
            # counts go in a legend so a single 100% slice has no overlapping labels
            ax_donut = fig3.add_axes([0.30, 0.255, 0.14, 0.105])
            if sizes:
                ax_donut.pie(sizes, colors=colors, startangle=90, wedgeprops=dict(width=0.4))
                ax_donut.set_title("Rating mix", fontsize=10, fontweight='bold')
                ax_donut.legend([f"{k}: {counts[k]}" for k in labels], loc='center left',
                                bbox_to_anchor=(1.15, 0.5), fontsize=9, frameon=False)
            else:
                ax_donut.text(0.5, 0.5, "no data", ha='center'); ax_donut.axis('off')
            # Summary cards
            ax_sum = fig3.add_axes([0.06, 0.05, 0.88, 0.19]); ax_sum.axis('off')
            ax_sum.set_xlim(0, 1); ax_sum.set_ylim(0, 1)
            cards = [
                ("Avg Overall", f"{avg_combined:.1f}%", '#0089a0'),
                ("Avg Fundamental", f"{avg_fund:.1f}%", '#13823a'),
                ("Avg Technical", f"{avg_tech:.1f}%", '#ff6600'),
                ("Positive+", f"{buy_count}", '#13823a'),
                ("Scanned", f"{getattr(self, '_top20_total_scored', n)}", '#0089a0'),
                ("Ranked #1", stocks[0]['ticker'] if stocks else "-", '#b8860b'),
            ]
            cw = 1.0 / len(cards)
            for i, (lab, val, col) in enumerate(cards):
                x0 = i * cw
                ax_sum.add_patch(mpatches.FancyBboxPatch((x0 + 0.012, 0.32), cw - 0.024, 0.62,
                                                         boxstyle="round,pad=0.004", facecolor='#f0f4f8',
                                                         edgecolor=col, linewidth=1.5))
                ax_sum.text(x0 + cw / 2, 0.66, val, fontsize=min(15, 66 / (0.66 * max(len(val), 1))), fontweight='bold',   # long tickers shrink to fit the card
                           
                            color=col, ha='center', family='sans-serif')
                ax_sum.text(x0 + cw / 2, 0.42, lab, fontsize=7.5, color='#666666',
                            ha='center', family='sans-serif')
            ax_sum.text(0.5, 0.02, textwrap.fill("Scoring: " + SCORE_FORMULA + ". Stocks only (no ETFs) from NYSE/NASDAQ/NSE/BSE. STRONG / POSITIVE rows only. Not investment advice.", 120),
                        fontsize=8, color='#888888', ha='center', family='sans-serif')
            _pdf_brand_footer(fig3, "Daily Top 20 - Score Breakdown")
            pdf.savefig(fig3, bbox_inches='tight', facecolor='white'); plt.close(fig3)
            # ===================== PAGE 4: DISCLAIMER =====================
            fig4 = Figure(figsize=(8.5, 11)); fig4.patch.set_facecolor('#f5f5f5')
            ax_d = fig4.add_axes([0.1, 0.3, 0.8, 0.4]); ax_d.axis('off')
            ax_d.text(0.5, 1.02, "IMPORTANT DISCLAIMER", fontsize=16, fontweight='bold',
                      color='#ff3333', ha='center', family='sans-serif')
            disclaimer = (
                "This report is provided for informational purposes only and should NOT be\n"
                "construed as financial advice. The scores are based on historical data and\n"
                "technical/fundamental indicators which do not guarantee future results.\n\n"
                "Stock prices are subject to market risks and can be volatile. Past\n"
                "performance is not indicative of future returns.\n\n"
                "Ratings (STRONG / POSITIVE / NEUTRAL / WEAK) summarise a model score.\n"
                "They are NOT a recommendation to buy, sell or hold any security.\n\n"
                "Always conduct your own research and consult with a qualified financial\n"
                "advisor before making any investment decisions.\n\n"
                f"{APP_NAME} (v{APP_VERSION_NUM}) is a technical analysis\n"
                "tool and should be used responsibly. The developer assumes no liability\n"
                "for any investment losses incurred through the use of this application."
            )
            ax_d.text(0.5, 0.45, disclaimer, fontsize=10, color='#333333', ha='center',
                      va='center', family='sans-serif', linespacing=1.5)
            _pdf_brand_footer(fig4, "Disclaimer")
            pdf.savefig(fig4, bbox_inches='tight', facecolor='#f5f5f5'); plt.close(fig4)


def generate_multibagger_pdf(fpath, rows, label, when, per_page=18):
    """The Multibagger screen as a landscape PDF (rows from the Multibagger tab /
    weekly job): one line per company, every check green / red / grey."""
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.figure import Figure   # GUI-free: also runs headless in the weekly job
    import matplotlib.patches as mpatches
    cols = [("#", 0.30), ("Ticker", 1.32), ("Company", 1.17), ("Mkt", 0.42), ("Price", 0.95), ("Result", 0.58),
            ("Mkt value", 0.80), ("P/E", 0.42), ("ROCE/ROE", 1.20), ("Sales gr.", 0.78), ("Profit gr.", 0.78),
            ("Debt/Eq", 0.62), ("FCF 3y", 0.75), ("Owners", 0.66), ("Assets/profit", 1.05)]
    tot = sum(w for _, w in cols)
    widths = [w / tot for _, w in cols]
    xs = [sum(widths[:i]) for i in range(len(cols))]
    tone = {True: '#13823a', False: '#c62828', None: '#9e9e9e'}
    pages = [rows[i:i + per_page] for i in range(0, max(len(rows), 1), per_page)]
    with PdfPages(fpath) as pdf:
        for pg, chunk in enumerate(pages):
            fig = Figure(figsize=(11, 8.5)); fig.patch.set_facecolor('white')
            ax = fig.add_axes([0.03, 0.05, 0.94, 0.91]); ax.axis('off'); ax.set_xlim(0, 1); ax.set_ylim(0, 1)
            ax.text(0.0, 0.975, "MULTIBAGGER SCREEN" + (f"  (page {pg + 1})" if len(pages) > 1 else ""),
                    fontsize=18, fontweight='bold', color='#1a1a2e', va='center', family='sans-serif')
            ax.text(1.0, 0.975, when, fontsize=9, color='#555555', ha='right', va='center', family='sans-serif')
            ax.text(0.0, 0.937, str(label).replace("$", r"\$"), fontsize=9, color='#333333', va='center',
                    family='sans-serif')
            hdr_y, row_h = 0.86, 0.038
            ax.add_patch(mpatches.Rectangle((0, hdr_y), 1, 0.05, facecolor='#1a1a2e', edgecolor='none'))
            for (name, _), x, w in zip(cols, xs, widths):
                ax.text(x + w / 2, hdr_y + 0.025, name, fontsize=7.5, fontweight='bold', color='white',
                        ha='center', va='center', family='sans-serif')
            if not rows:
                ax.text(0.5, hdr_y - 0.1, "No company fits the rules this week.", fontsize=12, color='#555555',
                        ha='center', family='sans-serif')
            for j, r in enumerate(chunk):
                y = hdr_y - (j + 1) * row_h
                ax.add_patch(mpatches.Rectangle((0, y), 1, row_h, edgecolor='none',
                                                facecolor='#e9f6ec' if r["passed"] else ('#f3f6fa' if j % 2 else 'white')))
                ax.plot([0, 1], [y, y], color='#d5dce4', linewidth=0.6)
                cells = [(str(pg * per_page + j + 1), '#555555', True), (r["ticker"], '#0b5ea8', True),
                         (r["company"], '#333333', False), (r["market"], '#555555', True), (r["price"], '#1b1b1b', False),
                         ("PASS" if r["passed"] else "1 miss", '#13823a' if r["passed"] else '#b36b00', True)]
                cells += [(text, tone[ok], ok is True) for _, text, ok in r["checks"]]
                for (text, color, bold), x, w in zip(cells, xs, widths):
                    room = int(w * 11 * 0.94 * 72 / (8 * (0.62 if bold else 0.56))) - 1   # shortcut: avg glyph width
                    text = str(text)
                    text = (text if len(text) <= room else text[:max(1, room - 1)] + "…").replace("$", r"\$")
                    ax.text(x + w / 2, y + row_h / 2, text, fontsize=8, color=color, ha='center', va='center',
                            fontweight='bold' if bold else 'normal', family='sans-serif')
            for x in xs[1:]:
                ax.plot([x, x], [hdr_y - len(chunk) * row_h, hdr_y], color='#d5dce4', linewidth=0.6)
            notes = ["Rules - India / US: market value Rs300-5,000 cr / $150M-2B; P/E up to 25 / 30; ROCE 15%+ / ROE 12%+; "
                     "5-yr sales growth 12%+ / 10-50%; 5-yr profit growth 15%+; debt/equity < 0.5 / 1.0;",
                     "positive 3-yr free cash flow; promoters 50%+ / insiders 5%+; assets not growing faster than "
                     "operating profit. Removed: pledging, negative net worth, cash burn. No share-price floor.",
                     "Green = passes, red = fails, '-' = no data (not counted). PASS = every check with data passed. "
                     "Sorted by free-cash-flow yield. Past-winner traits only - a model screen, not investment advice."]
            for k, line in enumerate(notes):
                ax.text(0.0, 0.085 - k * 0.024, line.replace("$", r"\$"), fontsize=7.5, color='#555555',
                        family='sans-serif')
            _pdf_brand_footer(fig, "Weekly Multibagger Screen")
            pdf.savefig(fig, facecolor='white')


def top20_pdf_from_snapshot(fpath, snap):
    """The Top 20 PDF straight from a saved scan (website + weekly job): a
    window-free ReportsMixin with just the state the generator reads."""
    from stock_analyzer.pipeline import rating_for

    class _Top20Report(ReportsMixin):
        def _rating_for(self, combined, ui=False):
            return rating_for(combined)
    rep = _Top20Report()
    rep.scored_stocks = list(snap["rows"])
    rep._top20_total_scored = snap.get("total_scored") or len(rep.scored_stocks)
    rep._buy_pool_size = snap.get("buy_pool") or len(rep.scored_stocks)
    rep._top20_hidden = snap.get("hidden") or 0
    rep._top20_fund_off, rep._top20_fund_partial = bool(snap.get("fund_off")), bool(snap.get("fund_partial"))
    rep._generate_top20_pdf(fpath, {"us": "US", "in": "INDIA"}.get(snap.get("market"), "ALL"))
