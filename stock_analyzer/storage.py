"""Persistence: settings (+ keyring/fernet secrets), offline price cache, watchlist, backup bundles."""
from __future__ import annotations
from datetime import datetime
import json
import os
import pandas as pd
import time
try:
    import keyring
    HAS_KEYRING = True
except Exception:
    HAS_KEYRING = False
from stock_analyzer.config import (
    APP_NAME, APP_VERSION_NUM, CACHE_DIR, CACHE_TTL, TICKER_RE, USER_DATA_BUNDLE_VERSION)
from stock_analyzer.logsetup import log

def _fernet():
    try:
        from cryptography.fernet import Fernet
        kp = os.path.join(CACHE_DIR, ".key")
        if os.path.exists(kp):
            with open(kp, "rb") as f:
                key = f.read()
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

_FERNET = _fernet()

def write_json_atomic(path, obj, **dump_kw):
    """json.dump to a temp file, then swap it in. A write cut off halfway (the
    window closed under a daemon thread, power loss) used to leave a truncated
    file that loaded as EMPTY - and the next save made the loss permanent."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, **dump_kw)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)

def _enc_secrets():
    p = os.path.join(CACHE_DIR, "settings.enc")
    try:
        with open(p) as f:
            return p, json.load(f)
    except Exception:
        return p, {}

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
        p, d = _enc_secrets()
        d[f"{service}:{user}"] = _FERNET.encrypt(secret.encode()).decode()
        write_json_atomic(p, d)

def delete_secret(service, user):
    """Forget a stored key - keyring AND the encrypted fallback file. Called
    only when the user clears the field in Settings: an empty key elsewhere
    can just mean the keyring was briefly unreadable, so store_secret() keeps
    ignoring empty values."""
    if HAS_KEYRING:
        try:
            keyring.delete_password(service, user)
        except Exception:   # nothing stored there / no keyring backend
            pass
    p, d = _enc_secrets()
    if d.pop(f"{service}:{user}", None) is not None:
        write_json_atomic(p, d)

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
                "openai_model": "gpt-4o-mini", "gemini_model": "gemini-3.5-flash-lite",
                "theme": "Neon Pro", "sec_contact": ""}
    # Gemini models Google has shut down - a saved choice of one is upgraded
    RETIRED_GEMINI = ("gemini-pro", "gemini-1.0", "gemini-1.5", "gemini-2.0")
    @staticmethod
    def load():
        data = dict(SettingsManager.DEFAULTS)
        if os.path.exists(SettingsManager.FILE):
            try:
                with open(SettingsManager.FILE, "r") as f:
                    data.update(json.load(f))
            except Exception:
                pass
        gm = str(data.get("gemini_model") or "").strip()
        if not gm or gm.startswith(SettingsManager.RETIRED_GEMINI):
            data["gemini_model"] = SettingsManager.DEFAULTS["gemini_model"]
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
            write_json_atomic(SettingsManager.FILE, save_copy, indent=2)
        except Exception as e:   # was print(): invisible in the windowed .exe
            log.warning(f"Settings save error: {e}")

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
        data.to_csv(fp)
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
                    if time.time() - os.path.getmtime(fp) > CACHE_TTL:
                        return None, None
                except Exception:
                    pass
            try:
                data = pd.read_csv(fp, index_col=0)
                data.index = DataCache._datetime_index(data.index)
                data = data[~data.index.isna()]
                with open(ip, "r", encoding="utf-8") as f:
                    info = json.load(f)
                return data, info
            except Exception:
                return None, None
        return None, None
    @staticmethod
    def cache_time(ticker):
        """When the offline copy of a ticker was saved (epoch), or None."""
        try:
            return os.path.getmtime(os.path.join(DataCache.CACHE_DIR, f"{ticker}_data.csv"))
        except Exception:
            return None
    @staticmethod
    def _datetime_index(idx):
        """Cached CSVs hold yfinance's tz-aware stamps with MIXED UTC offsets
        across DST (-04:00 / -05:00). pandas 3 leaves such a column as plain
        strings, which broke charts / candlesticks / forecast on every offline
        load. Strip the offset and keep the wall-clock trading date (a UTC
        conversion would shift +05:30 Indian bars to the previous day)."""
        s = pd.Index(idx).astype(str).str.strip()
        s = s.str.replace(r"(?<=\d{2}:\d{2}:\d{2})(?:[+-]\d{2}:\d{2}|Z)$", "", regex=True)
        return pd.DatetimeIndex(pd.to_datetime(s, errors="coerce"))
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
                    return data
            except Exception:
                pass
        return {"watchlist": ["AAPL", "MSFT", "GOOGL", "TSLA", "NVDA"]}
    @staticmethod
    def save(data):
        DataCache.ensure_dir()
        write_json_atomic(WatchlistManager.FILE, data, indent=2)

def export_user_data_bundle(path, settings, wl_data):
    """Portable one-file backup: app settings + watchlist.
    API keys are NEVER exported - they live in the OS keyring (keyring/fernet)
    and stay on the machine; the bundle is safe to email/move between PCs."""
    safe_settings = {k: v for k, v in (settings or {}).items()
                     if k not in ("openai_key", "gemini_key")}
    bundle = {"app": APP_NAME, "app_version": APP_VERSION_NUM,
              "bundle": USER_DATA_BUNDLE_VERSION,
              "exported_at": datetime.now().isoformat(timespec="seconds"),
              "settings": safe_settings,
              "watchlist": wl_data or {}}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(bundle, f, indent=2)
    return path

def import_user_data_bundle(path):
    """Read and validate a backup bundle. Returns (settings, watchlist);
    raises ValueError on a foreign or corrupt file."""
    with open(path, "r", encoding="utf-8") as f:
        b = json.load(f)
    if not isinstance(b, dict) or not isinstance(b.get("settings"), dict) \
            or not isinstance(b.get("watchlist"), dict):
        raise ValueError("Not a valid DR. NILESH SHAH - STOCK ANALYZER backup file")
    w = b["watchlist"]
    if not isinstance(w.get("watchlist", []), list):
        raise ValueError("Backup file is corrupt (watchlist must be a list)")
    # the file may come from another PC or a hand edit: keep real tickers only
    # (a non-text entry crashed the watchlist price refresh)
    tickers = (str(t).strip().upper() for t in w.get("watchlist", []) if isinstance(t, str))
    w["watchlist"] = list(dict.fromkeys(t for t in tickers if TICKER_RE.match(t)))
    s = dict(b["settings"])
    for k in ("openai_key", "gemini_key"):
        s.pop(k, None)   # keys always go through the keyring, never this file
    return s, w
