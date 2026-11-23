"""App-wide constants: identity/version, cache location, universes, Top-20 weights, caps and gates."""
from __future__ import annotations
import os
import re

# ---------- CONFIG ----------
APP_NAME = "DR. NILESH SHAH - STOCK ANALYZER"

APP_VERSION_NUM = "3.5.2"   # the ONE place the version lives (sidebar, PDFs, backups)

APP_VERSION = f"{APP_NAME} v{APP_VERSION_NUM}"

# STOCK_ANALYZER_CACHE: the web server (/tmp) and the nightly job (web_data/) keep it elsewhere
CACHE_DIR = os.environ.get("STOCK_ANALYZER_CACHE") or os.path.join(os.path.expanduser("~"), ".stock_analyzer_cache")
os.makedirs(CACHE_DIR, exist_ok=True)

CACHE_TTL = 4 * 3600

HTTP_TIMEOUT = 6

TICKER_RE = re.compile(r"^[A-Z0-9.\-^&]{1,20}$")

US_TICKERS = [
    # DJIA 30
    "AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL", "GOOG", "TSLA", "JPM", "V",
    "JNJ", "WMT", "PG", "HD", "MA", "XOM", "UNH", "LLY", "AVGO", "COST",
    "CRM", "NFLX", "ADBE", "AMD", "DIS", "NKE", "KO", "BAC", "ORCL", "CSCO",
    "ABBV", "TMO", "MRK", "CVX", "ACN", "MCD", "QCOM", "TXN", "INTC", "PFE",
    # S&P 500 large caps
    "WFC", "GS", "MS", "BLK", "SCHW", "C", "AXP", "USB", "PNC", "TFC",
    "PEP", "SBUX", "MDLZ", "TGT", "LOW", "TJX", "ROST", "DG", "DLTR",
    "CAT", "DE", "GE", "HON", "UNP", "UPS", "BA", "LMT", "NOC", "RTX",
    "LIN", "APD", "ECL", "SHW", "FCX", "NEM", "DOW", "DD", "CE", "EMN",
    "NEE", "SO", "DUK", "D", "AEP", "EXC", "SRE", "ED", "PCG", "XEL",
    "T", "VZ", "TMUS", "CMCSA", "CHTR", "PARA", "WBD", "FOXA",
    "ABT", "ISRG", "SYK", "BSX", "MDT", "ELV", "CI", "HUM", "CVS",
    "AMGN", "GILD", "BIIB", "REGN", "VRTX", "MRNA", "BMY", "A",
    "SPGI", "MCO", "FIS", "FISV", "GPN", "PYPL", "XYZ", "COIN", "AFRM",
    "UBER", "LYFT", "DASH", "ABNB", "BKNG", "MAR", "HLT", "CMG", "YUM",
    "NOW", "SNOW", "PLTR", "CRWD", "ZS", "NET",
    "PANW", "FTNT", "OKTA", "DDOG", "MDB", "ESTC", "HUBS", "TEAM",
    "ADI", "MU", "LRCX", "KLAC", "AMAT", "ASML", "NXPI", "MRVL",
    # Meme / retail favorites
    "GME", "AMC", "BB", "NOK", "BBBY", "RIVN", "LCID",
    "HOOD", "RBLX", "SNAP", "PINS", "SNDL", "TLRY", "CGC", "CLOV",
    "MARA", "RIOT", "MSTR", "CLSK", "HUT",
    "RDDT", "ARM", "ASTS", "LUNR", "RDW", "RKLB",
]

