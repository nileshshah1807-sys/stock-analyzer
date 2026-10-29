"""DR. NILESH SHAH - STOCK ANALYZER (package).

v3.5.2 (October 2026)
  * Indian data repaired: nseindia.com / bseindia.com through a browser-grade
    connection, NSE's new quote + history API, Yahoo symbols for BSE scrips,
    industry labels from NSE's index lists, consolidated screener.in accounts.
  * One P/E per Indian company (consolidated first; other sources shown).
  * Daily Top 20: BSE-only companies scanned (bseindia.com history where Yahoo
    has none), dual-listed companies scanned once, results kept across
    restarts, score back-test + track record of saved scans.
  * Home movers from live universes (300 largest US companies, NIFTY 200).
  * Indian number formats (market cap in crores, Debt/Equity as a ratio), PDF
    cover on the live quote, parallel loading of a stock's data sources.
  (The launcher file keeps its old name, stock_analyzer_pro_v3_5_1.fixed.py.)

--- history of the single-file build this package was split from ---

History of the original single-file build:

Stock Analyzer Pro v3.5.1 - Cleaned / Hotfix - STANDALONE MONOLITH
                (branded: DR. NILESH SHAH - STOCK ANALYZER)

- Fixes ~210 markdown-link corruptions from v3.5 "FIXED" paste

- plt.close memory leak fix

- Forecast GBM drift correct, seed removed

- yfinance retry + 4h cache TTL

- API keys via keyring / fernet fallback

- RSI Wilder, ATR Wilder

- Ticker sanitization

- Chart theme-aware

- page_heading grid-only (no overlap)

- Watchlist CTk

- F5 focus guard

- Auto-refresh lock
- Full NSE (nseindia.com) + BSE (bseindia.com) scrip masters for Daily Top 20
- BSE X / XT + SME (M/MT/MS) groups included in scan; bseindia.com fundamentals (PE/EPS/Group) score BSE scrips
- ALL nseindia.com listings (main board EQ/BE + Emerge SME) scanned; nseindia.com quote-API fundamentals score NSE stocks
- ALL US listed stocks (nasdaqtrader.com directory: NASDAQ/NYSE/AMEX/Arca/Cboe/IEX) scanned
- Top-20 scoring upgrades: coverage-weighted fundamentals (thin data can't fake 100%),
  loss-maker (negative EPS) penalty, 1y price window (Golden Cross active), relative
  strength vs NIFTY/SENSEX/S&P 500, user-specified 50/20/15/15 blend (Fundamental /
  Technical / Momentum: price-trend continuation / Risk: volatility, drawdown,
  liquidity), Risk % + Momentum % + Data-coverage % columns in table & CSV,
  and a hard report gate: only STRONG / POSITIVE rows (Overall >= 55) appear in the Top 20
- Top-20 hard gates: penny stocks (< Rs10 / $5) and illiquid counters (< Rs50 lakh / $100k
  avg daily value) are excluded from the scan before fundamentals are fetched
- Overview header is NaN-proof: trailing all-NaN history rows (batch union
  index) are stripped, and Current Price / Change / Day High / Day Low are
  topped up from the AUTHENTIC live quote - nseindia.com / bseindia.com for
  Indian stocks (ISIN twin fallback), Yahoo v7 consolidated quote for US
- Top-20 resilience: bulk Yahoo quote seed (crumb session, 1 request/80 tickers),
  12h fundamentals disk cache, and a POLITE leader deep-pass (TOP20_DEEP_N=60) for
  full .info / nseindia.com / bseindia.com data - firing per-ticker calls at the
  whole universe is what trip rate limiters and produced the all-0% Fund report;
  if even the deep pass fails, weight redistribution keeps the scan rankable and
  the screen/PDF say so explicitly
- Top-20 report hygiene: closed-end funds / SPACs / trusts / warrants excluded, built-in
  index ETFs (SPY/QQQ/IWM) not scannable, duplicate listings of one company merged
  (most liquid listing kept), display names cleaned of "Common Stock" boilerplate

Run: python stock_analyzer_pro_v3_5_1.py

Requires: customtkinter, yfinance, pandas, numpy, matplotlib,

          keyring (optional), cryptography (optional),

          openai (optional), google-genai (optional - Gemini),

          pypdf or PyMuPDF (optional - Business Orders: contract values /
          order-book figures inside filing PDFs; without one they are skipped)
"""
