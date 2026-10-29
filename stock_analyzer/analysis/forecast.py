"""Monte Carlo price-range projection."""
from __future__ import annotations
import numpy as np
from stock_analyzer.config import FORECAST_TREND_WEIGHT
from stock_analyzer.sources.calendars import future_trading_days

def monte_carlo_forecast(data, days=30, paths=2000, drift_mode="neutral", market="US"):
    """Projected PRICE RANGE (GBM Monte Carlo), not a price call.
    Volatility: last ~1y of daily log returns. Drift: 'neutral' assumes no
    direction (arithmetic drift 0) - projecting the last few months' return
    forward made every recent winner 'forecast' to keep winning; 'trend'
    keeps FORECAST_TREND_WEIGHT of the recent (120-bar) drift. Dates are real
    trading sessions of the stock's exchange."""
    closes = data["Close"].dropna().values
    if len(closes) < 30:
        raise ValueError("Need >=30 bars")
    log_returns = np.diff(np.log(closes))
    sigma = float(np.std(log_returns[-252:], ddof=1))
    mu_recent = float(np.mean(log_returns[-120:])) + 0.5 * sigma ** 2   # arithmetic daily
    mu = FORECAST_TREND_WEIGHT * mu_recent if drift_mode == "trend" else 0.0
    drift = mu - 0.5 * sigma ** 2  # GBM log drift
    last_price = float(closes[-1])
    # no fixed seed - true MC; 2,000 paths keep the percentile bands steady
    shocks = np.random.normal(drift, sigma, size=(paths, days))
    sim_paths = np.exp(np.log(last_price) + np.cumsum(shocks, axis=1))
    future_dates, cal_note = future_trading_days(data.index[-1], days, market)
    return {"dates": list(future_dates), "mean": sim_paths.mean(axis=0),
            "median": np.percentile(sim_paths, 50, axis=0),
            "lower_95": np.percentile(sim_paths, 2.5, axis=0),    # was 5/95 = a 90% band
            "upper_95": np.percentile(sim_paths, 97.5, axis=0),
            "lower_68": np.percentile(sim_paths, 16, axis=0),
            "upper_68": np.percentile(sim_paths, 84, axis=0),
            "last_price": last_price, "volatility": sigma * np.sqrt(252) * 100,
            "drift_mode": drift_mode, "drift_annual_pct": mu * 252 * 100,
            "calendar": cal_note, "paths": paths}