INDIA_TICKERS = [
    # NIFTY 50 (NSE .NS)
    "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "ICICIBANK.NS", "INFY.NS",
    "HINDUNILVR.NS", "ITC.NS", "SBIN.NS", "BHARTIARTL.NS", "KOTAKBANK.NS",
    "LT.NS", "BAJFINANCE.NS", "ASIANPAINT.NS", "HCLTECH.NS", "AXISBANK.NS",
    "MARUTI.NS", "SUNPHARMA.NS", "TITAN.NS", "ULTRACEMCO.NS", "WIPRO.NS",
    "NESTLEIND.NS", "POWERGRID.NS", "NTPC.NS", "TMPV.NS", "M&M.NS",
    "BAJAJFINSV.NS", "TATASTEEL.NS", "JSWSTEEL.NS", "TECHM.NS", "ADANIPORTS.NS",
    "ADANIENT.NS", "GRASIM.NS", "HDFCLIFE.NS", "BRITANNIA.NS", "EICHERMOT.NS",
    "HEROMOTOCO.NS", "DIVISLAB.NS", "DRREDDY.NS", "CIPLA.NS", "APOLLOHOSP.NS",
    "COALINDIA.NS", "ONGC.NS", "BPCL.NS", "HINDALCO.NS", "UPL.NS",
    "SBILIFE.NS", "SHRIRAMFIN.NS", "TRENT.NS", "BEL.NS", "HAL.NS",
    # BSE (.BO)
    "RELIANCE.BO", "TCS.BO", "HDFCBANK.BO", "ICICIBANK.BO", "INFY.BO",
    "SBIN.BO", "ITC.BO", "BHARTIARTL.BO", "KOTAKBANK.BO", "LT.BO",
    "BAJFINANCE.BO", "HCLTECH.BO", "WIPRO.BO", "SUNPHARMA.BO", "TITAN.BO",
    "ULTRACEMCO.BO", "ASIANPAINT.BO", "MARUTI.BO", "NTPC.BO", "TMPV.BO",
    "M&M.BO", "POWERGRID.BO", "NESTLEIND.BO", "AXISBANK.BO", "TATASTEEL.BO",
    "HINDUNILVR.BO", "TECHM.BO", "DRREDDY.BO", "CIPLA.BO", "ONGC.BO",
    "COALINDIA.BO", "HINDALCO.BO", "GRASIM.BO", "JSWSTEEL.BO", "BPCL.BO",
]

MARKET_INDICES = {
    "S&P 500": "^GSPC", "Dow Jones": "^DJI", "Nasdaq": "^IXIC",
    "Russell 2000": "^RUT", "VIX": "^VIX", "Nifty 50": "^NSEI", "Sensex": "^BSESN",
}

# Caps for the Daily Top 20 scanner. The scanner pulls from the comprehensive
# ticker_db built at startup. Coverage comes from the OFFICIAL listed-stock
# masters: nasdaqtrader.com symbol directory (~5,000+ US stocks across
# NASDAQ/NYSE/AMEX/Arca/Cboe/IEX), nseindia.com (~2,800 listings incl. Emerge
# SME) and bseindia.com (~4,900 active scrips), cached locally and refreshed
# daily. A cap of 0 means "scan everything" for that market; raise a number
# to bound the run (each stock is fetched from Yahoo, so a full uncapped run
# is long and flirts with Yahoo rate limits).
TOP20_US_CAP = 0      # 0 = scan EVERY US listed stock from the official symbol directory

TOP20_IN_CAP = 0      # 0 = scan EVERY official nseindia.com listing (EQ/BE + Emerge SME)

TOP20_BSE_CAP = 0     # 0 = scan EVERY active bseindia.com scrip (~4,900) incl. X + SME groups

SYMBOL_MASTER_TTL = 24 * 3600  # re-download official exchange lists once a day

# --- Top-20 scoring quality controls ---
TOP20_PRICE_PERIOD = "1y"   # 1y of daily bars: activates Golden Cross + real risk metrics

TOP20_MIN_BARS = 60         # require >= ~3 months of bars before a stock can be scored

TOP20_W_FUND = 0.30         # blend weights (user-specified, Nov 2026): Fundamentals 30%

TOP20_W_TECH = 0.20         # Technicals 20% (indicator state: RSI/MACD/volume...)

TOP20_W_MOM = 0.10          # Momentum 10% (price TREND CONTINUATION: returns, 52w-high, cross)

TOP20_W_RISK = 0.10         # Risk / red-flags 10% (lower risk, fewer flags -> higher score)

TOP20_W_BETA = 0.10         # Beta 10% (HIGHER beta -> higher score, per user criteria)

TOP20_W_NEWS = 0.10         # News 10%: positive minus negative headlines

TOP20_W_OWN = 0.10          # Ownership 10%: India = promoter stake after pledged shares,
                            # US = institutions + mutual funds holding.
SCORE_FORMULA = ("0.30 x Fundamental (coverage-adj) + 0.20 x Technical + 0.10 x News + 0.10 x Momentum"
                 " + 0.10 x Risk + 0.10 x Beta + 0.10 x Ownership")
# A part with no data (no news, no ownership figure) is left out and its
# weight shared over the others (analysis.scoring.blend_overall).

# Rating scale for an overall score (Score tab, Top 20 gate, PDFs): STRONG /
# POSITIVE / NEUTRAL from these minimums, WEAK below. The Top 20 lists only
# POSITIVE-or-better rows.
RATING_STRONG = 70

