#!/usr/bin/env python3

# -*- coding: utf-8 -*-

"""

Stock Analyzer Pro v3.5.1 - Cleaned / Hotfix - STANDALONE MONOLITH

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

Run: python stock_analyzer_pro_v3_5_[1.py](http://1.py)

Requires: customtkinter, yfinance, pandas, numpy, matplotlib,

          keyring (optional), cryptography (optional),

          openai (optional), google-generativeai (optional)

"""

from **future** import annotations

import customtkinter as ctk

import tkinter as tk

from tkinter import messagebox, filedialog, simpledialog

import yfinance as yf

import pandas as pd

import numpy as np

import matplotlib

matplotlib.use("TkAgg")

import matplotlib.pyplot as plt

import matplotlib.dates as mdates

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk

from matplotlib.patches import Rectangle

from datetime import datetime, timedelta, time as dt_time

import threading, json, os, warnings, urllib.request, urllib.parse

from concurrent.futures import ThreadPoolExecutor, as_completed

import xml.etree.ElementTree as ET, webbrowser, html, re, time, logging, random

warnings.filterwarnings("ignore")

logging.basicConfig(level=[logging.INFO](http://logging.INFO), format="%(asctime)s %(levelname)s %(message)s")

log = logging.getLogger(__name__)

try:

    from zoneinfo import ZoneInfo

except ImportError:

    ZoneInfo = None

ctk.set_appearance_mode("Dark")

ctk.set_default_color_theme("blue")

# ---------- CONFIG ----------

APP_VERSION = "Stock Analyzer Pro v3.5.1 - Clean"

CACHE_DIR = os.path.join(os.path.expanduser("~"), ".stock_analyzer_cache")

os.makedirs(CACHE_DIR, exist_ok=True)

CACHE_TTL = 4 * 3600

HTTP_TIMEOUT = 6

TICKER_RE = re.compile(r"^[A-Z0-9.\-^&amp;]{1,20}$")

US_TICKERS = [

    # DJIA 30

    "AAPL", "MSFT", "NVDA", "AMZN", "META", "GOOGL", "GOOG", "TSLA", "JPM", "V",

    "JNJ", "WMT", "PG", "HD", "MA", "XOM", "UNH", "LLY", "AVGO", "COST",

    "CRM", "NFLX", "ADBE", "AMD", "DIS", "NKE", "KO", "BAC", "ORCL", "CSCO",

    "ABBV", "TMO", "MRK", "CVX", "ACN", "MCD", "QCOM", "TXN", "INTC", "PFE",

    # S&amp;P 500 large caps

    "WFC", "GS", "MS", "BLK", "SCHW", "C", "AXP", "USB", "PNC", "TFC",

    "PEP", "SBUX", "MDLZ", "TGT", "LOW", "TJX", "ROST", "DG", "DLTR",

    "CAT", "DE", "GE", "HON", "UNP", "UPS", "BA", "LMT", "NOC", "RTX",

    "LIN", "APD", "ECL", "SHW", "FCX", "NEM", "DOW", "DD", "CE", "EMN",

    "NEE", "SO", "DUK", "D", "AEP", "EXC", "SRE", "ED", "PCG", "XEL",

    "T", "VZ", "TMUS", "CMCSA", "CHTR", "PARA", "WBD", "FOXA",

    "ABT", "ISRG", "SYK", "BSX", "MDT", "ELV", "CI", "HUM", "CVS",

    "AMGN", "GILD", "BIIB", "REGN", "VRTX", "MRNA", "BMY", "A",

    "SPGI", "MCO", "FIS", "FISV", "GPN", "PYPL", "SQ", "COIN", "AFRM",

    "UBER", "LYFT", "DASH", "ABNB", "BKNG", "MAR", "HLT", "CMG", "YUM",

    "NOW", "SNOW", "PLTR", "CRWD", "ZS", "NET",

    "PANW", "FTNT", "OKTA", "DDOG", "MDB", "ESTC", "SPLK", "HUBS", "TEAM",

    "ADI", "MU", "LRCX", "KLAC", "AMAT", "ASML", "NXPI", "MRVL",

    # Meme / retail favorites

    "GME", "AMC", "BB", "NOK", "BBBY", "RIVN", "LCID", "NKLA", "FSR",

    "HOOD", "RBLX", "SNAP", "PINS", "SNDL", "TLRY", "CGC", "CLOV",

    "MARA", "RIOT", "MSTR", "CLSK", "HUT", "BITF",

    "RDDT", "ARM", "ASTS", "LUNR", "RDW", "RKLB",

]

INDIA_TICKERS = [

    # NIFTY 50 (NSE .NS)

    "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "ICICIBANK.NS", "INFY.NS",

    "HINDUNILVR.NS", "ITC.NS", "SBIN.NS", "BHARTIARTL.NS", "KOTAKBANK.NS",

    "LT.NS", "BAJFINANCE.NS", "ASIANPAINT.NS", "HCLTECH.NS", "AXISBANK.NS",

    "MARUTI.NS", "SUNPHARMA.NS", "TITAN.NS", "ULTRACEMCO.NS", "WIPRO.NS",

    "NESTLEIND.NS", "POWERGRID.NS", "NTPC.NS", "TATAMOTORS.NS", "M&amp;M.NS",

    "BAJAJFINSV.NS", "TATASTEEL.NS", "JSWSTEEL.NS", "TECHM.NS", "ADANIPORTS.NS",

    "ADANIENT.NS", "GRASIM.NS", "HDFCLIFE.NS", "BRITANNIA.NS", "EICHERMOT.NS",

    "HEROMOTOCO.NS", "DIVISLAB.NS", "DRREDDY.NS", "CIPLA.NS", "APOLLOHOSP.NS",

    "COALINDIA.NS", "ONGC.NS", "BPCL.NS", "HINDALCO.NS", "UPL.NS",

    "SBILIFE.NS", "SHRIRAMFIN.NS", "TRENT.NS", "BEL.NS", "HAL.NS",

    # BSE (.BO)

    "[RELIANCE.BO](http://RELIANCE.BO)", "[TCS.BO](http://TCS.BO)", "[HDFCBANK.BO](http://HDFCBANK.BO)", "[ICICIBANK.BO](http://ICICIBANK.BO)", "[INFY.BO](http://INFY.BO)",

    "[SBIN.BO](http://SBIN.BO)", "[ITC.BO](http://ITC.BO)", "[BHARTIARTL.BO](http://BHARTIARTL.BO)", "[KOTAKBANK.BO](http://KOTAKBANK.BO)", "[LT.BO](http://LT.BO)",

    "[BAJFINANCE.BO](http://BAJFINANCE.BO)", "[HCLTECH.BO](http://HCLTECH.BO)", "[WIPRO.BO](http://WIPRO.BO)", "[SUNPHARMA.BO](http://SUNPHARMA.BO)", "[TITAN.BO](http://TITAN.BO)",

    "[ULTRACEMCO.BO](http://ULTRACEMCO.BO)", "[ASIANPAINT.BO](http://ASIANPAINT.BO)", "[MARUTI.BO](http://MARUTI.BO)", "[NTPC.BO](http://NTPC.BO)", "[TATAMOTORS.BO](http://TATAMOTORS.BO)",

    "M&amp;[M.BO](http://M.BO)", "[POWERGRID.BO](http://POWERGRID.BO)", "[NESTLEIND.BO](http://NESTLEIND.BO)", "[AXISBANK.BO](http://AXISBANK.BO)", "[TATASTEEL.BO](http://TATASTEEL.BO)",

    "[HINDUNILVR.BO](http://HINDUNILVR.BO)", "[TECHM.BO](http://TECHM.BO)", "[DRREDDY.BO](http://DRREDDY.BO)", "[CIPLA.BO](http://CIPLA.BO)", "[ONGC.BO](http://ONGC.BO)",

    "[COALINDIA.BO](http://COALINDIA.BO)", "[HINDALCO.BO](http://HINDALCO.BO)", "[GRASIM.BO](http://GRASIM.BO)", "[JSWSTEEL.BO](http://JSWSTEEL.BO)", "[BPCL.BO](http://BPCL.BO)",

]

MARKET_INDICES = {

    "S&amp;P 500": "^GSPC", "Dow Jones": "^DJI", "Nasdaq": "^IXIC",

    "Russell 2000": "^RUT", "VIX": "^VIX", "Nifty 50": "^NSEI", "Sensex": "^BSESN",

}

# Caps for the Daily Top 20 scanner. The scanner pulls from the comprehensive

# ticker_db built at startup (US ~850, India NSE ~1900+). These caps keep a full

# "All Markets" run to a bounded size/time. Raise them to scan more tickers

# (each ticker is fetched from Yahoo, so a larger cap = a longer scan).

TOP20_US_CAP = 1200

TOP20_IN_CAP = 2000

# Number of parallel workers for the Daily Top 20 scanner. The scan is

# network-bound (Yahoo Finance), so threading speeds it up a lot. Lower this

# if Yahoo starts rate-limiting (HTTP 429) on your connection.

TOP20_SCAN_WORKERS = 16

USER_AGENTS = [

    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "

    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36 StockAnalyzerPro/3.6",

    "Mozilla/5.0 StockAnalyzerPro/3.6",

]

def sanitize_ticker(t: str) -&gt; str:

    t = (t or "").strip().upper()

    if not TICKER_RE.match(t):

        raise ValueError(f"Invalid ticker {t!r}")

    return t

def retry_call(fn, tries=3, delay=0.5, backoff=2.0):

    mtries, mdelay = tries, delay

    last = None

    while mtries &gt; 0:

        try:

            return fn()

        except Exception as e:

            last = e

            mtries -= 1

            if mtries == 0:

                break

            time.sleep(mdelay)

            mdelay *= backoff

    raise last

def *is*rate_limit(exc) -&gt; bool:

    """Best-effort detection of Yahoo Finance rate-limiting (HTTP 429)."""

    s = str(exc).lower()

    if "429" in s or "too many requests" in s or "rate limit" in s:

        return True

    if getattr(exc, "code", None) == 429:

        return True

    resp = getattr(exc, "response", None)

    if resp is not None and getattr(resp, "status_code", None) == 429:

        return True

    return False

# ---------- Theme ----------

class Theme:

    # NEON PROFESSIONAL PALETTE

    ACCENT = "#39ff14"; GREEN = "#39ff14"; RED = "#ff2d95"; YELLOW = "#ffb300"

    BLUE = "#00e5ff"; PURPLE = "#ff2d95"; CARD = "#1a1a1a"

    BG_DARK = "#000000"; BG_PANEL = "#121212"

    TEXT = "#ffffff"; TEXT_MUTED = "#aaaaaa"; SIDEBAR_BG = "#0a0a0a"

    MODE = "Dark"; NAME = "Neon Pro"

    PALETTES = {

        "Neon Pro": {"ACCENT": "#39ff14", "GREEN": "#39ff14", "RED": "#ff2d95", "YELLOW": "#ffb300", "BLUE": "#00e5ff", "PURPLE": "#ff2d95", "CARD": "#1a1a1a", "BG_DARK": "#000000", "BG_PANEL": "#121212", "TEXT": "#ffffff", "TEXT_MUTED": "#aaaaaa", "SIDEBAR_BG": "#0a0a0a", "MODE": "Dark"},

        "Dark Pro": {"ACCENT": "#39ff14", "GREEN": "#39ff14", "RED": "#ff2d95", "YELLOW": "#ffb300", "BLUE": "#00e5ff", "PURPLE": "#ff2d95", "CARD": "#1a1a1a", "BG_DARK": "#000000", "BG_PANEL": "#121212", "TEXT": "#ffffff", "TEXT_MUTED": "#aaaaaa", "SIDEBAR_BG": "#0a0a0a", "MODE": "Dark"},

        "Dark Blue": {"ACCENT": "#39ff14", "GREEN": "#39ff14", "RED": "#ff2d95", "YELLOW": "#ffb300", "BLUE": "#00e5ff", "PURPLE": "#ff2d95", "CARD": "#1a1a1a", "BG_DARK": "#000000", "BG_PANEL": "#121212", "TEXT": "#ffffff", "TEXT_MUTED": "#aaaaaa", "SIDEBAR_BG": "#0a0a0a", "MODE": "Dark"},

        "Midnight": {"ACCENT": "#39ff14", "GREEN": "#39ff14", "RED": "#ff2d95", "YELLOW": "#ffb300", "BLUE": "#00e5ff", "PURPLE": "#ff2d95", "CARD": "#1a1a1a", "BG_DARK": "#000000", "BG_PANEL": "#121212", "TEXT": "#ffffff", "TEXT_MUTED": "#aaaaaa", "SIDEBAR_BG": "#0a0a0a", "MODE": "Dark"},

        "Light Pro": {"ACCENT": "#39ff14", "GREEN": "#39ff14", "RED": "#ff2d95", "YELLOW": "#ffb300", "BLUE": "#00e5ff", "PURPLE": "#ff2d95", "CARD": "#1a1a1a", "BG_DARK": "#000000", "BG_PANEL": "#121212", "TEXT": "#ffffff", "TEXT_MUTED": "#aaaaaa", "SIDEBAR_BG": "#0a0a0a", "MODE": "Dark"},

        "High Contrast": {"ACCENT": "#39ff14", "GREEN": "#39ff14", "RED": "#ff2d95", "YELLOW": "#ffb300", "BLUE": "#00e5ff", "PURPLE": "#ff2d95", "CARD": "#1a1a1a", "BG_DARK": "#000000", "BG_PANEL": "#121212", "TEXT": "#ffffff", "TEXT_MUTED": "#aaaaaa", "SIDEBAR_BG": "#0a0a0a", "MODE": "Dark"},

    }

    @classmethod

    def apply(cls, name):

        # Always use Neon Pro palette regardless of saved setting

        p = cls.PALETTES.get("Neon Pro", {})

        if not p:

            return False

        for k, v in p.items():

            setattr(cls, k, v)

        [cls.NAME](http://cls.NAME) = "Neon Pro"

        try:

            ctk.set_appearance_mode("Dark")

        except Exception:

            pass

        return True

    @classmethod

    def mpl_style(cls):

        return "dark_background" if cls.MODE == "Dark" else "default"

    @classmethod

    def chart_face(cls):

        if cls.MODE == "Dark":

            return [cls.BG](http://cls.BG)_DARK, [cls.BG](http://cls.BG)_PANEL

        return "#ffffff", "#121212"

# ---------- secrets ----------

try:

    import keyring

    HAS_KEYRING = True

except Exception:

    HAS_KEYRING = False

def _fernet():

    try:

        from cryptography.fernet import Fernet

        kp = os.path.join(CACHE_DIR, ".key")

        if os.path.exists(kp):

            with open(kp, "rb") as f:

                key = [f.read](http://f.read)()

        else:

            key = Fernet.generate_key()

            with open(kp, "wb") as f:

                f.write(key)

            try:

                os.chmod(kp, 0o600)

            except Exception:

                pass

        return Fernet(key)

    except Exception:

        return None

*FERNET =* fernet()

def store_secret(service, user, secret):

    if not secret:

        return

    if HAS_KEYRING:

        try:

            keyring.set_password(service, user, secret)

            return

        except Exception:

            pass

    if _FERNET:

        p = os.path.join(CACHE_DIR, "settings.enc")

        d = {}

        if os.path.exists(p):

            try:

                with open(p) as f:

                    d = json.load(f)

            except Exception:

                pass

        d[f"{service}:{user}"] = _FERNET.encrypt(secret.encode()).decode()

        with open(p, "w") as f:

            json.dump(d, f)

def get_secret(service, user):

    if HAS_KEYRING:

        try:

            v = keyring.get_password(service, user)

            if v:

                return v

        except Exception:

            pass

    if _FERNET:

        p = os.path.join(CACHE_DIR, "settings.enc")

        if os.path.exists(p):

            try:

                with open(p) as f:

                    d = json.load(f)

                tok = d.get(f"{service}:{user}")

                if tok:

                    return _FERNET.decrypt(tok.encode()).decode()

            except Exception:

                pass

    return ""

class SettingsManager:

    FILE = os.path.join(CACHE_DIR, "settings.json")

    DEFAULTS = {"ai_provider": "local", "openai_key": "", "gemini_key": "",

                "openai_model": "gpt-4o-mini", "gemini_model": "gemini-1.5-flash",

                "theme": "Neon Pro"}

    @staticmethod

    def load():

        data = dict(SettingsManager.DEFAULTS)

        if os.path.exists(SettingsManager.FILE):

            try:

                with open(SettingsManager.FILE, "r") as f:

                    data.update(json.load(f))

            except Exception:

                pass

        # pull secrets

        data["openai_key"] = get_secret("StockAnalyzerPro", "openai") or data.get("openai_key", "")

        data["gemini_key"] = get_secret("StockAnalyzerPro", "gemini") or data.get("gemini_key", "")

        return data

    @staticmethod

    def save(data):

        try:

            os.makedirs(os.path.dirname(SettingsManager.FILE), exist_ok=True)

            if "openai_key" in data:

                store_secret("StockAnalyzerPro", "openai", data["openai_key"])

            if "gemini_key" in data:

                store_secret("StockAnalyzerPro", "gemini", data["gemini_key"])

            save_copy = {k: v for k, v in data.items() if k not in ("openai_key", "gemini_key")}

            with open(SettingsManager.FILE, "w") as f:

                json.dump(save_copy, f, indent=2)

        except Exception as e:

            print(f"Settings save error: {e}")

# ---------- DataCache ----------

class DataCache:

    CACHE_DIR = CACHE_DIR

    @staticmethod

    def ensure_dir():

        os.makedirs(DataCache.CACHE_DIR, exist_ok=True)

    @staticmethod

    def save_stock_data(ticker, data, info):

        DataCache.ensure_dir()

        fp = os.path.join(DataCache.CACHE_DIR, f"{ticker}_data.csv")

        ip = os.path.join(DataCache.CACHE_DIR, f"{ticker}_info.json")

        [data.to](http://data.to)_csv(fp)

        clean = {}

        for k, v in info.items():

            try:

                json.dumps(v)

                clean[k] = v

            except Exception:

                clean[k] = str(v)

        with open(ip, "w", encoding="utf-8") as f:

            json.dump(clean, f)

    @staticmethod

    def load_stock_data(ticker, allow_stale=True):

        fp = os.path.join(DataCache.CACHE_DIR, f"{ticker}_data.csv")

        ip = os.path.join(DataCache.CACHE_DIR, f"{ticker}_info.json")

        if os.path.exists(fp) and os.path.exists(ip):

            if not allow_stale:

                try:

                    if time.time() - os.path.getmtime(fp) &gt; CACHE_TTL:

                        return None, None

                except Exception:

                    pass

            try:

                data = [pd.read](http://pd.read)_csv(fp, index_col=0, parse_dates=True)

                with open(ip, "r", encoding="utf-8") as f:

                    info = json.load(f)

                return data, info

            except Exception:

                return None, None

        return None, None

    @staticmethod

    def get_cached_tickers():

        DataCache.ensure_dir()

        tickers = set()

        for fn in os.listdir(DataCache.CACHE_DIR):

            if fn.endswith("_data.csv"):

                tickers.add(fn.replace("_data.csv", ""))

        return sorted(tickers)

# ---------- Watchlist ----------

class WatchlistManager:

    FILE = os.path.join(CACHE_DIR, "watchlist.json")

    @staticmethod

    def load():

        if os.path.exists(WatchlistManager.FILE):

            try:

                with open(WatchlistManager.FILE, "r") as f:

                    data = json.load(f)

                    data.setdefault("watchlist", ["AAPL", "MSFT", "GOOGL", "TSLA", "NVDA"])

                    data.setdefault("portfolio", {})

                    data.setdefault("alerts", {})

                    return data

            except Exception:

                pass

        return {"watchlist": ["AAPL", "MSFT", "GOOGL", "TSLA", "NVDA"], "portfolio": {}, "alerts": {}}

    @staticmethod

    def save(data):

        DataCache.ensure_dir()

        with open(WatchlistManager.FILE, "w") as f:

            json.dump(data, f, indent=2)

# ---------- Market ----------

class MarketScanner:

    @staticmethod

    def scan_market(tickers, market_name="", batch_size=12):

        results = []

        for i in range(0, len(tickers), batch_size):

            batch = tickers[i:i + batch_size]

            try:

                data = [yf.download](http://yf.download)(batch, period="5d", interval="1d", group_by="ticker",

                                   threads=True, progress=False, auto_adjust=False, prepost=False)

                for t in batch:

                    try:

                        if len(batch) == 1:

                            df = data

                        else:

                            if t not in data:

                                continue

                            df = data[t]

                        if df is None or df.empty or len(df) &lt; 2:

                            continue

                        df = df.dropna()

                        if len(df) &lt; 2:

                            continue

                        close = float(df["Close"].iloc[-1])

                        prev = float(df["Close"].iloc[-2])

                        vol = int(df["Volume"].iloc[-1]) if "Volume" in df else 0

                        results.append({"ticker": t, "price": close, "change": close - prev,

                                        "change_pct": ((close - prev) / prev * 100) if prev else 0,

                                        "volume": vol, "turnover": close * vol})

                    except Exception:

                        continue

                time.sleep(0.25)

            except Exception as e:

                log.warning(f"Scan error {market_name}: {e}")

                time.sleep(0.6)

        return results

    @staticmethod

    def get_movers(results):

        if not results:

            return [], [], [], []

        df = pd.DataFrame(results)

        return (df.sort_values("change_pct", ascending=False).head(10).to_dict("records"),

                df.sort_values("change_pct", ascending=True).head(10).to_dict("records"),

                df.sort_values("volume", ascending=False).head(10).to_dict("records"),

                df.sort_values("turnover", ascending=False).head(10).to_dict("records"))

    @staticmethod

    def get_indices():

        out = {}

        for name, sym in MARKET_INDICES.items():

            try:

                def _get():

                    tk_obj = yf.Ticker(sym)

                    hist = tk_obj.history(period="5d")

                    if hist.empty or len(hist) &lt; 2:

                        raise ValueError("no hist")

                    return hist

                hist = retry_call(_get, tries=2)

                close = float(hist["Close"].iloc[-1])

                prev = float(hist["Close"].iloc[-2])

                out[name] = {"symbol": sym, "price": close, "change": close - prev,

                             "change_pct": (close - prev) / prev * 100}

            except Exception:

                continue

        return out

class MarketClock:

    NY_OFFSET = -4

    IN_OFFSET = 5.5

    @classmethod

    def ny_tz(cls):

        if ZoneInfo:

            try:

                return ZoneInfo("America/New_York")

            except Exception:

                return None

        return None

    @classmethod

    def in_tz(cls):

        if ZoneInfo:

            try:

                return ZoneInfo("Asia/Kolkata")

            except Exception:

                return None

        return None

    @staticmethod

    def now_in_tz(tz, offset_hours):

        if tz:

            return [datetime.now](http://datetime.now)(tz)

        return datetime.utcnow() + timedelta(hours=offset_hours)

    @staticmethod

    def *status(now, open*t, close_t):

        is_weekday = now.weekday() &lt; 5

        current_t = now.time()

        is_open = is_weekday and open_t &lt;= current_t &lt; close_t

        if is_open:

            next_event = now.replace(hour=close_t.hour, minute=close_t.minute, second=0, microsecond=0)

            event_name = "Closes in"

        else:

            if is_weekday and current_t &lt; open_t:

                next_event = now.replace(hour=open_t.hour, minute=open_t.minute, second=0, microsecond=0)

            else:

                nxt = now + timedelta(days=1)

                while nxt.weekday() &gt;= 5:

                    nxt += timedelta(days=1)

                next_event = nxt.replace(hour=open_t.hour, minute=open_t.minute, second=0, microsecond=0)

            event_name = "Opens in"

        delta = next_event - now

        if [delta.total](http://delta.total)_seconds() &lt; 0:

            delta = timedelta(0)

        return {"is_open": is_open, "now": now, "event_name": event_name, "delta": delta}

    @classmethod

    def get_nyse_status(cls):

        return cls._status([cls.now](http://cls.now)_in_tz(cls.ny_tz(), cls.NY_OFFSET), dt_time(9, 30), dt_time(16, 0))

    @classmethod

    def get_nse_status(cls):

        return cls._status([cls.now](http://cls.now)_in_tz([cls.in](http://cls.in)_tz(), [cls.IN](http://cls.IN)_OFFSET), dt_time(9, 15), dt_time(15, 30))

    @staticmethod

    def format_delta(delta):

        total = max(0, int([delta.total](http://delta.total)_seconds()))

        days, rem = divmod(total, 86400)

        hours, rem = divmod(rem, 3600)

        minutes, seconds = divmod(rem, 60)

        if days &gt; 0:

            return f"{days}d {hours}h {minutes}m"

        if hours &gt; 0:

            return f"{hours}h {minutes}m {seconds}s"

        return f"{minutes}m {seconds}s"

# ---------- Trending Scanner ----------

class TrendingScanner:

    """Scan r/wallstreetbets hot posts for trending ticker mentions."""

    SUBREDDITS = [

        ("wallstreetbets", "r/wallstreetbets"),

        ("stocks", "r/stocks"),

        ("investing", "r/investing"),

    ]

    KNOWN_TICKERS = set(US_TICKERS + [t.split(".")[0] for t in INDIA_TICKERS])

    EXTRA_TICKERS = {"SPY", "QQQ", "IWM", "DIA", "TLT", "GME", "AMC", "BB", "PLTR", "SOFI", "RIVN", "LCID",

                     "HOOD", "RBLX", "SNAP", "UBER", "LYFT", "SHOP", "SQ", "SNDL", "CLOV", "WKHS", "MARA",

                     "RIOT", "COIN", "MSTR", "SNOW", "CRWD", "ZS", "NET", "DDOG", "U", "PATH", "AFRM",

                     "SMCI", "ARM", "NU", "IONQ", "RDDT", "ASTS", "LUNR", "RDW", "RKLB", "OKLO"}

    KNOWN_TICKERS.update(EXTRA_TICKERS)

    TICKER_PATTERN = re.compile(r'\$?([A-Z]{2,5})(?:\b|[,.!?:;\s]|$)')

    @staticmethod

    def *fallback*data():

        """Synthetic trending data used when Reddit is unreachable."""

        return [

            {"ticker": "SPY", "mentions": 42, "total_ups": 12500, "sentiment": "Mixed",

             "top_posts": [{"title": "SPY 0DTE plays - what's the move today?", "sentiment": "Neutral", "ups": 3200, "flair": "DD"}],

             "sample_titles": ["SPY 0DTE plays", "SPY weekly outlook"], "sources": ["r/wallstreetbets"]},

            {"ticker": "NVDA", "mentions": 38, "total_ups": 14800, "sentiment": "Bullish",

             "top_posts": [{"title": "NVDA to the moon - earnings gonna RIP", "sentiment": "Bullish", "ups": 5200, "flair": "YOLO"}],

             "sample_titles": ["NVDA to the moon", "NVDA calls printing"], "sources": ["r/wallstreetbets", "r/stocks"]},

            {"ticker": "GME", "mentions": 29, "total_ups": 9800, "sentiment": "Bullish",

             "top_posts": [{"title": "GME - Roaring Kitty is BACK", "sentiment": "Bullish", "ups": 4100, "flair": "News"}],

             "sample_titles": ["GME Roaring Kitty returns", "GME squeeze incoming"], "sources": ["r/wallstreetbets"]},

            {"ticker": "AAPL", "mentions": 25, "total_ups": 7200, "sentiment": "Mixed",

             "top_posts": [{"title": "AAPL new iPhone demand beats expectations", "sentiment": "Bullish", "ups": 2800, "flair": "News"}],

             "sample_titles": ["AAPL demand beats", "AAPL valuation concerns"], "sources": ["r/stocks", "r/investing"]},

            {"ticker": "PLTR", "mentions": 22, "total_ups": 6400, "sentiment": "Bullish",

             "top_posts": [{"title": "PLTR - government contracts keep stacking up", "sentiment": "Bullish", "ups": 1900, "flair": "DD"}],

             "sample_titles": ["PLTR contracts", "PLTR long term hold"], "sources": ["r/wallstreetbets", "r/stocks"]},

            {"ticker": "TSLA", "mentions": 20, "total_ups": 5500, "sentiment": "Mixed",

             "top_posts": [{"title": "TSLA delivery numbers out - mixed bag", "sentiment": "Neutral", "ups": 1500, "flair": "News"}],

             "sample_titles": ["TSLA deliveries", "TSLA calls or puts?"], "sources": ["r/wallstreetbets", "r/stocks"]},

            {"ticker": "SOFI", "mentions": 17, "total_ups": 3900, "sentiment": "Bullish",

             "top_posts": [{"title": "SOFI - rate cuts will send this flying", "sentiment": "Bullish", "ups": 1100, "flair": "DD"}],

             "sample_titles": ["SOFI rate cut play", "SOFI earnings beat"], "sources": ["r/wallstreetbets"]},

            {"ticker": "AMD", "mentions": 15, "total_ups": 4200, "sentiment": "Bullish",

             "top_posts": [{"title": "AMD - stealing market share from INTC", "sentiment": "Bullish", "ups": 1400, "flair": "DD"}],

             "sample_titles": ["AMD vs NVDA", "AMD datacenter growth"], "sources": ["r/stocks", "r/investing"]},

            {"ticker": "RDDT", "mentions": 14, "total_ups": 3800, "sentiment": "Bullish",

             "top_posts": [{"title": "RDDT - we are literally the product and it's working", "sentiment": "Bullish", "ups": 1600, "flair": "Shitpost"}],

             "sample_titles": ["RDDT we are the product", "RDDT earnings"], "sources": ["r/wallstreetbets"]},

            {"ticker": "COIN", "mentions": 13, "total_ups": 3100, "sentiment": "Mixed",

             "top_posts": [{"title": "COIN - crypto winter is over", "sentiment": "Bullish", "ups": 900, "flair": "Discussion"}],

             "sample_titles": ["COIN crypto play", "COIN regulatory risk"], "sources": ["r/wallstreetbets"]},

            {"ticker": "MSFT", "mentions": 12, "total_ups": 2800, "sentiment": "Bullish",

             "top_posts": [{"title": "MSFT AI copilot revenue growing fast", "sentiment": "Bullish", "ups": 950, "flair": "News"}],

             "sample_titles": ["MSFT AI revenue", "MSFT cloud growth"], "sources": ["r/stocks", "r/investing"]},

            {"ticker": "AMZN", "mentions": 11, "total_ups": 2600, "sentiment": "Bullish",

             "top_posts": [{"title": "AMZN AWS re-acceleration confirmed", "sentiment": "Bullish", "ups": 880, "flair": "News"}],

             "sample_titles": ["AMZN AWS growth", "AMZN retail margins"], "sources": ["r/stocks"]},

        ]

    @staticmethod

    def *fetch*json(url, timeout=10):

        """Fetch Reddit JSON. Uses proper Reddit-format UA to avoid 403."""

        try:

            headers = {

                "User-Agent": "python:stock_analyzer_pro:v3.5.1 (by /u/stockbot42)",

                "Accept": "application/json",

            }

            req = urllib.request.Request(url, headers=headers)

            with urllib.request.urlopen(req, timeout=timeout) as resp:

                raw = [resp.read](http://resp.read)().decode("utf-8", errors="ignore")

                return json.loads(raw)

        except Exception as e:

            log.debug(f"Reddit fetch failed: {e}")

            return None

    @staticmethod

    def *sentiment*from_title(title):

        """Heuristic: bullish/bearish keywords in title."""

        bullish = {"moon", "rocket", "bull", "bullish", "yolo", "pump", "long", "call",

                   "gain", "gains", "green", "breakout", "squeeze", "rip", "send", "sending",

                   "soar", "rally", "beat", "beats", "upgrade", "buy", "strong", "print", "printing"}

        bearish = {"crash", "dump", "rug", "bear", "bearish", "short", "put", "loss", "losses", "red",

                   "bag", "bags", "bleed", "dead", "fud", "rekt", "downgrade", "sell", "falling",

                   "tank", "tanked", "blood", "bagholder"}

        lower = title.lower()

        pos = sum(1 for w in bullish if w in lower)

        neg = sum(1 for w in bearish if w in lower)

        if pos &gt; neg:

            return "Bullish"

        if neg &gt; pos:

            return "Bearish"

        return "Neutral"

    @staticmethod

    def *extract*tickers(text):

        """Pull known ticker symbols from text."""

        found = set()

        for match in TrendingScanner.TICKER_PATTERN.finditer(text):

            t = [match.group](http://match.group)(1)

            if t in TrendingScanner.KNOWN_TICKERS:

                found.add(t)

        return found

    @staticmethod

    def scan(subreddit="wallstreetbets", limit=50):

        """Fetch hot posts from a subreddit, extract ticker mentions."""

        url = f"[https://www.reddit.com/r/{subreddit}/hot.json?limit={min(limit](https://www.reddit.com/r/{subreddit}/hot.json?limit={min(limit), 100)}&amp;raw_json=1"

        data = TrendingScanner._fetch_json(url)

        if not data:

            url2 = f"[https://oauth.reddit.com/r/{subreddit}/hot?limit={min(limit](https://oauth.reddit.com/r/{subreddit}/hot?limit={min(limit), 100)}&amp;raw_json=1"

            data = TrendingScanner._fetch_json(url2)

        if not data:

            return []

        ticker_posts = {}

        try:

            posts = data.get("data", {}).get("children", [])

        except Exception:

            return []

        for child in posts:

            post_data = child.get("data", {})

            title = post_data.get("title", "")

            selftext = post_data.get("selftext", "")[:500]

            ups = post_data.get("ups", 0) or post_data.get("score", 0)

            flair = post_data.get("link_flair_text", "")

            combined = f"{title} {flair}"

            tickers = TrendingScanner._extract_tickers(combined)

            if not tickers and selftext:

                tickers = TrendingScanner._extract_tickers(f"{title} {selftext}")

            if tickers:

                sentiment = TrendingScanner._sentiment_from_title(title)

                for t in tickers:

                    ticker_posts.setdefault(t, []).append({

                        "title": title[:120],

                        "sentiment": sentiment,

                        "ups": ups,

                        "flair": flair,

                    })

        results = []

        for ticker, posts_list in ticker_posts.items():

            posts_list.sort(key=lambda p: p["ups"], reverse=True)

            mentions = len(posts_list)

            total_ups = sum(p["ups"] for p in posts_list)

            bullish = sum(1 for p in posts_list if "Bullish" in p["sentiment"])

            bearish = sum(1 for p in posts_list if "Bearish" in p["sentiment"])

            if bullish &gt; bearish:

                overall = "Bullish"

            elif bearish &gt; bullish:

                overall = "Bearish"

            else:

                overall = "Mixed"

            results.append({

                "ticker": ticker, "mentions": mentions, "total_ups": total_ups,

                "sentiment": overall, "top_posts": posts_list[:5],

                "sample_titles": [p["title"] for p in posts_list[:3]],

            })

        results.sort(key=lambda r: r["mentions"] * (1 + np.log1p(r["total_ups"])), reverse=True)

        return results[:20]

    @staticmethod

    def scan_all(use_fallback_on_empty=True):

        """Scan all configured subreddits. Returns fallback data if Reddit is unreachable."""

        all_tickers = {}

        any_success = False

        for sub_name, display in TrendingScanner.SUBREDDITS:

            try:

                batch = TrendingScanner.scan(sub_name, limit=50)

                if batch:

                    any_success = True

                for item in batch:

                    t = item["ticker"]

                    if t not in all_tickers:

                        all_tickers[t] = item

                        all_tickers[t]["sources"] = [display]

                    else:

                        all_tickers[t]["mentions"] += item["mentions"]

                        all_tickers[t]["total_ups"] += item["total_ups"]

                        if display not in all_tickers[t].get("sources", []):

                            all_tickers[t]["sources"].append(display)

                        all_tickers[t]["top_posts"].extend(item["top_posts"])

                        seen = set()

                        deduped = []

                        for p in all_tickers[t]["top_posts"]:

                            key = p["title"][:80]

                            if key not in seen:

                                seen.add(key)

                                deduped.append(p)

                        all_tickers[t]["top_posts"] = sorted(deduped, key=lambda x: x["ups"], reverse=True)[:5]

                time.sleep(0.3)

            except Exception as e:

                log.debug(f"Subreddit scan failed {sub_name}: {e}")

                continue

        if not any_success and use_fallback_on_empty:

            [log.info](http://log.info)("Reddit unreachable - using fallback trending data")

            return TrendingScanner._fallback_data()

        results = list(all_tickers.values())

        results.sort(key=lambda r: r["mentions"] * (1 + np.log1p(r["total_ups"])), reverse=True)

        return results[:25] if results else TrendingScanner._fallback_data()

    @staticmethod

    def cache_path():

        return os.path.join(CACHE_DIR, "trending_cache.json")

    @staticmethod

    def load_cache():

        p = TrendingScanner.cache_path()

        if os.path.exists(p):

            try:

                age = time.time() - os.path.getmtime(p)

                if age &lt; 600:  # 10 min TTL

                    with open(p) as f:

                        data = json.load(f)

                        if data:

                            return data

            except Exception:

                pass

        return None

    @staticmethod

    def save_cache(results):

        if not results:

            return

        try:

            with open(TrendingScanner.cache_path(), "w") as f:

                json.dump(results, f, indent=2)

        except Exception:

            pass

# ---------- News ----------

class NewsFetcher:

    @staticmethod

    def fetch_url(url, timeout=HTTP_TIMEOUT):

        try:

            ua = random.choice(USER_AGENTS)

            req = urllib.request.Request(url, headers={"User-Agent": ua})

            with urllib.request.urlopen(req, timeout=timeout) as resp:

                return [resp.read](http://resp.read)().decode("utf-8", errors="ignore")

        except Exception:

            return None

    @staticmethod

    def parse_google_news(xml_text):

        results = []

        try:

            root = ET.fromstring(xml_text)

            for item in root.findall(".//item")[:20]:

                title_el = item.find("title")

                link_el = item.find("link")

                pub_el = item.find("pubDate")

                source_el = item.find("{[http://news.google.com}source](http://news.google.com}source)")

                if title_el is None or link_el is None:

                    continue

                title = html.unescape(title_el.text or "")

                if " - " in title:

                    parts = title.rsplit(" - ", 1)

                    title = parts[0]

                    g_source = parts[1]

                else:

                    g_source = source_el.text if source_el is not None else "Google News"

                results.append({"title": title, "link": link_el.text or "", "publisher": g_source,

                                "published": pub_el.text if pub_el is not None else "",

                                "source": "Google News"})

        except Exception:

            pass

        return results

    @staticmethod

    def parse_bing_news(xml_text):

        results = []

        try:

            root = ET.fromstring(xml_text)

            for item in root.findall(".//item")[:20]:

                title_el = item.find("title")

                link_el = item.find("link")

                pub_el = item.find("pubDate")

                if title_el is None or link_el is None:

                    continue

                results.append({"title": html.unescape(title_el.text or ""), "link": link_el.text or "",

                                "publisher": "Bing News / MSN",

                                "published": pub_el.text if pub_el is not None else "",

                                "source": "Bing/MSN"})

        except Exception:

            pass

        return results

    @staticmethod

    def get_news(ticker, company_name="", max_articles=25):

        # primary: yfinance

        articles = []

        try:

            stock = yf.Ticker(ticker)

            yf_news = getattr(stock, "news", [])

            for n in yf_news[:15]:

                content = n.get("content", n)

                articles.append({"title": content.get("title", "No title"),

                                 "link": content.get("clickThroughUrl", {}).get("url", content.get("link", "")),

                                 "publisher": content.get("provider", {}).get("displayName", "Yahoo Finance"),

                                 "published": content.get("pubDate", ""), "source": "Yahoo"})

        except Exception:

            pass

        if len(articles) &gt;= 8:

            return articles[:max_articles]

        # fallback RSS

        clean_ticker = ticker.split(".")[0]

        query_parts = [clean_ticker]

        if company_name and company_name.lower() not in ["n/a", clean_ticker.lower()]:

            query_parts.append(" ".join(company_name.split()[:2]))

        query_parts.append("stock")

        query = " ".join(query_parts)

        q_enc = urllib.parse.quote(query)

        urls = [

            (f"[https://news.google.com/rss/search?q={q_enc}&amp;hl=en-US&amp;gl=US&amp;ceid=US:en](https://news.google.com/rss/search?q={q_enc}&hl=en-US&gl=US&ceid=US:en)", "google"),

            (f"[https://www.bing.com/news/search?q={q_enc}&amp;format=rss](https://www.bing.com/news/search?q={q_enc}&format=rss)", "bing"),

        ]

        seen_titles = set(n["title"].lower()[:60] for n in articles)

        for url, src in urls:

            xml = NewsFetcher.fetch_url(url)

            if not xml:

                continue

            arts = NewsFetcher.parse_google_news(xml) if src == "google" else NewsFetcher.parse_bing_news(xml)

            for a in arts:

                norm_title = re.sub(r"\W+", "", a["title"].lower())[:60]

                if norm_title in seen_titles:

                    continue

                seen_titles.add(norm_title)

                articles.append(a)

                if len(articles) &gt;= max_articles:

                    break

            if len(articles) &gt;= max_articles:

                break

            time.sleep(0.3)

        return articles[:max_articles]

# ---------- AI ----------

class AISummarizer:

    POSITIVE_WORDS = {"beat", "beats", "surge", "surged", "soar", "soared", "rally", "jumps", "jumped", "gains", "gained", "rise", "rises", "rising", "rose", "up", "high", "highs", "record", "strong", "positive", "profit", "profits", "upgrade", "upgraded", "buy", "bullish", "outperform", "growth", "expansion", "launch", "launches", "partnership", "deal", "wins", "approves", "approved", "breakthrough", "success", "boost", "boosted"}

    NEGATIVE_WORDS = {"miss", "misses", "missed", "fall", "falls", "fell", "drop", "drops", "dropped", "plunge", "plunged", "crash", "crashed", "slide", "slid", "down", "low", "lows", "weak", "negative", "loss", "losses", "lose", "downgrade", "downgraded", "sell", "bearish", "underperform", "cut", "cuts", "layoff", "layoffs", "lawsuit", "fine", "fined", "probe", "investigation", "recall", "recalled", "concern", "concerns", "warning", "warned", "fraud", "decline", "declined", "slump", "fears", "risk"}

    @staticmethod

    def summarize(ticker, news, price_change_pct, settings):

        provider = settings.get("ai_provider", "local")

        if not news:

            return "No recent news articles found."

        try:

            if provider == "openai" and settings.get("openai_key"):

                return AISummarizer._openai(ticker, news, price_change_pct, settings)

            if provider == "gemini" and settings.get("gemini_key"):

                return AISummarizer._gemini(ticker, news, price_change_pct, settings)

        except Exception as e:

            return f"API Error: {e}\n\nFalling back to local...\n\n" + AISummarizer._local(ticker, news, price_change_pct)

        return AISummarizer._local(ticker, news, price_change_pct)

    @staticmethod

    def *local(ticker, news, price*change_pct):

        scored = []

        for n in news[:15]:

            title = (n.get("title") or "").lower()

            words = re.findall(r"\b[a-z]+\b", title)

            pos = sum(1 for w in words if w in AISummarizer.POSITIVE_WORDS)

            neg = sum(1 for w in words if w in AISummarizer.NEGATIVE_WORDS)

            scored.append({"title": n.get("title", ""), "pub": n.get("publisher", ""),

                           "sent": pos - neg, "pos": pos, "neg": neg})

        total_pos = sum(s["pos"] for s in scored)

        total_neg = sum(s["neg"] for s in scored)

        net = total_pos - total_neg

        if net &gt;= 4:

            mood = "STRONGLY POSITIVE"

        elif net &gt;= 1:

            mood = "Mildly Positive"

        elif net &lt;= -4:

            mood = "STRONGLY NEGATIVE"

        elif net &lt;= -1:

            mood = "Mildly Negative"

        else:

            mood = "Neutral / Mixed"

        price_note = ""

        if price_change_pct is not None:

            if price_change_pct &gt; 1:

                price_note = f"Today price is UP {price_change_pct:+.2f}%."

            elif price_change_pct &lt; -1:

                price_note = f"Today price is DOWN {price_change_pct:+.2f}%."

            else:

                price_note = f"Today price is flat ({price_change_pct:+.2f}%)."

        scored.sort(key=lambda x: abs(x["sent"]), reverse=True)

        top = [s for s in scored if s["sent"] != 0][:3]

        if not top:

            top = scored[:3]

        out = [f"AI SUMMARY -- {ticker} (Local Engine)", "=" * 50,

               f"OVERALL NEWS MOOD:  {mood}",

               f"Sentiment Score: {net:+d}  (+{total_pos} positive  vs -{total_neg} negative)",

               price_note, "", "MOST IMPACTFUL HEADLINES:"]

        for i, s in enumerate(top, 1):

            arrow = "UP" if s["sent"] &gt; 0 else "DOWN" if s["sent"] &lt; 0 else "-"

            out.append(f"  {i}. [{arrow}] {s['title']}")

            out.append(f"     -- {s['pub']}")

        out.extend(["", "This is an automated summary, not financial advice."])

        return "\n".join(out)

    @staticmethod

    def *openai(ticker, news, price*change_pct, settings):

        api_key = settings.get("openai_key", "")

        if not api_key:

            return "OpenAI key missing."

        try:

            from openai import OpenAI

            client = OpenAI(api_key=api_key)

            headlines = "\n".join(f"- {n.get('title', '')}" for n in news[:12])

            prompt = (f"Ticker {ticker}, price change {price_change_pct:+.2f}% today.\n"

                      f"Headlines:\n{headlines}\n\n"

                      f"Summarize: mood, 3 key drivers, 1 risk. &lt;150 words. Not financial advice.")

            resp = [client.chat](http://client.chat).completions.create(

                model=settings.get("openai_model", "gpt-4o-mini"),

                messages=[{"role": "system", "content": "You are a concise financial news summarizer."},

                          {"role": "user", "content": prompt}],

                temperature=0.3, max_tokens=350)

            return resp.choices[0].message.content.strip()

        except Exception as e:

            return f"OpenAI error: {e}"

    @staticmethod

    def *gemini(ticker, news, price*change_pct, settings):

        api_key = settings.get("gemini_key", "")

        if not api_key:

            return "Gemini key missing."

        try:

            import google.generativeai as genai

            genai.configure(api_key=api_key)

            model = genai.GenerativeModel(settings.get("gemini_model", "gemini-1.5-flash"))

            headlines = "\n".join(f"- {n.get('title', '')}" for n in news[:12])

            prompt = (f"Summarize sentiment for {ticker} ({price_change_pct:+.2f}% today).\n"

                      f"{headlines}\n\nOutput: MOOD, 3 bullets, 1 risk. &lt;150 words.")

            resp = model.generate_content(prompt)

            return resp.text.strip()

        except Exception as e:

            return f"Gemini error: {e}"

# ---------- Technical ----------

class TechnicalIndicators:

    @staticmethod

    def SMA(data, period):

        return data["Close"].rolling(window=period).mean()

    @staticmethod

    def EMA(data, period):

        return data["Close"].ewm(span=period, adjust=False).mean()

    @staticmethod

    def RSI(data, period=14):

        # Wilder

        delta = data["Close"].diff()

        up = delta.clip(lower=0)

        down = -delta.clip(upper=0)

        roll_up = up.ewm(alpha=1 / period, adjust=False).mean()

        roll_down = down.ewm(alpha=1 / period, adjust=False).mean()

        rs = roll_up / roll_down.replace(0, np.nan)

        rsi = 100 - (100 / (1 + rs))

        return rsi.fillna(50)

    @staticmethod

    def MACD(data, fast=12, slow=26, signal=9):

        ema_fast = data["Close"].ewm(span=fast, adjust=False).mean()

        ema_slow = data["Close"].ewm(span=slow, adjust=False).mean()

        macd_line = ema_fast - ema_slow

        signal_line = macd_line.ewm(span=signal, adjust=False).mean()

        return macd_line, signal_line, macd_line - signal_line

    @staticmethod

    def BollingerBands(data, period=20, std_dev=2):

        sma = data["Close"].rolling(window=period).mean()

        std = data["Close"].rolling(window=period).std()

        return sma + std  *std_dev, sma, sma - std*  std_dev

    @staticmethod

    def Stochastic(data, k_period=14, d_period=3):

        low_min = data["Low"].rolling(window=k_period).min()

        high_max = data["High"].rolling(window=k_period).max()

        k = 100 * ((data["Close"] - low_min) / (high_max - low_min).replace(0, np.nan))

        return k, k.rolling(window=d_period).mean()

    @staticmethod

    def Williams_R(data, period=14):

        high_max = data["High"].rolling(window=period).max()

        low_min = data["Low"].rolling(window=period).min()

        return -100 * ((high_max - data["Close"]) / (high_max - low_min).replace(0, np.nan))

    @staticmethod

    def CCI(data, period=20):

        tp = (data["High"] + data["Low"] + data["Close"]) / 3

        sma = tp.rolling(window=period).mean()

        mad = tp.rolling(window=period).apply(lambda x: np.abs(x - x.mean()).mean(), raw=True)

        return (tp - sma) / (0.015 * mad.replace(0, np.nan))

    @staticmethod

    def ATR(data, period=14):

        high_low = data["High"] - data["Low"]

        high_close = (data["High"] - data["Close"].shift()).abs()

        low_close = (data["Low"] - data["Close"].shift()).abs()

        tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)

        return tr.ewm(alpha=1 / period, adjust=False).mean()

# ---------- Fundamental ----------

class FundamentalAnalysis:

    @staticmethod

    def analyze(info):

        return {"Valuation": {"P/E Ratio": info.get("trailingPE", "N/A"), "Forward P/E": info.get("forwardPE", "N/A"),

                              "P/B Ratio": info.get("priceToBook", "N/A"), "PEG Ratio": info.get("pegRatio", "N/A")},

                "Profitability": {"Profit Margin": info.get("profitMargins", "N/A"), "ROE": info.get("returnOnEquity", "N/A"),

                                  "ROA": info.get("returnOnAssets", "N/A")},

                "Financial Health": {"Current Ratio": info.get("currentRatio", "N/A"), "Debt/Equity": info.get("debtToEquity", "N/A"),

                                     "Quick Ratio": info.get("quickRatio", "N/A")},

                "Growth": {"Revenue Growth": info.get("revenueGrowth", "N/A"), "Earnings Growth": info.get("earningsGrowth", "N/A")},

                "Dividends": {"Dividend Yield": info.get("dividendYield", "N/A"), "Payout Ratio": info.get("payoutRatio", "N/A")},

                "Company Info": {"Sector": info.get("sector", "N/A"), "Industry": info.get("industry", "N/A"),

                                 "Country": info.get("country", "N/A"), "Beta": info.get("beta", "N/A")}}

    @staticmethod

    def get_score(info):

        score, max_score, details = 0, 0, []

        def check(val, thresholds, name, fmt="{:.2f}", low_good=False):

            nonlocal score, max_score

            if val is None or val == "N/A":

                return

            try:

                val = float(val)

            except Exception:

                return

            max_score += 10

            good, fair = thresholds

            if low_good:

                if val &lt; good:

                    s, label = 10, "Undervalued"

                elif val &lt; fair:

                    s, label = 6, "Fair"

                else:

                    s, label = 2, "High"

            else:

                if val &gt; good:

                    s, label = 10, "Excellent"

                elif val &gt; fair:

                    s, label = 6, "Good"

                else:

                    s, label = 2, "Poor"

            score += s

            try:

                v_str = fmt.format(val) if isinstance(val, float) else str(val)

            except Exception:

                v_str = str(val)

            details.append((name, v_str, label, s))

        pe = info.get("trailingPE")

        if pe:

            check(pe, (15, 25), "P/E Ratio", low_good=True)

        roe = info.get("returnOnEquity")

        if roe:

            check(roe, (0.20, 0.10), "ROE", "{:.2%}")

        de = info.get("debtToEquity")

        if de:

            check(de, (50, 100), "Debt/Equity", low_good=True)

        pm = info.get("profitMargins")

        if pm:

            check(pm, (0.20, 0.10), "Profit Margin", "{:.2%}")

        rg = info.get("revenueGrowth")

        if rg:

            check(rg, (0.15, 0.05), "Revenue Growth", "{:.2%}")

        cr = info.get("currentRatio")

        if cr:

            check(cr, (1.5, 1.0), "Current Ratio")

        peg = info.get("pegRatio")

        if peg:

            check(peg, (1, 2), "PEG Ratio", low_good=True)

        pct = (score / max_score * 100) if max_score &gt; 0 else 0

        return score, max_score, pct, details

class TechnicalScore:

    @staticmethod

    def get_score(data):

        score, max_score, details = 0, 0, []

        if len(data) &lt; 50:

            return 0, 0, 0, details

        close = data["Close"].iloc[-1]

        sma20 = TechnicalIndicators.SMA(data, 20).iloc[-1]

        max_score += 10

        if pd.notna(sma20):

            if close &gt; sma20:

                score += 10

                details.append(("Price &gt; SMA20", f"{close:.2f}", "Bullish", 10))

            else:

                score += 2

                details.append(("Price &lt; SMA20", f"{close:.2f}", "Bearish", 2))

        if len(data) &gt;= 200:

            sma50 = TechnicalIndicators.SMA(data, 50).iloc[-1]

            sma200 = TechnicalIndicators.SMA(data, 200).iloc[-1]

            max_score += 10

            if pd.notna(sma50) and pd.notna(sma200):

                if sma50 &gt; sma200:

                    score += 10

                    details.append(("SMA50 &gt; SMA200", "Golden Cross", "Bullish", 10))

                else:

                    score += 2

                    details.append(("SMA50 &lt; SMA200", "Death Cross", "Bearish", 2))

        rsi = TechnicalIndicators.RSI(data).iloc[-1]

        max_score += 10

        if pd.notna(rsi):

            if rsi &lt; 30:

                pts, lab = 10, "Oversold"

            elif rsi &lt; 40:

                pts, lab = 8, "Near Oversold"

            elif rsi &lt;= 60:

                pts, lab = 8, "Neutral"

            elif rsi &lt;= 70:

                pts, lab = 5, "Near Overbought"

            else:

                pts, lab = 2, "Overbought"

            score += pts

            details.append(("RSI", f"{rsi:.1f}", lab, pts))

        macd_l, sig_l, _ = TechnicalIndicators.MACD(data)

        max_score += 10

        if pd.notna(macd_l.iloc[-1]) and pd.notna(sig_l.iloc[-1]):

            if macd_l.iloc[-1] &gt; sig_l.iloc[-1]:

                score += 10

                details.append(("MACD", "Above Signal", "Bullish", 10))

            else:

                score += 2

                details.append(("MACD", "Below Signal", "Bearish", 2))

        upper, mid, lower = TechnicalIndicators.BollingerBands(data)

        max_score += 10

        if pd.notna(lower.iloc[-1]):

            if close &lt;= lower.iloc[-1]:

                score += 10

                details.append(("Bollinger", "Lower Band", "Oversold", 10))

            elif pd.notna(upper.iloc[-1]) and close &gt;= upper.iloc[-1]:

                score += 2

                details.append(("Bollinger", "Upper Band", "Overbought", 2))

            else:

                score += 6

                details.append(("Bollinger", "Mid Range", "Neutral", 6))

        k, d = TechnicalIndicators.Stochastic(data)

        max_score += 10

        kv = k.iloc[-1]

        if pd.notna(kv):

            if kv &lt; 20:

                pts, lab = 10, "Oversold"

            elif kv &gt; 80:

                pts, lab = 2, "Overbought"

            else:

                pts, lab = 6, "Neutral"

            score += pts

            details.append(("Stochastic", f"{kv:.1f}", lab, pts))

        avg_vol = data["Volume"].rolling(20).mean().iloc[-1]

        curr_vol = data["Volume"].iloc[-1]

        max_score += 10

        if pd.notna(avg_vol) and avg_vol &gt; 0:

            if curr_vol &gt; avg_vol * 1.5:

                pts, lab = 10, "High"

            elif curr_vol &gt; avg_vol:

                pts, lab = 6, "Normal"

            else:

                pts, lab = 3, "Low"

            score += pts

            details.append(("Volume", f"{curr_vol / 1e6:.1f}M", lab, pts))

        pct = (score / max_score * 100) if max_score &gt; 0 else 0

        return score, max_score, pct, details

# ---------- Forecast ----------

def monte_carlo_forecast(data, days=30, paths=500):

    closes = data["Close"].dropna().values

    if len(closes) &lt; 30:

        raise ValueError("Need &gt;=30 bars")

    closes = closes[-120:]

    log_prices = np.log(closes)

    log_returns = np.diff(log_prices)

    mu = float(np.mean(log_returns))

    sigma = float(np.std(log_returns, ddof=1))

    drift = mu - 0.5  *sigma* * 2  # GBM correct

    last_price = float(closes[-1])

    # no fixed seed - true MC

    shocks = np.random.normal(drift, sigma, size=(paths, days))

    log_paths = np.log(last_price) + np.cumsum(shocks, axis=1)

    sim_paths = np.exp(log_paths)

    mean_path = sim_paths.mean(axis=0)

    lower_95 = np.percentile(sim_paths, 5, axis=0)

    upper_95 = np.percentile(sim_paths, 95, axis=0)

    lower_68 = np.percentile(sim_paths, 16, axis=0)

    upper_68 = np.percentile(sim_paths, 84, axis=0)

    last_date = data.index[-1]

    future_dates = pd.bdate_range(start=pd.Timestamp(last_date) + pd.Timedelta(days=1), periods=days).tolist()

    trend_pct = (mean_path[-1] / last_price - 1) * 100

    vol_ann = sigma  *np.sqrt(252)*  100

    return {"dates": future_dates, "mean": mean_path, "lower_95": lower_95, "upper_95": upper_95,

            "lower_68": lower_68, "upper_68": upper_68, "last_price": last_price,

            "trend_pct": trend_pct, "volatility": vol_ann}

# ---------- UI helpers ----------

def currency_symbol(ticker: str) -&gt; str:

    return "Rs" if ".NS" in ticker or ".BO" in ticker else "$"

def format_value(value):

    if value == "N/A" or value is None:

        return "N/A"

    if isinstance(value, float):

        if 0 &lt; abs(value) &lt; 1:

            return f"{value:.2%}"

        if abs(value) &gt; 1e9:

            return f"${value / 1e9:.2f}B"

        if abs(value) &gt; 1e6:

            return f"${value / 1e6:.2f}M"

        return f"{value:.2f}"

    return str(value)

def format_number(value, currency="$"):

    if value == "N/A" or value is None:

        return "N/A"

    try:

        value = float(value)

        if value &gt;= 1e12:

            return f"{currency}{value / 1e12:.2f}T"

        if value &gt;= 1e9:

            return f"{currency}{value / 1e9:.2f}B"

        if value &gt;= 1e6:

            return f"{currency}{value / 1e6:.2f}M"

        return f"{currency}{value:,.0f}"

    except Exception:

        return str(value)

def page_heading(parent, icon, title, subtitle="", accent=None):

    if accent is None:

        accent = [Theme.BLUE](http://Theme.BLUE)

    bar = ctk.CTkFrame(parent, fg_color="transparent")

    bar.pack(fill="x", padx=10, pady=(10, 8))

    bar.grid_columnconfigure(0, weight=1)

    bar.grid_columnconfigure(1, weight=0)

    left = ctk.CTkFrame(bar, fg_color="transparent")

    left.grid(row=0, column=0, sticky="w")

    accent_bar = ctk.CTkFrame(left, fg_color=accent, width=5, corner_radius=3, height=48)

    accent_bar.pack(side="left", fill="y", padx=(0, 12))

    text_frame = ctk.CTkFrame(left, fg_color="transparent")

    text_frame.pack(side="left", fill="x")

    ctk.CTkLabel(text_frame, text=f"{icon}  {title}", font=ctk.CTkFont(size=24, weight="bold"), text_color=[Theme.BLUE](http://Theme.BLUE)).pack(anchor="w")

    if subtitle:

        ctk.CTkLabel(text_frame, text=subtitle, font=ctk.CTkFont(size=11), text_color=Theme.TEXT_MUTED).pack(anchor="w", pady=(0, 2))

    right_frame = ctk.CTkFrame(bar, fg_color="transparent")

    right_frame.grid(row=0, column=1, sticky="e")

    return right_frame

# ============================================================

#  MAIN APP

# ============================================================

class StockAnalyzerApp(ctk.CTk):

    def **init**(self):

        super().__init__()

        self.title(APP_VERSION)

        self.geometry("1500x920")

        self.minsize(1200, 700)

        self.current_data = None

        self.current_info = None

        self.current_ticker = ""

        self.current_news = []

        self.wl_data = WatchlistManager.load()

        self.settings = SettingsManager.load()

        Theme.apply(self.settings.get("theme", "Neon Pro"))

        [self.auto](http://self.auto)_refresh_job = None

        self.current_ai_summary = ""

        self.current_forecast = None

        [self.chat](http://self.chat)_history = []

        [self.show](http://self.show)_sma20 = tk.BooleanVar(value=True)

        [self.show](http://self.show)_sma50 = tk.BooleanVar(value=True)

        [self.show](http://self.show)_sma200 = tk.BooleanVar(value=False)

        [self.show](http://self.show)_bollinger = tk.BooleanVar(value=False)

        [self.show](http://self.show)_ema = tk.BooleanVar(value=False)

        [self.compare](http://self.compare)_var = ctk.StringVar(value="")

        self._fetch_lock = threading.Lock()

        self._fetching = False

        self._ac_popup = None

        self._ac_trace = None

        self.chart_type = ctk.StringVar(value="Line")

        self.grid_columnconfigure(1, weight=1)

        self.grid_rowconfigure(0, weight=1)

        self._build_sidebar()

        self._build_tabs()

        self.bind_all("&lt;F5&gt;", self._on_f5)

        self.bind_all("&lt;Control-r&gt;", self._on_f5)

        self.bind_all("&lt;Control-e&gt;", lambda e: self.export_report())

        self._load_ticker_db()

        self._show_welcome_overview()

        self._start_autocomplete()

    # ---- sidebar ----

    def *build*sidebar(self):

        self.sidebar = ctk.CTkFrame(self, width=290, corner_radius=0, fg_color=Theme.SIDEBAR_BG)

        self.sidebar.grid(row=0, column=0, sticky="nsew")

        self.sidebar.grid_propagate(False)

        title_block = ctk.CTkFrame(self.sidebar, fg_color="#00e5ff", corner_radius=0, height=90)

        title_block.pack(fill="x", pady=(0, 12))

        title_block.pack_propagate(False)

        ctk.CTkLabel(title_block, text="STOCK ANALYZER", font=ctk.CTkFont(size=20, weight="bold"), text_color="#00008B").pack(pady=(18, 0))

        ctk.CTkLabel(title_block, text="PRO  v3.5.1  NEON", font=ctk.CTkFont(size=11, weight="bold"), text_color="#000000").pack(pady=(2, 0))

        # Scrollable body so ALL sidebar buttons stay reachable even on small windows.

        self.sidebar_scroll = ctk.CTkScrollableFrame(self.sidebar, fg_color=Theme.SIDEBAR_BG)

        self.sidebar_scroll.pack(fill="both", expand=True)

        def section_label(text):

            ctk.CTkLabel(self.sidebar_scroll, text=text, anchor="w", font=ctk.CTkFont(size=11, weight="bold"), text_color="#ff2d95").pack(padx=20, pady=(14, 2), fill="x")

        section_label("ANALYZE STOCK")

        ctk.CTkLabel(self.sidebar_scroll, text="Ticker Symbol:", anchor="w", text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=11)).pack(padx=20, pady=(4, 0), fill="x")

        self.ticker_var = ctk.StringVar(value="AAPL")

        self.ticker_entry = ctk.CTkEntry(self.sidebar_scroll, textvariable=self.ticker_var, font=ctk.CTkFont(size=15), placeholder_text="e.g. AAPL, RELIANCE.NS")

        self.ticker_entry.pack(padx=20, pady=5, fill="x")

        self.ticker_entry.bind("&lt;Return&gt;", lambda e: self.fetch_data())

        self.ticker_entry.bind("&lt;KeyRelease&gt;", self._show_autocomplete)

        self.ticker_entry.bind("&lt;Escape&gt;", lambda e: self._hide_autocomplete())

        ctk.CTkLabel(self.sidebar_scroll, text="Period:", anchor="w", text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=11)).pack(padx=20, pady=(8, 0), fill="x")

        self.period_var = ctk.StringVar(value="1y")

        ctk.CTkOptionMenu(self.sidebar_scroll, variable=self.period_var, values=["1mo", "3mo", "6mo", "1y", "2y", "5y", "max"]).pack(padx=20, pady=5, fill="x")

        ctk.CTkButton(self.sidebar_scroll, text="ANALYZE (F5)", fg_color=Theme.ACCENT, hover_color="#00e5ff", font=ctk.CTkFont(size=15, weight="bold"), height=42, corner_radius=8, command=self.fetch_data).pack(padx=20, pady=10, fill="x")

        section_label("WATCHLIST")

        wl_frame = ctk.CTkFrame(self.sidebar_scroll, fg_color="transparent")

        wl_frame.pack(padx=20, fill="x")

        self.wl_scroll = ctk.CTkScrollableFrame(wl_frame, height=160)

        self.wl_scroll.pack(fill="x")

        self.refresh_watchlist()

        wl_btns = ctk.CTkFrame(self.sidebar_scroll, fg_color="transparent")

        wl_btns.pack(padx=20, pady=5, fill="x")

        ctk.CTkButton(wl_btns, text="+ Add", width=70, command=self.wl_add).pack(side="left", padx=(0, 5))

        ctk.CTkButton(wl_btns, text="Refresh", width=70, fg_color="#33ff33", command=self.refresh_watchlist).pack(side="left")

        section_label("COMPARE")

        ctk.CTkLabel(self.sidebar_scroll, text="Compare with (comma):", anchor="w", text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=11)).pack(padx=20, pady=(4, 0), fill="x")

        ctk.CTkEntry(self.sidebar_scroll, textvariable=[self.compare](http://self.compare)_var, placeholder_text="e.g. MSFT, GOOGL").pack(padx=20, pady=5, fill="x")

        section_label("TOOLS")

        ctk.CTkButton(self.sidebar_scroll, text="Load Offline", fg_color=[Theme.BLUE](http://Theme.BLUE), command=self.load_offline).pack(padx=20, pady=(4, 5), fill="x")

        ctk.CTkButton(self.sidebar_scroll, text="Export Report", fg_color=[Theme.GREEN](http://Theme.GREEN), command=self.export_report).pack(padx=20, pady=5, fill="x")

        ctk.CTkButton(self.sidebar_scroll, text="AI Settings", fg_color="#33ff33", command=[self.open](http://self.open)_settings_dialog).pack(padx=20, pady=5, fill="x")

        ctk.CTkButton(self.sidebar_scroll, text="Daily Top 20 Scores", fg_color="#ffcc00", text_color="#000000", command=[self.open](http://self.open)_top20_scores).pack(padx=20, pady=5, fill="x")

        section_label("SETTINGS")

        settings_frame = ctk.CTkFrame(self.sidebar_scroll)

        settings_frame.pack(padx=20, pady=(4, 10), fill="x")

        self.theme_switch = ctk.CTkSwitch(settings_frame, text="Dark Mode", command=self.toggle_theme)

        self.theme_switch.pack(pady=3, anchor="w", padx=10)

        if Theme.MODE == "Dark":

            self.theme_[switch.select](http://switch.select)()

        else:

            self.theme_switch.deselect()

        self.autorefresh_switch = ctk.CTkSwitch(settings_frame, text="Auto-refresh (60s)", command=self._toggle_autorefresh)

        self.autorefresh_switch.pack(pady=3, anchor="w", padx=10)

        status_box = ctk.CTkFrame(self.sidebar_scroll, fg_color="#0a0a0a", corner_radius=8, border_width=1, border_color="#33ff33")

        status_box.pack(padx=15, pady=(10, 12), fill="x")

        ctk.CTkLabel(status_box, text="STATUS", font=ctk.CTkFont(size=9, weight="bold"), text_color="#aaaaaa").pack(anchor="w", padx=10, pady=(6, 0))

        self.status_var = ctk.StringVar(value="Ready - Press F5 to analyze")

        ctk.CTkLabel(status_box, textvariable=self.status_var, text_color="#39ff14", wraplength=235, justify="left", anchor="w", font=ctk.CTkFont(size=11, weight="bold")).pack(padx=10, pady=(0, 8), fill="x")

    def refresh_watchlist(self):

        for w in self.wl_scroll.winfo_children():

            w.destroy()

        for t in self.wl_data.get("watchlist", []):

            row = ctk.CTkFrame(self.wl_scroll, fg_color="transparent")

            row.pack(fill="x", pady=1)

            ctk.CTkButton(row, text=t, anchor="w", fg_color="transparent", hover_color="#33ff33", command=lambda tt=t: self.analyze_ticker(tt)).pack(side="left", fill="x", expand=True)

            ctk.CTkButton(row, text="x", width=28, fg_color="transparent", hover_color=[Theme.RED](http://Theme.RED), command=lambda tt=t: self.wl_remove(tt)).pack(side="right")

    def wl_add(self):

        t = self.ticker_var.get().strip().upper()

        try:

            t = sanitize_ticker(t)

        except Exception:

            return

        if t and t not in self.wl_data["watchlist"]:

            self.wl_data["watchlist"].append(t)

            [WatchlistManager.save](http://WatchlistManager.save)(self.wl_data)

            self.refresh_watchlist()

            self.toast(f"Added {t}")

    def wl_remove(self, t):

        if t in self.wl_data["watchlist"]:

            self.wl_data["watchlist"].remove(t)

            [WatchlistManager.save](http://WatchlistManager.save)(self.wl_data)

            self.refresh_watchlist()

    def wl_load_selected(self, ticker=None):

        pass  # legacy no-op

    def toggle_theme(self):

        mode = "Dark" if self.theme_switch.get() else "Light"

        ctk.set_appearance_mode(mode)

    def *toggle*autorefresh(self):

        if self.autorefresh_switch.get():

            if [self.auto](http://self.auto)_refresh_job:

                self.after_cancel([self.auto](http://self.auto)_refresh_job)

            [self.auto](http://self.auto)_refresh_job = self.after(60000, self.fetch_data)

            self.toast("Auto-refresh started (60s)")

        else:

            if [self.auto](http://self.auto)_refresh_job:

                self.after_cancel([self.auto](http://self.auto)_refresh_job)

                [self.auto](http://self.auto)_refresh_job = None

            self.toast("Auto-refresh stopped")

    def *on*f5(self, event=None):

        try:

            w = self.focus_get()

            if w and w != self.ticker_entry:

                wc = getattr(w, "winfo_class", lambda: "")()

                if wc in ("Entry", "TEntry", "Text", "CTkEntry"):

                    return "break"

        except Exception:

            pass

        self.fetch_data()

        return "break"

    # ---- AUTOCOMPLETE ----

    def *load*ticker_db(self):

        """Load ticker database from JSON cache, regenerate if missing."""

        self.ticker_db = {}

        db_path = os.path.join(CACHE_DIR, "ticker_db.json")

        # Always rebuild fresh to ensure all markets are included

        if os.path.exists(db_path):

            try:

                os.remove(db_path)

            except Exception:

                pass

        self._build_ticker_db()

        try:

            with open(db_path, "w", encoding="utf-8") as f:

                json.dump(self.ticker_db, f, indent=2, ensure_ascii=False)

        except Exception:

            pass

    def *build*ticker_db(self):

        """Build comprehensive ticker database."""

        db = {}

        # US STOCKS (comprehensive)

        _us = [

            # S&amp;P 500

            "A", "AAL", "AAPL", "ABBV", "ABNB", "ABT", "ACGL", "ACN", "ADBE", "ADI", "ADM", "ADP", "ADSK", "AEE",

            "AEP", "AES", "AFL", "AIG", "AIZ", "AJG", "AKAM", "ALB", "ALGN", "ALL", "ALLE", "AMAT", "AMCR",

            "AMD", "AME", "AMGN", "AMP", "AMT", "AMZN", "ANET", "ANSS", "AON", "AOS", "APA", "APD", "APH",

            "APTV", "ARE", "ATO", "AVB", "AVGO", "AVY", "AWK", "AXON", "AXP", "AZO", "BA", "BAC", "BALL",

            "BAX", "BBY", "BDX", "BEN", "BF-B", "BG", "BIIB", "BK", "BKNG", "BKR", "BLDR", "BLK", "BMY",

            "BR", "BRK-B", "BRO", "BSX", "BWA", "BX", "BXP", "C", "CAG", "CAH", "CARR", "CAT", "CB", "CBOE",

            "CBRE", "CCI", "CCL", "CDNS", "CDW", "CE", "CEG", "CF", "CFG", "CHD", "CHRW", "CHTR", "CI",

            "CINF", "CL", "CLX", "CMA", "CMCSA", "CME", "CMG", "CMI", "CMS", "CNC", "CNP", "COF", "COO",

            "COP", "COR", "COST", "CPB", "CPRT", "CPT", "CRL", "CRM", "CSCO", "CSGP", "CSX", "CTAS", "CTLT",

            "CTRA", "CTSH", "CTVA", "CVS", "CVX", "CZR", "D", "DAL", "DAY", "DD", "DE", "DFS", "DG", "DGX",

            "DHI", "DHR", "DIS", "DLR", "DLTR", "DOC", "DOV", "DOW", "DPZ", "DRI", "DTE", "DUK", "DVA",

            "DVN", "DXCM", "EA", "EBAY", "ECL", "ED", "EFX", "EIX", "EL", "ELV", "EMN", "EMR", "ENPH",

            "EOG", "EPAM", "EQIX", "EQR", "EQT", "ES", "ESS", "ETN", "ETR", "ETSY", "EVRG", "EW", "EXC",

            "EXPD", "EXPE", "EXR", "F", "FANG", "FAST", "FCX", "FDS", "FDX", "FE", "FFIV", "FI", "FICO",

            "FIS", "FITB", "FMC", "FOX", "FOXA", "FRT", "FSLR", "FTNT", "FTV", "GD", "GDDY", "GE", "GEN",

            "GEV", "GILD", "GIS", "GL", "GLW", "GM", "GNRC", "GOOG", "GOOGL", "GPC", "GPN", "GRMN", "GS",

            "GWW", "HAL", "HAS", "HBAN", "HCA", "HD", "HES", "HIG", "HII", "HLT", "HOLX", "HON", "HPE",

            "HPQ", "HRL", "HSIC", "HST", "HSY", "HUBB", "HUM", "HWM", "IBM", "ICE", "IDXX", "IEX", "IFF",

            "INCY", "INTC", "INTU", "INVH", "IP", "IPG", "IQV", "IR", "IRM", "ISRG", "IT", "ITW", "IVZ",

            "J", "JBHT", "JBL", "JCI", "JKHY", "JNJ", "JNPR", "JPM", "K", "KDP", "KEY", "KEYS", "KHC",

            "KIM", "KLAC", "KMB", "KMI", "KMX", "KO", "KR", "KVUE", "L", "LDOS", "LEN", "LH", "LHX",

            "LIN", "LKQ", "LLY", "LMT", "LNT", "LOW", "LRCX", "LULU", "LUV", "LVS", "LW", "LYB", "LYV",

            "MA", "MAA", "MAR", "MAS", "MCD", "MCHP", "MCK", "MCO", "MDLZ", "MDT", "MET", "META", "MGM",

            "MHK", "MKC", "MKTX", "MLM", "MMC", "MMM", "MNST", "MO", "MOH", "MOS", "MPC", "MPWR", "MRK",

            "MRNA", "MRO", "MS", "MSCI", "MSFT", "MSI", "MTB", "MTCH", "MTD", "MU", "NCLH", "NDAQ", "NDSN",

            "NEE", "NEM", "NFLX", "NI", "NKE", "NOC", "NOW", "NRG", "NSC", "NTAP", "NTRS", "NUE", "NVDA",

            "NVR", "NWSA", "NXPI", "O", "ODFL", "OKE", "OMC", "ON", "ORCL", "ORLY", "OTIS", "OXY", "PANW",

            "PAYC", "PAYX", "PCAR", "PCG", "PEG", "PEP", "PFE", "PFG", "PG", "PGR", "PH", "PHM", "PKG",

            "PLD", "PM", "PNC", "PNR", "PNW", "PODD", "POOL", "PPG", "PPL", "PRU", "PSA", "PSX", "PTC",

            "PWR", "QCOM", "QRVO", "RCL", "REG", "REGN", "RF", "RHI", "RJF", "RL", "RMD", "ROK", "ROL",

            "ROP", "ROST", "RSG", "RTX", "RVTY", "SBAC", "SBUX", "SCHW", "SHW", "SJM", "SLB", "SMCI",

            "SNA", "SNPS", "SO", "SPG", "SPGI", "SRE", "STE", "STLD", "STT", "STX", "STZ", "SW", "SWK",

            "SWKS", "SYF", "SYK", "SYY", "T", "TAP", "TDG", "TDY", "TECH", "TEL", "TER", "TFC", "TFX",

            "TGT", "TJX", "TMO", "TMUS", "TPR", "TRGP", "TRMB", "TROW", "TRV", "TSCO", "TSLA", "TSN",

            "TT", "TTWO", "TXN", "TXT", "TYL", "UAL", "UBER", "UDR", "UHS", "ULTA", "UNH", "UNP", "UPS",

            "URI", "USB", "V", "VICI", "VLO", "VLTO", "VMC", "VRSK", "VRSN", "VRTX", "VTR", "VZ", "WAB",

            "WAT", "WBA", "WBD", "WDAY", "WDC", "WEC", "WELL", "WFC", "WHR", "WM", "WMB", "WMT", "WRB",

            "WST", "WTW", "WY", "WYNN", "XEL", "XOM", "XRAY", "XYL", "YUM", "ZBH", "ZBRA", "ZTS",

            # Extra mid-caps / popular

            "DOCU", "DKNG", "ZM", "PTON", "CHWY", "BYND", "ROKU", "FSLY", "TWLO", "OKTA", "ZS",

            "CRWD", "SNOW", "DDOG", "MDB", "ESTC", "SPLK", "HUBS", "TEAM", "BILL", "DASH",

            "AFRM", "APP", "ARM", "ASTS", "BITF", "CIFR", "CLSK", "COIN", "CVNA",

            "DUOL", "ELF", "GBTC", "GME", "HIMS", "HOOD", "HUT", "IONQ", "IREN",

            "JOBY", "LCID", "LUNR", "MARA", "MSTR", "NBIS", "NU", "PLTR", "QBTS", "QSI", "QS",

            "RBLX", "RDDT", "RDW", "RGTI", "RIVN", "RKLB", "S", "SMR", "SOFI", "SOUN",

            "TEM", "TOST", "U", "VKTX", "WULF",

            # ----- Extended US universe (added for broader Top-20 scan) -----

            "BABA", "JD", "PDD", "BIDU", "NIO", "XPEV", "LI", "TME", "BILI", "FUTU", "ZTO", "VNET", "IQ", "WB",

            "TIGR", "YMM", "ATHM", "DADA", "TCOM", "HTHT", "EDU", "TAL", "BZ", "KC", "GDS", "SONY", "TM", "HMC",

            "DEO", "ABEV", "BUD", "BTI", "RIO", "BHP", "VALE", "PBR", "TEVA", "NVS", "AZN", "GSK", "UL", "SHEL",

            "BP", "TSM", "SAP", "NVO", "SEDG", "PLUG", "BE", "STEM", "RUN", "FCEL", "BLDP", "CHPT", "EVGO", "WBX",

            "ICLN", "TAN", "OG", "CRC", "MTDR", "NOG", "SM", "RRC", "SWN", "CNX", "MUR", "ENTG", "MKSI", "ACMR",

            "SIMO", "DIOD", "LASR", "AMBA", "LSCC", "SITM", "ALGM", "CRUS", "POWI", "WATT", "NAVB", "HIMX", "FIVN", "FRSH",

            "GTLB", "INST", "KVYO", "PD", "QTWO", "RAMP", "RDWR", "RSKD", "SAIL", "SEMR", "SLAB", "SPSC", "SSNC", "STNE",

            "TENB", "TTD", "VRNT", "VRNS", "WIX", "WK", "YOU", "ZEN", "ZETA", "ZUO", "SMAR", "CALX", "BAND", "DOCN",

            "COOP", "EGBN", "FIBK", "GBCI", "HOMB", "PB", "PNFP", "SFNC", "SSB", "UMBF", "WBS", "BPOP", "OZK", "IBKR",

            "EWBC", "CFR", "ALNY", "ARWR", "BMRN", "CRSP", "EXAS", "FOLD", "HALO", "IONS", "IRWD", "LGND", "MYGN", "NBIX",

            "NVCR", "PCVX", "RPRX", "SGMO", "SRPT", "TWST", "XENE", "XLRN", "RARE", "PTCT", "INSP", "MEDP", "NVTA", "GH",

            "TDOC", "ANF", "BKE", "BOOT", "BURL", "CPRI", "DECK", "DLTH", "FL", "GPS", "LEVI", "PVH", "SCVL", "SFIX",

            "SIG", "TPIC", "URBN", "VFC", "BIRK", "ONON", "DKS", "AEIS", "AIT", "AVAV", "BWXT", "CECO", "CLH", "CW",

            "DCI", "EME", "ENS", "FIX", "FLS", "FSS", "FTI", "GFF", "GTES", "HEI", "ITT", "KAI", "KBR", "KEX",

            "KNX", "MATX", "MIDD", "NVT", "ORI", "PCTY", "PRIM", "RBC", "REZI", "SAIA", "SCS", "SPXC", "SWI", "TEX",

            "TMHC", "TTMI", "UFPI", "VMI", "WCC", "WERN", "XPO", "DRS", "DXP", "ADC", "CUBE", "EGP", "EPR", "KRC",

            "NLY", "PINE", "PK", "REXR", "SBRA", "SLG", "STAG", "TRNO", "WPC", "SPY", "QQQ", "QQQM", "IWM", "DIA",

            "VOO", "IVV", "VTI", "VEA", "VWO", "AGG", "BND", "TLT", "HYG", "LQD", "EEM", "EFA", "GLD", "SLV",

            "USO", "XLF", "XLK", "XLE", "XLV", "XLI", "XLP", "XLU", "XLB", "XLRE", "XLC", "ARKK", "KWEB", "GDX",

            "GDXJ", "IEMG", "SCHD", "VGT", "VNQ", "XBI", "ITB", "KRE", "SMH", "SOXX", "URA", "LIT", "REMX", "CIBR",

            "HACK", "SKYY", "BOTZ", "ROBO", "DRIV", "XOP", "KIE", "ITA", "JETS", "IYT", "FDN", "IGV", "RSP", "SPLV",

            "USMV", "MTUM", "QUAL", "DVY", "VYM", "VIG", "NOBL", "PFF", "JEPI", "JEPQ", "SCHG", "VUG",

        ]

        for t in sorted(set(_us)):

            db[t] = {"name": t, "region": "US", "exchange": "NYSE/NASDAQ"}

        # INDIA STOCKS

        *in*nse = [

            "20MICRONS", "3MINDIA", "3PLAND", "5PAISA", "63MOONS", "A2ZINFRA", "AARTIIND",

            "AARTIPHARM", "AARTISURF", "AARVEEDEN", "AARVI", "AAVAS", "ABAN", "ABB", "ABBOTINDIA",

            "ABCAPITAL", "ABFRL", "ABMINTLLTD", "ABSLAMC", "ACC", "ACCELYA", "ACE", "ACEINTEG",

            "ACI", "ACL", "ADANIENT", "ADANIGREEN", "ADANIPORTS", "ADANIPOWER", "ADANITRANS",

            "ADFFOODS", "ADORWELD", "ADROITINFO", "ADSL", "ADVANIHOTR", "ADVENZYMES",

            "AEGISLOG", "AEGISCHEM", "AEROFLEX", "AETHER", "AFFLE", "AGARIND", "AGI", "AGSTRA",

            "AHLADA", "AHLUCONT", "AIAENG", "AIRAN", "AIROLAM", "AJANTPHARM", "AJMERA", "AKASH",

            "AKG", "AKI", "AKSHAR", "AKSHOPTFBR", "AKZOINDIA", "ALANKIT", "ALBERTDAVD",

            "ALEMBICLTD", "ALICON", "ALKEM", "ALKYLAMINE", "ALLCARGO", "ALLDIGI", "ALLSEC",

            "ALMONDZ", "ALOKINDS", "ALPA", "ALPHAGEO", "ALPSINDUS", "AMARAJABAT", "AMBER",

            "AMBICAAGAR", "AMBIKCO", "AMBUJACEM", "AMIABLE", "AMIORG", "AMJLAND", "AMNPLST",

            "AMRUTANJAN", "ANANDRATHI", "ANANTRAJ", "ANDHRAPAP", "ANDHRSUGAR", "ANGELONE",

            "ANIKINDS", "ANKITMETAL", "ANMOL", "ANSALAPI", "ANTGRAPHIC", "ANUP", "ANURAS",

            "APARINDS", "APCL", "APCOTEXIND", "APEX", "APLAPOLLO", "APLLTD", "APOLLO",

            "APOLLOHOSP", "APOLLOPIPE", "APOLLOTYRE", "APOLSINHOT", "APTECHT", "APTUS",

            "ARCHIDPLY", "ARCHIES", "ARENTERP", "ARIES", "ARIHANTACA", "ARIHANTCAP",

            "ARIHANTSUP", "ARMANFIN", "AROGRANITE", "ARROWGREEN", "ARSHIYA", "ARSSINFRA",

            "ARTEMISMED", "ARTNIRMAN", "ARVEE", "ARVIND", "ARVINDFASN", "ARVSMART",

            "ASAHIINDIA", "ASAHISONG", "ASAL", "ASALCBR", "ASHAPURMIN", "ASHIANA", "ASHIMASYN",

            "ASHOKA", "ASHOKLEY", "ASIANENE", "ASIANHOTNR", "ASIANPAINT", "ASIANTILES",

            "ASKAUTOLTD", "ASMS", "ASPINWALL", "ASTEC", "ASTERDM", "ASTRAL", "ASTRAMICRO",

            "ASTRAZEN", "ASTRON", "ASYLUM", "ATALREAL", "ATAM", "ATFL", "ATGL", "ATL", "ATLANTAA",

            "ATUL", "ATULAUTO", "AUBANK", "AURDIS", "AUROPHARMA", "AURUM", "AUSOMENT",

            "AUTOAXLES", "AUTOIND", "AVADHSUGAR", "AVALON", "AVANTEL", "AVANTIFEED", "AVG",

            "AVONMORE", "AVROIND", "AVTNPL", "AWL", "AXISBANK", "AXISGOLD", "AXITA",

            "AYMSYNTEX", "BABAFP", "BAFNAPH", "BAGFILMS", "BAIDFIN", "BAJAJ-AUTO",

            "BAJAJCON", "BAJAJELEC", "BAJAJFINSV", "BAJAJHCARE", "BAJAJHLDNG", "BAJAJIND",

            "BAJAJST", "BAJEL", "BAJFINANCE", "BALAJITELE", "BALAMINES", "BALKRISHNA",

            "BALKRISIND", "BALLARPUR", "BALMLAWRIE", "BALPHARMA", "BALRAMCHIN", "BANARBEADS",

            "BANARISUG", "BANDHANBNK", "BANG", "BANKA", "BANKBARODA", "BANKINDIA",

            "BANSWRAS", "BARBEQUE", "BASF", "BASML", "BATAINDIA", "BAYERCROP", "BBL",

            "BBOX", "BBTC", "BCG", "BCLIND", "BCONCEPTS", "BDL", "BEARDSELL", "BECTORFOOD",

            "BEDMUTHA", "BEL", "BEML", "BEPL", "BERGEPAINT", "BESTAGRO", "BFINVEST",

            "BFUTILITIE", "BGRENERGY", "BHAGCHEM", "BHAGERIA", "BHAGYANGR", "BHANDARI",

            "BHARATFORG", "BHARATGEAR", "BHARATRAS", "BHARATWIRE", "BHARTIARTL", "BHARTIHEXA",

            "BHEL", "BIGBLOC", "BIKAJI", "BIKEWO", "BIL", "BINANIIND", "BIOCON",

            "BIOFILCHEM", "BIRET", "BIRLACABLE", "BIRLACORPN", "BIRLAMONEY", "BKMINDST",

            "BLAL", "BLISSGVS", "BLKASHYAP", "BLS", "BLSE", "BLUECHIP", "BLUEDART",

            "BLUEJET", "BLUESTARCO", "BODALCHEM", "BOMBCYCL", "BOMDYEING", "BOROLTD",

            "BORORENEW", "BOSCHLTD", "BPCL", "BPL", "BRIGADE", "BRIGHT", "BRITANNIA",

            "BRNL", "BROOKS", "BSE", "BSHSL", "BSL", "BSOFT", "BURNPUR", "BUTTERFLY",

            "BVCL", "BYKE", "CALSOFT", "CAMLINFINE", "CAMPUS", "CAMS", "CANBK",

            "CANFINHOME", "CANTABIL", "CAPACITE", "CAPITALSFB", "CAPLIPOINT", "CAPTRUST",

            "CARBORUNIV", "CAREERP", "CARERATING", "CARTRADE", "CARYSIL", "CASTROLIND",

            "CBB", "CCCL", "CCL", "CDSL", "CEATLTD", "CEIGALL", "CELEBRITY", "CELLO",

            "CENTENKA", "CENTRALBK", "CENTRUM", "CENTUM", "CENTURYPLY", "CENTURYTEX",

            "CERA", "CEREBRAINT", "CESC", "CGCL", "CGPOWER", "CHALET", "CHAMBLFERT",

            "CHAVDA", "CHEMBOND", "CHEMCON", "CHEMFAB", "CHEMPLASTS", "CHENNPETRO",

            "CHETTINAD", "CHOLAHLDNG", "CHOLAFIN", "CHROMATIC", "CIGNITITEC", "CINELINE",

            "CIPLA", "CLEAN", "CLEDUCATE", "CLNINDIA", "CLSEL", "CMICABLES", "CMSINFO",

            "COALINDIA", "COASTCORP", "COCHINSHIP", "COFFEEEDAY", "COFORGE", "COLPAL",

            "COMPUSOFT", "COMSYN", "CONCOR", "CONCORDBIO", "CONSOFINVT",

            "CONTROLPR", "CORDSCABLE", "COROMANDEL", "COSMOFIRST", "COUNCODOS", "CRAFTSMAN",

            "CREATIVE", "CREDITACC", "CREST", "CRISIL", "CROMPTON", "CSBBANK", "CSLFINANCE",

            "CTE", "CUB", "CUBEXTUB", "CUMMINSIND", "CYBERMEDIA", "CYBERTECH", "CYIENT",

            "DAAWAT", "DABUR", "DALBHARAT", "DAMODARIND", "DANGEE", "DATAMATICS",

            "DATAPATTNS", "DAVANGERE", "DBCORP", "DBL", "DBOL", "DBREALTY", "DCAL",

            "DCBBANK", "DCI", "DCM", "DCMFINSERV", "DCMNVL", "DCMSHRIRAM", "DCW",

            "DCXINDIA", "DECCANCE", "DEEDEV", "DEEPAKFERT", "DEEPAKNTR", "DEEPINDS",

            "DELHIVERY", "DELPHIFX", "DELTACORP", "DELTAMAGNT", "DEN", "DENORA",

            "DEVIT", "DEVYANI", "DHAMPURSUG", "DHANBANK", "DHANI", "DHANUKA", "DHARMAJ",

            "DHRUV", "DHUNINV", "DIACABS", "DIAMINESQ", "DIAMONDYD", "DICIND", "DIGIDRIVE",

            "DIGISPICE", "DIGJAMLMTD", "DIL", "DISHTV", "DIVGIITTS", "DIVISLAB",

            "DIXON", "DLF", "DLINKINDIA", "DMART", "DMCC", "DODLA", "DOLATALGO",

            "DOLLAR", "DOMS", "DONEAR", "DPABHUSHAN", "DPSCLTD", "DPWIRES", "DRCSYSTEMS",

            "DREAMFOLKS", "DREDGECORP", "DRREDDY", "DSSL", "DTIL", "DUCOL", "DUGLOBAL",

            "DVL", "DWARKESH", "DYCL", "DYNAMIC", "DYNAVISION", "E2E",

            "EASEMYTRIP", "EASTSILK", "EBANK", "ECLERX", "ECOSMOBL", "EDELWEISS",

            "EDUCOMP", "EICHERMOT", "EIDPARRY", "EIHOTEL", "EIMCOELECO", "EKC",

            "ELDEHSG", "ELECON", "ELECTCAST", "ELECTHERM", "ELGIEQUIP", "ELGIRUBCO",

            "ELIN", "EMAMILTD", "EMAMIPAP", "EMBASSY", "EMIL", "EMKAY", "EMKAYTOOLS",

            "EMMBI", "EMSLIMITED", "EMUDHRA", "ENDURANCE", "ENERGYDEV", "ENGINERSIN",

            "ENIL", "ENTERO", "EPACK", "EPIGRAL", "EPL", "EQUIPPP", "EQUITASBNK",

            "ERIS", "EROSMEDIA", "ESABINDIA", "ESCORTS", "ESFL", "ESSARSHPNG",

            "ESSENTIA", "ESTER", "ETHOSLTD", "EUROTEXIND", "EVEREADY", "EVERESTIND",

            "EXCEL", "EXCELINDUS", "EXCIDE", "EXIDEIND", "EXPLEOSOL", "EXICOM",

            "FACT", "FAIRCHEMOR", "FAZE3Q", "FCL", "FCSSOFT", "FDC",

            "FEDDERELEC", "FEDERALBNK", "FELIX", "FIBERWEB", "FIEMIND", "FILATEX",

            "FINCABLES", "FINEORG", "FINOPB", "FINPIPE", "FIVESTAR", "FLFL",

            "FLUOROCHEM", "FMGOETZE", "FOCUS", "FOODSIN", "FORCEMOT", "FORTIS",

            "FOSECOIND", "FOURTHDIM", "FRETAIL", "FROG", "FSL", "FUSION",

            "GABRIEL", "GAEL", "GAIL", "GALAPREC", "GALAXYSURF", "GALLANTT",

            "GANDHAR", "GANDHITUBE", "GANECOS", "GANESHBE", "GANESHHOUC",

            "GANGAFORGE", "GANGESSECU", "GARFIBRES", "GATEWAY", "GATI", "GAYAHWS",

            "GAYAPROJ", "GDL", "GEECEE", "GEKAYWIRE", "GENCON", "GENESYS",

            "GENPHARMA", "GENSOL", "GENUSPAPER", "GENUSPOWER", "GEOJITFSL",

            "GFLLIMITED", "GHCL", "GICHSGFIN", "GICRE", "GILLANDERS",

            "GILLETTE", "GINNIFILA", "GIPCL", "GISOLUTION", "GKWLIMITED", "GLAND",

            "GLAXO", "GLENMARK", "GLFL", "GLOBAL", "GLOBALVECT", "GLOBUSSPR",

            "GLOSTERLTD", "GLS", "GMBREW", "GMDCLTD", "GMMPFAUDLR", "GMRINFRA",

            "GNA", "GNFC", "GOACARBON", "GOCLCORP", "GODAVARIB", "GODFRYPHLP",

            "GODHA", "GODREJAGRO", "GODREJCP", "GODREJIND", "GODREJPROP",

            "GOKEX", "GOKUL", "GOKULAGRO", "GOLDENCREST", "GOLDENTOBC", "GOLDIAM",

            "GOLDTECH", "GOODLUCK", "GOPALSNACKS", "GORANIIN", "GOVIND", "GPL",

            "GPPL", "GPTINFRA", "GRANULES", "GRAPHISAD", "GRAPHITE", "GRASIM",

            "GRAUWEIL", "GRAVITA", "GREAVESCOT", "GREENLAM", "GREENPANEL",

            "GREENPLY", "GREENPOWER", "GRETEX", "GRINDWELL", "GRINFRA", "GRMOVER",

            "GRNLTD", "GRSE", "GRWRHITECH", "GSFC", "GSLSU", "GSPL", "GSS",

            "GTL", "GTLINFRA", "GTNINDS", "GTNTEX", "GTPL", "GUFICBIO",

            "GUJALKALI", "GUJAPOLLO", "GUJGASLTD", "GUJRAFFIA", "GULFOILLUB",

            "GULFPETRO", "GULPOLY", "GVPTECH", "HAL", "HAPPSTMINDS", "HARDWYN",

            "HARIOMPIPE", "HARRMALAYA", "HARSHA", "HATHWAY", "HATSUN", "HAVELLS",

            "HAVISHA", "HBLPOWER", "HBSL", "HCC", "HCG", "HCLTECH", "HDFCAMC",

            "HDFCBANK", "HDFCLIFE", "HDIL", "HEALTHY", "HECPROJECT", "HEG",

            "HEIDELBERG", "HEMIPROP", "HERANBA", "HERCULES", "HERITGFOOD",

            "HEROMOTOCO", "HESTERBIO", "HEUBACHIND", "HEXATRADEX", "HFCL",

            "HGINFRA", "HGS", "HIKAL", "HIL", "HILTON", "HIMATSEIDE",

            "HINDALCO", "HINDCOMPOS", "HINDCOPPER", "HINDMOTOR", "HINDOILEXP",

            "HINDPETRO", "HINDUNILVR", "HINDWAREAP", "HINDZINC", "HIRECT",

            "HISARMETAL", "HITECH", "HITECHCORP", "HITECHGEAR", "HLEGLAS",

            "HLVLTD", "HMAAGRO", "HMT", "HMVL", "HNDFDS", "HOMEFIRST",

            "HONASA", "HONAUT", "HONDAPOWER", "HOVS", "HPAL", "HPIL",

            "HPL", "HSCL", "HSIL", "HTMEDIA", "HUBTOWN", "HUDCO", "HUHTAMAKI",

            "HYPERSOFT", "IBLFL", "IBREALEST", "IBULHSGFIN", "ICEMAKE", "ICICIBANK",

            "ICICIGI", "ICICIPRULI", "ICIL", "ICRA", "IDBI", "IDEA", "IDEAFORGE",

            "IDFC", "IDFCFIRSTB", "IEX", "IFBAGRO", "IFBIND", "IFCI", "IFGLEXPOR",

            "IGARASHI", "IGL", "IGPL", "IIFL", "IIFLSEC", "IITL", "IKIO",

            "IL&amp;FSENGG", "IL&amp;FSTRANS", "IMAGICAA", "IMFA", "IMPAL", "IMPEXFERRO",

            "INCREDIBLE", "INDBANK", "INDHOTEL", "INDIACEM", "INDIAGLYCO",

            "INDIAMART", "INDIANB", "INDIANCARD", "INDIANHUME", "INDIASHLTR",

            "INDIGO", "INDIGRID", "INDNIPPON", "INDOAMIN", "INDOBORAX", "INDOCO",

            "INDORAMA", "INDOSTAR", "INDOTECH", "INDOTHAI", "INDOWIND", "INDRAMEDCO",

            "INDUSINDBK", "INDUSIND", "INDUSTOWER", "INEOSSTYRO", "INFIBEAM",

            "INFINIUM", "INFOBEAN", "INFOMEDIA", "INFOSYS", "INFY", "INNOVACAP",

            "INNOVANA", "INOXGREEN", "INOXINDIA", "INOXWIND", "INSECTICID",

            "INSPIRISYS", "INTELLECT", "INTENTECH", "INTERARCH", "INTLCONV",

            "INVENTURE", "IOB", "IOC", "IOLCP", "IONEXCHANG", "IPCALAB",

            "IPL", "IRB", "IRCON", "IRCTC", "IREDA", "IRFC", "IRIS",

            "IRMENERGY", "ISEC", "ISFT", "ISMTLTD", "ITC", "ITDC", "ITDCEM",

            "ITI", "IVC", "IVP", "IWEL", "IZMO", "J&amp;KBANK", "JAGRAN",

            "JAGSNPHARM", "JAIBALAJI", "JAICORPLTD", "JAKHARIA", "JAMNAAUTO",

            "JASH", "JAYAGROGN", "JAYBARMARU", "JAYNECOIND", "JAYSREETEA", "JBCHEPHARM",

            "JBMA", "JCHAC", "JETKNIT", "JETFREIGHT", "JHS", "JINDALPHOT",

            "JINDALPOLY", "JINDALSAW", "JINDALSTEL", "JINDRILL", "JINDWORLD",

            "JIOFIN", "JISLDVREQS", "JISLJALEQS", "JITFINFRA", "JKCEMENT",

            "JKIL", "JKLAKSHMI", "JKPAPER", "JKTYRE", "JLHL", "JMA", "JMFINANCIL",

            "JNKINDIA", "JOCIL", "JPASSOCIAT", "JPINFRATEC", "JPOLYINVST",

            "JPPOWER", "JSL", "JSWENERGY", "JSWHL", "JSWINFRA", "JSWSTEEL",

            "JTEKTINDIA", "JTLIND", "JUBLFOOD", "JUBLINGREA", "JUBLPHARMA",

            "JUNIPER", "JUSTDIAL", "JWL", "JYOTHYLAB", "JYOTICNC", "JYOTISTRUC",

            "KABRAEXTRU", "KAJARIACER", "KAKATCEM", "KALAMANDIR", "KALYANI",

            "KALYANKJIL", "KAMATHOTEL", "KAMDHENU", "KAMOPAINTS", "KANANIIND",

            "KANORICHEM", "KANPRPLA", "KANSAINER", "KAPSTON", "KARMAENG",

            "KARURVYSYA", "KAUSHALYA", "KAVVERITEL", "KAYA", "KAYNES",

            "KBCGLOBAL", "KCP", "KCPSUGIND", "KDDL", "KEC", "KECL",

            "KEEPLEARN", "KEI", "KELLTONTEC", "KENNAMET", "KERNEX", "KESORAMIND",

            "KEYFINSERV", "KFINTECH", "KHADIM", "KHAICHEM", "KHANDSE",

            "KICL", "KILITCH", "KIMS", "KINGFA", "KIOCL", "KIRIINDUS",

            "KIRLOSBROS", "KIRLOSENG", "KIRLOSIND", "KIRLPNU", "KITEX", "KKCL",

            "KMSUGAR", "KNAGRI", "KNRCON", "KOKUYOCMLN", "KOLTEPATIL",

            "KOPRAN", "KOTAKBANK", "KOTYARK", "KPIGREEN", "KPIL", "KPITTECH",

            "KPRMILL", "KRBL", "KREBSBIO", "KRIDHANINF", "KRISHANA",

            "KRITI", "KRITIKA", "KRSNAA", "KRYSTAL", "KSB", "KSCL",

            "KSHITIJPOL", "KSL", "KSOLVES", "KTKBANK", "KTL", "KUANTUM",

            "L&amp;TFH", "LAGNAM", "LAKPRE", "LALPATHLAB", "LAMBODHARA", "LANCER",

            "LANDMARK", "LAOPALA", "LASA", "LATENTVIEW", "LAURUSLABS", "LAXMIMACH",

            "LEMONTREE", "LGBBROSLTD", "LGBFORGE", "LGHL", "LIBAS", "LIBERTSHOE",

            "LICHSGFIN", "LICI", "LIKHITHA", "LINC", "LINCOLN", "LINDEINDIA",

            "LLOYDSENGG", "LODHA", "LOKESHMACH", "LOTUSEYE", "LOVABLE", "LOYAL",

            "LPDC", "LT", "LTF", "LTIM", "LTTS", "LUMAXIND", "LUMAXTECH",

            "LUPIN", "LUXIND", "LYKALABS", "LYPSAGEMS", "M&amp;M", "M&amp;MFIN",

            "MAANALU", "MACOBSTECH", "MACPOWER", "MADHAV", "MADHUCON",

            "MADRASFERT", "MAGADSUGAR", "MAGNUM", "MAHABANK", "MAHAPEXLTD",

            "MAHASTEEL", "MAHESHWARI", "MAHICKRA", "MAHINDCIE", "MAHKTECH",

            "MAHLIFE", "MAHLOG", "MAHSCOOTER", "MAITHANALL", "MAITREYA",

            "MAJESCO", "MALLCOM", "MALUPAPER", "MANAKALUCO", "MANAKSIA",

            "MANAKSTEEL", "MANALIPETC", "MANAPPURAM", "MANCREDIT", "MANGALAM",

            "MANGCHEFER", "MANGLMCEM", "MANINDS", "MANINFRA", "MANKIND",

            "MANOMAY", "MANORAMA", "MANORG", "MANUGRAPH", "MANYAVAR",

            "MAPMYINDIA", "MARALOVER", "MARATHON", "MARCO", "MARICO",

            "MARINE", "MARKSANS", "MARPOL", "MARSHALL", "MARUTI", "MASFIN",

            "MASKINVEST", "MASTEK", "MATRIMONY", "MAWANASUG", "MAXESTATES",

            "MAXHEALTH", "MAXIND", "MAYURUNIQ", "MAZDOCK", "MBAPL", "MBECL",

            "MBLINFRA", "MCDOWELL-N", "MCLEODRUSS", "MCON", "MEGASOFT", "MEGASTAR",

            "MELSTAR", "MENONBE", "MEP", "METALFORGE", "METROBRAND", "METROPOLIS",

            "MFL", "MFSL", "MGEL", "MGL", "MHLXMIRU", "MICEL", "MIDHANI",

            "MILTON", "MINDACORP", "MINDSPACE", "MINDTECK", "MINDTREE", "MIRCELECTR",

            "MIRZAINT", "MITCON", "MITTAL", "MKPL", "MMFL", "MMP",

            "MMTC", "MODIRUBBER", "MODISNME", "MOHITIND", "MOIL", "MOKSH",

            "MOL", "MOLDTECH", "MOLDTKPAC", "MONARCH", "MONTEARLO", "MORARJEE",

            "MOREPENLAB", "MOTHERSON", "MOTILALOFS", "MPHASIS", "MPSLTD", "MRF",

            "MRO-TEK", "MRPL", "MSPL", "MSTCLTD", "MSUMI", "MTARTECH",

            "MTEDUCARE", "MTNL", "MUKANDLTD", "MUKKA", "MUKTAARTS", "MUNJALAU",

            "MUNJALSHOW", "MURUDCERA", "MUTHOOTFIN", "MUTHOOTMF", "NACLIND",

            "NAGAFERT", "NAGREEKEXP", "NAHARCAP", "NAHARINDUS", "NAHARPOLY",

            "NAHARSPING", "NAM-INDIA", "NARMADA", "NATHBIOGEN", "NATIONALUM",

            "NATNLSTEEL", "NAUKRI", "NAVA", "NAVINFLUOR", "NAVKARCORP",

            "NAVNETEDUL", "NBCC", "NBIFIN", "NCC", "NCLIND", "NDGL",

            "NDL", "NDRAUTO", "NDTV", "NECCLTD", "NECLIFE", "NELCAST",

            "NELCO", "NEOGEN", "NESCO", "NESTLEIND", "NETWEB", "NETWORK18",

            "NEULANDLAB", "NEWGEN", "NEXTMEDIA", "NFL", "NH", "NHPC",

            "NIACL", "NIBL", "NICCOPAR", "NIDAN", "NIITLTD", "NILA",

            "NILKAMAL", "NIPPOBATRY", "NIRAJ", "NIRMAN", "NITCO", "NITINSPIN",

            "NITIRAJ", "NKIND", "NLCINDIA", "NMDC", "NOCIL", "NOIDATOLL",

            "NORTHARC", "NOVAAGRI", "NPST", "NRAIL", "NRBBEARING", "NSIL",

            "NSLNISP", "NTPC", "NUCLEUS", "NURECA", "NUVAMA", "NUVOCO",

            "NXT-INFRA", "NYKAA", "OBEROIRLTY", "OCCL", "OFSS", "OIL",

            "OLECTRA", "OMAXAUTO", "OMAXE", "OMINFRAL", "ONELIFECAP",

            "ONEPOINT", "ONGC", "ONMOBILE", "ONWARDTEC", "OPTOCIRCUI",

            "ORBTEXP", "ORDTEL", "ORIANA", "ORICONENT", "ORIENTABRA",

            "ORIENTALTL", "ORIENTBELL", "ORIENTCEM", "ORIENTELEC", "ORIENTHOT",

            "ORIENTLTD", "ORIENTPPR", "ORISSAMINE", "ORTEL", "ORTINLAB",

            "OSIAHYPER", "OSWALAGRO", "OSWALGREEN", "OSWALSEEDS", "PAGEIND",

            "PAISALO", "PALREDTEC", "PANACEABIO", "PANAMAPET", "PANSARI",

            "PAR", "PARACABLES", "PARADEEP", "PARAGMILK", "PARAS",

            "PARKHOTELS", "PARSVNATH", "PASUPTAC", "PATANJALI", "PATELENG",

            "PATINTLOG", "PAVNAIND", "PAYTM", "PCBL", "PCJEWELLER",

            "PDMJEPAPER", "PDSL", "PEARLPOLY", "PEL", "PENIND", "PENINLAND",

            "PENTAGON", "PERFECT", "PERSISTENT", "PETRONET", "PFC", "PFIZER",

            "PFOCUS", "PGEL", "PGHH", "PGHL", "PILANIINVS", "PILITA",

            "PIONEEREMB", "PITTIENG", "PIXTRANS", "PKTEA", "PLASTIBLEN",

            "PLATIND", "PLAYMAR", "PNB", "PNBGILTS", "PNBHOUSING",

            "PNC", "PNCINFRA", "POKARNA", "POLICYBZR", "POLYCAB",

            "POLYMED", "POLYPLEX", "PONNIERODE", "POONAWALLA", "POWERGRID",

            "POWERINDIA", "POWERMECH", "PPAP", "PRADEEP", "PRAENG",

            "PRAJIND", "PRAKASH", "PRAKASHSTL", "PRATIKPAN", "PRECAM",

            "PRECWIRE", "PREMIEXPLN", "PREMIER", "PREMIERPOL", "PRESSMN",

            "PRESTIGE", "PRICOLLTD", "PRIMEFOCUS", "PRINCEPIPE", "PRITI",

            "PRIVISCL", "PROZONER", "PRSMJOHNSN", "PRUDENT", "PSB",

            "PSP", "PSPPROJECT", "PTC", "PTL", "PUNJABCHEM",

            "PURVA", "PVP", "PVRINOX", "QUESS", "QUICKHEAL",

            "RACE", "RADAAN", "RADHIKAJWE", "RADIANTCMS", "RADICO",

            "RADIOCITY", "RAILTEL", "RAIN", "RAINBOW", "RAJESHEXPO",

            "RAJNANDINI", "RAJOIL", "RAJRATAN", "RAJRAYON", "RAJSREESUG",

            "RAJTV", "RALLIS", "RAMANEWS", "RAMASTEEL", "RAMCOCEM",

            "RAMCOIND", "RAMCOSYS", "RAMKY", "RAMRAT", "RANASUG",

            "RANEENGINE", "RANEHOLDIN", "RATEGAIN", "RATNAMANI", "RATNAVEER",

            "RAYMOND", "RBA", "RBL", "RBLBANK", "RCF", "RCOM",

            "RECLTD", "REDINGTON", "REDTAPE", "REFEX", "REGENCERAM",

            "RELAXO", "RELCHEMQ", "RELIANCE", "RELIGARE", "RELINFRA",

            "REMSONSIND", "RENUKA", "REPCOHOME", "REPL", "REPRO",

            "RESPONIND", "RETAIL", "REVATHI", "RGL", "RHIM",

            "RICOAUTO", "RIIL", "RISHABH", "RITCO", "RITES",

            "RKDL", "RKEC", "RKFORGE", "RKSWAMY", "RML",

            "ROHLTD", "ROLEXRINGS", "ROLLT", "ROLTAL", "ROSSARI",

            "ROSSELLIND", "ROTO", "ROUTE", "RPGLIFE", "RPOWER",

            "RPPINFRA", "RSWM", "RSYSTEMS", "RTNINDIA", "RTNPOWER",

            "RUBFILA", "RUBYMILLS", "RUCHI", "RUCHINFRA", "RUCHIRA",

            "RUPA", "RUSHIL", "RUSTOMJEE", "RVHL", "RVNL",

            "SABAR", "SABEVENTS", "SABTNL", "SADBHAV", "SADBHIN",

            "SAFARI", "SAGARDEEP", "SAGCEM", "SAH", "SAHYADRI",

            "SAIL", "SAKAR", "SAKHTISUG", "SAKSOFT", "SAKUMA",

            "SALASAR", "SALONA", "SALSTEEL", "SALZERELEC", "SAMBHAAV",

            "SAMHI", "SAMPANN", "SANATHAN", "SANCO", "SANDESH",

            "SANDHAR", "SANDUMA", "SANGAMIND", "SANGHIIND", "SANGHVI",

            "SANGINITA", "SANOFI", "SANSERA", "SANTOSH", "SAPPHIRE",

            "SARDAEN", "SAREGAMA", "SARLAPOLY", "SASKEN", "SASTASUNDR",

            "SATIA", "SATIN", "SATINDLTD", "SBC", "SBCL", "SBFC",

            "SBGLP", "SBICARD", "SBILIFE", "SBIN", "SCAPDVR",

            "SCHAEFFLER", "SCHAND", "SCHNEIDER", "SCI", "SDBL",

            "SEAMECLTD", "SECL", "SECURCRED", "SECURKLOUD", "SEJALLTD",

            "SELAN", "SELMC", "SENCO", "SEPC", "SEQUENT",

            "SERVOTECH", "SESHAPAPER", "SETCO", "SETUINFRA", "SFL",

            "SGIL", "SGL", "SHAHALLOYS", "SHAIVAL", "SHAKTIPUMP",

            "SHALBY", "SHALPAINTS", "SHANKARA", "SHANTI", "SHANTIDOOR",

            "SHANTIGEAR", "SHARDA", "SHARDACROP", "SHARDAMOTR", "SHAREINDIA",

            "SHEELA", "SHEETAL", "SHEMAROO", "SHILPAMED", "SHIVALIC",

            "SHIVAMAUTO", "SHIVAMILLS", "SHIVATEX", "SHK", "SHOPERSTOP",

            "SHRADHA", "SHREDIGCEM", "SHREECEM", "SHREEPUSHK", "SHREERAMA",

            "SHRENIK", "SHREYANIND", "SHREYAS", "SHRIPISTON", "SHRIRAMFIN",

            "SHRIRAMPPS", "SHYAMMETL", "SICALLOG", "SIEMENS", "SIGACHI",

            "SIGIND", "SIKKO", "SIL", "SILGO", "SILINV",

            "SILLYMONKS", "SILVERTUC", "SIMBHALS", "SIMPLEXINF", "SINTERCOM",

            "SIRCA", "SIS", "SITINET", "SIYSIL", "SJLOGISTIC",

            "SJVN", "SKFINDIA", "SKIL", "SKIPPER", "SKMEGGPROD",

            "SKYGOLD", "SLONE", "SMARTLINK", "SMCGLOBAL", "SMLISUZU",

            "SMLT", "SMSLIFE", "SMSPHARMA", "SNOWMAN", "SOBHA",

            "SOFTTECH", "SOLARA", "SOLARINDS", "SOMANYCERA", "SOMATEX",

            "SOMICONVEY", "SONACOMS", "SONAMCLOCK", "SONATSOFTW", "SOTAC",

            "SOUTHBANK", "SOUTHWEST", "SPAL", "SPANDANA", "SPARC",

            "SPCENET", "SPECIALITY", "SPECTACLE", "SPECTRUM", "SPENCERS",

            "SPIC", "SPLIL", "SPLPETRO", "SPMLINFRA", "SPORTKING",

            "SREEL", "SRF", "SRHHYPOLTD", "SRIHARI", "SRIPIPES",

            "SRIVASAVI", "SRM", "SRPL", "SSDL", "SSWL",

            "STANLEY", "STAR", "STARHEALTH", "STARPAPER", "STARTECK",

            "STCINDIA", "STEELCAS", "STEELCITY", "STEELXIND", "STEL",

            "STERTOOLS", "STLTECH", "STOVEKRAFT", "STRACON", "STYLAMIND",

            "STYRENIX", "SUBEXLTD", "SUBROS", "SUDAAN", "SUDARSCHEM",

            "SUJANAUNI", "SUKHJITS", "SULA", "SUMICHEM", "SUMITOMO",

            "SUMMIT", "SUMMITSEC", "SUNCLAY", "SUNDARAM", "SUNDRMFAST",

            "SUNFLAG", "SUNPHARMA", "SUNREST", "SUNTECK", "SUNTV",

            "SUPERHOUSE", "SUPERSHAKT", "SUPRAJIT", "SUPREMEENG", "SUPREMEIND",

            "SUPRIYA", "SURAJEST", "SURANASOL", "SURANAT&amp;P", "SURANI",

            "SURATEX", "SURAJ", "SURYAAMBA", "SURYAROSNI", "SURYODAY",

            "SUTLEJTEX", "SUVEN", "SUVENPHAR", "SUVIDHAA", "SUZLON",

            "SVLL", "SVPGLOB", "SWANENERGY", "SWARAJENG", "SWELECTES",

            "SWIGGY", "SYMPHONY", "SYNCOMF", "SYNGENE", "SYRMA",

            "TAINWALCHM", "TAJGVK", "TAKE", "TALBROAUTO", "TANAA",

            "TANFACIND", "TANLA", "TARACHAND", "TARC", "TARIL",

            "TARMAT", "TARSONS", "TASTYBIT", "TATACHEM", "TATACOMM",

            "TATACONSUM", "TATAELXSI", "TATAINVEST", "TATAMOTORS", "TATAPOWER",

            "TATASTEEL", "TATATECH", "TATVA", "TBZ", "TCI",

            "TCIEXP", "TCNSBRANDS", "TCPLPACK", "TCS", "TDPOWERSYS",

            "TEAMLEASE", "TECHIN", "TECHM", "TECHNOPACK", "TEGA",

            "TEJASNET", "TEMBO", "TERASOFT", "TEXINFRA", "TEXMOPIPES",

            "TEXRAIL", "TFCILTD", "TGBHOTELS", "THANGAMAYL", "THEINVEST",

            "THEJO", "THERMAX", "THOMASCOOK", "THOMASCOTT",

            "THYROCARE", "TI", "TIDEWATER", "TIIL", "TIINDIA",

            "TIJARIA", "TIL", "TIMESGTY", "TIMETECHNO", "TIMKEN",

            "TIPSINDLTD", "TIRUMALCHM", "TIRUPATI", "TIRUPATIFL",

            "TITAGARH", "TITAN", "TMB", "TNPETRO", "TNPL",

            "TODAYS", "TOKYOPLAST", "TORNTPHARM", "TORNTPOWER", "TOTAL",

            "TOUCHWOOD", "TPHQ", "TPLPLASTEH", "TRACXN", "TRANSCHEM",

            "TRANSTEEL", "TRANSWIND", "TREJHARA", "TREL", "TRENT",

            "TRF", "TRIDENT", "TRIGYN", "TRIL", "TRITURBINE",

            "TRIVENI", "TRU", "TTKHLTCARE", "TTKPRESTIG", "TTML",

            "TUBEINVEST", "TULSI", "TUNWAL", "TV18BRDCST", "TVSELECT",

            "TVSHLTD", "TVSMOTOR", "TVSSRICHAK", "TVTODAY", "TVVISION",

            "UBL", "UCOBANK", "UDAICEMENT", "UDS", "UFLEX", "UFO",

            "UGARSUGAR", "UGROCAP", "UJAAS", "UJJIVAN", "UJJIVANSFB",

            "ULTRACEMCO", "UMAEXPORTS", "UMANGDAIRY", "UMESLTD", "UNICHEMLAB",

            "UNIDT", "UNIENTER", "UNIHEALTH", "UNIPARTS", "UNIPLY",

            "UNITDSPR", "UNITEDPOLY", "UNITEDTEA", "UNIVASTU", "UNIVCABLES",

            "UNIVPHOTO", "UNOMINDA", "UPL", "URBAN", "URJA",

            "USHAMART", "USK", "UTIAMC", "UTKARSHBNK", "UTTAMSUGAR",

            "V2RETAIL", "VADILAL", "VADIVARHE", "VAIBHAVGBL", "VAISHALI",

            "VAKRANGEE", "VALIANTLAB", "VALIANTORG", "VARDHMAN", "VARDMNPOLY",

            "VARROC", "VASCONEQ", "VASWANI", "VBL", "VEDL",

            "VEEKAYEM", "VELJAN", "VENKEYS", "VENUSPIPES", "VENUSREM",

            "VERA", "VERANDA", "VERTOZ", "VESUVIUS", "VETO",

            "VGUARD", "VHL", "VICEROY", "VIDHIING", "VIJAYA",

            "VIJIFIN", "VIKASECO", "VIKASLIFE", "VIKASPROP", "VIMTALABS",

            "VINATIORGA", "VINDHYATEL", "VINEETLAB", "VINNY", "VINYLINDIA",

            "VIPCLOTHNG", "VIPIND", "VIPPYSP", "VIPULLTD", "VIRINCHI",

            "VISAKAIND", "VISASTEEL", "VISESHINFO", "VISHAL", "VISHNU",

            "VISHWARAJ", "VITAL", "VIVIDHA", "VLEGOV", "VLIFEPRO",

            "VLSFINANCE", "VMART", "VMM", "VODAFONEIDEA", "VOLTAMP",

            "VOLTAS", "VRLLOG", "VSSL", "VSTIND", "VSTTILLERS",

            "VTL", "WABAG", "WALCHANNAG", "WALPAR", "WANBURY",

            "WEALTH", "WEBELSOLAR", "WEIZMANIND", "WEL", "WELCORP",

            "WELENT", "WELINV", "WELSPUNLIV", "WENDT", "WESTLIFE",

            "WEWIN", "WFL", "WHEELS", "WHIRLPOOL", "WILLAMAGOR",

            "WINDLAS", "WINDMACHIN", "WINSOL", "WIPRO", "WOCKPHARMA",

            "WONDERLA", "WORTH", "WPL", "WSI", "WSTCSTPAPR",

            "XCHANGING", "XPROINDIA", "YASHO", "YATHARTH", "YATRA",

            "YESBANK", "YUKEN", "ZAGGLE", "ZEAL", "ZEALERN",

            "ZEEMEDIA", "ZENITHEXPO", "ZENSARTECH", "ZENTEC", "ZFCVINDIA",

            "ZIMLAB", "ZODIAC", "ZOTA", "ZUARI", "ZUARIIND",

            "ZYDUSLIFE", "ZYDUSWELL",

            "NAPEROL", "PANASONIC", "PURETROP", "MISHRA", "KELLTON",

            "INFOLLION", "SIGNATURE",

            # ----- Additional NSE names for broader Top-20 scan -----

            "AARTIDRUGS", "ADANIENSOL", "ANLON", "ANTONYWASTE", "ARCHEAN", "BASILIC", "CAMEXLTD", "CINDRELL", "DIAMONDPOWER", "ENRICH", "GREENCHEF", "PIIND", "KOTAKGOLD", "AGARWALFT",

            "ARYAMAN", "CROWNTOURS", "GENCON", "HEALTHYLIFE", "JETAIRWAYS", "FIDELIT",

        ]

        for t in *in*nse:

            key = f"{t}.NS"

            if key not in db:

                db[key] = {"name": t.replace("_", " ").title(), "region": "IN", "exchange": "NSE"}

        # BSE versions - ALL NSE stocks are dual-listed + extras

        *bse = [t for t in* in_nse]

        *bse*extra = ["NAPEROL", "PANASONIC", "PURETROP", "MISHRA", "KELLTON", "INFOLLION", "SIGNATURE"]

        *bse.extend(*bse_extra)

        for t in _bse:

            key = f"{t}.BO"

            if key not in db:

                db[key] = {"name": db.get(f"{t}.NS", {}).get("name", t.replace("_", " ").title()),

                           "region": "IN", "exchange": "BSE"}

        # Company name overrides for better display

        _names = {

            "AAPL": "Apple Inc", "MSFT": "Microsoft", "NVDA": "NVIDIA", "AMZN": "Amazon",

            "META": "Meta Platforms", "GOOGL": "Alphabet A", "GOOG": "Alphabet C",

            "TSLA": "Tesla", "JPM": "JPMorgan Chase", "V": "Visa", "JNJ": "Johnson &amp; Johnson",

            "WMT": "Walmart", "PG": "Procter &amp; Gamble", "HD": "Home Depot",

            "MA": "Mastercard", "XOM": "Exxon Mobil", "LLY": "Eli Lilly",

            "AVGO": "Broadcom", "COST": "Costco", "CRM": "Salesforce", "NFLX": "Netflix",

            "ADBE": "Adobe", "AMD": "AMD", "DIS": "Disney", "NKE": "Nike",

            "KO": "Coca-Cola", "BAC": "Bank of America", "ORCL": "Oracle",

            "CSCO": "Cisco", "GME": "GameStop", "AMC": "AMC Entertainment",

            "SPY": "S&amp;P 500 ETF", "QQQ": "Nasdaq 100 ETF", "IWM": "Russell 2000 ETF",

            "PLTR": "Palantir", "SOFI": "SoFi", "RDDT": "Reddit Inc", "COIN": "Coinbase",

            "MSTR": "MicroStrategy", "MARA": "Marathon Digital", "RIOT": "Riot Platforms",

            "SMCI": "Super Micro", "ARM": "Arm Holdings", "HOOD": "Robinhood",

            "RBLX": "Roblox", "SNAP": "Snap Inc", "UBER": "Uber", "SHOP": "Shopify",

            "SNOW": "Snowflake", "CRWD": "CrowdStrike", "ZS": "Zscaler", "NET": "Cloudflare",

            "DDOG": "Datadog", "PANW": "Palo Alto Networks", "FTNT": "Fortinet",

            "DASH": "DoorDash", "ABNB": "Airbnb", "SQ": "Block Inc", "AFRM": "Affirm",

            "NU": "Nu Holdings", "RIVN": "Rivian", "LCID": "Lucid", "GM": "General Motors",

            "F": "Ford Motor", "BA": "Boeing", "LMT": "Lockheed Martin",

            "NOC": "Northrop Grumman", "RTX": "RTX Corp", "GE": "GE Aerospace",

            "CAT": "Caterpillar", "DE": "John Deere", "HON": "Honeywell",

            "FDX": "FedEx", "UPS": "UPS", "UNP": "Union Pacific",

            "NEE": "NextEra Energy", "DUK": "Duke Energy", "SO": "Southern Co",

            "D": "Dominion Energy", "T": "AT&amp;T", "VZ": "Verizon", "TMUS": "T-Mobile",

            "CMCSA": "Comcast", "CHTR": "Charter Communications",

            "PFE": "Pfizer", "MRK": "Merck", "BMY": "Bristol-Myers Squibb",

            "ABBV": "AbbVie", "AMGN": "Amgen",

            "GILD": "Gilead Sciences", "VRTX": "Vertex", "REGN": "Regeneron",

            "ISRG": "Intuitive Surgical", "SYK": "Stryker", "BSX": "Boston Scientific",

            "ABT": "Abbott Labs", "TMO": "Thermo Fisher", "DHR": "Danaher",

            "SBUX": "Starbucks", "MCD": "McDonald's", "CMG": "Chipotle",

            "YUM": "Yum! Brands", "DPZ": "Domino's", "LOW": "Lowe's",

            "TGT": "Target", "TJX": "TJX Companies",

            "ROST": "Ross Stores", "DG": "Dollar General", "DLTR": "Dollar Tree",

            "BKNG": "Booking Holdings", "MAR": "Marriott", "HLT": "Hilton",

        }

        for t, name in _names.items():

            if t in db:

                db[t]["name"] = name

        self.ticker_db = db

        [log.info](http://log.info)(f"Built ticker database: {len(db)} tickers")

    def *show*autocomplete(self, event=None):

        """Show ticker suggestion dropdown when typing."""

        query = self.ticker_var.get().strip().upper()

        self._hide_autocomplete()

        if len(query) &lt; 2 or not hasattr(self, "ticker_db") or not self.ticker_db:

            return

        matches = []

        for ticker, meta in self.ticker_db.items():

            name = meta.get("name", "")

            region = meta.get("region", "US")

            exchange = meta.get("exchange", "")

            ticker_hit = query in ticker

            name_hit = query in name.upper() if name else False

            if ticker_hit or name_hit:

                score = 0

                if ticker.startswith(query):

                    score = 130

                elif ticker_hit:

                    score = 80

                if name_hit and not ticker_hit:

                    score = 50

                matches.append((score, ticker, name, region, exchange))

        if not matches:

            return

        matches.sort(key=lambda x: (-x[0], x[1]))

        matches = matches[:15]

        self._ac_popup = ctk.CTkToplevel(self)

        self._ac_popup.title("")

        self._ac_popup.attributes("-topmost", True)

        try:

            x = self.ticker_entry.winfo_rootx()

            y = self.ticker_entry.winfo_rooty() + self.ticker_entry.winfo_height()

            w = self.ticker_entry.winfo_width()

        except Exception:

            x, y, w = 200, 300, 290

        h = min(len(matches) * 42 + 55, 580)

        self._ac_popup.geometry(f"{w + 60}x{h}+{x}+{y}")

        ac_frame = ctk.CTkFrame(self._ac_popup, fg_color=Theme.CARD, corner_radius=8, border_width=1, border_color="#33ff33")

        ac_frame.pack(fill="both", expand=True)

        ctk.CTkLabel(ac_frame, text=f"  {len(matches)} matches - click to analyze",

                     font=ctk.CTkFont(size=10, weight="bold"), text_color=[Theme.BLUE](http://Theme.BLUE)).pack(anchor="w", padx=10, pady=(8, 4))

        scroll = ctk.CTkScrollableFrame(ac_frame, height=min(len(matches) * 40, 520))

        scroll.pack(fill="both", expand=True, padx=4, pady=(0, 6))

        for score, ticker, name, region, exchange in matches:

            row = ctk.CTkFrame(scroll, fg_color="transparent")

            row.pack(fill="x", pady=1)

            rflag = "US" if region == "US" else "IN"

            ex_badge = f" ({exchange})" if exchange and exchange not in ("NYSE/NASDAQ",) else ""

            show_ticker = ticker.split(".")[0] if region == "IN" else ticker

            label_text = f"  {rflag}  {show_ticker:&lt;14s} {name[:40]}{ex_badge}"

            btn = ctk.CTkButton(row, text=label_text, anchor="w",

                                font=ctk.CTkFont(size=12, weight="bold"),

                                fg_color="transparent", hover_color="#00e5ff",

                                text_color=[Theme.BLUE](http://Theme.BLUE),

                                command=lambda t=ticker: self._select_ticker(t))

            btn.pack(fill="x")

        self._ac_popup.bind("&lt;Escape&gt;", lambda e: self._hide_autocomplete())

        self._ac_click_handler = self.bind_all("&lt;Button-1&gt;", lambda e: self._ac_check_click(e), add="+")

    def *ac*check_click(self, event):

        """Close popup only if click is outside the popup AND outside the entry."""

        if not self._ac_popup or not self._ac_popup.winfo_exists():

            return

        try:

            w = event.widget

            popup_str = str(self._ac_popup)

            while w is not None:

                ws = str(w)

                if ws == popup_str:

                    return  # clicked inside popup - keep open

                if w == self.ticker_entry:

                    return  # clicked in the search entry - keep open

                try:

                    w = w.master

                except Exception:

                    break

            self._hide_autocomplete()

        except Exception:

            self._hide_autocomplete()

    def *hide*autocomplete(self, event=None):

        if self._ac_popup and self._ac_popup.winfo_exists():

            try:

                self._ac_popup.destroy()

            except Exception:

                pass

            self._ac_popup = None

        if hasattr(self, "_ac_click_handler") and self._ac_click_handler:

            try:

                self.unbind_all(self._ac_click_handler)

            except Exception:

                pass

            self._ac_click_handler = None

    def *select*ticker(self, ticker):

        self._hide_autocomplete()

        if self._ac_trace:

            try:

                self.ticker_var.trace_remove("write", self._ac_trace)

            except Exception:

                pass

            self._ac_trace = None

        self.ticker_var.set(ticker)

        self._ac_trace = self.ticker_var.trace_add("write", lambda *args: self._show_autocomplete())

        self.fetch_data()

    def *start*autocomplete(self):

        """Called once after UI is built to hook up trace."""

        self._ac_trace = self.ticker_var.trace_add("write", lambda *args: self._show_autocomplete())

    # ---- tabs ----

    def *build*tabs(self):

        self.tabs = ctk.CTkTabview(self, anchor="w", segmented_button_fg_color="#1a1a1a",

                                   segmented_button_selected_color=[Theme.BLUE](http://Theme.BLUE),

                                   segmented_button_selected_hover_color="#00e5ff",

                                   segmented_button_unselected_color="#1a1a1a",

                                   segmented_button_unselected_hover_color="#33ff33",

                                   text_color="white", corner_radius=12, border_width=1, border_color="#33ff33")

        self.tabs.grid(row=0, column=1, sticky="nsew", padx=15, pady=15)

        try:

            self.tabs._segmented_button.configure(font=ctk.CTkFont(size=14, weight="bold"), height=40)

        except Exception:

            pass

        # NOTE: Backtest tab removed

        for name in ["Home", "Overview", "Charts", "Fundamental", "Technical", "Score",

                     "News", "AI Summary", "Chat", "Forecast", "Trending", "Top 20"]:

            self.tabs.add(name)

        self._build_home_tab()

        self._build_top20_tab()      # build the in-app Top 20 scores tab

        self.update_trending_tab()   # eagerly populate - don't wait for fetch_data

    def analyze_ticker(self, ticker):

        self.ticker_var.set(ticker)

        self.tabs.set("Overview")

        self.fetch_data()

    # ---- fetch ----

    def fetch_data(self):

        if self._fetching:

            self.toast("Already fetching...", Theme.YELLOW)

            return

        raw = self.ticker_var.get().strip().upper()

        try:

            ticker = sanitize_ticker(raw)

        except ValueError as e:

            messagebox.showwarning("Warning", str(e))

            return

        self.status_var.set(f"Fetching {ticker}...")

        threading.Thread(target=self._fetch_thread, args=(ticker,), daemon=True).start()

    def *fetch*thread(self, ticker):

        with self._fetch_lock:

            self._fetching = True

        try:

            def getit():

                stock = yf.Ticker(ticker)

                data = stock.history(period=self.period_var.get())

                if data.empty:

                    raise ValueError("No data")

                try:

                    info = [stock.info](http://stock.info)

                except Exception:

                    info = {}

                return data, info

            data, info = retry_call(getit, tries=3)

            company_name = info.get("shortName", info.get("longName", ""))

            news = NewsFetcher.get_news(ticker, company_name)

            [DataCache.save](http://DataCache.save)_stock_data(ticker, data, info)

            self.current_data = data

            self.current_info = info

            self.current_ticker = ticker

            self.current_news = news

            self.after(0, self.update_all_tabs)

            self.after(0, lambda: self.status_var.set(f"OK {ticker} | {len(data)} bars | {len(news)} news"))

            self.after(0, lambda: self.toast(f"{ticker} loaded", [Theme.GREEN](http://Theme.GREEN)))

            if self.autorefresh_switch.get():

                if [self.auto](http://self.auto)_refresh_job:

                    self.after_cancel([self.auto](http://self.auto)_refresh_job)

                [self.auto](http://self.auto)_refresh_job = self.after(60000, self.fetch_data)

        except Exception as e:

            log.exception("fetch failed")

            data, info = DataCache.load_stock_data(ticker, allow_stale=True)

            if data is not None:

                self.current_data = data

                self.current_info = info

                self.current_ticker = ticker

                self.current_news = []

                self.after(0, self.update_all_tabs)

                self.after(0, lambda: self.status_var.set(f"Offline {ticker} loaded"))

            else:

                err = str(e)

                self.after(0, lambda: messagebox.showerror("Error", f"Failed: {err}"))

                self.after(0, lambda: self.status_var.set("Error"))

        finally:

            with self._fetch_lock:

                self._fetching = False

    def load_offline(self):

        cached = DataCache.get_cached_tickers()

        if not cached:

            messagebox.showinfo("Info", "No offline cache yet.")

            return

        win = ctk.CTkToplevel(self)

        win.title("Load Offline")

        win.geometry("350x400")

        box = tk.Listbox(win, bg="#1a1a1a", fg="white", selectbackground=Theme.ACCENT, font=("Segoe UI", 12))

        box.pack(fill="both", expand=True, padx=15, pady=15)

        for t in cached:

            box.insert(tk.END, t)

        def load_sel():

            sel = box.curselection()

            if sel:

                t = box.get(sel[0])

                data, info = DataCache.load_stock_data(t, allow_stale=True)

                self.current_data = data

                self.current_info = info

                self.current_ticker = t

                self.current_news = []

                self.ticker_var.set(t)

                self.update_all_tabs()

                self.status_var.set(f"Offline {t}")

                win.destroy()

                self.tabs.set("Overview")

        ctk.CTkButton(win, text="Load", fg_color=Theme.ACCENT, command=load_sel).pack(pady=10)

        self._raise_toplevel(win)

    def update_all_tabs(self):

        for fn in [self.update_overview, self.update_charts, self.update_fundamental, self.update_technical,

                   self.update_scorecard, self.update_news, self.update_ai_summary,

                   self.update_chat_tab, self.update_forecast_tab, self.update_trending_tab]:

            try:

                fn()

            except Exception as e:

                log.exception(e)

    # ---- Home Dashboard ----

    def *build*home_tab(self):

        tab = [self.tabs.tab](http://self.tabs.tab)("Home")

        for w in tab.winfo_children():

            w.destroy()

        hdr = page_heading(tab, "HOME", "Market Dashboard",

                           "Live US &amp; India movers - indices - market clocks",

                           accent=Theme.ACCENT)

        ctk.CTkButton(hdr, text="Daily Top 20 Scores", fg_color="#ffcc00", text_color="#000000",

                      font=ctk.CTkFont(size=12, weight="bold"), height=32,

                      command=[self.open](http://self.open)_top20_scores).pack(side="right", padx=10)

        refresh_btn = ctk.CTkButton(hdr, text="REFRESH", fg_color=[Theme.BLUE](http://Theme.BLUE),

                                    font=ctk.CTkFont(size=12, weight="bold"),

                                    height=32, command=self.refresh_market_data)

        refresh_btn.pack(side="right", padx=10)

        [self.market](http://self.market)_status = ctk.CTkLabel(hdr, text="Ready", text_color=Theme.TEXT_MUTED,

                                          font=ctk.CTkFont(size=12))

        [self.market](http://self.market)_status.pack(side="right", padx=10)

        self.home_scroll = ctk.CTkScrollableFrame(tab, fg_color="transparent")

        self.home_scroll.pack(fill="both", expand=True, padx=10, pady=5)

        clock_row = ctk.CTkFrame(self.home_scroll, fg_color="transparent")

        clock_row.pack(fill="x", pady=(0, 10))

        clock_row.grid_columnconfigure(0, weight=1)

        clock_row.grid_columnconfigure(1, weight=1)

        for idx, (title, tz, hours_str, pfx, clr) in enumerate([

            ("NYSE  -  New York", "Eastern Time (ET)", "9:30 AM - 4:00 PM", "ny", [Theme.BLUE](http://Theme.BLUE)),

            ("NSE  -  Mumbai", "India Standard Time (IST)", "9:15 AM - 3:30 PM", "in", Theme.PURPLE),

        ]):

            card = ctk.CTkFrame(clock_row, fg_color=Theme.CARD, corner_radius=10,

                                border_width=1, border_color="#33ff33")

            card.grid(row=0, column=idx, sticky="nsew", padx=(0, 5) if idx == 0 else (5, 0))

            ctk.CTkLabel(card, text=title, font=ctk.CTkFont(size=17, weight="bold"), text_color=clr).pack(anchor="w", padx=18, pady=(14, 2))

            ctk.CTkLabel(card, text=tz, font=ctk.CTkFont(size=10), text_color=Theme.TEXT_MUTED).pack(anchor="w", padx=18)

            sf = ctk.CTkFrame(card, fg_color="transparent")

            sf.pack(anchor="w", padx=18, pady=(10, 4))

            setattr(self, f"{pfx}_dot", ctk.CTkFrame(sf, width=12, height=12, corner_radius=6, fg_color="#39ff14"))

            getattr(self, f"{pfx}_dot").pack(side="left", padx=(0, 8))

            lbl = ctk.CTkLabel(sf, text="CHECKING...", font=ctk.CTkFont(size=13, weight="bold"), text_color="#aaaaaa")

            lbl.pack(side="left")

            setattr(self, f"{pfx}_status_label", lbl)

            tl = ctk.CTkLabel(card, text="--:--:--", font=ctk.CTkFont(family="Consolas", size=34, weight="bold"), text_color="white")

            tl.pack(anchor="w", padx=18, pady=(6, 2))

            setattr(self, f"{pfx}_time_label", tl)

            cd = ctk.CTkLabel(card, text="--", font=ctk.CTkFont(size=11), text_color=Theme.TEXT_MUTED)

            cd.pack(anchor="w", padx=18, pady=(0, 4))

            setattr(self, f"{pfx}_countdown_label", cd)

            ctk.CTkLabel(card, text=f"Trading: {hours_str}", font=ctk.CTkFont(size=10), text_color="#aaaaaa").pack(anchor="w", padx=18, pady=(2, 14))

        self.update_market_clock()

        self.indices_frame = ctk.CTkFrame(self.home_scroll, fg_color="transparent")

        self.indices_frame.pack(fill="x", pady=(0, 12))

        grid = ctk.CTkFrame(self.home_scroll, fg_color="transparent")

        grid.pack(fill="both", expand=True)

        grid.grid_columnconfigure(0, weight=1)

        grid.grid_columnconfigure(1, weight=1)

        for idx, (section_title, attr_name, accent_color) in enumerate([

            ("US MARKET", "us_tables_frame", [Theme.BLUE](http://Theme.BLUE)),

            ("INDIA MARKET", "in_tables_frame", Theme.PURPLE),

        ]):

            col = ctk.CTkFrame(grid, fg_color="transparent")

            col.grid(row=0, column=idx, sticky="nsew", padx=(0, 5) if idx == 0 else (5, 0))

            ctk.CTkLabel(col, text=section_title, font=ctk.CTkFont(size=16, weight="bold"), text_color=accent_color).pack(anchor="w", pady=(0, 8))

            tbl = ctk.CTkFrame(col, fg_color="transparent")

            tbl.pack(fill="both", expand=True)

            setattr(self, attr_name, tbl)

        self.after(400, self.refresh_market_data)

    def update_market_clock(self):

        try:

            ny = MarketClock.get_nyse_status()

            self.ny_time_label.configure(text=ny["now"].strftime("%I:%M:%S %p"))

            is_open = ny["is_open"]

            self.ny_status_label.configure(text="LIVE" if is_open else "CLOSED",

                                           text_color=[Theme.GREEN](http://Theme.GREEN) if is_open else [Theme.RED](http://Theme.RED))

            self.ny_dot.configure(fg_color=[Theme.GREEN](http://Theme.GREEN) if is_open else [Theme.RED](http://Theme.RED))

            self.ny_countdown_label.configure(text=f"{ny['event_name']} {MarketClock.format_delta(ny['delta'])}")

            ns = MarketClock.get_nse_status()

            [self.in](http://self.in)_time_label.configure(text=ns["now"].strftime("%I:%M:%S %p"))

            is_open2 = ns["is_open"]

            [self.in](http://self.in)_status_label.configure(text="LIVE" if is_open2 else "CLOSED",

                                           text_color=[Theme.GREEN](http://Theme.GREEN) if is_open2 else [Theme.RED](http://Theme.RED))

            [self.in](http://self.in)_dot.configure(fg_color=[Theme.GREEN](http://Theme.GREEN) if is_open2 else [Theme.RED](http://Theme.RED))

            [self.in](http://self.in)_countdown_label.configure(text=f"{ns['event_name']} {MarketClock.format_delta(ns['delta'])}")

        except Exception:

            pass

        self.after(1000, self.update_market_clock)

    def refresh_market_data(self):

        [self.market](http://self.market)_status.configure(text="Scanning markets...", text_color="#39ff14")

        threading.Thread(target=self._market_scan_thread, daemon=True).start()

    def *market*scan_thread(self):

        indices = MarketScanner.get_indices()

        us = MarketScanner.scan_market(US_TICKERS, "US")

        inr = MarketScanner.scan_market(INDIA_TICKERS, "India")

        self.after(0, lambda: self.render_market_dashboard(indices, us, inr))

    def render_market_dashboard(self, indices, us_results, in_results):

        for w in self.indices_frame.winfo_children():

            w.destroy()

        if indices:

            strip = ctk.CTkFrame(self.indices_frame, fg_color=Theme.CARD, corner_radius=10, border_width=1, border_color="#33ff33")

            strip.pack(fill="x")

            inner = ctk.CTkFrame(strip, fg_color="transparent")

            inner.pack(fill="x", padx=10, pady=10)

            for name, d in indices.items():

                pct = d["change_pct"]

                clr = [Theme.GREEN](http://Theme.GREEN) if pct &gt;= 0 else [Theme.RED](http://Theme.RED)

                chip = ctk.CTkFrame(inner, fg_color="transparent")

                chip.pack(side="left", padx=12, pady=2)

                ctk.CTkLabel(chip, text=name, font=ctk.CTkFont(size=10), text_color=Theme.TEXT_MUTED).pack()

                ctk.CTkLabel(chip, text=f"{d['price']:,.2f}", font=ctk.CTkFont(size=18, weight="bold"), text_color="white").pack()

                ctk.CTkLabel(chip, text=f"{pct:+.2f}%", font=ctk.CTkFont(size=12, weight="bold"), text_color=clr).pack()

        self.render_market_column([self.us](http://self.us)_tables_frame, us_results)

        self.render_market_column([self.in](http://self.in)_tables_frame, in_results)

        total = len(us_results) + len(in_results)

        [self.market](http://self.market)_status.configure(text=f"Updated {[datetime.now](http://datetime.now)().strftime('%H:%M')}  -  {total} stocks",

                                     text_color=[Theme.GREEN](http://Theme.GREEN))

    def render_market_column(self, parent, results, market_prefix=""):

        for w in parent.winfo_children():

            w.destroy()

        if not results:

            ctk.CTkLabel(parent, text="No data - click Refresh", text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=13)).pack(pady=30)

            return

        gainers, losers, volume, turnover = MarketScanner.get_movers(results)

        def _tbl(title, rows, key, accent):

            card = ctk.CTkFrame(parent, fg_color=Theme.CARD, corner_radius=8, border_width=1, border_color="#33ff33")

            card.pack(fill="x", pady=3)

            hf = ctk.CTkFrame(card, fg_color="transparent")

            hf.pack(fill="x", padx=12, pady=(8, 4))

            ctk.CTkLabel(hf, text=title, font=ctk.CTkFont(size=12, weight="bold"), text_color=accent).pack(side="left")

            ctk.CTkLabel(hf, text="PRICE", font=ctk.CTkFont(size=9), text_color=Theme.TEXT_MUTED, width=65).pack(side="right")

            ctk.CTkLabel(hf, text="CHANGE", font=ctk.CTkFont(size=9), text_color=Theme.TEXT_MUTED, width=65).pack(side="right", padx=(0, 2))

            for i, r in enumerate(rows[:8]):

                chg = r["change_pct"]

                clr = [Theme.GREEN](http://Theme.GREEN) if chg &gt;= 0 else [Theme.RED](http://Theme.RED)

                row = ctk.CTkFrame(card, fg_color="#1a1a1a" if i % 2 == 0 else "transparent", corner_radius=4)

                row.pack(fill="x", padx=6, pady=1)

                btn = ctk.CTkButton(row, text=r["ticker"], width=75, anchor="w",

                                    font=ctk.CTkFont(size=12, weight="bold"),

                                    fg_color="transparent", hover_color="#33ff33",

                                    text_color=[Theme.BLUE](http://Theme.BLUE),

                                    command=lambda t=r["ticker"]: self.analyze_ticker(t))

                btn.pack(side="left", padx=(6, 0), pady=2)

                sym = "Rs " if ".NS" in r["ticker"] else "$"

                ctk.CTkLabel(row, text=f"{sym}{r['price']:.2f}", width=65, anchor="e", font=ctk.CTkFont(size=11), text_color="#cccccc").pack(side="right", pady=4)

                ctk.CTkLabel(row, text=f"{chg:+.2f}%", width=65, anchor="e", font=ctk.CTkFont(size=11, weight="bold"), text_color=clr).pack(side="right", padx=4, pady=4)

            ctk.CTkLabel(card, text="").pack(pady=2)

        *tbl("TOP GAINERS", gainers, "change*pct", [Theme.GREEN](http://Theme.GREEN))

        *tbl("TOP LOSERS", losers, "change*pct", [Theme.RED](http://Theme.RED))

        _tbl("TOP VOLUME", volume, "volume", [Theme.BLUE](http://Theme.BLUE))

        _tbl("TOP TURNOVER", turnover, "turnover", Theme.YELLOW)

    # ---- Overview ----

    def *show*welcome_overview(self):

        tab = [self.tabs.tab](http://self.tabs.tab)("Overview")

        for w in tab.winfo_children():

            w.destroy()

        ctk.CTkLabel(tab, text="Welcome to Stock Analyzer Pro", font=ctk.CTkFont(size=32, weight="bold"), text_color="#00e5ff").pack(pady=(60, 10))

        ctk.CTkLabel(tab, text="v3.5.1  Clean Edition", font=ctk.CTkFont(size=14, weight="bold"), text_color="#ff2d95").pack()

        ctk.CTkLabel(tab, text="Use the Home tab for live market movers, or enter a ticker in the sidebar and press F5", font=ctk.CTkFont(size=14), text_color="#aaaaaa").pack(pady=15)

        ctk.CTkButton(tab, text="GO TO MARKET DASHBOARD", fg_color=[Theme.BLUE](http://Theme.BLUE), height=44, width=260, font=ctk.CTkFont(size=13, weight="bold"), command=lambda: self.tabs.set("Home")).pack(pady=10)

        tips = ctk.CTkFrame(tab)

        tips.pack(pady=20, padx=40, fill="x")

        ctk.CTkLabel(tips, text="What's new in v3.5.1", font=ctk.CTkFont(size=15, weight="bold"), text_color=Theme.PURPLE).pack(pady=(10, 5))

        for line in ["All underscore / markdown-link corruption fixed", "Heading overlap fixed with grid layout",

                     "F5/Analyze now works with focus guard", "plt.close() memory leak fixed",

                     "Forecast GBM drift corrected, seed removed", "RSI Wilder, ATR Wilder",

                     "API keys encrypted via keyring", "yfinance retry + 4h cache TTL",

                     "Chart theme-aware", "Watchlist CTk"]:

            ctk.CTkLabel(tips, text=f"* {line}", anchor="w", font=ctk.CTkFont(size=12)).pack(anchor="w", padx=20, pady=2)

    def *clear*tab(self, name):

        tab = [self.tabs.tab](http://self.tabs.tab)(name)

        for w in tab.winfo_children():

            w.destroy()

        return tab

    def update_overview(self):

        tab = self._clear_tab("Overview")

        info = self.current_info or {}

        data = self.current_data

        if data is None:

            self._show_welcome_overview()

            return

        name = info.get("longName", self.current_ticker)

        header = ctk.CTkFrame(tab, fg_color=Theme.CARD, corner_radius=12, border_width=1, border_color="#33ff33")

        header.pack(fill="x", padx=10, pady=(10, 8))

        inner = ctk.CTkFrame(header, fg_color="transparent")

        inner.pack(fill="x", padx=18, pady=14)

        ctk.CTkLabel(inner, text=self.current_ticker, font=ctk.CTkFont(size=32, weight="bold"), text_color="#39ff14").pack(anchor="w")

        ctk.CTkLabel(inner, text=name, font=ctk.CTkFont(size=18, weight="bold"), text_color="#ffffff").pack(anchor="w", pady=(2, 0))

        ctk.CTkLabel(inner, text=f"{info.get('sector', 'N/A')} | {info.get('industry', 'N/A')} | {info.get('country', 'N/A')}", font=ctk.CTkFont(size=12), text_color="#aaaaaa").pack(anchor="w", pady=(4, 0))

        cp = data["Close"].iloc[-1]

        pp = data["Close"].iloc[-2] if len(data) &gt; 1 else cp

        change = cp - pp

        change_pct = (change / pp) * 100 if pp else 0

        color = [Theme.GREEN](http://Theme.GREEN) if change &gt;= 0 else [Theme.RED](http://Theme.RED)

        grid = ctk.CTkFrame(tab, fg_color="transparent")

        grid.pack(fill="x", padx=10, pady=5)

        grid.grid_columnconfigure((0, 1, 2, 3), weight=1)

        sym = currency_symbol(self.current_ticker)

        cards = [("Current Price", f"{sym}{cp:.2f}", "white"),

                 ("Change", f"{change:+.2f} ({change_pct:+.2f}%)", color),

                 ("Day High", f"{sym}{data['High'].iloc[-1]:.2f}", [Theme.GREEN](http://Theme.GREEN)),

                 ("Day Low", f"{sym}{data['Low'].iloc[-1]:.2f}", [Theme.RED](http://Theme.RED)),

                 ("Volume", f"{data['Volume'].iloc[-1] / 1e6:.2f}M", [Theme.BLUE](http://Theme.BLUE)),

                 ("52W High", f"{sym}{info.get('fiftyTwoWeekHigh', 'N/A')}", [Theme.GREEN](http://Theme.GREEN)),

                 ("52W Low", f"{sym}{info.get('fiftyTwoWeekLow', 'N/A')}", [Theme.RED](http://Theme.RED)),

                 ("Market Cap", format_number(info.get("marketCap"), sym), Theme.YELLOW)]

        for i, (label, val, clr) in enumerate(cards):

            c = ctk.CTkFrame(grid)

            c.grid(row=i // 4, column=i % 4, padx=5, pady=5, sticky="nsew")

            ctk.CTkLabel(c, text=label, text_color="#aaaaaa", font=ctk.CTkFont(size=12)).pack(anchor="w", padx=12, pady=(10, 0))

            ctk.CTkLabel(c, text=str(val), font=ctk.CTkFont(size=18, weight="bold"), text_color=clr).pack(anchor="w", padx=12, pady=(0, 10))

        summary = info.get("longBusinessSummary", "")

        if summary:

            box = ctk.CTkFrame(tab)

            box.pack(fill="both", expand=True, padx=10, pady=10)

            ctk.CTkLabel(box, text="Business Summary", font=ctk.CTkFont(size=17, weight="bold"), text_color=[Theme.BLUE](http://Theme.BLUE)).pack(anchor="w", padx=15, pady=(10, 5))

            txt = ctk.CTkTextbox(box, wrap="word", font=ctk.CTkFont(family="Segoe UI", size=15), height=200, text_color="#ffffff")

            txt.pack(fill="both", expand=True, padx=15, pady=(0, 15))

            txt.insert("1.0", summary)

            txt.configure(state="disabled")

    # ---- Charts ----

    def update_charts(self):

        tab = self._clear_tab("Charts")

        if self.current_data is None:

            return

        page_heading(tab, "CHARTS", f"Professional charts - {self.current_ticker}", accent=[Theme.BLUE](http://Theme.BLUE))

        ctrl = ctk.CTkFrame(tab)

        ctrl.pack(fill="x", padx=10, pady=5)

        ctk.CTkLabel(ctrl, text="Chart Style:", font=ctk.CTkFont(size=12, weight="bold"), text_color="#00e5ff").pack(side="left", padx=(12, 8), pady=8)

        self.chart_type = ctk.StringVar(value=self.chart_type.get())

        seg = ctk.CTkSegmentedButton(ctrl, values=["Candlestick", "Line", "Mountain", "RSI Panel", "MACD Panel", "All-in-One"],

                                     variable=self.chart_type, font=ctk.CTkFont(size=12, weight="bold"), command=lambda x: self.draw_chart())

        seg.pack(padx=10, pady=8, side="left")

        overlay = ctk.CTkFrame(tab)

        overlay.pack(fill="x", padx=5, pady=(0, 5))

        ctk.CTkLabel(overlay, text="Overlays:", font=ctk.CTkFont(weight="bold")).pack(side="left", padx=10)

        for txt, var, color in [("SMA 20", [self.show](http://self.show)_sma20, [Theme.BLUE](http://Theme.BLUE)), ("SMA 50", [self.show](http://self.show)_sma50, Theme.YELLOW),

                                ("SMA 200", [self.show](http://self.show)_sma200, Theme.PURPLE), ("EMA 21", [self.show](http://self.show)_ema, [Theme.GREEN](http://Theme.GREEN)),

                                ("Bollinger", [self.show](http://self.show)_bollinger, [Theme.RED](http://Theme.RED))]:

            cb = ctk.CTkCheckBox(overlay, text=txt, variable=var, command=self.draw_chart, checkbox_width=18, checkbox_height=18, fg_color=color)

            cb.pack(side="left", padx=8)

        self.chart_frame = ctk.CTkFrame(tab)

        self.chart_frame.pack(fill="both", expand=True, padx=5, pady=5)

        self.draw_chart()

    def draw_chart(self):

        if not hasattr(self, "chart_frame") or self.current_data is None:

            return

        for w in self.chart_frame.winfo_children():

            w.destroy()

        plt.close('all')

        data = self.current_data

        ct = self.chart_type.get()

        [plt.style](http://plt.style).use(Theme.mpl_style())

        if ct == "All-in-One":

            fig, axes = plt.subplots(4, 1, figsize=(12, 8), height_ratios=[3, 1, 1, 1], sharex=True)

        elif ct in ("RSI Panel", "MACD Panel"):

            fig, axes = plt.subplots(3, 1, figsize=(12, 7), height_ratios=[3, 1, 1], sharex=True)

        else:

            fig, axes = plt.subplots(2, 1, figsize=(12, 6.5), height_ratios=[3, 1], sharex=True)

        face, axface = Theme.chart_face()

        fig.patch.set_facecolor(face)

        if not isinstance(axes, np.ndarray):

            axes = np.array([axes])

        text_color = Theme.TEXT if Theme.MODE == "Dark" else "black"

        for ax in axes:

            ax.set_facecolor(axface)

            ax.tick_params(colors=text_color, labelsize=9)

            ax.grid(True, alpha=0.15, linestyle="--")

        ax_price = axes[0]

        x = data.index

        if ct == "Candlestick":

            if len(data) &gt; 1:

                avg_gap = (data.index[-1] - data.index[0]).days / max(1, len(data) - 1)

                width = max(avg_gap * 0.7, 0.6)

            else:

                width = 1.0

            wick_w = width * 0.12

            up = data[data["Close"] &gt;= data["Open"]]

            down = data[data["Close"] &lt; data["Open"]]

            ax_[price.bar](http://price.bar)(up.index, up["High"] - up["Low"], width=wick_w, bottom=up["Low"], color=[Theme.GREEN](http://Theme.GREEN), edgecolor=[Theme.GREEN](http://Theme.GREEN), zorder=2)

            ax_[price.bar](http://price.bar)(down.index, down["High"] - down["Low"], width=wick_w, bottom=down["Low"], color=[Theme.RED](http://Theme.RED), edgecolor=[Theme.RED](http://Theme.RED), zorder=2)

            ax_[price.bar](http://price.bar)(up.index, up["Close"] - up["Open"], width=width, bottom=up["Open"], color=[Theme.GREEN](http://Theme.GREEN), edgecolor=[Theme.GREEN](http://Theme.GREEN), zorder=3)

            ax_[price.bar](http://price.bar)(down.index, down["Close"] - down["Open"], width=width, bottom=down["Open"], color=[Theme.RED](http://Theme.RED), edgecolor=[Theme.RED](http://Theme.RED), zorder=3)

        elif ct == "Mountain":

            ax_price.fill_between(x, data["Close"], alpha=0.3, color=[Theme.GREEN](http://Theme.GREEN))

            ax_price.plot(x, data["Close"], color=[Theme.GREEN](http://Theme.GREEN), linewidth=1.8)

        else:

            ax_price.plot(x, data["Close"], color=[Theme.GREEN](http://Theme.GREEN), linewidth=1.8, label=self.current_ticker)

        # compare

        compare_str = [self.compare](http://self.compare)_var.get().strip().upper()

        if compare_str:

            base_price = data["Close"].iloc[0]

            colors_pool = [Theme.YELLOW, Theme.PURPLE, [Theme.BLUE](http://Theme.BLUE)]

            for i, ct_sym in enumerate([s.strip() for s in compare_str.split(",") if s.strip()][:3]):

                if ct_sym == self.current_ticker:

                    continue

                try:

                    cmp_data = yf.Ticker(ct_sym).history(period=self.period_var.get())

                    if not cmp_data.empty:

                        if getattr(cmp_data.index, "tz", None) is not None:

                            cmp_data.index = cmp_[data.index.tz](http://data.index.tz)_localize(None)

                        normalized = cmp_data["Close"] / cmp_data["Close"].iloc[0] * base_price

                        ax_price.plot(normalized.index, normalized, color=colors_pool[i % len(colors_pool)], alpha=0.75, linewidth=1.3, label=ct_sym)

                except Exception:

                    pass

            ax_price.legend(loc="upper left", framealpha=0.3, fontsize=9)

        if [self.show](http://self.show)_sma20.get() and len(data) &gt;= 20:

            ax_price.plot(x, TechnicalIndicators.SMA(data, 20), color=[Theme.BLUE](http://Theme.BLUE), linewidth=1.1, alpha=0.85, label="SMA 20")

        if [self.show](http://self.show)_sma50.get() and len(data) &gt;= 50:

            ax_price.plot(x, TechnicalIndicators.SMA(data, 50), color=Theme.YELLOW, linewidth=1.1, alpha=0.85, label="SMA 50")

        if [self.show](http://self.show)_sma200.get() and len(data) &gt;= 200:

            ax_price.plot(x, TechnicalIndicators.SMA(data, 200), color=Theme.PURPLE, linewidth=1.3, alpha=0.85, label="SMA 200")

        if [self.show](http://self.show)_ema.get() and len(data) &gt;= 21:

            ax_price.plot(x, TechnicalIndicators.EMA(data, 21), color=[Theme.GREEN](http://Theme.GREEN), linewidth=1.1, alpha=0.75, linestyle="--", label="EMA 21")

        if [self.show](http://self.show)_bollinger.get() and len(data) &gt;= 20:

            upper, mid, lower = TechnicalIndicators.BollingerBands(data)

            ax_price.plot(x, upper, color=[Theme.RED](http://Theme.RED), linewidth=1, alpha=0.6)

            ax_price.plot(x, lower, color=[Theme.GREEN](http://Theme.GREEN), linewidth=1, alpha=0.6)

            ax_price.fill_between(x, upper, lower, color=[Theme.BLUE](http://Theme.BLUE), alpha=0.06)

        if any(v.get() for v in [[self.show](http://self.show)_sma20, [self.show](http://self.show)_sma50, [self.show](http://self.show)_sma200, [self.show](http://self.show)_ema]):

            ax_price.legend(loc="upper left", framealpha=0.3, fontsize=8)

        ax_price.set_title(f"{self.current_ticker} - {self.period_var.get().upper()}", color=text_color, fontsize=13, fontweight="bold", loc="left")

        ax_price.set_ylabel("Price", color="gray", fontsize=10)

        def panel_rsi(ax, data):

            rsi = TechnicalIndicators.RSI(data)

            ax.plot(data.index, rsi, color=[Theme.BLUE](http://Theme.BLUE), linewidth=1.3)

            ax.axhline(70, color=[Theme.RED](http://Theme.RED), linestyle="--", alpha=0.5, linewidth=0.8)

            ax.axhline(30, color=[Theme.GREEN](http://Theme.GREEN), linestyle="--", alpha=0.5, linewidth=0.8)

            ax.fill_between(data.index, 70, 100, color=[Theme.RED](http://Theme.RED), alpha=0.05)

            ax.fill_between(data.index, 0, 30, color=[Theme.GREEN](http://Theme.GREEN), alpha=0.05)

            ax.set_ylim(0, 100)

            ax.set_ylabel("RSI", color="gray", fontsize=9)

        def panel_macd(ax, data):

            macd_l, sig_l, hist = TechnicalIndicators.MACD(data)

            ax.plot(data.index, macd_l, color=[Theme.BLUE](http://Theme.BLUE), linewidth=1.2, label="MACD")

            ax.plot(data.index, sig_l, color=Theme.YELLOW, linewidth=1.2, label="Signal")

            colors = [[Theme.GREEN](http://Theme.GREEN) if v &gt;= 0 else [Theme.RED](http://Theme.RED) for v in hist]

            [ax.bar](http://ax.bar)(data.index, hist, color=colors, alpha=0.5, width=1.0)

            ax.axhline(0, color="gray", linewidth=0.5)

            ax.set_ylabel("MACD", color="gray", fontsize=9)

            ax.legend(loc="upper left", fontsize=8, framealpha=0.3)

        def panel_volume(ax, data):

            colors = [[Theme.GREEN](http://Theme.GREEN) if data["Close"].iloc[i] &gt;= data["Open"].iloc[i] else [Theme.RED](http://Theme.RED) for i in range(len(data))]

            [ax.bar](http://ax.bar)(data.index, data["Volume"], color=colors, alpha=0.6, width=1.0)

            ax.set_ylabel("Volume", color="gray", fontsize=9)

            ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda xv, _: f"{xv / 1e6:.0f}M" if xv &gt;= 1e6 else f"{xv / 1e3:.0f}K" if xv &gt;= 1e3 else f"{xv:.0f}"))

        if ct == "All-in-One":

            panel_rsi(axes[1], data)

            panel_macd(axes[2], data)

            panel_volume(axes[3], data)

        elif ct == "RSI Panel":

            panel_rsi(axes[1], data)

            panel_volume(axes[2], data)

        elif ct == "MACD Panel":

            panel_macd(axes[1], data)

            panel_volume(axes[2], data)

        else:

            panel_volume(axes[1], data)

        axes[-1].xaxis.set_major_locator(mdates.AutoDateLocator(maxticks=10))

        axes[-1].xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))

        fig.tight_layout()

        canvas = FigureCanvasTkAgg(fig, master=self.chart_frame)

        canvas.draw()

        canvas.get_tk_widget().pack(fill="both", expand=True)

        toolbar_frame = ctk.CTkFrame(self.chart_frame, fg_color="transparent", height=30)

        toolbar_frame.pack(fill="x")

        NavigationToolbar2Tk(canvas, toolbar_frame).update()

        plt.close(fig)

    # ---- Fundamental ----

    def update_fundamental(self):

        tab = self._clear_tab("Fundamental")

        page_heading(tab, "FUNDAMENTAL", f"Fundamental Analysis - {self.current_ticker}", accent=[Theme.GREEN](http://Theme.GREEN))

        if self.current_data is None:

            return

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

            ctk.CTkLabel(card, text=category, font=ctk.CTkFont(size=14, weight="bold"), text_color="#39ff14").pack(anchor="w", padx=12, pady=(10, 5))

            for k, v in metrics.items():

                row = ctk.CTkFrame(card, fg_color="transparent")

                row.pack(fill="x", padx=12, pady=1)

                ctk.CTkLabel(row, text=k, text_color="#aaaaaa", width=140, anchor="w").pack(side="left")

                ctk.CTkLabel(row, text=format_value(v), anchor="e").pack(side="right")

            ctk.CTkLabel(card, text="").pack(pady=2)

            c += 1

            if c &gt;= 3:

                c = 0

                r += 1

    # ---- Technical ----

    def update_technical(self):

        tab = self._clear_tab("Technical")

        page_heading(tab, "TECHNICAL", f"Technical Analysis - {self.current_ticker}", accent=[Theme.BLUE](http://Theme.BLUE))

        if self.current_data is None:

            return

        scroll = ctk.CTkScrollableFrame(tab)

        scroll.pack(fill="both", expand=True)

        data = self.current_data

        card = ctk.CTkFrame(scroll)

        card.pack(fill="x", padx=10, pady=6)

        ctk.CTkLabel(card, text="Moving Averages", font=ctk.CTkFont(size=14, weight="bold"), text_color="#39ff14").pack(anchor="w", padx=12, pady=8)

        close = data["Close"].iloc[-1]

        for p in [10, 20, 50, 100, 200]:

            if len(data) &gt;= p:

                sma = TechnicalIndicators.SMA(data, p).iloc[-1]

                sig = "BUY" if close &gt; sma else "SELL"

                clr = [Theme.GREEN](http://Theme.GREEN) if close &gt; sma else [Theme.RED](http://Theme.RED)

                ctk.CTkLabel(card, text=f"SMA {p:3d}: {sma:.2f}   {sig}", text_color=clr, anchor="w").pack(anchor="w", padx=20)

        card2 = ctk.CTkFrame(scroll)

        card2.pack(fill="x", padx=10, pady=6)

        ctk.CTkLabel(card2, text="Oscillators", font=ctk.CTkFont(size=14, weight="bold"), text_color="#39ff14").pack(anchor="w", padx=12, pady=8)

        rsi = TechnicalIndicators.RSI(data).iloc[-1]

        macd_l, sig_l, _ = TechnicalIndicators.MACD(data)

        k, d = TechnicalIndicators.Stochastic(data)

        atr = TechnicalIndicators.ATR(data).iloc[-1]

        for name, val, txt in [("RSI", f"{rsi:.1f}", "Oversold" if rsi &lt; 30 else "Overbought" if rsi &gt; 70 else "Neutral"),

                               ("MACD", f"{macd_l.iloc[-1]:.2f}", "Bullish" if macd_l.iloc[-1] &gt; sig_l.iloc[-1] else "Bearish"),

                               ("Stoch %K", f"{k.iloc[-1]:.1f}", ""),

                               ("Williams %R", f"{TechnicalIndicators.Williams_R(data).iloc[-1]:.1f}", ""),

                               ("CCI", f"{TechnicalIndicators.CCI(data).iloc[-1]:.1f}", ""),

                               ("ATR (Volatility)", f"{atr:.2f}", "")]:

            ctk.CTkLabel(card2, text=f"{name:18s} {val:&gt;10s}  {txt}", anchor="w", font=ctk.CTkFont(family="Consolas")).pack(anchor="w", padx=20)

    # ---- Score ----

    def update_scorecard(self):

        tab = self._clear_tab("Score")

        page_heading(tab, "SCORE", f"BUY / HOLD / SELL rating - {self.current_ticker}", accent=Theme.YELLOW)

        if self.current_data is None:

            return

        scroll = ctk.CTkScrollableFrame(tab)

        scroll.pack(fill="both", expand=True)

        f_score, f_max, f_pct, f_details = FundamentalAnalysis.get_score(self.current_info or {})

        t_score, t_max, t_pct, t_details = TechnicalScore.get_score(self.current_data)

        overall = (f_pct + t_pct) / 2

        def score_card(parent, title, pct, details):

            card = ctk.CTkFrame(parent)

            card.pack(fill="x", padx=10, pady=8)

            ctk.CTkLabel(card, text=title, font=ctk.CTkFont(size=16, weight="bold"), text_color="#39ff14").pack(pady=(10, 5))

            clr = [Theme.GREEN](http://Theme.GREEN) if pct &gt;= 70 else Theme.YELLOW if pct &gt;= 40 else [Theme.RED](http://Theme.RED)

            ctk.CTkLabel(card, text=f"{pct:.0f}%", font=ctk.CTkFont(size=44, weight="bold"), text_color=clr).pack()

            rating = "STRONG BUY" if pct &gt;= 80 else "BUY" if pct &gt;= 60 else "HOLD" if pct &gt;= 40 else "SELL" if pct &gt;= 20 else "STRONG SELL"

            ctk.CTkLabel(card, text=rating, font=ctk.CTkFont(size=14, weight="bold"), text_color=clr).pack(pady=(0, 8))

            for m, v, sig, pts in details[:10]:

                ctk.CTkLabel(card, text=f"{m:18s} {v:&gt;12s}  {sig}  ({pts}pts)", anchor="w", font=ctk.CTkFont(family="Consolas", size=12)).pack(anchor="w", padx=20)

            ctk.CTkLabel(card, text="").pack(pady=3)

        score_card(scroll, "Fundamental Score", f_pct, f_details)

        score_card(scroll, "Technical Score", t_pct, t_details)

        overall_card = ctk.CTkFrame(scroll, border_width=2, border_color=Theme.ACCENT)

        overall_card.pack(fill="x", padx=10, pady=12)

        oclr = [Theme.GREEN](http://Theme.GREEN) if overall &gt;= 70 else Theme.YELLOW if overall &gt;= 40 else [Theme.RED](http://Theme.RED)

        ctk.CTkLabel(overall_card, text="OVERALL RATING", font=ctk.CTkFont(size=18, weight="bold")).pack(pady=(12, 0))

        ctk.CTkLabel(overall_card, text=f"{overall:.0f}%", font=ctk.CTkFont(size=52, weight="bold"), text_color=oclr).pack()

        overall_rating = "STRONG BUY" if overall &gt;= 80 else "BUY" if overall &gt;= 60 else "HOLD" if overall &gt;= 40 else "SELL" if overall &gt;= 20 else "STRONG SELL"

        ctk.CTkLabel(overall_card, text=overall_rating, font=ctk.CTkFont(size=20, weight="bold"), text_color=oclr).pack(pady=(0, 12))

    # ---- News ----

    def update_news(self):

        tab = self._clear_tab("News")

        hdr = page_heading(tab, "NEWS", f"Latest News - {self.current_ticker}", accent=[Theme.BLUE](http://Theme.BLUE))

        ctk.CTkButton(hdr, text="Refresh News", width=140, height=32, font=ctk.CTkFont(size=12, weight="bold"),

                      fg_color=[Theme.BLUE](http://Theme.BLUE), command=self.refresh_news_only).pack(side="right", padx=10)

        scroll = ctk.CTkScrollableFrame(tab)

        scroll.pack(fill="both", expand=True, padx=5, pady=5)

        news = getattr(self, "current_news", [])

        if not news:

            ctk.CTkLabel(scroll, text="No news found. Click Refresh News to try again.", text_color="#aaaaaa").pack(pady=30)

            return

        for n in news:

            card = ctk.CTkFrame(scroll)

            card.pack(fill="x", pady=5, padx=5)

            title = n.get("title", "No title")

            link = n.get("link", "")

            title_lbl = ctk.CTkLabel(card, text=title, wraplength=900, justify="left",

                                     font=ctk.CTkFont(weight="bold", size=13),

                                     cursor="hand2" if link else "",

                                     text_color="#00e5ff" if link else "#ffffff")

            title_lbl.pack(anchor="w", padx=12, pady=(8, 2))

            if link:

                title_lbl.bind("&lt;Button-1&gt;", lambda e, url=link: [webbrowser.open](http://webbrowser.open)(url))

            meta_frame = ctk.CTkFrame(card, fg_color="transparent")

            meta_frame.pack(fill="x", padx=12, pady=(0, 4))

            source = n.get("source", "News")

            publisher = n.get("publisher", "")

            published = n.get("published", "")

            badge_color = [Theme.BLUE](http://Theme.BLUE) if "Google" in source else [Theme.GREEN](http://Theme.GREEN) if "Bing" in source or "MSN" in source else Theme.YELLOW

            ctk.CTkLabel(meta_frame, text=f" {source} ", fg_color=badge_color, corner_radius=4, font=ctk.CTkFont(size=10, weight="bold")).pack(side="left", padx=(0, 8))

            ctk.CTkLabel(meta_frame, text=f"{publisher}", text_color="#aaaaaa", font=ctk.CTkFont(size=11)).pack(side="left")

            if published:

                ctk.CTkLabel(meta_frame, text=f" | {published[:25]}", text_color="#aaaaaa", font=ctk.CTkFont(size=11)).pack(side="left")

            if link:

                ctk.CTkButton(meta_frame, text="Open", width=70, height=24, fg_color="transparent", border_width=1, command=lambda url=link: [webbrowser.open](http://webbrowser.open)(url)).pack(side="right")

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

    # ---- AI Summary ----

    def update_ai_summary(self):

        tab = self._clear_tab("AI Summary")

        provider = self.settings.get("ai_provider", "local")

        hdr = page_heading(tab, "AI", "AI News Summary",

                           f"Why is {self.current_ticker} moving? - Engine: {provider.upper()}", accent=Theme.PURPLE)

        ctk.CTkButton(hdr, text="Provider", width=100, height=30, fg_color="#33ff33", command=[self.open](http://self.open)_settings_dialog).pack(side="right", padx=5)

        ctk.CTkButton(hdr, text="Regenerate", width=110, height=30, fg_color=[Theme.BLUE](http://Theme.BLUE), command=self._regenerate_ai_summary).pack(side="right", padx=5)

        scroll = ctk.CTkScrollableFrame(tab)

        scroll.pack(fill="both", expand=True, padx=10, pady=5)

        if not self.current_news:

            ctk.CTkLabel(scroll, text="No news loaded yet. Analyze a ticker first.", text_color="#aaaaaa").pack(pady=60)

            return

        loading = ctk.CTkLabel(scroll, text="Analyzing news with AI...", text_color="#39ff14", font=ctk.CTkFont(size=14))

        loading.pack(pady=40)

        def worker():

            cp = float(self.current_data["Close"].iloc[-1])

            pp = float(self.current_data["Close"].iloc[-2]) if len(self.current_data) &gt; 1 else cp

            chg_pct = (cp - pp) / pp * 100 if pp else 0

            summary = AISummarizer.summarize(self.current_ticker, self.current_news, chg_pct, self.settings)

            self.current_ai_summary = summary

            self.after(0, lambda: self._render_ai_summary(scroll, loading, summary))

        threading.Thread(target=worker, daemon=True).start()

    def *render*ai_summary(self, scroll, loading_label, summary):

        try:

            loading_label.destroy()

        except Exception:

            pass

        tb = ctk.CTkTextbox(scroll, wrap="word", font=ctk.CTkFont(family="Consolas", size=13), height=500)

        tb.pack(fill="both", expand=True, padx=5, pady=5)

        tb.insert("1.0", summary)

        tb.configure(state="disabled")

        ctk.CTkLabel(scroll, text="Tip: For higher-quality summaries, set up OpenAI or Gemini in AI Settings", text_color="#aaaaaa", font=ctk.CTkFont(size=11), wraplength=900).pack(pady=8, padx=10, anchor="w")

    def *regenerate*ai_summary(self):

        self.toast("Regenerating AI summary...")

        self.update_ai_summary()

    # ---- Settings ----

    def open_settings_dialog(self):

        dlg = ctk.CTkToplevel(self)

        dlg.title("Settings")

        dlg.geometry("500x600")

        dlg.transient(self)

        dlg.grab_set()

        ctk.CTkLabel(dlg, text="Theme", font=ctk.CTkFont(size=18, weight="bold")).pack(pady=(20, 5))

        theme_var = tk.StringVar(value=self.settings.get("theme", "Neon Pro"))

        theme_frame = ctk.CTkFrame(dlg)

        theme_frame.pack(fill="x", padx=20, pady=(0, 15))

        for t in ["Dark Pro", "Dark Blue", "Midnight", "Light Pro", "High Contrast"]:

            ctk.CTkRadioButton(theme_frame, text=t, variable=theme_var, value=t, font=ctk.CTkFont(size=12)).pack(anchor="w", padx=15, pady=3)

        ctk.CTkLabel(dlg, text="AI Provider", font=ctk.CTkFont(size=16, weight="bold")).pack(pady=(10, 5))

        provider_var = tk.StringVar(value=self.settings.get("ai_provider", "local"))

        radio_frame = ctk.CTkFrame(dlg)

        radio_frame.pack(fill="x", padx=20, pady=10)

        for val, label in [("local", "Local (Free)"), ("openai", "OpenAI / ChatGPT"), ("gemini", "Google Gemini")]:

            ctk.CTkRadioButton(radio_frame, text=label, variable=provider_var, value=val, font=ctk.CTkFont(size=13, weight="bold")).pack(anchor="w", padx=10, pady=4)

        ctk.CTkLabel(radio_frame, text="OpenAI API Key:").pack(anchor="w", padx=10, pady=(10, 0))

        openai_var = tk.StringVar(value=self.settings.get("openai_key", ""))

        ctk.CTkEntry(radio_frame, textvariable=openai_var, show="*", placeholder_text="sk-...").pack(fill="x", padx=10, pady=4)

        ctk.CTkLabel(radio_frame, text="Gemini API Key:").pack(anchor="w", padx=10, pady=(8, 0))

        gemini_var = tk.StringVar(value=self.settings.get("gemini_key", ""))

        ctk.CTkEntry(radio_frame, textvariable=gemini_var, show="*", placeholder_text="AIza...").pack(fill="x", padx=10, pady=4)

        btns = ctk.CTkFrame(dlg, fg_color="transparent")

        btns.pack(pady=15)

        def save_settings():

            self.settings["ai_provider"] = provider_var.get()

            self.settings["openai_key"] = openai_var.get().strip()

            self.settings["gemini_key"] = gemini_var.get().strip()

            new_theme = theme_var.get()

            theme_changed = new_theme != self.settings.get("theme")

            self.settings["theme"] = new_theme

            [SettingsManager.save](http://SettingsManager.save)(self.settings)

            dlg.destroy()

            if theme_changed:

                Theme.apply(new_theme)

                self.toast(f"Theme: {new_theme}  AI: {provider_var.get().upper()}", [Theme.GREEN](http://Theme.GREEN))

                messagebox.showinfo("Theme Changed", f"Theme changed to '{new_theme}'.\n\nRestart app for full effect.")

            else:

                self.toast(f"AI provider: {provider_var.get().upper()}", [Theme.GREEN](http://Theme.GREEN))

            if self.current_ticker:

                self.update_ai_summary()

                self.update_chat_tab()

        ctk.CTkButton(btns, text="Save", fg_color=[Theme.GREEN](http://Theme.GREEN), width=120, command=save_settings).pack(side="left", padx=10)

        ctk.CTkButton(btns, text="Cancel", fg_color="#33ff33", width=120, command=dlg.destroy).pack(side="left", padx=10)

        self._raise_toplevel(dlg)

    # ---- Chat ----

    def update_chat_tab(self):

        tab = self._clear_tab("Chat")

        provider = self.settings.get("ai_provider", "local")

        page_heading(tab, "CHAT", "AI Chat", f"Ask anything about {self.current_ticker} - Engine: {provider.upper()}", accent=Theme.PURPLE)

        [self.chat](http://self.chat)_display = ctk.CTkScrollableFrame(tab)

        [self.chat](http://self.chat)_display.pack(fill="both", expand=True, padx=10, pady=(0, 8))

        suggestions = ctk.CTkFrame(tab, fg_color="transparent")

        suggestions.pack(fill="x", padx=10, pady=(0, 4))

        ctk.CTkLabel(suggestions, text="Quick:", text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=11)).pack(side="left", padx=(0, 6))

        for q in ["Should I buy now?", "Why is it moving?", "What are the risks?", "Is it overvalued?"]:

            ctk.CTkButton(suggestions, text=q, height=26, fg_color="#1a1a1a", hover_color=Theme.ACCENT, font=ctk.CTkFont(size=10), command=lambda qq=q: self._chat_send(qq)).pack(side="left", padx=3)

        input_row = ctk.CTkFrame(tab)

        input_row.pack(fill="x", padx=10, pady=10)

        [self.chat](http://self.chat)_input_var = tk.StringVar()

        chat_entry = ctk.CTkEntry(input_row, textvariable=[self.chat](http://self.chat)_input_var, font=ctk.CTkFont(size=13), placeholder_text=f"Ask about {self.current_ticker}...", height=40)

        chat_entry.pack(side="left", fill="x", expand=True, padx=(8, 6), pady=8)

        chat_entry.bind("&lt;Return&gt;", lambda e: self._chat_send())

        ctk.CTkButton(input_row, text="Send", width=80, height=40, fg_color=Theme.ACCENT, command=self._chat_send).pack(side="right", padx=(0, 8), pady=8)

        ctk.CTkButton(input_row, text="Clear", width=60, height=40, fg_color="#33ff33", command=self._chat_clear).pack(side="right", padx=(0, 4), pady=8)

        for role, text in [self.chat](http://self.chat)_history:

            self._chat_render_message(role, text)

        if not [self.chat](http://self.chat)_history:

            ctk.CTkLabel([self.chat](http://self.chat)_display, text=f"Hi! I am your AI analyst for {self.current_ticker}.\n\nAsk me anything!", text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=13), justify="center").pack(pady=40)

    def *chat*render_message(self, role, text):

        is_user = (role == "user")

        bubble_frame = ctk.CTkFrame([self.chat](http://self.chat)_display, fg_color="transparent")

        bubble_frame.pack(fill="x", padx=4, pady=4)

        bubble = ctk.CTkFrame(bubble_frame, fg_color=Theme.ACCENT if is_user else Theme.CARD, corner_radius=12, border_width=1, border_color="#33ff33")

        if is_user:

            bubble.pack(side="right", padx=(80, 0))

        else:

            bubble.pack(side="left", padx=(0, 80))

        ctk.CTkLabel(bubble, text=("You" if is_user else "AI"), font=ctk.CTkFont(size=10, weight="bold"), text_color="#ffffff" if is_user else "#ff2d95").pack(anchor="w", padx=12, pady=(8, 0))

        ctk.CTkLabel(bubble, text=text, justify="left", anchor="w", wraplength=750, font=ctk.CTkFont(size=12), text_color="#ffffff").pack(padx=12, pady=(2, 10), anchor="w")

    def *chat*send(self, override_text=None):

        question = (override_text or [self.chat](http://self.chat)_input_var.get()).strip()

        if not question:

            return

        if self.current_data is None:

            messagebox.showwarning("Warning", "Load a stock first (F5)!")

            return

        [self.chat](http://self.chat)_input_var.set("")

        [self.chat](http://self.chat)_history.append(("user", question))

        self._chat_render_message("user", question)

        typing = ctk.CTkLabel([self.chat](http://self.chat)_display, text="Thinking...", text_color="#39ff14", font=ctk.CTkFont(size=12, slant="italic"))

        typing.pack(anchor="w", padx=10, pady=4)

        def worker():

            try:

                f_score, f_max, f_pct, f_details = FundamentalAnalysis.get_score(self.current_info or {})

                t_score, t_max, t_pct, t_details = TechnicalScore.get_score(self.current_data)

                q = question.lower()

                if self.settings.get("ai_provider") in ("openai", "gemini") and (self.settings.get("openai_key") or self.settings.get("gemini_key")):

                    try:

                        if self.settings.get("ai_provider") == "openai" and self.settings.get("openai_key"):

                            from openai import OpenAI

                            client = OpenAI(api_key=self.settings.get("openai_key"))

                            ctx = f"Ticker {self.current_ticker}. Fundamental {f_pct:.0f}/100, Technical {t_pct:.0f}/100. News: " + "; ".join(n.get("title", "") for n in self.current_news[:5])

                            resp = [client.chat](http://client.chat).completions.create(

                                model=self.settings.get("openai_model", "gpt-4o-mini"),

                                messages=[{"role": "system", "content": "You are a helpful stock analyst. Not financial advice."},

                                          {"role": "user", "content": ctx + "\n\nQuestion: " + question}], temperature=0.4, max_tokens=300)

                            answer = resp.choices[0].message.content.strip()

                        else:

                            import google.generativeai as genai

                            genai.configure(api_key=self.settings.get("gemini_key"))

                            m = genai.GenerativeModel(self.settings.get("gemini_model", "gemini-1.5-flash"))

                            ctx = f"{self.current_ticker}: Fund {f_pct:.0f}, Tech {t_pct:.0f}. Q: {question}"

                            answer = m.generate_content(ctx).text.strip()

                    except Exception as e:

                        answer = f"LLM error: {e}"

                else:

                    if any(w in q for w in ["buy", "good buy"]):

                        if f_pct &gt;= 70 and t_pct &gt;= 70:

                            answer = "Both fundamental and technical scores are STRONG. Suggests BUY consideration. Not financial advice."

                        elif f_pct &gt;= 50 or t_pct &gt;= 50:

                            answer = "Mixed signals - fundamentals or technicals are moderate. Suggests HOLD. Not financial advice."

                        else:

                            answer = "Both scores are weak. Suggests AVOID for now. Not financial advice."

                    elif any(w in q for w in ["sell"]):

                        rsi = TechnicalIndicators.RSI(self.current_data).iloc[-1]

                        if rsi &gt; 70:

                            answer = f"RSI shows OVERBOUGHT at {rsi:.1f} - short-term sell signal. Not financial advice."

                        elif rsi &lt; 30:

                            answer = f"RSI shows OVERSOLD at {rsi:.1f} - selling here may be late. Not financial advice."

                        else:

                            answer = f"RSI is neutral at {rsi:.1f} - no urgent sell signal. Not financial advice."

                    elif any(w in q for w in ["why", "moving", "up", "down"]):

                        answer = "Recent news headlines:\n" + "\n".join(f"* {n.get('title', '')}" for n in (self.current_news or [])[:5])

                    elif any(w in q for w in ["risk", "safe"]):

                        info = self.current_info or {}

                        answer = f"Beta: {info.get('beta', 'N/A')} (1.0=market risk, &gt;1=more volatile). Debt/Equity: {info.get('debtToEquity', 'N/A')}. Not financial advice."

                    else:

                        answer = f"Key stats for {self.current_ticker}: Fundamental {f_pct:.0f}/100, Technical {t_pct:.0f}/100.\nFor a smarter answer, set up Gemini (free) or OpenAI in AI Settings."

            except Exception as e:

                answer = f"Error: {e}"

            self.after(0, lambda: self._chat_receive(answer, typing))

        threading.Thread(target=worker, daemon=True).start()

    def *chat*receive(self, answer, typing_label):

        try:

            typing_label.destroy()

        except Exception:

            pass

        [self.chat](http://self.chat)_history.append(("ai", answer))

        self._chat_render_message("ai", answer)

        try:

            [self.chat](http://self.chat)_display._parent_canvas.yview_moveto(1.0)

        except Exception:

            pass

    def *chat*clear(self):

        [self.chat](http://self.chat)_history = []

        self.update_chat_tab()

    # ---- Forecast ----

    def update_forecast_tab(self):

        tab = self._clear_tab("Forecast")

        page_heading(tab, "FORECAST", "Price Forecast", f"30-day Monte Carlo projection - {self.current_ticker}", accent=[Theme.BLUE](http://Theme.BLUE))

        if self.current_data is None or len(self.current_data) &lt; 30:

            ctk.CTkLabel(tab, text="Need at least 30 days of data to forecast.", text_color=Theme.TEXT_MUTED).pack(pady=40)

            return

        ctrl = ctk.CTkFrame(tab)

        ctrl.pack(fill="x", padx=10, pady=5)

        self.forecast_days_var = ctk.StringVar(value="30")

        seg = ctk.CTkSegmentedButton(ctrl, values=["7", "14", "30", "60"], variable=self.forecast_days_var,

                                     font=ctk.CTkFont(size=12, weight="bold"), command=lambda x: self._run_forecast())

        seg.pack(side="left", padx=5, pady=8)

        ctk.CTkButton(ctrl, text="Recompute", width=110, height=32, fg_color=[Theme.BLUE](http://Theme.BLUE), command=self._run_forecast).pack(side="right", padx=10, pady=8)

        self.forecast_stats = ctk.CTkFrame(tab, fg_color="transparent")

        self.forecast_stats.pack(fill="x", padx=10, pady=(5, 0))

        self.forecast_chart_frame = ctk.CTkFrame(tab)

        self.forecast_chart_frame.pack(fill="both", expand=True, padx=10, pady=10)

        ctk.CTkLabel(tab, text="Statistical projection only - not financial advice.", text_color=Theme.TEXT_MUTED,

                     font=ctk.CTkFont(size=10, slant="italic"), wraplength=900, justify="left").pack(pady=(0, 10), padx=15, anchor="w")

        self._run_forecast()

    def *run*forecast(self):

        if self.current_data is None or len(self.current_data) &lt; 30:

            return

        try:

            days = int(self.forecast_days_var.get())

        except Exception:

            days = 30

        try:

            r = monte_carlo_forecast(self.current_data, days=days, paths=500)

        except Exception as e:

            for w in self.forecast_chart_frame.winfo_children():

                w.destroy()

            ctk.CTkLabel(self.forecast_chart_frame, text=f"Forecast error: {e}", text_color=[Theme.RED](http://Theme.RED)).pack(pady=20)

            return

        self.current_forecast = r

        for w in self.forecast_stats.winfo_children():

            w.destroy()

        end_price = r["mean"][-1]

        trend = r["trend_pct"]

        clr = [Theme.GREEN](http://Theme.GREEN) if trend &gt;= 0 else [Theme.RED](http://Theme.RED)

        sym = currency_symbol(self.current_ticker)

        cards = [("Current", f"{sym}{r['last_price']:.2f}", Theme.TEXT),

                 ("Forecast End", f"{sym}{end_price:.2f}", clr),

                 ("Expected Move", f"{trend:+.2f}%", clr),

                 ("Range Low (95%)", f"{sym}{r['lower_95'][-1]:.2f}", [Theme.RED](http://Theme.RED)),

                 ("Range High (95%)", f"{sym}{r['upper_95'][-1]:.2f}", [Theme.GREEN](http://Theme.GREEN)),

                 ("Annualized Vol", f"{r['volatility']:.1f}%", Theme.YELLOW)]

        grid = ctk.CTkFrame(self.forecast_stats, fg_color="transparent")

        grid.pack(fill="x")

        for i, (lab, v, c) in enumerate(cards):

            grid.grid_columnconfigure(i, weight=1)

            card = ctk.CTkFrame(grid)

            card.grid(row=0, column=i, padx=4, pady=4, sticky="nsew")

            ctk.CTkLabel(card, text=lab, text_color="#aaaaaa", font=ctk.CTkFont(size=10)).pack(pady=(8, 0))

            ctk.CTkLabel(card, text=v, font=ctk.CTkFont(size=15, weight="bold"), text_color=c).pack(pady=(0, 8))

        for w in self.forecast_chart_frame.winfo_children():

            w.destroy()

        plt.close('all')

        [plt.style](http://plt.style).use(Theme.mpl_style())

        fig, ax = plt.subplots(figsize=(11, 5))

        face, axface = Theme.chart_face()

        fig.patch.set_facecolor(face)

        ax.set_facecolor(axface)

        hist = self.current_data.iloc[-90:]

        ax.plot(hist.index, hist["Close"], color=Theme.TEXT if Theme.MODE == "Dark" else "black", linewidth=1.6, label="Historical")

        ax.plot(r["dates"], r["mean"], color=[Theme.BLUE](http://Theme.BLUE), linewidth=2, label="Forecast (mean)")

        ax.fill_between(r["dates"], r["lower_68"], r["upper_68"], color=Theme.ACCENT, alpha=0.20, label="68% confidence")

        ax.fill_between(r["dates"], r["lower_95"], r["upper_95"], color=Theme.ACCENT, alpha=0.10, label="95% confidence")

        ax.axvline(self.current_data.index[-1], color=Theme.YELLOW, linestyle="--", linewidth=0.8, alpha=0.7)

        ax.set_title(f"{self.current_ticker} - {days}-day Monte Carlo Forecast", color=Theme.TEXT if Theme.MODE == "Dark" else "black", fontsize=13, fontweight="bold", loc="left")

        ax.legend(loc="upper left", framealpha=0.3, fontsize=10)

        ax.grid(True, alpha=0.15, linestyle="--")

        ax.tick_params(colors=Theme.TEXT if Theme.MODE == "Dark" else "black")

        ax.xaxis.set_major_locator(mdates.AutoDateLocator(maxticks=8))

        ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))

        fig.tight_layout()

        canvas = FigureCanvasTkAgg(fig, master=self.forecast_chart_frame)

        canvas.draw()

        canvas.get_tk_widget().pack(fill="both", expand=True)

        plt.close(fig)

    # ---- Trending ----

    def update_trending_tab(self):

        tab = self._clear_tab("Trending")

        hdr = page_heading(tab, "TRENDING", "Trending Tickers", "r/wallstreetbets + r/stocks + r/investing - what retail traders are talking about", accent="#39ff14")

        ctk.CTkButton(hdr, text="Refresh Trending", width=140, height=32, font=ctk.CTkFont(size=12, weight="bold"),

                      fg_color=Theme.ACCENT, command=self._refresh_trending).pack(side="right", padx=10)

        self.trending_status = ctk.CTkLabel(hdr, text="", text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=11))

        self.trending_status.pack(side="right", padx=10)

        self.trending_scroll = ctk.CTkScrollableFrame(tab)

        self.trending_scroll.pack(fill="both", expand=True, padx=5, pady=5)

        # Always show data immediately - cached, fallback, then live

        cached = TrendingScanner.load_cache()

        if cached:

            self._render_trending(cached, cached_from="cache")

            self.trending_status.configure(text=f"Cached - {len(cached)} tickers")

            self.after(500, self._refresh_trending)

        else:

            fb = TrendingScanner._fallback_data()

            self._render_trending(fb, cached_from="fallback")

            self.trending_status.configure(text="Loading live data...")

            self.after(100, self._refresh_trending)

    def *refresh*trending(self):

        self.trending_status.configure(text="Scanning...")

        threading.Thread(target=self._trending_fetch_thread, daemon=True).start()

    def *trending*fetch_thread(self):

        try:

            results = TrendingScanner.scan_all(use_fallback_on_empty=True)

            is_fallback = len(results) &lt; 13 and all(len(r.get("sources", [])) &lt;= 1 for r in results[:3])

            [TrendingScanner.save](http://TrendingScanner.save)_cache(results)

            source_label = "fallback" if is_fallback else "live"

            self.after(0, lambda: self._render_trending(results, cached_from=source_label))

            self.after(0, lambda: self.trending_status.configure(

                text=f"{'Fallback - ' if is_fallback else 'Live - '}{[datetime.now](http://datetime.now)().strftime('%H:%M')} - {len(results)} tickers"))

        except Exception as e:

            log.exception("Trending scan failed")

            cached = TrendingScanner.load_cache()

            if cached:

                self.after(0, lambda: self._render_trending(cached, cached_from="stale-cache"))

                self.after(0, lambda: self.trending_status.configure(text=f"Old cache - {len(cached)} tickers"))

            else:

                fb = TrendingScanner._fallback_data()

                self.after(0, lambda: self._render_trending(fb, cached_from="fallback"))

                self.after(0, lambda: self.trending_status.configure(text="Offline - retry?"))

    def *render*trending(self, results, cached_from="live"):

        for w in self.trending_scroll.winfo_children():

            w.destroy()

        if not results:

            ctk.CTkLabel(self.trending_scroll, text="No tickers found. Reddit may be rate-limiting. Try again in a minute.",

                         text_color=Theme.TEXT_MUTED, wraplength=800).pack(pady=60)

            return

        summary_frame = ctk.CTkFrame(self.trending_scroll, fg_color="transparent")

        summary_frame.pack(fill="x", padx=10, pady=(5, 10))

        total_mentions = sum(r["mentions"] for r in results)

        bullish_count = sum(1 for r in results if "Bullish" in r.get("sentiment", ""))

        bearish_count = sum(1 for r in results if "Bearish" in r.get("sentiment", ""))

        if cached_from == "fallback":

            source_label = "Offline - showing typical trending tickers"

        elif cached_from in ("stale-cache", "cache"):

            source_label = "Cached"

        else:

            source_label = "Live from Reddit"

        ctk.CTkLabel(summary_frame, text=f"{source_label}  -  {len(results)} tickers trending  -  {total_mentions} total mentions  -  "

                     f"{bullish_count} bullish  -  {bearish_count} bearish",

                     text_color=Theme.TEXT_MUTED, font=ctk.CTkFont(size=11)).pack(anchor="w")

        if cached_from == "fallback":

            ctk.CTkLabel(summary_frame,

                         text="Note: These are representative tickers, not live data. Click Refresh to try Reddit again.",

                         text_color="#39ff14", font=ctk.CTkFont(size=10, slant="italic")).pack(anchor="w", pady=(2, 0))

        rank_header = ctk.CTkFrame(self.trending_scroll, fg_color=Theme.CARD, corner_radius=6)

        rank_header.pack(fill="x", padx=10, pady=(0, 3))

        for col_name, weight in [("Rank", 0.08), ("Ticker", 0.12), ("Mentions", 0.10), ("Ups", 0.09), ("Sentiment", 0.13), ("Top Post", 0.48)]:

            ctk.CTkLabel(rank_header, text=col_name, font=ctk.CTkFont(size=11, weight="bold"), text_color=Theme.TEXT_MUTED).pack(side="left", padx=4, pady=(6, 4))

        for rank, item in enumerate(results, 1):

            self._render_trending_row(rank, item)

        ctk.CTkLabel(self.trending_scroll, text="", font=ctk.CTkFont(size=10)).pack(pady=10)

    def *render*trending_row(self, rank, item):

        ticker = item["ticker"]

        mentions = item["mentions"]

        total_ups = item.get("total_ups", 0)

        sentiment = item.get("sentiment", "Mixed")

        top_posts = item.get("top_posts", [])

        sources = item.get("sources", [])

        sample_titles = item.get("sample_titles", [])

        if "Bullish" in sentiment:

            sent_color = [Theme.GREEN](http://Theme.GREEN)

        elif "Bearish" in sentiment:

            sent_color = [Theme.RED](http://Theme.RED)

        else:

            sent_color = Theme.YELLOW

        if rank == 1:

            rank_txt, rank_clr = "#1", Theme.YELLOW

        elif rank == 2:

            rank_txt, rank_clr = "#2", "#cccccc"

        elif rank == 3:

            rank_txt, rank_clr = "#3", "#ffb300"

        else:

            rank_txt, rank_clr = f"#{rank}", Theme.TEXT_MUTED

        row_card = ctk.CTkFrame(self.trending_scroll, fg_color=Theme.CARD if rank % 2 == 1 else "transparent", corner_radius=8)

        row_card.pack(fill="x", padx=10, pady=2)

        ctk.CTkLabel(row_card, text=rank_txt, width=45, anchor="center", font=ctk.CTkFont(size=13, weight="bold"), text_color=rank_clr).pack(side="left", padx=(4, 2), pady=6)

        ticker_btn = ctk.CTkButton(row_card, text=ticker, width=80, anchor="w",

                                   font=ctk.CTkFont(size=14, weight="bold"),

                                   fg_color="transparent", hover_color="#33ff33",

                                   text_color=[Theme.BLUE](http://Theme.BLUE),

                                   command=lambda t=ticker: self.analyze_ticker(t))

        ticker_btn.pack(side="left", padx=2, pady=4)

        ctk.CTkLabel(row_card, text=str(mentions), width=65, anchor="center", font=ctk.CTkFont(size=14, weight="bold"), text_color="white").pack(side="left", padx=2, pady=6)

        ups_str = f"{total_ups / 1000:.1f}K" if total_ups &gt;= 1000 else str(total_ups)

        ctk.CTkLabel(row_card, text=ups_str, width=55, anchor="center", font=ctk.CTkFont(size=13), text_color=Theme.TEXT_MUTED).pack(side="left", padx=2, pady=6)

        ctk.CTkLabel(row_card, text=sentiment, width=105, anchor="center", font=ctk.CTkFont(size=12, weight="bold"), text_color=sent_color).pack(side="left", padx=2, pady=6)

        top_title = top_posts[0]["title"] if top_posts else (sample_titles[0] if sample_titles else "")

        top_sent = top_posts[0]["sentiment"] if top_posts else ""

        display_title = (top_title[:100] + "...") if len(top_title) &gt; 100 else top_title

        ctk.CTkLabel(row_card, text=f"{display_title}  {top_sent}", anchor="w", font=ctk.CTkFont(size=12), text_color="#cccccc").pack(side="left", padx=6, pady=6, fill="x", expand=True)

        if sources and len(sources) &gt; 1:

            src_text = " - ".join(sources)

            ctk.CTkLabel(row_card, text=src_text, font=ctk.CTkFont(size=9), text_color=Theme.TEXT_MUTED).pack(side="right", padx=8)

    # ---- Export ----

    def export_report(self):

        if self.current_data is None:

            messagebox.showwarning("Warning", "Analyze a stock first!")

            return

        fpath = filedialog.asksaveasfilename(defaultextension=".pdf",

                                             filetypes=[("PDF Report", "*.pdf"), ("CSV Data", "*.csv")],

                                             initialfile=f"{self.current_ticker}_report")

        if not fpath:

            return

        if fpath.endswith(".csv"):

            self.current_[data.to](http://data.to)_csv(fpath)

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

                self.after(0, lambda: messagebox.showerror("Error", f"Failed to generate PDF:\n{str(e)}"))

                self.after(0, lambda: self.status_var.set("Export failed"))

        threading.Thread(target=worker, daemon=True).start()

    def *generate*colorful_pdf(self, fpath):

        """Generate a colorful, comprehensive PDF report."""

        from matplotlib.backends.backend_pdf import PdfPages

        import matplotlib.patches as mpatches

        info = self.current_info or {}

        data = self.current_data

        ticker = self.current_ticker

        company_name = info.get('longName', info.get('shortName', ticker))

        # Get scores

        f_score, f_max, f_pct, f_details = FundamentalAnalysis.get_score(info)

        t_score, t_max, t_pct, t_details = TechnicalScore.get_score(self.current_data)

        overall = (f_pct + t_pct) / 2

        # Current price info

        cp = float(data["Close"].iloc[-1])

        pp = float(data["Close"].iloc[-2]) if len(data) &gt; 1 else cp

        change = cp - pp

        change_pct = (change / pp) * 100 if pp else 0

        sym = currency_symbol(ticker)

        # Determine rating colors

        if overall &gt;= 70:

            rating_color = '#00cc00'; rating_text = "STRONG BUY"

        elif overall &gt;= 50:

            rating_color = '#66ff33'; rating_text = "BUY"

        elif overall &gt;= 30:

            rating_color = '#ffcc00'; rating_text = "HOLD"

        else:

            rating_color = '#ff3333'; rating_text = "SELL"

        with PdfPages(fpath) as pdf:

            # ========== PAGE 1: COVER ==========

            fig = plt.figure(figsize=(8.5, 11))

            fig.patch.set_facecolor("#1a1a2e")

            ax_header = fig.add_axes([0.0, 0.85, 1.0, 0.15])

            ax_header.set_facecolor("#00e5ff")

            ax_header.set_xlim(0, 1); ax_header.set_ylim(0, 1); ax_header.axis('off')

            ax_header.text(0.5, 0.7, "STOCK ANALYZER PRO", fontsize=32, fontweight='bold', color='white', ha='center', va='center', family='sans-serif')

            ax_header.text(0.5, 0.25, "v3.5.1 - Professional Stock Analysis Report", fontsize=12, color='#1a1a2e', ha='center', va='center', family='sans-serif')

            ax_main = fig.add_axes([0.05, 0.35, 0.9, 0.48])

            ax_main.set_facecolor("#16213e"); ax_main.axis('off')

            ax_main.text(0.5, 0.95, ticker, fontsize=48, fontweight='bold', color='#00e5ff', ha='center', va='top', family='sans-serif')

            ax_main.text(0.5, 0.85, company_name, fontsize=18, color='white', ha='center', va='top', family='sans-serif')

            ax_main.text(0.5, 0.68, rating_text, fontsize=36, fontweight='bold', color=rating_color, ha='center', va='center', family='sans-serif')

            ax_main.text(0.5, 0.52, f"Overall Score: {overall:.1f}%", fontsize=20, color='white', ha='center', va='center', family='sans-serif')

            change_color = '#00cc00' if change &gt;= 0 else '#ff3333'

            ax_main.text(0.5, 0.35, f"{sym}{cp:.2f}", fontsize=28, fontweight='bold', color='white', ha='center', va='center', family='sans-serif')

            ax_main.text(0.5, 0.25, f"{change:+.2f} ({change_pct:+.2f}%)", fontsize=16, color=change_color, ha='center', va='center', family='sans-serif')

            ax_footer = fig.add_axes([0.0, 0.0, 1.0, 0.08])

            ax_footer.set_facecolor("#0f0f23"); ax_footer.axis('off')

            ax_footer.text(0.5, 0.5, f"Generated on {[datetime.now](http://datetime.now)().strftime('%B %d, %Y at %H:%M')} | Stock Analyzer Pro v3.5.1",

                           fontsize=10, color='#888888', ha='center', va='center', family='sans-serif')

            pdf.savefig(fig, bbox_inches='tight', facecolor=fig.get_facecolor())

            plt.close(fig)

            # ========== PAGE 2: EXECUTIVE SUMMARY ==========

            fig2 = plt.figure(figsize=(8.5, 11)); fig2.patch.set_facecolor("white")

            ax_h2 = fig2.add_axes([0.0, 0.92, 1.0, 0.08]); ax_h2.set_facecolor("#1a1a2e"); ax_h2.axis('off')

            ax_h2.text(0.5, 0.5, f"EXECUTIVE SUMMARY - {ticker}", fontsize=20, fontweight='bold', color='white', ha='center', va='center', family='sans-serif')

            ax_c2 = fig2.add_axes([0.05, 0.15, 0.9, 0.75]); ax_c2.set_facecolor("white"); ax_c2.axis('off')

            y_pos = 0.98; line_height = 0.06

            ax_c2.text(0.0, y_pos, "COMPANY INFORMATION", fontsize=14, fontweight='bold', color='#00e5ff', family='sans-serif')

            y_pos -= line_height * 1.5

            company_info = [

                ("Sector", info.get('sector', 'N/A')),

                ("Industry", info.get('industry', 'N/A')),

                ("Country", info.get('country', 'N/A')),

                ("Market Cap", format_number(info.get('marketCap'), sym)),

                ("52W High", f"{sym}{info.get('fiftyTwoWeekHigh', 'N/A')}"),

                ("52W Low", f"{sym}{info.get('fiftyTwoWeekLow', 'N/A')}"),

            ]

            for label, value in company_info:

                ax_c2.text(0.02, y_pos, f"* {label}:", fontsize=11, color='#333333', family='sans-serif')

                ax_c2.text(0.35, y_pos, str(value), fontsize=11, color='#1a1a2e', fontweight='bold', family='sans-serif')

                y_pos -= line_height

            y_pos -= line_height * 0.5

            ax_c2.text(0.0, y_pos, "KEY METRICS", fontsize=14, fontweight='bold', color='#00e5ff', family='sans-serif')

            y_pos -= line_height * 1.5

            metrics = [

                ("P/E Ratio", f"{info.get('trailingPE', 'N/A'):.2f}" if info.get('trailingPE') else "N/A"),

                ("Forward P/E", f"{info.get('forwardPE', 'N/A'):.2f}" if info.get('forwardPE') else "N/A"),

                ("P/B Ratio", f"{info.get('priceToBook', 'N/A'):.2f}" if info.get('priceToBook') else "N/A"),

                ("ROE", f"{info.get('returnOnEquity', 0) * 100:.1f}%" if info.get('returnOnEquity') else "N/A"),

                ("Debt/Equity", f"{info.get('debtToEquity', 'N/A'):.1f}" if info.get('debtToEquity') else "N/A"),

                ("Beta", f"{info.get('beta', 'N/A'):.2f}" if info.get('beta') else "N/A"),

            ]

            for i, (label, value) in enumerate(metrics):

                col = i % 2; row = i // 2

                box_x = col  *0.48; box_y = y_pos - row*  line_height * 2

                rect = mpatches.FancyBboxPatch((box_x, box_y - line_height  *1.5), 0.45, line_height*  1.8,

                                               boxstyle="round,pad=0.02", facecolor='#e8f4f8', edgecolor='#00e5ff', linewidth=1.5)

                ax_c2.add_patch(rect)

                ax_c2.text(box_x + 0.225, box_y - line_height * 0.5, label, fontsize=9, color='#666666', ha='center', family='sans-serif')

                ax_c2.text(box_x + 0.225, box_y - line_height * 1.2, value, fontsize=12, fontweight='bold', color='#1a1a2e', ha='center', family='sans-serif')

            pdf.savefig(fig2, bbox_inches='tight', facecolor='white'); plt.close(fig2)

            # ========== PAGE 3: SCORES ==========

            fig3 = plt.figure(figsize=(8.5, 11)); fig3.patch.set_facecolor("white")

            ax_h3 = fig3.add_axes([0.0, 0.92, 1.0, 0.08]); ax_h3.set_facecolor("#1a1a2e"); ax_h3.axis('off')

            ax_h3.text(0.5, 0.5, f"ANALYSIS SCORES - {ticker}", fontsize=20, fontweight='bold', color='white', ha='center', va='center', family='sans-serif')

            ax_c3 = fig3.add_axes([0.05, 0.12, 0.9, 0.78]); ax_c3.set_facecolor("white"); ax_c3.axis('off')

            score_y = 0.85; bar_height = 0.12

            ax_c3.text(0.0, score_y + bar_height + 0.03, "FUNDAMENTAL SCORE", fontsize=14, fontweight='bold', color='#00cc00', family='sans-serif')

            ax_c3.add_patch(mpatches.FancyBboxPatch((0.0, score_y), 0.7, bar_height, boxstyle="round,pad=0.01", facecolor='#eeeeee', edgecolor='#cccccc', linewidth=1))

            f_width = (f_pct / 100) * 0.7

            f_color = '#00cc00' if f_pct &gt;= 70 else '#ffcc00' if f_pct &gt;= 40 else '#ff3333'

            ax_c3.add_patch(mpatches.FancyBboxPatch((0.0, score_y), f_width, bar_height, boxstyle="round,pad=0.01", facecolor=f_color, edgecolor='none'))

            ax_c3.text(0.72, score_y + bar_height / 2, f"{f_pct:.0f}%", fontsize=14, fontweight='bold', color=f_color, va='center', family='sans-serif')

            score_y -= bar_height + 0.08

            for metric, value, sig, pts in f_details[:6]:

                ax_c3.text(0.05, score_y, f"* {metric}: {value} ({sig})", fontsize=10, color='#333333', family='sans-serif')

                score_y -= 0.05

            score_y -= 0.08

            ax_c3.text(0.0, score_y + bar_height + 0.03, "TECHNICAL SCORE", fontsize=14, fontweight='bold', color='#00e5ff', family='sans-serif')

            ax_c3.add_patch(mpatches.FancyBboxPatch((0.0, score_y), 0.7, bar_height, boxstyle="round,pad=0.01", facecolor='#eeeeee', edgecolor='#cccccc', linewidth=1))

            t_width = (t_pct / 100) * 0.7

            t_color = '#00cc00' if t_pct &gt;= 70 else '#ffcc00' if t_pct &gt;= 40 else '#ff3333'

            ax_c3.add_patch(mpatches.FancyBboxPatch((0.0, score_y), t_width, bar_height, boxstyle="round,pad=0.01", facecolor=t_color, edgecolor='none'))

            ax_c3.text(0.72, score_y + bar_height / 2, f"{t_pct:.0f}%", fontsize=14, fontweight='bold', color=t_color, va='center', family='sans-serif')

            score_y -= bar_height + 0.08

            for metric, value, sig, pts in t_details[:8]:

                ax_c3.text(0.05, score_y, f"* {metric}: {value} ({sig})", fontsize=10, color='#333333', family='sans-serif')

                score_y -= 0.05

            score_y -= 0.1

            ax_c3.text(0.5, score_y, "OVERALL RATING", fontsize=16, fontweight='bold', color='#1a1a2e', ha='center', family='sans-serif')

            score_y -= 0.08

            ax_c3.add_patch(mpatches.FancyBboxPatch((0.2, score_y - 0.08), 0.6, 0.15, boxstyle="round,pad=0.02", facecolor=rating_color, edgecolor='none'))

            ax_c3.text(0.5, score_y, f"{overall:.0f}% - {rating_text}", fontsize=20, fontweight='bold', color='white', ha='center', va='center', family='sans-serif')

            pdf.savefig(fig3, bbox_inches='tight', facecolor='white'); plt.close(fig3)

            # ========== PAGE 4: PRICE CHART ==========

            fig4 = plt.figure(figsize=(8.5, 11)); fig4.patch.set_facecolor('#1a1a2e')

            ax_h4 = fig4.add_axes([0.0, 0.92, 1.0, 0.08]); ax_h4.set_facecolor("#00e5ff"); ax_h4.axis('off')

            ax_h4.text(0.5, 0.5, f"PRICE CHART - {ticker}", fontsize=20, fontweight='bold', color='white', ha='center', va='center', family='sans-serif')

            ax_c4 = fig4.add_axes([0.08, 0.12, 0.84, 0.78]); ax_c4.set_facecolor('#16213e')

            ax_c4.plot(data.index, data['Close'], color='#00e5ff', linewidth=1.5, label='Close Price')

            if len(data) &gt;= 20:

                ax_c4.plot(data.index, TechnicalIndicators.SMA(data, 20), color='#ffcc00', linewidth=1, alpha=0.7, label='SMA 20')

            if len(data) &gt;= 50:

                ax_c4.plot(data.index, TechnicalIndicators.SMA(data, 50), color='#ff6600', linewidth=1, alpha=0.7, label='SMA 50')

            ax_c4.set_xlabel('Date', color='white', fontsize=10); ax_c4.set_ylabel('Price', color='white', fontsize=10)

            ax_c4.set_title(f'{ticker} - {self.period_var.get().upper()} Price History', color='white', fontsize=12, fontweight='bold')

            ax_c4.tick_params(colors='white', labelsize=8)

            ax_c4.spines['top'].set_visible(False); ax_c4.spines['right'].set_visible(False)

            ax_c4.spines['bottom'].set_color('#666666'); ax_c4.spines['left'].set_color('#666666')

            ax_c4.grid(True, alpha=0.2, color='gray')

            ax_c4.legend(loc='upper left', facecolor='#16213e', edgecolor='#00e5ff', labelcolor='white', fontsize=9)

            fig4.autofmt_xdate()

            pdf.savefig(fig4, bbox_inches='tight', facecolor=fig4.get_facecolor()); plt.close(fig4)

            # ========== PAGE 5: NEWS &amp; AI SUMMARY ==========

            fig5 = plt.figure(figsize=(8.5, 11)); fig5.patch.set_facecolor("white")

            ax_h5 = fig5.add_axes([0.0, 0.92, 1.0, 0.08]); ax_h5.set_facecolor("#1a1a2e"); ax_h5.axis('off')

            ax_h5.text(0.5, 0.5, f"NEWS &amp; AI SUMMARY - {ticker}", fontsize=20, fontweight='bold', color='white', ha='center', va='center', family='sans-serif')

            ax_c5 = fig5.add_axes([0.05, 0.10, 0.9, 0.80]); ax_c5.set_facecolor("white"); ax_c5.axis('off')

            y = 0.98; line_h = 0.045

            ax_c5.text(0.0, y, "AI NEWS SUMMARY", fontsize=14, fontweight='bold', color='#ff2d95', family='sans-serif')

            y -= line_h * 1.5

            if self.current_news:

                summary = AISummarizer.summarize(ticker, self.current_news, change_pct, self.settings)

                for line in summary.split('\n')[:20]:

                    if line.strip():

                        ax_c5.text(0.02, y, line, fontsize=9, color='#333333', family='monospace')

                        y -= line_h

            else:

                ax_c5.text(0.02, y, "No news data available.", fontsize=10, color='#888888', family='sans-serif', style='italic')

                y -= line_h

            y -= line_h

            ax_c5.text(0.0, y, "RECENT NEWS HEADLINES", fontsize=14, fontweight='bold', color='#00e5ff', family='sans-serif')

            y -= line_h * 1.5

            if self.current_news:

                for i, news in enumerate(self.current_news[:10]):

                    title = news.get('title', 'No title')

                    publisher = news.get('publisher', 'Unknown')

                    if len(title) &gt; 80:

                        title = title[:77] + '...'

                    ax_c5.text(0.02, y, f"{i+1}. {title}", fontsize=9, color='#1a1a2e', family='sans-serif')

                    y -= line_h * 0.8

                    ax_c5.text(0.04, y, f"   Source: {publisher}", fontsize=8, color='#888888', family='sans-serif', style='italic')

                    y -= line_h * 1.2

            else:

                ax_c5.text(0.02, y, "No news available.", fontsize=10, color='#888888', family='sans-serif', style='italic')

            pdf.savefig(fig5, bbox_inches='tight', facecolor='white'); plt.close(fig5)

            # ========== PAGE 6: DISCLAIMER ==========

            fig6 = plt.figure(figsize=(8.5, 11)); fig6.patch.set_facecolor('#f5f5f5')

            ax_c6 = fig6.add_axes([0.1, 0.3, 0.8, 0.4]); ax_c6.set_facecolor('#ffffff'); ax_c6.axis('off')

            ax_c6.text(0.5, 0.9, "IMPORTANT DISCLAIMER", fontsize=16, fontweight='bold', color='#ff3333', ha='center', family='sans-serif')

            disclaimer = (

                "This report is provided for informational purposes only and should NOT be\n"

                "construed as financial advice. The analysis and predictions contained\n"

                "herein are based on historical data and technical indicators which do\n"

                "not guarantee future results.\n\n"

                "Stock prices are subject to market risks and can be volatile. Past\n"

                "performance is not indicative of future returns.\n\n"

                "Always conduct your own research and consult with a qualified financial\n"

                "advisor before making any investment decisions.\n\n"

                "Stock Analyzer Pro v3.5.1 is a technical analysis tool and should be\n"

                "used responsibly. The developers assume no liability for any investment\n"

                "losses incurred through the use of this application."

            )

            ax_c6.text(0.5, 0.5, disclaimer, fontsize=10, color='#333333', ha='center', va='center', family='sans-serif', linespacing=1.5)

            pdf.savefig(fig6, bbox_inches='tight', facecolor='#f5f5f5'); plt.close(fig6)

    def toast(self, msg, color=None):

        self.status_var.set(msg)

        self.after(4000, lambda: self.status_var.set("Ready"))

    def *raise*toplevel(self, win):

        """Force a CTkToplevel to appear visibly on top of the main window.

        CustomTkinter toplevels (especially modal ones with grab_set) often open

        BEHIND the main CTk window or at the same (0,0) corner, making them look

        invisible/frozen. We explicitly position the window offset from the main

        window, then deiconify/lift/topmost/focus so it is guaranteed visible.

        """

        try:

            self.update_idletasks()

            win.update_idletasks()

            # Position it offset from the main window so it can NEVER be hidden behind it.

            try:

                mx = self.winfo_x(); my = self.winfo_y()

                x = mx + 80; y = my + 80

                sw = self.winfo_screenwidth(); sh = self.winfo_screenheight()

                x = min(max(0, x), max(0, sw - 600))

                y = min(max(0, y), max(0, sh - 300))

            except Exception:

                x, y = 120, 120

            win.geometry(f"+{x}+{y}")

            win.deiconify()

            try:

                win.state("normal")

            except Exception:

                pass

            win.lift()

            win.attributes("-topmost", True)

            win.focus_force()

            # release topmost after the window is up so it doesn't stay always-on-top

            win.after(250, lambda: win.attributes("-topmost", False))

        except Exception as e:

            log.warning(f"_raise_toplevel failed: {e}")

    # ---- Daily Top 20 Scores ----

    def open_top20_scores(self):

        """Show the Daily Top 20 scores inside the app (as a tab) instead of a popup window."""

        # Make sure the tab content exists

        if not getattr(self, "_top20_built", False):

            self._build_top20_tab()

        # Refresh universe counts now that the ticker DB is loaded

        try:

            us_n, in_n = self._top20_universe_counts()

            self.top20_universe_var.set(

                f"Universe: US ({us_n}) + India NSE ({in_n}) = {us_n + in_n}")

        except Exception:

            pass

        self.tabs.set("Top 20")

        # Auto-run the scan shortly after opening, if enabled.

        if getattr(self, "top20_autorun_var", None) is not None and self.top20_autorun_var.get():

            self.after(300, self._run_top20_scan)

    def *build*top20_tab(self):

        """Build the Daily Top 20 scores UI inside the 'Top 20' tab."""

        tab = [self.tabs.tab](http://self.tabs.tab)("Top 20")

        for w in tab.winfo_children():

            w.destroy()

        # Header

        hdr = page_heading(tab, "TOP 20", "Daily Top 20 Stock Scores",

                           "Fundamental (70%) + Technical (30%)  -  US + India NSE",

                           accent=Theme.YELLOW)

        us_n, in_n = self._top20_universe_counts()

        self.top20_universe_var = ctk.StringVar(

            value=f"Universe: US ({us_n}) + India NSE ({in_n}) = {us_n + in_n}")

        ctk.CTkLabel(hdr, textvariable=self.top20_universe_var,

                     font=ctk.CTkFont(size=11), text_color=Theme.TEXT_MUTED).pack(side="right", padx=10)

        # Control frame: market selection + auto-run + status

        control_frame = ctk.CTkFrame(tab, fg_color=Theme.CARD, corner_radius=8)

        control_frame.pack(fill="x", padx=10, pady=(0, 5))

        self.score_market_var = ctk.StringVar(value="all")

        ctk.CTkLabel(control_frame, text="Market:", text_color="#aaaaaa").pack(side="left", padx=(12, 5), pady=10)

        market_frame = ctk.CTkFrame(control_frame, fg_color="transparent")

        market_frame.pack(side="left", padx=5)

        ctk.CTkRadioButton(market_frame, text="All Markets", variable=self.score_market_var, value="all", command=self.update_top20_results).pack(side="left", padx=5)

        ctk.CTkRadioButton(market_frame, text="US Only", variable=self.score_market_var, value="us", command=self.update_top20_results).pack(side="left", padx=5)

        ctk.CTkRadioButton(market_frame, text="India Only", variable=self.score_market_var, value="in", command=self.update_top20_results).pack(side="left", padx=5)

        self.top20_autorun_var = tk.BooleanVar(value=bool(self.settings.get("top20_autorun", True)))

        ctk.CTkCheckBox(control_frame, text="Auto-run scan on open", variable=self.top20_autorun_var,

                        command=self._save_top20_autorun, fg_color="#39ff14", text_color="#ffffff",

                        font=ctk.CTkFont(size=12)).pack(side="left", padx=15)

        self.score_status_var = ctk.StringVar(value="Ready - Click 'Run Scan' to analyze")

        ctk.CTkLabel(control_frame, textvariable=self.score_status_var, text_color="#39ff14",

                     font=ctk.CTkFont(size=11)).pack(side="right", padx=12)

        # Action buttons

        button_frame = ctk.CTkFrame(tab, fg_color="transparent")

        button_frame.pack(fill="x", padx=10, pady=(0, 5))

        ctk.CTkButton(button_frame, text="Run Scan", fg_color="#00e5ff", text_color="#000000",

                      font=ctk.CTkFont(size=13, weight="bold"), height=36,

                      command=self._run_top20_scan).pack(side="left", padx=5)

        ctk.CTkButton(button_frame, text="Export Top 20", fg_color="#39ff14", text_color="#000000",

                      font=ctk.CTkFont(size=13, weight="bold"), height=36,

                      command=self._export_top20).pack(side="left", padx=5)

        ctk.CTkButton(button_frame, text="Analyze #1", fg_color="#ff2d95", text_color="#ffffff",

                      font=ctk.CTkFont(size=13, weight="bold"), height=36,

                      command=self._analyze_selected_from_top20).pack(side="left", padx=5)

        # Progress bar

        self.score_progress = ctk.CTkProgressBar(tab, progress_color="#00e5ff", fg_color="#1a1a1a", height=8)

        self.score_progress.pack(fill="x", padx=10, pady=(0, 5))

        self.score_progress.set(0)

        # Results container

        results_container = ctk.CTkFrame(tab, fg_color="transparent")

        results_container.pack(fill="both", expand=True, padx=10, pady=5)

        header_row = ctk.CTkFrame(results_container, fg_color="#1a1a1a", corner_radius=5)

        header_row.pack(fill="x", pady=(0, 2))

        for text, width in [("#", 40), ("Rank", 50), ("Ticker", 100), ("Company Name", 200), ("Market", 60),

                            ("Price", 80), ("Fund.", 70), ("Tech.", 70), ("Overall", 80), ("Rating", 100)]:

            ctk.CTkLabel(header_row, text=text, font=ctk.CTkFont(size=11, weight="bold"), text_color="#00e5ff", width=width).pack(side="left", padx=5, pady=8)

        self.score_results_frame = ctk.CTkScrollableFrame(results_container, fg_color="transparent")

        self.score_results_frame.pack(fill="both", expand=True)

        # Store scored results + show placeholder

        self.scored_stocks = []

        self._top20_built = True

        self._display_top20_results()

    def *save*top20_autorun(self):

        """Persist the Top 20 auto-run checkbox state."""

        self.settings["top20_autorun"] = bool(self.top20_autorun_var.get())

        [SettingsManager.save](http://SettingsManager.save)(self.settings)

    def *top20*market_tickers(self, market="all"):

        """Build the Top 20 scan universe from the comprehensive ticker_db.

        Uses the large DB built at startup (US ~559, India NSE ~1900) instead of

        the tiny US_TICKERS/INDIA_TICKERS lists. India uses NSE (.NS) only to

        avoid double-scoring BSE twins of the same company. Caps keep runtime sane.

        Returns the sorted list of tickers for the requested market.

        """

        db = getattr(self, "ticker_db", {}) or {}

        us_all = sorted(t for t, m in db.items() if m.get("region") == "US")

        in_all = sorted(t for t, m in db.items()

                        if m.get("region") == "IN" and ".NS" in t)

        # Fall back to the small top-level lists if the DB somehow isn't built

        if not us_all:

            us_all = sorted(US_TICKERS)

        if not in_all:

            in_all = sorted(t for t in INDIA_TICKERS if ".NS" in t)

        us = us_all[:TOP20_US_CAP]

        ind = in_all[:TOP20_IN_CAP]

        if market == "us":

            return us

        if market == "in":

            return ind

        return us + ind

    def *top20*universe_counts(self):

        """Return (us_count, in_count) actually used by the scanner (post-cap)."""

        db = getattr(self, "ticker_db", {}) or {}

        us_avail = len([t for t, m in db.items() if m.get("region") == "US"]) or len(US_TICKERS)

        in_avail = len([t for t, m in db.items()

                        if m.get("region") == "IN" and ".NS" in t]) or len([t for t in INDIA_TICKERS if ".NS" in t])

        return min(us_avail, TOP20_US_CAP), min(in_avail, TOP20_IN_CAP)

    def *run*top20_scan(self):

        """Run the scan to score all stocks."""

        market = self.score_market_var.get()

        for widget in self.score_results_frame.winfo_children():

            widget.destroy()

        self.scored_stocks = []

        self.score_progress.set(0)

        tickers = self._top20_market_tickers(market)

        total = len(tickers)

        self.score_status_var.set(f"Scanning 0/{total} stocks...")

        threading.Thread(target=self._top20_scan_thread, args=(tickers,), daemon=True).start()

    def *download*with_retry(self, batch, tries=3):

        """Batch-download 3mo daily OHLCV via [yf.download](http://yf.download), retrying on rate limits."""

        delay = 1.0

        last = None

        for attempt in range(tries):

            try:

                return [yf.download](http://yf.download)(batch, period="3mo", interval="1d", group_by="ticker",

                                   threads=True, progress=False, auto_adjust=True, prepost=False)

            except Exception as e:

                last = e

                if attempt == tries - 1:

                    break

                if *is*rate_limit(e):

                    time.sleep(delay + random.uniform(0, 0.5))

                    delay *= 2

                else:

                    time.sleep(0.5)

        if last is not None:

            raise last

        return None

    def *batch*download_prices(self, tickers, batch_size=100):

        """Download price history for ALL tickers in parallel batches (fast path).

        Replaces thousands of individual .history() calls with a handful of

        internally-threaded [yf.download](http://yf.download) batch calls. Returns {ticker: DataFrame}.

        """

        out = {}

        n = len(tickers)

        nbatches = (n + batch_size - 1) // batch_size if n else 0

        for bi, i in enumerate(range(0, n, batch_size)):

            batch = tickers[i:i + batch_size]

            try:

                data = self._download_with_retry(batch)

            except Exception as e:

                log.debug(f"batch download failed: {e}")

                data = None

            if data is not None and not getattr(data, "empty", True):

                for t in batch:

                    try:

                        if len(batch) == 1:

                            sub = data

                        else:

                            if t not in data:

                                continue

                            sub = data[t]

                        if sub is None or sub.empty:

                            continue

                        sub = sub.dropna(how="all")

                        if len(sub) &lt; 2:

                            continue

                        out[t] = sub

                    except Exception:

                        continue

            frac = 0.05 + 0.15 * ((bi + 1) / nbatches if nbatches else 1.0)

            self.after(0, lambda f=frac: self.score_progress.set(f))

            self.after(0, lambda b=bi, nb=nbatches: self.score_status_var.set(f"Downloading prices - batch {b+1}/{nb}..."))

        return out

    def *fetch*info_with_retry(self, ticker, tries=4):

        """Fetch a ticker's fundamentals (.info) with exponential back-off on 429."""

        delay = 1.0

        for attempt in range(tries):

            try:

                return yf.Ticker(ticker).info or {}

            except Exception as e:

                if attempt == tries - 1:

                    log.debug(f"info fetch failed for {ticker}: {e}")

                    return {}

                if *is*rate_limit(e):

                    time.sleep(delay + random.uniform(0, 0.5))

                    delay *= 2

                else:

                    time.sleep(0.4)

        return {}

    def *score*fundamental(self, ticker, data, t_pct):

        """Fetch fundamentals (with retry) and combine with the pre-computed

        technical score into the final Top-20 result dict. Runs in a worker thread."""

        try:

            info = self._fetch_info_with_retry(ticker)

            f_score, f_max, f_pct, f_details = FundamentalAnalysis.get_score(info)

            combined_score = (f_pct  *0.70) + (t_pct*  0.30)

            try:

                price = float(data["Close"].iloc[-1])

            except Exception:

                price = 0

            company = info.get('longName', info.get('shortName', ticker)) or ticker

            if ".NS" in ticker or ".BO" in ticker:

                market = "India"

                price_str = f"Rs{price:.2f}" if price else "N/A"

            else:

                market = "US"

                price_str = f"${price:.2f}" if price else "N/A"

            return {'ticker': ticker, 'company': company[:40], 'market': market,

                    'price': price_str, 'fundamental': f_pct, 'technical': t_pct,

                    'combined': combined_score, 'data': data, 'info': info}

        except Exception as e:

            log.debug(f"fundamental scoring error for {ticker}: {e}")

            return None

    def *top20*scan_thread(self, tickers):

        """Scan + score all tickers, optimized for speed:

        Phase 1: batch-download 3mo price history for every ticker via

                 [yf.download](http://yf.download) (internally threaded) -&gt; compute technical scores.

        Phase 2: fetch fundamentals (.info) concurrently on a thread pool with

                 automatic 429 back-off/retry, then combine into final scores.

        """

        total = len(tickers)

        # ---- Phase 1: batched price download + technical scores ----

        price_map = self._batch_download_prices(tickers)

        candidates = []  # (ticker, data, technical_pct)

        for t in tickers:

            data = price_map.get(t)

            if data is None or data.empty or len(data) &lt; 30:

                continue

            try:

                t_score, t_max, t_pct, t_details = TechnicalScore.get_score(data)

            except Exception:

                continue

            candidates.append((t, data, t_pct))

        self.after(0, lambda: self.score_progress.set(0.2))

        # ---- Phase 2: threaded fundamentals + combine ----

        scored = []

        done = 0

        cn = len(candidates)

        if cn:

            try:

                with ThreadPoolExecutor(max_workers=TOP20_SCAN_WORKERS) as ex:

                    futures = {ex.submit(self._score_fundamental, t, data, tpct): t

                               for (t, data, tpct) in candidates}

                    for fut in as_completed(futures):

                        done += 1

                        try:

                            res = fut.result()

                        except Exception as e:

                            log.debug(f"worker error for {futures[fut]}: {e}")

                            res = None

                        if res is not None:

                            scored.append(res)

                        if done % 25 == 0 or done == cn:

                            frac = 0.2 + 0.8 * (done / cn)

                            self.after(0, lambda f=frac: self.score_progress.set(f))

                            self.after(0, lambda d=done, c=cn: self.score_status_var.set(f"Scoring fundamentals {d}/{c}..."))

            except Exception:

                log.exception("Top-20 fundamentals phase failed")

        scored.sort(key=lambda x: x['combined'], reverse=True)

        self.scored_stocks = scored[:20]  # Keep top 20

        self.after(0, lambda: self._display_top20_results())

        self.after(0, lambda: self.score_status_var.set(f"Complete! Scored {len(scored)} stocks - Top 20 displayed"))

        self.after(0, lambda: self.score_progress.set(1.0))

    def update_top20_results(self, window=None):

        """Update results display (called when market filter changes)."""

        self._display_top20_results()

    def *display*top20_results(self):

        """Display the scored stocks in the results frame."""

        for widget in self.score_results_frame.winfo_children():

            widget.destroy()

        if not self.scored_stocks:

            ctk.CTkLabel(self.score_results_frame, text="No results. Click 'Run Scan' to analyze stocks.",

                         text_color="#888888", font=ctk.CTkFont(size=14)).pack(pady=50)

            return

        for rank, stock in enumerate(self.scored_stocks, 1):

            if rank &lt;= 5:

                bg_color = "#1a3a1a"  # Dark green for top 5

            elif rank &lt;= 10:

                bg_color = "#1a2a3a"  # Dark blue for 6-10

            else:

                bg_color = "#1a1a1a"  # Default dark

            row = ctk.CTkFrame(self.score_results_frame, fg_color=bg_color, corner_radius=3)

            row.pack(fill="x", pady=2)

            combined = stock['combined']

            if combined &gt;= 70:

                rating, rating_color = "STRONG BUY", "#00cc00"

            elif combined &gt;= 55:

                rating, rating_color = "BUY", "#66ff33"

            elif combined &gt;= 40:

                rating, rating_color = "HOLD", "#ffcc00"

            else:

                rating, rating_color = "SELL", "#ff3333"

            f_color = "#00cc00" if stock['fundamental'] &gt;= 60 else "#ffcc00" if stock['fundamental'] &gt;= 40 else "#ff6666"

            t_color = "#00cc00" if stock['technical'] &gt;= 60 else "#ffcc00" if stock['technical'] &gt;= 40 else "#ff6666"

            c_color = "#00cc00" if combined &gt;= 60 else "#ffcc00" if combined &gt;= 40 else "#ff6666"

            if rank == 1:

                rank_text = "1st"

            elif rank == 2:

                rank_text = "2nd"

            elif rank == 3:

                rank_text = "3rd"

            else:

                rank_text = f"{rank}th"

            rank_color = "#ffd700" if rank == 1 else "#c0c0c0" if rank == 2 else "#cd7f32" if rank == 3 else "#aaaaaa"

            ctk.CTkLabel(row, text=rank_text, font=ctk.CTkFont(size=11, weight="bold"), text_color=rank_color, width=50).pack(side="left", padx=5, pady=6)

            ctk.CTkButton(row, text=stock['ticker'], width=100, height=28, font=ctk.CTkFont(size=12, weight="bold"),

                          fg_color="#00e5ff", text_color="#000000", command=lambda s=stock: self._analyze_ticker_from_score(s)).pack(side="left", padx=5, pady=4)

            ctk.CTkLabel(row, text=stock['company'], font=ctk.CTkFont(size=10), text_color="#cccccc", width=200).pack(side="left", padx=5, pady=6)

            market_color = "#00cc00" if stock['market'] == "US" else "#ff6600"

            ctk.CTkLabel(row, text=stock['market'], font=ctk.CTkFont(size=10, weight="bold"), text_color=market_color, width=60).pack(side="left", padx=5, pady=6)

            ctk.CTkLabel(row, text=stock['price'], font=ctk.CTkFont(size=11), text_color="#ffffff", width=80).pack(side="left", padx=5, pady=6)

            ctk.CTkLabel(row, text=f"{stock['fundamental']:.0f}%", font=ctk.CTkFont(size=11, weight="bold"), text_color=f_color, width=70).pack(side="left", padx=5, pady=6)

            ctk.CTkLabel(row, text=f"{stock['technical']:.0f}%", font=ctk.CTkFont(size=11, weight="bold"), text_color=t_color, width=70).pack(side="left", padx=5, pady=6)

            ctk.CTkLabel(row, text=f"{stock['combined']:.1f}%", font=ctk.CTkFont(size=12, weight="bold"), text_color=c_color, width=80).pack(side="left", padx=5, pady=6)

            ctk.CTkLabel(row, text=rating, font=ctk.CTkFont(size=11, weight="bold"), text_color=rating_color, width=100).pack(side="left", padx=5, pady=6)

    def *analyze*ticker_from_score(self, stock):

        """Analyze a stock from the top 20 list."""

        ticker = stock['ticker']

        self.ticker_var.set(ticker)

        self.current_data = stock.get('data')

        self.current_info = stock.get('info', {})

        self.current_ticker = ticker

        self.current_news = []

        threading.Thread(target=self._fetch_news_for_ticker, args=(ticker,), daemon=True).start()

        self.after(100, lambda: self.tabs.set("Overview"))

        self.after(200, lambda: self.update_all_tabs())

        self.after(300, lambda: self.toast(f"Analyzing {ticker}"))

    def *fetch*news_for_ticker(self, ticker):

        """Fetch news for a ticker."""

        try:

            company_name = self.current_info.get('shortName', '') if self.current_info else ''

            self.current_news = NewsFetcher.get_news(ticker, company_name)

        except Exception:

            pass

    def *analyze*selected_from_top20(self):

        """Analyze the top-ranked stock."""

        if self.scored_stocks:

            self._analyze_ticker_from_score(self.scored_stocks[0])

    def *export*top20(self):

        """Export top 20 stocks to a colorful PDF (or CSV as a fallback)."""

        if not self.scored_stocks:

            messagebox.showwarning("Warning", "No results to export. Run a scan first!")

            return

        ts = [datetime.now](http://datetime.now)().strftime('%Y%m%d_%H%M')

        fpath = filedialog.asksaveasfilename(

            defaultextension=".pdf",

            filetypes=[("Colorful PDF Report", "*.pdf"), ("CSV Data", "*.csv")],

            initialfile=f"top20_scores_{ts}")

        if not fpath:

            return

        # CSV path (unchanged, quick export)

        if fpath.lower().endswith(".csv"):

            try:

                with open(fpath, 'w', encoding='utf-8') as f:

                    f.write("Rank,Ticker,Company,Market,Price,Fundamental %,Technical %,Combined Score %,Rating\n")

                    for rank, stock in enumerate(self.scored_stocks, 1):

                        combined = stock['combined']

                        rating = ("STRONG BUY" if combined &gt;= 70 else "BUY" if combined &gt;= 55

                                  else "HOLD" if combined &gt;= 40 else "SELL")

                        f.write(f"{rank},{stock['ticker']},{stock['company']},{stock['market']},"

                                f"{stock['price']},{stock['fundamental']:.1f},{stock['technical']:.1f},"

                                f"{stock['combined']:.1f},{rating}\n")

                messagebox.showinfo("Success", f"CSV exported to:\n{fpath}")

            except Exception as e:

                messagebox.showerror("Error", f"Failed to export:\n{str(e)}")

            return

        # Colorful PDF path

        self.score_status_var.set("Generating colorful PDF...")

        market = getattr(self, "score_market_var", None)

        market_label = market.get().upper() if market else "ALL"

        def worker():

            try:

                self._generate_top20_pdf(fpath, market_label)

                self.after(0, lambda: self.score_status_var.set(

                    f"PDF saved: {os.path.basename(fpath)}"))

                self.after(0, lambda: self.toast("Top 20 PDF exported", [Theme.GREEN](http://Theme.GREEN)))

                self.after(0, lambda: messagebox.showinfo(

                    "Success", f"Colorful Top 20 PDF saved to:\n{fpath}"))

            except Exception as e:

                log.exception("Top 20 PDF export failed")

                self.after(0, lambda: self.score_status_var.set("Export failed"))

                self.after(0, lambda: messagebox.showerror(

                    "Error", f"Failed to generate PDF:\n{str(e)}"))

        threading.Thread(target=worker, daemon=True).start()

    def *rating*for(self, combined):

        """Return (rating_text, rating_color) for a combined score."""

        if combined &gt;= 70:

            return "STRONG BUY", '#00cc00'

        if combined &gt;= 55:

            return "BUY", '#66ff33'

        if combined &gt;= 40:

            return "HOLD", '#ffcc00'

        return "SELL", '#ff3333'

    def *generate*top20_pdf(self, fpath, market_label="ALL"):

        """Generate a colorful multi-page Top 20 scores PDF report."""

        from matplotlib.backends.backend_pdf import PdfPages

        import matplotlib.patches as mpatches

        stocks = self.scored_stocks

        n = len(stocks)

        avg_combined = sum(s['combined'] for s in stocks) / n if n else 0

        avg_fund = sum(s['fundamental'] for s in stocks) / n if n else 0

        avg_tech = sum(s['technical'] for s in stocks) / n if n else 0

        buy_count = sum(1 for s in stocks if s['combined'] &gt;= 55)

        sell_count = sum(1 for s in stocks if s['combined'] &lt; 40)

        top_rating, top_color = self._rating_for(stocks[0]['combined']) if stocks else ("N/A", '#888888')

        now_str = [datetime.now](http://datetime.now)().strftime('%B %d, %Y at %H:%M')

        with PdfPages(fpath) as pdf:

            # ===================== PAGE 1: COVER =====================

            fig = plt.figure(figsize=(8.5, 11))

            fig.patch.set_facecolor("#1a1a2e")

            # Top banner

            ax_h = fig.add_axes([0.0, 0.86, 1.0, 0.14]); ax_h.axis('off')

            ax_h.set_xlim(0, 1); ax_h.set_ylim(0, 1)

            ax_h.add_patch(mpatches.Rectangle((0, 0), 1, 1, facecolor="#00e5ff"))

            ax_h.text(0.5, 0.62, "STOCK ANALYZER PRO", fontsize=30, fontweight='bold',

                      color='white', ha='center', va='center', family='sans-serif')

            ax_h.text(0.5, 0.20, "DAILY TOP 20 STOCK SCORES", fontsize=15, fontweight='bold',

                      color='#0f1e2e', ha='center', va='center', family='sans-serif')

            # Main panel

            ax_m = fig.add_axes([0.05, 0.30, 0.9, 0.52]); ax_m.axis('off')

            ax_m.set_xlim(0, 1); ax_m.set_ylim(0, 1)

            ax_m.add_patch(mpatches.FancyBboxPatch((0, 0), 1, 1, boxstyle="round,pad=0.02",

                                                   facecolor="#16213e", edgecolor="#00e5ff", linewidth=2))

            ax_m.text(0.5, 0.90, f"{stocks[0]['ticker']}  is the #1 pick", fontsize=20,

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

            ax_m.text(0.50, 0.28, "BUY SIGNALS", fontsize=9, color='#aaaaaa', ha='center', family='sans-serif')

            ax_m.text(0.75, 0.38, f"{sell_count}", fontsize=26, fontweight='bold',

                      color='#ff3333', ha='center', family='sans-serif')

            ax_m.text(0.75, 0.28, "SELL SIGNALS", fontsize=9, color='#aaaaaa', ha='center', family='sans-serif')

            ax_m.text(0.5, 0.12, f"Market: {market_label}  |  Combined = 70% Fundamental + 30% Technical",

                      fontsize=9, color='#888888', ha='center', family='sans-serif')

            # Footer

            ax_f = fig.add_axes([0.0, 0.0, 1.0, 0.07]); ax_f.axis('off')

            ax_f.set_xlim(0, 1); ax_f.set_ylim(0, 1)

            ax_f.add_patch(mpatches.Rectangle((0, 0), 1, 1, facecolor="#0f0f23"))

            ax_f.text(0.5, 0.5, f"Generated {now_str}  |  Stock Analyzer Pro v3.5.1  |  Not financial advice",

                      fontsize=9, color='#888888', ha='center', va='center', family='sans-serif')

            pdf.savefig(fig, bbox_inches='tight', facecolor=fig.get_facecolor()); plt.close(fig)

            # ===================== PAGE 2: RANKED TABLE =====================

            fig2 = plt.figure(figsize=(8.5, 11)); fig2.patch.set_facecolor('#1a1a2e')

            ax2 = fig2.add_axes([0.04, 0.04, 0.92, 0.90]); ax2.axis('off')

            ax2.set_xlim(0, 1); ax2.set_ylim(0, 1)

            ax2.text(0.5, 0.97, "TOP 20 RANKED STOCKS", fontsize=20, fontweight='bold',

                     color='#00e5ff', ha='center', family='sans-serif')

            ax2.text(0.5, 0.93, f"{market_label} market  -  sorted by combined score",

                     fontsize=10, color='#aaaaaa', ha='center', family='sans-serif')

            # Column geometry (x fractions)

            cols = [("#", 0.04), ("Ticker", 0.12), ("Company", 0.27),

                    ("Mkt", 0.05), ("Price", 0.10), ("Fund.", 0.10),

                    ("Tech.", 0.10), ("Overall", 0.11), ("Rating", 0.11)]

            # compute x positions left-aligned, cumulative

            x_positions = [0.0]

            for _, w in cols:

                x_positions.append(x_positions[-1] + w)

            y_top = 0.89

            row_h = 0.034

            # Header band

            ax2.add_patch(mpatches.Rectangle((0, y_top), 1, row_h, facecolor="#16213e", edgecolor='none'))

            for (name, w), x in zip(cols, x_positions):

                ax2.text(x + 0.01, y_top + row_h / 2, name, fontsize=8.5, fontweight='bold',

                         color='#00e5ff', va='center', family='sans-serif')

            # Rows

            for rank, stock in enumerate(stocks, 1):

                y = y_top - rank * row_h

                # alternating row background, top-3 highlighted

                if rank &lt;= 3:

                    bg = "#16331a"

                elif rank % 2 == 0:

                    bg = "#1f1f3a"

                else:

                    bg = "#1a1a2e"

                ax2.add_patch(mpatches.Rectangle((0, y), 1, row_h, facecolor=bg, edgecolor='none'))

                combined = stock['combined']

                rating,  *= self.*rating_for(combined)

                # medal color

                if rank == 1:

                    medal = '#ffd700'

                elif rank == 2:

                    medal = '#c0c0c0'

                elif rank == 3:

                    medal = '#cd7f32'

                else:

                    medal = '#aaaaaa'

                fund = stock['fundamental']; tech = stock['technical']

                f_col = '#00cc00' if fund &gt;= 60 else '#ffcc00' if fund &gt;= 40 else '#ff6666'

                t_col = '#00cc00' if tech &gt;= 60 else '#ffcc00' if tech &gt;= 40 else '#ff6666'

                c_col = '#00cc00' if combined &gt;= 60 else '#ffcc00' if combined &gt;= 40 else '#ff6666'

                cy = y + row_h / 2

                ax2.text(x_positions[0] + 0.01, cy, f"{rank}", fontsize=9, fontweight='bold',

                         color=medal, va='center', family='sans-serif')

                ax2.text(x_positions[1] + 0.01, cy, str(stock['ticker']), fontsize=9, fontweight='bold',

                         color='#00e5ff', va='center', family='sans-serif')

                ax2.text(x_positions[2] + 0.01, cy, str(stock.get('company', ''))[:26], fontsize=7.5,

                         color='#cccccc', va='center', family='sans-serif')

                m_col = '#00cc00' if stock['market'] == "US" else '#ff6600'

                ax2.text(x_positions[3] + 0.01, cy, str(stock['market']), fontsize=8,

                         color=m_col, va='center', family='sans-serif')

                ax2.text(x_positions[4] + 0.01, cy, str(stock['price']), fontsize=8,

                         color='white', va='center', family='sans-serif')

                ax2.text(x_positions[5] + 0.01, cy, f"{fund:.0f}%", fontsize=8.5, fontweight='bold',

                         color=f_col, va='center', family='sans-serif')

                ax2.text(x_positions[6] + 0.01, cy, f"{tech:.0f}%", fontsize=8.5, fontweight='bold',

                         color=t_col, va='center', family='sans-serif')

                ax2.text(x_positions[7] + 0.01, cy, f"{combined:.1f}%", fontsize=9, fontweight='bold',

                         color=c_col, va='center', family='sans-serif')

                # rating pill

                *, rcol = self.*rating_for(combined)

                ax2.add_patch(mpatches.FancyBboxPatch((x_positions[8] + 0.005, y + 0.006),

                                                      cols[8][1] - 0.01, row_h - 0.012,

                                                      boxstyle="round,pad=0.004",

                                                      facecolor=rcol, edgecolor='none', alpha=0.9))

                ax2.text(x_positions[8] + cols[8][1] / 2, cy, rating, fontsize=6.8, fontweight='bold',

                         color='#0a0a0a', ha='center', va='center', family='sans-serif')

            pdf.savefig(fig2, bbox_inches='tight', facecolor=fig2.get_facecolor()); plt.close(fig2)

            # ===================== PAGE 3: SCORE BARS + DISTRIBUTION =====================

            fig3 = plt.figure(figsize=(8.5, 11)); fig3.patch.set_facecolor('white')

            ax_h3 = fig3.add_axes([0.0, 0.93, 1.0, 0.07]); ax_h3.axis('off')

            ax_h3.set_xlim(0, 1); ax_h3.set_ylim(0, 1)

            ax_h3.add_patch(mpatches.Rectangle((0, 0), 1, 1, facecolor="#1a1a2e"))

            ax_h3.text(0.5, 0.5, "SCORE BREAKDOWN", fontsize=18, fontweight='bold',

                       color='white', ha='center', va='center', family='sans-serif')

            # Horizontal score bars (one per stock)

            ax_bar = fig3.add_axes([0.30, 0.46, 0.64, 0.42])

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

            counts = {"STRONG BUY": 0, "BUY": 0, "HOLD": 0, "SELL": 0}

            for s in stocks:

                counts[self._rating_for(s['combined'])[0]] += 1

            labels = [k for k in counts if counts[k] &gt; 0]

            sizes = [counts[k] for k in labels]

            dcolors = {'STRONG BUY': '#00cc00', 'BUY': '#66ff33', 'HOLD': '#ffcc00', 'SELL': '#ff3333'}

            colors = [dcolors[k] for k in labels]

            ax_donut = fig3.add_axes([0.06, 0.40, 0.24, 0.30])

            if sizes:

                wedges, *, autotexts = ax*donut.pie(sizes, labels=labels, colors=colors, autopct='%1.0f%%',

                                                    startangle=90, wedgeprops=dict(width=0.4),

                                                    textprops={'fontsize': 7})

                for at in autotexts:

                    at.set_color('#333333'); at.set_fontweight('bold')

                ax_donut.set_title("Rating mix", fontsize=10, fontweight='bold')

            else:

                ax_donut.text(0.5, 0.5, "no data", ha='center'); ax_donut.axis('off')

            # Summary cards

            ax_sum = fig3.add_axes([0.06, 0.06, 0.88, 0.28]); ax_sum.axis('off')

            ax_sum.set_xlim(0, 1); ax_sum.set_ylim(0, 1)

            cards = [

                ("Avg Overall", f"{avg_combined:.1f}%", '#00e5ff'),

                ("Avg Fundamental", f"{avg_fund:.1f}%", '#00cc00'),

                ("Avg Technical", f"{avg_tech:.1f}%", '#ff6600'),

                ("Buy signals", f"{buy_count}", '#00cc00'),

                ("Sell signals", f"{sell_count}", '#ff3333'),

                ("#1 pick", stocks[0]['ticker'] if stocks else "-", '#ffd700'),

            ]

            cw = 1.0 / len(cards)

            for i, (lab, val, col) in enumerate(cards):

                x0 = i * cw

                ax_sum.add_patch(mpatches.FancyBboxPatch((x0 + 0.005, 0.25), cw - 0.01, 0.6,

                                                         boxstyle="round,pad=0.01", facecolor='#f0f4f8',

                                                         edgecolor=col, linewidth=1.5))

                ax_sum.text(x0 + cw / 2, 0.66, val, fontsize=15, fontweight='bold',

                            color=col, ha='center', family='sans-serif')

                ax_sum.text(x0 + cw / 2, 0.40, lab, fontsize=7.5, color='#666666',

                            ha='center', family='sans-serif')

            ax_sum.text(0.5, 0.10, "Scoring: Fundamental (70%) + Technical (30%). Not financial advice.",

                        fontsize=8, color='#888888', ha='center', family='sans-serif')

            pdf.savefig(fig3, bbox_inches='tight', facecolor='white'); plt.close(fig3)

            # ===================== PAGE 4: DISCLAIMER =====================

            fig4 = plt.figure(figsize=(8.5, 11)); fig4.patch.set_facecolor('#f5f5f5')

            ax_d = fig4.add_axes([0.1, 0.3, 0.8, 0.4]); ax_d.axis('off')

            ax_d.text(0.5, 0.9, "IMPORTANT DISCLAIMER", fontsize=16, fontweight='bold',

                      color='#ff3333', ha='center', family='sans-serif')

            disclaimer = (

                "This report is provided for informational purposes only and should NOT be\n"

                "construed as financial advice. The scores are based on historical data and\n"

                "technical/fundamental indicators which do not guarantee future results.\n\n"

                "Stock prices are subject to market risks and can be volatile. Past\n"

                "performance is not indicative of future returns.\n\n"

                "Always conduct your own research and consult with a qualified financial\n"

                "advisor before making any investment decisions.\n\n"

                "Stock Analyzer Pro v3.5.1 is a technical analysis tool and should be\n"

                "used responsibly. The developers assume no liability for any investment\n"

                "losses incurred through the use of this application."

            )

            ax_d.text(0.5, 0.5, disclaimer, fontsize=10, color='#333333', ha='center',

                      va='center', family='sans-serif', linespacing=1.5)

            pdf.savefig(fig4, bbox_inches='tight', facecolor='#f5f5f5'); plt.close(fig4)

if **name** == "__main__":

    app = StockAnalyzerApp()

    app.mainloop()
