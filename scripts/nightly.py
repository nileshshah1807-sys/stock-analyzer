"""Nightly data job for the website (GitHub Actions, see .github/workflows/nightly.yml).

Refreshes the exchange lists, rebuilds the ticker database, runs the full
Daily Top 20 scan and the score back-test with the desktop app's own engine
(no window), and writes everything into web_data/. The workflow commits that
folder and Vercel redeploys the site with the new data.

Usage:  python scripts/nightly.py            (NIGHTLY_MAX_TICKERS=300 for a quick trial)"""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("STOCK_ANALYZER_CACHE", os.path.join(ROOT, "web_data"))   # before the app reads it
sys.path.insert(0, ROOT)

from stock_analyzer.config import CACHE_DIR  # noqa: E402
from stock_analyzer.logsetup import log, setup_logging  # noqa: E402
from stock_analyzer.scanner import Top20ScanMixin  # noqa: E402
from stock_analyzer.sources.exchanges import refresh_symbol_master  # noqa: E402
from stock_analyzer.storage import write_json_atomic  # noqa: E402
from stock_analyzer.ui.backtest_panel import BacktestMixin  # noqa: E402
from stock_analyzer.ui.ticker_db import TickerDbMixin  # noqa: E402


class _Var:
    """Stands in for a Tk variable: the engine reports progress into it."""
    def __init__(self, v=None):
        self.v = v

    def get(self):
        return self.v

    def set(self, v):
        self.v = v


class Nightly(TickerDbMixin, Top20ScanMixin, BacktestMixin):
    """The desktop scan engine and back-test without a window (the same
    pattern as the tests' ScanHarness): after() runs inline, nothing paints."""
    def __init__(self):
        self.ticker_db, self.scored_stocks = {}, []
        self.score_progress, self.score_status_var = _Var(0.0), _Var("")
        self._top20_scan_market = "all"

    def after(self, ms, fn=None, *args):
        if fn:
            fn(*args)

    def toast(self, msg, color=None):
        log.info(msg)

    def _display_top20_results(self):
        pass

    def _render_backtest(self):
        pass


def main():
    setup_logging()
    t0 = time.time()
    try:
        updated, _ = refresh_symbol_master(force=True)
        log.info(f"exchange lists {'refreshed' if updated else 'unchanged'}")
    except Exception:
        log.exception("exchange list refresh failed - yesterday's copy is used")
    job = Nightly()
    job._build_ticker_db()
    write_json_atomic(os.path.join(CACHE_DIR, "ticker_db.json"), job.ticker_db, ensure_ascii=False)
    tickers = job._top20_market_tickers("all")
    cap = int(os.environ.get("NIGHTLY_MAX_TICKERS") or 0)
    if cap > 0:
        tickers = tickers[:cap]
    log.info(f"nightly scan: {len(tickers)} tickers")
    job._top20_scan_thread(tickers)
    if not job.scored_stocks:
        log.error("the scan produced no rows - yesterday's Top 20 stays on the site")
    job._backtest_thread()
    summary = {"ticker_db": len(job.ticker_db), "scanned": len(tickers), "top20_rows": len(job.scored_stocks),
               "minutes": round((time.time() - t0) / 60, 1)}
    log.info(f"nightly done: {json.dumps(summary)}")
    print(json.dumps(summary))
    return 0 if job.scored_stocks else 1


if __name__ == "__main__":
    sys.exit(main())
