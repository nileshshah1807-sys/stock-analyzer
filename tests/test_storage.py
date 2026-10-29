"""Persistence and formatting: offline price cache, settings (secrets never in
settings.json, retired Gemini models upgraded), watchlist, backup bundles,
Fundamental-tab number formats. Ported from verify_fixes (7, 8a, 8b),
verify_professional (12d) and samples/e2e_improvements.py (B)."""
import json

import numpy as np
import pandas as pd
import pytest

from stock_analyzer import storage
from stock_analyzer.config import APP_NAME, USER_DATA_BUNDLE_VERSION
from stock_analyzer.storage import (DataCache, SettingsManager, WatchlistManager,
                                    export_user_data_bundle, import_user_data_bundle)
from stock_analyzer.utils import _yf_info_normalized, format_metric


@pytest.fixture
def store(tmp_path, monkeypatch):
    """Point every store at a fresh folder for the test."""
    monkeypatch.setattr(DataCache, "CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(SettingsManager, "FILE", str(tmp_path / "settings.json"))
    monkeypatch.setattr(WatchlistManager, "FILE", str(tmp_path / "watchlist.json"))
    monkeypatch.setattr(storage, "CACHE_DIR", str(tmp_path))     # encrypted-secrets file
    return tmp_path


def _price_frame(n=260, tz=None):
    idx = pd.date_range(end="2026-09-25", periods=n, freq="B", tz=tz)
    c = np.linspace(100, 130, n) + np.sin(np.arange(n)) * 2
    return pd.DataFrame({"Open": c - 0.5, "High": c + 1, "Low": c - 1, "Close": c, "Volume": 1_000_000.0}, index=idx)


# ------------------------------------------------------------ offline cache
@pytest.mark.parametrize("ticker, tz", [("ZZUS", "America/New_York"), ("ZZIN.NS", "Asia/Kolkata")])
def test_offline_cache_keeps_wall_clock_dates(store, ticker, tz):
    """Mixed DST offsets (-04:00/-05:00) used to reload as plain strings, and a
    UTC conversion would shift +05:30 Indian bars to the previous day."""
    df = _price_frame(260, tz=tz)
    DataCache.save_stock_data(ticker, df, {"longName": "x", "odd": object()})
    d2, info = DataCache.load_stock_data(ticker)
    assert isinstance(d2.index, pd.DatetimeIndex)
    assert d2.index[0].date() == df.index[0].date() and d2.index[-1].date() == df.index[-1].date()
    d2.resample("W").last()
    assert (d2.index[-1] - d2.index[0]).days > 300
    assert info["longName"] == "x" and isinstance(info["odd"], str), "non-JSON values stored as text"
    assert ticker in DataCache.get_cached_tickers() and DataCache.cache_time(ticker)


def test_offline_cache_missing_ticker(store):
    assert DataCache.load_stock_data("NOPE") == (None, None) and DataCache.cache_time("NOPE") is None


# ------------------------------------------------------------ formatting
def test_fundamental_tab_formats_by_metric():
    assert format_metric("Beta", 0.342) == "0.34", "beta is a ratio, not a %"
    assert format_metric("P/B Ratio", 0.7) == "0.70"
    assert format_metric("ROE", 0.25) == "25.00%"
    assert format_metric("Revenue Growth", 1.5) == "150.00%", "growth above 100% is still a %"
    assert format_metric("P/E Ratio", "N/A") == "N/A" and format_metric("Sector", "Technology") == "Technology"


def test_dividend_yield_percent_becomes_fraction():
    n = _yf_info_normalized
    assert abs(n({"dividendYield": 2.41, "trailingAnnualDividendYield": 0.0236})["dividendYield"] - 0.0241) < 1e-12
    assert abs(n({"dividendYield": 0.32})["dividendYield"] - 0.0032) < 1e-12
    assert n({"dividendYield": 0.0241, "trailingAnnualDividendYield": 0.0236})["dividendYield"] == 0.0241
    assert n(None) == {}


# ------------------------------------------------------------ settings
def test_retired_gemini_model_upgraded_on_load(store):
    (store / "settings.json").write_text(json.dumps({"gemini_model": "gemini-1.5-flash", "theme": "Dark Pro"}))
    s = SettingsManager.load()
    assert s["gemini_model"] == SettingsManager.DEFAULTS["gemini_model"] and s["theme"] == "Dark Pro"


def test_settings_keys_kept_out_of_settings_json(store):
    SettingsManager.save({"ai_provider": "openai", "openai_key": "sk-TESTSECRET", "gemini_key": "", "theme": "Midnight"})
    raw = (store / "settings.json").read_text()
    assert "sk-TESTSECRET" not in raw and "openai_key" not in raw
    assert (store / "settings.enc").exists() and "sk-TESTSECRET" not in (store / "settings.enc").read_text()
    s = SettingsManager.load()
    assert s["openai_key"] == "sk-TESTSECRET" and s["theme"] == "Midnight", "key read back from the encrypted store"


def test_cleared_key_is_forgotten(store, monkeypatch):
    SettingsManager.save({"openai_key": "sk-OLD", "gemini_key": "AIza-KEEP"})
    removed = []
    monkeypatch.setattr(storage, "HAS_KEYRING", True)   # fake keyring: the real one is never touched
    monkeypatch.setattr(storage, "keyring", type("K", (), {
        "delete_password": staticmethod(lambda s, u: removed.append(u)),
        "get_password": staticmethod(lambda s, u: None)}), raising=False)
    storage.delete_secret("StockAnalyzerPro", "openai")
    s = SettingsManager.load()
    assert removed == ["openai"] and s["openai_key"] == "", "a removed key used to come back on the next start"
    assert s["gemini_key"] == "AIza-KEEP"
    SettingsManager.save(dict(s, openai_key=""))     # a plain save with an empty key deletes nothing
    assert removed == ["openai"] and SettingsManager.load()["gemini_key"] == "AIza-KEEP"


def test_interrupted_write_keeps_the_old_file(store):
    WatchlistManager.save({"watchlist": ["TCS.NS", "AAPL"]})
    with pytest.raises(TypeError):                    # dump dies halfway, like a killed thread
        storage.write_json_atomic(WatchlistManager.FILE, {"watchlist": ["X"], "bad": object()})
    assert WatchlistManager.load()["watchlist"] == ["TCS.NS", "AAPL"], "a half-written file used to load as empty"


def test_watchlist_defaults_and_round_trip(store):
    assert WatchlistManager.load()["watchlist"] == ["AAPL", "MSFT", "GOOGL", "TSLA", "NVDA"]
    WatchlistManager.save({"watchlist": ["TCS.NS"]})
    wl = WatchlistManager.load()
    assert wl["watchlist"] == ["TCS.NS"]


# ------------------------------------------------------------ backup bundle
def test_backup_round_trip_never_exports_keys(store):
    settings = SettingsManager.load()
    settings.update({"ai_provider": "gemini", "openai_key": "sk-TESTSECRET", "gemini_key": "AIzaTEST", "theme": "Dark Pro"})
    wl = WatchlistManager.load()
    wl["watchlist"] = ["RELIANCE.NS", "AAPL"]
    out = store / "backup.json"
    export_user_data_bundle(str(out), settings, wl)
    raw = out.read_text()
    assert "sk-TESTSECRET" not in raw and "AIzaTEST" not in raw, "API keys must never be exported"
    b = json.loads(raw)
    assert b["app"] == APP_NAME and b["bundle"] == USER_DATA_BUNDLE_VERSION
    assert b["settings"]["theme"] == "Dark Pro" and b["watchlist"]["watchlist"] == ["RELIANCE.NS", "AAPL"]
    imp_s, imp_w = import_user_data_bundle(str(out))
    assert imp_s.get("ai_provider") == "gemini" and "openai_key" not in imp_s
    SettingsManager.save({**imp_s, **settings})
    WatchlistManager.save(imp_w)
    on_disk = json.loads((store / "settings.json").read_text())
    assert "openai_key" not in on_disk and "gemini_key" not in on_disk
    assert WatchlistManager.load()["watchlist"] == ["RELIANCE.NS", "AAPL"]


@pytest.mark.parametrize("body", ['{"foo": 1}', '{"settings": {}, "watchlist": {"watchlist": "AAPL"}}', "[]"])
def test_foreign_or_corrupt_backup_rejected(store, body):
    p = store / "bad.json"
    p.write_text(body)
    with pytest.raises(ValueError):
        import_user_data_bundle(str(p))


def test_backup_import_keeps_only_real_tickers(store):
    p = store / "edited.json"
    p.write_text(json.dumps({"settings": {}, "watchlist": {"watchlist": [
        "AAPL", 5, None, " tcs.ns ", "AAPL", "../../etc", "", {"t": "X"}]}}))
    _, w = import_user_data_bundle(str(p))
    assert w["watchlist"] == ["AAPL", "TCS.NS"], "a non-text entry used to crash the watchlist price refresh"