RATING_POSITIVE = 55

RATING_NEUTRAL = 40

# The single-stock Score tab and PDF use this SAME 30/20/10/10/10/10/10 blend on the
# same 1y window, so a stock scores identically there and in the Top 20.
SCORE_WINDOW_DAYS = 366     # single-stock scores use the last ~1y, like the scan

# --- Top-20 hard exclusion gates (0 disables a gate) ---
TOP20_MIN_ADV_IN = 5e6      # liquidity floor, India: >= Rs 50 lakh avg daily traded value

TOP20_MIN_ADV_US = 1e5      # liquidity floor, US: >= $100k avg daily traded value

TOP20_MIN_PRICE_IN = 10.0   # penny-stock floor, India: >= Rs 10

TOP20_MIN_PRICE_US = 5.0    # penny-stock floor, US: >= $5

TOP20_INFO_TTL = 12 * 3600  # fundamentals disk-cache freshness (refreshed daily)

TOP20_RESULT_FRESH = 6 * 3600   # opening the Top 20 tab re-uses a scan this recent

# BSE-only companies Yahoo has no usable history for (about 1 in 5) are read
# from bseindia.com's own daily series instead - one request per company, so
# only for companies of at least this market cap (crores), up to this many.
TOP20_BSE_FALLBACK_MIN_CR = 250.0

TOP20_BSE_FALLBACK_MAX = 150

# Fields persisted in the fundamentals cache (kept lean on purpose)
_INFO_CACHE_KEYS = ("trailingPE", "forwardPE", "trailingEps", "marketCap",
                    "priceToBook", "dividendYield", "returnOnEquity", "debtToEquity",
                    "profitMargins", "revenueGrowth", "earningsGrowth", "currentRatio",
                    "pegRatio", "roce", "sector", "industry", "longName", "shortName",
                    "currentPrice", "averageDailyVolume10Day",
                    "promoterHolding", "promoterPledged", "pledgeSource", "pledgeAsOf",
                    "heldPercentInstitutions")

# Number of parallel workers for the Daily Top 20 scanner. The scan is
# network-bound (Yahoo Finance), so threading speeds it up a lot. Lower this
# if Yahoo starts rate-limiting (HTTP 429) on your connection.
TOP20_SCAN_WORKERS = 16

# Deep fundamentals pass: per-ticker fetches (Yahoo .info, nseindia.com quote
# API, bseindia.com header) run ONLY for the provisional leaders, politely.
# Firing them at the whole universe (thousands of calls on 16 threads) is
# what trips Yahoo 429s / NSE 403s and produced the all-0% Fund report.
TOP20_DEEP_N = 60       # provisional leaders that get full fundamentals

TOP20_DEEP_WORKERS = 3  # gentle concurrency for those ~60 fetches

TOP20_DEEP_MCAP = 40    # + guaranteed deep pass for the 40 largest by market cap:

                        # the provisional pass sees only the thin bulk quote
                        # (PE/EPS/PB), so quality mega caps (NVDA/MU/GOOGL...) rank
                        # below deep-value small caps BEFORE ROE/margins/growth load.
                        # Without this ladder, market leaders never reach the report.
TOP20_DEEP_PER_SEGMENT = 6  # + this many provisional leaders per (market, cap

                        # segment): mega/large/mid/micro x US/IN. Guarantees the
                        # final Top 20 is judged on FULL fundamentals from every
                        # cap class of BOTH markets - a micro-cap gem competes
                        # fairly against a mega-cap leader.
TOP20_INR_PER_USD = 94.6  # (fallback only; live rate 94.64 on 2026-11-04) Indian market caps arrive in INR (Yahoo field) or

                        # CRORES of INR (bseindia.com master) - US ones in USD.
                        # Cross-market size comparisons must normalize first.
# Only full, real browser UAs. Short/branded UAs ("StockAnalyzerPro/3.6")
# get instant 403s from Yahoo and NSE's bot walls - one bad random pick was
# enough to silently zero the whole fundamentals layer.
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:125.0) Gecko/20100101 Firefox/125.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.4 Safari/605.1.15",
]

# Built-in US tickers kept for autocomplete/watchlist but NOT scannable as
# stocks (they are index ETFs).
_BUILTIN_US_ETFS = ("SPY", "QQQ", "IWM")

FORECAST_TREND_WEIGHT = 0.25   # 'recent trend' mode keeps a quarter of the recent drift

USER_DATA_BUNDLE_VERSION = 1
