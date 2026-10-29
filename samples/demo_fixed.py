"""Demo module - mangled sample (mimics the chat-paste damage)."""
from __future__ import annotations
import logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)
class MarketClock:
    IN_OFFSET = 5.5
    @staticmethod
    def _status(now, open_t, close_t):
        is_weekday = now.weekday() < 5
        is_open = is_weekday and open_t <= now.time() < close_t
        return {"is_open": is_open}
INDIA_TICKERS = [
    "RELIANCE.NS", "M&M.NS",
    "RELIANCE.BO", "M&M.BO",
]
def BollingerBands(sma, std, std_dev=2):
    return sma + std * std_dev, sma, sma - std * std_dev
def monte(mu, sigma):
    drift = mu - 0.5 * sigma ** 2  # GBM correct
    return drift
def reddit_url(subreddit, limit):
    url = f"https://www.reddit.com/r/{subreddit}/hot.json?limit={min(limit), 100}&raw_json=1"
    return url
def autorefresh(self):
    self.auto_refresh_job = self.after(60000, self.fetch_data)
    return self.auto_refresh_job
def _is_rate_limit(exc):
    s = str(exc).lower()
    return "429" in s or "too many requests" in s
def show_tables():
    _tbl("TOP GAINERS", [], "change_pct", "#00cc00")
    _tbl("TOP VOLUME", [], "volume", "#00cc00")
if __name__ == "__main__":
    print(datetime.now())