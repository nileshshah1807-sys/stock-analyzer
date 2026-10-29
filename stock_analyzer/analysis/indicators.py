"""Technical indicators (SMA/EMA/RSI/MACD/Bollinger/Stochastic/Williams/CCI/ATR)."""
from __future__ import annotations
import numpy as np
import pandas as pd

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
        # no losses at all in the window is the strongest reading there is
        # (it used to print a neutral 50); only a flat/empty window is neutral
        rsi = rsi.mask((roll_down == 0) & (roll_up > 0), 100.0)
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
        return sma + std * std_dev, sma, sma - std * std_dev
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
    @staticmethod
    def is_close_only(data, min_frac=0.8):
        """True when the bars carry no intraday range (High == Low == Close on
        most days) - the bseindia.com reach-graph fallback publishes closes
        only. Range indicators (Stochastic, Williams %R, CCI, ATR) and
        candlesticks are meaningless on such data."""
        try:
            h, lo, c = (np.asarray(data[k], dtype=float) for k in ("High", "Low", "Close"))
            m = ~(np.isnan(h) | np.isnan(lo) | np.isnan(c))
            if int(m.sum()) < 5:
                return False
            flat = np.abs(h[m] - lo[m]) <= 1e-9 * np.maximum(np.abs(c[m]), 1.0)
            return float(flat.mean()) >= min_frac
        except Exception:
            return False
