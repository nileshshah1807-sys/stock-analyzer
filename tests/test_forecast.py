"""Monte Carlo forecast and the exchange calendars behind its dates.
Ported from verify_improvements (7a-7c)."""
import time
from datetime import date

import numpy as np
import pandas as pd

from stock_analyzer.analysis.forecast import monte_carlo_forecast
from stock_analyzer.sources import calendars
from stock_analyzer.sources.calendars import _parse_nse_holidays, future_trading_days
from helpers import make_frame


def test_neutral_drift_and_true_95_band():
    rng = np.random.default_rng(1)
    c = 100 * np.exp(np.cumsum(rng.normal(0.004, 0.015, 260)))          # a strong recent winner
    f = make_frame(c)
    r = monte_carlo_forecast(f, days=30, drift_mode="neutral", market="US")
    sig = float(np.std(np.diff(np.log(c))[-252:], ddof=1))
    last = r["last_price"]
    assert abs(r["mean"][-1] / last - 1) < 0.03, "neutral mode must not extrapolate the past trend"
    z = np.log(r["upper_95"][-1] / r["median"][-1]) / (sig * np.sqrt(30))
    assert 1.8 < z < 2.15, f"upper band z={z:.2f} (1.96 for a true 95%; 1.64 was the old 90% band)"
    rt = monte_carlo_forecast(f, days=30, drift_mode="trend", market="US")
    assert rt["median"][-1] > r["median"][-1] and rt["drift_annual_pct"] > 0


def test_forecast_dates_skip_nyse_holidays():
    days, note = future_trading_days(pd.Timestamp("2026-11-25", tz="America/New_York"), 90, "US")
    ds = {d.date() for d in days}
    for h in (date(2026, 11, 26), date(2026, 12, 25), date(2027, 1, 1), date(2027, 1, 18), date(2027, 3, 26)):
        assert h not in ds, f"{h} is an NYSE holiday"
    assert days[0].date() == date(2026, 11, 27) and days.tz is not None and note == "NYSE holiday calendar"
    assert all(d.weekday() < 5 for d in days) and len(days) == 90


def test_nse_holidays_parsed_used_and_fallback_stated(tmp_path, monkeypatch):
    got = _parse_nse_holidays({"CM": [{"tradingDate": "02-Oct-2026", "weekDay": "Friday"},
                                      {"tradingDate": "20-Oct-2026"}], "FO": []})
    assert got == {date(2026, 10, 2), date(2026, 10, 20)}
    assert _parse_nse_holidays([{"date": "2026-01-26"}, "junk", {"tradingDate": "bad"}]) == {date(2026, 1, 26)}
    monkeypatch.setattr(calendars, "CACHE_DIR", str(tmp_path))          # no disk copy to fall back on
    monkeypatch.setitem(calendars._NSE_HOLIDAYS, "days", got)
    monkeypatch.setitem(calendars._NSE_HOLIDAYS, "ts", time.time())
    days, note = future_trading_days(pd.Timestamp("2026-10-01"), 5, "IN")
    assert date(2026, 10, 2) not in {d.date() for d in days} and note == "NSE holiday calendar"
    monkeypatch.setitem(calendars._NSE_HOLIDAYS, "days", None)
    monkeypatch.setitem(calendars._NSE_HOLIDAYS, "ts", 0.0)
    _, note2 = future_trading_days(pd.Timestamp("2026-10-01"), 5, "IN")
    assert "weekends only" in note2
